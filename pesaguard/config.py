"""Application settings loaded from environment variables."""

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Empty in AgentCore: the runtime's IAM execution role supplies credentials.
    aws_profile: str = ""
    aws_region: str = "us-east-1"
    bedrock_model_id: str = ""
    guardrail_id: str = ""
    guardrail_version: str = ""
    # When set, the web UI sends chat turns to this deployed AgentCore runtime.
    agentcore_agent_arn: str = ""

    decider_url: str = "http://localhost:8000"
    allow_threshold: float = 0.85
    block_threshold: float = 0.85
    confirm_above_kes: int = 10_000
    max_per_tx_kes: int = 50_000
    daily_limit_kes: int = 100_000
    payment_mode: str = "mock"
    # Lets the demo UI tamper with tool arguments. Never enable outside a demo.
    enable_fault_injection: bool = False

    bedrock_price_in: float = Field(default=0.0, description="USD per 1,000 input tokens")
    bedrock_price_out: float = Field(default=0.0, description="USD per 1,000 output tokens")

    daraja_consumer_key: str = ""
    daraja_consumer_secret: str = ""
    daraja_initiator_name: str = ""
    daraja_security_credential: str = ""
    daraja_shortcode: str = ""
    daraja_test_msisdn: str = ""

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}


_settings: Settings | None = None


def get_settings() -> Settings:
    """Return cached settings instance."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
