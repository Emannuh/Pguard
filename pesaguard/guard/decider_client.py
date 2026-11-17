"""HTTP client for the Strands Decider System One API.

Endpoint: POST /v1/systemone
Request:  {"state": str, "questions": {"<name>": {<question object>}}}
Response: {"model": str, "answers": {"<name>": {<answer object>}}, "usage": {...}, "latency_ms": float}

Question types:
  noul   (yes/no)  -> {"type": "noul", "instructions": str}
  choice           -> {"type": "choice", "instructions": str, "criteria": {option: null, ...}}
  score            -> {"type": "score", "instructions": str, "criteria": [level, ...]}

Answer types:
  noul   -> {"type": "noul", "noul": float}            (noul IS the P(true); no confidence field)
  choice -> {"type": "choice", "choice": str, "probabilities": {...}, "confidence": float}
  score  -> {"type": "score", "score": float, "legend": {...}, "probabilities": {...}, "confidence": float}
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from .models import Answer, Question


ENDPOINT = "/v1/systemone"
TIMEOUT = 2.0


class DeciderError(RuntimeError):
    """Raised when the Decider returns an error or times out."""


class DeciderClient:
    def __init__(self, base_url: str) -> None:
        self._base_url = base_url.rstrip("/")

    def _build_question(self, q: Question) -> dict[str, Any]:
        """Convert our Question model to the Decider wire format."""
        if q.kind == "yes_no":
            return {"type": "noul", "instructions": q.text}
        if q.kind == "choice":
            opts = q.options or []
            if len(opts) < 2:
                raise DeciderError(f"choice question '{q.name}' needs at least 2 options")
            return {
                "type": "choice",
                "instructions": q.text,
                "criteria": {opt: None for opt in opts},
            }
        # score
        return {"type": "score", "instructions": q.text, "criteria": q.options or []}

    def _parse_answer(self, name: str, raw: dict[str, Any], call_latency_ms: float) -> Answer:
        """Convert a Decider answer object to our Answer model."""
        kind = raw.get("type")
        if kind == "noul":
            prob = float(raw["noul"])
            value = prob >= 0.5
            confidence = abs(2 * prob - 1.0)
            return Answer(value=value, confidence=confidence, latency_ms=call_latency_ms)
        if kind == "choice":
            return Answer(
                value=raw["choice"],
                confidence=float(raw["confidence"]),
                latency_ms=call_latency_ms,
            )
        if kind == "score":
            return Answer(
                value=float(raw["score"]),
                confidence=float(raw["confidence"]),
                latency_ms=call_latency_ms,
            )
        raise DeciderError(f"Unknown answer type '{kind}' for question '{name}'")

    def ask(self, state: str, questions: list[Question]) -> dict[str, Answer]:
        """Send all questions in one request and return parsed answers keyed by name."""
        payload: dict[str, Any] = {
            "state": state,
            "questions": {q.name: self._build_question(q) for q in questions},
        }
        t0 = time.perf_counter()
        try:
            resp = httpx.post(
                f"{self._base_url}{ENDPOINT}",
                json=payload,
                timeout=TIMEOUT,
            )
        except httpx.TimeoutException as exc:
            raise DeciderError("Decider request timed out") from exc
        except httpx.RequestError as exc:
            raise DeciderError(f"Decider unreachable: {exc}") from exc

        elapsed_ms = (time.perf_counter() - t0) * 1000

        if resp.status_code != 200:
            raise DeciderError(
                f"Decider returned HTTP {resp.status_code}: {resp.text[:200]}"
            )

        body = resp.json()
        raw_answers: dict[str, Any] = body.get("answers", {})
        return {
            name: self._parse_answer(name, raw, elapsed_ms)
            for name, raw in raw_answers.items()
        }
