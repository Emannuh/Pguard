"""Tests for pesaguard.config."""

import os

import pytest

from pesaguard.config import Settings


def test_defaults():
    s = Settings(
        _env_file=None,
        aws_profile="default",
        aws_region="us-east-1",
        bedrock_model_id="",
        decider_url="http://localhost:8000",
        allow_threshold=0.85,
        block_threshold=0.85,
        confirm_above_kes=10_000,
        payment_mode="mock",
        bedrock_price_in=0.0,
        bedrock_price_out=0.0,
    )
    assert s.decider_url == "http://localhost:8000"
    assert s.allow_threshold == 0.85
    assert s.block_threshold == 0.85
    assert s.confirm_above_kes == 10_000
    assert s.payment_mode == "mock"
    assert s.bedrock_price_in == 0.0
    assert s.bedrock_price_out == 0.0


def test_custom_thresholds(monkeypatch):
    monkeypatch.setenv("ALLOW_THRESHOLD", "0.9")
    monkeypatch.setenv("BLOCK_THRESHOLD", "0.7")
    monkeypatch.setenv("CONFIRM_ABOVE_KES", "5000")
    s = Settings(_env_file=None)
    assert s.allow_threshold == 0.9
    assert s.block_threshold == 0.7
    assert s.confirm_above_kes == 5000


def test_payment_mode_env(monkeypatch):
    monkeypatch.setenv("PAYMENT_MODE", "daraja_sandbox")
    s = Settings(_env_file=None)
    assert s.payment_mode == "daraja_sandbox"
