"""`copilot-eval` — the eval harness entrypoint (PRD §5.9).

    copilot-eval run [--variant multi_agent|baseline|both] [--persist] [--baseline-no-kb]
                     [--no-judge] [--no-ragas] [--golden PATH] [--report-dir DIR] [--limit N]
    copilot-eval trend [--limit N]          # per-run scores from eval_runs, over time
    copilot-eval human-edit-signal          # live human-edit rate from the review log
"""

from __future__ import annotations

import argparse
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.config import get_settings
from app.db.base import SessionLocal
from app.eval import BASELINE, MULTI_AGENT
from app.eval.dataset import load_golden_set
from app.eval.evaluate import evaluate_case
from app.eval.human_edit_signal import compute_human_edit_signal
from app.eval.persistence import read_trend, record_run
from app.eval.report import (
    MetricResult,
    deltas,
    gate_status,
    render_console,
    render_markdown,
    summarize,
)
from app.logging import configure_logging, get_logger

log = get_logger(__name__)


def _variants(choice: str) -> list[str]:
    return [MULTI_AGENT, BASELINE] if choice == "both" else [choice]


def _cmd_run(args: argparse.Namespace) -> int:
    golden = load_golden_set(args.golden)
    cases = golden.cases[: args.limit] if args.limit else golden.cases
    variants = _variants(args.variant)
    print(f"Running {len(cases)} cases × {variants} (judge={'off' if args.no_judge else 'on'})…")

    results: list[MetricResult] = []
    for variant in variants:
        for i, case in enumerate(cases, 1):
            case_results = evaluate_case(
                case,
                variant,
                baseline_with_kb=not args.baseline_no_kb,
                run_judge=not args.no_judge,
                run_ragas=not args.no_ragas,
            )
            results.extend(case_results)
            print(f"  [{variant}] {i}/{len(cases)} {case.id}")

    summary = summarize(results)
    print(render_console(summary))

    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    report_dir = Path(args.report_dir or get_settings().eval_report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    md = render_markdown(summary, taxonomy_version=golden.taxonomy_version, timestamp=ts)
    (report_dir / f"{ts}.md").write_text(md, encoding="utf-8")
    (report_dir / f"{ts}.json").write_text(
        json.dumps(
            {
                "timestamp": ts,
                "taxonomy_version": golden.taxonomy_version,
                "summary": summary,
                "deltas": deltas(summary),
                "gates": gate_status(summary),
                "cases": [
                    {
                        "case_id": r.case_id,
                        "variant": r.variant,
                        "metric": r.metric,
                        "score": r.score,
                    }
                    for r in results
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Report written to {report_dir / f'{ts}.md'}")

    if args.persist:
        run_id = uuid.uuid4().hex[:12]
        with SessionLocal() as session:
            n = record_run(
                session, results, taxonomy_version=golden.taxonomy_version, run_id=run_id
            )
        print(f"Persisted {n} eval_runs rows (run_id={run_id}).")

    # Exit non-zero if any PRD §7 gate failed — lets CI treat the harness as a quality gate.
    gates = gate_status(summary)
    failed = [m for m, g in gates.items() if not g["pass"]]
    if failed:
        print(f"Gates FAILED: {', '.join(failed)}")
        return 1
    return 0


def _cmd_trend(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        runs = read_trend(session, limit_runs=args.limit)
    if not runs:
        print("No eval_runs recorded yet (run `copilot-eval run --persist`).")
        return 0
    print("\nEval trend (mean score per run, oldest first):\n")
    for run in runs:
        ts = run["timestamp"]
        print(f"● {ts:%Y-%m-%d %H:%M} run={run['run_id']}")
        for variant, metrics in run["summary"].items():
            parts = ", ".join(f"{m}={v['mean']:.3f}" for m, v in sorted(metrics.items()))
            print(f"    {variant:<12} {parts}")
    print()
    return 0


def _cmd_human_edit(_: argparse.Namespace) -> int:
    with SessionLocal() as session:
        sig = compute_human_edit_signal(session)
    print("\nHuman-edit signal (live, from the review log):")
    if sig.total_reviews == 0:
        print("  No reviewed drafts yet.\n")
        return 0
    print(f"  reviewed drafts : {sig.total_reviews}")
    print(f"  edited          : {sig.edited}")
    print(f"  edit rate       : {sig.edit_rate:.1%}  (lower is better)")
    print(f"  mean similarity : {sig.mean_similarity:.3f}  (1.0 == sent verbatim)\n")
    return 0


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(
        prog="copilot-eval", description="AI Support Copilot eval harness"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="score the golden set and write a report")
    run.add_argument("--variant", choices=["multi_agent", "baseline", "both"], default="both")
    run.add_argument("--persist", action="store_true", help="write results to eval_runs")
    run.add_argument("--baseline-no-kb", action="store_true", help="baseline gets no KB in-context")
    run.add_argument("--no-judge", action="store_true", help="skip ALL LLM-as-judge metrics")
    run.add_argument(
        "--no-ragas",
        action="store_true",
        help="skip only the RAGAS metrics (keep the cheap GEval); use on rate-limited keys",
    )
    run.add_argument("--golden", default=None, help="path to golden_set.yaml")
    run.add_argument("--report-dir", default=None)
    run.add_argument("--limit", type=int, default=0, help="only the first N cases (smoke test)")
    run.set_defaults(func=_cmd_run)

    trend = sub.add_parser("trend", help="show eval scores over time from eval_runs")
    trend.add_argument("--limit", type=int, default=10, help="most recent N runs")
    trend.set_defaults(func=_cmd_trend)

    he = sub.add_parser("human-edit-signal", help="live human-edit rate from the review log")
    he.set_defaults(func=_cmd_human_edit)

    args = parser.parse_args()
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main()
