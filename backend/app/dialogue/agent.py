"""Amazon Bedrock Converse tool-calling orchestrator strictly gated by PolicyGateway."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from app.control_plane.errors import ControlPlaneError
from app.control_plane.fsm import RedisFSM, _decode
from app.control_plane.gateway import PolicyGateway
from app.dialogue.tools import BEDROCK_TOOL_CONFIG, build_system_prompt
from app.security.redactor import redact_dict, redact_text

logger = logging.getLogger("au_vaani.agent")
MAX_TOOL_ROUNDS = 4
MAX_HISTORY_MESSAGES = 12
HISTORY_TTL_SEC = 1800


@dataclass
class AgentResult:
    reply_text: str
    tool_used: str | None = None
    citations: list[dict[str, Any]] = field(default_factory=list)
    disclaimer_applied: bool = False
    escalated: bool = False
    department: str | None = None
    warning: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0


class BedrockToolAgent:
    """Runs bounded Bedrock Converse tool loops where every tool call hits PolicyGateway."""

    def __init__(self, llm: Any, fsm: RedisFSM, gateway: PolicyGateway) -> None:
        self.llm = llm
        self.fsm = fsm
        self.gateway = gateway

    def _hist_key(self, session_id: str) -> str:
        return f"{self.fsm.prefix}:hist:{session_id}"

    async def _load_history(self, session_id: str) -> list[dict[str, Any]]:
        try:
            raw = _decode(await self.fsm.redis.get(self._hist_key(session_id)))
            if raw:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return parsed[-MAX_HISTORY_MESSAGES:]
        except Exception:
            pass
        return []

    async def _save_history(self, session_id: str, history: list[dict[str, Any]]) -> None:
        trimmed = history[-MAX_HISTORY_MESSAGES:]
        try:
            await self.fsm.redis.set(self._hist_key(session_id), json.dumps(trimmed, ensure_ascii=False))
            await self.fsm.redis.expire(self._hist_key(session_id), HISTORY_TTL_SEC)
        except Exception:
            pass

    async def run_turn(
        self,
        *,
        session_id: str,
        clean_user_text: str,
        language: str,
    ) -> AgentResult:
        sess = await self.fsm.get_session(session_id)
        slots = await self.fsm.get_slots(session_id)
        staged = _decode(await self.fsm._guard(self.fsm.redis.hgetall(self.fsm.stage_key(session_id)))) or {}
        system_prompt = build_system_prompt(
            state=sess.get("state", "UNVERIFIED"),
            language=language,
            slots=slots,
            staged=staged,
        )

        stored_history = await self._load_history(session_id)
        messages: list[dict[str, Any]] = [
            *stored_history,
            {"role": "user", "content": [{"text": clean_user_text}]},
        ]

        last_tool: str | None = None
        citations: list[dict[str, Any]] = []
        disclaimer_applied = False
        escalated = False
        department: str | None = None
        warning: str | None = None
        in_toks = 0
        out_toks = 0
        final_text = ""

        for _round in range(MAX_TOOL_ROUNDS):
            resp = await self.llm.converse_with_tools(
                system_prompt=system_prompt,
                messages=list(messages),
                tool_config=BEDROCK_TOOL_CONFIG,
                max_tokens=260,
                temperature=0.1,
            )
            usage = resp.get("usage") or {}
            in_toks += int(usage.get("inputTokens") or 0)
            out_toks += int(usage.get("outputTokens") or 0)

            assistant_msg = resp.get("output", {}).get("message") or {"role": "assistant", "content": []}
            blocks = assistant_msg.get("content") or []
            messages.append({"role": "assistant", "content": blocks})

            tool_uses = [b["toolUse"] for b in blocks if isinstance(b, dict) and "toolUse" in b]
            text_parts = [str(b["text"]).strip() for b in blocks if isinstance(b, dict) and b.get("text")]

            if not tool_uses or resp.get("stopReason") == "end_turn":
                final_text = " ".join(text_parts).strip()
                break

            tool_result_blocks: list[dict[str, Any]] = []
            for tu in tool_uses:
                t_name = str(tu.get("name") or "")
                t_id = str(tu.get("toolUseId") or "tu_0")
                t_args = dict(tu.get("input") or {})
                last_tool = t_name
                try:
                    out = await self.gateway.execute(
                        session_id,
                        t_name,
                        t_args,
                        caller_utterance=clean_user_text,
                    )
                    if t_name in {
                        "stage_debit_card_block",
                        "stage_debit_card_unblock",
                        "stage_debit_card_channel_toggle",
                        "stage_credit_card_block",
                    } and out.get("staged"):
                        await self.fsm.mark_readback_sent(session_id)
                    if out.get("citations"):
                        citations.extend(out["citations"])
                    if out.get("requires_profile_disclaimer") or t_name in {"get_official_rate", "recommend_product", "calculate_fd_maturity"}:
                        disclaimer_applied = True
                    if t_name == "escalate_to_human":
                        escalated = True
                        department = str(out.get("department") or "CASA_OPS")
                    tool_result_blocks.append({
                        "toolResult": {
                            "toolUseId": t_id,
                            "content": [{"json": redact_dict(out)}],
                            "status": "success",
                        }
                    })
                except ControlPlaneError as exc:
                    warning = exc.code
                    tool_result_blocks.append({
                        "toolResult": {
                            "toolUseId": t_id,
                            "content": [{"json": exc.to_envelope()}],
                            "status": "error",
                        }
                    })
                except Exception as exc:
                    logger.warning("Tool execution error in Bedrock loop for %s: %s", t_name, exc)
                    warning = "TOOL_ERROR"
                    tool_result_blocks.append({
                        "toolResult": {
                            "toolUseId": t_id,
                            "content": [{"json": {"error": "Tool temporarily unavailable"}}],
                            "status": "error",
                        }
                    })

            messages.append({"role": "user", "content": tool_result_blocks})

        if not final_text:
            final_text = "I'm sorry, I couldn't complete that request. Would you like me to connect you to a human specialist?"

        safe_reply = redact_text(final_text).text
        new_history = [
            *stored_history,
            {"role": "user", "content": [{"text": clean_user_text}]},
            {"role": "assistant", "content": [{"text": safe_reply}]},
        ]
        await self._save_history(session_id, new_history)

        return AgentResult(
            reply_text=safe_reply,
            tool_used=last_tool,
            citations=citations[:4],
            disclaimer_applied=disclaimer_applied,
            escalated=escalated,
            department=department,
            warning=warning,
            input_tokens=in_toks,
            output_tokens=out_toks,
        )
