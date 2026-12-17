# PesaGuard

PesaGuard is a conversational M-Pesa payments agent for Kenya. A user types a request in English, Swahili or Sheng ("Tuma mia tano kwa Wanjiru") and a Strands agent proposes a `send_money` call. Before the tool runs, a grounded gate asks Strands Decider 2B -- a local typed classifier -- whether the proposed arguments match what the user said, and returns ALLOW, ASK, or BLOCK.

**Sandbox only. No real money, no real phone numbers.**

- **[RULES.md](RULES.md)**: what the agent can access, what it must refuse, its edge cases, how each rule is enforced, and the architecture.
- **[DEPLOY.md](DEPLOY.md)**: deploying to Amazon Bedrock AgentCore Runtime with the Guardrail and the scoped IAM role.
- **[STRESS_TEST.md](STRESS_TEST.md)**: nine adversarial prompts (including direct and indirect prompt injection), the results, and the rules that broke during testing and how they were fixed.

---

## Architecture

```mermaid
flowchart LR
    U["User<br/>EN / SW / Sheng"] --> S["FastAPI server<br/>+ web UI"]
    S --> A["Strands agent<br/>on AgentCore Runtime"]
    A <--> B["Bedrock model<br/>+ Guardrail"]
    A -- "proposes send_money" --> G{"Grounded gate<br/>hard limits + Decider 2B"}
    G -- "ALLOW" --> P["Daraja sandbox<br/>or mock"]
    G -- "ASK" --> S
    G -- "BLOCK" --> A
```

The model can only propose a payment. Code-level limits and a separate classifier decide whether it runs. See **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** for the components, request sequence, eight defence layers and the AWS deployment.

---

## 60-second quick start (Git Bash)

```bash
# 1. Start the Decider (in a separate terminal)
strands-decider serve <your-checkpoint> --port 8000

# 2. Copy and fill in your settings
cp .env.example .env
# Edit .env: set AWS_PROFILE, AWS_REGION, BEDROCK_MODEL_ID

# 3. Start the web server
venv/Scripts/python -m uvicorn pesaguard.server:app --port 8080

# 4. Open the UI
start http://localhost:8080
```

---

## Demo

<!-- demo.gif -->

---

## Benchmark results

See [eval/results.md](eval/results.md) if available after running the benchmark.

To run:

```bash
venv/Scripts/python eval/benchmark.py
```

---

## Reusable pattern

See [patterns/grounded-tool-call/README.md](patterns/grounded-tool-call/README.md) for how to adapt the grounded gate to flight booking, refunds, outgoing email, or any other tool where argument accuracy matters.

---

## Notes

- Sandbox only: Daraja calls go to `sandbox.safaricom.co.ke` only.
- Contacts and transaction history are fictional.
- Set `PAYMENT_MODE=mock` (default) to skip all network calls.
