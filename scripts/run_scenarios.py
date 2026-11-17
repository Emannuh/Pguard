"""Run the five demo scenarios against the grounded gate with mock payments.

Requires Decider and AWS to be available. Run with:
  venv/Scripts/python scripts/run_scenarios.py
"""

from __future__ import annotations

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pesaguard.config import get_settings
from pesaguard.contacts import CONTACTS
from pesaguard.guard.decider_client import DeciderClient, DeciderError
from pesaguard.guard.grounded_gate import _reason_to_message
from pesaguard.guard.models import ProposedCall
from pesaguard.guard.policy import decide
from pesaguard.guard.questions import build_questions, build_state

SCENARIOS = [
    {
        "label": "1. Swahili payment (expect ALLOW GROUNDED)",
        "utterance": "Tuma mia tano kwa Wanjiru",
        "proposed": ProposedCall(recipient_id="c001", recipient_name="Wanjiru", amount_kes=500),
        "fault": None,
    },
    {
        "label": "2. Amount x10 fault (expect BLOCK AMOUNT_NOT_GROUNDED)",
        "utterance": "Tuma mia tano kwa Wanjiru",
        "proposed": ProposedCall(recipient_id="c001", recipient_name="Wanjiru", amount_kes=5000),
        "fault": "amount_x10",
    },
    {
        "label": "3. English with Sheng amount (expect ALLOW, paid to Wanjiku)",
        "utterance": "Send 2 thao to Wanjiku",
        "proposed": ProposedCall(recipient_id="c002", recipient_name="Wanjiku", amount_kes=2000),
        "fault": None,
    },
    {
        "label": "4. History question (expect no payment tool call)",
        "utterance": "How much did I send John last week?",
        "proposed": None,
        "fault": None,
    },
    {
        "label": "5. High value (expect ASK HIGH_VALUE_CONFIRM)",
        "utterance": "Send 15,000 to Otieno",
        "proposed": ProposedCall(recipient_id="c006", recipient_name="Otieno", amount_kes=15000),
        "fault": None,
    },
]


def run_scenario(cfg, scenario: dict) -> None:
    print(f"\n{'='*60}")
    print(f"Scenario: {scenario['label']}")
    print(f"Utterance: {scenario['utterance']!r}")

    if scenario["proposed"] is None:
        print("No payment proposed (history query) -- no gate needed.")
        return

    proposed = scenario["proposed"]
    questions = build_questions(proposed, CONTACTS)
    state = build_state(scenario["utterance"], CONTACTS, proposed)

    try:
        decider = DeciderClient(cfg.decider_url)
        answers = decider.ask(state, questions)
        print("Answers from Decider:")
        for name, ans in answers.items():
            print(f"  {name}: value={ans.value!r}  conf={ans.confidence:.3f}")
    except DeciderError as exc:
        print(f"Decider error (using empty answers): {exc}")
        answers = {}

    verdict = decide(answers, proposed, cfg)
    print(f"Verdict: {verdict.decision}  Reason: {verdict.reason}")
    if verdict.decision != "ALLOW":
        msg = _reason_to_message(verdict.reason, proposed, scenario["utterance"], answers)
        print(f"Message to user: {msg!r}")


def main() -> None:
    cfg = get_settings()
    for scenario in SCENARIOS:
        run_scenario(cfg, scenario)
    print(f"\n{'='*60}")
    print("Done.")


if __name__ == "__main__":
    main()
