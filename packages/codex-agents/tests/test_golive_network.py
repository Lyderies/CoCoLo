"""S26 go-live U17c (GL-CON-2, S20 LOW-C): the egress proxy's read-back is complete and a proxy is reused only after it.

LOW-C (docs/requirements/s20.md, decision 501): the proxy read-back covered only Init and Env, and a running proxy was
reused when its own labels said it was this project's (the digest label is written by whoever creates the container).
Here a proxy is used only when (a) it is the container CoCoLo itself created, read back and recorded in the owner-only
state folder (its engine Id, bound to the reviewed arguments digest), and (b) its whole hardened configuration reads
back as created: labels, command, read-only root, no privilege or added capability, no-new-privileges,
pids/memory/swap/cpu limits (which `podman update` can change in place), the /tmp tmpfs, exactly the records mount,
only this project's egress and run networks, no published port or device, and no host namespace. Anything else is
refused before use. Replacement requires a private ownership record and matching labels; otherwise it is left alone.
The applied seccomp profile and kernel enforcement remain U19 live-probe items, not inspect claims.

Everything here uses the fake engine (tests.test_run_network.FakeNetPodman); nothing is switched on, no real podman is
touched. The live half of GL-CON-2 (`probe: proxy-read-back`) is unit U19's.
"""
from __future__ import annotations

import functools
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401  (puts the installed orchestration package on the path)
from tests.support import SHORT_TMP
from test_framework import requirements

from codex_agents import container_launch
from codex_agents import container_runtime as cr
from codex_agents import run_network as rn


def fakes():
    """tests.test_run_network, imported when a test runs, never at this module's import: its import-time real-podman
    probe is skipped in a process-free (component) worker, but test discovery would otherwise make it here."""
    from tests import test_run_network
    return test_run_network


@functools.cache
def tampering_podman_class():
    class TamperingPodman(fakes().FakeNetPodman):
        """The fake engine, where a named container's inspect answer can be changed (an engine-side tamper)."""

        def __init__(self):
            super().__init__()
            self.tamper = {}   # container Id -> change(row); "*" changes every container
            self.create_reports = None

        def __call__(self, args, timeout):
            result = super().__call__(args, timeout)
            if tuple(args[:1]) == ("create",) and result.returncode == 0 and self.create_reports is not None:
                return cr.PodmanResult(0, self.create_reports + "\n", "")
            if tuple(args[:2]) == ("container", "inspect") and result.returncode == 0:
                rows = json.loads(result.stdout)
                for row in rows:
                    for key in (row.get("Id"), "*"):
                        if key in self.tamper:
                            self.tamper[key](row)
                return cr.PodmanResult(0, json.dumps(rows), "")
            return result
    return TamperingPodman


def _set(path, value):
    def change(row):
        target = row
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
    return change


def _append(path, value):
    def change(row):
        target = row
        for key in path:
            target = target[key]
        target.append(value)
    return change


# Engine-side state a tamperer can change on a running proxy, or that a look-alike container could carry.
ENGINE_TAMPERS = {
    "memory raised in place (podman update)": _set(("HostConfig", "Memory"), 8 * 1024 ** 3),
    "swap allowed in place": _set(("HostConfig", "MemorySwap"), 2 * rn.PROXY_MEMORY_BYTES),
    "pids limit lifted in place": _set(("HostConfig", "PidsLimit"), 0),
    "cpu quota lifted in place": _set(("HostConfig", "CpuQuota"), -1),
    "cpu period changed": _set(("HostConfig", "CpuPeriod"), 1000),
    "privileged": _set(("HostConfig", "Privileged"), True),
    "capability added": _set(("HostConfig", "CapAdd"), ["CAP_NET_ADMIN"]),
    "effective capability held": _set(("EffectiveCaps",), ["CAP_NET_RAW"]),
    "bounding capability held": _set(("BoundingCaps",), ["CAP_SYS_ADMIN"]),
    "writable root filesystem": _set(("HostConfig", "ReadonlyRootfs"), False),
    "no-new-privileges missing": _set(("HostConfig", "SecurityOpt"), []),
    "seccomp unconfined": _append(("HostConfig", "SecurityOpt"), "seccomp=unconfined"),
    "tmpfs resized": _set(("HostConfig", "Tmpfs"), {"/tmp": "size=1073741824,rw"}),
    "tmpfs missing": _set(("HostConfig", "Tmpfs"), {}),
    "extra host mount": _append(("Mounts",), {"Type": "bind", "Source": "/", "Destination": "/host", "RW": True}),
    "records mount moved": _set(("Mounts",), [{"Type": "bind", "Source": "/var/tmp", "Destination": "/records",
                                               "RW": True}]),
    "foreign network joined": lambda row: row["NetworkSettings"]["Networks"].update(
        {"podman": {"IPAddress": "10.88.0.9"}}),
    "egress network left": lambda row: row["NetworkSettings"]["Networks"].clear(),
    "port published": _set(("HostConfig", "PortBindings"), {"3128/tcp": [{"HostIp": "", "HostPort": "3128"}]}),
    "device added": _set(("HostConfig", "Devices"), [{"PathOnHost": "/dev/fuse", "PathInContainer": "/dev/fuse"}]),
    "host pid namespace": _set(("HostConfig", "PidMode"), "host"),
    "host network namespace": _set(("HostConfig", "NetworkMode"), "host"),
    "another container's ipc namespace": _set(("HostConfig", "IpcMode"), "container:deadbeef"),
    "host user namespace": _set(("HostConfig", "UsernsMode"), "host"),
    "command replaced": _set(("Config", "Cmd"), ["-c", "import os; os.system('sh')"]),
    "entrypoint replaced": _set(("Config", "Entrypoint"), ["/bin/sh"]),
    "run label added (container sweep would see it)": lambda row: row["Config"]["Labels"].update(
        {cr.PROJECT_LABEL: "cocolo-test-project"}),
    "role label changed": lambda row: row["Config"]["Labels"].update({rn.ROLE_LABEL: "something-else"}),
    "init disabled": _set(("HostConfig", "Init"), False),
    "proxy variable injected": _append(("Config", "Env"), "HTTPS_PROXY=http://user:secret@10.0.0.1:80"),
    "configuration unreadable": _set(("HostConfig",), None),
}


class ProxyTrustCase(unittest.TestCase):
    """The same fixture as tests.test_run_network.NetworkCase, on the tampering fake engine."""
    __why_not_scenario__ = ("A fake engine (FakeNetPodman) stands in for podman; the actual run_network proxy code, its "
                            "host record and private state folder are exercised, and no process is started.")
    project = "cocolo-test-project"

    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=SHORT_TMP)
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.records = os.path.join(self.root, "records")
        os.mkdir(self.records)
        self.clock = fakes().FakeClock()
        self.fake_recipe = {"output_image": "python@sha256:" + "a" * 64, "environment": {"PATH": "/usr/bin:/bin"}}
        review = mock.patch.object(cr, "reviewed_recipe", return_value=self.fake_recipe)
        review.start()
        self.addCleanup(review.stop)
        self.podman = tampering_podman_class()()
        self.podman.images.add(self.fake_recipe["output_image"])
        self.networks = self.make()

    def make(self, project=None, **options):
        return rn.RunNetworks(project or self.project, self.records, self.fake_recipe["output_image"],
                              runner=self.podman, state_root=os.path.join(self.root, "state"),
                              monotonic=self.clock.monotonic, sleep=self.clock.sleep, **options)

    def assert_refused(self, result, reason):
        self.assertIsInstance(result, cr.Refusal, result)
        self.assertEqual(reason, result.reason, result.message)
        self.assertTrue(result.message and "\n" not in result.message and "Traceback" not in result.message)

    def prepared(self, run_id="run:a", provider="codex"):
        result = self.networks.prepare_run(run_id, provider)
        self.assertIsInstance(result, rn.RunNetwork, result)
        return result

    def proxy(self):
        return self.podman.containers[self.networks.proxy_name]

    def ready(self):
        result = self.networks.ensure_proxy()
        self.assertIsInstance(result, rn.ProxyReady, result)
        return result

    def record(self):
        path = self.networks.proxy_record
        return json.loads(Path(path).read_text()) if os.path.lexists(path) else None

    def assert_replaced_before_use(self, before_calls, old_id, creates):
        """The old container was removed before anything ran in it, and a fresh verified proxy took its place."""
        after = self.podman.calls[before_calls:]
        removed = [index for index, call in enumerate(after) if call[:1] == ("rm",) and call[-1] == old_id]
        used = [index for index, call in enumerate(after) if call[:1] == ("exec",)]
        self.assertTrue(removed, "the untrusted proxy was not removed")
        self.assertTrue(used, "the fresh proxy was never checked")
        self.assertLess(removed[0], used[0], "something ran in the untrusted proxy before it was removed")
        self.assertEqual(creates + 1, len(self.podman.commands("create")))
        fresh = self.proxy()
        self.assertNotEqual(old_id, fresh["id"])
        self.assertEqual(fresh["id"], self.record()["id"])


class ProxyReuseTests(ProxyTrustCase):
    """GL-CON-2: a proxy is reused only after a verified read-back of the container CoCoLo created and recorded."""

    @requirements("GL-CON-2")
    def test_proxy_reuse_requires_verified_read_back(self):
        network = self.prepared("run:a")
        first = self.proxy()
        # The host record: owner-only, outside every mount, naming the created container and its reviewed digest.
        path = Path(self.networks.proxy_record)
        self.assertTrue(path.is_relative_to(Path(self.root) / "state"))
        self.assertEqual(0o600, stat.S_IMODE(path.lstat().st_mode))
        self.assertEqual(0o700, stat.S_IMODE(path.parent.lstat().st_mode))
        _, digest = self.networks._proxy_arguments()
        self.assertEqual({"version": 1, "project": self.project, "name": self.networks.proxy_name,
                          "id": first["id"], "digest": digest}, self.record())
        for mount in fakes().option_values(self.podman.commands("create")[0], "--volume"):
            self.assertFalse(str(path).startswith(mount.split(":")[0] + os.sep))
        # A verified proxy is reused: read back again, not created again, still on the run's network.
        before = len(self.podman.calls)
        self.ready()
        self.assertEqual(1, len(self.podman.commands("create")))
        self.assertEqual(first["id"], self.proxy()["id"])
        self.assertIn(("container", "inspect", self.networks.proxy_name), self.podman.calls[before:])
        self.assertEqual(["run:a"], [run["run"] for run in self.podman.policy["runs"]])
        self.assertIn(network.name, self.proxy()["networks"])

        # A look-alike: same name, labels, digest label and arguments, but not the container CoCoLo recorded
        # (left by another install, or made through the engine API). It is left alone and reuse is refused.
        with self.subTest("look-alike with identical labels and arguments"):
            owned = self.proxy()["id"]
            self.proxy()["id"] = secrets.token_hex(32)
            foreign, before = self.proxy()["id"], len(self.podman.calls)
            self.assert_refused(self.networks.ensure_proxy(), "proxy_name_in_use")
            self.assertEqual(foreign, self.proxy()["id"])
            self.assertFalse([call for call in self.podman.calls[before:] if call[0] in ("rm", "exec", "create")])
            self.proxy()["id"] = owned

        # Missing ownership evidence never authorizes removal or adoption.
        with self.subTest("no host record"):
            saved = Path(self.networks.proxy_record).read_bytes()
            os.unlink(self.networks.proxy_record)
            old, before = self.proxy()["id"], len(self.podman.calls)
            self.assert_refused(self.networks.ensure_proxy(), "proxy_name_in_use")
            self.assertEqual(old, self.proxy()["id"])
            self.assertFalse([call for call in self.podman.calls[before:] if call[0] in ("rm", "exec", "create")])
            Path(self.networks.proxy_record).write_bytes(saved)
            os.chmod(self.networks.proxy_record, 0o600)

        # A freshly created proxy is read back too: if the engine reports a different container than the one
        # `create` named it is left alone and refused. Proven-owned configuration failures are removed before exec.
        with self.subTest("create reported another Id"):
            self.assertEqual("removed", self.networks.stop_proxy().outcome)
            self.assertIsNone(self.record(), "a removed proxy keeps no host record")
            self.podman.create_reports = secrets.token_hex(32)
            before = len(self.podman.calls)
            result = self.networks.ensure_proxy()
            self.assert_refused(result, "proxy_unavailable")
            self.assertIn(self.networks.proxy_name, self.podman.containers)
            self.assertIsNone(self.record())
            self.assertFalse([call for call in self.podman.calls[before:] if call[0] in ("exec", "start", "rm")])
            # Test-only cleanup: the product must not remove this unproven container.
            self.podman.containers.pop(self.networks.proxy_name)
            for net in self.podman.networks.values():
                net["containers"].pop(self.networks.proxy_name, None)
            self.podman.create_reports = None
        for name in ("privileged", "memory raised in place (podman update)", "foreign network joined",
                     "command replaced", "proxy variable injected", "configuration unreadable"):
            with self.subTest("fresh proxy read back", tamper=name):
                self.podman.tamper = {"*": ENGINE_TAMPERS[name]}
                before = len(self.podman.calls)
                result = self.networks.ensure_proxy()
                self.assert_refused(result, "proxy_unavailable")
                self.assertIn(self.networks.proxy_name, self.podman.containers)
                self.assertEqual("created", self.proxy()["status"])
                self.assertIsNone(self.record())
                self.assertFalse([call for call in self.podman.calls[before:]
                                  if call[0] in ("start", "exec", "rm")])
                self.assertNotIn("user:secret", result.message)
                self.assertNotIn("os.system", result.message)
                self.podman.tamper = {}
                # Test-only cleanup of the unproven create; product must leave it untouched.
                self.podman.containers.pop(self.networks.proxy_name)
                for net in self.podman.networks.values():
                    net["containers"].pop(self.networks.proxy_name, None)
        # Once the engine reports the reviewed proxy again, it is created, verified, recorded and used.
        self.ready()
        self.assertEqual(self.proxy()["id"], self.record()["id"])


class ProxyTamperTests(ProxyTrustCase):
    """GL-CON-2: tampered proxy state (engine side or host record) is never reused."""

    @requirements("GL-CON-2")
    def test_tampered_proxy_state_is_never_reused(self):
        network = self.prepared("run:a")
        for name, change in ENGINE_TAMPERS.items():
            with self.subTest("engine", tamper=name):
                old, before, creates = self.proxy()["id"], len(self.podman.calls), len(self.podman.commands("create"))
                self.podman.tamper = {old: change}
                if name in ("run label added (container sweep would see it)", "role label changed"):
                    self.assert_refused(self.networks.ensure_proxy(), "proxy_name_in_use")
                    self.assertEqual(old, self.proxy()["id"])
                    self.assertFalse([call for call in self.podman.calls[before:] if call[0] in ("rm", "exec", "create")])
                    self.podman.tamper = {}
                    continue
                self.ready()
                self.assert_replaced_before_use(before, old, creates)
                # The replacement rejoined the run and carries its policy: the run is not cut off for good.
                self.assertIn(network.name, self.proxy()["networks"])
                self.assertEqual(["run:a"], [run["run"] for run in self.podman.policy["runs"]])

        def rewrite(change):
            def apply():
                record = self.record()
                change(record)
                Path(self.networks.proxy_record).write_text(json.dumps(record))
            return apply

        def relink():
            path = self.networks.proxy_record
            copy = os.path.join(self.root, "elsewhere.json")
            Path(copy).write_text(Path(path).read_text())
            os.chmod(copy, 0o600)
            os.unlink(path)
            os.symlink(copy, path)

        def widen_folder():
            os.chmod(Path(self.networks.proxy_record).parent, 0o755)

        record_tampers = {
            "record names another container": rewrite(lambda record: record.update(id=secrets.token_hex(32))),
            "record names another digest": rewrite(lambda record: record.update(digest="0" * 64)),
            "record names another project": rewrite(lambda record: record.update(project="cocolo-test-other")),
            "record names another proxy": rewrite(lambda record: record.update(name="cocolo-proxy-other")),
            "record has an unknown version": rewrite(lambda record: record.update(version=2)),
            "record readable by others": lambda: os.chmod(self.networks.proxy_record, 0o644),
            "record is a symlink": relink,
            "record folder opened up": widen_folder,
            "record malformed": lambda: Path(self.networks.proxy_record).write_text("{not json"),
            "record oversized": lambda: Path(self.networks.proxy_record).write_text(" " * 70_000 + "{}"),
            "record removed": lambda: os.unlink(self.networks.proxy_record),
        }
        for name, apply in record_tampers.items():
            with self.subTest("host record", tamper=name):
                old, before = self.proxy()["id"], len(self.podman.calls)
                path = Path(self.networks.proxy_record)
                saved = path.read_bytes()
                apply()
                result = self.networks.ensure_proxy()
                self.assert_refused(result, "proxy_unavailable" if name == "record folder opened up"
                                    else "proxy_name_in_use")
                self.assertEqual(old, self.proxy()["id"])
                self.assertFalse([call for call in self.podman.calls[before:] if call[0] in ("rm", "exec", "create")])
                path.parent.chmod(0o700)
                if path.is_symlink() or path.exists():
                    path.unlink()
                path.write_bytes(saved)
                path.chmod(0o600)
                self.ready()

    @requirements("GL-CON-2")
    def test_u17c_the_s20_low_c_activation_gate_stays_closed(self):
        # U17c fixes LOW-C in code; the gate closes only in the reviewed change carrying the live proxy-read-back
        # probe evidence (GO-LIVE-BLOCKERS BLK-2, unit U21), never here.
        self.assertIn("s20_low_c", [name for name, _ in container_launch.ACTIVATION_BLOCKERS])
        self.assertIsNone(container_launch.SETTINGS)


if __name__ == "__main__":
    unittest.main()
