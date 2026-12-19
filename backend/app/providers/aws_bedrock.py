"""Amazon Bedrock Converse & ConverseStream adapter (India `in.` profile + optional Guardrails)."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from app.providers.circuit_breaker import CircuitBreaker


def has_aws_credentials() -> bool:
    """Fast non-blocking check for local env/shared/SSO AWS credentials."""
    import os

    if os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY"):
        return True
    if os.getenv("AWS_PROFILE") or os.getenv("AWS_WEB_IDENTITY_TOKEN_FILE") or os.getenv("AWS_CONTAINER_CREDENTIALS_RELATIVE_URI"):
        return True
    if os.path.exists(os.path.expanduser("~/.aws/credentials")) or os.path.exists(os.path.expanduser("~/.aws/sso/cache")):
        return True
    try:
        import botocore.session

        creds = botocore.session.get_session().get_credentials()
        return creds is not None
    except Exception:
        return False


class AWSBedrockLLM:
    """Wraps Amazon Bedrock `converse()` (tool calling) and `converse_stream()` off the event loop."""

    def __init__(
        self,
        *,
        region: str = "ap-south-1",
        model_id: str = "in.anthropic.claude-haiku-4-5-20251001-v1:0",
        guardrail_id: str = "",
        guardrail_version: str = "DRAFT",
    ) -> None:
        self.region = region
        self.model_id = model_id
        self.guardrail_id = guardrail_id.strip()
        self.guardrail_version = guardrail_version
        self.breaker = CircuitBreaker("aws_bedrock")
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is None:
            import boto3

            self._client = boto3.client("bedrock-runtime", region_name=self.region)
        return self._client

    def _guardrail_kwargs(self) -> dict[str, Any]:
        if not self.guardrail_id:
            return {}
        return {
            "guardrailConfig": {
                "guardrailIdentifier": self.guardrail_id,
                "guardrailVersion": self.guardrail_version,
            }
        }

    def _converse_sync(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tool_config: dict[str, Any],
        max_tokens: int,
        temperature: float,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "modelId": self.model_id,
            "system": [{"text": system_prompt}],
            "messages": messages,
            "toolConfig": tool_config,
            "inferenceConfig": {"maxTokens": max_tokens, "temperature": temperature},
            **self._guardrail_kwargs(),
        }
        return dict(self._get_client().converse(**kwargs))

    async def converse_with_tools(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tool_config: dict[str, Any],
        max_tokens: int = 260,
        temperature: float = 0.1,
    ) -> dict[str, Any]:
        return await self.breaker.call(
            lambda: asyncio.to_thread(
                self._converse_sync, system_prompt, messages, tool_config, max_tokens, temperature
            )
        )

    def _invoke_stream_sync(self, system_prompt: str, user_text: str, max_tokens: int) -> list[str]:
        kwargs: dict[str, Any] = {
            "modelId": self.model_id,
            "system": [{"text": system_prompt}],
            "messages": [{"role": "user", "content": [{"text": user_text}]}],
            "inferenceConfig": {"maxTokens": max_tokens, "temperature": 0.2},
            **self._guardrail_kwargs(),
        }
        resp = self._get_client().converse_stream(**kwargs)
        tokens: list[str] = []
        for event in resp.get("stream", []):
            delta = event.get("contentBlockDelta", {}).get("delta", {})
            if "text" in delta:
                tokens.append(str(delta["text"]))
        return tokens

    async def stream_reply(
        self,
        *,
        system_prompt: str,
        user_text: str,
        max_tokens: int = 180,
    ) -> AsyncIterator[str]:
        tokens = await self.breaker.call(
            lambda: asyncio.to_thread(self._invoke_stream_sync, system_prompt, user_text, max_tokens)
        )
        for tok in tokens:
            yield tok
