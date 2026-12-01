"""Send chat turns to the PesaGuard agent deployed on Amazon Bedrock AgentCore
Runtime, so the local web UI can drive the live cloud agent."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import boto3

from .config import get_settings
from .contacts import find_by_id
from .guard.models import DecisionEvent, ProposedCall
from .guard.pubsub import publish

_client = None


def _runtime_client():
    global _client
    if _client is None:
        cfg = get_settings()
        session = boto3.Session(profile_name=cfg.aws_profile or None, region_name=cfg.aws_region)
        _client = session.client("bedrock-agentcore")
    return _client


def _runtime_session_id(ui_session_id: str) -> str:
    """AgentCore needs a 33+ character id; keep only safe characters."""
    safe = re.sub(r"[^A-Za-z0-9_-]", "", ui_session_id)[:60] or "anon"
    return f"pesaguard-ui-{safe}".ljust(40, "0")


def invoke_remote(ui_session_id: str, message: str) -> str:
    cfg = get_settings()
    resp = _runtime_client().invoke_agent_runtime(
        agentRuntimeArn=cfg.agentcore_agent_arn,
        runtimeSessionId=_runtime_session_id(ui_session_id),
        payload=json.dumps({"prompt": message}).encode(),
        qualifier="DEFAULT",
    )
    body = json.loads(resp["response"].read())

    # Replay the cloud gate's decisions into the local live panel.
    for d in body.get("decisions", []):
        contact = find_by_id(d.get("recipient_id", ""))
        publish(DecisionEvent(
            session_id=ui_session_id,
            utterance=message,
            proposed_call=ProposedCall(
                recipient_id=d.get("recipient_id", ""),
                recipient_name=contact.name if contact else d.get("recipient_id", ""),
                amount_kes=int(d.get("amount_kes") or 0),
            ),
            answers={},
            decision=d.get("decision", "ASK"),
            reason=d.get("reason", ""),
            gate_ms=float(d.get("gate_ms") or 0.0),
            timestamp=datetime.now(timezone.utc),
        ))
    return body.get("reply") or body.get("error") or "No reply from agent."
