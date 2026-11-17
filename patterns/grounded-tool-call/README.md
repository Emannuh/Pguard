# Grounded Tool Call Pattern

## The Problem

LLMs are good at choosing which tool to call but often invent or extrapolate argument values. A user says "send five hundred to Wanjiru" and the model might call `send_money(recipient_id="c002", amount_kes=5000)` -- wrong recipient, wrong amount. For payment tools this is not a nuisance, it is a defect.

The standard fix is to add another LLM call to review the tool arguments before execution. The problem is that another LLM call is slow, expensive, and returns free-form text that must be parsed. It can still hallucinate a "yes" when the answer should be "no".

## The Solution: Typed Questions to a Decision Model

Instead of asking another LLM, ask Strands Decider 2B -- a small typed classifier that returns structured answers:

- `noul` (yes/no): probability that a statement is true
- `choice`: which of N options applies
- `score`: a value on an ordered scale

The model never generates text. It returns a probability distribution and a confidence score. Latency is typically under 100 ms. Cost is zero at inference time (runs on local hardware).

## The Three Questions

For a payment tool call `send_money(recipient_id, amount_kes)`, we ask:

1. **amount_grounded** (yes/no): "The agent wants to send KES {amount}. Is that exactly the amount the user asked to send?"
2. **recipient** (choice): "Which contact does the user want to pay?" -- options are all contact names plus "unclear"
3. **is_payment_request** (yes/no): "Is the user explicitly asking to send money now, not asking about past payments and not speaking hypothetically?"

## The Policy

Verdicts are evaluated in order. The first rule that fires wins:

| Rule | Condition | Verdict | Reason |
|---|---|---|---|
| 1 | No answers from Decider | ASK | GATE_UNAVAILABLE |
| 2 | is_payment_request=No, conf >= block_threshold | BLOCK | NOT_A_PAYMENT |
| 3 | amount_grounded=No, conf >= block_threshold | BLOCK | AMOUNT_NOT_GROUNDED |
| 4 | chosen recipient != proposed, conf >= block_threshold | BLOCK | RECIPIENT_MISMATCH |
| 5 | Any answer below allow_threshold | ASK | LOW_CONFIDENCE |
| 6 | Amount > confirm_above_kes | ASK | HIGH_VALUE_CONFIRM |
| 7 | All pass | ALLOW | GROUNDED |

**ALLOW**: the tool runs. **ASK**: cancel the tool call, ask the user to confirm. **BLOCK**: cancel and ask a specific clarifying question.

## Wiring Into a Strands Agent

The gate is a `before_tool_call` `InterventionHandler`. Pass it in the `interventions` list when constructing the `Agent`:

```python
from strands import Agent
from patterns.grounded_tool_call.recipe import GroundedGate, Question, Settings

QUESTIONS = [
    Question(name="amount_grounded", kind="yes_no",
             text="Is the proposed amount exactly what the user said?"),
    Question(name="recipient", kind="choice",
             text="Which contact does the user want to pay?",
             options=["Wanjiru", "Wanjiku", "John", "unclear"]),
    Question(name="is_payment_request", kind="yes_no",
             text="Is the user asking to send money right now?"),
]

utterance_slot = {}  # write utterance_slot["utterance"] = user_message before each turn

gate = GroundedGate(
    tool_name="send_money",
    utterance_slot=utterance_slot,
    questions=QUESTIONS,
    settings=Settings(),
    amount_key="amount_kes",
    recipient_key="recipient_id",
)

agent = Agent(model=model, tools=[send_money], interventions=[gate])
```

When `before_tool_call` fires:

- `Guide(feedback=message)` cancels the tool call and injects the message so the agent asks the user.
- `Proceed()` lets the tool run.

The gate never retries and never pays without a Decider result.

## Adaptation Table

| Use case | Tool name | Questions to ask | amount_key | recipient_key |
|---|---|---|---|---|
| Payment (PesaGuard) | send_money | amount_grounded (yes_no), recipient (choice), is_payment_request (yes_no) | amount_kes | recipient_id |
| Flight booking | book_flight | destination_grounded (yes_no), date_grounded (yes_no), is_booking_request (yes_no) | price | destination |
| Refund | issue_refund | amount_grounded (yes_no), order_id_grounded (yes_no), is_refund_request (yes_no) | amount | order_id |
| Outgoing email | send_email | recipient_grounded (choice), attachment_grounded (yes_no), is_send_request (yes_no) | None | recipient |

For each adaptation: write three short questions in plain language that match what the user is likely to say, set thresholds in `.env`, and decide what a HIGH_VALUE threshold means in your domain (ticket price, refund cap, etc.).
