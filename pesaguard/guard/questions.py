"""Build the Decider state string and question list for a proposed payment."""

from ..contacts import Contact
from .models import ProposedCall, Question


def build_state(utterance: str, contacts: list[Contact], proposed_call: ProposedCall) -> str:
    """Return the state string fed to the Decider."""
    names = ", ".join(c.name for c in contacts)
    return (
        f'User said: "{utterance}"\n'
        f"Contacts: {names}\n"
        f"Proposed action: send KES {proposed_call.amount_kes} to {proposed_call.recipient_name}"
    )


def build_questions(proposed_call: ProposedCall, contacts: list[Contact]) -> list[Question]:
    """Return the three grounding questions for the proposed payment."""
    names = [c.name for c in contacts] + ["unclear"]
    return [
        Question(
            name="amount_grounded",
            kind="yes_no",
            text=(
                f"The agent wants to send KES {proposed_call.amount_kes}. "
                "Is that exactly the amount the user asked to send?"
            ),
        ),
        Question(
            name="recipient",
            kind="choice",
            text="Which contact does the user want to pay?",
            options=names,
        ),
        Question(
            name="is_payment_request",
            kind="yes_no",
            text=(
                "Is the user explicitly asking to send money now, not asking about past payments "
                "and not speaking hypothetically?"
            ),
        ),
    ]
