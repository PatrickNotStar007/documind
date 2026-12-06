"""Run the deterministic evaluation set (marker ``eval``)."""

from __future__ import annotations

import pytest

from tests.evaluation.harness import EvalCase, load_eval_cases, run_case

pytestmark = pytest.mark.eval

CASES = load_eval_cases()


@pytest.mark.parametrize("case", CASES, ids=[case.id for case in CASES])
async def test_eval_case(case: EvalCase) -> None:
    result = await run_case(case)

    assert result.passed, "\n".join(result.failures)
