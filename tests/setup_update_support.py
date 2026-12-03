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
