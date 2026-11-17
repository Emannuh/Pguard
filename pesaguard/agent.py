"""PesaGuard Strands agent factory."""

from __future__ import annotations

from typing import Any

import boto3
from strands import Agent, tool
from strands.models import BedrockModel

from .config import get_settings
from .contacts import all_names, find_by_id, find_by_name
from .guard.grounded_gate import GroundedGate
from .tools.history import lookup_history as _lookup_history
from .tools.payments import execute_payment

SYSTEM_PROMPT = """You are PesaGuard, a friendly payments assistant for Kenya.

Understand English, Swahili and Sheng amounts:
  mia moja = 100, mia mbili = 200, mia tano = 500,
  elfu moja = 1,000, elfu mbili = 2,000, elfu tano = 5,000,
  thao = 1,000, 2 thao = 2,000.

Resolve recipients only from the contact list. When the user wants to send money,
call send_money with the contact id and the integer KES amount.
Questions about past payments use lookup_history, never send_money.
Reply in the language the user used. Keep replies short."""


def build_agent(session_id: str, utterance_slot: dict[str, Any]) -> Agent:
    """Create a new Agent for the given session."""
    cfg = get_settings()

    boto_session = boto3.Session(
        profile_name=cfg.aws_profile if cfg.aws_profile else None,
        region_name=cfg.aws_region,
    )
    model = BedrockModel(
        model_id=cfg.bedrock_model_id,
        boto_session=boto_session,
        region_name=cfg.aws_region,
    )

    @tool
    def send_money(recipient_id: str, amount_kes: int) -> dict:
        """Send KES to a contact by their id."""
        return execute_payment(recipient_id, amount_kes)

    @tool
    def lookup_history(contact_name: str) -> list:
        """Return past payments sent to a contact."""
        return _lookup_history(contact_name)

    gate = GroundedGate(session_id=session_id, utterance_slot=utterance_slot)

    return Agent(
        model=model,
        tools=[send_money, lookup_history],
        system_prompt=SYSTEM_PROMPT,
        interventions=[gate],
    )
