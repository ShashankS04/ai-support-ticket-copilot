"""Phase 0 smoke tests — no DB or network required."""

from __future__ import annotations

from app.taxonomy.loader import read_config


def test_learnforge_taxonomy_parses() -> None:
    config = read_config("config/taxonomy/learnforge.yaml")
    assert config.version == 1
    assert config.client == "learnforge"
    assert set(config.category_ids) == {
        "payment_issue",
        "subscription_issue",
        "website_issue",
    }
    assert config.urgency_ids == ["low", "medium", "high"]


def test_high_urgency_requires_escalation() -> None:
    config = read_config("config/taxonomy/learnforge.yaml")
    high = next(u for u in config.urgency_levels if u.id == "high")
    assert high.escalation_required is True
    assert high.sla_hours == 2
