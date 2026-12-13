"""Part 2 of the 0.8.76 split of test_container_runtime.py by test class (decision 528; decisions 423/439/490 precedent): the real-podman class moved verbatim (it runs only where a reviewed local image and podman exist); fakes, helpers and every other class stay in test_container_runtime.py."""
from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
import unittest
import tests.support  # noqa: F401
from tests.support import SHORT_TMP
from tests import real_probe
from test_framework import requirements
from codex_agents import container_runtime as cr
from tests.test_container_runtime import (  # noqa: E402
    PROBE,
    REAL_IMAGE,
    REAL_PODMAN,
    REAL_SKIP_REASON,
)


@unittest.skipIf(REAL_PODMAN is None, REAL_SKIP_REASON)
class RealPodmanTests(unittest.TestCase):
    """Real containers in the existing podman machine. Names and the project label start cocolo-test-."""

    @classmethod
    def setUpClass(cls):
        real_probe.pin_test_engine(cls, REAL_PODMAN)
        cls.host = cr.default_host_files(cr.SubprocessPodman(REAL_PODMAN))
        from linux_limits_check import pinned_local_image
        global REAL_IMAGE
        REAL_IMAGE = pinned_local_image(cr.SubprocessPodman(REAL_PODMAN), REAL_IMAGE)
        cls.review = real_probe.review(cls, cr.SubprocessPodman(REAL_PODMAN), REAL_IMAGE)  # S20: test-only reviewed recipe
        cls.folder = tempfile.mkdtemp(prefix="cocolo-test-", dir=SHORT_TMP)
        cls.seccomp = os.path.join(os.path.realpath(cls.folder), "seccomp.json")
        Path(cls.seccomp).write_bytes((Path(cr.__file__).parent / 'child-seccomp.json').read_bytes())

    @classmethod
    def tearDownClass(cls):
        with contextlib.suppress(OSError):
            os.unlink(cls.seccomp)
            os.rmdir(cls.folder)

    def setUp(self):
        self.project = "cocolo-test-" + secrets.token_hex(4)
        self.runtime = cr.ContainerRuntime(self.project, name_prefix="cocolo-test-", runner=real_probe.runner(REAL_PODMAN),
                                           **self.options())
        folder = tempfile.TemporaryDirectory(prefix="cocolo-test-", dir=SHORT_TMP)
        self.addCleanup(folder.cleanup)
        self.workspace = os.path.realpath(folder.name)
        self.addCleanup(self.remove_test_containers)

    def options(self):
        return real_probe.options(self.review)

    def podman(self, *args, timeout=60):
        return subprocess.run([REAL_PODMAN, *args], capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)

    def remove_test_containers(self):
        """Remove exactly this test's containers: those carrying its own cocolo-test- project label."""
        listing = self.podman("ps", "--all", f"--filter=label={cr.PROJECT_LABEL}={self.project}", "--format=json")
        for row in json.loads(listing.stdout or "[]"):
            name = row["Names"][0]
            if name.startswith("cocolo-test-") and row["Labels"].get(cr.PROJECT_LABEL) == self.project:
                self.podman("rm", "--force", "--time=0", name)

    def spec(self, run_id, command, **changes):
        values = dict(run_id=run_id, image=REAL_IMAGE, command=command, workspace=self.workspace,
                      seccomp_profile=self.seccomp)
        values.update(changes)
        return cr.ContainerSpec(**values)

    def launch(self, spec, runtime=None):
        recorded = []

        def record(identity):
            # The identity is known before the container exists.
            recorded.append((identity, self.podman("container", "exists", identity.name).returncode))

        launched = (runtime or self.runtime).launch(spec, record)
        if recorded:
            self.assertEqual(1, recorded[0][1], "the container existed before its identity was recorded")
        return launched

    def processes_in_host(self, marker):
        """Processes on the podman host (the VM on macOS) whose command line carries the marker."""
        pattern = "[" + marker[0] + "]" + marker[1:]
        if sys.platform == "darwin":
            result = self.podman("machine", "ssh", f"pgrep -f '{pattern}' || true")
        else:
            result = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True, timeout=30)
        return [line for line in result.stdout.split() if line.strip().isdigit()]

    def wait_for(self, predicate, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.2)
        return predicate()

    def test_real_hardened_launch(self):
        """CS-1 and CS-2 on a real container: profile in force, checks pass, the workspace is the only mount."""
        started = time.monotonic()
        launched = self.launch(self.spec("run:hardened", ("python3", "-c", PROBE), workspace_writable=True))
        launch_seconds = time.monotonic() - started
        self.assertTrue(launched.ok, launched)
        checks = dict(launched.checks)
        self.assertEqual("128", checks["pids.max"])
        self.assertEqual("denied", checks["nested user namespace"])
        self.assertTrue(self.wait_for(lambda: os.path.exists(os.path.join(self.workspace, "probe.txt")), 20))
        self.assertTrue(self.wait_for(lambda: self.runtime.gone(launched.identity.name,
                                                                cgroup_path=launched.cgroup_path).gone, 20))
        probe = Path(self.workspace, "probe.txt").read_text()
        self.assertIn("root Read-only file system", probe)
        self.assertIn("uid 1000 gid 1000", probe)
        self.assertIn("interfaces lo\n", probe)
        self.assertIn(f"home {cr.CONTAINER_HOME}", probe)
        self.assertIn("mounts /workspace\n", probe)
        labels = json.loads(self.podman("container", "inspect", launched.identity.name).stdout)[0]["Config"]["Labels"]
        self.assertEqual("run:hardened", labels[cr.RUN_LABEL])
        self.assertEqual(self.project, labels[cr.PROJECT_LABEL])
        stopped = self.runtime.stop(launched.identity.name, cgroup_path=launched.cgroup_path)
        self.assertEqual("gone", stopped.outcome, stopped)
        print(f"\n[CS-1/2 real] launch with checks {launch_seconds:.2f} s; checks {checks}", file=sys.stderr)

    def test_real_internal_network_and_a_non_internal_one_refused(self):
        internal = "cocolo-test-net-" + secrets.token_hex(4)
        external = "cocolo-test-ext-" + secrets.token_hex(4)
        # C4: a per-run network carries its run's labels, or it is refused.
        self.assertEqual(0, self.podman("network", "create", "--internal", f"--label={cr.RUN_LABEL}=run:internal",
                                        f"--label={cr.PROJECT_LABEL}={self.project}", internal).returncode)
        self.assertEqual(0, self.podman("network", "create", external).returncode)

        def remove_networks():
            self.remove_test_containers()
            self.podman("network", "rm", internal)
            self.podman("network", "rm", external)

        self.addCleanup(remove_networks)
        refused = self.launch(self.spec("run:external", ("true",), network=external))
        self.assertIsInstance(refused, cr.Refusal)
        self.assertEqual("network_not_internal", refused.reason)
        launched = self.launch(self.spec("run:internal", ("sleep", "30"), network=internal))
        self.assertTrue(launched.ok, launched)
        networks = json.loads(self.podman("container", "inspect", launched.identity.name).stdout)[0][
            "NetworkSettings"]["Networks"]
        self.assertEqual([internal], list(networks))
        self.assertEqual("gone", self.runtime.stop(launched.identity.name, grace_seconds=1).outcome)

    @requirements("S20-3b", why_not_scenario="A real container in the existing podman machine; no CoCoLo service or CLI boundary is involved.")
    def test_real_init_start_passes_under_the_bundled_profile(self):
        """S20-3b: --init (catatonit) needs signalfd; with the bundled profile the start checks pass and init is running."""
        launched = self.launch(self.spec("run:init", ("python3", "-c", "import time; time.sleep(5)")))
        self.assertTrue(launched.ok, launched)
        inspected = json.loads(self.podman("container", "inspect", launched.identity.name).stdout)[0]
        self.assertIs(True, inspected["HostConfig"]["Init"])
        self.assertTrue(inspected["State"]["Running"])
        self.assertEqual("gone", self.runtime.stop(launched.identity.name, grace_seconds=1).outcome)

    def test_real_start_check_catches_a_missing_limit_and_open_user_namespaces(self):
        class NoPidsLimit(cr.ContainerRuntime):
            def create_arguments(self, spec, identity):
                return [arg for arg in super().create_arguments(spec, identity)
                        if not arg.startswith("--pids-limit")]

        class NoSeccomp(cr.ContainerRuntime):
            def create_arguments(self, spec, identity):
                return [arg for arg in super().create_arguments(spec, identity)
                        if not arg.startswith("--security-opt=seccomp=")]

        for runtime_class, run_id, needle in ((NoPidsLimit, "run:nopids", "pids.max"),
                                              (NoSeccomp, "run:noseccomp", "nested user namespace")):
            with self.subTest(needle):
                runtime = runtime_class(self.project, name_prefix="cocolo-test-",
                                        runner=real_probe.runner(REAL_PODMAN), **self.options())
                marker = Path(self.workspace, run_id.replace(":", "-"))
                result = self.launch(self.spec(run_id, ("touch", "/workspace/" + marker.name),
                                               workspace_writable=True), runtime=runtime)
                self.assertIsInstance(result, cr.Refusal, result)
                self.assertEqual("start_check_failed", result.reason)
                self.assertIn(needle, result.message)
                self.assertEqual("gone", result.cleanup.outcome)
                self.assertEqual(1, self.podman("container", "exists", runtime.identity(run_id).name).returncode)
                self.assertFalse(marker.exists(), "the command ran although the check failed")
                print(f"\n[CS-2 real] refused: {result.message}", file=sys.stderr)

    def test_real_unreachable_podman_is_a_plain_refusal(self):
        runner = real_probe.runner(REAL_PODMAN, global_args=("--url", "unix:///private/tmp/cocolo-test-no.sock"))
        runtime = cr.ContainerRuntime(self.project, name_prefix="cocolo-test-", runner=runner,
                                      host_files=self.host, **self.options())
        result = runtime.sweep_orphans(set())
        self.assertEqual("podman_unavailable", result.refusal.reason)
        launch = runtime.launch(self.spec("run:x", ("true",)), lambda identity: None)
        self.assertEqual("podman_unavailable", launch.reason)
        self.assertEqual("refused", runtime.stop("cocolo-test-x").outcome)
