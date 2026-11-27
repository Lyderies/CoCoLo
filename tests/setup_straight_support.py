"""Shared helpers of the straight set-up tests (split by test class, decision 423 precedent; see test_setup_straight*.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_update_support import REGISTERED, SetupUpdateSupport  # noqa: E402


class SetupStraightSupport(SetupUpdateSupport):
    shared_pycache = True  # TESTSPEED-2: one bytecode cache for the interpreters the wizard and installer start

    def to_fresh_choice(self, **env):
        project, checks = self.make_project()
        self.attest_count = self.base / "attest.count"
        self.start(project, {**REGISTERED, "FAKE_ATTEST": str(self.attest_count), **env})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Path to operational-checks.json")  # S4 / verifier: a needed input stays asked
        self.send(f"{checks}\r")
        self.expect("Set up (recommended)")
        return project

    def straight_set_up(self, **env):
        project = self.to_fresh_choice(**env)
        self.send("\r")  # Set up
        self.expect("Codex children")
        self.send(" \r")  # Codex children off (a provider choice stays asked)
        self.expect("Looks right")
        self.send("\r")
        self.expect("Commit now")
        self.send("\r")
        self.expect("Not now")  # E1 (decision 112 A): the login-start question, once
        self.send("\x1b[B\r")  # Not now
        code = self.finish(timeout=90)
        return project, code, self.plain(self.transcript)

    def set_up_to_commit(self, **env):
        project = self.to_fresh_choice(**env)
        self.send("\r")  # Set up
        self.expect("Codex children")
        self.send(" \r")
        self.expect("Looks right")
        self.send("\r")
        self.expect("Commit now")
        return project

    # S4-3: an update skips the attestation when every enabled provider's current account is attested.

    ATTESTED = '{"ready": true, "collector_runtime_version": "0.0.0", "provider_attestations": ' \
               '{"codex": {"state": "missing"}, "claude": {"state": "present"}}}'
    MISSING = ATTESTED.replace('"claude": {"state": "present"}', '"claude": {"state": "missing"}')
    OBSERVED = '{"ready": true, "provider": "claude"}'

    def walk_through_to_billing(self, env):
        """Configure, walk through every step, as far as the billing step's own question."""
        project = self.installed()
        self.attest_count = self.base / "attest.count"
        self.start(project, {**REGISTERED, "FAKE_ATTEST": str(self.attest_count), "FAKE_OBSERVE": self.OBSERVED, **env})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # Configure
        self.expect("Update the install and walk through every step")
        self.send("\x1b[B\r")
        for wait in ("Continue", "Keep the existing configuration", "Install now", "Continue", "Register now", "Continue"):
            if wait == "Continue" and "Register now" in self.plain(self.transcript):  # E1 (decision 112 A)
                self.expect("Not now", timeout=60)  # the login-start question, once
                self.send("\x1b[B\r")  # Not now
            self.expect(wait, timeout=60)
            self.send("\r")
        self.expect("Keep the current signature", timeout=90)
