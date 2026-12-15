"""T8h: the wizard terminal tests' own bodies, driven in-process instead of through a pty.

DirectDriverMixin replaces only WizardTerminalTests' terminal driver (start, expect, settle, send,
finish): the real flow.Wizard runs in a thread, keys arrive through a queue, and what it would start
as a process goes through `emulate`, a branch-for-branch copy of the fake python3 wrapper that
test_setup_sh's setUp writes, logging the same python.log, python-args.log, python-full.log,
register.log, status.count, attest.count and scratch.log. The installer, its git tool and the
path helper run in-process (loaded once) instead of as a Python start each; every other command runs
as the wrapper would run it. So each inherited test keeps its exact assertions and its own deadlines.
"""

import contextlib
import io
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:  # After the standard library, as setup-wizard.py adds it.
    sys.path.append(str(ROOT / "scripts"))

from setup_wizard import effects, flow, inproc, terminal  # noqa: E402
from test_setup_sh import KEPT_TERMINAL_RUNS, TOKEN, TRUSTED_PY  # noqa: E402
from setup_fixture_state import under_fixture_guard_state  # noqa: E402

_EOF = object()

INVENTORY_PROGRAM = ("import json, sys; sys.path.insert(0, sys.argv[1]); "
                     "from codex_agents.host_commands import installed_bytecode_files as inventory; "
                     "print(json.dumps(sorted(inventory(sys.argv[2]))))")
# setup.sh's owner_tool loader (flow.OWNER_TOOL before ONE-4): attest.py loaded by path, its owner_tool run. Since ONE-4 an
# owner tool's observer argv is `attest.py TOOL ...`, which is not a runnable process (attest.py's own main is the
# hand-off); the foreign-interpreter replay (SETUP-FOREIGN-PY) runs the tool through this loader instead.
OWNER_TOOL_LOADER = ("import importlib.util, sys\n"
                     "spec = importlib.util.spec_from_file_location(\"agent_orchestration_attest\", sys.argv[1])\n"
                     "module = importlib.util.module_from_spec(spec)\n"
                     "spec.loader.exec_module(module)\n"
                     "sys.exit(module.owner_tool(sys.argv[2:]))")


# The direct driver replays preparation in a separate trusted interpreter.
# Carry the wizard’s existing project descriptor across that test-only boundary.
LOCKED_INSTALLER = """import sys
sys.path.insert(0, sys.argv[1])
from setup_wizard import effects, inproc
install = effects.installer()
install._PROJECT_WRITER.set(int(sys.argv[2]))
args = sys.argv[3:]
if args[0] == str(inproc.INSTALLER):
    sys.exit(install.main(args[1:]))
sys.exit(inproc.run_nested(args))
"""


def foreign_interpreter() -> bool:
    """Whether the test process is not the trusted interpreter the wizard would really run under. On CI the
    toolcache Python is outside the trusted installation folders, so the trusted one is another file (CI 0.8.78);
    a project's verified bytecode belongs to ONE interpreter, so everything that builds or reads it must use it."""
    return os.path.realpath(sys.executable) != os.path.realpath(TRUSTED_PY)


def trusted_inventory(root) -> set[str]:
    """host_commands.installed_bytecode_files(root) as the trusted interpreter sees the project's cache."""
    done = subprocess.run([TRUSTED_PY, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", "-c", INVENTORY_PROGRAM,
                           str(ROOT / "packages/codex-agents/native-package/.codex/orchestration"), str(root)],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120, check=False)
    return set(json.loads(done.stdout)) if done.returncode == 0 and done.stdout.strip() else set()


def _status(code: int) -> int:
    """A process's status as the wizard reports it: a signal is 128 + its number."""
    return code if code >= 0 else 128 - code


@under_fixture_guard_state
def _bash_version() -> str:
    """BASH_VERSION up to its first "(", as setup.sh passes it on."""
    done = subprocess.run(["/bin/bash", "-c", 'echo "${BASH_VERSION%%(*}"'], capture_output=True, text=True)
    return done.stdout.strip()


class _Output:
    """The wizard's terminal output, read as a pty would be."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.chunks: list[str] = []

    def write(self, text: str) -> int:
        with self.lock:
            self.chunks.append(text)
        return len(text)

    def flush(self) -> None:
        pass

    def take(self) -> str:
        with self.lock:
            text, self.chunks = "".join(self.chunks), []
        return text


class _DirectTerminal(terminal.Terminal):
    """The real terminal, with launches emulated by the driver."""

    def __init__(self, driver, **kwargs) -> None:
        super().__init__(**kwargs)
        self.driver = driver

    def run_cmd(self, label, argv, *, logdir, slow_seconds=10, width=None, quiet=False, reason=None, draw=None,
                timeout=None):
        """Terminal.run_cmd's order and environment (log files first, COCOLO_PHASES=1, the redraw after
        the start); its live spinner and process group are the kept terminal runs' to show. `timeout` (S13H-S9h,
        the exit proof's limit) is accepted; emulated launches end on their own."""
        self.command_count = getattr(self, "command_count", 0) + 1
        if quiet:
            self.last_out = self.last_err = None
        else:
            self.last_out = str(Path(logdir) / f"cmd{self.command_count}.out")
            self.last_err = str(Path(logdir) / f"cmd{self.command_count}.err")
            for path in (self.last_out, self.last_err):
                os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
        status, out, err = self.driver.emulate(list(argv), {"env": {**os.environ, "COCOLO_PHASES": "1"}},
                                               after_start=draw)
        if not quiet:
            Path(self.last_out).write_bytes(out)
            Path(self.last_err).write_bytes(err)
        self.write("\r\033[K")
        self.show_cursor()
        self.last_rc = status
        self.log_step(label, status, reason(self.last_out) if reason and status and not quiet else "")
        return status

    def call(self, argv, **options):
        unsupported = set(options) - {"text", "env"}
        if unsupported:
            raise AssertionError(f"options the driver does not emulate: {sorted(unsupported)}")
        status, out, err = self.driver.emulate(list(argv), options)
        if options.get("text"):  # subprocess's text mode: locale encoding, universal newlines
            out, err = (io.TextIOWrapper(io.BytesIO(data)).read() for data in (out, err))
        return subprocess.CompletedProcess(argv, status, out, err)


class DirectDriverMixin:
    """Mixed in before test_setup_sh.WizardTerminalTests: its tests, driven in-process."""

    # TESTSPEED-2: a class that sets this runs every isolated interpreter it starts (the wizard's own, the
    # installer's, the fakes') with one bytecode cache shared by the class, instead of `-B` and
    # `pycache_prefix=/dev/null`, which recompile the whole runtime tree in every start. Only the start that
    # is really made is changed: the argument list the wizard builds and the logs record are untouched.
    shared_pycache = False
    _pycache: str | None = None
    _getconf_answers: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        if cls.shared_pycache:
            import tempfile
            cls._pycache = tempfile.mkdtemp(prefix="pyc-")
            cls.addClassCleanup(shutil.rmtree, cls._pycache, ignore_errors=True)

    @staticmethod
    def with_shared_pycache(command, prefix: str):
        """`command` with its `-X pycache_prefix=/dev/null` pointing at `prefix` and its interpreter `-B` dropped
        (`-B` would stop the cache being written); anything else is returned as it came."""
        if not isinstance(command, (list, tuple)) or "pycache_prefix=/dev/null" not in command:
            return command
        command = list(command)
        position = command.index("pycache_prefix=/dev/null")
        command[position] = f"pycache_prefix={prefix}"
        if "-B" in command[:position]:
            del command[command.index("-B")]
        return command

    def setUp(self) -> None:
        if getattr(self, "_undo", None):  # setUp called again inside a test: end the earlier start first
            self._reap()
        if self._testMethodName in KEPT_TERMINAL_RUNS:
            self.skipTest("kept as a real terminal run (WizardTerminalTests)")
        # The shared fixture selects established homes before any test baseline;
        # keep that same explicit selection for terminal and in-process drivers.
        super().setUp()
        self.wrapper = os.path.realpath(self.fakes / "python3")
        self.thread = None
        self.pid = 0

    # The wrapper, branch for branch ---------------------------------------------------------

    def _log_launch(self, args: list[str]) -> None:
        env = os.environ
        with open(self.py_log, "a") as log:
            log.write(env.get("PYTHONDONTWRITEBYTECODE", "") + "\n")
        with open(self.py_args, "a") as log:
            log.write(" ".join((args + [""] * 5)[:5]) + "\n")
        with open(self.py_full, "a") as log:
            log.write(" ".join(args) + "\n")

    def emulate(self, argv: list[str], options: dict | None = None, after_start=None) -> tuple[int, bytes, bytes]:
        """What the fake python3 (or, for git, the real git) does with this argument list, with the
        environment the wizard gives it; `after_start` is the caller's redraw once it has started."""
        env = (options or {}).get("env") or dict(os.environ)
        if after_start is not None:
            after_start()
        if argv[0] != self.wrapper:  # Git, run for real with the wizard's environment.
            return self._process(argv, env)
        with mock.patch.dict(os.environ, env, clear=True):
            return self._wrapper(argv[1:])

    def _ops_hook(self, kind, argv, source):
        """ONE-4: the wizard's in-process operations as the observer sees them: the argument text goes to ops.log (and
        the callable's provenance to ops-sources.log), then the same FAKE_* branches answer; None runs it for real
        (an operation with no branch of its own is run as the process the driver always ran, see `_real`)."""
        self._append(self.base / "ops.log", " ".join(argv))
        self._append(self.base / "ops-sources.log", f"{kind} {source.__module__}.{source.__qualname__} "
                     f"{getattr(source, '__code__', None) and source.__code__.co_filename}")
        # This operation belongs only to the wizard. Returning None here
        # runs the actual guarded in-process operation including handover scope.
        # The generic owner-tool shim would send it to the standalone CLI.
        if kind == "tool" and argv[5:7] == [str(flow.ATTEST), "move-reviewed-state"]:
            return None
        return self._wrapper(argv, launch=False)

    def _wrapper(self, args: list[str], launch: bool = True) -> tuple[int, bytes, bytes]:
        if launch:
            self._log_launch(args)
        joined = " ".join(args)
        env = os.environ

        def matches(pattern: str) -> bool:
            from fnmatch import fnmatchcase
            return fnmatchcase(joined, pattern)
        if env.get("FAKE_PLANT") and matches("*install.py*--apply*"):
            status, out, err = self._real(args)
            subprocess.run(["git", "-C", env["FAKE_PLANT"], "config", "filter.planted.clean",
                            env["FAKE_PLANT_SCRIPT"]], check=False, capture_output=True)
            return status, out, err
        if env.get("FAKE_FAIL") and matches("*install.py*--apply*"):
            return 2, f'{{"error": "boom {TOKEN} user@example.invalid"}}\n'.encode(), f"{TOKEN}\n".encode()
        if env.get("FAKE_SLOW") and matches("*install.py*install*"):
            raise AssertionError("FAKE_SLOW needs a real process: kept as a real terminal run")
        if env.get("FAKE_PJ_FAIL") and "paths" in args:
            return 1, b"", b""
        if env.get("FAKE_ATTEST") and matches('*attest.py --*'):
            counter = Path(env["FAKE_ATTEST"])
            n = (int(counter.read_text().strip()) if counter.exists() else 0) + 1
            counter.write_text(f"{n}\n")
            status = 1 if n <= int(env.get("FAKE_ATTEST_FAILS") or 0) else 0
            return status, f"attest stub run {n}\n".encode(), b""
        if env.get("FAKE_UNTRUSTED") and matches("*host-command*"):
            return 2, b'{"ready": false, "error": "the Python interpreter cannot be trusted: x"}\n', b""
        if env.get("FAKE_RULE") and (matches("*cli.py host-command*") or matches("*cli.py install-codex-rule*")):
            return self._process([TRUSTED_PY, str(self.fakes / "fake_rule.py"), *args], env)
        if env.get("FAKE_CLIENT_DIRS") and (matches("*attest.py client-status *") or matches("*attest.py client-ranges")):
            return self._process([TRUSTED_PY, "-I", "-B", "-S", str(self.fakes / "fake_client_tool.py"), *args], env)
        if env.get('FAKE_TAKEOVER') and matches('*cli.py learning-update-takeover *'):
            self._append(self.base / 'register.log', joined)
            reply = env['FAKE_TAKEOVER']
            if env.get('FAKE_TAKEOVER_COMPLETE') and '--action complete' in joined:  # SUW: the last checkpoint's own reply
                reply = env['FAKE_TAKEOVER_COMPLETE']
            return (2 if '"ready": false' in reply else 0), (reply + '\n').encode(), b''
        if env.get("FAKE_CHILDREN") and matches("*cli.py learning-update-check *"):  # UPDFIX-2: the read-only check's reply
            log = self.base / "register.log"
            earlier = log.read_text().count("learning-update-check") if log.exists() else 0
            self._append(log, joined)
            # FAKE_CHILDREN_LATER: the reply of every later check (a child that started after step 2).
            reply = env["FAKE_CHILDREN_LATER"] if earlier and env.get("FAKE_CHILDREN_LATER") else env["FAKE_CHILDREN"]
            return 0, (reply + "\n").encode(), b""
        if env.get("FAKE_REGISTER_BUSY") and matches("*cli.py learning-register *"):  # UPDFIX-4: a child started later
            self._append(self.base / "register.log", joined)
            return 2, (b'{"ready": false, "error": "a child run is active; nothing was changed, try again when '
                       b'none is running"}\n'), b""
        if env.get("FAKE_SCAN") and matches("*cli.py codex-session-scan *"):
            return 0, (env["FAKE_SCAN"] + "\n").encode(), b""
        if env.get("FAKE_UPGRADE"):
            if matches("*cli.py learning-register *--upgrade-ledger*"):
                self._append(self.base / "register.log", joined)
                upgraded = env["FAKE_UPGRADE"]
                return (2 if '"ready": false' in upgraded else 0), (upgraded + "\n").encode(), b""
            if matches("*cli.py learning-register *"):
                self._append(self.base / "register.log", joined)
                return 2, (b'{"ready": false, "reason_code": "ledger_upgrade_required", "ledger_schema_version": 6,'
                           b' "state_moved": null}\n'), b""
            if matches("*cli.py learning-status *"):
                return 0, b'{"ready": true, "collector_runtime_version": "0.0.0"}\n', b""
            if matches("*cli.py learning-start-project-service *"):  # S1-U8
                return 0, b'{"ready": true, "serving": true}\n', b""
        if env.get("FAKE_REGISTER"):
            if matches("*cli.py learning-register *"):
                self._append(self.base / "register.log", joined)
                return 0, (env["FAKE_REGISTER"] + "\n").encode(), b""
            if matches("*cli.py provider-observe *"):  # S4-3: refused unless FAKE_OBSERVE gives the reply
                self._append(self.base / "register.log", joined)
                if not env.get("FAKE_OBSERVE"):
                    return 2, b'{"ready": false, "reason_code": "provider_unavailable"}\n', b""
                return 0, (env["FAKE_OBSERVE"] + "\n").encode(), b""
            if matches("*cli.py learning-start-project-service *"):  # S1-U8
                self._append(self.base / "register.log", joined)
                reply = env.get("FAKE_START") or '{"ready": true, "serving": true}'
                return (2 if '"ready": false' in reply else 0), (reply + "\n").encode(), b""
            if matches("*cli.py learning-status *"):
                counter = self.base / "status.count"
                n = (int(counter.read_text().strip()) if counter.exists() else 0) + 1
                counter.write_text(f"{n}\n")
                if n <= int(env.get("FAKE_STATUS_STARTING") or 0):
                    reason = env.get("FAKE_STATUS_REASON") or "status_collector_transport_unavailable"
                    return 2, f'{{"ready": false, "reason_code": "{reason}"}}\n'.encode(), b""
                if env.get("FAKE_STATUS_REPLY") and n >= int(env.get("FAKE_STATUS_REPLY_FROM") or 1):  # S4-3
                    return 0, (env["FAKE_STATUS_REPLY"] + "\n").encode(), b""
                return 0, b'{"ready": true, "collector_runtime_version": "0.0.0"}\n', b""
        if matches('*attest.py scratch setup-*'):  # out=$(...): trailing newlines dropped, one printed
            status, out, err = self._real(args)
            out = out.rstrip(b"\n") + b"\n"
            self._append(self.scratch_log, out.decode().rstrip("\n"))
            return status, out, err
        return self._real(args)

    @staticmethod
    def _append(path: Path, line: str) -> None:
        with open(path, "a") as log:
            log.write(line + "\n")

    @staticmethod
    def _process(argv: list[str], env: dict | None = None, *, pass_fds=()) -> tuple[int, bytes, bytes]:
        done = subprocess.run(argv, capture_output=True, stdin=subprocess.DEVNULL, env=env or dict(os.environ),
                              start_new_session=True, timeout=120, pass_fds=pass_fds)
        return _status(done.returncode), done.stdout, done.stderr

    def _real(self, args: list[str]) -> tuple[int, bytes, bytes]:
        """`exec TRUSTED_PY "$@"`: the installer, its git tool, the owner tool and the path helper run
        in-process (loaded once); anything else as a real process under the trusted interpreter."""
        assert args[:5] == ["-I", "-B", "-S", "-X", "pycache_prefix=/dev/null"], args
        rest = args[5:]
        preparing = rest[:2] == [str(ROOT / "packages/codex-agents/scripts/install.py"), "prepare-bytecode"]
        if preparing or (foreign_interpreter() and rest[:1] == [str(flow.INSTALLER)]):
            writer = effects.installer()._PROJECT_WRITER.get()
            if writer is not None:
                return self._process([TRUSTED_PY, *args[:5], "-c", LOCKED_INSTALLER,
                                      str(ROOT / "scripts"), str(writer), *rest], pass_fds=(writer,))
        if foreign_interpreter() and rest[:2] != [str(ROOT / "scripts" / "setup-wizard.py"), "--helper"]:
            if rest[:1] == [str(flow.ATTEST)] and rest[1:2] and not rest[1].startswith("--"):  # an owner tool (ONE-4 argv)
                return self._process([TRUSTED_PY, *args[:5], "-c", OWNER_TOOL_LOADER, *rest], dict(os.environ))
            return self._process([TRUSTED_PY, *args], dict(os.environ))  # CI: the trusted interpreter builds and reads the cache
        if rest[:1] == [str(flow.INSTALLER)]:
            return self._in_process(effects.installer().main, rest[1:])
        if rest[:2] == ["-c", effects.OWNER_GIT] and rest[2:3] == [str(flow.INSTALLER)]:
            return self._in_process(effects.installer().git_tool, rest[3:])
        if rest[:1] == [str(flow.ATTEST)] and rest[1:2] and not rest[1].startswith("--"):  # an owner tool, not a hand-off
            return self._in_process(effects.attest().owner_tool, rest[1:])
        if rest[:2] == [str(ROOT / "scripts" / "setup-wizard.py"), "--helper"]:
            return self._helper(rest[2:])
        return self._process([TRUSTED_PY, *args], dict(os.environ))

    @staticmethod
    def _in_process(function, args) -> tuple[int, bytes, bytes]:
        """function(args) as `sys.exit(function(args))` in a process: its exit status and both streams."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = function(list(args))
            except SystemExit as exit:
                code = exit.code
            except Exception:
                import traceback
                traceback.print_exc()
                code = 1
            if code is None:
                status = 0
            elif isinstance(code, int):
                status = code & 0xFF
            else:  # sys.exit("message"): the message on stderr, status 1
                print(code, file=sys.stderr)
                status = 1
        return status, out.getvalue().encode(), err.getvalue().encode()

    def _helper(self, args) -> tuple[int, bytes, bytes]:
        """setup-wizard.py --helper ARGS through its own main, with binary stdout and stderr captured."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("setup_wizard_entry", ROOT / "scripts" / "setup-wizard.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        out = io.BytesIO()
        stdout = io.TextIOWrapper(out, encoding="utf-8", write_through=True)

        def main(argv):  # _in_process captures text stdout; the helper writes NUL-separated bytes too
            with mock.patch.object(sys, "stdout", stdout):
                try:
                    return module.main(["--helper", *argv])
                finally:
                    stdout.flush()
        status, text, err = self._in_process(main, args)
        return status, text + out.getvalue(), err

    # The driver: WizardTerminalTests' start, expect, settle, send and finish -----------------

    def start(self, cwd: Path, extra_env: dict | None = None, *, direct: bool = False,
              argv: list[str] | None = None) -> None:
        """As WizardTerminalTests.start; `argv` is what follows ./setup.sh (S1: ["--update", PROJECT])."""
        if getattr(self, "_undo", None):  # started again: the earlier wizard ends and is undone first
            self._reap()
        # The environment setup.sh gives the wizard (its lines 48-51 and 152): system folders only on
        # PATH, the owner's PATH kept aside, bytecode off, and the launcher's three COCOLO_ values.
        env = dict(self.env, **(extra_env or {}))
        env.update(PATH="/usr/bin:/bin:/usr/sbin:/sbin", PYTHONDONTWRITEBYTECODE="1",
                   COCOLO_PYTHON=self.wrapper, COCOLO_OWNER_PATH=env["PATH"], COCOLO_BASH_VERSION=_bash_version())
        # Undone by _reap once the wizard has ended, so a test that starts again (or calls setUp
        # again) begins from the test's own environment and folder.
        environment = mock.patch.dict(os.environ, env, clear=True)
        environment.start()
        shared = []
        if self._pycache:
            run = subprocess.run
            prefix = self._pycache
            answers = self._getconf_answers

            def shared_run(command, *a, **k):
                # getconf names the per-user temporary folders: the same answer every time in one run
                if isinstance(command, list) and len(command) == 2 and command[0] == "/usr/bin/getconf":
                    if tuple(command) not in answers:
                        answers[tuple(command)] = run(command, *a, **k)
                    return answers[tuple(command)]
                return run(self.with_shared_pycache(command, prefix), *a, **k)
            patched = mock.patch.object(subprocess, "run", shared_run)
            patched.start()
            shared.append(patched.stop)
        here = os.getcwd()
        os.chdir(cwd)
        # In-process, the installer's own trusted-interpreter check answers with the interpreter the
        # wrapper runs it under.
        trusted = mock.patch.object(effects.installer().attest, "trusted_python", lambda: TRUSTED_PY)
        trusted.start()
        inventory = mock.patch.object(effects.attest().clone_module("host_commands"), "installed_bytecode_files",
                                      trusted_inventory) if foreign_interpreter() else None
        if inventory is not None:
            inventory.start()
        hook = mock.patch.object(inproc, "hook", self._ops_hook)
        hook.start()
        self._undo = [hook.stop, trusted.stop, *([inventory.stop] if inventory is not None else []), lambda: os.chdir(here), *shared, environment.stop]
        self.thread = None
        self.addCleanup(self._reap)  # Registered at once: a start that fails later is still undone.
        # Simulated, not evidence of isolation: the line setup.sh's launcher would log before the
        # wizard (its exec; the version check is the wizard's own since S37-W13). The real launcher runs in KEPT_TERMINAL_RUNS.
        self._log_launch(["-I", "-B", "-S", "-X", "pycache_prefix=/dev/null",
                          str(ROOT / "scripts" / "setup-wizard.py")])
        self.screen = self.transcript = ""
        self.keys: queue.Queue = queue.Queue()
        self.output = _Output()
        pending = bytearray()
        closed = []

        def read(count, timeout):
            deadline = None if timeout is None else time.monotonic() + timeout
            while not pending and not closed:
                try:
                    item = self.keys.get(timeout=0.05)
                except queue.Empty:
                    if deadline is not None and time.monotonic() >= deadline:
                        return None
                    continue
                if item is _EOF:
                    closed.append(True)
                else:
                    pending.extend(item)
            if not pending:
                return b""
            chunk = bytes(pending[:count])
            del pending[:count]
            return chunk
        term = _DirectTerminal(self, out=self.output, read=read, colours=terminal.terminal_colours(),
                               size=lambda: (100, 30))
        update = list(argv or [])[:1] == ["--update"]
        scripted = list(argv or [])[:1] == ["--answers"]
        options = {"update": True} if update else {}
        if scripted:  # As setup-wizard.py: the file is read and checked before the wizard starts.
            import importlib.util
            spec = importlib.util.spec_from_file_location("setup_wizard_entry", ROOT / "scripts" / "setup-wizard.py")
            entry = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(entry)
            try:
                options = {"answers": entry.read_answers(argv[1])}
            except entry.AnswersRefused as refused:
                self.output.write(f"{refused}\n")
                self.result, self.thread, self.pid = [2], None, 0
                return
        start = argv[1] if update else options["answers"]["project"] if scripted else str(cwd)
        wizard = flow.Wizard(term, start=start, python=env["COCOLO_PYTHON"],
                             owner_path=env["COCOLO_OWNER_PATH"], bash_version=env["COCOLO_BASH_VERSION"], **options)

        def run_foreground(argv):  # Wizard.run_foreground: attest.py emulated, its output on the terminal
            # The FAKE_ATTEST stub prints only to stdout; a kept terminal run hands over the real terminal.
            status, out, err = self.emulate(list(argv))
            term.write((out + err).decode("utf-8", "replace"))
            return status
        wizard.run_foreground = run_foreground
        self.result: list = []

        def main():
            code = 0
            with mock.patch("signal.signal"):  # The real handlers belong to the process's main thread.
                try:
                    wizard.main()
                except terminal.Stop as stop:
                    code = stop.code
                    if stop.message:
                        self.output.write(stop.message + "\n")
                except BaseException:  # As an uncaught error in the process: a traceback and status 1.
                    import traceback
                    self.output.write(traceback.format_exc())
                    code = 1
                finally:
                    try:
                        wizard.cleanup()
                    finally:
                        self.result.append(code)
        self.thread = threading.Thread(target=main, daemon=True)
        self.pid = 1
        self.thread.start()

    def _pull(self) -> None:
        text = self.output.take()
        if text:
            self.screen += text
            self.transcript += text

    def expect(self, text: str, timeout: float = 25.0) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self._pull()
            if text in self.screen:
                return
            if self.thread is not None and not self.thread.is_alive():
                self._pull()
                if text in self.screen:
                    return
                break
            time.sleep(0.02)
        self.fail(f"never saw {text!r}; last screen: {re.sub(chr(27) + r'.*?[A-Za-z]', '', self.screen[-1500:])!r}")

    def settle(self, seconds: float = 0.6) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self._pull()
            time.sleep(0.02)
        self._pull()

    def send(self, data: str) -> None:
        self.screen = ""
        self.keys.put(data.encode())

    def wait_for_line_editor(self, timeout: float = 25.0) -> None:
        pass  # In-process the editor reads every key itself.

    def finish(self, timeout: float = 10.0) -> int:
        if self.thread is None:  # refused before the wizard started (an answers file)
            self._pull()
            return self.result[0]
        self.thread.join(timeout)
        self._pull()
        if self.thread.is_alive():
            self.fail("the wizard did not exit")
        self.pid = 0
        return self.result[0]

    def _reap(self) -> None:
        """Input closed, as when the terminal goes; the wizard must then end before anything it uses is
        restored (this runs before the environment, folder and trust patches are undone)."""
        if self.thread is not None and self.thread.is_alive():
            self.keys.put(_EOF)
            self.thread.join(30)
            if self.thread.is_alive():
                print(f"{self.id()}: the wizard thread did not end; stopping the test process", file=sys.stderr)
                os._exit(1)
        while getattr(self, "_undo", None):
            self._undo.pop(0)()
        # As the terminal driver: no private working folder left behind.
        for path in self.scratch_entries():
            if Path(path).parent == self.scratch:
                shutil.rmtree(path, ignore_errors=True)
