"""Run the deterministic answer evaluation and print per-category metrics.

Usage (from ``backend/``)::

    python -m scripts.run_eval
    python -m scripts.run_eval --set tests/evaluation/eval_set.json
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from tests.evaluation.harness import load_eval_cases, run_all, summarize


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the DocuMind answer eval set.")
    parser.add_argument(
        "--set",
        dest="set_path",
        type=Path,
        default=None,
        help="Path to the JSON eval set (defaults to tests/evaluation/eval_set.json).",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    cases = load_eval_cases(args.set_path)
    results = asyncio.run(run_all(cases))
    summary = summarize(results)

    print(f"Eval set: {args.set_path or 'tests/evaluation/eval_set.json'}")
    print(f"{'category':<24} {'passed':>6} {'total':>6}")
    for category in sorted(summary):
        passed, total = summary[category]
        print(f"{category:<24} {passed:>6} {total:>6}")

    failures = [result for result in results if not result.passed]
    if failures:
        print("\nFailures:")
        for result in failures:
            print(f"- {result.case_id}: {'; '.join(result.failures)}")
    passed_total = sum(1 for result in results if result.passed)
    print(f"\nTotal: {passed_total}/{len(results)} passed")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
