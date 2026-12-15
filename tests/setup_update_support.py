"""Shared helpers of the setup --update tests (split by test class, decision 423 precedent; see test_setup_update*.py)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import setup_snapshot  # noqa: E402
from test_setup_sh import WizardTerminalTests  # noqa: E402
from wizard_direct_driver import DirectDriverMixin  # noqa: E402

REGISTERED = {"FAKE_REGISTER": '{"ready": true, "state_moved": null}'}


class SetupUpdateSupport(DirectDriverMixin, WizardTerminalTests):
    # Project update / answers contracts on an initialized machine. Invalid answers
    # remain an empty-home refusal; new tests do not opt in automatically.
    established_home_tests = WizardTerminalTests.established_home_tests | frozenset({
        "test_B4t_a_failed_service_stop_is_resumable_before_the_installer_writes",
        "test_B4t_a_predecessor_that_becomes_unverified_is_refused_before_any_write",
        "test_B4t_the_busy_takeover_finishes_before_install_and_completes_after_service_start",
        "test_B4t_unverified_predecessor_is_refused_before_anything_is_installed",
        "test_SUW_1_configure_update_menu_shows_no_unfinished_notice_for_its_own_hand_over",
        "test_SUW_1_update_command_shows_no_unfinished_notice_for_its_own_hand_over",
        "test_SUW_1_update_this_project_menu_shows_no_unfinished_notice_for_its_own_hand_over",
        "test_SUW_2_a_hand_over_left_between_installed_and_complete_says_so_with_a_working_command",
        "test_SUW_3_the_wizards_own_rerun_command_quotes_a_path_with_spaces",
        "test_SUW_4_a_stopped_update_command_says_stopped_and_names_the_files",
        "test_SUW_4_a_stopped_update_from_the_menu_says_stopped_and_names_the_files",
        "test_U1_a_project_without_an_install_is_refused_before_anything_changes",
        "test_U1_an_installed_project_is_updated_with_no_menu_and_only_the_attestation_asks",
        "test_U1_the_update_reuses_the_projects_provider_choices",
        "test_U2_the_menu_entry_update_this_project_does_the_same",
        "test_U2_update_from_the_menu_after_continuing_past_a_failed_check_stops",
        "test_U3_a_fresh_project_is_installed_from_an_answers_file_with_no_menu",
        "test_U3_commit_false_leaves_the_install_uncommitted",
        "test_U3_records_that_need_a_choice_follow_the_answer",
        "test_U6_a_client_that_is_not_signed_in_stops_the_update_and_changes_nothing",
        "test_U6_a_refused_project_is_not_remembered",
        "test_U6_a_step_marked_failed_ends_the_update_with_exit_1",
        "test_U6_records_that_need_the_owners_choice_stop_the_update",
        "test_U6_the_update_stops_at_the_first_failed_step_and_runs_nothing_after_it",
        "test_U6_uncommitted_managed_files_stop_the_update_and_change_nothing",
        "test_U8_a_service_that_cannot_start_stops_the_update_with_its_reason",
        "test_U8_the_update_starts_the_projects_new_service_once_the_collector_is_ready",
        "test_UPDFIX_3_a_check_that_cannot_tell_refuses_before_anything_is_installed",
        "test_UPDFIX_3_a_check_that_does_not_refuse_leaves_the_update_as_it_was",
        "test_UPDFIX_3_a_refusal_at_the_check_before_the_install_leaves_the_remembered_projects_alone",
        "test_UPDFIX_3_a_refused_project_is_not_remembered",
        "test_UPDFIX_3_an_interactive_refused_update_leaves_the_remembered_projects_alone",
    })

    shared_pycache = True  # TESTSPEED-2 (as test_setup_straight): one bytecode cache for the interpreters the wizard starts

    def installed(self) -> Path:
        """The project of `real_install`, from the run's one installed-project snapshot when there is one
        (TFAST3-B-2, setup_snapshot.py): the first test of a run installs for real and snapshots it."""
        return setup_snapshot.installed(self, self.real_install)

    def real_install(self) -> Path:
        """A project installed and committed by an ordinary setup run, as the update starts from. Codex
        children are off, so the commands step is skipped: with Codex on it fails here (the test's HOME is
        not the account's home, so no rule can be installed), and an update reports a failed step (exit 1)."""
        project, checks = self.make_project()
        self.start(project)
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Path to operational-checks.json")
        self.send(f"{checks}\r")
        self.expect("fresh install is possible")
        self.send("\x1b[B\r\r")  # S4: Configure step by step, then Continue
        self.expect("Codex children")
        self.send(" \r")  # Codex children off
        for wait in ("Looks right", "Install now", "Commit now", "Continue"):
            self.expect(wait)
            self.send("\r")
        self.expect("Register now")
        self.send("\x1b[B\r")
        self.expect("Start the attestation")
        self.send("\x1b[B\r")
        self.expect("Not chosen")
        self.send("\r")
        self.expect("remove --target")
        self.send("\r")
        self.assertEqual(0, self.finish())
        self._reap()
        return project

    def update(self, project: Path, extra_env: dict | None = None) -> tuple[int, str]:
        """`--update PROJECT` with no key pressed at all; its exit status and whole screen."""
        self.attest_count = self.base / "attest.count"
        env = {**REGISTERED, "FAKE_ATTEST": str(self.attest_count), **(extra_env or {})}
        self.start(project, env, argv=["--update", str(project)])
        code = self.finish(timeout=60)
        return code, self.plain(self.transcript)

    @staticmethod
    def plain(text: str) -> str:
        import re
        return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", text).replace("\r", "")

    def attested(self) -> int:
        return int(self.attest_count.read_text()) if self.attest_count.exists() else 0

    # S1-U3: ./setup.sh --answers FILE -----------------------------------------------------------

    def answers_for(self, project: Path, checks: Path, **changes) -> Path:
        answers = {"project": str(project), "operational_checks": str(checks),
                   "providers": {"codex": "off", "claude": "on", "claude_models": "claude-sonnet-5-5",
                                 "bridge": "off"},
                   "commit": True, "commands_rule": False, "move_records": False, "upgrade_records": False}
        for key, value in changes.items():
            if value is None:
                answers.pop(key, None)
            else:
                answers[key] = value
        path = self.base / "answers.json"
        path.write_text(json.dumps(answers))
        return path

    def scripted(self, answers: Path, extra_env: dict | None = None) -> tuple[int, str]:
        self.attest_count = self.base / "attest.count"
        env = {**REGISTERED, "FAKE_ATTEST": str(self.attest_count), **(extra_env or {})}
        self.start(self.base, env, argv=["--answers", str(answers)])
        code = self.finish(timeout=60)
        return code, self.plain(self.transcript)

    def make_newer(self, project: Path) -> None:
        """Leave the project needing an update: one managed file differs, committed."""
        import subprocess
        changed = project / ".agents" / "skills" / "orchestrate-agents" / "SKILL.md"
        changed.write_text(changed.read_text() + "\nOlder copy.\n")
        env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", "GIT_AUTHOR_NAME": "t",
               "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
               "PATH": "/usr/bin:/bin"}
        subprocess.run(["git", "-C", str(project), "commit", "-qam", "older"], check=True, env=env)

    # UPDFIX (L12.3) ----------------------------------------------------------------------------------

    REFUSED = '{"ready": true, "children_running": true, "would_replace": true, "refused": true, "reason": "predecessor_unverified", "message": "the running version could not be confirmed; nothing was changed"}'

    def snapshot(self, project: Path) -> tuple:
        """The manifest's bytes, Git's HEAD and the commit count: what a refused update must leave alone."""
        import subprocess
        manifest = project / ".codex" / "orchestration" / "install-manifest.json"
        head = subprocess.run(["git", "-C", str(project), "rev-parse", "HEAD"], capture_output=True, text=True,
                              env=self.env).stdout.strip()
        return manifest.read_bytes(), head, self.commit_count(project)

    NOT_REFUSED = '{"ready": true, "children_running": false, "would_replace": false, "refused": false}'
    UNREADABLE = ('{"ready": true, "children_running": false, "would_replace": false, "unreadable": true, '
                  '"refused": true, "reason": "ledger_unreadable"}')

    # SUW (decision 433): the hand-over the wizard itself is finishing is never shown as unfinished ---------------

    NOTICE = "Update hand-over not finished (installed). Run: ./setup.sh --update."
    PLAN = json.dumps(dict(ready=True, children_running=True, would_replace=True, refused=False,
        takeover=dict(takeover='planned', children=1, other_children=0, service_version='0.8.66', records_upgrade=False)))
    TAKEN = json.dumps(dict(ready=True, takeover=True, phase='account_done', predecessor_version='0.8.66',
                            successor_version='0.8.67', runs=1, lost=1, finished_kept=2, killed=False))

    def takeover_env(self, **more) -> dict:
        """The real learning-status prints the journal notice while the wizard's own hand-over is at 'installed'."""
        status = json.dumps(dict(ready=True, collector_runtime_version="0.0.0",
                                 project_service=dict(summary="ok", warnings=[self.NOTICE])))
        return {**REGISTERED, "FAKE_CHILDREN": self.PLAN, "FAKE_TAKEOVER": self.TAKEN, "FAKE_STATUS_REPLY": status, **more}

    def assert_hand_over_completed(self, flat: str) -> None:
        self.assertNotIn("hand-over not finished", flat)
        self.assertNotIn("Update hand-over not finished", flat)
        actions = [call for call in (self.base / "register.log").read_text().splitlines() if "learning-update-takeover" in call]
        self.assertTrue(actions[-1].endswith("--action complete"), actions)

    # SUW-4, SUW-5: an update that stops says so, and names the files it refused over -----------------------------

    def planted(self) -> Path:
        import subprocess
        project = self.installed()
        (project / ".codex" / "orchestration" / "socket.py").write_text("raise SystemExit(1)\n")
        subprocess.run(["git", "-C", str(project), "add", "-f", ".codex"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(project), "commit", "-qm", "planted"], check=True, env=self.env)
        return project

    def assert_stopped_summary(self, screen: str, project: Path) -> None:
        flat = " ".join(screen.split())
        self.assertIn("socket.py", flat)  # the refusal itself lists the file (SUW-5)
        self.assertNotIn("install.py install", flat)  # no installer command needed to learn the names
        self.assertIn("Update stopped at step 2", flat)  # which step, once, in one line (SUW-4)
        self.assertIn("3. Providers: not run (update stopped)", flat)
        self.assertIn("8. Commands: not run (update stopped)", flat)
        for wrong in ("skipped", "finished", "all checks passed", "No project was chosen"):
            self.assertNotIn(wrong, flat)
