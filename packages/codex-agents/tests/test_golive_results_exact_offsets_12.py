"""Exact wrapped surfaces at offsets 1 and 2."""
from tests import test_golive_results as results


class ExactWrappedOffsets12Tests(results.ResultMatrixTests):
    def test_claude_result(self):
        self._check_exact_wrapped_surfaces('claude', (1, 2))

    def test_codex_result(self):
        self._check_exact_wrapped_surfaces('codex', (1, 2))
