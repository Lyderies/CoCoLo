"""RS-E E2c: the collector's starter, its limits and budgets, the crash-loop park and the status lines.

Scenario tests run the real collector (`collector_host.py`, with its account services) and real project hosts
started from each project's protected runtime copy, on a short TMPDIR. The collector is launched through a small
launcher that only (a) points the account's home folder at a test folder (`host_commands.account_home`; a protected
copy must sit in the account's own ~/.codex, which tests may not touch) and lets that folder be trusted although it
sits under the temporary directory (`temp_roots`), (b) shortens the starter's named intervals, and (c) appends one line
per start step to a log file the test reads (and, for one test, holds a spawn until a file appears). The wire, the
ledger, the starter's decisions and the processes are the product's.

0.8.75 split by test class (decision 423/439 precedent, tests moved verbatim; S13h made each protected-copy install
compile and verify its runtime, so the module no longer fit one budget): this module keeps StarterBase, the shared
helpers and the first start tests (decision 492 moved the rest: test_project_start_more.py and
test_project_start_ledger.py; others in test_project_start_backoff.py, test_project_start_drain.py and
test_project_start_stranded.py).
"""
from __future__ import annotations

import atexit
import contextlib
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from tests.learning_support import generate_test_owner_key
from tests.support import ORCHESTRATION_ROOT, SHORT_TMP
from tests.test_host_commands import install_package

from codex_agents import host_commands, learning_store, project_start
from codex_agents.account_api import AccountRequest, decode_account_response, encode_account_request
from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST, CollectorClient
from codex_agents.collector_paths import CollectorPaths
from codex_agents.host_paths import PYTHON_ISOLATION_FLAGS
from codex_agents.hosts import CODEX_HOST_CLIENT
from codex_agents.learning_contracts import canonical_json
from codex_agents.learning_store import (
    LEARNING_ACTIVATION_PENDING_KEY, LEARNING_MOVED_KEY, LearningLedger, LearningState, authorize_collector_runtime,
)
from codex_agents.project_host_client import project_host_serving
from codex_agents.service_enrollment import (
    account_endpoint_path, enrollment_preamble, proof_directory, read_wake_capability,
)
from codex_agents.service_transport import exchange_frame

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_framework import requirements  # noqa: E402

SCENARIO = 'Real collector and project host processes over their sockets; only the home folder seam and named intervals are set.'

LAUNCHER = r'''
import json, os, runpy, sys, time
orchestration, home, state_root, options = sys.argv[1], sys.argv[2], sys.argv[3], json.loads(sys.argv[4])
sys.path.insert(0, orchestration)
from pathlib import Path
from codex_agents import host_commands, learning_store, project_start
host_commands.account_home = lambda: Path(home)
if options.get('trust_temp', True):
    host_commands.temp_roots = lambda: set()
for name, value in options['constants'].items():
    assert hasattr(project_start, name), name
    setattr(project_start, name, value)
for name, value in options['store'].items():
    assert hasattr(learning_store, name), name
    setattr(learning_store, name, value)
if options.get('clock'):
    # S13d: only the starter's policy clock is controlled. Enrollment, child
    # startup timeouts and real process/scheduler clocks are unchanged.
    project_start._now_ms = lambda: int(Path(options['clock']).read_text())
log = options['log']

def note(**fields):
    with open(log, 'a') as handle:
        handle.write(json.dumps({**fields, 't': time.monotonic()}) + '\n')

# D1718: what the collector (and so every project host it starts) sees as the owner state folder.
try:
    from codex_agents import child_launch  # an older runtime has none: nothing to record
    note(event='owner_state', root=str(child_launch.runner_sessions_root()), active=child_launch.runner_session_active())
except ImportError:
    pass

# Fault injection (review round 1, HIGH 2): the first `count` calls of a ledger step are refused, as a busy or
# failing ledger refuses them.
refusals = dict(options.get('fail') or {})
for method_name in list(refusals):
    real_method = getattr(learning_store.LearningLedger, method_name)
    def refused(self, *args, _real=real_method, _name=method_name, **kwargs):
        if refusals[_name] > 0:
            refusals[_name] -= 1
            note(event='refused', step=_name)
            raise learning_store.LedgerError('refused by the test')
        return _real(self, *args, **kwargs)
    setattr(learning_store.LearningLedger, method_name, refused)
# Review round 2 (HIGH 2/3): while the file `unserved` names exists, the starter sees no host serving (its hosts still
# run): a child that lives without serving, as a slow or stuck host does. Only the starter's view is changed.
if options.get('unserved'):
    import types
    from codex_agents import project_host_client
    view = types.ModuleType('project_host_client_view')
    view.__dict__.update(project_host_client.__dict__)
    def unserved_serving(*args, _real=project_host_client.project_host_serving, **kwargs):
        return False if os.path.exists(options['unserved']) else _real(*args, **kwargs)
    view.project_host_serving = unserved_serving
    project_start.project_host_client = view
claim_due = learning_store.LearningLedger.claim_due_starts
def timed_claim(self, **kwargs):
    began = time.perf_counter()
    claimed = None
    try:
        claimed = claim_due(self, **kwargs)
        return claimed
    finally:
        note(event='claim', seconds=time.perf_counter() - began, now_ms=kwargs['now_ms'],
             claimed=None if claimed is None else len(claimed))
learning_store.LearningLedger.claim_due_starts = timed_claim

attempt = project_start.ProjectStarter._attempt
def logged_attempt(self, item):
    note(event='begin', project=item.project_id, copy=item.copy)
    try:
        return attempt(self, item)
    finally:
        note(event='end', project=item.project_id)
project_start.ProjectStarter._attempt = logged_attempt
spawn = project_start.ProjectStarter._spawn
def logged_spawn(self, item, entry):
    note(event='spawning', project=item.project_id)
    if options.get('block'):
        while not os.path.exists(options['block']):
            time.sleep(0.01)
    return spawn(self, item, entry)
project_start.ProjectStarter._spawn = logged_spawn
posix_spawn = os.posix_spawn
def logged_posix_spawn(path, argv, env, **kwargs):
    pid = posix_spawn(path, argv, env, **kwargs)
    if any(str(part).endswith('project_host.py') for part in argv):
        note(event='spawned', pid=pid, argv=[str(part) for part in argv], env=dict(env))
    return pid
os.posix_spawn = logged_posix_spawn
sys.argv = [orchestration + '/collector_host.py', '--state-root', state_root]
runpy.run_path(orchestration + '/collector_host.py', run_name='__main__')
'''


def wait_for(test, predicate, seconds=20.0, message='condition never held'):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    test.fail(message() if callable(message) else message)


_PYCACHE = []


def shared_pycache():
    """S13G-1: one bytecode cache per test process, compiled once. It was compiled again by each of the module's
    15 classes (0.5 s alone, several seconds under full-run load, ~15 times per full run)."""
    if not _PYCACHE:
        path = tempfile.mkdtemp(prefix='start-pyc-', dir=SHORT_TMP)
        atexit.register(shutil.rmtree, path, ignore_errors=True)
        # S13C-1: the runtime is compiled into the cache before any test's clock starts, so the
        # first collector does not compile inside a measured window.
        subprocess.run([sys.executable, '-I', '-X', 'pycache_prefix=' + path, '-m', 'compileall', '-q',
                        str(ORCHESTRATION_ROOT)], stdout=subprocess.DEVNULL, check=True)
        _PYCACHE.append(path)
    return _PYCACHE[0]


class StarterBase(unittest.TestCase):
    CONSTANTS = {'STARTER_CHECK_SECONDS': 0.1, 'START_RECHECK_SECONDS': 0.5}
    STORE = {}
    pycache = None  # the process's shared bytecode cache for its test-only interpreters (S13C-1, S13G-1)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pycache = shared_pycache()

    @classmethod
    def python_flags(cls, *flags):
        """`flags` (isolation) and the class's shared bytecode cache instead of `-B`."""
        return [*flags, '-X', 'pycache_prefix=' + cls.pycache]

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=SHORT_TMP)
        self.addCleanup(temporary.cleanup)
        self.base = Path(os.path.realpath(temporary.name))
        self.home = self.base / 'home'
        self.home.mkdir(mode=0o700)
        # D1718: the collector and the project hosts it starts judge every process they start by the owner state folder
        # (child_launch's spawn guard), which they read from their own environment; a CI runner has none. The collector
        # gets this private home with an empty prepared state (the product check itself is unchanged).
        state_folder = self.home
        for folder in ('.local', 'state', 'codex-agents'):
            state_folder = state_folder / folder
            state_folder.mkdir(mode=0o700)
        self.state = LearningState(self.base / 's')
        authorize_collector_runtime(self.state, ORCHESTRATION_ROOT / 'cli.py')
        _, public = generate_test_owner_key(self.base)
        self.state.install_owner_public_key(public)
        self.paths = CollectorPaths(self.state.root)
        self.projects = {}
        self.collector = None
        self.log = self.base / 'starts.log'
        self.held = []
        self.addCleanup(self.stop_all)

    @contextlib.contextmanager
    def located(self):
        with mock.patch.object(host_commands, 'account_home', lambda: self.home), \
                mock.patch.object(host_commands, 'temp_roots', lambda: set()):
            yield

    def add(self, name, *, record=True):
        """A registered project with an installed package and, by default, setup's launch record (collector down)."""
        root = install_package(self.base / name).resolve()
        (root / '.git').mkdir()
        ledger = LearningLedger(self.state)
        try:
            project_id = ledger.register_project(root)
            copy = self.install_copy(root)
            if record:
                ledger.record_launch(project_id, str(copy), copy.name)
        finally:
            ledger.close()
        self.projects[name] = (root, project_id, copy)
        return root, project_id, copy

    def install_copy(self, root):
        with self.located():
            copy, _ = host_commands.install_runtime_copy(root, {'HOME': str(self.home)})
        return copy

    def offline(self):
        return contextlib.closing(LearningLedger(self.state))

    def break_store(self, name):
        """The project's own store is not a database: its host ends at once with a fixed reason."""
        folder = self.state.root / 'projects' / self.projects[name][1]
        for level in (folder.parent, folder):
            level.mkdir(mode=0o700, exist_ok=True)
        (folder / 'history.sqlite3').write_bytes(b'not a database' * 64)
        (folder / 'history.sqlite3').chmod(0o600)

    def mend_store(self, name):
        (self.state.root / 'projects' / self.projects[name][1] / 'history.sqlite3').unlink()

    def launch(self, constants=None, store=None, env=None, block=None, fail=None, trust_temp=True,
               orchestration=ORCHESTRATION_ROOT, unserved=None, clock=None):
        options = {'constants': {**self.CONSTANTS, **(constants or {})}, 'store': {**self.STORE, **(store or {})},
                   'log': str(self.log), 'block': block, 'fail': fail, 'trust_temp': trust_temp,
                   'unserved': unserved, 'clock': clock}
        self.options = options
        errors = open(self.base / 'collector.err', 'ab')
        self.addCleanup(errors.close)
        self.collector = subprocess.Popen(
            [sys.executable, *self.python_flags('-I'), '-c', LAUNCHER, str(orchestration), str(self.home), str(self.state.root),
             json.dumps(options)],
            env={'PATH': os.defpath, 'TMPDIR': SHORT_TMP, 'HOME': str(self.home),
                 'XDG_STATE_HOME': str(self.home / '.local' / 'state'), **(env or {})},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors, start_new_session=True)
        end = time.monotonic() + 30
        while True:
            try:
                if orchestration != ORCHESTRATION_ROOT:  # another runtime's collector: this client may refuse it
                    reply = json.loads(exchange_frame(self.state.socket, canonical_json({'protocol': 1, 'op': 'health'}),
                                                      timeout=2.0, request_limit=4096, response_limit=16_384))
                    if reply.get('ok') is True:
                        return reply
                    raise RuntimeError('not ready')
                return CollectorClient(self.state.socket, timeout=2).health()
            except Exception:
                if self.collector.poll() is not None or time.monotonic() > end:
                    self.fail('collector did not start: ' + (self.base / 'collector.err').read_text()[-3000:])
                time.sleep(0.05)

    def constant(self, name):
        """A starter constant as the running collector has it."""
        return self.options['constants'].get(name, getattr(project_start, name))

    def stop_collector(self):
        if self.collector is not None and self.collector.poll() is None:
            self.collector.terminate()
            self.collector.wait(30)
        self.collector = None

    def host_pids(self, name=None):
        """This test's project hosts (its own state root is in their arguments), or one project's."""
        pattern = 'project_host.py --state-root ' + str(self.state.root) + ' '
        if name is not None:
            pattern += '--project-root ' + str(self.root(name)) + '$'
        listed = subprocess.run(['pgrep', '-f', pattern], stdout=subprocess.PIPE, text=True, check=False)
        return sorted(int(value) for value in listed.stdout.split())

    def stop_hosts(self):
        for pid in self.host_pids():
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGTERM)
        end = time.monotonic() + 20
        while self.host_pids() and time.monotonic() < end:
            time.sleep(0.05)
        for pid in self.host_pids():
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)

    def stop_all(self):
        for process in self.held:
            with contextlib.suppress(Exception):
                process.kill()
                process.wait(5)
        self.stop_hosts()
        self.stop_collector()
        self.stop_hosts()
        end = time.monotonic() + 20  # run 8 R8-3: a still-exiting host must not write while the temp folder is removed
        while self.host_pids() and time.monotonic() < end:
            time.sleep(0.05)
        left = self.host_pids()
        if left:
            raise AssertionError('project hosts still running after 20 s: %s' % left)
        # run 9 R8-3: a spawned start child (or its process group) outside the host pattern can still write under the
        # temp folder while it is removed: stop every recorded group and wait until each is gone.
        spawned = sorted({int(row['pid']) for row in self.events('spawned') if row.get('pid')})
        for pid in spawned:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(pid, signal.SIGKILL)
        end = time.monotonic() + 20
        while any(group_alive(pid) for pid in spawned) and time.monotonic() < end:
            time.sleep(0.05)
        alive = [pid for pid in spawned if group_alive(pid)]
        if alive:
            raise AssertionError('spawned start groups still alive after 20 s: %s' % alive)

    def root(self, name):
        return self.projects[name][0]

    def serving(self, name):
        return project_host_serving(self.state.root, self.root(name))

    def starts(self, name):
        connection = sqlite3.connect(self.state.database.as_uri() + '?mode=ro', uri=True, timeout=5)
        try:
            connection.row_factory = sqlite3.Row
            found = connection.execute('SELECT * FROM project_starts WHERE project_id=?',
                                       (self.projects[name][1],)).fetchone()
            return None if found is None else dict(found)
        finally:
            connection.close()

    def wake(self, name):
        connection = sqlite3.connect(self.state.database.as_uri() + '?mode=ro', uri=True, timeout=5)
        try:
            connection.row_factory = sqlite3.Row
            found = connection.execute('SELECT w.*,p.launch_digest FROM projects p LEFT JOIN project_wake w '
                                       'ON w.project_id=p.project_id WHERE p.project_id=?',
                                       (self.projects[name][1],)).fetchone()
            return None if found is None else dict(found)
        finally:
            connection.close()

    def migration_keys(self, name):
        connection = sqlite3.connect(self.state.database.as_uri() + '?mode=ro', uri=True, timeout=5)
        try:
            project_id = self.projects[name][1]
            return {row[0] for row in connection.execute(
                'SELECT feature_key FROM additive_migrations WHERE feature_key IN (?,?)',
                (LEARNING_MOVED_KEY + project_id, LEARNING_ACTIVATION_PENDING_KEY + project_id))}
        finally:
            connection.close()

    def status(self, name):
        return CollectorClient(self.state.socket, timeout=5).start_status(self.root(name))

    def events(self, kind=None, name=None):
        if not self.log.exists():
            return []
        rows = [json.loads(line) for line in self.log.read_text().splitlines() if line.strip()]
        project = None if name is None else self.projects[name][1]
        return [row for row in rows if (kind is None or row['event'] == kind)
                and (project is None or row.get('project') == project)]

    def name_of(self, project_id):
        return next(name for name, value in self.projects.items() if value[1] == project_id)

    def cli(self, command, name):
        env = {k: v for k, v in os.environ.items()
               if not any(s in k.upper() for s in ('API_KEY', 'ACCESS_TOKEN', 'SECRET'))}
        for variable in ('CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'CLAUDECODE', 'CLAUDE_CODE_SESSION_ID'):
            env.pop(variable, None)
        env.update(CODEX_THREAD_ID='e2c-primary', TMPDIR=SHORT_TMP)
        done = subprocess.run([sys.executable, *self.python_flags('-I', '-S'), str(ORCHESTRATION_ROOT / 'cli.py'), command,
                               '--state-root', str(self.state.root), '--project-root', str(self.root(name))],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=90, check=False)
        return done.returncode, json.loads(done.stdout or b'{}')

    def publish(self, name, payload):
        """One wake publication over the account host with the project's own wake key (as its service sends it)."""
        root, project_id, _copy = self.projects[name]
        request = AccountRequest(1, 'account.publish_wake', 'w-' + os.urandom(8).hex(), project_id,
                                 COLLECTOR_RUNTIME_DIGEST, payload)
        frame = encode_account_request(request)
        endpoint = account_endpoint_path(self.paths)
        line = enrollment_preamble(read_wake_capability(self.paths, root), 'project', CODEX_HOST_CLIENT, 1, frame,
                                   proof_directory(endpoint), subject=str(root))
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(10)
            client.connect(str(endpoint))
            client.sendall(line + b'\n' + frame + b'\n')
            received = bytearray()
            while b'\n' not in received:
                chunk = client.recv(65_536)
                if not chunk:
                    break
                received.extend(chunk)
        return decode_account_response(bytes(received).split(b'\n', 1)[0], request)

    def now_ms(self):
        return time.time_ns() // 1_000_000

    # S13G-3: a policy clock the test drives (the launcher's `clock` option: only the starter's own clock moves).
    def start_clock(self):
        self.clock_path = self.base / 'starter-clock'
        self.advance(self.now_ms())
        return str(self.clock_path)

    def advance(self, now):
        staged = self.clock_path.with_suffix('.new')
        staged.write_text(str(now))
        staged.replace(self.clock_path)  # child threads never read a partial clock

    def clock_ms(self):
        return int(self.clock_path.read_text())

    def sync_clock_to_due(self, name):
        """The collector marks a stopped project due on its own real clock once it is up; the policy clock moves there."""
        due = wait_for(self, lambda: (self.wake(name) or {}).get('due_at_ms'), 30, f'{name} was never marked due')
        self.advance(max(self.clock_ms(), due))

    def command(self, name):
        return f'run learning-start-project-service --project-root {self.root(name)}'


def bulk_projects(ledger, template_id, count, *, due_ms, prefix, copy_for=None):
    """`count` active projects (as registration writes them) with wake rows due at `due_ms` (None: settled), with
    the launch record `copy_for(root)` returns ((copy, digest), or None for no record)."""
    connection = ledger._connection
    template = dict(connection.execute('SELECT * FROM projects WHERE project_id=?', (template_id,)).fetchone())
    columns = list(template)
    rows, wakes = [], []
    for index in range(count):
        project_id = 'prj_' + f'{prefix}{index:0{32 - len(prefix)}d}'
        root = f'/var/empty/{prefix}/{index}'
        record = None if copy_for is None else copy_for(root)
        row = {**template, 'project_id': project_id, 'canonical_root': root,
               'launch_copy': None if record is None else record[0],
               'launch_digest': None if record is None else record[1]}
        for column in columns:
            if column.endswith('_digest') and column != 'launch_digest' and type(row[column]) is str:
                row[column] = row[column][:-12] + f'{index:012x}'
        rows.append(tuple(row[column] for column in columns))
        wakes.append((project_id, due_ms, 1))
    with ledger._lock:
        connection.execute('BEGIN IMMEDIATE')
        connection.executemany(f'INSERT INTO projects({",".join(columns)}) VALUES({",".join("?" * len(columns))})',
                               rows)
        connection.executemany('INSERT INTO project_wake(project_id,allocated_epoch,refused,due_at_ms,'
                               'updated_at_ms) VALUES(?,0,0,?,?)', wakes)
        connection.commit()


def overlaps(events):
    """The most starts in flight at once, overall and for any one project, from begin/end lines."""
    running, most, per_project = {}, 0, 0
    for row in sorted(events, key=lambda row: (row['t'], row['event'] == 'begin')):
        if row['event'] == 'begin':
            running[row['project']] = running.get(row['project'], 0) + 1
            per_project = max(per_project, running[row['project']])
            most = max(most, sum(running.values()))
        elif row['event'] == 'end':
            running[row['project']] -= 1
    return most, per_project


class StartTests(StarterBase):
    @requirements('E2c-1', why_not_scenario=SCENARIO)
    def test_d1718_the_collector_judges_its_children_by_the_tests_own_prepared_owner_state(self):
        # The collector starts project hosts, and its spawn guard judges every start by the owner state folder it reads
        # from its own environment. It must be this test's private prepared one, never the account's (absent on a runner).
        self.launch()
        seen = self.events('owner_state')
        self.assertEqual(1, len(seen), seen)
        self.assertEqual(str(self.home / '.local' / 'state' / 'codex-agents' / 'runner-sessions'), seen[0]['root'])
        self.assertIsNone(seen[0]['active'])

    @requirements('E2c-1', 'S13C-2', why_not_scenario=SCENARIO)
    def test_E2c_1_a_stopped_project_with_due_holds_starts_without_any_client(self):
        self.add('never')  # never ran: unknown, so due at collector start
        self.add('stopped')
        self.add('idle')
        past = self.now_ms() - 60_000
        with self.offline() as ledger:
            for name, due in (('stopped', past), ('idle', None)):
                project_id = self.projects[name][1]
                ledger.publish_wake(project_id, epoch=None, seq=1, state='pending', next_due_at_ms=None)
                ledger.publish_wake(project_id, epoch=1, seq=2, state='clean_stop', next_due_at_ms=due)
        self.launch()
        ready = time.monotonic()
        # Review round 1 (MED 2): within one interval. Each due project's start begins within STARTER_CHECK_SECONDS
        # of the collector being ready (one tick of slack) and serves within its start's own deadline.
        check = self.constant('STARTER_CHECK_SECONDS')
        deadline = ready + check + min(self.constant('STARTER_TICK_SECONDS'), check) + 1.0
        for name in ('never', 'stopped'):
            begun = wait_for(self, lambda: self.events('begin', name), max(0.0, deadline - time.monotonic()),
                             f'{name}: no start began within one interval')
            self.assertLessEqual(begun[0]['t'], deadline)
        # Review round 2 (decision 243, MED 2), decision 412: serving within one PRODUCTION interval
        # (project_start.STARTER_CHECK_SECONDS as the module defines it) of the collector being ready. The 0.1 s
        # interval above is a compression for the begin check and is below any real process start.
        serve_by = ready + project_start.STARTER_CHECK_SECONDS
        served = None
        while served is None and time.monotonic() <= serve_by:
            if self.serving('never') and self.serving('stopped'):
                served = time.monotonic()  # both checks answered serving by this time
            else:
                time.sleep(0.05)
        self.assertIsNotNone(served, 'the due projects were not serving within one interval')
        self.assertLessEqual(served, serve_by)
        time.sleep(0.6)
        self.assertFalse(self.serving('idle'))
        self.assertEqual([], self.events('begin', 'idle'))
        self.assertLessEqual(project_start.STARTER_CHECK_SECONDS, learning_store.WORKER_RESULT_SWEEP_SECONDS)
        self.assertTrue(self.status('stopped').startswith('recovery: started '), self.status('stopped'))

    @requirements('S13H-2', 'E2c-5', why_not_scenario=SCENARIO)
    def test_E2c_5_the_child_is_the_copy_s_entry_with_isolation_flags_and_a_bare_environment(self):
        root, _project_id, copy = self.add('alpha')
        self.launch(env={'PLANTED_E2C': 'must-not-leak', 'HOME': str(self.home)})
        wait_for(self, lambda: self.serving('alpha'), 30, 'alpha never served')
        spawned = self.events('spawned')
        self.assertEqual(1, len(spawned), spawned)
        entry = copy / '.codex' / 'orchestration' / 'project_host.py'
        self.assertEqual([sys.executable, *PYTHON_ISOLATION_FLAGS, str(entry), '--state-root', str(self.state.root),
                          '--project-root', str(root)], spawned[0]['argv'])
        self.assertEqual({'PATH': os.defpath, 'xcrun_nocache': '1'}, spawned[0]['env'])
        shown = subprocess.run(['ps', '-ww', '-o', 'command=', '-p', str(spawned[0]['pid'])],
                               stdout=subprocess.PIPE, text=True, check=False).stdout
        self.assertIn(str(entry), shown)


    @requirements('E2c-2', why_not_scenario=SCENARIO)
    def test_E2c_2_a_start_blocked_in_its_spawn_holds_no_ledger_lock(self):
        self.add('alpha')
        go = self.base / 'go'
        self.launch(block=str(go))
        wait_for(self, lambda: self.events('spawning', 'alpha'), 20, 'the start never reached its spawn')
        client = CollectorClient(self.state.socket, timeout=2)
        began = time.monotonic()
        client.health()
        other = self.base / 'other'
        (other / '.git').mkdir(parents=True)
        self.assertRegex(client.register(other), r'^prj_[0-9a-f]{32}$')  # a ledger write while the start waits
        self.assertLess(time.monotonic() - began, 2.0)
        self.assertIsNotNone(self.starts('alpha')['attempt'])  # still outstanding, read beside it
        go.touch()
        wait_for(self, lambda: self.serving('alpha'), 30, 'the unblocked start never served')











def update_ledger(test, sql, parameters):
    """A direct write to the account ledger beside the running collector (test setup only)."""
    connection = sqlite3.connect(str(test.state.database), timeout=10)
    try:
        with connection:
            connection.execute(sql, parameters)
    finally:
        connection.close()




def group_alive(pid):
    try:
        os.killpg(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return False  # not this user's: the child (this user's) is gone and its pid was reused
    return True




if __name__ == '__main__':
    unittest.main()
