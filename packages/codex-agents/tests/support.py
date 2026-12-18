from __future__ import annotations

import os
import sys
import tempfile
import types
import unittest
from unittest import mock
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
BUNDLE_ROOT = REPOSITORY_ROOT / "native-package"
ORCHESTRATION_ROOT = BUNDLE_ROOT / ".codex" / "orchestration"
FIXTURES_ROOT = Path(__file__).resolve().parent / "fixtures"
# The system temp directory with symlinks resolved (macOS /tmp is a symlink), because the
# package refuses symlinked paths.
TEMP_ROOT = os.path.realpath(tempfile.gettempdir())
# A short, unsymlinked root for tests that bind Unix sockets (macOS caps their paths at
# 103 bytes and its per-user temp directory is long). Linux has no /private.
SHORT_TMP = "/private/tmp" if sys.platform == "darwin" else "/tmp"
sys.path.insert(0, str(ORCHESTRATION_ROOT))

# A4R-1 test seam: runner provider children get an allowlisted environment; the scripted fake providers
# (fixtures/s32) read FAKE_* variables, which reach them only while this marker module is registered. Only a test
# process registers it; the product never imports it and accepts no prefix but FAKE_ from it.
_SEAMS = types.ModuleType("cocolo_test_seams")
_SEAMS.RUNNER_CHILD_ENV_PREFIXES = ("FAKE_",)
sys.modules.setdefault("cocolo_test_seams", _SEAMS)


CI_FACTOR_BOUNDS = (1.0, 3.0)  # D1747: the policy documents ci_factor 3.0 (CI run 8 p90 3.00; was 2.0, measured 1.2-2.0); outside 1-3 is a broken policy


def ci_factor(policy=None):
    """D1745C: the budget policy's CI factor (scripts/test-budget-policy.json) when the runner marks this a CI run
    (COCOLO_TEST_CI=1, set by scripts/parallel_tests.py on GitHub runners), 1.0 elsewhere. A fixed wait that a loaded
    2-lane shard on a 4-core runner can exceed is multiplied by it, as module budgets are. D1747: the value must be a
    finite number within CI_FACTOR_BOUNDS; a missing, unreadable or out-of-range policy raises ValueError (never
    silently infinite, NaN or huge). `policy` names another file, for the test of this check."""
    import json
    import math
    if os.environ.get('COCOLO_TEST_CI') != '1':
        return 1.0
    path = policy or REPOSITORY_ROOT.parents[1] / 'scripts' / 'test-budget-policy.json'
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))['ci_factor']
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f'ci_factor unreadable in {path}: {error!r}') from None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not CI_FACTOR_BOUNDS[0] <= value <= CI_FACTOR_BOUNDS[1]:
        raise ValueError(f'ci_factor {value!r} in {path} must be a finite number within {CI_FACTOR_BOUNDS}')
    return float(value)


def test_bound(seconds, policy=None):
    """109c (owner Q1791): a fixed wall-clock bound in a test. `seconds` unchanged on a local run; `seconds` x ci_factor()
    on a CI run (COCOLO_TEST_CI=1). A bad policy on CI raises ValueError (from ci_factor), never an unscaled bound."""
    return seconds * ci_factor(policy) if os.environ.get('COCOLO_TEST_CI') == '1' else seconds


test_bound.__test__ = False  # a helper, not a test, for runners that collect by name


def status_when_ready(read, wait=None, poll=0.2, sleep=None, clock=None):
    """The `(exit code, report)` of `read()` (one learning-status call), re-read while the collector's records are busy:
    the designed answer (refusal_steps `status_ledger_busy`: "run learning-status again in a moment") is retried for at
    most `wait` seconds (default 10 x ci_factor). Any other reply, including any other refusal, is returned at once, and
    exhaustion returns the last busy reply, so the caller's assertion fails exactly as it would without the retry."""
    import time
    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    deadline = clock() + (10.0 * ci_factor() if wait is None else wait)
    while True:
        code, report = read()
        busy = code != 0 and isinstance(report, dict) and report.get('reason_code') == 'status_ledger_busy'
        if not busy or clock() >= deadline:
            return code, report
        sleep(poll)


def owner_state_environment(test):
    """D1718: the environment overrides that give a process this test starts (it runs `python -I` and reads the owner
    state itself) a private home holding an empty prepared owner state (`.local/state/codex-agents`, 0700). Every such
    process imports the runtime's native-spawn guard, which refuses every process it starts while the owner state folder
    is unreadable, and a CI runner has none. The product check is untouched; only the account this test's children read
    is the test's own. One home per test."""
    cached = getattr(test, '_owner_state_environment', None)
    if cached is None:
        folder = tempfile.TemporaryDirectory(dir=SHORT_TMP)
        test.addCleanup(folder.cleanup)
        home = Path(os.path.realpath(folder.name)) / 'owner-home'
        home.mkdir(mode=0o700)
        (home / '.codex').mkdir(mode=0o700)  # D1761: an empty Codex home, as the personal-instructions check needs
        state = home
        for name in ('.local', 'state', 'codex-agents'):
            state = state / name
            state.mkdir(mode=0o700)
        cached = test._owner_state_environment = {'HOME': str(home), 'XDG_STATE_HOME': str(home / '.local' / 'state')}
    return dict(cached)


def resolved_codex(version):
    """Routing kwargs for a cached version without a live provider check."""
    from codex_agents.admission_metadata import ProviderStateSnapshot

    project = 'fixture-project'
    snapshot = ProviderStateSnapshot(project, 1, {
        'codex': {'state': 'ample', 'client_version': version},
        'claude': {'state': 'ample'},
    })
    return {'provider_snapshot': snapshot, 'project_id': project}


def assert_dropped(test, client):
    """The service closed the connection. Linux resets it when unread input remains."""
    try:
        test.assertEqual(b"", client.recv(1))
    except ConnectionResetError:
        pass


def assert_refused(test, client, reason):
    """R7b: the service sent its fixed refusal line, then closed. Linux may reset the connection instead
    when unread input remains, which loses the line; that is the documented best effort."""
    try:
        received = client.recv(64)
    except ConnectionResetError:
        return
    test.assertIn(received, (b'{"refused":"' + reason.encode() + b'"}\n', b""))
    try:
        test.assertEqual(b"", client.recv(1))
    except ConnectionResetError:
        pass


# Operational QA runs checks inside macOS Seatbelt (sandbox-exec); other platforms fail closed.
MACOS_SANDBOX_ONLY = unittest.skipUnless(
    sys.platform == "darwin", "operational-check sandbox (sandbox-exec) is macOS-only"
)

# Provider admission denies any process with a provider API key, so the tests
# never inherit one from the developer's shell.
for _name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
    os.environ.pop(_name, None)

# The lifecycle detects its host from environment markers. These tests drive it
# as a Codex host unless a test sets the Claude markers itself, so they never
# depend on the shell that runs them.
for _name in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CODEX_SANDBOX"):
    os.environ.pop(_name, None)
os.environ["CODEX_THREAD_ID"] = "tests-thread"
os.environ["CODEX_SESSION_ID"] = "tests-session"

# Claude-host opens deny metered backends and model overrides found in the
# environment, so the tests never inherit those switches either.
for _name in (
    "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "AWS_BEARER_TOKEN_BEDROCK",
    "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_SUBAGENT_MODEL", "ANTHROPIC_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL", "CLAUDE_CODE_EFFORT_LEVEL",
):
    os.environ.pop(_name, None)
for _name in [name for name in os.environ if name.startswith("CLAUDE_CODE_USE_")]:
    os.environ.pop(_name, None)


def trusted_hook_interpreter() -> Path | None:
    """A Python the rendered learning hooks may name (hook_config.interpreter_problem).

    CI's toolcache Python sits outside the trusted installation folders, so a system or
    Homebrew one is looked for; None when there is none.
    """

    from codex_agents.hook_config import interpreter_problem

    candidates = [sys.executable, "/opt/homebrew/bin/python3", "/usr/local/bin/python3",
                  "/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
                  "/usr/bin/python3"]
    for candidate in candidates:
        real = Path(os.path.realpath(candidate))
        if real.is_file() and interpreter_problem(real, Path("/nonexistent-project")) is None:
            return real
    return None


def settle(thread, seconds: float = 60.0) -> None:
    """Wait for a thread without blocking (the unit-layer worker refuses join/wait calls that would block: a short join
    failed on busy CI runners, CI run 4). Spins on is_alive until it ends or `seconds` pass; then joins an ended thread."""
    import time
    end = time.monotonic() + seconds
    while thread.is_alive() and time.monotonic() < end:
        pass
    if not thread.is_alive():
        thread.join()


def wait_set(event, seconds: float = 60.0) -> bool:
    """Whether `event` is set, waiting for it without blocking (see `settle`)."""
    import time
    end = time.monotonic() + seconds
    while not event.is_set() and time.monotonic() < end:
        pass
    return event.is_set()


def stop_state_hosts(state_root, seconds: float = 15.0) -> None:
    """Stop and wait for every collector and project host process started under `state_root` (by the test or by a CLI
    command it ran) before the test's temporary directory is removed: a host still writing there made the cleanup fail with
    'Directory not empty' (CI runs 4 and 6). SIGTERM first, SIGKILL after `seconds`. Used by every fixture whose CLI calls
    can start a host."""
    import re
    import signal
    import subprocess
    import time
    pattern = re.compile(r'(?:collector_host|project_host)\.py --state-root ' + re.escape(str(state_root)) + r'(?: |$)')

    def hosts():
        listing = subprocess.run(['ps', '-axo', 'pid=,command='], stdout=subprocess.PIPE, text=True, check=False).stdout
        return [int(line.split(None, 1)[0]) for line in listing.splitlines() if pattern.search(line)]

    for stage in (signal.SIGTERM, signal.SIGKILL):
        end = time.monotonic() + seconds
        found = hosts()
        while found and time.monotonic() < end:
            for pid in found:
                try:
                    os.kill(pid, stage)
                except ProcessLookupError:
                    pass
            time.sleep(0.05)
            found = hosts()
        if not found:
            return


def run_installed_takeover(state, project, start_collector):
    """The installer's `installed` step after a takeover run (0.8.101: the collector starts here, not in the run).

    The intent is read afresh as the CLI does, so it names the journal the run left behind."""
    from codex_agents.takeover_owner import OwnerOperations, run_owner_takeover
    from codex_agents.takeover_preflight import read_plan
    operations = OwnerOperations(
        state, ORCHESTRATION_ROOT / "cli.py", project,
        lambda: read_plan(state, project, runtime_locked=operations.descriptor is not None)["intent"])
    operations.start_collector = started = mock.Mock(wraps=start_collector)
    # 0.8.102 verify_collector proves the answering writer through the project's protected runtime copy; these
    # harnesses start the collector with the test-home launcher and install no such copy, so only that proof is replaced.
    operations.verify_collector = verify = mock.Mock(return_value=None)
    result = run_owner_takeover(operations, action="installed")
    # installed() proves the writer after the collector start and again as its retry-safe recheck (twice from
    # `authorized`); from `account_done` or later only the recheck runs (once).
    assert verify.call_count == (2 if started.called else 1), (verify.call_count, started.called)
    return result
