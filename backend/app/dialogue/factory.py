"""Shared factory constructing DialogueManager wired to Amazon Bedrock Converse when enabled."""
from __future__ import annotations

from typing import Any

from app.control_plane.fsm import RedisFSM
from app.control_plane.gateway import PolicyGateway
from app.dialogue.manager import DialogueManager
from app.providers.aws_bedrock import AWSBedrockLLM, has_aws_credentials


def should_use_bedrock(settings: Any, *, force_mock: bool = False) -> tuple[bool, bool]:
    """Return (use_bedrock, allow_fallback) honoring settings.use_bedrock_llm."""
    if force_mock:
        return False, True
    mode = getattr(settings, "use_bedrock_llm", "auto")
    if mode == "false":
        return False, True
    if mode == "true":
        return True, False
    return has_aws_credentials(), True


def build_dialogue_manager(
    fsm: RedisFSM,
    gateway: PolicyGateway,
    settings: Any,
    *,
    llm: Any | None = None,
    force_mock: bool = False,
) -> DialogueManager:
    use_bedrock, allow_fallback = should_use_bedrock(settings, force_mock=force_mock)
    active_llm = llm
    if use_bedrock and active_llm is None:
        active_llm = AWSBedrockLLM(
            region=settings.aws_region,
            model_id=settings.bedrock_model_id,
            guardrail_id=settings.bedrock_guardrail_id,
        )
    return DialogueManager(
        fsm,
        gateway,
        llm=active_llm,
        use_bedrock=use_bedrock,
        allow_fallback=allow_fallback,
    )
