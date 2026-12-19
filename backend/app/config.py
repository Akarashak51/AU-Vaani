from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings matching docs/10_RUNBOOK_DEPLOYMENT.md (19 env vars; AWS-native + PG audit)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["local", "staging", "production"] = "local"
    integration_mode: str = "SIMULATED_MOCK_BANK"
    aws_region: str = "ap-south-1"

    database_url: str = "postgresql+asyncpg://auv:auv_local_pass@localhost:5432/au_vaani"
    redis_url: str = "redis://localhost:6379/0"

    s3_assets_bucket: str = ""

    server_pepper_hex: str = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
    ws_jwt_secret: str = "change-me-local-dev-ws-secret"

    provider_stack: Literal["aws"] = "aws"
    local_stt: str = "off"  # "whisper" = free offline STT for samples (needs faster-whisper)
    local_whisper_model: str = "small"
    bedrock_model_id: str = "in.anthropic.claude-haiku-4-5-20251001-v1:0"
    bedrock_guardrail_id: str = ""
    polly_voice_id: str = "Kajal"
    use_bedrock_llm: Literal["auto", "true", "false"] = "auto"
    kb_embed_mode: Literal["mock", "bedrock"] = "mock"

    demo_supervisor_token: str = "change-me-supervisor-token"
    demo_admin_token: str = "change-me-admin-token"

    max_call_duration_sec: int = 600
    vad_speech_threshold: float = 0.65
    vad_barge_in_frames: int = 6

    @model_validator(mode="after")
    def _reject_default_secrets_outside_local(self) -> "Settings":
        """Default dev secrets are only acceptable for APP_ENV=local."""
        if self.app_env != "local":
            insecure = {
                "WS_JWT_SECRET": self.ws_jwt_secret.startswith("change-me"),
                "DEMO_ADMIN_TOKEN": self.demo_admin_token.startswith("change-me"),
                "DEMO_SUPERVISOR_TOKEN": self.demo_supervisor_token.startswith("change-me"),
                "SERVER_PEPPER_HEX": self.server_pepper_hex == "0123456789abcdef" * 4,
            }
            bad = sorted(k for k, v in insecure.items() if v)
            if bad:
                raise ValueError(
                    f"Default development secrets are not allowed when APP_ENV={self.app_env}: {', '.join(bad)}"
                )
        return self

    @property
    def inference_residency(self) -> str:
        """`INDIA_ONLY` only for `in.` geographic profiles; other profiles or bare model IDs may leave India."""
        return "INDIA_ONLY" if self.bedrock_model_id.startswith("in.") else "NOT_GUARANTEED"

    @property
    def sync_database_url(self) -> str:
        return self.database_url.replace("postgresql+asyncpg://", "postgresql+psycopg://")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
