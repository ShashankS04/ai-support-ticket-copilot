"""Report aggregation + rendering (pure, unit-testable).

Turns a flat list of per-(case, variant, metric) scores into per-metric means, the
baseline→multi-agent delta table, and PASS/FAIL against the PRD §7 targets. Rendering is
plain text for the console and Markdown for the persisted report file.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.eval import (
    BASELINE,
    MULTI_AGENT,
    RETRIEVAL_METRICS,
    SHARED_METRICS,
    TARGETS,
)


@dataclass
class MetricResult:
    case_id: str
    variant: str
    metric: str
    score: float | None
    expected: Any = None
    actual: Any = None


# Stable display order for report rows.
_METRIC_ORDER = list(SHARED_METRICS) + list(RETRIEVAL_METRICS)


def summarize(results: list[MetricResult]) -> dict[str, dict[str, dict[str, float]]]:
    """{variant: {metric: {"mean": x, "n": k}}} over non-None scores."""
    buckets: dict[str, dict[str, list[float]]] = {}
    for r in results:
        if r.score is None:
            continue
        buckets.setdefault(r.variant, {}).setdefault(r.metric, []).append(r.score)
    out: dict[str, dict[str, dict[str, float]]] = {}
    for variant, metrics in buckets.items():
        out[variant] = {
            m: {"mean": sum(v) / len(v), "n": len(v)} for m, v in metrics.items()
        }
    return out


def _ordered_metrics(summary: dict) -> list[str]:
    present = {m for v in summary.values() for m in v}
    ordered = [m for m in _METRIC_ORDER if m in present]
    ordered += sorted(present - set(ordered))
    return ordered


def deltas(summary: dict) -> dict[str, float]:
    """multi_agent − baseline for every metric both variants scored."""
    ma = summary.get(MULTI_AGENT, {})
    base = summary.get(BASELINE, {})
    return {
        m: ma[m]["mean"] - base[m]["mean"]
        for m in ma
        if m in base
    }


def gate_status(summary: dict) -> dict[str, dict[str, Any]]:
    """PASS/FAIL of the multi-agent variant vs PRD §7 targets."""
    ma = summary.get(MULTI_AGENT, {})
    status: dict[str, dict[str, Any]] = {}
    for metric, target in TARGETS.items():
        if metric in ma:
            mean = ma[metric]["mean"]
            status[metric] = {"target": target, "mean": mean, "pass": mean >= target}
    return status


def _fmt(x: float | None) -> str:
    return "  —  " if x is None else f"{x:6.3f}"


def render_console(summary: dict) -> str:
    metrics = _ordered_metrics(summary)
    ma, base = summary.get(MULTI_AGENT, {}), summary.get(BASELINE, {})
    d = deltas(summary)
    lines = ["", "Eval results (mean score, 0-1):", ""]
    lines.append(f"  {'metric':<20} {'multi_agent':>12} {'baseline':>10} {'delta':>8}  n")
    lines.append(f"  {'-'*20} {'-'*12} {'-'*10} {'-'*8}  {'-'*3}")
    for m in metrics:
        ma_mean = ma.get(m, {}).get("mean")
        base_mean = base.get(m, {}).get("mean")
        delta = d.get(m)
        n = ma.get(m, {}).get("n") or base.get(m, {}).get("n") or 0
        delta_s = "  —  " if delta is None else f"{delta:+6.3f}"
        lines.append(f"  {m:<20} {_fmt(ma_mean):>12} {_fmt(base_mean):>10} {delta_s:>8}  {n}")

    gates = gate_status(summary)
    if gates:
        lines += ["", "PRD §7 gates (multi-agent):"]
        for m, g in gates.items():
            mark = "PASS" if g["pass"] else "FAIL"
            lines.append(f"  [{mark}] {m:<20} {g['mean']:.3f}  (target ≥ {g['target']:.2f})")
    lines.append("")
    return "\n".join(lines)


def render_markdown(summary: dict, *, taxonomy_version: int, timestamp: str) -> str:
    metrics = _ordered_metrics(summary)
    ma, base = summary.get(MULTI_AGENT, {}), summary.get(BASELINE, {})
    d = deltas(summary)
    out = [
        f"# Eval report — {timestamp}",
        "",
        f"- Taxonomy version: **{taxonomy_version}**",
        f"- Variants: {', '.join(summary.keys())}",
        "",
        "## Scores (mean, 0-1)",
        "",
        "| Metric | multi_agent | baseline | Δ (delta) | n |",
        "|---|---|---|---|---|",
    ]
    for m in metrics:
        ma_mean = ma.get(m, {}).get("mean")
        base_mean = base.get(m, {}).get("mean")
        delta = d.get(m)
        n = ma.get(m, {}).get("n") or base.get(m, {}).get("n") or 0
        ma_s = "—" if ma_mean is None else f"{ma_mean:.3f}"
        base_s = "—" if base_mean is None else f"{base_mean:.3f}"
        delta_s = "—" if delta is None else f"{delta:+.3f}"
        out.append(f"| {m} | {ma_s} | {base_s} | {delta_s} | {n} |")

    gates = gate_status(summary)
    if gates:
        out += [
            "",
            "## PRD §7 gates (multi-agent)",
            "",
            "| Metric | Mean | Target | Result |",
            "|---|---|---|---|",
        ]
        for m, g in gates.items():
            result = "✅ PASS" if g["pass"] else "❌ FAIL"
            out.append(f"| {m} | {g['mean']:.3f} | ≥ {g['target']:.2f} | {result} |")
    out.append("")
    return "\n".join(out)
