"""Tests for payment tools (mock mode only; no network calls)."""

import pytest

from pesaguard.tools.payments import _mock_payment, _random_tx_id
from pesaguard.tools.history import lookup_history


def test_random_tx_id_format():
    tx = _random_tx_id()
    assert tx.startswith("PG")
    assert len(tx) == 10


def test_random_tx_id_unique():
    ids = {_random_tx_id() for _ in range(100)}
    assert len(ids) > 95


def test_mock_payment_structure():
    result = _mock_payment("c001", 500)
    assert result["status"] == "success"
    assert result["transaction_id"].startswith("PG")
    assert result["amount_kes"] == 500
    assert result["to"] == "c001"


def test_mock_payment_amount():
    result = _mock_payment("c006", 15_000)
    assert result["amount_kes"] == 15_000


def test_history_known_contact():
    history = lookup_history("Wanjiru")
    assert len(history) == 3
    for entry in history:
        assert entry["date"].startswith("2026-11")
        assert isinstance(entry["amount_kes"], int)


def test_history_unknown_contact():
    assert lookup_history("Nobody") == []


def test_history_case_insensitive():
    assert lookup_history("OTIENO") == lookup_history("otieno")


def test_no_production_daraja_url():
    import pathlib
    root = pathlib.Path(".")
    skip_parts = {"venv", ".venv-deploy", ".git", "tests"}
    for f in root.rglob("*.py"):
        if any(p in f.parts for p in skip_parts):
            continue
        text = f.read_text(encoding="utf-8", errors="ignore")
        assert "api.safaricom.co.ke" not in text, f"Production Daraja URL found in {f}"
