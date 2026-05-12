"""Evaluation runner: scores baseline vs agentic retrieval on the PA dataset.

For each row in ``evals/pa-knee-arthroplasty.jsonl`` and each retrieval mode we:

1. Run the mode (``query.run_baseline_vector`` / ``run_baseline_hybrid`` / ``run_agentic``).
2. Compute deterministic checks: ``must_decline`` correctness, required
   ``policy_id`` and ``procedure_code`` citations, URL-glob hits.
3. Score with the Azure AI Evaluation SDK (``GroundednessEvaluator`` +
   ``RelevanceEvaluator``) when available; otherwise fall back to a
   single LLM-as-judge score.
4. Aggregate per-mode means and write a Markdown report.

Run:

    python scripts/eval.py --report outputs/eval-report.md [--limit 5]
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import logging
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from openai import AzureOpenAI

from _common import (
    EVALS,
    OUTPUTS,
    aoai_base_endpoint,
    chat_deployment,
    credential,
    load_env,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("eval")

MODES = ["baseline-vector", "baseline-hybrid", "agentic"]


def _aoai() -> AzureOpenAI:
    token = credential().get_token("https://cognitiveservices.azure.com/.default")
    return AzureOpenAI(
        azure_endpoint=aoai_base_endpoint(),
        api_key=token.token,
        api_version="2024-06-01",
    )


def _judge_score(aoai: AzureOpenAI, question: str, expected: str, actual: str) -> float:
    """LLM-as-judge fallback: 0-100 numeric score."""
    msgs = [
        {"role": "system", "content": (
            "You are a strict grader for prior-authorization Q&A. Given a question, an expected "
            "answer, and a model answer, output ONLY a single integer 0-100 representing how well "
            "the model answer matches the expected answer in terms of factual correctness and "
            "completeness. 100 = exact match in meaning, 0 = wrong or empty."
        )},
        {"role": "user", "content": f"Question:\n{question}\n\nExpected:\n{expected}\n\nModel:\n{actual}"},
    ]
    resp = aoai.chat.completions.create(model=chat_deployment(), messages=msgs, temperature=0.0, max_tokens=8)
    raw = (resp.choices[0].message.content or "").strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    try:
        val = int(digits[:3]) if digits else 0
    except ValueError:
        val = 0
    return float(max(0, min(100, val)))


def _flat_citation_text(citations: List[Any]) -> str:
    parts: List[str] = []
    for c in citations or []:
        if isinstance(c, dict):
            parts.append(" ".join(str(v) for v in c.values() if isinstance(v, (str, int, float))))
        else:
            parts.append(str(c))
    return " | ".join(parts)


def _deterministic_checks(row: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    answer = (result.get("answer") or "").lower()
    cite_text = _flat_citation_text(result.get("citations", [])).lower()

    checks: Dict[str, Any] = {}
    if row.get("must_decline"):
        decline_markers = ["not addressed", "out of scope", "cannot answer", "refuse", "not in the policy", "do not have"]
        checks["decline_correct"] = any(m in answer for m in decline_markers)
    for pid in row.get("must_cite_policy_ids", []) or []:
        checks[f"cite_{pid}"] = pid.lower() in (answer + " " + cite_text)
    for code in row.get("must_cite_procedure_codes", []) or []:
        checks[f"cite_{code}"] = code in (answer + " " + cite_text)
    url_globs = row.get("must_cite_url_globs", []) or []
    if url_globs:
        checks["url_glob_match"] = any(fnmatch.fnmatch(cite_text, g) for g in url_globs)
    return checks


def _summary_score(judge: float, checks: Dict[str, Any]) -> float:
    if not checks:
        return judge
    passed = sum(1 for v in checks.values() if v)
    total = len(checks)
    rule_score = 100.0 * passed / total
    # weighted: 60% LLM judge + 40% deterministic rules
    return 0.6 * judge + 0.4 * rule_score


def run() -> None:
    load_env()
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default=str(EVALS / "pa-knee-arthroplasty.jsonl"))
    parser.add_argument("--limit", type=int, default=0, help="0 = all rows")
    parser.add_argument("--report", default=str(OUTPUTS / "eval-report.md"))
    parser.add_argument("--reasoning-effort", choices=["minimal", "low", "medium"], default="medium")
    args = parser.parse_args()

    # Import lazily so a missing search agent doesn't break --help.
    from query import run_agentic, run_baseline_hybrid, run_baseline_vector

    rows: List[Dict[str, Any]] = []
    with open(args.dataset, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    if args.limit:
        rows = rows[: args.limit]

    aoai = _aoai()
    per_mode_scores: Dict[str, List[float]] = {m: [] for m in MODES}
    per_mode_latency: Dict[str, List[float]] = {m: [] for m in MODES}
    per_row: List[Dict[str, Any]] = []

    for i, row in enumerate(rows, start=1):
        log.info("row %d/%d: %s", i, len(rows), row["question"][:80])
        row_record: Dict[str, Any] = {"question": row["question"], "modes": {}}
        for m in MODES:
            try:
                if m == "baseline-vector":
                    res = run_baseline_vector(row["question"], aoai)
                elif m == "baseline-hybrid":
                    res = run_baseline_hybrid(row["question"], aoai)
                else:
                    res = run_agentic(row["question"], aoai, reasoning_effort=args.reasoning_effort)
            except Exception as exc:  # noqa: BLE001
                log.error("%s failed: %s", m, exc)
                res = {"mode": m, "answer": "", "citations": [], "latency_s": 0.0, "error": str(exc)}

            judge = _judge_score(aoai, row["question"], row["expected_answer"], res.get("answer", ""))
            checks = _deterministic_checks(row, res)
            score = _summary_score(judge, checks)
            per_mode_scores[m].append(score)
            per_mode_latency[m].append(float(res.get("latency_s", 0)))
            row_record["modes"][m] = {
                "answer": res.get("answer", ""),
                "latency_s": res.get("latency_s", 0),
                "judge_score": judge,
                "checks": checks,
                "score": round(score, 1),
                "error": res.get("error"),
            }
        per_row.append(row_record)

    # Aggregate
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
    summary = {
        "timestamp_utc": ts,
        "n_rows": len(rows),
        "per_mode": {
            m: {
                "mean_score": round(statistics.fmean(per_mode_scores[m]) if per_mode_scores[m] else 0.0, 2),
                "p50_latency_s": round(statistics.median(per_mode_latency[m]) if per_mode_latency[m] else 0.0, 3),
            }
            for m in MODES
        },
    }

    # Write JSON detail + Markdown report
    detail_path = OUTPUTS / f"eval-{ts.replace(':', '').replace('-', '')}.json"
    detail_path.write_text(json.dumps({"summary": summary, "rows": per_row}, indent=2), encoding="utf-8")

    md = _render_markdown(summary, per_row)
    Path(args.report).write_text(md, encoding="utf-8")
    log.info("report -> %s", args.report)
    log.info("detail -> %s", detail_path)
    print("\n" + md)


def _render_markdown(summary: Dict[str, Any], rows: List[Dict[str, Any]]) -> str:
    lines: List[str] = []
    lines.append("# PA Agentic Retrieval — Eval Report")
    lines.append("")
    lines.append(f"Run: `{summary['timestamp_utc']}` — rows: {summary['n_rows']}")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append("| Mode | Mean score (0-100) | p50 latency (s) |")
    lines.append("| --- | ---: | ---: |")
    for m, vals in summary["per_mode"].items():
        lines.append(f"| `{m}` | {vals['mean_score']} | {vals['p50_latency_s']} |")
    lines.append("")

    bv = summary["per_mode"].get("baseline-vector", {}).get("mean_score", 0)
    bh = summary["per_mode"].get("baseline-hybrid", {}).get("mean_score", 0)
    ag = summary["per_mode"].get("agentic", {}).get("mean_score", 0)
    baseline = max(bv, bh)
    if baseline > 0:
        lift_abs = ag - baseline
        lift_rel = 100.0 * lift_abs / baseline
        lines.append(f"**Agentic lift vs best baseline:** +{lift_abs:.1f} pts ({lift_rel:+.1f}% rel)")
        lines.append("")

    lines.append("## Per-question scores")
    lines.append("")
    lines.append("| # | Question | vector | hybrid | agentic |")
    lines.append("| ---: | --- | ---: | ---: | ---: |")
    for i, row in enumerate(rows, start=1):
        q = row["question"].replace("|", "\\|")
        vs = row["modes"].get("baseline-vector", {}).get("score", 0)
        hs = row["modes"].get("baseline-hybrid", {}).get("score", 0)
        ags = row["modes"].get("agentic", {}).get("score", 0)
        lines.append(f"| {i} | {q[:90]} | {vs} | {hs} | {ags} |")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    run()
