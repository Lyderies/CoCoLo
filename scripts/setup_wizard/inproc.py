"""ONE-4, ONE-6, ONE-9a: the owner tools, this clone's CLI operations and the path helper, run INSIDE the wizard's own
Python instead of as one Python start each.

Every call keeps the signature and the reply of the process it replaces (arguments in, exit status, standard output
and standard error out). One wrapper (`guarded`) isolates a call: streams, standard input, working folder, environment,
umask, argument list and signal handlers are saved and put back, a tool's SystemExit becomes its exit status, and the
wizard's cancellation (SIGINT, SIGTERM, SIGHUP) is kept for the whole call: it is latched, so a tool that swallows the
interruption still cannot return normally, and no other step runs. No file or database I/O at import time."""

import contextlib
import io
import os
import re
import signal
import sys
import threading
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

from . import effects, handover
from .terminal import Stop

CLONE = effects.CLONE
ORCH_DIR = CLONE / "packages" / "codex-agents" / "native-package" / ".codex" / "orchestration"
CLONE_CLI = ORCH_DIR / "cli.py"
ATTEST = CLONE / "scripts" / "attest.py"
WIZARD = CLONE / "scripts" / "setup-wizard.py"
PYF = ["-I", "-B", "-S", "-X", "pycache_prefix=/dev/null"]
INSTALLER = CLONE / "scripts" / "install.py"
# ONE-9b: protected scopes. Cancellation is latched, never raised, while one runs; the call finishes (or rolls back through
# its own journal) and the engine's cancellation is delivered afterwards. Each scope has an END-TO-END monotonic deadline
# (seconds from the start of the call). Nothing kills a writing transaction when it passes: the transaction checks it
# between its steps (`expired()`), and on expiry it FAILS and RECONCILES (the installer rolls back through its journal;
# a commit leaves the index as git_tool reports) before the cancellation is honoured. A single step is bounded by its own
# timeouts, so the worst case is deadline + the longest step. Seconds: installer transaction 900, commit and index
# reconciliation 120, records/service hand-over 600 (the hand-over commands have their own shorter timeouts).
SCOPES = {"installer": 900.0, "git": 120.0, "handover": 600.0}
# The only CLI commands that run in-process. `learning-serve` replaces its process (os.execv): never here.
CLI_OPS = frozenset({
    "learning-register", "learning-status", "learning-start-project-service", "learning-update-check",
    "learning-update-takeover", "provider-observe", "codex-session-scan", "host-command", "install-codex-rule",
    "remove-codex-rule",
    # attest.py's own CLI calls during a billing or owner-key hand-off (run in this process, ONE-3)
    "learning-configure-owner-key", "learning-replace-owner-key", "learning-record-billing-attestation"})
CANCEL_SIGNALS = tuple(getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name))
# Test observer (None in production): hook(kind, argv, source) -> None (run for real) or (status, stdout, stderr).
# `argv` is the argument text the replaced process had after the interpreter (flags first); `source` the callable.
hook = None
_CLI: list = []


def observer_argv(kind: str, args) -> list[str]:
    """The argument list the replaced process would have had after the interpreter."""
    script = {"cli": str(CLONE_CLI), "tool": str(ATTEST), "handoff": str(ATTEST), "installer": str(INSTALLER)}.get(kind)
    if kind == "nested":  # args[0] is the package installer's own path
        return [*PYF, *args]
    if kind == "git":  # setup.sh's owner_git argument text: the loader program, install.py, then the git tool's own
        return [*PYF, "-c", effects.OWNER_GIT, str(INSTALLER), *args]
    if kind == "helper":
        return [*PYF, str(WIZARD), "--helper", *args]
    return [*PYF, script, *args]


def _status(code) -> int:
    """`sys.exit(code)` as a process reports it."""
    if code is None:
        return 0
    if isinstance(code, int):
        return code & 0xFF
    print(code, file=sys.stderr)
    return 1


class Cancelled(BaseException):
    """ONE-9a: the cancellation as it travels through tool code. A BaseException, so the catch-alls (`except Exception`)
    in the CLI and the installers cannot swallow it; `guarded` turns it back into the engine's own cancellation."""

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


class Contaminated(Stop):
    """A module of this clone's CLI package was already loaded from somewhere else (ONE-4: fail closed)."""


_LATCHED: list = []  # signals that arrived during the running call
_DEPTH = [0]  # nested guarded calls
_PROTECTED = [0]  # protected scopes running (nested calls inherit it)
_DEADLINE: list = []  # monotonic deadline of the outermost protected scope


def expired() -> bool:
    """The running protected scope's end-to-end deadline has passed (checked between steps; never an interruption)."""
    return bool(_DEADLINE) and time.monotonic() >= _DEADLINE[-1]
ORIGINS: dict = {}  # module name -> file, of the CLI and its package as loaded (recorded after each CLI call)
scope_hook = None  # engine: scope_hook(event, scope_name, status) for "enter", "latched", "exit" of a protected scope (ONE-9)
sink = None  # production operation log: sink(record dict) (set by the wizard); None = not recorded


def _scope_event(event: str, seconds, status=None) -> None:
    if scope_hook is not None:
        name = next((key for key, value in SCOPES.items() if value == seconds), "scope")
        with contextlib.suppress(Exception):
            scope_hook(event, name, status)


class DeadlineExpired(Exception):
    """ONE-9b: a protected scope's end-to-end deadline passed at a safe boundary; the step does not start (or, at the end,
    does not report success). An ordinary failure of the call, never an interruption of a write."""


TIME_LIMIT = ("Setup stopped: this step passed its time limit, so it was not carried on or reported as done. What it had "
              "already written is as the earlier steps left it; run setup again to check and finish it.\n")


def boundary() -> None:
    """A safe boundary inside a protected scope: before a step starts and before success. Raises DeadlineExpired."""
    if expired():
        raise DeadlineExpired(TIME_LIMIT)


def checkpoint() -> None:
    """Before a later change: a cancellation that has arrived stops the call here, whatever caught it before. Inside a
    protected scope it does not (ONE-9a/ONE-9b): a hand-over that has moved records must go on to its durable end, and
    the outer guard delivers the cancellation once the whole scope is complete."""
    if _LATCHED and not _PROTECTED[0]:
        raise Cancelled(_LATCHED[0])


def check_origins(*, record: bool = False) -> None:
    """Every `codex_agents.*`, `bytecode_runtime` and the loaded CLI come from this clone, or the call does not run."""
    root = os.path.realpath(ORCH_DIR)
    claude = os.path.realpath(CLONE / "packages" / "claude-agents")
    found = {}
    for name, module in list(sys.modules.items()):
        if name.split(".")[0] in ("codex_agents", "bytecode_runtime", "cocolo_clone_cli", "claude_agents"):
            where = getattr(module, "__file__", None)
            if where is not None:
                found[name] = os.path.realpath(where)
    for name, where in found.items():
        base = claude if name.split(".")[0] == "claude_agents" else root
        if not (where == base or where.startswith(base + os.sep)):
            raise Contaminated(1, "Setup stopped before changing anything: another copy of CoCoLo's code is already "
                                  "loaded (" + name + "). Start setup again from a fresh terminal.", stderr=True)
    if record:
        ORIGINS.clear()
        ORIGINS.update(found)


def _redirect(out_path, err_path, undo):
    """Descriptors 0, 1 and 2 to nothing, the output file and the error file; each is registered in `undo` the moment
    it is acquired, so a failure half-way still restores every one."""
    for number, path in ((0, os.devnull), (1, out_path), (2, err_path)):
        flags = os.O_RDONLY if number == 0 else os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        fd = os.open(path, flags, 0o600)
        undo.append(lambda fd=fd: os.close(fd))
        if number == 1:
            sys.stdout.flush()
        elif number == 2:
            sys.stderr.flush()
        copy = os.dup(number)
        undo.append(lambda number=number, copy=copy: (os.dup2(copy, number), os.close(copy)))
        os.dup2(fd, number)
    streams = [open(os.devnull, encoding="utf-8")]  # noqa: SIM115
    undo.append(streams[0].close)
    for number in (1, 2):
        stream = open(number, "w", encoding="utf-8", errors="surrogateescape", closefd=False)  # noqa: SIM115
        undo.append(stream.close)
        streams.append(stream)
    return streams


def guarded(function, args, *, out_path=None, err_path=None, environ=None, patches=(), scope=None,
            passthrough=False, stdin_text=None, verify_deadline=False) -> tuple[int, bytes, bytes]:
    """function(args) as `sys.exit(function(args))` in a process of its own: (status, stdout, stderr).
    Output goes to the two files when given (also at descriptor level), else to memory. Cancellation signals are held
    while state is set up and put back; during the call they raise `Cancelled` (a BaseException) and are latched, so
    no catch-all can swallow one; afterwards every piece of state is restored (each step even when another fails) and the
    engine's own handler delivers the cancellation (ONE-9a). `patches` are (object, name, value) set for the call."""
    main_thread = threading.current_thread() is threading.main_thread()
    mask = lambda how: signal.pthread_sigmask(how, set(CANCEL_SIGNALS)) if main_thread else set()  # noqa: E731
    before = None  # the signal mask to put back; set the moment signals are first held
    handlers: dict = {}
    undo: list = []
    memory = captured = None
    status = 1
    if not _DEPTH[0]:
        _LATCHED.clear()
    _DEPTH[0] += 1
    protected = scope is not None
    if protected:
        _PROTECTED[0] += 1
        _DEADLINE.append(time.monotonic() + float(scope))
        _scope_event("enter", scope)
    cancelled = None
    failures: list = []
    try:
        before = mask(signal.SIG_BLOCK)  # held until the call itself runs
        umask = os.umask(0)
        os.umask(umask)
        try:
            cwd = os.getcwd()
        except OSError:
            cwd = None  # the working folder is already gone: nothing to put back
        saved = SimpleNamespace(env=dict(os.environ), cwd=cwd, argv=list(sys.argv), path=list(sys.path),
                                streams=(sys.stdin, sys.stdout, sys.stderr))
        if main_thread:
            for number in CANCEL_SIGNALS:
                previous = signal.getsignal(number)
                handlers[number] = previous

                def latch(signum, frame):
                    _LATCHED.append(signum)
                    if _PROTECTED[0]:
                        _scope_event("latched", scope)
                    if not _PROTECTED[0]:  # inside a protected scope it is only recorded: the call finishes first
                        raise Cancelled(signum)
                if callable(previous):
                    signal.signal(number, latch)
                    undo.append(lambda number=number, previous=previous: signal.signal(number, previous))
        for target, name, value in patches:
            old = getattr(target, name)
            setattr(target, name, value)
            undo.append(lambda target=target, name=name, old=old: setattr(target, name, old))
        if passthrough:
            pass  # the terminal itself (an interactive hand-off): streams and descriptors stay as they are
        elif out_path is not None:
            sys.stdin, sys.stdout, sys.stderr = _redirect(out_path, err_path, undo)
        else:
            memory = (io.BytesIO(), io.BytesIO())
            sys.stdin = io.TextIOWrapper(io.BytesIO((stdin_text or "").encode("utf-8")), encoding="utf-8")
            sys.stdout = io.TextIOWrapper(memory[0], encoding="utf-8", errors="surrogateescape", write_through=True)
            sys.stderr = io.TextIOWrapper(memory[1], encoding="utf-8", errors="surrogateescape", write_through=True)
        os.environ.update(environ or {})
        try:
            if main_thread:
                mask(signal.SIG_UNBLOCK)  # the call may now be cancelled (a signal held until now arrives here)
            status = _status(function(list(args)))
            if verify_deadline and status == 0 and expired():  # ONE-9b: before success: past the limit is a failure
                sys.stderr.write(TIME_LIMIT)
                status = 1
        except SystemExit as leave:
            status = _status(leave.code)
            if verify_deadline and status == 0 and expired():
                sys.stderr.write(TIME_LIMIT)
                status = 1
        except Cancelled as stop:
            cancelled = stop
        except DeadlineExpired as late:
            sys.stderr.write(str(late))
            status = 1
        except Exception:
            traceback.print_exc()
            status = 1
        finally:
            if main_thread:
                mask(signal.SIG_BLOCK)
        for stream in (sys.stdout, sys.stderr):
            with contextlib.suppress(Exception):
                stream.flush()
        if memory is not None:
            captured = (memory[0].getvalue(), memory[1].getvalue())
    finally:
        pending: list = []
        try:
            if protected:
                _PROTECTED[0] -= 1
                _DEADLINE.pop()
                _scope_event("exit", scope, status)
            _DEPTH[0] -= 1
            if main_thread and before is not None:
                mask(signal.SIG_BLOCK)
            for stream in (sys.stdout, sys.stderr):
                with contextlib.suppress(Exception):
                    stream.flush()
            for step in reversed(undo):  # every step is attempted, whatever another one raised
                try:
                    step()
                except BaseException as error:
                    failures.append(error)
            if "saved" in locals():
                for restore in (lambda: setattr(sys, "stdin", saved.streams[0]),
                                lambda: setattr(sys, "stdout", saved.streams[1]),
                                lambda: setattr(sys, "stderr", saved.streams[2]), lambda: os.environ.clear(),
                                lambda: os.environ.update(saved.env),
                                lambda: saved.cwd is None or os.chdir(saved.cwd), lambda: os.umask(umask),
                                lambda: sys.argv.__setitem__(slice(None), saved.argv),
                                lambda: sys.path.__setitem__(slice(None), saved.path)):
                    try:
                        restore()
                    except BaseException as error:
                        failures.append(error)
            if _CLI and str(ORCH_DIR) not in sys.path:
                sys.path.append(str(ORCH_DIR))  # lazy imports of the loaded CLI keep working in later calls
            pending = [] if _DEPTH[0] else list(_LATCHED)  # a nested call leaves it to the outer one
            if not _DEPTH[0]:
                _LATCHED.clear()
        finally:
            if main_thread and before is not None:  # always: a signal held meanwhile reaches the engine's handler now
                signal.pthread_sigmask(signal.SIG_SETMASK, before)
    if failures:
        raise Stop(1, "Setup could not put its own state back after a step (" + type(failures[0]).__name__
                   + "), so it stops here. Start setup again from a fresh terminal.", stderr=True)
    for number in pending:  # one that arrived during the call: the engine's own cancellation, now
        if callable(handlers.get(number)):
            handlers[number](number, None)
    if cancelled is not None:
        raise Stop(130)
    if memory is not None:
        return status, captured[0], captured[1]
    if passthrough:
        return status, b"", b""
    return status, Path(out_path).read_bytes(), Path(err_path).read_bytes()


# Steps of the CLI that change things after an earlier step: each checks for a cancellation first (ONE-9a).
_CHECKPOINTED = ("_start_collector_quietly", "_unpark_start", "_start_project_host", "_register_project",
                 "_takeover_check_report", "_run_update_takeover", "record_setup_launch", "migrate_legacy_state")


def checkpointed(step):
    """`step` that first passes the cancellation checkpoint (a no-op inside a protected scope, see `checkpoint`)."""
    def wrapped(*a, **k):
        checkpoint()
        boundary()  # ONE-9b: a later phase of a protected hand-over does not start once the scope's deadline has passed
        if _CLI and getattr(_CLI[0], "_takeover_check_report", None) is wrapped:
            a[0]._wizard_update = handover.wizard_update()
        if _CLI and getattr(_CLI[0], "_run_update_takeover", None) is wrapped:
            a[0]._wizard_update = handover.wizard_update()
            handover.publish()
        return step(*a, **k)
    return wrapped


def load_cli():
    """This clone's cli.py, loaded once from its path, its mutating steps checkpointed; fails closed on contamination."""
    if _CLI:
        return _CLI[0]
    import importlib.util
    check_origins()  # before the CLI loads anything: nothing of this package may already be loaded from elsewhere
    spec = importlib.util.spec_from_file_location("cocolo_clone_cli", CLONE_CLI)
    spec.loader = effects.SourceOnly("cocolo_clone_cli", str(CLONE_CLI))  # ONE-6: from source, never the cache loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["cocolo_clone_cli"] = module
    try:
        with effects.source_only():
            spec.loader.exec_module(module)  # a refusal at load (SystemExit) is the call's reply
    except BaseException:
        sys.modules.pop("cocolo_clone_cli", None)
        raise
    for name in _CHECKPOINTED:
        step = getattr(module, name, None)
        if callable(step):
            setattr(module, name, checkpointed(step))
    _CLI.append(module)
    return module


def _cli_main(args):
    load_cli()
    check_origins(record=True)
    sys.argv = [str(CLONE_CLI), *args]
    try:
        handover.receive(args)
        return _CLI[0].main()
    finally:
        check_origins(record=True)


def _paths_helper(args):
    """setup-wizard.py `--helper paths` (the one helper the wizard itself runs): NUL-separated paths to commit."""
    import json
    if len(args) != 5 or args[0] != "paths":
        print("unknown helper", file=sys.stderr)
        return 2
    try:
        planned = [item.decode("utf-8") for item in Path(args[3]).read_bytes().split(b"\0") if item]
    except (OSError, UnicodeDecodeError):
        return 3
    try:
        with open(args[1], encoding="utf-8") as handle:
            applied = json.load(handle)
    except Exception:
        applied = None
    try:
        items = effects.commit_candidates(args[2], applied or {}, planned)
    except effects.EffectRefused as exc:
        return 3 if "unsafe" in str(exc) else 4
    sys.stdout.buffer.write(b"".join(item.encode("utf-8", "surrogateescape") + b"\0" for item in items))
    return 0


_NESTED: dict = {}


def run_nested(args):
    """A package installer (codex-agents install.py, claude-agents package.py), loaded once from its path, its `main()`
    reading `args[1:]` as its command line; the same arguments, status and JSON reply as the process it replaces."""
    path = str(args[0])
    _load_nested(path)
    sys.argv = [path, *args[1:]]
    pair = handover.preparing()
    if args[1:2] == ["prepare-bytecode"] and path == str(CLONE / "packages/codex-agents/scripts/install.py"):
        stage = (lambda *items: pair.prepare(_NESTED[path], *items)) if pair else None
        return _NESTED[path].main(stage=stage, project_writer=effects.installer()._PROJECT_WRITER.get())
    if args[1:2] == ["discard-candidate-bytecode"] and path == str(CLONE / "packages/codex-agents/scripts/install.py"):
        return _NESTED[path].main(project_writer=effects.installer()._PROJECT_WRITER.get())
    return _NESTED[path].main()


def _load_nested(path: str) -> None:
    if path not in _NESTED:
        if not os.path.realpath(path).startswith(os.path.realpath(CLONE / "packages") + os.sep):
            raise ValueError("not one of this clone's package installers")
        name = "cocolo_nested_" + str(abs(hash(path)))
        _NESTED[path] = effects.load_from_source(name, path)


class _SourceFinder:
    """A meta-path finder for the preload: the application packages are found where they always are, but loaded by the
    source-only loader, so the activated cache loader never sees them (ONE-6)."""

    TOP = ("codex_agents", "claude_agents", "bytecode_runtime")

    @classmethod
    def find_spec(cls, name, path=None, target=None):
        import importlib.machinery
        if name.split(".")[0] not in cls.TOP:
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        if spec is not None and isinstance(spec.loader, importlib.machinery.SourceFileLoader):
            spec.loader = effects.SourceOnly(spec.loader.name, spec.loader.path)
        return spec


CLAUDE_SRC = CLONE / "packages" / "claude-agents" / "src"


def preload(check=None) -> None:
    """ONE-6: every module the persisting operations will call is loaded, from SOURCE (never the activated cache loader),
    before the first call that can persist bytecode: the tools, the installer, the CLI, both package installers and every
    `codex_agents` / `claude_agents` module any of them imports, lazily or not. `check` (the engine's initialize deadline) is
    called between the loads (ONE-11)."""
    check = check or (lambda: None)
    sys.meta_path.insert(0, _SourceFinder)
    try:
        with effects.source_only():
            effects.attest()
            check()
            effects.installer()
            check()
            load_cli()
            check_origins(record=True)
            check()
            for path in (CLONE / "packages" / "codex-agents" / "scripts" / "install.py",
                         CLONE / "packages" / "claude-agents" / "scripts" / "package.py"):
                _load_nested(str(path))
                check()
            _load_lazy_imports()
            check()
    finally:
        with contextlib.suppress(ValueError):
            sys.meta_path.remove(_SourceFinder)


def _lazy_modules():
    """Every `codex_agents` module any of the loaded program files names in an import statement, anywhere in the file
    (function bodies included), followed through the package: the lazy imports a call would otherwise load later."""
    import ast
    package = ORCH_DIR / "codex_agents"
    wanted, queue = set(), [CLONE_CLI, ATTEST, INSTALLER, CLONE / "packages" / "codex-agents" / "scripts" / "install.py"]
    seen = set()
    while queue:
        path = queue.pop()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        is_package_file = path.parent == package
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.ImportFrom):
                if node.level == 1 and is_package_file and node.module:
                    names.append("codex_agents." + node.module)
                elif node.level == 1 and is_package_file:
                    names += ["codex_agents." + alias.name for alias in node.names]
                elif node.level == 0 and node.module and node.module.split(".")[0] == "codex_agents":
                    names.append(node.module)
                    names += [node.module + "." + alias.name for alias in node.names]
            elif isinstance(node, ast.Import):
                names += [alias.name for alias in node.names if alias.name.split(".")[0] == "codex_agents"]
            for name in names:
                base = package.joinpath(*name.split(".")[1:])
                target = base.with_suffix(".py") if base.with_suffix(".py").is_file() else base / "__init__.py"
                if name.count(".") >= 1 and target.is_file() and name not in wanted:
                    wanted.add(name)
                    queue.append(target)
    return sorted(wanted)


def _claude_modules() -> list[str]:
    """Claude packaging: `claude_agents` and every module of that package (package.py imports it inside `main`)."""
    return ["claude_agents"] + sorted(
        "claude_agents." + path.stem for path in (CLAUDE_SRC / "claude_agents").glob("*.py") if path.stem != "__init__")


def _load_lazy_imports() -> None:
    import importlib
    if str(CLAUDE_SRC) not in sys.path:
        sys.path.insert(0, str(CLAUDE_SRC))  # as package.py itself does at its own import
    for name in [*_lazy_modules(), *_claude_modules()]:
        importlib.import_module(name)
    check_origins(record=True)


def _hand_off_cli(args, stdin_text):
    """attest.py's run_cli, in this process: the owner-key and billing commands it names, with the grant on stdin."""
    if expired():  # ONE-9b: inside an expired scope no further hand-over call starts
        return 1, b"", TIME_LIMIT.encode()
    return execute("cli", args, stdin_text=stdin_text, scope="handover")


def _runner(kind: str, argv):
    """What install.py calls instead of starting a process (its RUNNER): (status, stdout, stderr)."""
    if expired():  # ONE-9b: a nested package installer or owner-CLI call does not start after the deadline
        return 1, b"", TIME_LIMIT.encode()
    return execute(kind, argv)


def _installer_main(args):
    install = effects.installer()
    return install.main(list(args))


def prepare_fresh_owner_state() -> None:
    """Trusted ordinary entry only, after explicit installation intent.

    This is directory preparation, not an installer/admission operation or a
    new owner-tool command. The installer rechecks freshness and history itself.
    """
    check_origins()
    with effects.source_only():
        if not effects.fresh_default_owner_state():
            raise effects.EffectRefused("Private state changed after the setup choice; run setup again.")
        install = effects.installer()
        try:
            install._prepare_owner_state()
        except install.InstallRefused as exc:
            raise effects.EffectRefused(str(exc)) from exc


def _git_main(args):
    return effects.installer()._git_tool(list(args))  # not git_tool: its own signal handlers would replace the engine's


def _handoff_main(args):
    return effects.attest().main(list(args))


def _owner_main(args):
    """Wizard-private move, without registering a project or adding an attest command.

    The runtime owns all copying, locking, collector shutdown and validation. An
    approved schema upgrade still runs at ordinary registration, with its existing
    backups; here its separate consent only permits moving those older records.
    """
    if args[:1] != ["move-reviewed-state"]:
        return effects.attest().owner_tool(args)
    import importlib
    import json
    if (len(args) not in (5, 6) or args[1] != "--project-root"
            or args[3] != "--move-legacy-state"
            or (len(args) == 6 and args[5] != "--upgrade-ledger")
            or re.fullmatch(r"[0-9a-f]{64}|none", args[4]) is None):
        return 2
    cli = load_cli()
    check_origins(record=True)
    try:
        admission = importlib.import_module("codex_agents.git_admission")
        with effects.source_only(), admission.admission_authority(None):
            # Preserve the registration entry's runtime/session/root guards; do
            # not enter main(), which would also register and start the project.
            registration = cli.build_parser().parse_args(["learning-register", *args[1:]])
            cli._require_protected_runtime(registration)
            cli._require_own_roots(registration)
            store = importlib.import_module("codex_agents.learning_store")
            paths = importlib.import_module("codex_agents.host_paths")
            cli.validate_collector_runtime(CLONE_CLI)
            legacy = paths.legacy_state_root()
            if legacy is None or store.legacy_signers_digest(legacy) != args[4]:
                raise store.StateError(store.LEGACY_CHANGED)
            # As learning-register: ask before stopping, preparing parents or moving.
            behind = cli.legacy_ledger_schema_behind()
            if behind is not None and "--upgrade-ledger" not in args:
                print(json.dumps({"ready": False, "reason_code": "ledger_upgrade_required",
                                  "ledger_schema_version": behind, "state_moved": None}))
                return 2
            moved = cli.migrate_legacy_state(CLONE_CLI, Path(args[2]), approved_signers=args[4])
            print(json.dumps({"ready": moved is not None,
                              "state_moved": str(moved) if moved is not None else None}))
            return 0 if moved is not None else 2
    except (cli.StateError, cli.CollectorError, cli.ContractError, cli.HostCommandError,
            cli.OwnRootRefused, OSError, ValueError) as exc:
        print(json.dumps({"ready": False, "reason_code": "legacy_state_move_refused", "error": str(exc)}))
        return 2
    finally:
        check_origins(record=True)


def _source(kind: str):
    if kind == "tool":
        return _owner_main
    if kind == "helper":
        return _paths_helper
    if kind == "installer":
        return _installer_main
    if kind == "git":
        return _git_main
    if kind == "nested":
        return run_nested
    if kind == "handoff":
        return _handoff_main
    return _cli_main


_SECRET_FLAG = re.compile(r"token|secret|pass|key|credential", re.IGNORECASE)


def sanitized(args) -> str:
    """The argument text for the operation log: control characters out, long values cut, a value after a flag that
    names a secret replaced (the operations take none today; this keeps it so)."""
    shown, hide = [], False
    for item in args:
        text = re.sub(r"[\x00-\x1f\x7f]", "", str(item))[:120]
        shown.append("***" if hide else text)
        hide = text.startswith("-") and bool(_SECRET_FLAG.search(text)) and "=" not in text
    return " ".join(shown)


def _emit(record: dict) -> None:
    """The one production boundary every in-process operation passes: sink(record)."""
    if sink is not None:
        with contextlib.suppress(Exception):
            sink(dict(record))


def execute(kind: str, args, *, out_path=None, err_path=None, environ=None, scope=None,
            stdin_text=None) -> tuple[int, bytes, bytes]:
    """One in-process operation: kind "cli" (this clone's cli.py), "tool" (attest.py owner_tool) or "helper"
    (the path helper). The test observer sees the argument text and the callable first."""
    args = [str(item) for item in args]
    if kind == "cli" and (not args or args[0] not in CLI_OPS):
        raise ValueError("not an operation that runs in the wizard's own process")
    if kind == "helper" and args[:1] != ["paths"]:
        raise ValueError("not an operation that runs in the wizard's own process")
    if kind not in ("cli", "tool", "helper", "installer", "git", "nested", "handoff"):
        raise ValueError("not an operation that runs in the wizard's own process")
    record = {"op": kind + " " + (args[0] if args else ""), "argv": sanitized(args), "outcome": "started",
              "seconds": 0.0}
    started = time.monotonic()
    _emit(record)
    record = dict(record, outcome="interrupted: completion not recorded, changes unknown")
    try:
        replaced = hook(kind, observer_argv(kind, args), _source(kind)) if hook is not None else None
        if replaced is not None:
            if out_path is not None:
                Path(out_path).write_bytes(replaced[1])
                Path(err_path).write_bytes(replaced[2])
            result = replaced
        else:
            result = real(kind, args, out_path=out_path, err_path=err_path, environ=environ, scope=scope,
                          stdin_text=stdin_text)
        record["outcome"] = f"exit {result[0]}"
        return result
    finally:
        record["seconds"] = round(time.monotonic() - started, 3)
        _emit(record)


def real(kind: str, args, *, out_path=None, err_path=None, environ=None, scope=None,
         stdin_text=None) -> tuple[int, bytes, bytes]:
    """The operation itself, never the observer's stand-in."""
    args = [str(item) for item in args]
    function = _source(kind)
    patches = ()
    if kind == "tool":  # attest's own signal handlers would replace the wizard's: never during a call (ONE-9a)
        attest = effects.attest()
        patches = ((attest, "_install_handlers", lambda: {}), (attest, "_restore_handlers", lambda previous: None))
    passthrough = kind == "handoff"
    if kind in ("tool", "handoff"):
        attest = effects.attest()
        patches = ((attest, "_install_handlers", lambda: {}), (attest, "_restore_handlers", lambda previous: None))
        if kind == "handoff":  # attest's own CLI calls (observe, prepare, record) run in this process too (ONE-3)
            patches += ((attest, "CLI_RUNNER", _hand_off_cli),)
        patches += ((attest, "DEADLINE_CHECK", expired),)
    if kind in ("installer", "git"):  # the installer's own boundaries (packages, settings, the branch move) see the scope's deadline
        install = effects.installer()
        patches += ((install, "DEADLINE_CHECK", expired),)
        if kind == "installer":  # its nested installers and owner-CLI calls run in this process too (ONE-4)
            patches += ((install, "RUNNER", _runner),)
    return guarded(function, args, out_path=out_path, err_path=err_path, environ=environ, patches=patches,
                   scope=SCOPES[scope] if scope else None, passthrough=passthrough, stdin_text=stdin_text,
                   verify_deadline=kind in ("cli", "nested", "handoff", "tool"))
