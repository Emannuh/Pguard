"""Quick smoke test for the Decider endpoint.

Run with: venv/Scripts/python scripts/decider_smoke.py
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pesaguard.config import get_settings
from pesaguard.guard.decider_client import DeciderClient, DeciderError
from pesaguard.guard.models import Question

STATE = 'User said: "Tuma mia tano kwa Wanjiru"\nContacts: Wanjiru, Wanjiku, John, Jon, Mama Mboga Akinyi, Otieno\nProposed action: send KES 500 to Wanjiru'

QUESTIONS = [
    Question(
        name="is_payment_request",
        kind="yes_no",
        text="Is the user asking to send money?",
    ),
    Question(
        name="recipient",
        kind="choice",
        text="Which contact does the user want to pay?",
        options=["Wanjiru", "Wanjiku", "unclear"],
    ),
]


def main() -> None:
    cfg = get_settings()
    client = DeciderClient(cfg.decider_url)
    print(f"Calling Decider at {cfg.decider_url} ...")
    try:
        answers = client.ask(STATE, QUESTIONS)
    except DeciderError as exc:
        print(f"Decider error: {exc}")
        sys.exit(1)

    for name, ans in answers.items():
        print(f"  {name}: value={ans.value!r}  confidence={ans.confidence:.3f}  latency={ans.latency_ms:.1f}ms")


if __name__ == "__main__":
    main()
