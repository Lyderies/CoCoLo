"""D1717 R-REAL-1..3: the real-container test helpers use the import-time Podman environment and fail loudly. No Podman."""
from __future__ import annotations

import json
import os
import subprocess
import unittest
from unittest import mock

from tests import real_probe


def completed(code, out="", err=""):
    return subprocess.CompletedProcess(["podman"], code, out, err)


class PodmanEnvironmentTests(unittest.TestCase):
    def test_R_REAL_1_a_drifted_environment_still_passes_the_import_snapshot(self):
        seen = {}

        def fake_run(command, **kwargs):
            seen["command"], seen["env"] = command, kwargs.get("env")
            return completed(0)

        snapshot = {"HOME": "/account/home", "TMPDIR": "/account/tmp"}
        with mock.patch.object(real_probe, "_IMPORT_PODMAN_ENVIRONMENT", snapshot), \
                mock.patch.dict(os.environ, {"HOME": "/fixture/home", "TMPDIR": "/fixture/tmp", "CONTAINER_HOST": "x"}), \
                mock.patch.object(subprocess, "run", fake_run):
            real_probe.podman("/usr/bin/podman", "ps")
        self.assertEqual(["/usr/bin/podman", "ps"], seen["command"])
        self.assertEqual("/account/home", seen["env"]["HOME"])
        self.assertEqual("/account/tmp", seen["env"]["TMPDIR"])
        self.assertNotIn("CONTAINER_HOST", seen["env"])


class FailLoudlyTests(unittest.TestCase):
    CONNECT = "Cannot connect to Podman. Please verify your connection to the Linux system"

    def test_R_REAL_2_cleanup_raises_when_the_listing_fails(self):
        removed = []

        def call(*args, timeout=60):
            removed.append(args)
            return completed(125, "", self.CONNECT)

        with self.assertRaises(real_probe.PodmanFailed) as caught:
            real_probe.remove_labelled_containers(call, "l", "p")
        self.assertIn("Cannot connect", str(caught.exception))
        self.assertEqual(1, len(removed))

    def test_R_REAL_2_cleanup_removes_only_its_own_labelled_containers_and_raises_on_a_failed_remove(self):
        rows = [{"Names": ["cocolo-test-a"], "Labels": {"l": "p"}}, {"Names": ["cocolo-test-b"], "Labels": {"l": "other"}},
                {"Names": ["owners"], "Labels": {"l": "p"}}]
        calls = []

        def call(*args, timeout=60):
            calls.append(args)
            return completed(0, json.dumps(rows)) if args[0] == "ps" else completed(0)

        real_probe.remove_labelled_containers(call, "l", "p")
        self.assertEqual([("rm", "--force", "--time=0", "cocolo-test-a")], [c for c in calls if c[0] == "rm"])

        def failing(*args, timeout=60):
            return completed(0, json.dumps(rows)) if args[0] == "ps" else completed(125, "", self.CONNECT)

        with self.assertRaises(real_probe.PodmanFailed):
            real_probe.remove_labelled_containers(failing, "l", "p")

    def test_R_REAL_2_status_raises_on_a_connection_failure_but_no_such_container_is_absent(self):
        def call_for(result):
            return lambda *args, timeout=60: result

        with self.assertRaises(real_probe.PodmanFailed):
            real_probe.container_status(call_for(completed(125, "", self.CONNECT)), "c")
        self.assertEqual("absent", real_probe.container_status(
            call_for(completed(125, "", "Error: no such container c")), "c"))
        self.assertEqual("running", real_probe.container_status(call_for(completed(0, "running\n")), "c"))


if __name__ == "__main__":
    unittest.main()
