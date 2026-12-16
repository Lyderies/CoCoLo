"""The wizard's steps (S5): setup.sh's step functions and main loop, ported one for one. Decisions
come from `steps`, file and Git work from `effects`, the screen and keys from `terminal`."""

import contextlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import effects, handover, inproc, login_start, steps
from .terminal import Stop

CLONE = effects.CLONE
ORCH_DIR = CLONE / "packages" / "codex-agents" / "native-package" / ".codex" / "orchestration"
CLONE_CLI = ORCH_DIR / "cli.py"
NATIVE_PACKAGE = CLONE / "packages" / "codex-agents" / "native-package"
INSTALLER = CLONE / "scripts" / "install.py"
ATTEST = CLONE / "scripts" / "attest.py"
PYF = ["-I", "-B", "-S", "-X", "pycache_prefix=/dev/null"]
# S13H-S9h: the exit proof's wall-clock limit; a proof that reaches it is stopped and "could not be checked".
PROOF_SECONDS = 300
# ONE-9b: the CLI commands that hand records or the service over; each runs in the "handover" protected scope.
HANDOVER_OPS = frozenset({"learning-register", "learning-update-takeover", "learning-start-project-service"})
TIMED_OUT = 124
_RECORDS: list = []


def bytecode_records():
    """S13H-S9e: this clone's bytecode_runtime (record helpers), loaded once from source. No I/O at import."""
    if not _RECORDS:
        import importlib.util
        spec = importlib.util.spec_from_file_location("_cocolo_setup_bytecode_records", ORCH_DIR / "bytecode_runtime.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _RECORDS.append(module)
    return _RECORDS[0]
GIT_SAFE = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "commit.gpgSign=false",
            "-c", "tag.gpgSign=false", "-c", "gc.auto=0", "-c", "maintenance.auto=false"]
# The only Git the wizard starts itself; everything else is the installer's plumbing (install.py).
GIT_READ_ONLY = {("--version",), ("rev-parse", "--show-toplevel"), ("rev-parse", "--is-inside-work-tree")}
GIT_ENV = {"xcrun_nocache": "1", "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1"}
CLAUDE_MODELS_ALL = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
FAIL_HINT_DEFAULT = "Press ? to see what ran in this step and why it stopped."
# UPDFIX-3 (decision 265): the check could not tell, so the update does not go ahead.
UPDATE_CHECK_UNKNOWN = ("the update could not tell whether a child run is active; nothing was changed. Close any running "
                        "child, check that the learning state folder and its database can be read by this account, then "
                        "try again")
COMMIT_MSG_1 = "Install COCOLO"
COMMIT_MSG_2 = "Adds the managed Codex and Claude agent packages and the provider routing configuration."
PROFILE_CONTENT = 'sandbox_mode = "workspace-write"\n\n[sandbox_workspace_write]\nnetwork_access = true'
MANAGED = (".agents", ".claude", ".codex")


def _load(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except Exception:
        return None


def _resolve_dir(path: str) -> str:
    """setup.sh's resolve_dir: the folder's physical path, or "" when it cannot be entered."""
    try:
        if path and os.path.isdir(path) and os.access(path, os.X_OK):
            return os.path.realpath(path)
    except (OSError, ValueError):
        pass
    return ""


def _regular_size(path: str) -> int:
    """A regular file's size without following a link; -1 otherwise."""
    import stat
    try:
        info = os.lstat(path)
    except OSError:
        return -1
    return info.st_size if stat.S_ISREG(info.st_mode) else -1


def _inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def refused_update_hint(code: str) -> str:
    """The saved-summary hint of a refused update. Only the busy refusals mean a running child, so only they say to try again
    later; the control-project refusal (decision 843) shows no such advice, its own sentence says what to do."""
    if code == "control_project":
        return "nothing was changed"
    return "nothing was changed; try again when none is running"


class Wizard:
    def __init__(self, term, *, start: str, python: str, owner_path: str, bash_version: str,
                 update: bool = False, answers: dict | None = None) -> None:
        self.t = term
        inproc.sink = self.record_operation
        # S1: `./setup.sh --update PROJECT` (or the menu's "Update this project"): every step with no menu,
        # each question answered as DESIGN-0.4.0-S1-update.md says; only attest.py asks, for the passphrase.
        # `--answers FILE` (S1-U3) runs the same way, its checked answers deciding where they are given.
        self.answers = answers
        self.update = term.no_pauses = update or answers is not None
        self.start_dir = start
        self.py = python
        self.owner_path = owner_path
        self.bash_version = bash_version
        self.home = os.environ.get("HOME") or str(Path.home())
        self.git = ""
        self.logdir: Path | None = None
        self.slow_seconds = int(os.environ.get("RUN_SLOW_SECONDS") or 10)
        self.collector_ready_seconds = int(os.environ.get("COLLECTOR_READY_SECONDS") or 90)
        self.go_back = False
        self.straight = False  # S4: Set up, every step with no do-it-now menu (only the owner's choices)
        # S13H-S9a: projects whose bytecode may have been persisted by this run and not yet proven. NOT part of
        # reset_attempt: "Back to the main menu" never forgets it; only a passed proof clears a project.
        self.bytecode_unproven: set[str] = set()
        # Account-wide progress survives choosing another project in this wizard.
        self.legacy_settled = False
        self.legacy_moved_aside = ""
        self.legacy_upgrade_approved = False
        self.legacy_move_uncertain = False
        self.reset_attempt()

    def ask(self, items: list[str], update: int | str = 0, *, implied: bool = False, preview: bool = False) -> int:
        """A menu; in update mode no menu: `update` is the answer, or the fixed reason the update stops.
        S4: in Set up mode an implied question (do it now, or a pause) takes its first answer."""
        if preview and self.t.confirms_preview:  # the engine: apply only on the answer to the current preview (ONE-7), updates too
            return self.t.menu(0, items)
        if self.straight and implied and not self.update:
            self.t.render()
            return 0
        if not self.update:
            return self.t.menu(0, items)
        self.t.render()  # No menu draws the screen, so the owner still sees each step as it goes.
        if isinstance(update, str):
            raise Stop(1, f"The update stopped: {update.rstrip('.')}. Nothing further was changed; run ./setup.sh to choose.")
        return update

    def answer(self, key: str, default):
        """The answers file's answer, or the update's own answer when there is no file."""
        return self.answers.get(key, default) if self.answers is not None else default

    def choice_needed(self, key: str, update_reason: str, items: list[str]) -> int:
        """A question an update never answers itself; an answers file answers it or names it (S1-U3)."""
        if self.answers is not None and key in self.answers:
            return self.ask(items, 0 if self.answers[key] else 1)
        if self.answers is not None:
            return self.ask(items, f"answers file: {key}: needed here and not given")
        if self.update:
            self.t.render()
            raise Stop(1, f'The update stopped: {update_reason.rstrip(chr(46))}. Nothing further was changed. To choose, run ./setup.sh, pick this project, then "Update the install and walk through every step".')
        return self.ask(items, update_reason)

    # Bookkeeping ----------------------------------------------------------------------------

    def reset_attempt(self) -> None:
        """setup.sh's reset_attempt: nothing from one project or mode reaches the next (W9.4)."""
        for number in range(2, 10):
            self.t.stat.pop(number, None)
        self.note: dict[int, str] = {1: getattr(self, "note", {}).get(1, "")}
        self.failed_any = False
        if self.straight:  # S4: back to the main menu leaves Set up
            self.straight = False
            self.t.no_pauses = self.update
        self.failures: list[str] = []
        self.fail_reason = ""
        self.mode = "full"
        self.install_exists = False
        self.managed_refusal_code = 'managed_files_uncommitted'
        self.accept_pending: str | None = None  # an accepted installed project not yet remembered (UPDFIX-3)
        self.projects_undo: tuple | None = None  # the list as it was before an interactive open remembered a project
        self.install_applied = False  # UPDFIX-4: the installer has written during this run
        self.entry_install_intent = False
        self.entry_setup = False
        self.takeover_plan = {}
        self.takeover_active = False
        self.ledger_upgrade_approved = self.legacy_upgrade_approved
        self.profile_wanted = self.profile_ready = self.codex_primary = False
        self.rule_file = self.rule_copy = self.rule_status = self.rule_reason = ""
        self.rule_ready = self.rule_exists = self.temp_project = False
        self.routing_content = ""
        self.routing_write = False
        self.install_opts: list[str] = []
        self.preview: dict | None = None
        self.plan: list = []
        self.planned: list[str] = []
        self.commit_paths: list[str] = []
        self.commit_state = ""
        self.uncommitted = ""
        self.verify_limited = False
        self.project = ""
        self.last_reply = None
        self.last_fixed = False
        self.runtime_why = ""

    def begin_step(self, number: int) -> None:
        if self.t.step != number:
            self.t.step_log = []
        self.t.step = number
        self.t.screen_reset()

    def mark_step(self, number: int, state: str, note: str) -> None:
        self.t.stat[number] = state
        self.note[number] = note
        if self.update:  # No menu draws it, so each step's screen is shown as the step is settled.
            self.t.render()
        if state == "fail":
            self.failed_any = True  # A failed step is a failed run, whatever else it records.
            if self.update:  # S1: the first failed step ends an update; nothing after it runs.
                name = self.t.names[number - 1] if 0 < number <= len(self.t.names) else ""
                raise Stop(1, f"The update stopped at step {number} ({name}): {note}.")

    def stopped(self, code: int) -> Stop:
        return Stop(code, "Stopped.")

    @property
    def last_rc(self) -> int:
        return getattr(self.t, "last_rc", 0)

    @last_rc.setter
    def last_rc(self, value: int) -> None:
        self.t.last_rc = value

    def record_failure(self, label: str, hint: str) -> None:
        self.failed_any = True
        name = self.t.names[self.t.step - 1] if self.t.step > 0 else ""
        self.failures.append(steps.failure_line(self.t.step, name, label, self.last_rc, hint))

    def failure_detail(self, label: str, hint: str = FAIL_HINT_DEFAULT, why: str | None = None) -> None:
        if why is None:
            why = steps.plain(steps.reason(self.last_reply, self.last_fixed)) if self.last_reply is not None else ""
        self.record_failure(label, hint)
        self.t.list_add("fail", f"{label} (exit {self.last_rc})")
        if why:
            self.t.list_sub(f"Reason: {why}")
        self.t.list_sub(hint)

    def failure_menu(self) -> None:
        choice = self.ask(["Back to the main menu", "Continue to the summary", "Quit"],
                          self.fail_reason or "a step failed")
        if choice == 0:
            self.go_back = True
        elif choice == 2:
            raise Stop(0, "Stopped.")

    def retry_menu(self) -> str:
        if self.mode == "full":
            choice = self.ask(["Try again", "Skip for now", "Back to the main menu", "Quit"],
                              self.fail_reason or "a step failed")
            if choice == 3:
                raise Stop(0, "Stopped.")
            return ("try", "skip", "back")[choice]
        choice = self.t.menu(0, ["Try again", "Back to the main menu", "Quit"])
        if choice == 2:
            raise Stop(0, "Stopped.")
        return ("try", "back")[choice]

    # Running --------------------------------------------------------------------------------

    def run(self, label: str, argv: list[str], *, quiet: bool = False, fixed: bool = False, draw=None,
            timeout: float | None = None) -> int:
        """setup.sh's run_cmd; the reply (standard output as JSON) is kept for the step's checks. `draw`
        draws the screen once the command has started; `timeout` bounds it (S13H-S9h)."""
        self.last_fixed = fixed
        self.note_persisting(argv)
        status = self.t.run_cmd(label, argv, logdir=self.logdir, slow_seconds=self.slow_seconds, quiet=quiet,
                                reason=lambda path: steps.reason(_load(path), fixed), draw=draw,
                                **({} if timeout is None else {"timeout": timeout}))
        self.last_reply = None if quiet else _load(self.t.last_out)
        return status

    def note_persisting(self, argv: list[str]) -> None:
        """S13H-S9a: record the project BEFORE the first command that can write persisted bytecode starts (installer
        prepare-bytecode, installer install/update --apply which also prepares the release folder, and every command
        of this clone's owner CLI, which builds the protected launch copy)."""
        script = next((i for i, part in enumerate(argv) if part.endswith(".py")), None)
        if script is None:
            return
        path, rest = argv[script], argv[script + 1:]
        native = str(CLONE / "packages" / "codex-agents" / "scripts" / "install.py")
        if path in (str(INSTALLER), native):
            if not rest or not (rest[0] == "prepare-bytecode" or (rest[0] in ("install", "update") and "--apply" in rest)):
                return
        elif path != str(CLONE_CLI):
            return
        target = next((rest[i + 1] for i, part in enumerate(rest[:-1]) if part in ("--target", "--project-root")), "") \
            or self.project
        if target:
            self.record_unproven(str(target))
            self.bytecode_unproven.add(str(target))

    def record_unproven(self, project: str) -> None:
        """S13H-S9e: the on-disk record, written before the persisting command starts; if it cannot be written the
        command does not start."""
        records = bytecode_records()
        try:
            home = records.record_home()
            if home is not None:
                records.mark_unproven(project, home)
        except (OSError, ValueError, KeyError) as exc:
            raise Stop(1, "Setup could not record that this project's bytecode is not yet proven (" + type(exc).__name__
                       + "), so nothing was changed. Check that ~/.codex is your own folder, then run setup again.",
                       stderr=True) from exc

    def python_argv(self, *args: str) -> list[str]:
        """The trusted interpreter, isolated (W1.3): the one way the wizard starts Python."""
        return [self.py, *PYF, *args]

    def git_argv(self, *args: str, project: str | None = None) -> list[str]:
        """The trusted git with every helper and maintenance setting off (W1.4): the one way the wizard
        starts Git directly, and only for the read-only invocations it needs, so nothing can follow the
        safety settings and override them (review 040-s5-wizard-4 b). Everything else goes through
        the installer's plumbing."""
        if tuple(args) not in GIT_READ_ONLY:
            raise ValueError("not a Git invocation the wizard runs")
        return [self.git, *(["-C", project] if project is not None else []), *GIT_SAFE, *args]

    def run_installer(self, label: str, *args: str, draw=None) -> int:
        """This clone's installer, inside this process (ONE-4); an --apply is a protected scope (ONE-9b)."""
        self.note_persisting(self.python_argv(str(INSTALLER), *args))
        return self.run_inproc_op(label, "installer", args, draw=draw, scope="installer" if "--apply" in args else None)

    def run_inproc_op(self, label: str, kind: str, args, *, fixed: bool = False, draw=None, scope=None, environ=None) -> int:
        """The one way an in-process operation with a spinner-less step line runs: its logs are the step's private
        logs, its reply is kept for the step's checks, `scope` names the protected scope it runs in (ONE-9b)."""
        self.last_fixed = fixed
        status = self.t.run_inproc(label, lambda out, err: inproc.execute(kind, args, out_path=out, err_path=err,
                                                                          environ=environ, scope=scope),
                                   logdir=self.logdir, reason=lambda path: steps.reason(_load(path), fixed), draw=draw)
        self.last_reply = _load(self.t.last_out)
        self.last_fixed = fixed
        return status

    def record_operation(self, record: dict) -> None:
        """ONE-4/ONE-10: one step-log line per in-process operation (name, argument text without secrets, outcome,
        monotonic seconds); a "started" line with no later outcome line means the operation may have changed things."""
        if record["outcome"] == "started":
            line = f"{record['op']} {record['argv']}: started"
        else:
            line = f"{record['op']} {record['argv']}: {record['outcome']} ({record['seconds']}s)"
        self.t.step_log.append(time.strftime("%H:%M:%S") + "  " + line)

    def run_owner_cli(self, label: str, *args: str, draw=None) -> int:
        """This clone's own orchestrator CLI, inside this process (ONE-4); the project's copy never runs (W1.6)."""
        self.note_persisting(self.python_argv(str(CLONE_CLI), *args))  # ONE-6: marked unproven first, or no start
        scope = "handover" if args[:1] and args[0] in HANDOVER_OPS else None
        return self.run_inproc_op(label, "cli", args, fixed=True, draw=draw, scope=scope, environ={"COCOLO_PHASES": "1"})

    def owner_tool(self, *args: str) -> subprocess.CompletedProcess:
        """setup.sh's owner_tool: one of attest.py's owner checks, inside this process (ONE-4)."""
        status, out, err = inproc.execute("tool", args,
                                        scope="handover" if args[:1] == ("move-reviewed-state",) else None)
        return subprocess.CompletedProcess(["attest.py", *args], status, out, err)

    def owner_cli_reply(self, *args: str) -> subprocess.CompletedProcess:
        """A clone CLI operation whose reply the wizard reads itself, without a step line (ONE-4)."""
        status, out, err = inproc.execute("cli", args)
        return subprocess.CompletedProcess(["cli.py", *args], status, out, err)

    def client_status(self, name: str, top: str | None) -> tuple[int, bytes]:
        """W1.5: a client's sign-in status as the runtime runs it (attest.py client-status)."""
        done = self.owner_tool("client-status", name, *([top] if top else []))
        return done.returncode, done.stdout

    def client_range_warnings(self):
        done = self.owner_tool("client-ranges")
        try:
            data = json.loads(done.stdout) if done.returncode == 0 else None
            rows = data.get("clients") if isinstance(data, dict) else None
            if not isinstance(rows, list) or not rows:
                raise ValueError("unknown")
            for row in rows:
                edge = row.get("range", {})
                if edge.get("status") != "reviewed":
                    self.t.list_add("warn", str(row["label"]) + ": " + str(edge["message"]))
        except (ValueError, KeyError, TypeError, AttributeError):
            self.t.list_add("warn", "Client ranges are unknown; run check-client from the owner terminal.")

    def session_scan(self):
        """W2.1: the runtime's scan of recent Codex sessions (this clone's codex-session-scan)."""
        done = self.owner_cli_reply("codex-session-scan", "--clone-root", str(CLONE))
        if done.returncode != 0:
            return None
        try:
            return json.loads(done.stdout)
        except ValueError:
            return None

    def g(self, project: str, *args: str) -> subprocess.CompletedProcess:
        return self.t.call(self.git_argv(*args, project=project), text=True, env={**os.environ, **GIT_ENV})

    def manual_installer(self, operation: str, project: str, apply: bool = False) -> str:
        return (f"python3 -I -B -S -X pycache_prefix=/dev/null {steps.shell_quote(str(INSTALLER))} {operation} "
                f"--target {steps.shell_quote(project)}" + (" --apply" if apply else ""))

    def runtime_matches(self) -> bool:
        problem = effects.runtime_problem(self.project)
        if not problem:
            return True
        self.last_rc = 1
        self.runtime_why = steps.plain(problem.replace("\n", " ")) or "the installed orchestrator could not be checked"
        return False

    def runtime_refusal(self) -> None:
        self.failure_detail("The installed orchestrator does not match this setup",
                            "This step needs the project's installed orchestrator to be this setup's exact version. "
                            "Update the install (choose Configure, then 'Update the install and walk through every step'), or "
                            "restore the project's files with git.")
        self.t.list_sub(f"Reason: {self.runtime_why}")

    def explain_installer(self, label: str, manual: str) -> str:
        """Shows the refusal and returns its fixed message (an update stops with it)."""
        message, known = steps.installer_refusal(steps.raw(self.last_reply), manual,
                                                 steps.rollback_incomplete(self.last_reply),
                                                 steps.unexpected_files(self.last_reply))
        for note in steps.rollback_notes(self.last_reply):
            self.t.list_sub(note)
        if not known:
            self.record_failure(label, f"installer refusal not recognised; run: {manual}")
            self.t.list_add("fail", label)
            self.t.list_sub(message)
            self.t.list_cmd(manual)
            if steps.rollback_incomplete(self.last_reply):
                self.t.list_sub(steps.NOT_UNDONE)
                message = f"{message} {steps.NOT_UNDONE}"
            return f"{message} {manual}"
        self.record_failure(label, message)
        self.t.list_add("fail", label)
        self.t.list_sub(message)
        return message

    def git_helpers_text(self, found: list[str] | None) -> str:
        shown = " ".join(found)[:120] if found else "(the settings could not be read)"
        return (f"This project's Git settings name programs that Git would run ({shown}). Setup runs Git as you, "
                "so it will not run Git commands that could start them.")

    def run_foreground(self, argv: list[str]) -> int:
        """attest.py in the foreground with the terminal; its exit status (a signal is 128 + its number)."""
        prefix = self.python_argv(str(ATTEST))
        if argv[:len(prefix)] == prefix:  # attest.py's own hand-off runs in this process, on the terminal (ONE-4)
            # ONE-6: its CLI calls (owner key, billing record) can persist bytecode; the project is marked unproven first
            self.note_persisting(self.python_argv(str(CLONE_CLI), "hand-off", "--project-root", self.project))
            return inproc.execute("handoff", argv[len(prefix):])[0]
        status = subprocess.run(argv).returncode
        return status if status >= 0 else 128 - status

    def handoff(self, argv: list[str]) -> int:
        """Hand the terminal to attest.py, then keep its summary on screen until Enter (W7.1)."""
        self.t.show_cursor()
        self.t.write("\033[H\033[2J")
        # In the foreground and the wizard's own group, as setup.sh: attest.py needs the terminal for its
        # passphrase prompts, so it cannot run in a group of its own (review 040-s5-wizard c).
        with self.t.handover("attest"):  # ONE-8: the engine's terminal stops reading and releases the screen first
            status = self.run_foreground(argv)
        if self.update or self.straight:  # S1-U1, S4: nothing but attest.py's own prompt
            self.t.write(f"\n  attest.py finished (exit code {status}).\n")
            return status
        self.t.write(f"\n  attest.py finished (exit code {status}). Press Enter to continue. ")
        self.t._line()
        return status

    # Step 1: checks -------------------------------------------------------------------------

    def client_problem(self, name: str, product: str, login: str, code: int) -> None:
        if code == 11:
            if self.owner_path_lookup(name):
                self.t.list_add("fail", f"{name}: found on your PATH, but not where the orchestrator runs it from, so it "
                                        "was not run")
                self.t.list_sub(f"The orchestrator runs {name} only from /opt/homebrew/bin, /usr/local/bin, /usr/bin, "
                                "/bin or ~/.local/bin.")
                self.t.list_sub(f"Fix: install {product} with Homebrew or its official installer, then run: {login}")
            else:
                self.t.list_add("fail", f"{name} not found")
                self.t.list_sub(f"Fix: install {product}, then run: {login}")
        elif code == 12:
            self.t.list_add("fail", f"{name}: refused, so it was not run")
            self.t.list_sub("Its program file is not in a protected installation folder, or a folder on the way to it "
                            "is a link or can be changed by others, so an AI agent could replace it.")
            self.t.list_sub(f"Fix: reinstall {product} with Homebrew or its official installer, then re-check.")
        else:
            self.t.list_add("fail", f"{name}: its sign-in could not be checked")
            self.t.list_sub(f"Fix: run: {login}, then re-check.")

    def owner_path_lookup(self, name: str) -> str:
        for folder in self.owner_path.split(":"):
            if folder.startswith("/"):
                candidate = os.path.join(folder, name)
                if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                    return candidate
        return ""

    def work_tree_top(self, start: str) -> str | None:
        folder = _resolve_dir(start)
        while folder:
            if os.path.lexists(os.path.join(folder, ".git")):
                return folder
            if folder == "/":
                return None
            folder = os.path.dirname(folder)
        return None

    def step_checks(self) -> None:
        while True:
            self.begin_step(1)
            hard = soft = False
            t = self.t
            t.body("Welcome to COCOLO\nClaude Orchestrator, Codex Orchestrator, Local Orchestrator")
            t.body("This wizard sets up delegation between Codex and Claude children in one of your Git projects. It "
                   "uses only your existing subscription logins and never any metered API billing. First, a quick "
                   "look at this machine.")
            t.body("Keep this setup folder outside every folder you open in Codex, so no Codex session can change the "
                   "code that runs with your authority.")
            system = platform.system()
            if system == "Darwin":
                t.list_add("ok", f"Operating system: {system}")
            elif system == "Linux":
                t.list_add("ok", f"Operating system: {system}")
                t.list_add("warn", "Operational checks need macOS today, so verify reports not ready on Linux.")
                t.list_sub("Read-only setup still installs; this is a known limitation, not an error.")
            else:
                t.list_add("fail", f"Operating system: {system}")
                t.list_sub("Fix: run this on macOS or Linux (WSL counts as Linux).")
                hard = True
            t.list_add("ok", f"bash: {self.bash_version}")
            t.list_add("ok", "python3: %d.%d.%d" % sys.version_info[:3])
            top = self.work_tree_top(self.start_dir)
            self.git = effects.git_executable([Path(self.start_dir)]) or ""
            if self.git:
                version = self.t.call(self.git_argv("--version"), text=True, env={**os.environ, "xcrun_nocache": "1"})
                words = version.stdout.split(" ")
                t.list_add("ok", f"git: {words[2].strip() if len(words) > 2 else ''}")
            else:
                t.list_add("fail", "No trusted Git found")
                t.list_sub("Fix: install the Command Line Tools (xcode-select --install) or Homebrew's git on macOS, or "
                           "git in /usr/bin on Linux.")
                hard = True
            if not hard:
                self.client_range_warnings()
                code, _ = self.client_status("codex", top)
                if code == 0:
                    t.list_add("ok", "codex: installed, signed in")
                elif code == 10:
                    t.list_add("fail", "codex: installed but not signed in")
                    t.list_sub("Fix: run: codex login")
                    soft = True
                else:
                    self.client_problem("codex", "the Codex CLI", "codex login", code)
                    soft = True
                code, out = self.client_status("claude", top)
                if code in (0, 10):
                    logged, plan, method = steps.claude_login(out)
                    if logged:
                        t.list_add("ok", f"claude: signed in (plan: {plan}, login: {method})")
                    else:
                        t.list_add("fail", "claude: installed but not signed in")
                        t.list_sub("Fix: run: claude auth login")
                        soft = True
                else:
                    self.client_problem("claude", "Claude Code", "claude auth login", code)
                    soft = True
            else:
                t.list_add("skip", "codex and claude sign-ins: checked once the failures above are fixed")
            anthropic, openai = os.environ.get("ANTHROPIC_API_KEY"), os.environ.get("OPENAI_API_KEY")
            if anthropic or openai:
                t.list_add("fail", "API key set in the environment (name only shown)")
                if anthropic:
                    t.list_sub("ANTHROPIC_API_KEY is set")
                if openai:
                    t.list_sub("OPENAI_API_KEY is set")
                t.list_sub("Metered billing is never used, so child runs would be refused while these are set.")
                t.list_sub("Fix: quit (q), run 'unset ANTHROPIC_API_KEY OPENAI_API_KEY' in your shell, then run "
                           "./setup.sh again.")
                soft = True
            else:
                t.list_add("ok", "No ANTHROPIC_API_KEY or OPENAI_API_KEY set")
            warned = False
            if not hard:
                for index, line in enumerate(steps.session_warnings(self.session_scan())):
                    if line.startswith("Open Codex on the project itself"):
                        t.list_sub(line)
                    else:
                        t.list_add("warn", line)
                        warned = True
            if hard:
                t.body("Fix the failures above, then re-check. Setup cannot continue without them.")
                if self.ask(["Re-check", "Quit"], "a check failed (see above)") == 1:
                    raise Stop(1, "Stopped.")
                continue
            if soft:
                t.body("Some checks failed. You can continue now, but providers that are not signed in cannot be "
                       "attested or used until fixed.")
                choice = self.ask(["Re-check", "Continue anyway", "Quit"],
                                  "a check failed or a client is not signed in (see above)")
                if choice == 0:
                    continue
                if choice == 2:
                    raise Stop(1, "Stopped.")
                self.checks_failed = True  # An update from the menu needs every check passed.
                self.mark_step(1, "ok", "checks done with warnings")
            elif warned:
                t.body("Read the warning above, then continue.")
                if self.ask(["Continue", "Quit"]) == 1:
                    raise Stop(0, "Stopped.")
                self.mark_step(1, "ok", "checks passed with a Codex session warning")
            else:
                t.body("Everything looks good.")
                if self.ask(["Continue", "Quit"]) == 1:
                    raise Stop(0, "Stopped.")
                self.mark_step(1, "ok", "all checks passed")
            return

    # Step 2: project ------------------------------------------------------------------------

    def projects_file(self) -> Path | None:
        return effects.projects_file()

    def remember_project(self, folder: str) -> None:
        path = self.projects_file()
        if path is None:
            return
        lines = effects.read_projects(path)
        kept = steps.remembered(lines, folder)
        if kept is not None:
            effects.write_projects(path, kept)

    def remember_accepted(self) -> None:
        """Remember the installed project that step 2 accepted, once nothing can refuse it any more (UPDFIX-3)."""
        folder, self.accept_pending = self.accept_pending, None
        self.projects_undo = None  # accepted: the earlier remembering stands
        if folder:
            self.remember_project(folder)

    def remember_chosen(self, folder: str) -> None:
        """An installed project opened interactively is offered first next time as soon as it is chosen. Keep the list as
        it was, so a refusal that comes later (step 2's check or the one before --apply) can put it back (UPDFIX-3)."""
        path = self.projects_file()
        self.projects_undo = (path, effects.projects_snapshot(path)) if path is not None else None
        self.remember_project(folder)

    def forget_refused(self) -> None:
        """UPDFIX-3: a refused update changes no setup-projects entry: put back what remember_chosen replaced."""
        undo, self.projects_undo = self.projects_undo, None
        if undo is not None:
            effects.restore_projects(*undo)

    def pick_project(self, default: str) -> str | None:
        path = self.projects_file()
        lines = effects.read_projects(path) if path is not None else []
        paths, items = steps.project_choices(
            lines, default, str(CLONE),
            lambda folder: os.path.isfile(os.path.join(folder, ".codex", "orchestration", "install-manifest.json")),
            lambda folder: os.path.isdir(os.path.join(folder, ".git")))
        if not paths:
            return None
        choice = self.t.menu(0, items)
        if choice < len(paths):
            self.answer_raw = paths[choice]
            return paths[choice]
        if choice == len(paths):
            return None
        raise Stop(0, "Stopped.")

    def basic_problem(self, folder: str) -> str:
        if not os.path.isdir(folder):
            return "That path is not a directory."
        result = self.g(folder, "rev-parse", "--show-toplevel")
        if result.returncode != 0:
            return "That directory is not inside a Git working tree. Run: git init"
        top = _resolve_dir(result.stdout.rstrip("\n"))  # As $( ): only the line ending, never spaces.
        if top != folder:
            return f"That is inside a Git project but not its top. Use the project root instead: {top}"
        if folder == _resolve_dir(str(CLONE)):
            return ("That is this orchestrator's own folder, where setup runs from, not a project to set up. Type the "
                    "folder of the project you want to use it in.")
        if _inside(self.py, folder):
            return ("The python3 on your PATH is inside this project, where an AI agent could change it. Put a system "
                    "Python, such as Homebrew's or python.org's, first on PATH.")
        if _inside(self.git, folder):
            return "The trusted Git found is inside this project, where an AI agent could change it."
        return ""

    def managed_problem(self, folder: str) -> str:
        self.managed_refusal_code = 'managed_files_uncommitted'
        helpers = effects.git_helpers(folder)
        if helpers != []:
            return (self.git_helpers_text(helpers) + " Remove those settings from .git/config, or install and commit by "
                    "hand (docs/manual-setup.md).")
        why: list[str] = []
        codes: list[str] = []
        dirty = effects.git_changes(folder, list(MANAGED), why, resume_install=True, refusal_codes=codes)
        if codes:
            self.managed_refusal_code = codes[0]
            return steps.plain(' '.join(why))
        if dirty is None:
            return ("Git could not read the project, so setup cannot tell whether its managed paths are clean: "
                    + steps.plain(" ".join(why))[:200])
        if dirty:
            return ("Uncommitted changes exist in managed paths (.codex, .agents, .claude). Save any work you need, "
                    "then commit your own files and restore installed package files from the last successful install before updating.")
        return ""

    def update_refusal(self, folder: str) -> tuple[str, str] | None:
        """UPDFIX-2, UPDFIX-3: this clone's read-only `learning-update-check`; None when the update may go ahead, else the
        refusal's (code, plain sentence). Decision 265: it fails closed. A child running while the collector or the
        project's service must be replaced refuses, and so does any answer that is not a readable `refused: false` (a
        ledger that exists but could not be evaluated says so itself)."""
        done = self.owner_cli_reply("learning-update-check", "--project-root", folder)
        try:
            reply = json.loads(done.stdout)
        except ValueError:
            reply = None
        if done.returncode != 0 or not isinstance(reply, dict) or not isinstance(reply.get("refused"), bool):
            return "update_check_unavailable", UPDATE_CHECK_UNKNOWN
        self.takeover_plan = reply.get('takeover') if isinstance(reply.get('takeover'), dict) else {}
        if not reply["refused"]:
            return None
        if reply.get("unreadable") is True or reply.get("reason") == "ledger_unreadable":
            return "update_check_unavailable", UPDATE_CHECK_UNKNOWN
        if reply.get('reason') in {'predecessor_unverified', 'predecessor_unproven', 'takeover_unfinished',
                                     'project_store_busy', 'update_busy', 'collector_unresponsive'}:
            return reply['reason'], steps.plain(reply.get('message') or 'The update pre-check did not pass; nothing was changed')
        return "update_check_unavailable", UPDATE_CHECK_UNKNOWN

    def prepare_bytecode_update(self) -> bool:
        """S13H-U2: compilation and persisted verification precede all service changes."""
        native = CLONE / 'packages' / 'codex-agents' / 'scripts' / 'install.py'
        self.note_persisting(self.python_argv(str(native), 'prepare-bytecode', '--target', self.project, '--apply'))
        done = self.run_inproc_op('Preparing the new runtime bytecode', 'nested',
                                  [str(native), 'prepare-bytecode', '--target', self.project, '--apply'],
                                  draw=self.t.render, scope='installer')
        if done == 0:
            return True
        self.t.list_add('fail', steps.get(self.last_reply, 'error') or 'Bytecode preparation failed; the update stopped.')
        return False

    def discard_prepared_bytecode(self, project: str) -> None:
        """A failed update leaves the project as it was: the installer's rollback put the old files back, so the new
        release's bytecode that setup prepared before the hand-over goes too (the retry prepares it again). The reply
        is not needed: a candidate that could not be removed is still judged by the exit proof."""
        native = CLONE / 'packages' / 'codex-agents' / 'scripts' / 'install.py'
        try:
            self.run_inproc_op('Removing the bytecode prepared for the failed update', 'nested',
                               [str(native), 'discard-candidate-bytecode', '--target', project],
                               draw=self.t.render, scope='installer')
        except Exception:  # fail closed: a candidate left behind is proven or removed by the exit proof
            return

    def prepare_update_takeover(self) -> bool:
        """Authorize the successor before installer --apply. Startup follows publication."""
        plan = self.takeover_plan
        if plan.get('records_upgrade') and not self.ledger_upgrade_approved:
            if not self.approve_ledger_upgrade():
                self.forget_refused()
                return False
            self.ledger_upgrade_approved = True
            self.begin_step(4)
        # Only an existing installation with a planned handover needs a
        # receiver decision. Keep ordinary standalone preparation unchanged.
        pending = plan.get('takeover') in {'planned', 'resume'}
        try:
            evidence = contextlib.nullcontext()
            records = bytecode_records() if pending and self.install_exists is True else None
            # With a HOME that is not the account's home no protected copy or launch pin can exist (record_home is
            # None), so there is no hand-over record to keep: the hand-over runs as it did without one.
            if records is not None and records.record_home() is not None:
                evidence = handover.preparation(records.record_home(), self.project,
                                                inproc.load_cli().COLLECTOR_RUNTIME_DIGEST, records.interpreter_key(),
                                                private=True)
            with evidence as prepared:
                if self.install_exists and not self.prepare_bytecode_update():
                    return False
                if not pending:
                    return True
                ticket = prepared(self.last_reply) if prepared else None
                return self._dispatch_takeover(plan, ticket)
        except handover.PublicationUnconfirmed:
            self.t.list_add('fail', 'Setup could not confirm the hand-over record. An earlier update was interrupted during '
                            'publication of its files, so CoCoLo stops to protect your project. Keep both copies, '
                            'then contact support or follow "An interrupted update publication" in '
                            'docs/troubleshooting.md. Automatic recovery arrives in 0.5.0.')
            return False
        except (OSError, ValueError) as error:
            self.t.list_add('fail', 'Setup could not confirm the hand-over record (' + type(error).__name__
                            + '). Keep the existing files and check the earlier setup before retrying.')
            return False

    def _dispatch_takeover(self, plan, ticket):
        count, version = plan.get('children', 0), plan.get('service_version')
        options = ['--upgrade-ledger'] if self.ledger_upgrade_approved else []
        if type(count) is int and count > 0 and isinstance(version, str):
            runs = 'child run' if count == 1 else 'child runs'
            self.t.list_add('warn', f"This project's service (CoCoLo {version}) is running {count} {runs}. The update "
                            f"may end up to {count} {runs} as lost, including runs that replace those currently "
                            'running. Finished results are kept and can still be recorded.')
            # UPD-0888-11: the number of runs this warning showed is the hand-over's consent (a number, not particular
            # runs); when more are counted, none is ended (the hand-over stops child_run_started and is undone).
            options += ['--lose-children', str(count)]
        args = ('learning-update-takeover', '--project-root', self.project, '--action', 'run', *options)
        with handover.dispatch(ticket, args):
            status = self.run_owner_cli('Handing over the earlier runtime', *args, draw=self.t.render)
        if status != 0 or (ticket and ticket.phase() != "entered"):
            self.forget_refused()
            self.t.list_add('fail', steps.get(self.last_reply, 'error') or
                            f'The hand-over did not finish. Run {steps.update_command(self.project)} to finish.')
            return False
        self.takeover_active = self.last_reply.get('takeover') is True
        if self.takeover_active:
            old, new = steps.get(self.last_reply, 'predecessor_version'), steps.get(self.last_reply, 'successor_version')
            lost, kept = self.last_reply.get('lost', 0), self.last_reply.get('finished_kept', 0)
            self.takeover_outcome = dict(version=new, lost=lost, phase=self.last_reply.get('phase'))
            status = 'Authorized the update' if self.last_reply.get('phase') == 'authorized' else 'Handed over'
            self.t.list_add('ok', f'{status} from CoCoLo {old} to {new}. {lost} child '
                            + ('run ended' if lost == 1 else 'runs ended')
                            + f' (lost, ended by the update). {kept} finished results kept.')
            self._report_other_projects()
            if self.last_reply.get('killed') is True:
                self.t.list_add('warn', 'The old service did not stop in time and was ended. Its child run may still '
                                'be running. Its slot stays held until it is proven gone, at most until its deadline.')
        return True

    def _report_other_projects(self):
        for other in (self.last_reply.get('other_projects') or {}).get('updates', []):
            children, version = other['children'], other['version'] or '(number unavailable)'
            self.t.list_add('warn', f"1 other project still runs CoCoLo {version} and has {children} child "
                + ('run. ' if children == 1 else 'runs. ')
                + 'It keeps running. To record it, update that project: ' + other['update_message'])

    def takeover_checkpoint(self, action):
        if not self.takeover_active:
            return True
        success = self.run_owner_cli('Finishing the update hand-over', 'learning-update-takeover', '--project-root',
                                     self.project, '--action', action, draw=self.t.render) == 0
        if success and action == 'installed':
            self._report_other_projects()
        return success

    def prepare_project_inputs(self, folder: str) -> None:
        self.install_opts = []
        inputs = self.logdir / "inputs"
        if not os.path.isfile(os.path.join(folder, ".codex", "orchestration", "project-agent-routing.json")):
            (inputs / "project-agent-routing.json").write_text('{"version": 1, "roles": {}, "verifiers": {}}\n')
            self.install_opts += ["--project-agent-routing", str(inputs / "project-agent-routing.json")]
        if not os.path.isfile(os.path.join(folder, ".codex", "orchestration", "operational-checks.json")):
            if self.update:
                snapshot = inputs / "operational-checks.json"
                given = self.answer("operational_checks", None)
                if given and os.path.isfile(given) and effects.copy_input(given, snapshot):
                    self.install_opts += ["--operational-checks", str(snapshot)]
                    return
                raise Stop(1, "The update stopped: " + ("answers file: operational_checks: not a readable regular file "
                              "of at most 1 MiB" if given else "the project has no .codex/orchestration/"
                              "operational-checks.json") + ". Nothing was changed.")
            while True:
                self.t.screen_reset()
                self.begin_step(2)
                self.t.body("This project has no operational checks file yet. The installer needs one: it names the "
                            "exact test and security commands, with their hashes, that operational QA may run. It cannot "
                            "be guessed. docs/manual-setup.md, section 'Operational checks', has a short recipe to build "
                            "it (two wrapper scripts and their hashes). A future wizard step will generate it; for now it "
                            "is a manual preparation step.")
                self.t.body("Enter the path to your prepared operational-checks.json (it is copied into the project), or "
                            "type q to quit.")
                path, _ = self.t.ask_text("Path to operational-checks.json", "", home=self.home)
                snapshot = inputs / "operational-checks.json"
                snapshot.unlink(missing_ok=True)
                if os.path.isfile(path) and effects.copy_input(path, snapshot):
                    self.install_opts += ["--operational-checks", str(snapshot)]
                    return
                self.t.screen_reset()
                self.begin_step(2)
                self.t.list_add("fail", f"No such file, or not a readable regular file of at most 1 MiB: {path}")
                if self.t.menu(0, ["Try again", "Quit"]) == 1:
                    raise Stop(1, "Stopped.")

    def choose_another(self, reason: str = "") -> None:
        if self.ask(["Choose another path", "Quit"], reason or getattr(self, "project_problem", "") or "the project cannot be used") == 1:
            raise Stop(1, "Stopped.")

    def step_project(self, default: str) -> None:
        t = self.t
        intro = ("Choose the project to set up. It must be the top folder of a Git working tree. Nothing is changed in "
                 "this step; it only previews.")
        first_attempt = True
        while True:
            if not first_attempt:
                if self.entry_setup:
                    self.straight = False
                    t.no_pauses = self.update
                self.entry_install_intent = self.entry_setup = False
            first_attempt = False
            self.begin_step(2)
            t.body(intro)
            answer = default if self.update else self.pick_project(default)
            if answer is None:
                t.screen_reset()
                self.begin_step(2)
                t.body(intro)
                answer, self.answer_raw = t.ask_text("Project path", default, home=self.home)
                if not answer:
                    continue
            folder = _resolve_dir(answer)
            self.candidate = folder or answer  # SUW-4: the summary of a stop names it though not yet accepted
            t.screen_reset()
            self.begin_step(2)
            if not folder and self.update:
                raise Stop(1, f"The update stopped: cannot open the project folder {answer}. Nothing was changed.")
            if not folder:
                guess = _resolve_dir(self.home + "/" + answer.lstrip("/")) if answer else ""
                for index, line in enumerate(steps.cannot_open(answer, self.answer_raw, guess or None)):
                    t.list_add("fail", line) if index == 0 else t.list_sub(line)
                if guess:
                    choice = t.menu(0, ["Use the path shown above", "Choose another path", "Quit"])
                    if choice == 1:
                        continue
                    if choice == 2:
                        raise Stop(1, "Stopped.")
                    folder = guess
                    t.screen_reset()
                    self.begin_step(2)
                else:
                    if t.menu(0, ["Choose another path", "Quit"]) == 1:
                        raise Stop(1, "Stopped.")
                    continue
            problem = self.basic_problem(folder)
            if problem:
                t.list_add("fail", folder)
                t.list_sub(problem)
                self.project_problem = problem
                self.choose_another()
                default = folder
                continue
            self.mode = "full"
            self.install_exists = False
            self.projects_undo = None
            if os.path.isfile(os.path.join(folder, ".codex", "orchestration", "install-manifest.json")):
                self.entry_install_intent = self.entry_setup = False
                self.install_exists = True
                if not self.update:  # Offered first next time once chosen, put back if refused; an update waits to be accepted.
                    self.remember_chosen(folder)
                t.list_add("ok", f"Project: {folder}")
                self.owner_key_notice()
                if not self.update:
                    t.body("An existing install was found in this project. Choose what to do.")
                    # S4-1: the recommended way first; Configure opens today's menu, unchanged.
                    first = t.menu(0, ["Update this project (recommended)", "Configure", "Quit"])
                    if first == 2:
                        raise Stop(0, "Stopped.")
                    choice = 0 if first == 0 else t.menu(0, [
                        "Update this project", "Update the install and walk through every step",
                        "Verify the install only", "Re-run the billing attestation only",
                        "Change the owner key passphrase", "Replace a lost owner key",
                        "Choose another path", "Quit"])
                    if choice == 6:
                        default = folder
                        continue
                    if choice == 7:
                        raise Stop(0, "Stopped.")
                    # S1-U2: the first entry is the update with no menu; it needs every check passed.
                    if choice == 0 and getattr(self, "checks_failed", False):
                        raise Stop(1, "The update stopped: it needs every check passed, and a check failed in "
                                      "step 1. Fix it and run ./setup.sh again. Nothing was changed.")
                    self.update = t.no_pauses = choice == 0
                    self.mode = ("full", "full", "verify", "attest", "passphrase", "replace")[choice]
                    t.screen_reset()
                    self.begin_step(2)
            elif self.update and self.answers is None:
                raise Stop(1, f"The update stopped: {folder} has no COCOLO install to update. Run ./setup.sh to "
                              "install it. Nothing was changed.")
            if self.mode != "full":
                if self.install_exists:  # Verify, attest, passphrase, replace: nothing is installed, so it is accepted now.
                    self.remember_project(folder)
                self.project = folder
                self.mark_step(2, "ok", self.project)
                return
            problem = self.managed_problem(folder)
            if problem:
                t.list_add("fail", folder)
                t.list_sub(problem)
                if self.update:
                    raise Stop(1, f"The update stopped ({self.managed_refusal_code}): " + problem + " Nothing was changed.")
                self.choose_another()
                default = folder
                continue
            refusal = self.update_refusal(folder) if self.install_exists else None
            if refusal is not None:
                # UPDFIX-1, UPDFIX-3 (L12.3): decided before the installer writes or commits anything, and before the
                # project is remembered (review 040-updfix-r1: a refused update changes no setup-projects entry).
                code, sentence = refusal
                self.forget_refused()
                t.list_add("fail", folder)
                t.list_sub(sentence)
                if self.update:
                    raise Stop(1, f"The update stopped ({code}): {sentence}.")
                self.record_failure(sentence.split(";")[0], refused_update_hint(code))
                self.choose_another(sentence)
                default = folder
                continue
            # An installed project is offered first next time, but only once it is really accepted: after the check
            # right before the install's --apply passes (review 040-s1-update, 040-updfix-r2c); see remember_accepted.
            self.accept_pending = folder if self.install_exists else None
            self.prepare_project_inputs(folder)
            t.screen_reset()
            self.begin_step(2)
            t.body(f"Previewing the install for: {folder}")
            status = self.run_installer("Previewing the install", "install", "--target", folder, *self.install_opts, draw=self.t.render)
            self.preview = self.last_reply
            t.screen_reset()
            self.begin_step(2)
            if status != 0:
                reason = self.explain_installer("The install preview was refused", self.manual_installer("install", folder))
                self.choose_another(reason)
                default = folder
                continue
            entries = effects.plan_entries(self.preview, folder, NATIVE_PACKAGE)
            planned = effects.plan_paths(entries) if self.preview is not None else None
            if planned is None:
                t.list_add("fail", folder)
                if self.preview is not None:
                    t.list_sub("Unsafe file name in managed paths (a control character, edge space or invalid text in a "
                               "file name). Nothing was changed.")
                else:
                    t.list_sub("The install plan could not be read. Nothing was changed.")
                self.record_failure("unsafe file name in managed paths", "refused before any change")
                self.choose_another("an unsafe file name in the managed paths, or an install plan that could not be read")
                default = folder
                continue
            self.project = folder
            self.plan, self.planned = entries, planned
            t.list_add("ok", f"Project: {self.project}")
            if self.install_exists:
                t.body("The install can be updated. Continue to choose providers.")
            else:
                t.body("A fresh install is possible. Continue to choose providers.")
            if self.entry_setup:
                self.straight = t.no_pauses = True
            if not self.update and not self.install_exists and not self.straight and not self.entry_install_intent:
                # S4-1: the recommended way first; Configure is the step-by-step setup as before.
                first = self.t.menu(0, ["Set up (recommended)", "Configure step by step", "Quit"])
                if first == 2:
                    raise Stop(0, "Stopped.")
                if first == 0:
                    self.straight = t.no_pauses = True
            choice = self.ask(["Continue", "Choose another path", "Quit"], implied=True)
            if choice == 1:
                default = folder
                continue
            if choice == 2:
                raise Stop(0, "Stopped.")
            self.mark_step(2, "ok", self.project)
            return

    # Step 3: providers ----------------------------------------------------------------------

    def step_providers(self) -> bool:
        t = self.t
        existing = os.path.join(self.project, ".codex", "orchestration", "provider-routing.json")
        self.routing_write = True
        self.begin_step(3)
        status, raw_routing = effects.read_routing(existing)
        if status == "refused" and _regular_size(existing) > effects.ROUTING_READ_LIMIT:
            t.list_add("fail", "provider-routing.json is larger than 1 MiB; refused")
            t.list_sub("Replace it with a regular file in the project, commit, and run setup again.")
            self.mark_step(3, "fail", "provider-routing.json refused")
            self.fail_reason = "provider configuration refused"
            self.failure_menu()
            return False
        if status == "refused":
            t.list_add("fail", "provider-routing.json is a symlink, not a regular file, or cannot be read safely; refused")
            t.list_sub("Replace it with a regular file in the project, commit, and run setup again.")
            self.mark_step(3, "fail", "provider-routing.json refused")
            self.fail_reason = "provider configuration refused"
            self.failure_menu()
            return False
        if self.answers is not None:
            chosen = self.answers["providers"]
            models = chosen["claude_models"] if chosen["claude"] == "on" else "-"
            self.routing_content = steps.provider_routing(chosen["codex"], chosen["claude"], models, chosen["bridge"])
            self.routing_write = not (status == "present" and raw_routing == self.routing_content.encode("utf-8"))
            if chosen["bridge"] == "on":
                self.profile_wanted = True
            self.codex_primary = chosen["codex"] == "on" or chosen["bridge"] == "on"
            t.list_add("ok", "Providers from the answers file")
            self.mark_step(3, "ok", f"codex={chosen['codex']} claude={chosen['claude']} bridge={chosen['bridge']}")
            return True
        if status == "present":
            t.body("This project already has a provider configuration (.codex/orchestration/provider-routing.json). "
                   "Keep it, or choose providers again and replace it.")
            if self.update:
                t.list_add("ok", "Keeping the existing provider configuration")
            if self.ask(["Keep the existing configuration", "Choose providers again"]) == 0:
                self.routing_write = False
                self.routing_content = raw_routing.decode("utf-8", "replace")
                if steps.routing_bridges(raw_routing):
                    self.profile_wanted = True
                if steps.codex_primary(raw_routing):
                    self.codex_primary = True
                self.mark_step(3, "ok", "kept existing configuration")
                return True
        if self.update:
            raise Stop(1, "The update stopped: the project has no provider configuration to keep "
                          "(.codex/orchestration/provider-routing.json). Run ./setup.sh to choose providers.")
        state, error = "111110", ""
        while True:
            self.begin_step(3)
            t.body("Choose which providers may run child agents in this project. Use Space to toggle, Enter to accept. "
                   "The Claude model rows only matter while Claude children are on.")
            t.body("'Let Codex sessions orchestrate Claude children' lets a Codex primary start Claude children. Codex "
                   "runs commands without network by default, so this needs the Codex orchestrator profile, which step 7 "
                   "offers to create.")
            if error:
                t.list_add("fail", error)
            state = t.toggles(state, ["Codex children", "Claude children", *(f"    {m}" for m in CLAUDE_MODELS_ALL),
                                      "Let Codex sessions orchestrate Claude children"])
            codex = "on" if state[0] == "1" else "off"
            claude = "on" if state[1] == "1" else "off"
            models = ",".join(m for index, m in enumerate(CLAUDE_MODELS_ALL) if state[2 + index] == "1")
            bridge = "on" if state[5] == "1" else "off"
            error = ""
            if claude == "off":
                models = "-"
                if bridge == "on":
                    error = "Bridging to Claude needs Claude children turned on."
            if not error:
                try:
                    self.routing_content = steps.provider_routing(codex, claude, models, bridge)
                except steps.ChoiceError as exc:
                    error, self.routing_content = str(exc), ""
            if not error:
                break
        self.begin_step(3)
        t.body("This will be written to .codex/orchestration/provider-routing.json in step 4:")
        t.body(self.routing_content.rstrip("\n"))
        if bridge == "on":
            self.profile_wanted = True
            t.body("Step 7 will offer the Codex orchestrator profile that bridging needs.")
        choice = t.menu(0, ["Looks right, continue", "Choose again", "Quit"])
        if choice == 1:
            return self.step_providers()  # As setup.sh: a profile wanted earlier stays wanted.
        if choice == 2:
            raise Stop(0, "Stopped.")
        self.codex_primary = codex == "on" or bridge == "on"
        self.providers_chosen = {"codex": codex, "claude": claude, "bridge": bridge}  # ONE-16: setup.run reports them
        self.mark_step(3, "ok", f"codex={codex} claude={claude} bridge={bridge}")
        return True

    # Step 4: install ------------------------------------------------------------------------

    def show_plan(self) -> None:
        t = self.t
        for kind, label, cap in (("ADD", "Files to add", 6), ("UPDATE", "Files to update (content differs)", 15),
                                 ("REMOVE", "Obsolete files to remove", 15)):
            rels = [rel for entry, rel in self.plan if entry == kind]
            t.list_add("info", f"{label}: {len(rels)}")
            for rel in rels[:cap]:
                t.list_sub(f"{kind} {rel}")
            if len(rels) > cap:
                t.list_sub(f"... and {len(rels) - cap} more")
        t.list_add("info", f"Files unchanged: {sum(entry == 'KEEP' for entry, _ in self.plan)}")
        local = sum(entry == "LOCAL" for entry, _ in self.plan)
        if local:
            t.list_add("info", f"Learning hooks: written for this checkout only, never committed ({local} files)")
        for entry, rel in self.plan:
            if entry == "UNTRACK":
                t.list_sub(f"Taken out of Git (now written for this checkout only): {rel}")
        for entry, rel in self.plan:
            if entry == "CONFIG":
                t.list_add("info", f"Project config: {rel}")

    def view_plan(self) -> None:
        self.t.view_text("\n".join(f"{entry} {rel}" for entry, rel in self.plan
                                   if entry in ("ADD", "UPDATE", "REMOVE", "UNTRACK")), "Full plan")

    def verify_install(self, draw=None) -> bool:
        status = self.run_installer("Verifying the install", "verify", "--target", self.project, draw=draw)
        if status == 0:
            self.t.list_add("ok", "Verification passed: the install is ready")
            return True
        if platform.system() == "Linux" and steps.verify_class(self.last_reply) == "linux-limited":
            self.verify_limited = True
            self.t.list_add("warn", "Verification is not ready: expected on Linux, because operational checks need "
                                    "macOS today.")
            self.t.list_sub("Everything else verified.")
            return False
        self.explain_installer("Verification is not ready yet", self.manual_installer("verify", self.project))
        return False

    def hooks_trust_line(self, trusted: bool) -> None:
        if trusted:
            self.t.list_add("info", "In Codex, open /hooks and trust the orchestrator's learning hooks (main checkout "
                                    "only)")
        else:
            self.t.list_add("warn", f"Do not trust the orchestrator's learning hooks in Codex yet: {self.runtime_why}")

    def step_install(self) -> bool:
        t = self.t
        project = self.project
        self.begin_step(4)
        t.body("Close every Codex session in this project first.")
        t.body(f"Install into: {project}")
        self.show_plan()
        t.body("This adds or updates files under .codex, .agents and .claude, then writes "
               ".codex/orchestration/provider-routing.json. Choosing Install also prepares your private "
               "CoCoLo state folder if it has never existed. Those empty private folders may remain if a later "
               "installation check refuses; no learning records are created by preparation.")
        while True:
            if self.entry_install_intent and not t.confirms_preview:
                # Installation was explicitly chosen before the first guarded
                # check. Review the same full plan without asking Install again.
                self.entry_install_intent = False
                if any(entry in ("ADD", "UPDATE", "REMOVE", "UNTRACK") for entry, _ in self.plan):
                    self.view_plan()
                t.body("Installation was chosen at entry. Review the plan above before continuing.")
                choice = 0 if t.menu(0, ["Continue", "Quit"]) == 0 else 3
            else:
                # An established home's Set up choice followed project selection.
                # Keep its straight-through behavior. A fresh entry's consent was
                # consumed above and cannot stand in for a later attempt.
                choice = self.ask(["Install now", "Show the full list of files", "Skip the install", "Quit"],
                                  implied=not self.entry_setup, preview=True)
            if choice == 1:
                self.view_plan()
                continue
            if choice in (0, 2, 3):
                break  # anything else is not an answer to this preview: ask again, never install
        if choice == 2:
            self.remember_accepted()  # nothing is written, so nothing can refuse it
            self.mark_step(4, "skip", "install skipped")
            return True
        if choice == 3:
            self.remember_accepted()
            raise Stop(0, "Stopped.")
        t.screen_reset()
        self.begin_step(4)
        refusal = self.update_refusal(project) if self.install_exists else None  # UPDFIX-3: again, right before the first write
        if refusal is not None:
            code, sentence = refusal
            self.forget_refused()
            t.list_add("fail", project)
            t.list_sub(sentence)
            if self.update:
                raise Stop(1, f"The update stopped ({code}): {sentence}.")
            self.record_failure(sentence.split(";")[0], refused_update_hint(code))
            self.mark_step(4, "fail", code)
            self.fail_reason = code
            self.failure_menu()
            return False
        if not self.prepare_update_takeover():
            self.mark_step(4, 'fail', 'update hand-over not finished')
            self.fail_reason = 'update hand-over not finished'
            if self.update:
                raise Stop(1, f'The update hand-over did not finish. Run {steps.update_command(project)} to finish.')
            self.failure_menu()
            return False
        if self.install_exists:
            effects.installer().project_writer_fd(Path(project))
        if self.takeover_active and handover.wizard_update() is not None and self.update_refusal(project):
            self.forget_refused()
            raise Stop(1, f'The hand-over could not be verified. Run {steps.update_command(project)} to resume.')
        self.remember_accepted()  # the last check that can refuse has passed
        if self.run_installer("Installing", "install", "--target", project, *self.install_opts, "--apply",
                              draw=t.render) != 0:
            if self.install_exists:
                self.discard_prepared_bytecode(project)
            t.screen_reset()
            self.begin_step(4)
            self.explain_installer("The install failed", self.manual_installer("install", project, apply=True))
            t.list_sub("The installer rolls back a partial install where it can.")
            if self.takeover_active:
                outcome = self.takeover_outcome
                lost = outcome['lost']
                if outcome.get('phase') == 'authorized':
                    t.list_sub("The collector stays paused until the update installs the new files.")
                t.list_sub("The update stopped at step 4. The old service was stopped and "
                           f"{lost} child " + ('run ended' if lost == 1 else 'runs ended') + " as lost. "
                           f"This project's records now belong to CoCoLo {outcome['version']}. "
                           f"Run the update again to finish: {steps.update_command(project)}.")
            self.mark_step(4, "fail", "install failed")
            self.fail_reason = "install failed"
            self.failure_menu()
            return False
        applied = self.last_reply
        self.install_applied = True  # UPDFIX-4: from here the project's files are the new version's
        if not self.takeover_checkpoint('installed'):
            self.mark_step(4, 'fail', 'update hand-over not finished')
            self.fail_reason = 'update hand-over not finished'
            return False
        t.screen_reset()
        self.begin_step(4)
        t.list_add("ok", "Packages installed")
        notice = steps.enforcement_lines(applied)  # D1067: S53g is not offered; an earlier test install is reported
        if notice:
            t.list_add("warn", notice[0])
            for line in notice[1:]:
                t.list_sub(line)
        before = self.last_rc
        self.hooks_trusted = self.runtime_matches()
        self.last_rc = before
        self.hooks_trust_line(self.hooks_trusted)
        if self.routing_write:
            try:
                effects.write_project_routing(project, self.routing_content)
                t.list_add("ok", "Wrote .codex/orchestration/provider-routing.json")
            except (effects.EffectRefused, OSError):
                t.list_add("fail", "Could not write provider-routing.json")
                t.list_sub("The destination is a symlink, or its folders are not real folders inside the project.")
                self.record_failure("provider-routing.json not written", "destination refused or not writable")
                self.mark_step(4, "fail", "provider routing not written")
                self.fail_reason = "provider routing not written"
                self.failure_menu()
                return False
        else:
            t.list_add("ok", "Kept the existing provider-routing.json")
        candidates, paths_rc = self.commit_candidates(applied)
        paths_problem = "unsafe file name in managed paths" if paths_rc == 3 else ("failed" if paths_rc else "")
        paths_ok = bool(candidates) and not paths_problem
        nothing = False
        ignored_n = 0
        git_safe = effects.git_helpers(project) == []
        if paths_ok:
            self.commit_paths = steps.changed_paths(effects.git_changes(project, candidates) if git_safe else None,
                                                    candidates)
            ignored = effects.git_ignored(project, candidates) if git_safe else None
            ignored_n = (len(ignored) if ignored is not None else 0) + (ignored is None)
            nothing = not self.commit_paths and ignored_n == 0
            if ignored is None:
                t.list_add("warn", "Git could not check whether installed files are ignored, so setup cannot tell "
                                   "whether anything needs committing.")
            if ignored:
                t.list_add("warn", "Some installed files are ignored by the project's .gitignore, so Git will not "
                                   "commit them:")
                for path in ignored[:5]:
                    t.list_sub(steps.plain(path))
                if len(ignored) > 5:
                    t.list_sub(f"... and {len(ignored) - 5} more")
        else:
            self.commit_paths = []
        commit_done = False
        if paths_ok and not self.commit_paths and ignored_n > 0:
            self.commit_state = "failed"
            self.last_rc = 1
            self.record_failure("installed files are ignored by .gitignore or could not be checked",
                                "check .gitignore and git status yourself, add the files with git add -f if needed, "
                                "then choose Verify")
            t.list_sub("Nothing was committed. Check .gitignore and git status yourself (git add -f adds an ignored "
                       "file), then run ./setup.sh again and choose Verify.")
        elif nothing:
            t.list_add("ok", "Nothing to commit: the project already has these files committed")
            self.commit_state = "nothing"
            commit_done = True
        elif not paths_ok:
            if paths_problem == "unsafe file name in managed paths":
                self.last_rc = 3
                self.record_failure("commit refused", "unsafe file name in managed paths")
                t.list_add("fail", "Unsafe file name in managed paths; nothing was staged or committed")
            else:
                self.last_rc = paths_rc
                self.record_failure("commit failed: no paths to commit", "the path list could not be built")
                t.list_add("fail", "commit failed: no paths to commit (nothing was staged)")
            self.commit_state = "failed"
        else:
            commit_done = self.commit_screen(project)
        self.uncommitted = steps.uncommitted_display(effects.git_changes(project, list(MANAGED)),
                                                     effects.git_helpers(project) == [])
        if self.commit_state == "committed" and self.uncommitted:
            commit_done = False
            self.commit_state = "failed"
            self.failure_detail("The commit left files uncommitted", "Some managed files are still uncommitted. Commit "
                                "them yourself, then run ./setup.sh again and choose Verify.")
        if ignored_n > 0 and self.commit_state != "failed":
            commit_done = False
            self.last_rc = 1
            self.record_failure("installed files are ignored by .gitignore or could not be checked",
                                "check .gitignore and git status yourself, add the files with git add -f if needed, "
                                "then choose Verify")
            t.list_sub("Some files were not committed. Check .gitignore and git status yourself (git add -f adds an "
                       "ignored file), then run ./setup.sh again and choose Verify.")
        self.commit_state, note = steps.commit_outcome(self.commit_state, "", ignored_n)
        if self.commit_state == "committed":
            t.list_add("ok", "Committed the installed files (not pushed)")
        elif self.commit_state == "committed_stale":
            t.list_add("warn", "Committed the installed files (not pushed), but Git's index was not updated")
        elif self.commit_state == "not_committed":
            t.list_add("skip", "Commit left to you; verification needs the files committed")
        verified = self.verify_install(draw=t.render)
        if verified:
            base = "installed and verified"
        elif self.verify_limited:
            base = "installed; verify not ready on Linux (known limitation)"
        elif not commit_done:
            base = "installed, not yet verified"
        else:
            base = "installed but verification failed"
        if self.commit_state == "failed" or (not verified and not self.verify_limited and commit_done):
            self.mark_step(4, "fail", f"{base}; {note}")
            self.failed_any = True
        else:
            self.mark_step(4, "ok", f"{base}; {note}")
            self.remember_project(project)
        self.ask(["Continue"], implied=True)
        return True

    def commit_candidates(self, applied) -> tuple[list[str], int]:
        """setup.sh's `pj paths`, run as a process as there (the tests' path-helper fault stands in for
        it): the paths that may be committed, and the helper's exit status (3: an unsafe name)."""
        apply_file, plan_file = self.logdir / "apply.json", self.logdir / "plan-paths.nul"
        apply_file.write_text(json.dumps(applied if isinstance(applied, dict) else {}))
        plan_file.write_bytes(b"".join(rel.encode("utf-8") + b"\0" for rel in self.planned))
        status, out, _err = inproc.execute("helper", ["paths", str(apply_file), self.project, str(plan_file),
                                                      self.git or "git"])
        done = subprocess.CompletedProcess([], status, out, b"")
        if done.returncode != 0:
            return [], done.returncode
        return [item.decode("utf-8", "surrogateescape") for item in done.stdout.split(b"\0") if item], 0

    def commit_screen(self, project: str) -> bool:
        """W5.3: exactly the paths to commit, the commands to commit by hand, then Commit now."""
        t = self.t
        count = len(self.commit_paths)
        quoted = steps.shell_quote(project)
        t.body(steps.commit_body(count))
        for entry, rel in self.plan:
            if entry == "UNTRACK" and rel in self.commit_paths:
                t.list_cmd(f"git -C {quoted} --literal-pathspecs rm --cached -q -- {steps.shell_quote(rel)}   # first; "
                           "leave it out of the add below")
        t.list_cmd(f"git -C {quoted} --literal-pathspecs add -A -- <the {count} paths below>")
        t.list_cmd(f'git -C {quoted} --literal-pathspecs commit -m "{COMMIT_MSG_1}" -m "{COMMIT_MSG_2}" -- '
                   "<the same paths>")
        for line in steps.first_ten(self.commit_paths):
            t.list_sub(line)
        while True:
            choice = self.ask(["Commit now (recommended)", "I will commit myself", "Show every path"],
                              0 if self.answer("commit", True) else 1)
            if choice != 2:
                break
            t.view_text("\n".join(self.commit_paths), "Paths to commit")
        t.screen_reset()
        self.begin_step(4)
        t.list_add("ok", "Packages installed")
        self.hooks_trust_line(self.hooks_trusted)
        self.commit_state = "not_committed"
        if choice != 0:
            return False
        t.render()
        self.commit_state = "failed"
        helpers = effects.git_helpers(project)
        if helpers != []:
            self.last_rc = 1
            self.failure_detail("Not committed", self.git_helpers_text(helpers) + " Commit the files yourself, then run "
                                "./setup.sh again and choose Verify.")
            return False
        # As setup.sh: the installer's git tool, under the runner. It prints only its own fixed refusal
        # sentence (Git's own output stays inside it), which is shown for a refusal.
        status = self.run_inproc_op("Committing", "git", ["commit", project, COMMIT_MSG_1, COMMIT_MSG_2,
                                                           *self.commit_paths], scope="git")
        state, line = steps.commit_status(status)
        if state == "committed":
            self.commit_state = "committed_stale" if line else "committed"
            if line:
                self.t.list_add("warn", line)
            return True
        if state == "nothing":
            self.commit_state = "nothing"
            self.t.list_add("ok", "Nothing to commit: the project already has these files committed")
            return True
        why = ""
        if status == 2 and self.t.last_err:  # The git tool's own fixed refusal sentence.
            try:
                why = steps.plain(Path(self.t.last_err).read_text(errors="replace").strip())[:200]
            except OSError:
                why = ""
        self.failure_detail("The commit did not go through", steps.COMMIT_REFUSED_HINT)
        if why:
            self.t.list_sub(f"Reason: {why}")
        return False

    # Step 5: collector ----------------------------------------------------------------------

    def version_hint(self) -> None:
        why = steps.reason(self.last_reply, self.last_fixed)
        if any(word in why for word in ("authorized runtime", "newer", "other_version", "runtime_mismatch",
                                        "collector_runtime")):
            self.t.list_sub("The shared collector is authorised for a different version, so other projects on the old "
                            "version need updating (run this setup there).")

    def review_legacy_state(self) -> list[str] | None:
        """W6.2: the approval learning-register needs ([] with no old records); None when the owner
        declines or the old records cannot be checked."""
        import re
        t = self.t
        report = effects.legacy_report()
        if not isinstance(report, dict) or type(report.get("present")) is not bool:
            t.list_add("fail", "Setup could not check for old orchestrator records safely; nothing was moved.")
            return None
        if report["present"] is False:
            return []
        created = steps.plain(steps.get(report, "created"))
        signer = steps.plain(steps.get(report, "signer_key"))
        current = steps.plain(steps.get(report, "current_key"))
        match = steps.get(report, "match")
        digest = steps.get(report, "signers_sha256")
        if steps.get(report, "usable") != "true" or not re.fullmatch(r"[0-9a-f]{64}|none", digest):
            t.list_add("fail", "Your old orchestrator records (~/Library/Application Support/codex-agents) cannot be "
                               "checked safely, so they are not moved.")
            t.list_sub("Move that folder out of the way yourself if it is not yours, then run setup again.")
            return None
        t.list_add("warn", "Your orchestrator records are still in the old folder ~/Library/Application "
                           f"Support/codex-agents (created {created or 'at an unknown time'}).")
        t.list_sub(f"Owner key in those records: {signer or 'none'}")
        t.list_sub(f"Your owner key file ~/.ssh/codex-agents-owner.pub: {current or 'not found'}")
        if match == "true":
            t.list_add("ok", "They match: these records name your owner key.")
        elif match == "false":
            t.list_add("warn", "They do not match: these records may not be yours. Choose No unless you know why.")
        else:
            t.list_add("info", "Setup cannot compare them; check the owner key above yourself.")
        t.body("Move these records to the protected folder? [Y/n]")
        choice = self.choice_needed("move_records", "records_need_owner_choice: the earlier records can be moved "
                                    "only when you choose to", ["Yes, move them", "No, leave them where they are"])
        t.screen_reset()
        self.begin_step(5)
        if choice != 0:
            t.list_add("skip", "The old records were not moved, so the collector was not registered.")
            return None
        return ["--move-legacy-state", digest]

    def settle_legacy_state(self) -> None:
        """D1413: review and move before the first guarded project/provider effect.

        No scratch folder, project record or installer preparation precedes consent.
        Only the existing runtime move is used; schema changes wait for registration.
        """
        if self.legacy_settled:
            return
        self.begin_step(1)
        approval = self.review_legacy_state()
        if approval is None:
            self.t.render()
            raise Stop(1, "Setup stopped: old records were not moved.")
        if not approval:
            self.legacy_settled = True
            return

        def move(upgrade=False):
            self.legacy_move_uncertain = True
            done = self.owner_tool("move-reviewed-state", "--project-root", self.start_dir,
                                   *approval, *(["--upgrade-ledger"] if upgrade else []))
            try:
                reply = json.loads(done.stdout)
            except (ValueError, UnicodeError):
                reply = None
            self.last_reply = reply
            return done.returncode, reply

        status, reply = move()
        if status != 0 and steps.get(reply, "reason_code") == "ledger_upgrade_required":
            self.legacy_move_uncertain = False  # the runtime's pre-mutation refusal
            if not self.approve_ledger_upgrade():
                self.t.render()
                raise Stop(1, "Setup stopped: the records upgrade was declined; the old records were not moved.")
            self.legacy_upgrade_approved = self.ledger_upgrade_approved = True
            status, reply = move(True)  # identical reviewed digest, separate upgrade consent
        moved = steps.get(reply, "state_moved")
        if moved.startswith("/"):
            self.legacy_moved_aside = moved
            self.t.list_add("info", "Kept the old copy at: " + steps.plain(moved))
        if status != 0 or steps.get(reply, "ready") != "true" or not moved.startswith("/"):
            self.t.list_add("fail", "The approved old records could not be moved safely. Setup stopped.")
            self.t.render()
            raise Stop(1, "Setup stopped: the approved old records move did not finish safely.")
        self.legacy_move_uncertain = False
        self.legacy_settled = True
        self.t.list_add("ok", "Moved your old records to the protected folder.")
        self.t.render()

    def approve_ledger_upgrade(self) -> bool:
        t = self.t
        t.list_add("warn", "Your orchestrator records were written by an earlier version of the orchestrator.")
        t.list_sub("Setup can upgrade them now. It first keeps a checked copy of everything as it is, in the same "
                   "protected folder.")
        t.list_sub("Every project on this machine shares these records. The update hands over this project's service. "
                   "Other projects keep running. Their results cannot be recorded until you run this setup for each of them.")
        t.body("Upgrade the records now? [Y/n]")
        choice = self.choice_needed("upgrade_records", "records_need_owner_choice: the earlier records can be "
                                    "upgraded only when you choose to", ["Yes, upgrade them", "No, leave them as they are"])
        t.screen_reset()
        self.begin_step(5)
        if choice != 0:
            t.list_add("skip", "The records were not upgraded, so the collector was not registered. Nothing was "
                               "changed.")
            t.list_sub("This project cannot use the orchestrator until you upgrade them (run setup again) or install "
                       "the earlier version here again.")
            return False
        return True

    def wait_collector_ready(self, draw=None) -> bool:
        """W6.6: a collector that is still starting is asked again, with the time shown."""
        import time
        started = time.monotonic()
        label = "Checking collector status"
        while True:
            self.run_owner_cli(label, "learning-status", "--project-root", self.project, draw=draw)
            draw = None
            for warning in steps.status_warnings(self.last_reply):
                if getattr(self, "takeover_active", False) and warning.startswith(steps.OWN_HAND_OVER_NOTICE):
                    continue  # SUW-1: this wizard is finishing that hand-over right now (complete runs in step 5)
                self.t.list_add("warn", warning)
            if steps.get(self.last_reply, "ready") == "true":
                return True
            if steps.get(self.last_reply, "reason_code") not in ("status_collector_transport_unavailable",
                                                                  "status_account_unavailable",
                                                                  "status_ledger_busy"):  # S1-H1a-6c
                return False
            waited = int(time.monotonic() - started)
            if waited >= self.collector_ready_seconds:
                return False
            label = f"Waiting for the collector to start ({waited}s)"
            time.sleep(1)

    def step_collector(self) -> None:
        t = self.t
        self.begin_step(5)
        if not os.path.isfile(os.path.join(self.project, ".codex", "orchestration", "cli.py")):
            t.list_add("skip", "The project CLI is not installed, so the collector cannot be registered.")
            self.mark_step(5, "skip", "no installed CLI")
            t.pause()
            return
        t.body("The learning collector is a small local service that records run outcomes on this machine only. One "
               "collector is shared by every project on this machine. This step registers this project with it and "
               "starts it.")
        t.body("Command: this setup's own orchestrator, learning-register --project-root <project>, then "
               "learning-status.")
        choice = self.ask(["Register now", "Skip this step", "Quit"], implied=True)
        if choice == 1:
            self.mark_step(5, "skip", "skipped")
            return
        if choice == 2:
            raise Stop(0, "Stopped.")
        t.screen_reset()
        self.begin_step(5)
        if not self.runtime_matches():
            self.runtime_refusal()
            self.mark_step(5, "fail", "orchestrator differs from this setup")
            t.pause()
            return
        legacy = [] if self.legacy_settled else self.review_legacy_state()
        if legacy is None:
            self.mark_step(5, "skip", "old records not moved")
            t.pause()
            return
        # An update already prepared the protected copy before handover.
        # A new project only became eligible after the installer wrote it.
        # Registration needs that copy even when the commands rule is skipped.
        if self.install_applied and not self.install_exists and not self.prepare_bytecode_update():
            self.mark_step(5, "fail", "collector runtime preparation failed")
            t.pause()
            return
        approval = ['--upgrade-ledger'] if self.ledger_upgrade_approved else []
        status = self.run_owner_cli("Registering the collector", "learning-register", "--project-root", self.project,
                                    *approval, *legacy, draw=self.t.render)
        moved = steps.get(self.last_reply, "state_moved") or self.legacy_moved_aside
        if status != 0 and steps.get(self.last_reply, "reason_code") == "ledger_upgrade_required":
            if not self.approve_ledger_upgrade():
                self.mark_step(5, "skip", "records not upgraded")
                t.pause()
                return
            status = self.run_owner_cli("Upgrading your records and registering the collector", "learning-register",
                                        "--project-root", self.project, "--upgrade-ledger", *legacy, draw=self.t.render)
            copy = steps.get(self.last_reply, "state_moved")
            if copy.startswith("/"):
                moved = copy
        # setup.sh judges registration by its exit status, not by a field of the reply.
        reply = {**(self.last_reply if isinstance(self.last_reply, dict) else {}), "ready": status == 0}
        _, lines = steps.registration_outcome(reply, moved if moved.startswith("/") else None)
        if status != 0:
            self.failure_detail("Collector registration failed")
            self.version_hint()
            for line in lines[1:]:
                t.list_sub(line)
            self.mark_step(5, "fail", "registration failed")
            t.pause()
            return
        t.list_add("ok", lines[0])
        for line in lines[1:]:
            t.list_add("info", line)
        if self.wait_collector_ready(draw=t.render):
            version = steps.get(self.last_reply, "collector_runtime_version")
            t.list_add("ok", f"Collector status: ready (runtime {version})")
            # S1-U8: the project's new service starts now, so it closes what an earlier one left.
            if self.run_owner_cli("Starting this project's service", "learning-start-project-service",
                                  "--project-root", self.project, draw=t.render) != 0:
                reason = steps.get(self.last_reply, "reason_code") or "project_service_unavailable"
                self.failure_detail("This project's service did not start")
                self.mark_step(5, "fail", f"the project's service did not start ({reason})")
                t.pause()
                return
            t.list_add("ok", "This project's service: running")
            self.login_start_step()
            self.vm_step()
            if not self.takeover_checkpoint('complete'):
                t.list_add('fail', f'Update hand-over not finished. Run {steps.update_command(self.project)} to finish.')
                self.mark_step(5, 'fail', 'update hand-over not finished')
                t.pause()
                return
            self.mark_step(5, "ok", "registered, ready")
        else:
            self.failure_detail("Collector status: not ready")
            self.version_hint()
            self.mark_step(5, "fail", "not ready")
        t.pause()

    def login_start_step(self) -> None:
        """E1 (RS-11, decision 90.11 A): the question about starting the collector at login, once, with
        the answer kept beside the project list. An update never asks and never creates an entry, whatever its
        answers file says (E1-4, E1-9): it only keeps an entry the owner said yes to current. Configure step by
        step offers to turn it off or on again. Nothing here ends the step badly."""
        t = self.t
        projects = self.projects_file()
        state = projects.parent.parent if projects is not None else None
        kind = login_start.kind_for(sys.platform)
        cli = Path(self.project) / ".codex" / "orchestration" / "cli.py"
        argv = []
        if state is not None and cli.is_file():
            argv = self.python_argv(str(cli.resolve()), "learning-serve", "--state-root", str(state))
        answer_file = projects.parent / "login-start" if projects is not None else None
        log_dir = login_start.log_folder(state) if state is not None else ""
        if self.update:
            outcome = "answered" if login_start.read_answer(answer_file) is not None else "not_asked"
        else:
            outcome = login_start.offer(
                home=self.home, kind=kind, answer_file=answer_file, argv=argv, log_dir=log_dir,
                runner=login_start.terminal_runner(t), uid=os.getuid(), ask=lambda items: t.menu(0, items),
                show=t.body, configure=not self.straight, digest=effects.active_runtime_digest(state))
        # E1-8/E1-9: consent kept and the runtime or its path changed: the entry is written again, never asked about,
        # and only for the runtime the collector's own check accepts; one that cannot be brought up to date is
        # reported stale with a fixed reason.
        if outcome in ("unsupported", "no_place", "failed"):
            status, rewrote = login_start.Status("off"), False
        else:
            status, rewrote = login_start.refresh(
                home=self.home, kind=kind, answer_file=answer_file, argv=argv, log_dir=log_dir,
                runner=login_start.terminal_runner(t), uid=os.getuid(), state_root=state)
        lines = {"installed": ("ok", "Login start: on. The collector starts when you log in and restarts after a crash."),
                 "declined": ("skip", "Login start: not now. Choose Configure -> Configure step by step to turn it on."),
                 "kept": ("ok", "Login start: kept on."),
                 "removed": ("ok", "Login start: removed. The collector no longer starts at login."),
                 "left_off": ("skip", "Login start: left off."),
                 "failed": ("warn", "Login start: not changed. The collector still works; run setup again to retry."),
                 "unsupported": ("skip", "Login start: not available on this system."),
                 "no_command": ("skip", "Login start: not offered (the collector command is not available here)."),
                 "not_remembered": ("warn", "Login start: done, but your answer could not be kept, so setup may ask again."),
                 "no_place": ("skip", "Login start: not offered (no private place to keep your answer)."),
                 "cancelled": ("skip", "Login start: left as it was."),
                 "not_asked": ("skip", "Login start: not asked about during an update.")}.get(outcome)
        if rewrote:
            t.list_add("ok", "Login start: refreshed for the updated collector.")
        elif status.state == "stale":
            t.list_add("warn", f"Login start: stale ({status.reason}). The collector still works; run ./setup.sh and "
                               "choose Configure -> Configure step by step to refresh it.")
        elif outcome == "answered":
            t.list_add("ok" if status.state == "on" else "skip", f"Login start: {status.state}.")
        elif lines is not None:
            t.list_add(*lines)

    def vm_step(self) -> None:
        """S19b-4 (S19-5, SW-10, decision 85): CoCoLo's own podman machine, asked about once the collector runs.
        Only while this setup's orchestrator runs children in containers, and never in an update. It reads (system,
        podman's fixed path, the machine names), asks the pick-list, and runs the init command only after an explicit
        yes; then it stores the machine setting. Nothing here ends the step badly."""
        if self.update or not effects.containers_on():
            return
        t = self.t
        system = platform.system()
        podman = effects.podman_path() if system == "Darwin" else None
        names = effects.machine_names(podman) if podman else []
        if names is None:
            t.list_add("warn", "Containers: podman's machines could not be listed, so CoCoLo's machine was not set "
                               "up. Run setup again.")
            return
        question = steps.vm_question(system, podman, names)
        if question.kind == "skip":
            t.list_add("skip", "Containers: " + question.explanation)
            return
        if question.kind == "keep":
            if effects.stored_machine_name() == question.machine:
                t.list_add("ok", "Containers: " + question.explanation)
            else:
                t.list_add("warn", f"Containers: CoCoLo's machine ({question.machine}) exists, but user-settings.json "
                                   "does not name it, so no child runs in a container yet (see docs/configuration.md).")
            return
        t.body(question.explanation)
        index = t.menu(question.default, question.items)
        if index == len(steps.VM_SIZES):
            t.list_add("skip", "Containers: " + steps.vm_plan(question, index, "").note)
            return
        workspace = effects.vm_workspace()
        if workspace is None:
            t.list_add("warn", "Containers: CoCoLo's private folder could not be found, so no machine was created.")
            return
        root, base = workspace
        try:
            plan = steps.vm_plan(question, index, root, base)
            shared = steps.vm_workspace_root(root, base)
        except steps.ChoiceError as error:
            t.list_add("warn", f"Containers: {error}; no machine was created.")
            return
        size = steps.VM_SIZES[index]
        t.body(f"This creates CoCoLo's machine ({size.label}, stopped) sharing only {shared}. Command: podman "
               + " ".join(plan.argv) + ". Create it now?")
        if t.menu(1, ["Yes, create it", "No, not now"]) != 0:
            t.list_add("skip", "Containers: CoCoLo's machine was not created and nothing ran. Run setup again to "
                               "create it.")
            return
        if not effects.ensure_folder(shared):
            t.list_add("warn", "Containers: CoCoLo's private folder could not be made, so no machine was created.")
            return
        if self.run("Creating CoCoLo's machine", [podman, *plan.argv]) != 0:
            t.list_add("warn", "Containers: CoCoLo's machine could not be created, so nothing was stored. Run setup "
                               "again to retry.")
            return
        error = effects.store_machine({"name": steps.VM_NAME, "memory_mib": size.memory_mib, "cpus": size.cpus,
                                       "disk_gib": size.disk_gib, "workspace_root": shared, "workspace_base": base})
        if error is not None:
            t.list_add("warn", f"Containers: CoCoLo's machine was created, but its setting was not stored: {error}.")
            return
        t.list_add("ok", f"Containers: CoCoLo's machine was created ({size.label}); the health check starts it.")

    # Step 6: billing and the owner key ------------------------------------------------------

    def owner_key_notice(self) -> None:
        line = steps.owner_key_notice(effects.owner_key_report())
        if line == "mismatch":
            self.t.list_add("warn", "The owner key file does not match its record, so nothing can be signed or run.")
            self.t.list_sub("If you did not change it, a program may have. Choose Configure, then Replace a lost owner key.")
        elif line:
            self.t.list_add("info", f"Owner key last replaced: {line}. If that was not you, replace it again.")

    def no_cli(self, step: int, text: str) -> bool:
        if os.path.isfile(os.path.join(self.project, ".codex", "orchestration", "cli.py")):
            return False
        self.t.list_add("skip", text)
        self.mark_step(step, "skip", "no installed CLI")
        self.t.pause()
        return True

    def runtime_refused(self, step: int) -> bool:
        if self.runtime_matches():
            return False
        self.t.screen_reset()
        self.begin_step(step)
        self.runtime_refusal()
        self.mark_step(step, "fail", "orchestrator differs from this setup")
        self.t.pause()
        return True

    def already_attested(self) -> bool:
        """S4-3 (owner decision 37): an update or an answers-file re-run skips attest.py only when every enabled provider is
        observed now and the status says its current account is attested (steps.billing_current)."""
        try:
            path = Path(self.project) / ".codex" / "orchestration" / "provider-routing.json"
            descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(descriptor, "rb") as handle:
                routing = handle.read(65537).decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return False
        if len(routing) > 65536:
            return False
        observed = {}
        for name in steps.enabled_providers(routing):
            status = self.run_owner_cli(f"Observing {name}", "provider-observe", "--provider", name,
                                        "--project-root", self.project)
            observed[name] = status == 0 and type(self.last_reply) is dict and self.last_reply.get("ready") is True
            if not observed[name]:
                return False
        if self.run_owner_cli("Checking attestations", "learning-status", "--project-root", self.project) != 0:
            return False
        return steps.billing_current(routing, observed, self.last_reply)

    def step_billing(self) -> None:
        t = self.t
        self.begin_step(6)
        if self.no_cli(6, "The project CLI is not installed, so attestation is not possible yet."):
            return
        # Owner decision 37: an update and an answers-file re-run skip a signature that is still current;
        # the answers file's billing_sign_again asks for a new one, and the step-by-step menu offers it.
        again = self.answers is not None and self.answers.get("billing_sign_again") is True
        signed = False
        if (self.update and not again) or (self.mode == "full" and not self.update):
            signed = self.already_attested()
        if self.update and not again and signed:
            t.list_add("ok", "Every enabled provider's current account is already attested; no passphrase needed")
            if self.answers is not None:
                t.list_sub('To sign again, set "billing_sign_again": true in the answers file.')
            else:
                t.list_sub('To sign again, run ./setup.sh, choose Configure, then "Re-run the billing attestation only".')
            self.mark_step(6, "ok", "already attested")
            return
        t.body("No child agent runs until you confirm that each account cannot be charged beyond its subscription. "
               "This is a statement about your own billing settings, which only you can check.")
        t.body("Only you can sign it: attest.py asks for your owner key's passphrase, and a passphrase is what stops a "
               "program, including an AI agent, from signing in your name. The next screens belong to attest.py; this "
               "wizard will not touch them.")
        if self.mode == "full":
            if signed:
                t.body("This project's billing statements are signed and current for every enabled provider.")
                # Owner decision 37 (review 040-screens-r1 MED-2): signing again is opt-in, so Keep is the first
                # entry, the one a bare Enter and every no-menu answer (ask's index 0) takes.
                choice = self.ask(["Keep the current signature", "Sign again", "Quit"], implied=True)
                if choice == 0:
                    self.mark_step(6, "ok", "already attested")
                    return
                choice = 0 if choice == 1 else choice  # Sign again goes on to attest.py like Start the attestation
            else:
                choice = self.ask(["Start the attestation", "Skip for now", "Quit"], implied=True)
                if choice == 1:
                    self.mark_step(6, "skip", "not attested yet")
                    return
        else:
            choice = t.menu(0, ["Start the attestation", "Back to the main menu", "Quit"])
            if choice == 1:
                self.go_back = True
                return
        if choice == 2:
            raise Stop(0, "Stopped.")
        if self.runtime_refused(6):
            return
        while True:
            status = self.handoff(self.python_argv(str(ATTEST), "--target", self.project))
            t.screen_reset()
            self.begin_step(6)
            if status == 0:
                t.list_add("ok", "attest.py ran. Check its summary for which providers it listed as attested.")
                self.mark_step(6, "ok", "attestation ran; check which providers were attested")
                break
            t.list_add("fail", f"attest.py stopped with exit code {status} (see its message)")
            self.mark_step(6, "fail", "attestation incomplete")
            retry = self.retry_menu()
            if retry == "try":
                t.screen_reset()
                self.begin_step(6)
                continue
            if retry == "back":
                self.go_back = True
            return
        t.pause()

    def step_replace_key(self) -> None:
        t = self.t
        self.begin_step(6)
        if self.no_cli(6, "The project CLI is not installed, so the key cannot be replaced from here."):
            return
        t.body("Use this only if you can no longer unlock your owner key. It creates a new key with a new passphrase. "
               "Billing statements signed with the old key stop counting in every project, so each project needs "
               "signing again before its children run. This project is signed straight after.")
        choice = t.menu(0, ["Replace the owner key", "Back to the main menu", "Quit"])
        if choice == 1:
            self.go_back = True
            return
        if choice == 2:
            raise Stop(0, "Stopped.")
        if self.runtime_refused(6):
            return
        status = self.handoff(self.python_argv(str(ATTEST), "--target", self.project, "--replace-owner-key"))
        t.screen_reset()
        self.begin_step(6)
        if status == 0:
            t.list_add("ok", "The owner key was replaced and this project was signed.")
            self.mark_step(6, "ok", "owner key replaced; project signed")
        else:
            t.list_add("fail", f"This did not finish cleanly (exit code {status}, see its message)")
            t.list_sub("If the key was replaced, choose Configure, then Re-run the billing attestation only. If not, choose this option "
                       "again.")
            self.mark_step(6, "fail", "owner key replacement incomplete")
        t.pause()

    def step_passphrase(self) -> None:
        t = self.t
        self.begin_step(6)
        t.body("This changes the passphrase on your owner key, the key you sign the billing statement with. You will be "
               "asked for the current passphrase, then a new one twice. You type them straight into ssh-keygen; this "
               "wizard never sees them.")
        choice = t.menu(0, ["Change the passphrase", "Back to the main menu", "Quit"])
        if choice == 1:
            self.go_back = True
            return
        if choice == 2:
            raise Stop(0, "Stopped.")
        while True:
            status = self.handoff(self.python_argv(str(ATTEST), "--change-passphrase"))
            t.screen_reset()
            self.begin_step(6)
            if status == 0:
                t.list_add("ok", "The owner key passphrase was changed.")
                self.mark_step(6, "ok", "owner key passphrase changed")
                break
            t.list_add("fail", f"The passphrase change did not finish cleanly (exit code {status}, see its message)")
            t.list_sub("If ssh-keygen got as far as the new passphrase, the key may already have changed. Try again and "
                       "choose a non-empty passphrase.")
            self.mark_step(6, "fail", "passphrase change incomplete; key may have changed")
            if self.retry_menu() != "try":
                self.go_back = True
                return
            t.screen_reset()
            self.begin_step(6)
        t.pause()

    # Step 7: the Codex orchestrator profile -------------------------------------------------

    def codex_profile_path(self) -> str:
        return os.path.join(os.environ.get("CODEX_HOME") or os.path.join(self.home, ".codex"),
                            "orchestrator.config.toml")

    def step_profile(self) -> None:
        t = self.t
        path = self.codex_profile_path()
        folder = os.path.dirname(path)
        self.begin_step(7)
        if not self.profile_wanted:
            t.list_add("skip", "Not chosen in step 3, so no profile is needed.")
            self.mark_step(7, "skip", "not chosen")
            t.pause()
            return
        t.body("Codex runs commands without network access by default, so a Codex session cannot reach Claude. The "
               "orchestrator profile turns network on for sessions you start with: codex -p orchestrator. Ordinary "
               "sessions keep network off. Your main config.toml is never edited.")
        t.body(f"File: {path} (mode 0600)\n\n{PROFILE_CONTENT}")
        if os.path.islink(path) or (os.path.lexists(path) and not os.path.isfile(path)):
            t.list_add("skip", f"{path} is not a regular file; left alone.")
            self.mark_step(7, "skip", "left alone")
            t.pause()
            return
        if os.path.isfile(path):
            existing = effects.read_owned_file(path)
            if existing is not None and existing.decode("utf-8", "replace").rstrip("\n") == PROFILE_CONTENT:
                t.list_add("ok", "The profile already exists with this content.")
                self.profile_ready = True
                self.mark_step(7, "ok", "already present")
                t.pause()
                return
            difference = steps.profile_difference(existing)
            if difference == "same":
                t.list_add("ok", "Profile: exists with the same settings")
                self.profile_ready = True
                self.mark_step(7, "ok", "exists with the same settings")
            elif difference == "sandbox_mode":
                t.list_add("warn", 'The profile exists, but sandbox_mode is not "workspace-write". It is left unchanged '
                                   "and its contents are not shown.")
                self.mark_step(7, "skip", "sandbox_mode differs, left alone")
            elif difference == "network_access":
                t.list_add("warn", "The profile exists, but network_access is off. It is left unchanged and its contents "
                                   "are not shown.")
                self.mark_step(7, "skip", "network_access is off, left alone")
            else:
                t.list_add("warn", "The profile exists and differs from the proposed content. It is left unchanged and "
                                   "its contents are not shown.")
                self.mark_step(7, "skip", "exists, differs, left alone")
            t.pause()
            return
        choice = self.ask(["Create the profile", "Skip", "Quit"],
                          0 if self.answer("codex_profile", "create") == "create" else 1)
        if choice == 1:
            self.mark_step(7, "skip", "skipped")
            return
        if choice == 2:
            raise Stop(0, "Stopped.")
        t.screen_reset()
        self.begin_step(7)
        try:
            created = effects.create_profile(folder, PROFILE_CONTENT)
        except effects.EffectRefused as exc:
            t.list_add("fail", f"Could not create {path}")
            t.list_sub(str(exc))
            self.mark_step(7, "fail", "not created")
            t.pause()
            return
        if created:
            t.list_add("ok", f"Created {path} (mode 0600)")
            self.profile_ready = True
            self.mark_step(7, "ok", "created")
        else:
            t.list_add("fail", f"Could not create {path}")
            self.mark_step(7, "fail", "not created")
        t.pause()

    # Step 8: the Codex commands rule --------------------------------------------------------

    def temp_project_refusal(self) -> None:
        self.temp_project = True
        self.t.list_add("fail", "This project is in a temporary folder, which Codex sessions can change, so its commands "
                                "can never safely run outside the sandbox.")
        self.t.list_sub("Move the project out of the temporary folder, for example into your home folder, and run setup "
                        "again. Nothing was written.")

    def check_rule(self, draw=None) -> None:
        import re
        self.run_owner_cli("Checking the Codex commands rule", "host-command", "--project-root", self.project,
                           draw=draw)
        self.rule_status = steps.rule_status(steps.get(self.last_reply, "codex_rule"))
        self.rule_file = steps.get(self.last_reply, "rule_file")
        self.rule_copy = steps.get(self.last_reply, "runtime_copy")
        self.rule_reason = re.sub(r"[\x00-\x1f\x7f]", " ", steps.get(self.last_reply, "reason"))

    def unsupported_home(self) -> None:
        lines = steps.unsupported_home(self.rule_reason)
        self.t.list_add("fail", lines[0])
        for line in lines[1:]:
            self.t.list_sub(line)
        self.record_failure("The Codex commands rule cannot be used with this Codex setup",
                            "use the real ~/.codex folder (unset CODEX_HOME, no symlink), then run setup again")

    def commands_screen(self) -> None:
        self.t.screen_reset()
        self.begin_step(8)
        lines = steps.commands_body(self.rule_file, self.rule_status)
        for line in lines[:2]:
            self.t.body(line)
        for line in lines[2:]:
            self.t.list_add("warn", line)

    def explain_rule_refusal(self) -> None:
        text = steps.raw(self.last_reply)
        if any(word in text for word in ("symlink", "not a regular file", "not a directory")):
            message = ("The Codex rules folder or the rule file is a symlink or not a regular file, so it was left alone. "
                       "Replace it with a real folder or file, then run setup again.")
        elif "another user" in text:
            message = "The Codex rules folder belongs to another user, so it was left alone."
        elif "cannot hold" in text:
            message = ("The project or Python path contains a line break or another control character, which a Codex "
                       "rule cannot hold. Move the project to a plain path.")
        else:
            message = "The rule could not be written. Check that your Codex folder is writable, then run setup again."
        self.failure_detail("The Codex commands rule was not written", message)

    def step_commands(self) -> None:
        t = self.t
        self.begin_step(8)
        if not self.codex_primary:
            self.mark_step(8, "skip", "Codex sessions do not orchestrate this project")
            return
        if self.no_cli(8, "The project CLI is not installed, so there is nothing to allow yet."):
            return
        if effects.project_in_temp(self.project):
            self.temp_project_refusal()
            self.mark_step(8, "fail", "project in a temporary folder")
            t.pause()
            return
        if not self.runtime_matches():
            self.runtime_refusal()
            self.mark_step(8, "fail", "orchestrator differs from this setup")
            t.pause()
            return
        self.check_rule(draw=t.render)
        if self.rule_status == "unsupported":
            t.screen_reset()
            self.begin_step(8)
            self.unsupported_home()
            self.mark_step(8, "fail", "Codex home unsupported")
            t.pause()
            return
        if not self.rule_status:
            if "python" in steps.raw(self.last_reply):
                text = ("This Python cannot be trusted to run outside Codex's sandbox: it is a virtual environment's, "
                        "sits in the project or a temporary folder, or other users can change it. Run setup with a "
                        "system Python, such as Homebrew's or python.org's.")
            else:
                text = ("The installed orchestrator may be older than this step. Update the install (step 4), then run "
                        "setup again.")
            t.screen_reset()
            self.begin_step(8)
            self.failure_detail("Could not check the Codex commands rule", text)
            self.mark_step(8, "fail", "not checked")
            t.pause()
            return
        self.commands_screen()
        if self.rule_status != "missing":
            self.rule_exists = True
        if self.rule_status == "installed":
            t.list_add("ok", "The rule already exists for this project with this content.")
            self.rule_ready = True
            self.mark_step(8, "ok", "already present")
            t.pause()
            return
        stale = self.rule_status == "stale"
        while True:
            # In an update the earlier answer stands: a rule allowed before is refreshed, none stays none.
            if stale:
                choice = self.ask(["Leave it unchanged", "Replace it", "Show the new rule", "Quit"],
                                  1 if self.answer("commands_rule", True) else 0)
            else:
                choice = self.ask(["No, not now", "Yes, allow these commands", "Show the exact rule", "Quit"],
                                  1 if self.answer("commands_rule", False) else 0)
            if choice == 0:
                self.mark_step(8, "skip", "exists, differs, left alone" if stale else "not created")
                return
            if choice == 1:
                break
            if choice == 3:
                raise Stop(0, "Stopped.")
            self.run_owner_cli("Preparing the rule", "install-codex-rule", "--project-root", self.project, "--print")
            text = steps.get(self.last_reply, "rule_text")
            if text:
                t.view_text(text, "Codex commands rule")
            self.commands_screen()
        t.screen_reset()
        self.begin_step(8)
        self.run_owner_cli("Writing the Codex commands rule", "install-codex-rule", "--project-root", self.project,
                           *(["--replace"] if stale else []), draw=self.t.render)
        outcome = steps.get(self.last_reply, "codex_rule")
        t.screen_reset()
        self.begin_step(8)
        if outcome in ("created", "replaced", "unchanged"):
            t.list_add("ok", f"Rule {outcome}: {self.rule_file} (mode 0600)")
            t.list_sub("Start a new Codex session to use it.")
            self.rule_ready = self.rule_exists = True
            self.rule_status = "installed"
            self.mark_step(8, "ok", outcome)
        elif outcome == "differs":
            self.rule_exists = True
            self.rule_status = "stale"
            self.failure_detail("The Codex commands rule was not written", "Another rule appeared for this project while "
                                "setup ran. Run setup again to review it.")
            self.mark_step(8, "fail", "not written")
        else:
            self.explain_rule_refusal()
            self.mark_step(8, "fail", "not written")
        t.pause()

    def verify_rule(self) -> None:
        """W8.5: verify mode only reports the Codex commands rule; it never writes it."""
        status, routing = effects.read_routing(os.path.join(self.project, ".codex", "orchestration",
                                                            "provider-routing.json"))
        if status == "refused" or not steps.codex_primary(routing):
            self.mark_step(8, "skip", "Codex sessions do not orchestrate this project")
            return
        self.codex_primary = True
        if not os.path.isfile(os.path.join(self.project, ".codex", "orchestration", "cli.py")):
            self.mark_step(8, "skip", "no installed CLI")
            return
        if effects.project_in_temp(self.project):
            self.temp_project_refusal()
            self.mark_step(8, "fail", "project in a temporary folder")
            return
        saved = self.t.step
        if not self.runtime_matches():
            self.t.step = 8  # File the failure under step 8, not the verify screen's step 4.
            self.runtime_refusal()
            self.t.step = saved
            self.mark_step(8, "fail", "orchestrator differs from this setup")
            return
        self.check_rule()
        if self.rule_status in ("installed", "stale"):
            self.rule_exists = True
        if self.rule_status == "installed":
            self.rule_ready = True
        mark, note, lines = steps.verify_rule(self.rule_status, self.rule_reason)
        self.t.list_add({"ok": "ok", "skip": "warn"}.get(mark, "fail"), lines[0])
        for line in lines[1:]:
            self.t.list_sub(line)
        if mark == "fail":
            if self.last_rc == 0:
                self.last_rc = 1
            self.t.step = 8
            if self.rule_status == "unsupported":
                self.record_failure(lines[0], "use the real ~/.codex folder (unset CODEX_HOME, no symlink), then run "
                                    "setup again")
            else:
                self.record_failure(lines[0], "update the install, then verify again")
            self.t.step = saved
        self.mark_step(8, mark, note)

    # Verify only, the summary and the main loop ---------------------------------------------

    def step_verify_only(self) -> None:
        while True:
            self.begin_step(4)
            # Each attempt replaces the last one's failures, so a saved summary shows only what is left.
            self.failed_any = False
            self.failures = []
            if self.verify_install(draw=self.t.render):
                self.mark_step(4, "ok", "verified")
            elif self.verify_limited:
                self.mark_step(4, "ok", "not ready on Linux (known limitation)")
            else:
                self.mark_step(4, "fail", "verification failed")
                self.failed_any = True
                if self.retry_menu() == "try":
                    continue
                self.go_back = True
                return
            break
        self.verify_rule()
        self.t.pause()

    def prove_bytecode(self, project: str, *, keep_pending: bool = False) -> str | None:
        """S13H-S9: one proof pass in a process that has no setup run folder and an empty memo: every module is compiled
        fresh and compared byte for byte with the installed folder, the protected copy and the release folder. None
        when proven, else the plain reason (S13H-S9b: the installer removes what it could not prove)."""
        saved = os.environ.pop("COCOLO_SETUP_COMPILED", None)
        try:
            native = CLONE / "packages" / "codex-agents" / "scripts" / "install.py"
            status = self.run("Proving the installed bytecode",
                              self.python_argv(str(native), "verify-bytecode", "--target", project), draw=self.t.render,
                              timeout=PROOF_SECONDS)
        except Exception as exc:  # fail closed: the proof could not even run
            return ("The installed bytecode could not be checked (" + type(exc).__name__ + "), so it may be unproven; "
                    "run setup again")
        finally:
            if saved is not None:
                os.environ["COCOLO_SETUP_COMPILED"] = saved
        if status == TIMED_OUT and getattr(self.t, "last_timed_out", None) is True:
            # S13H-S9h: stopped at its limit; the on-disk record stays, so launch keeps running from source.
            self.bytecode_unproven.discard(project)
            return ("The installed bytecode could not be checked (the check did not finish within its time limit of "
                    f"{PROOF_SECONDS} seconds), so it may be unproven; run setup again")
        if status == 0:
            self.bytecode_unproven.discard(project)
            # Installed files alone cannot prove an unfinished private preparation.
            return None if keep_pending else self.clear_record(project)
        reply = self.last_reply
        if isinstance(reply, dict) and isinstance(reply.get("error"), str):
            # The installer ran, said why and removed what failed; the on-disk record stays (S13H-S9e, S9f).
            self.bytecode_unproven.discard(project)
            return steps.plain(reply["error"])
        return "The installed bytecode could not be checked (the check process failed), so it may be unproven; run setup again"

    def clear_record(self, project: str) -> str | None:
        """S13H-S9e: after a PASSED proof only, delete the project's on-disk record."""
        records = bytecode_records()
        try:
            home = records.record_home()
            if home is not None:
                records.clear_unproven(project, home)
        except (OSError, ValueError, KeyError) as exc:
            return ("The installed bytecode was proven, but setup could not clear its unproven record ("
                    + type(exc).__name__ + "), so CoCoLo keeps running this project from source; run setup again")
        return None

    def final_bytecode_proof(self, projects: list[str] | None = None, *, keep_pending: bool = False) -> str | None:
        """S13H-S9a: prove every project whose bytecode may have been persisted (or `projects`). Runs on EVERY exit,
        before the run folder is removed. S13H-S9g: further signals are ignored BEFORE the active command is stopped,
        so no second signal can land between the two. None when nothing is pending or all passed."""
        import signal
        saved = {}
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            try:
                saved[number] = signal.signal(number, signal.SIG_IGN)
            except ValueError:  # not the main thread
                break
        try:
            pending = sorted(self.bytecode_unproven) if projects is None else projects
            if not pending:
                return None
            self.t.stop_active()
            problems = [problem for project in pending if (problem := self.prove_bytecode(project, keep_pending=keep_pending))]
        finally:
            for number, handler in saved.items():
                signal.signal(number, handler)
        return "; ".join(problems) or None

    def prove_left_unproven(self) -> None:
        """S13H-S9e: a record an earlier setup run left (killed, crashed or closed before its proof) is proven first,
        before any other step for the project. A failed start proof removed what it could not prove and keeps the
        record; the run goes on, so the install or update rebuilds what this run's exit proof then proves."""
        project = self.project
        if not project or project in self.bytecode_unproven:
            return  # nothing chosen yet, or this run's own exit proof covers it
        records = bytecode_records()
        try:
            home = records.record_home()
            with handover.startup_proof(home, project, inproc.load_cli().COLLECTOR_RUNTIME_DIGEST,
                                        records.interpreter_key()) as allowed:
                left = home is not None and records.unproven_recorded(project, home)
                if left:
                    failure = self.final_bytecode_proof([project], keep_pending=not allowed)
                if not allowed:
                    raise Stop(1, "Setup was interrupted before verification. Keep the project and its "
                               "private files unchanged until the earlier setup can be checked.", stderr=True)
                if not left:
                    return
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            raise Stop(1, "Setup could not confirm the hand-over record. Keep the earlier files "
                       "unchanged and check the previous setup.", stderr=True) from exc
        if failure is None:
            self.t.list_add("ok", "Bytecode an earlier setup run left unproven was checked: it is proven")
        else:
            self.t.list_add("warn", "Bytecode an earlier setup run left unproven was checked and not proven: "
                            + failure + ". What could not be proven was removed; this run rebuilds it.")

    def step_bytecode_proof(self) -> None:
        """A clean finish is proven before the Done screen; every other exit is proven by main()."""
        failure = self.final_bytecode_proof()
        if failure is None:
            return
        self.t.list_add("fail", "The installed bytecode could not be proven: " + failure)
        self.failed_any = True
        raise Stop(1, "Setup stopped: " + failure + ". Run setup again.", stderr=True)

    def skip_rest(self, reason: str) -> None:
        for number in (5, 6, 7, 8):
            self.mark_step(number, "skip", reason)

    def summary_screen(self, stopped: "Stop | None" = None) -> None:
        t = self.t
        stop_step = t.step if stopped is not None else 0
        self.begin_step(9)
        if stopped is None:
            self.mark_step(9, "ok", "finished")
        else:  # SUW-4: a stopped update is never summarised as finished
            reason = " ".join(stopped.message.split()).removeprefix("The update stopped: ")
            reason = re.sub(r"^The update stopped at step \d+ \([^)]*\): ", "", reason)
            reason = re.split(r"(?<=[.:])\s|, which ", reason, maxsplit=1)[0].rstrip(".:")[:220]
            if t.stat.get(stop_step) != "fail":  # a step that failed already keeps its own line
                t.stat[stop_step], self.note[stop_step] = "fail", f"stopped: {reason}"
            t.stat[9], self.note[9] = "fail", "update stopped"
            t.list_add("fail", f"Update stopped at step {stop_step} ({t.names[stop_step - 1]}): {reason}.")
        for number, label in enumerate(t.names, start=1):
            state = t.stat.get(number, "")
            if stopped is not None and number == 9:
                t.list_add("fail", f"9. {label}: update stopped")
            elif stopped is not None and number > stop_step:
                t.list_add("skip", f"{number}. {label}: not run (update stopped)")
            elif stopped is not None and number == 1 and state == "ok":
                t.list_add("ok", f"1. {label}: passed")
            elif state in ("ok", "fail", "skip"):
                t.list_add(state, f"{number}. {label}: {self.note.get(number, '')}")
            else:
                t.list_add("skip", f"{number}. {label}: skipped")
            if number == 4:
                for line in steps.left_uncommitted(self.uncommitted, self.commit_state):
                    t.list_sub(line)
        network = steps.profile_network_on(effects.read_owned_file(self.codex_profile_path()))
        command, why = steps.codex_hint(self.profile_wanted, self.profile_ready, network)
        t.list_plain("")
        t.list_heading("How to use it")
        t.list_plain(" - In Claude Code, open the project and use the agent-orchestration skill.")
        t.list_plain(f" - In Codex, start a session in the project's root folder with: {command}")
        t.list_sub(why)
        if self.codex_primary and not self.rule_ready:
            if self.temp_project:
                t.list_sub("This project is in a temporary folder, so Codex sessions cannot orchestrate it. Move it and "
                           "run ./setup.sh again.")
            elif self.rule_status == "unsupported":
                t.list_sub("The Codex commands rule works only in the real ~/.codex folder (not a CODEX_HOME elsewhere or "
                           "a symlinked ~/.codex), so Codex sessions cannot orchestrate this project yet.")
            elif self.rule_status == "stale":
                t.list_sub("The Codex commands rule for this project is stale: it differs from what setup would write now "
                           "(often after a Python upgrade), so Codex sessions may not reach the orchestrator. Run "
                           "./setup.sh again and replace it in step 8.")
            else:
                t.list_sub("Codex sessions cannot reach the orchestrator until the Codex commands rule exists. Run "
                           "./setup.sh again and allow it in step 8.")
        if self.project:
            t.list_plain(" - To remove everything, including the Codex commands rule, run:")
            t.list_cmd(f"python3 -I -B -S -X pycache_prefix=/dev/null {steps.shell_quote(str(INSTALLER))} remove --target "
                       f"{steps.shell_quote(self.project)} --apply")
        else:
            candidate = getattr(self, "candidate", "")
            t.list_plain(f" - Nothing was installed in {candidate}, so there is nothing to remove." if candidate
                         else " - No project was chosen, so there is nothing to remove.")
        if self.rule_exists and self.rule_file:
            t.list_plain(" - The Codex commands rule and its protected copy of the orchestrator are outside the project. "
                         "The remove command above deletes both; to undo only the rule, delete:")
            t.list_cmd(steps.shell_quote(self.rule_file))
            if self.rule_copy:
                t.list_plain("   and its copy:")
                t.list_cmd(steps.shell_quote(self.rule_copy))

    def save_summary(self) -> None:
        """W10.1-W10.4: a new owner-only file, by default in the home folder, never command output."""
        t = self.t
        destination, _ = t.ask_text("Save the summary to (new file)",
                                    f"{self.home}/agent-orchestration-setup-summary.txt", home=self.home)
        t.screen_reset()
        self.begin_step(9)
        refusal = steps.summary_destination_refusal(destination)
        if refusal:
            t.list_add("fail", refusal)
            t.menu(0, ["Continue"])
            return
        folder = os.path.dirname(destination) or "."
        if self.git and self.g(folder, "rev-parse", "--is-inside-work-tree").stdout.strip() == "true":
            t.list_add("warn", "That folder is inside a Git working tree, so the summary could be committed by accident.")
            if t.menu(0, ["Save it somewhere else", "Save it here anyway"]) == 0:
                self.save_summary()
                return
            t.screen_reset()
            self.begin_step(9)
        if os.path.lexists(destination):
            t.list_add("fail", f"{destination} already exists; nothing written")
        else:
            try:
                descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(descriptor, "w") as handle:
                    handle.write(steps.summary_text(self.failures))
                t.list_add("ok", "Saved a summary of what failed (step names, labels, exit codes and fixed hints only)")
            except OSError:
                t.list_add("fail", "Could not write the summary")
        t.menu(0, ["Continue"])

    def step_done(self) -> None:
        if self.update or self.straight:  # S4: Set up shows the summary and exits
            self.summary_screen()
            self.t.render()
            self.t.show_cursor()
            self.t.write("\n")
            if self.failed_any:
                raise Stop(1, "The update finished with failures; see the summary above." if self.update
                           else "Setup finished with failures; see the summary above.")
            return
        while True:
            self.summary_screen()
            if self.failed_any and self.failures:
                choice = self.t.menu(0, ["Exit", "Save a summary of what failed", "Back to the main menu"])
                if choice == 1:
                    self.save_summary()
                    continue
                if choice == 2:
                    self.go_back = True
            elif self.t.menu(0, ["Exit", "Back to the main menu"]) == 1:
                self.go_back = True
            break
        self.t.show_cursor()
        self.t.write("\n")

    def init_logdir(self) -> None:
        """W1.7: the private working folder, never in /tmp or $TMPDIR."""
        done = self.owner_tool("scratch", "setup-")
        folder = done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else ""
        try:
            if not folder.startswith("/") or os.path.islink(folder) or not os.path.isdir(folder):
                raise OSError("no private working folder")
            self.logdir = Path(folder)
            (self.logdir / "inputs").mkdir(mode=0o700)
            (self.logdir / "compiled").mkdir(mode=0o700)  # S13H-S9: one compile per setup run
            os.environ["COCOLO_SETUP_COMPILED"] = str(self.logdir / "compiled")
        except OSError as exc:
            self.logdir = None
            raise Stop(1, "Could not create a private working folder for setup, so nothing was changed.\nOn macOS it "
                          "lives in your user cache folder; on Linux setup needs XDG_RUNTIME_DIR, which a normal login "
                          "session sets.", stderr=True) from exc

    def main(self) -> None:
        """S13H-S9a: whatever way setup ends, bytecode it may have persisted is proven before the run folder goes.
        S13H-S9g: the proof runs in `finally`, so a second signal that lands while the first exit is being handled
        cannot skip it, and exit_proof ignores signals before anything else."""
        caught = None
        try:
            self.run_main()
        except BaseException as exc:
            caught = exc
            raise
        finally:
            failure = self.exit_proof()
            if failure is not None:
                first = caught.message if isinstance(caught, Stop) and caught.message else ""
                raise Stop(1, (first + "\n" if first else "") + "Setup stopped: " + failure + ". Run setup again.",
                           stderr=True) from caught

    def exit_proof(self) -> str | None:
        """S13H-S9g: SIGINT, SIGTERM and SIGHUP are set to ignored first (a signal that lands before that is caught here
        and the ignoring is retried), then the final proof runs; the handlers are restored after it."""
        import signal
        saved = {}
        for _attempt in range(8):
            try:
                for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                    if number not in saved:
                        saved[number] = signal.signal(number, signal.SIG_IGN)
                break
            except (Stop, KeyboardInterrupt):
                continue  # a second signal landed before it could be ignored: the proof still runs
            except ValueError:  # not the main thread
                break
        try:
            return self.final_bytecode_proof()
        finally:
            for number, handler in saved.items():
                signal.signal(number, handler)

    def run_main(self) -> None:
        start = self.start_dir
        # Started from this repository itself (the usual way): there is no project to suggest yet.
        if _resolve_dir(start) == _resolve_dir(str(CLONE)):
            start = ""
        self.t.term_size()
        try:
            self.fresh_entry_choice()
            self.run_steps(start)
        except Stop as stop:
            if self.update and self.t.step > 1:  # S1: the summary of what was and was not done
                self.summary_screen(stop)
                self.t.render()
            raise

    def fresh_entry_choice(self) -> None:
        """Ordinary interactive fresh entry: choose before any guarded request."""
        if self.update or self.answers is not None or self.straight or self.t.confirms_preview:
            return
        try:
            if not effects.fresh_default_owner_state():
                return
            self.begin_step(1)
            self.t.body("Welcome to COCOLO. Set up installs CoCoLo into the project you choose. "
                        "Choosing Set up, or Configure then Install now, also prepares your private state folder. "
                        "Empty private folders may remain if a later check refuses. "
                        "No learning records are created by this preparation.")
            choice = self.t.menu(0, ["Set up (recommended)", "Configure step by step", "Quit"])
            if choice == 2:
                raise Stop(0, "Stopped.")
            if choice not in (0, 1):
                raise Stop(1, "Setup stopped: no setup action was chosen.")
            setup = choice == 0
            if not setup:
                self.t.body("Install now authorizes installation into the project you choose and preparation of "
                            "your private state folder. Empty folders may remain after a later refusal; "
                            "no learning records are created by preparation. The file plan is reviewed later.")
                choice = self.t.menu(0, ["Install now", "Skip the install", "Quit"])
                if choice != 0:
                    raise Stop(0, "Stopped; no private state was prepared.")
            inproc.prepare_fresh_owner_state()
            self.entry_install_intent = True
            self.entry_setup = setup
        except effects.EffectRefused as exc:
            raise Stop(1, str(exc), stderr=True) from exc

    def _install_and_register(self) -> bool:
        """Serialize an update from its final check through the owner checkpoints."""
        install = effects.installer()
        project = Path(self.project)
        guard = install.project_writer(project) if self.install_exists else contextlib.nullcontext()
        try:
            scope = handover.update_scope() if self.install_exists else contextlib.nullcontext()
            with guard, scope:
                if not self.step_install():
                    return False
                if self.install_exists:
                    install.project_writer_fd(project)
                self.step_collector()
                return True
        except install.InstallRefused as exc:
            self.forget_refused()
            raise Stop(1, str(exc)) from None

    def run_steps(self, start: str) -> None:
        entry_intent, entry_setup = self.entry_install_intent, self.entry_setup
        self.settle_legacy_state()
        self.step_checks()
        self.init_logdir()
        while True:
            self.go_back = False
            self.reset_attempt()
            self.entry_install_intent, self.entry_setup = entry_intent, entry_setup
            entry_intent = entry_setup = False
            self.answer_raw = ""
            self.hooks_trusted = False
            self.step_project(start)
            start = self.project
            self.prove_left_unproven()  # S13H-S9e: before any other step for the project
            if self.mode == "full":
                if not self.step_providers():
                    self.mark_step(4, "skip", self.fail_reason)
                    self.skip_rest(self.fail_reason)
                elif not self._install_and_register():
                    self.skip_rest(self.fail_reason)
                else:
                    self.step_billing()
                    if not self.go_back:
                        self.step_profile()
                        self.step_commands()
            elif self.mode == "verify":
                self.step_verify_only()
            elif self.mode == "attest":
                self.step_billing()
            elif self.mode == "passphrase":
                self.step_passphrase()
            elif self.mode == "replace":
                self.step_replace_key()
            if self.go_back:
                continue
            self.step_bytecode_proof()
            self.step_done()
            if not self.go_back:
                break

    def cleanup(self) -> None:
        import signal
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):  # A second signal cannot cut it short.
            signal.signal(number, signal.SIG_IGN)
        self.t.stop_active()
        self.t.show_cursor()
        self.t.write(self.t.c["reset"])
        if self.logdir is not None:
            shutil.rmtree(self.logdir, ignore_errors=True)
            if self.logdir.exists():
                print("Warning: a private working folder could not be removed; delete it yourself:", self.logdir,
                      file=sys.stderr)
