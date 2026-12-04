"""The S20 fake-only hard limit must survive test-runner child environments."""

from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import parallel_tests  # noqa: E402
from test_framework import requirements  # noqa: E402


class FakeOnlyTests(unittest.TestCase):
    @requirements("S20-9")
    def test_runner_preserves_skip_without_provider_environment(self):
        with mock.patch.dict(
            "os.environ", {"COCOLO_SKIP_REAL_PODMAN": "1", "OPENAI_API_KEY": "fake-secret"}, clear=True
        ):
            environment = parallel_tests.worker_environment()
        self.assertEqual("1", environment.get("COCOLO_SKIP_REAL_PODMAN"))
        self.assertNotIn("OPENAI_API_KEY", environment)

    @requirements("S20-1", "S20-8")
    def test_linux_probe_resolves_only_local_digest_without_pull(self):
        import linux_limits_check as llc
        from types import SimpleNamespace

        self.assertTrue(hasattr(llc, "pinned_local_image"), "S20 Linux probe pinning missing")
        calls = []
        reference = "docker.io/library/python@sha256:" + "c" * 64

        def runner(args, timeout):
            calls.append(args)
            return SimpleNamespace(returncode=0, stdout='[{"RepoDigests":["' + reference + '"]}]')

        self.assertEqual(reference, llc.pinned_local_image(runner, "python:3.12-slim"))
        self.assertEqual([["image", "inspect", "--format=json", "python:3.12-slim"]], calls)
        self.assertEqual(reference, llc.pinned_local_image(runner, reference))
        self.assertEqual(1, len(calls))
        for value in ("[]", "bad json", '[{"RepoDigests":["tag:only"]}]'):
            with self.assertRaises(RuntimeError):
                llc.pinned_local_image(
                    lambda args, timeout: SimpleNamespace(returncode=0, stdout=value), "img:tag"
                )
