"""Exact wrapped surfaces at offsets 0 and 3."""
from tests import test_golive_results as results


class ExactWrappedOffsets03Tests(results.ResultMatrixTests):
    def test_claude_result(self):
        self._check_exact_wrapped_surfaces('claude', (0, 3))

    def test_codex_result(self):
        self._check_exact_wrapped_surfaces('codex', (0, 3))
