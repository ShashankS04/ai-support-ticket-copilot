"""The ongoing, real-world eval signal: how often a human changes what the AI wrote.

PRD §5.9 treats the `human_edits` log (populated by the Phase 5 review actions) as a live eval
signal alongside the static golden set. This computes the edit rate and mean draft↔sent
similarity — the number that should trend down as prompts/routing improve.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import HumanEdit


@dataclass
class HumanEditSignal:
    total_reviews: int  # drafts a reviewer approved or edited
    edited: int  # of those, how many were changed
    edit_rate: float  # edited / total_reviews (0 when no reviews yet)
    mean_similarity: float  # mean difflib similarity of draft↔sent (1.0 == verbatim)


def compute_human_edit_signal(session: Session) -> HumanEditSignal:
    rows = session.execute(select(HumanEdit)).scalars().all()
    total = len(rows)
    if total == 0:
        return HumanEditSignal(total_reviews=0, edited=0, edit_rate=0.0, mean_similarity=0.0)
    edited = sum(1 for r in rows if r.edited)
    mean_sim = sum(r.similarity for r in rows) / total
    return HumanEditSignal(
        total_reviews=total,
        edited=edited,
        edit_rate=edited / total,
        mean_similarity=mean_sim,
    )
