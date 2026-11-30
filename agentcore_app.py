"""Amazon Bedrock AgentCore Runtime entrypoint for PesaGuard.

AgentCore runs each runtime session in its own isolated microVM, so the
in-memory session state (pending confirmation, daily ledger) belongs to one
user's session only. Invoke with a JSON payload: {"prompt": "<message>"}.
"""

from __future__ import annotations

import logging

from bedrock_agentcore.runtime import BedrockAgentCoreApp

from pesaguard.chat import handle_message

logging.basicConfig(level=logging.INFO)
app = BedrockAgentCoreApp()


@app.entrypoint
def invoke(payload, context):
    if not isinstance(payload, dict) or not isinstance(payload.get("prompt"), str):
        return {"error": 'Expected a JSON payload like {"prompt": "Tuma mia tano kwa Wanjiru"}'}

    # The session comes from AgentCore's session header, never from the payload,
    # so a caller cannot read or confirm another session's pending payment.
    session_id = getattr(context, "session_id", None) or "local-dev"

    # Fault injection is never accepted from the payload in the deployed agent.
    result = handle_message(session_id, payload["prompt"], fault=None)
    return {
        "reply": result.reply,
        "decisions": result.decisions,
        "payments_executed": result.payments_executed,
    }


if __name__ == "__main__":
    app.run()
