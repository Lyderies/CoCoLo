"""Owned login isolation and OS writer locks, without real provider access."""

import importlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements
from codex_agents.adapters.claude import ClaudeAdapter
from codex_agents.adapters.codex import CodexAdapter


class LoginTests(unittest.TestCase):
    __why_not_scenario__ = "Temporary login stores and tiny Python lock holders prove OS file-lock behavior; provider transport is fake."

    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec("codex_agents.login_store"), "S20 login store missing")
        self.api = importlib.import_module("codex_agents.login_store")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.owner = self.root / "owner"
        self.owner.mkdir()
        self.store = self.api.LoginStore(self.root / "state", owner_home=self.owner)

    @requirements("S20-4")
    def test_0700_layout_and_both_adapter_login_and_launch_routes(self):
        for adapter in (ClaudeAdapter(), CodexAdapter()):
            login = self.store.login(adapter.provider_id, "primary")
            self.assertEqual(self.root / "state/logins" / adapter.provider_id / "primary", login.path)
            for folder in (self.root / "state", self.root / "state/logins", login.path.parent, login.path):
                self.assertEqual(0o700, folder.stat().st_mode & 0o777)
            plans = []
            lease = self.store.start(
                adapter, "primary", login=True, run=lambda p: plans.append(p) or "handle"
            )
            self.assertEqual("handle", lease.handle)
            self.assertEqual(adapter.container_login_command(), plans[0].command)
            self.assertIsNone(plans[0].mount)  # GL-CON-11: sign-in must also stay outside workloads
            lease.finish(gone=True)
            lease = self.store.start(
                adapter, "primary", request={"prompt": "hello"}, run=lambda p: plans.append(p)
            )
            container_options = {"container_home": login.path} if adapter.provider_id == "codex" else {}
            self.assertEqual(adapter.container_command({"prompt": "hello"}, **container_options), plans[-1].command)
            self.assertNotIn(str(self.owner), str(plans))
            lease.finish(gone=True)

    @requirements("S20-4", "S20-5")
    def test_owner_store_aliases_symlinks_and_names_refused(self):
        for path in (
            self.owner,
            self.owner / ".codex",
            self.owner / ".claude",
            self.owner / ".config",
            self.root,
        ):
            with self.assertRaises(ValueError):
                self.api.LoginStore(path, owner_home=self.owner)
        for name in ("../owner", "/absolute", ".", "a/b", "bad:mount"):
            with self.assertRaises(ValueError):
                self.store.login("codex", name)
        login = self.store.login("codex", "primary")
        login.path.rmdir()
        login.path.symlink_to(self.owner, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.store.login("codex", "primary")

    @requirements("S20-5")
    def test_git_overrides_and_mounts_reach_no_owner_store(self):
        login = self.store.login("codex", "primary")
        env = self.api.child_environment("codex")
        self.assertEqual("/dev/null", env["GIT_CONFIG_GLOBAL"])
        self.assertEqual("/dev/null", env["GIT_CONFIG_SYSTEM"])
        self.assertEqual("file", env["GIT_ALLOW_PROTOCOL"])
        self.assertEqual("0", env["GIT_TERMINAL_PROMPT"])
        config = {
            env[f"GIT_CONFIG_KEY_{i}"]: env[f"GIT_CONFIG_VALUE_{i}"]
            for i in range(int(env["GIT_CONFIG_COUNT"]))
        }
        self.assertEqual("", config["credential.helper"])
        self.assertEqual("never", config["protocol.allow"])
        self.assertEqual("always", config["protocol.file.allow"])
        self.assertEqual((str(login.path), "/var/cocolo-home/.codex", True), self.api.login_mount(login))
        for overrides in (
            {"GIT_CONFIG_GLOBAL": str(self.owner / ".gitconfig")},
            {"SSH_AUTH_SOCK": "/owner/agent"},
        ):
            with self.assertRaises(ValueError):
                self.api.child_environment("codex", overrides)

    @requirements("S20-6")
    def test_second_writer_and_refresh_refused_across_processes_until_gone(self):
        calls = []

        def run(plan):
            return calls.append(plan) or "handle"

        lease = self.store.start(CodexAdapter(), "primary", request={"prompt": "x"}, run=run)
        with self.assertRaises(self.api.LoginBusy):
            self.store.start(CodexAdapter(), "primary", login=True, run=run)
        self.assertEqual(1, len(calls))
        code = """from codex_agents.login_store import LoginStore, LoginBusy
from codex_agents.adapters.codex import CodexAdapter
import sys
try:
 LoginStore(sys.argv[1], owner_home=sys.argv[2]).start(CodexAdapter(), 'primary', login=True, run=lambda p: None)
except LoginBusy:
 sys.exit(17)
sys.exit(1)
"""
        done = subprocess.run(
            [sys.executable, "-B", "-c", code, str(self.root / "state"), str(self.owner)],
            env={"PATH": os.defpath, "PYTHONPATH": str(ORCHESTRATION_ROOT)},
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(17, done.returncode, done.stderr)
        lease.finish(gone=False)
        with self.assertRaises(self.api.LoginBusy):
            self.store.start(CodexAdapter(), "primary", login=True, run=run)
        lease.finish(gone=True)
        second = self.store.start(CodexAdapter(), "primary", login=True, run=run)
        second.finish(gone=True)

    @requirements("S20-6")
    def test_failed_launch_releases_and_different_logins_are_independent(self):
        def fail(plan):
            raise RuntimeError("fake failed before create")

        with self.assertRaises(RuntimeError):
            self.store.start(CodexAdapter(), "primary", login=True, run=fail)
        one = self.store.start(CodexAdapter(), "primary", login=True, run=lambda p: 1)
        two = self.store.start(CodexAdapter(), "other", login=True, run=lambda p: 2)
        one.finish(gone=True)
        two.finish(gone=True)

    @requirements("S20-6")
    def test_parent_crash_does_not_authorize_a_second_writer(self):
        code = """from codex_agents.login_store import LoginStore
from codex_agents.adapters.codex import CodexAdapter
import os, sys
LoginStore(sys.argv[1], owner_home=sys.argv[2]).start(CodexAdapter(), 'crashed', login=True, run=lambda p: 'still-running')
os._exit(0)
"""
        done = subprocess.run(
            [sys.executable, "-B", "-c", code, str(self.root / "state"), str(self.owner)],
            env={"PATH": os.defpath, "PYTHONPATH": str(ORCHESTRATION_ROOT)},
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(0, done.returncode, done.stderr)
        with self.assertRaises(self.api.LoginBusy):
            self.store.start(CodexAdapter(), "crashed", login=True, run=lambda p: "second")

    @requirements("S20-5")
    def test_existing_run_proxy_environment_remains_usable_without_credential_overrides(self):
        proxies = {
            name: "http://10.89.0.2:8765"
            for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")
        }
        proxies.update(
            {"NO_PROXY": "localhost,127.0.0.1,::1", "no_proxy": "localhost,127.0.0.1,::1", "TERM": "dumb"}
        )
        self.assertEqual("dumb", self.api.child_environment("codex", proxies)["TERM"])
        for value in ("file:///owner/.codex", "http://user:password@10.89.0.2:8765", "http://owner:22"):
            with self.assertRaises(ValueError):
                self.api.child_environment("codex", {"HTTP_PROXY": value})

    @requirements("S20-4", "S20-5")
    def test_default_state_layout_allowed_but_case_aliases_of_owner_stores_refused(self):
        state = self.owner / ".local/state/codex-agents"
        state.parent.mkdir(parents=True, mode=0o700)
        store = self.api.LoginStore(state, owner_home=self.owner)
        self.assertEqual(state / "logins/codex/primary", store.login("codex", "primary").path)
        for path in (
            self.owner / ".CODEX",
            self.owner / ".CLAUDE",
            self.owner / ".local/share",
            self.owner / ".local",
        ):
            with self.assertRaises(ValueError):
                self.api.LoginStore(path, owner_home=self.owner)
