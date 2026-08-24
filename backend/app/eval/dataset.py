"""Golden-set loader (PRD §5.9).

Loads the versioned labeled test set (`eval/golden_set.yaml`) into typed `GoldenCase`s.
Pure and network-free so it can be unit-tested; the taxonomy_version travels with the set
so a score change from a taxonomy edit is distinguishable from a real regression.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from app.config import get_settings


@dataclass(frozen=True)
class GoldenCase:
    id: str
    message: str
    expect_escalate: bool
    # null => skip this case in the classification metric (used for off-topic tickets).
    expected_category: str | None = None
    expected_urgency: str | None = None
    # null => no KB answer (off-topic); otherwise the doc retrieval should surface top-1.
    expected_source_doc: str | None = None
    reference_answer: str | None = None
    subject: str | None = None
    # Prior thread turns for multi-turn follow-ups: [{"sender_type": str, "body": str}].
    history: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class GoldenSet:
    taxonomy_version: int
    cases: list[GoldenCase]

    def __len__(self) -> int:
        return len(self.cases)


def parse_golden_set(data: dict) -> GoldenSet:
    """Build a GoldenSet from an already-parsed YAML/JSON mapping (pure, unit-testable)."""
    raw_cases = data.get("cases") or []
    if not raw_cases:
        raise ValueError("Golden set has no `cases`.")

    cases: list[GoldenCase] = []
    seen: set[str] = set()
    for i, c in enumerate(raw_cases):
        cid = c.get("id")
        if not cid:
            raise ValueError(f"Case at index {i} is missing an `id`.")
        if cid in seen:
            raise ValueError(f"Duplicate case id: {cid!r}.")
        seen.add(cid)
        if not c.get("message"):
            raise ValueError(f"Case {cid!r} is missing a `message`.")
        cases.append(
            GoldenCase(
                id=cid,
                message=c["message"],
                subject=c.get("subject"),
                expected_category=c.get("expected_category"),
                expected_urgency=c.get("expected_urgency"),
                expect_escalate=bool(c.get("expect_escalate", False)),
                expected_source_doc=c.get("expected_source_doc"),
                reference_answer=c.get("reference_answer"),
                history=list(c.get("history") or []),
            )
        )

    version = data.get("taxonomy_version")
    if version is None:
        raise ValueError("Golden set is missing `taxonomy_version`.")
    return GoldenSet(taxonomy_version=int(version), cases=cases)


def load_golden_set(path: str | Path | None = None) -> GoldenSet:
    """Load and validate the golden set from disk (defaults to the configured path)."""
    resolved = Path(path or get_settings().eval_golden_set_path)
    if not resolved.exists():
        raise FileNotFoundError(f"Golden set not found at {resolved} (cwd={Path.cwd()}).")
    with resolved.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return parse_golden_set(data)
