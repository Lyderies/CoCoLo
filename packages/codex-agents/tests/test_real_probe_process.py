"""D1721 R-REAL-5, scenario layer: the one real-process check split out of test_real_probe_helpers (a unit module starts no
process). A hanging engine inspect is ended by a real timeout on a real child. No Podman."""
from __future__ import annotations

import subprocess
import time
import unittest
from unittest import mock

from tests import real_probe


def completed(code, out="", err=""):
    return subprocess.CompletedProcess(["podman"], code, out, err)


class EvidenceRunnerProcessTests(unittest.TestCase):
    def test_R_REAL_5_a_hanging_inspect_delays_the_forwarded_command_by_at_most_two_seconds(self):
        from codex_agents import container_runtime as cr
        forwarded = {}

        def fake(self, args, timeout):
            if args[0] == "container":  # the engine hangs: the real timeout enforcement ends the wait
                subprocess.run(["/bin/sleep", "30"], timeout=timeout)
            forwarded.setdefault(args[0], time.monotonic())
            return completed(0)

        client = real_probe.runner("/nonexistent/podman", evidence=lambda line: None)
        with mock.patch.object(cr.SubprocessPodman, "__call__", fake):
            began = time.monotonic()
            client(["rm", "--force", "cocolo-test-hang"], 60)
        self.assertLessEqual(forwarded["rm"] - began, 2.5)  # the 2 s bound plus scheduling; was 30 s


if __name__ == "__main__":
    unittest.main()
