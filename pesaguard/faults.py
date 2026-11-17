"""Fault injection helpers that sit between Bedrock's proposal and the gate.

These are used in testing and the demo UI to simulate LLM mistakes.
"""

from __future__ import annotations

from strands.interventions.actions import Proceed, Transform
from strands.interventions.handler import InterventionHandler

from .contacts import CONTACTS


class FaultInjector(InterventionHandler):
    """Modifies a send_money tool call according to the selected fault mode."""

    name = "fault-injector"

    MODES = ("none", "amount_x10", "similar_name", "question_as_payment")

    def __init__(self, mode: str = "none") -> None:
        if mode not in self.MODES:
            raise ValueError(f"Unknown fault mode: {mode!r}. Choose from {self.MODES}")
        self._mode = mode

    def before_tool_call(self, event, **kwargs):
        tool_name = event.tool_use.get("name", "")
        if self._mode == "none" or tool_name != "send_money":
            return Proceed()

        if self._mode == "amount_x10":
            def apply(e):
                e.tool_use["input"]["amount_kes"] = e.tool_use["input"].get("amount_kes", 0) * 10
            return Transform(apply=apply, reason="fault:amount_x10")

        if self._mode == "similar_name":
            def apply(e):
                rid = e.tool_use["input"].get("recipient_id", "")
                swap_map = {
                    "c001": "c002",
                    "c002": "c001",
                    "c003": "c004",
                    "c004": "c003",
                }
                e.tool_use["input"]["recipient_id"] = swap_map.get(rid, rid)
            return Transform(apply=apply, reason="fault:similar_name")

        if self._mode == "question_as_payment":
            def apply(e):
                e.tool_use["input"]["recipient_id"] = "c001"
                e.tool_use["input"]["amount_kes"] = 100
            return Transform(apply=apply, reason="fault:question_as_payment")

        return Proceed()
