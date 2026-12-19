"""Operator spend-threshold digest (#667)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from wingman.application.model_usage import threshold_report
from wingman.domain.model_usage import ModelUsage, Payer
from wingman.infrastructure.config import Config
from wingman.infrastructure.storage import Storage
from wingman.infrastructure.tenants import Tenant
from wingman.infrastructure.usage_ledger import record_usage

_NOW = datetime(2026, 12, 18, tzinfo=UTC)


def _tenant(tmp_path: Path, slug: str, rows: list[ModelUsage], *, priced: bool = True) -> Tenant:
    data_dir = tmp_path / slug
    data_dir.mkdir()
    config = Config(data_dir=data_dir, data_dir_source="test")
    Storage(config.db_path).close()
    if priced:
        config.models_config_path.write_text(
            '[models.synthesize_balanced]\nprovider = "openrouter"\n'
            'model = "anthropic/claude-sonnet-5"\n'
            "input_usd_per_million = 3.0\noutput_usd_per_million = 15.0\n",
            encoding="utf-8",
        )
    for row in rows:
        assert record_usage(config.db_path, row)
    return Tenant(slug=slug, data_dir=data_dir)


def _row(
    *, days_ago: int = 1, input_tokens: int = 1_000_000, capability: str = "synthesize_balanced"
):
    return ModelUsage(
        recorded_at=_NOW - timedelta(days=days_ago),
        capability=capability,
        provider="openrouter",
        model="anthropic/claude-sonnet-5",
        payer=Payer.BYOK,
        input_tokens=input_tokens,
        output_tokens=0,
        latency_ms=1,
    )


def test_crossing_tenant_reported_with_multiple_and_breakdown(tmp_path):
    heavy = _tenant(tmp_path, "heavy", [_row(), _row(), _row(), _row()])  # $12
    light = _tenant(tmp_path, "light", [_row()])  # $3
    report, failed = threshold_report(
        [heavy, light], threshold_usd=Decimal(5), period_days=30, limit=100, now=_NOW
    )
    assert "heavy: $12.00" in report
    assert "2x the $5.00 threshold" in report
    assert "synthesize_balanced $12.00" in report
    assert "light" not in report
    assert failed is False


def test_old_spend_outside_period_does_not_count(tmp_path):
    old = _tenant(tmp_path, "old", [_row(days_ago=90), _row(days_ago=90)])
    report, _failed = threshold_report(
        [old], threshold_usd=Decimal(5), period_days=30, limit=100, now=_NOW
    )
    assert "No tenant crossed" in report
    assert "old:" not in report


def test_unpriced_spend_is_cannot_tell_never_silently_cleared(tmp_path):
    mystery = _tenant(tmp_path, "mystery", [_row()], priced=False)
    report, _failed = threshold_report(
        [mystery], threshold_usd=Decimal(5), period_days=30, limit=100, now=_NOW
    )
    assert "Cannot tell" in report
    assert "mystery" in report


def test_truncation_outside_window_is_not_cannot_tell(tmp_path):
    # Regression (Codex #671): old history beyond --limit must not mark
    # the window unknown when the selected rows already cover it.
    old = _tenant(tmp_path, "old", [_row(days_ago=90), _row(days_ago=90)])
    report, failed = threshold_report(
        [old], threshold_usd=Decimal(5), period_days=30, limit=1, now=_NOW
    )
    assert "No tenant crossed" in report
    assert "Cannot tell" not in report
    assert failed is False


def test_truncation_inside_window_is_cannot_tell(tmp_path):
    recent = _tenant(tmp_path, "recent", [_row(), _row()])
    report, _failed = threshold_report(
        [recent], threshold_usd=Decimal(5), period_days=30, limit=1, now=_NOW
    )
    assert "Cannot tell" in report
    assert "recent" in report


def test_unreadable_ledger_reports_failure(tmp_path):
    # Regression (Codex #671): timer monitoring must see failure, not a
    # successful partial digest.
    broken = _tenant(tmp_path, "broken", [_row()])
    (broken.data_dir / "wingman.db").write_bytes(b"not a database")
    report, failed = threshold_report(
        [broken], threshold_usd=Decimal(5), period_days=30, limit=100, now=_NOW
    )
    assert "Could not be read" in report
    assert failed is True
