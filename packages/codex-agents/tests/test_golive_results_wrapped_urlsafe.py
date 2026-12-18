"""URL-safe base64 with real newline wrapping."""
import base64

from tests import test_golive_results as results


class WrappedUrlsafeTests(results.ResultMatrixTests):
    def test_claude_result(self):
        self._check_wrapped_base64('claude', base64.urlsafe_b64encode)

    def test_codex_result(self):
        self._check_wrapped_base64('codex', base64.urlsafe_b64encode)
