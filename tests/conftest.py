"""Keep tests independent of the developer's .env (real AWS settings)."""

import os

# Environment variables override .env in pydantic-settings, so this forces
# tests onto the local agent path and never calls the deployed runtime.
os.environ["AGENTCORE_AGENT_ARN"] = ""
os.environ["ENABLE_FAULT_INJECTION"] = "false"
