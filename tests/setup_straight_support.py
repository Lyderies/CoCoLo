"""Shared helpers of the straight set-up tests (split by test class, decision 423 precedent; see test_setup_straight*.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_update_support import REGISTERED, SetupUpdateSupport  # noqa: E402


class SetupStraightSupport(SetupUpdateSupport):
    # Fresh project means no project install, not a first-use machine. The real
    # legacy-records scenario is deliberately absent (competing roots must refuse).
    established_home_tests = SetupUpdateSupport.established_home_tests | frozenset({
        "test_S4_1_a_fresh_project_offers_set_up_configure_and_quit_and_quit_changes_nothing",
        "test_S4_1_an_installed_project_offers_update_configure_and_quit_and_configure_keeps_the_menu",
        "test_S4_1_quit_on_an_installed_project_changes_nothing_in_it",
        "test_S4_2_a_failed_step_in_set_up_offers_the_retry_menu_and_going_back_leaves_set_up",
        "test_S4_2_declining_the_commit_in_set_up_leaves_the_install_uncommitted",
        "test_S4_2_set_up_asks_only_the_owners_choices_and_installs_everything",
        "test_S4_2_set_up_asks_the_profile_and_the_commands_rule_and_declining_writes_neither",
        "test_S4_3_a_bare_enter_on_a_current_signature_keeps_it",
        "test_S4_3_an_answers_file_skips_a_current_signature_signs_when_not_current_or_when_asked",
        "test_S4_3_an_answers_rerun_signs_for_every_signature_that_is_not_current_and_shows_no_private_value",
        "test_S4_3_an_answers_rerun_signs_for_every_signature_that_is_not_current_part_2",
        "test_S4_3_an_answers_rerun_signs_for_every_signature_that_is_not_current_part_3",
        "test_S4_3_an_update_without_answers_tells_the_owner_how_to_sign_again",
        "test_S4_3_choosing_sign_again_on_a_current_signature_signs",
        "test_S4_3_configure_billing_only_always_runs_the_attestation",
        "test_S4_3_straight_set_up_keeps_a_current_signature_without_signing",
        "test_S4_3_straight_set_up_still_signs_when_the_signature_is_not_current",
        "test_S4_3_the_menus_update_also_skips_billing_when_attested",
        "test_S4_3_the_menus_update_runs_billing_when_one_is_missing",
        "test_S4_3_update_skips_billing_when_attested_and_runs_it_otherwise",
        "test_S4_3_update_skips_billing_when_attested_and_runs_it_otherwise_part_2",
        "test_S4_3_update_skips_billing_when_attested_and_runs_it_otherwise_part_3",
    })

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

    def check_signature_cases(self, wanted):
        """The body of the signature answers-rerun test, run for the named cases only (split in three, decision 751)."""
        # Review 040-screens-r1 MED-1 (owner decisions 36 and 37): an expired or unknown state, a signature of a
        # replaced key (status "missing"), an account with no identity, an unavailable status or an observation
        # that is not ready never count as current, so the answers run signs; the current case skips. Every
        # screen is scanned for a fingerprint, key text or passphrase the status reply carries as a sentinel.
        project, checks = self.make_project()
        sentinels = ("SHA256:SENTINELFINGERPRINT0123456789", "AAAASENTINELKEYTEXT", "sentinel-passphrase-value")
        private = ', "owner_key": {"state": "ok", "fingerprint": "%s", "public_key": "%s", "passphrase": "%s"}' % sentinels

        def reply(claude):
            return self.ATTESTED.replace('"claude": {"state": "present"}', '"claude": {"state": "%s"}' % claude) \
                .replace('"provider_attestations"', '"ignored": 1%s, "provider_attestations"' % private)
        not_ready = '{"ready": false, "provider": "claude"}'
        cases = [("current", reply("present"), self.OBSERVED, 0), ("expired", reply("expired"), self.OBSERVED, 1),
                 ("replaced key", reply("missing"), self.OBSERVED, 1),
                 ("no identity", reply("identity_missing"), self.OBSERVED, 1),
                 ("unavailable", reply("unavailable"), self.OBSERVED, 1),
                 ("observation not ready", reply("present"), not_ready, 1)]
        for name, status, observed, runs in [c for c in cases if c[0] in wanted]:
            with self.subTest(name):
                self.attest_count = self.base / "attest.count"
                self.attest_count.unlink(missing_ok=True)
                (self.base / "status.count").unlink(missing_ok=True)
                code, screen = self.scripted(self.answers_for(project, checks), {"FAKE_STATUS_REPLY": status, "FAKE_OBSERVE": observed})
                self.assertEqual(0, code, screen[-1500:])
                self.assertEqual(runs, self.attested())
                self.assertEqual(runs == 0, "already attested" in screen)
                for value in sentinels:
                    self.assertNotIn(value, screen)
                if runs == 0:  # the owner still sees what they need: why nothing was asked, and how to sign again
                    self.assertIn("no passphrase needed", screen)
                    self.assertIn("billing_sign_again", screen)
                self._reap()

    def check_billing_update_cases(self, wanted):
        """The body of the update-billing test, run for the named cases only (split in three, decision 782)."""
        project = self.installed()
        identity = self.ATTESTED.replace('"claude": {"state": "present"}', '"claude": {"state": "identity_missing"}')
        malformed = '{"ready": true, "collector_runtime_version": "0.0.0", "provider_attestations": []}'
        not_ready = self.ATTESTED.replace('{"ready": true', '{"ready": false', 1)
        cases = [("attested", {"FAKE_STATUS_REPLY": self.ATTESTED, "FAKE_OBSERVE": self.OBSERVED}, 0),
                 ("missing", {"FAKE_STATUS_REPLY": self.MISSING, "FAKE_OBSERVE": self.OBSERVED}, 1),
                 ("identity missing", {"FAKE_STATUS_REPLY": identity, "FAKE_OBSERVE": self.OBSERVED}, 1),
                 ("status malformed", {"FAKE_STATUS_REPLY": malformed, "FAKE_OBSERVE": self.OBSERVED}, 1),
                 ("status not ready", {"FAKE_STATUS_REPLY": not_ready, "FAKE_STATUS_REPLY_FROM": "2",
                                       "FAKE_OBSERVE": self.OBSERVED}, 1),
                 ("observe refused", {"FAKE_STATUS_REPLY": self.ATTESTED}, 1)]
        for name, env, runs in [c for c in cases if c[0] in wanted]:
            with self.subTest(name):
                self.attest_count = self.base / "attest.count"
                self.attest_count.unlink(missing_ok=True)
                (self.base / "status.count").unlink(missing_ok=True)
                code, screen = self.update(project, env)
                self.assertEqual(0, code, screen[-1500:])
                self.assertEqual(runs, self.attested())
                self.assertEqual(runs == 0, "already attested" in screen)
                self._reap()
        # Only the enabled provider (Claude; Codex is off) is observed, for this project, by this clone's CLI.
        observes = [line for line in (self.base / "register.log").read_text().splitlines() if "provider-observe" in line]
        self.assertTrue(observes)
        for line in observes:
            self.assertIn("--provider claude", line)
            self.assertIn(f"--project-root {project}", line)
