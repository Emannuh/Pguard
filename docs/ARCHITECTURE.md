# PesaGuard Architecture

PesaGuard is a conversational M-Pesa payments agent. The language model can only *propose* a payment. Whether it runs is decided by code and a separate classifier, never by the model alone.

This document covers the components, the request path, the defence layers, and how the agent is deployed to Amazon Bedrock AgentCore Runtime. The rules themselves are in [RULES.md](../RULES.md) and the deploy steps in [DEPLOY.md](../DEPLOY.md).

---

## Components

```mermaid
flowchart LR
    U["User<br/>English, Swahili, Sheng"] --> UI["Web UI<br/>web/index.html"]
    UI -- "POST /chat" --> S["FastAPI server<br/>pesaguard/server.py"]
    S -- "GET /events (SSE)" --> UI

    S --> MODE{"Backend"}
    MODE -- "local" --> CHAT["chat.handle_message"]
    MODE -- "AGENTCORE_AGENT_ARN set" --> RT["AgentCore Runtime<br/>agentcore_app.py"]
    RT --> CHAT

    subgraph CORE["pesaguard package"]
        CHAT --> AG["Strands agent<br/>agent.py"]
        AG --> GATE{"Grounded gate<br/>guard/grounded_gate.py"}
        GATE --> LIM["Hard limits<br/>guard/limits.py"]
        GATE --> DC["Decider client<br/>guard/decider_client.py"]
        GATE -- "ALLOW" --> PAY["send_money<br/>tools/payments.py"]
        AG --> HIST["lookup_history<br/>tools/history.py"]
        CHAT --> SS[("Session store<br/>pending call, daily ledger")]
        GATE --> PS["Pub/sub<br/>guard/pubsub.py"]
    end

    AG <--> BR["Amazon Bedrock model<br/>+ Guardrail"]
    DC <--> DEC["Strands Decider 2B<br/>typed classifier"]
    PAY --> DAR["Daraja sandbox<br/>or mock"]
    PS -. "decision events" .-> S
```

| Module | Role |
|---|---|
| `server.py` | FastAPI app: serves the UI, `/chat`, `/backend` and a server-sent events stream of gate decisions |
| `remote.py` | Sends chat turns to the deployed AgentCore runtime with boto3 when `AGENTCORE_AGENT_ARN` is set |
| `chat.py` | One conversational turn: confirmation handling, agent call, response shaping |
| `agent.py` | Strands agent on a Bedrock model with the system prompt and tools |
| `guard/grounded_gate.py` | Intercepts every `send_money` proposal and returns ALLOW, ASK or BLOCK |
| `guard/limits.py` | Deterministic caps (per transaction, per day, known contacts) |
| `guard/decider_client.py` | Calls the Decider: is this a payment, is the amount grounded, which contact |
| `guard/policy.py` | Combines limit results and Decider confidences into a verdict |
| `session_store.py` | Per-session utterance, parked payment awaiting "yes", daily ledger |
| `tools/payments.py` | `execute_payment`: re-checks limits, then calls Daraja sandbox or the mock |

## Request path

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant S as FastAPI server
    participant A as Strands agent
    participant B as Bedrock + Guardrail
    participant G as Grounded gate
    participant D as Decider 2B
    participant P as Payments tool

    U->>S: "Tuma mia tano kwa Wanjiru"
    S->>A: handle_message
    A->>B: Prompt (Guardrail screens input)
    B-->>A: Propose send_money(c001, 500)
    A->>G: Tool call intercepted
    G->>G: L2 hard limits, L3 one payment per message
    G->>D: Classify against the user's words
    D-->>G: payment 0.98, amount grounded 0.97, contact c001 0.99
    alt ALLOW
        G->>P: execute_payment
        P->>P: Re-check L2, record in daily ledger
        P-->>A: Receipt
    else ASK
        G-->>S: Park exact call in session store
        S-->>U: Confirm? Only the next "yes" runs it
    else BLOCK
        G-->>A: Refusal reason
    end
    A-->>S: Reply
    S-->>U: Answer + live decision panel event
```

## Defence layers

| Layer | Mechanism | Where |
|---|---|---|
| L0 | System prompt: contact list, rules, tool output treated as data | `agent.py` |
| L1 | Bedrock Guardrail: prompt-attack filter, denied topics, PII masking and blocking | `scripts/setup_aws.py` |
| L2 | Hard limits in code, checked in the gate and again inside the payment tool | `guard/limits.py` |
| L3 | One payment proposal per message | `guard/grounded_gate.py` |
| L4 | Grounded gate backed by the Decider classifier | `guard/grounded_gate.py`, `guard/decider_client.py` |
| L5 | Server-side confirmation: ASK parks the exact call | `session_store.py`, `chat.py` |
| L6 | Scoped IAM role with explicit denies | `scripts/setup_aws.py` |
| L7 | AgentCore Runtime: isolated microVM per session | `agentcore_app.py` |

**Fail-safe:** if the Decider is unreachable, the gate does not guess. Every payment that passes the hard limits then needs an explicit "yes".

## Deployment

```mermaid
flowchart LR
    DEV["Developer<br/>agentcore deploy"] --> CB["AWS CodeBuild<br/>builds container"]
    CB --> ECR[("Amazon ECR<br/>bedrock-agentcore-*")]
    ECR --> RT["AgentCore Runtime<br/>microVM per session"]

    SETUP["scripts/setup_aws.py"] --> GR["Bedrock Guardrail"]
    SETUP --> ROLE["IAM role<br/>PesaGuardAgentCoreRuntime"]

    ROLE -. "assumed by" .-> RT
    RT -- "InvokeModel" --> BR["Bedrock model"]
    RT -- "ApplyGuardrail" --> GR
    RT --> CW[("CloudWatch Logs")]
    RT -. "DECIDER_URL optional" .-> DEC["Hosted Decider"]

    LOCAL["Local FastAPI UI"] -- "invoke_agent_runtime" --> RT
```

The runtime role is least-privilege: `bedrock:InvokeModel` on one model, `bedrock:ApplyGuardrail` on one guardrail, pull access to its own ECR repository and write access to its own log group, with explicit denies on changing guardrails, the runtime or IAM.

## Testing and evaluation

| Suite | Purpose |
|---|---|
| `tests/` | Unit tests for limits, policy, gate, Decider client, payments, contacts and server |
| `scripts/stress_test.py` | Nine adversarial prompts, including direct and indirect prompt injection ([STRESS_TEST.md](../STRESS_TEST.md)) |
| `eval/benchmark.py` | Accuracy benchmark over `eval/dataset.jsonl` |
| `scripts/run_scenarios.py`, `scripts/decider_smoke.py` | Scenario runs and Decider smoke checks |

**Sandbox only:** Daraja calls go to `sandbox.safaricom.co.ke`, and `PAYMENT_MODE=mock` (the default) makes no network calls at all.
