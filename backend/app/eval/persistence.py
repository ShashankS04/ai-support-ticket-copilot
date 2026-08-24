"""Persist eval results to the `eval_runs` table and read them back as a trend (PRD §5.9).

Every scored metric becomes one `eval_runs` row, tagged with the pipeline variant and the
taxonomy version it was scored against. A `run_id` (grouping all rows from one harness
invocation) and the metric name are stored in `notes` as JSON, so the fixed PRD schema can
still be grouped per-run for the over-time trend.
"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import EvalRun
from app.eval.report import MetricResult, summarize


def record_run(
    session: Session, results: list[MetricResult], *, taxonomy_version: int, run_id: str
) -> int:
    """Write one eval_runs row per non-skipped metric result. Returns rows written."""
    written = 0
    for r in results:
        if r.score is None:
            continue
        session.add(
            EvalRun(
                test_case_id=r.case_id,
                expected_output={"value": r.expected},
                actual_output={"value": r.actual},
                score=r.score,
                taxonomy_version=taxonomy_version,
                pipeline_variant=r.variant,
                notes=json.dumps({"run_id": run_id, "metric": r.metric}),
            )
        )
        written += 1
    session.commit()
    return written


def _meta(row: EvalRun) -> tuple[str | None, str | None]:
    try:
        d = json.loads(row.notes or "{}")
        return d.get("run_id"), d.get("metric")
    except (json.JSONDecodeError, TypeError):
        return None, None


def read_trend(session: Session, *, limit_runs: int = 10) -> list[dict]:
    """Group eval_runs by run_id → per-run, per-variant metric means, oldest-first."""
    rows = session.execute(select(EvalRun).order_by(EvalRun.run_timestamp)).scalars().all()

    runs: dict[str, dict] = {}
    for row in rows:
        run_id, metric = _meta(row)
        if run_id is None or metric is None or row.score is None:
            continue
        run = runs.setdefault(
            run_id, {"run_id": run_id, "timestamp": row.run_timestamp, "results": []}
        )
        run["timestamp"] = min(run["timestamp"], row.run_timestamp)
        run["results"].append(
            MetricResult(
                case_id=row.test_case_id,
                variant=row.pipeline_variant,
                metric=metric,
                score=row.score,
            )
        )

    ordered = sorted(runs.values(), key=lambda r: r["timestamp"])[-limit_runs:]
    for run in ordered:
        run["summary"] = summarize(run["results"])
        del run["results"]
    return ordered
