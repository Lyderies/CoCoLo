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
helpers and the start, status, stop, ledger, trust-boundary and released-ledger tests; the rest are in
test_project_start_backoff.py, test_project_start_drain.py and test_project_start_stranded.py.
"""
from __future__ import annotations

import atexit
import contextlib
from dataclasses import asdict
import hashlib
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

from tests import test_learning_store as store_tests
from tests import test_upgrade_handover as upgrade_tests
from tests.learning_support import generate_test_owner_key
from tests.support import ORCHESTRATION_ROOT, SHORT_TMP
from tests.test_host_commands import install_package

from codex_agents import host_commands, learning_store, project_start
from codex_agents.account_api import AccountRequest, decode_account_response, encode_account_request
from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST, CollectorClient
from codex_agents.collector_paths import CollectorPaths
from codex_agents.control_api import ControlScope
from codex_agents.host_paths import PYTHON_ISOLATION_FLAGS
from codex_agents.hosts import CODEX_HOST_CLIENT
from codex_agents.learning_contracts import canonical_json, keyed_digest
from codex_agents.learning_store import (
    LEARNING_ACTIVATION_PENDING_KEY, LEARNING_MOVED_KEY, LearningLedger, LearningState, authorize_collector_runtime,
)
from codex_agents.project_host_client import SERVICE_START_REASONS, project_host_serving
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
        self.home.mkdir()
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
             json.dumps(options)], env={'PATH': os.defpath, 'TMPDIR': SHORT_TMP, **(env or {})},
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
    @requirements('E2c-1', 'S13C-1', 'S13C-2', 'S13C-3', why_not_scenario=SCENARIO)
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
    def test_E2c_2_limits_and_round_robin_with_two_projects_ending_at_once(self):
        for name in ('alpha', 'bravo', 'charlie'):
            self.add(name)
        self.break_store('bravo')
        self.break_store('charlie')
        self.launch(constants={'START_BACKOFF_FIRST_SECONDS': 0.4, 'START_BACKOFF_MAX_SECONDS': 0.8})
        wait_for(self, lambda: self.serving('alpha'), 30, 'alpha never served')
        wait_for(self, lambda: min(len(self.events('begin', 'bravo')), len(self.events('begin', 'charlie'))) >= 4,
                 40, 'the broken projects were not retried')
        events = self.events()
        most, per_project = overlaps([row for row in events if row['event'] in ('begin', 'end')])
        self.assertLessEqual(most, 2)
        self.assertEqual(1, per_project)
        begins = [self.name_of(row['project']) for row in events if row['event'] == 'begin']
        self.assertEqual({'alpha', 'bravo', 'charlie'}, set(begins[:3]))
        counts = {'bravo': 0, 'charlie': 0}
        for name in begins[3:]:
            if name in counts:
                counts[name] += 1
                self.assertLessEqual(abs(counts['bravo'] - counts['charlie']), 1, begins)
        self.assertEqual(1, len(self.events('begin', 'alpha')))  # served: never started again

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

    @requirements('E2c-6', why_not_scenario=SCENARIO)
    def test_E2c_6_a_changed_or_missing_install_starts_nothing(self):
        _root, _id, copy = self.add('copy_changed')
        target = copy / '.codex' / 'orchestration' / 'codex_agents' / '__init__.py'
        os.chmod(target, 0o600)
        target.write_bytes(target.read_bytes() + b'\n# changed\n')
        root, _id, _copy = self.add('project_changed')
        installed = root / '.codex' / 'orchestration' / 'codex_agents' / '__init__.py'
        installed.write_bytes(installed.read_bytes() + b'\n# changed\n')
        _root, _id, copy = self.add('missing')
        for folder, _dirs, _files in os.walk(copy):
            os.chmod(folder, 0o700)
        shutil.rmtree(copy)
        self.launch()
        for name in ('copy_changed', 'project_changed', 'missing'):
            wait_for(self, lambda: self.status(name) == 'recovery pending: install changed', 20,
                     f'{name}: {self.status(name)}')
        self.assertEqual([], self.events('spawned'))
        self.assertEqual([], self.host_pids())

    @requirements('E2c-7', why_not_scenario=SCENARIO)
    def test_E2c_7_another_version_s_live_host_is_not_replaced(self):
        root, project_id, _copy = self.add('alpha')
        directory = self.state.root / 'rt-other'
        directory.mkdir(mode=0o700)
        lock = os.open(directory / 'host.lock', os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, lock)
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX)
        for endpoint in ('dispatch.sock', 'result.sock'):  # the other host's live sockets
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.addCleanup(listener.close)
            listener.bind(str(directory / endpoint))
            (directory / endpoint).chmod(0o600)
            listener.listen(1)
        hint =self.state.root / 'client-runtimes' / (keyed_digest(self.paths.digest_key(), str(root)) + '.json')
        hint.parent.mkdir(mode=0o700, exist_ok=True)
        scope = ControlScope(project_id=project_id, primary_session_id='other-session', runtime_digest='f' * 64,
                             supervisor_instance_id='other-supervisor', supervisor_generation=1)
        hint.write_bytes(canonical_json({'schema_version': 2,
            'project_root_digest': keyed_digest(self.paths.digest_key(), str(root)), 'scope': asdict(scope),
            'account_endpoint': str(directory / 'account.sock'), 'dispatch_endpoint': str(directory / 'dispatch.sock'),
            'result_endpoint': str(directory / 'result.sock')}))
        hint.chmod(0o600)
        started = self.launch()['started_at_ms']
        # S5 final fix: the launch record names this project's protected copy, whose install binding
        # names its clone (this fixture's `install_copy` binds the project itself as the clone). So the
        # B4m command is the local one, not the "record unavailable" guidance (B4t D2.8 RS-5 line).
        expected = ('recovery: needs update hand-over: Another CoCoLo version (number unavailable) holds the '
                    'project service. In a plain terminal, run:\n'
                    f'cd {root} && ./setup.sh {root}\n'
                    'Then choose Configure, then "Update the install and walk through every step".')
        wait_for(self, lambda: self.status('alpha') == expected, 20, lambda: f'status: {self.status("alpha")}')
        time.sleep(0.75)  # rechecked, still not replaced
        self.assertEqual([], self.events('spawned'))
        self.assertIsNone(self.collector.poll())
        self.assertEqual(started, CollectorClient(self.state.socket, timeout=2).health()['started_at_ms'])
        self.assertTrue(hint.exists())

    @requirements('E2c-8', why_not_scenario=SCENARIO)
    def test_E2c_8_pre_start_steps(self):
        self.add('empty')
        self.add('pending')
        self.add('broken')
        with self.offline() as ledger:
            ledger._connection.execute('INSERT INTO additive_migrations VALUES(?)',
                                       (LEARNING_ACTIVATION_PENDING_KEY + self.projects['pending'][1],))
        self.break_store('broken')
        self.assertEqual(set(), self.migration_keys('empty'))
        self.launch(constants={'START_BACKOFF_FIRST_SECONDS': 60.0})
        wait_for(self, lambda: self.serving('empty'), 30, 'the empty project never served')
        self.assertIn(LEARNING_MOVED_KEY + self.projects['empty'][1], self.migration_keys('empty'))
        expected = 'recovery pending: learning migration: ' + self.command('pending')
        wait_for(self, lambda: self.status('pending') == expected, 20, f'status: {self.status("pending")}')
        self.assertEqual([], self.events('spawned', 'pending'))
        line = wait_for(self, lambda: (self.status('broken') or '').startswith('recovery: backing off ')
                        and self.status('broken'), 20, f'status: {self.status("broken")}')
        reason = self.starts('broken')['reason']
        self.assertIn(reason, SERVICE_START_REASONS)
        self.assertIn(reason, line)


class StatusTests(StarterBase):
    @requirements('E2c-9', why_not_scenario=SCENARIO)
    def test_E2c_9_status_is_the_owner_s_and_learning_status_shows_it(self):
        self.add('broken')
        self.break_store('broken')
        self.launch(constants={'START_BACKOFF_FIRST_SECONDS': 60.0})
        wait_for(self, lambda: (self.status('broken') or '').startswith('recovery: backing off (1 failed: '), 20,
                 f'status: {self.status("broken")}')
        unknown = self.base / 'unknown'
        unknown.mkdir()

        def unsigned(root):
            return exchange_frame(self.state.socket, canonical_json({'protocol': 1, 'op': 'start_status',
                                                                     'project_root': str(root)}),
                                  timeout=2.0, request_limit=65_536, response_limit=16_384)
        replies = {unsigned(self.root('broken')), unsigned(unknown)}
        self.assertEqual(1, len(replies), replies)
        self.assertFalse(json.loads(replies.pop())['ok'])
        code, report = self.cli('learning-status', 'broken')
        self.assertEqual(self.status('broken'), report['recovery'])
        self.assertNotIn('orc_', report['recovery'])  # a plain line, no hold or result content


class StopTests(StarterBase):
    @requirements('E2c-11', why_not_scenario=SCENARIO)
    def test_E2c_11_a_stop_with_the_collector_s_intake_closed_is_not_delayed(self):
        self.add('alpha')
        self.launch()
        wait_for(self, lambda: self.serving('alpha'), 30, 'alpha never served')
        pids = self.host_pids()
        self.assertEqual(1, len(pids))
        self.stop_collector()
        began = time.monotonic()
        os.kill(pids[0], signal.SIGTERM)
        wait_for(self, lambda: not self.host_pids(), 10, 'the host did not stop')
        self.assertLess(time.monotonic() - began, 2.0 + 3.0)


class LedgerStartTests(unittest.TestCase):
    """The claim, backoff and park rules on a real ledger with the product's constants (E2c-2, E2c-4)."""

    def setUp(self):
        self.fixture = store_tests.LearningStoreTests(methodName='runTest')
        with mock.patch.object(store_tests, 'TEMP_ROOT', SHORT_TMP):
            self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.ledger = self.fixture.ledger
        self.project = self.fixture.project_a_id
        self.ledger.record_launch(self.project, self.copy('a' * 64), 'a' * 64)
        self.ledger.mark_wakes_due([(self.project, str(self.fixture.project_a), None, None)], now_ms=1_000)

    def copy(self, digest):
        return str(Path('/var/empty/owner/.codex/agent-orchestration')
                   / host_commands.project_digest(Path(self.fixture.project_a).resolve()) / digest)

    def fail_once(self, now_ms):
        claims = self.ledger.claim_due_starts(now_ms=now_ms, limit=64)
        self.assertEqual([self.project], [item.project_id for item in claims])
        return self.ledger.finish_start(self.project, claims[0].attempt, outcome='failed',
                                        reason='history_unavailable', now_ms=now_ms, **project_start.start_policy())

    @requirements('E2c-4', why_not_scenario='The ledger rule with the product constants and a controlled clock.')
    def test_E2c_4_backoff_doubles_to_its_cap_and_parks_once_the_streak_is_an_hour_old(self):
        now, waits = 1_000, []
        while True:
            row = self.fail_once(now)
            if row['parked_reason'] is not None:
                break
            waits.append(row['next_start_at_ms'] - now)
            self.assertEqual([], self.ledger.claim_due_starts(now_ms=row['next_start_at_ms'] - 1, limit=64))
            now = row['next_start_at_ms']
        self.assertEqual([30_000, 60_000, 120_000, 240_000, 480_000, 900_000], waits[:6])
        self.assertTrue(all(wait == 900_000 for wait in waits[6:]))
        self.assertGreaterEqual(now - 1_000, 3_600_000)
        self.assertLess(now - 1_000 - waits[-1], 3_600_000)  # the failure before it was inside the hour
        self.assertEqual('history_unavailable', row['parked_reason'])
        later = now + 10 * 3_600_000
        self.assertEqual([], self.ledger.claim_due_starts(now_ms=later, limit=64))
        # A publish (the project reporting again) does not unpark it or reset its failures.
        first = self.ledger.publish_wake(self.project, epoch=None, seq=1, state='pending', next_due_at_ms=None)
        self.ledger.publish_wake(self.project, epoch=first['epoch'], seq=2, state='exact', next_due_at_ms=5)
        self.assertEqual([], self.ledger.claim_due_starts(now_ms=later, limit=64))
        # A new launch digest (setup ran again) unparks it with a fresh streak.
        self.ledger.record_launch(self.project, self.copy('b' * 64), 'b' * 64)
        claims = self.ledger.claim_due_starts(now_ms=later, limit=64)
        self.assertEqual([self.project], [item.project_id for item in claims])
        row = self.ledger.finish_start(self.project, claims[0].attempt, outcome='failed', reason='history_unavailable',
                                       now_ms=later, **project_start.start_policy())
        self.assertEqual((1, later + 30_000, None), (row['failures'], row['next_start_at_ms'], row['parked_reason']))

    @requirements('E2c-4', why_not_scenario='The ledger rule with the product constants and a controlled clock.')
    def test_E2c_4_the_owner_unpark_and_a_lasting_start_end_the_streak(self):
        now, row = 1_000, {'parked_reason': None}
        while row['parked_reason'] is None:
            row = self.fail_once(now)
            now = row['next_start_at_ms'] or now
        self.ledger.unpark_start(self.project, now_ms=now)
        row = self.fail_once(now)
        self.assertEqual((1, None), (row['failures'], row['parked_reason']))
        claims = self.ledger.claim_due_starts(now_ms=row['next_start_at_ms'], limit=64)
        self.ledger.finish_start(self.project, claims[0].attempt, outcome='started', reason=None,
                                 now_ms=row['next_start_at_ms'], **project_start.start_policy())
        row = self.ledger.start_probation(self.project, survived=True, now_ms=row['next_start_at_ms'] + 60_000,
                                          **project_start.start_policy())
        self.assertEqual((0, None), (row['failures'], row['streak_first_ms']))

    @requirements('E2c-2', why_not_scenario='The claim rule on a real ledger.')
    def test_E2c_2_a_claim_is_one_per_project_until_it_ends(self):
        claims = self.ledger.claim_due_starts(now_ms=2_000, limit=64)
        self.assertEqual(1, len(claims))
        self.assertRegex(claims[0].attempt, r'^[0-9a-f]{32}$')
        self.assertEqual([], self.ledger.claim_due_starts(now_ms=3_000, limit=64))  # outstanding
        self.ledger.finish_start(self.project, 'f' * 32, outcome='started', reason=None, now_ms=3_000,
                                 **project_start.start_policy())  # another attempt's end changes nothing
        self.assertEqual([], self.ledger.claim_due_starts(now_ms=3_000, limit=64))


def update_ledger(test, sql, parameters):
    """A direct write to the account ledger beside the running collector (test setup only)."""
    connection = sqlite3.connect(str(test.state.database), timeout=10)
    try:
        with connection:
            connection.execute(sql, parameters)
    finally:
        connection.close()


class TrustBoundaryTests(StarterBase):
    @requirements('E2c-6', why_not_scenario=SCENARIO)
    def test_E2c_6_location_refusals_hold_in_the_product_path(self):
        """Review round 1, MED 2: the fixture trusts its temporary home; without that, the product refuses it."""
        root, _project_id, copy = self.add('alpha')
        self.launch(trust_temp=False)  # only the account home is set: temporary directories stay untrusted
        wait_for(self, lambda: self.status('alpha') == 'recovery pending: install changed', 20,
                 lambda: f'status: {self.status("alpha")}')
        self.assertEqual([], self.events('spawned'))
        self.assertEqual([], self.host_pids())
        with mock.patch.object(host_commands, 'account_home', lambda: self.home):
            self.assertIsNotNone(host_commands.launch_target_problem(copy, root, {}))
            inside = root / '.codex-copy' / copy.name  # a copy inside the project itself
            self.assertIsNotNone(host_commands.launch_target_problem(inside, root, {}))


def group_alive(pid):
    try:
        os.killpg(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return False  # not this user's: the child (this user's) is gone and its pid was reused
    return True


class ReleasedLedgerUpgradeTests(upgrade_tests.Fixture, unittest.TestCase):
    """Review round 2 (decision 243, new HIGH): a ledger the released 0.8.59 runtime created (real processes: a git
    archive of its release commit registers a project and runs its own collector, as tests/test_upgrade_handover.py
    does) opens and works under this build: E2a's launch columns and wake tables and E2c's start table are added by
    an additive, idempotent migration. S2 then adds the machine-local epoch in step 16→17."""

    RELEASED_COMMIT = '227b0c5e'  # 0.8.59
    EXPECTED = {
        'projects': {'launch_copy', 'launch_digest'},
        'project_wake': {'project_id', 'allocated_epoch', 'epoch', 'seq', 'state', 'next_due_at_ms', 'body_digest',
                         'due_at_ms', 'refused', 'updated_at_ms'},
        'project_wake_instances': {'project_id', 'instance', 'epoch'},
        'project_starts': {'project_id', 'attempt', 'claimed_at_ms', 'child_pid', 'failures', 'streak_first_ms',
                           'next_start_at_ms', 'parked_reason', 'parked_digest', 'outcome', 'reason', 'outcome_at_ms',
                           'started_at_ms', 'probation_attempt', 'probation_pid', 'probation_until_ms',
                           'updated_at_ms'},
    }

    @requirements('E2a-1', 'E2c-10', why_not_scenario='Real processes of the released runtime and of this build.')
    def test_E2c_10_a_released_0_8_59_ledger_opens_and_works_under_this_build(self):
        top = subprocess.run(['git', '-C', str(Path(__file__).resolve().parent), 'rev-parse', '--show-toplevel'],
                             capture_output=True, text=True).stdout.strip()
        if subprocess.run(['git', '-C', top, 'cat-file', '-e', self.RELEASED_COMMIT + '^{commit}']).returncode:
            self.skipTest('the released commit is not in this repository')
        self.prepare()
        archive = subprocess.run(['git', '-C', top, 'archive', self.RELEASED_COMMIT,
                                  'packages/codex-agents/native-package'], capture_output=True, check=True).stdout
        old = self.base / 'old'
        old.mkdir()
        subprocess.run(['tar', '-x', '-C', str(old)], input=archive, check=True)
        self.assertEqual('0.8.59', (old / 'packages/codex-agents/native-package/VERSION').read_text().strip())
        started = self.run_cli(old / upgrade_tests.CLI_RELATIVE)  # the released setup: its ledger, its collector
        self.assertEqual(0, started.returncode, started.stdout + started.stderr)
        self.stop_collector()
        with contextlib.closing(sqlite3.connect(self.state / 'learning.sqlite3')) as connection:
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertEqual(16,  # the released fixture's version, before S2's epoch-only upgrade
                             connection.execute('PRAGMA user_version').fetchone()[0])
        self.assertFalse({'project_wake', 'project_starts'} & tables)  # the released schema, before E2a and E2c
        state = LearningState(self.state, create=False)
        for _ in range(2):  # opened twice: the migration is idempotent
            with contextlib.closing(LearningLedger(state, allow_schema_upgrade=True)) as ledger:  # 352: 17 -> 18 is consented
                for table, columns in self.EXPECTED.items():
                    have = {row[1] for row in ledger._connection.execute(f'PRAGMA table_info({table})')}
                    self.assertLessEqual(columns, have, table)
                self.assertEqual(learning_store.LEDGER_SCHEMA_VERSION,
                                 ledger._connection.execute('PRAGMA user_version').fetchone()[0])
        # The starter's ledger steps on the released ledger, with this build's code (this branch keeps the 0.8.59
        # version until the release bookkeeping, so its own setup refuses the 0.8.59-authorized state by design).
        with contextlib.closing(LearningLedger(state)) as ledger:
            project_id = ledger.register_project(self.project)
            now = time.time_ns() // 1_000_000
            ledger.mark_wakes_due([(project_id, str(self.project), None, None)], now_ms=now)
            claims = ledger.claim_due_starts(now_ms=now, limit=64)
            self.assertEqual([project_id], [claim.project_id for claim in claims])
            ledger.set_start_child(project_id, claims[0].attempt, os.getpid())
            ledger.finish_start(project_id, claims[0].attempt, outcome='started', reason=None, now_ms=now,
                                child_pid=os.getpid(), **project_start.start_policy())
            self.assertEqual([project_id], [row['project_id'] for row in ledger.probation_starts()])
            ledger.start_probation(project_id, attempt=claims[0].attempt, survived=True, now_ms=now,
                                   **project_start.start_policy())
            self.assertEqual('started', ledger.start_record(project_id)['outcome'])

    def released_ledger(self):
        """The released 0.8.59 setup's own ledger (real processes), its collector stopped; None when absent."""
        top = subprocess.run(['git', '-C', str(Path(__file__).resolve().parent), 'rev-parse', '--show-toplevel'],
                             capture_output=True, text=True).stdout.strip()
        if subprocess.run(['git', '-C', top, 'cat-file', '-e', self.RELEASED_COMMIT + '^{commit}']).returncode:
            self.skipTest('the released commit is not in this repository')
        self.prepare()
        archive = subprocess.run(['git', '-C', top, 'archive', self.RELEASED_COMMIT,
                                  'packages/codex-agents/native-package'], capture_output=True, check=True).stdout
        old = self.base / 'old'
        old.mkdir()
        subprocess.run(['tar', '-x', '-C', str(old)], input=archive, check=True)
        self.assertEqual('0.8.59', (old / 'packages/codex-agents/native-package/VERSION').read_text().strip())
        started = self.run_cli(old / upgrade_tests.CLI_RELATIVE)
        self.assertEqual(0, started.returncode, started.stdout + started.stderr)
        self.stop_collector()
        return LearningState(self.state, create=False)

    @requirements('E2a-1', why_not_scenario='Real processes of the released runtime, then this build on its ledger.')
    def test_E2a_1_a_released_0_8_59_ledger_backs_up_restores_and_moves_after_the_upgrade(self):
        """0.8.60 full-run fixes: after the additive upgrade, with a launch record, wake, epoch and starter rows
        present, the project's backup keeps its exact earlier format (six project columns, no machine-local table),
        verifies by an isolated restore that matches the current records, and the learning move completes."""
        from codex_agents import learning_migration
        from codex_agents.project_history import ProjectHistory
        from codex_agents.result_contracts import ResultCapacity
        from codex_agents.learning_contracts import content_digest
        from tests.learning_support import event_record, verification_outcome
        state = self.released_ledger()
        # The learning move is offline owner work (no collector, explicit upgrade), as learning-migrate-project runs.
        with contextlib.closing(LearningLedger(state, allow_schema_upgrade=True)) as ledger:
            project_id = ledger.register_project(self.project)
            now = time.time_ns() // 1_000_000
            ledger.append(project_id, event_record('released_upgrade_1', observed_at_ms=now), producer='hook',
                          now_ms=now)
            outcome = verification_outcome('released_upgrade_outcome')  # learning history: the move has rows
            sequence = ledger._connection.execute('SELECT MAX(source_sequence) FROM records WHERE project_id=?',
                                                  (project_id,)).fetchone()[0] + 1
            ledger._connection.execute(
                'INSERT INTO records(project_id,record_id,record_type,source,source_sequence,observed_at_ms,'
                'ingested_at_ms,expires_at_ms,content,content_digest,late) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (project_id, outcome['record_id'], 'outcome', 'host', sequence,
                 outcome.get('observed_at_ms', now), now, None,
                 canonical_json(outcome), content_digest(outcome), 0))
            ledger._connection.commit()
            canonical = ledger._connection.execute('SELECT canonical_root FROM projects WHERE project_id=?',
                                                   (project_id,)).fetchone()[0]
            folder = hashlib.sha256(canonical.encode()).hexdigest()[:12]
            digest = 'e' * 64
            ledger.record_launch(project_id, str(Path('/var/empty/owner/.codex/agent-orchestration') / folder
                                                 / digest), digest)
            published = ledger.publish_wake(project_id, epoch=None, seq=1, state='pending',
                                            next_due_at_ms=now + 60_000, now_ms=now, instance='a' * 32)
            ledger.mark_wakes_due([(project_id, canonical, published['epoch'], 1)], now_ms=now + 1)
            self.assertEqual([project_id], [c.project_id for c in ledger.claim_due_starts(now_ms=now + 1, limit=64)])
            for table in learning_store.LOCAL_TABLE_COLUMNS:
                self.assertEqual(1, ledger._connection.execute(
                    f'SELECT COUNT(*) FROM {table} WHERE project_id=?', (project_id,)).fetchone()[0], table)
            backup = ledger.create_sanitized_backup(project_id, file_id='released_upgrade',
                                                    expires_at_ms=now + 600_000)
            verified = ledger.verify_sanitized_backup(project_id, file_id='released_upgrade')
            self.assertEqual(learning_store.LEDGER_SCHEMA_VERSION, verified['ledger_schema_version'])
            self.assertEqual('ok', verified['isolated_restore_integrity'])
            with contextlib.closing(sqlite3.connect(f'file:{backup}?mode=ro', uri=True)) as kept:
                self.assertEqual(list(learning_store._BACKUP_PROJECT_COLUMNS),
                                 [row[1] for row in kept.execute('PRAGMA table_info(projects)')])
                names = {row[0] for row in kept.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertFalse(names & set(learning_store.LOCAL_TABLE_COLUMNS))
                self.assertEqual(2, kept.execute('SELECT COUNT(*) FROM records WHERE project_id=?',
                                                 (project_id,)).fetchone()[0])
            directory = self.base / 'moved-history'
            directory.mkdir(mode=0o700)
            with contextlib.closing(ProjectHistory(directory, project_id, result_key=state.digest_key(),
                                                   result_capacity=ResultCapacity(2, 2 * 1_048_576, 120_000,
                                                                                  120_000),
                                                   allow_schema_upgrade=True)) as history:
                report = learning_migration.migrate_project(ledger, history, project_id, now_ms=now)
                self.assertEqual('complete', report['state'])
            self.assertTrue(ledger.learning_moved(project_id))
            # A fresh ledger of this build has exactly the upgraded layout (the migration is additive, never an
            # in-place change of a released CREATE statement).
            fresh_root = self.base / 'fresh-state'
            fresh_root.mkdir(mode=0o700)
            with contextlib.closing(LearningLedger(LearningState(fresh_root))) as fresh:
                def layout(connection):
                    return {kind + ':' + name: ' '.join(sql.replace('"', '').split()) for kind, name, sql in
                            connection.execute("SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL "
                                               "AND type IN ('table','index')")}
                # Triggers are left out: the collector adds and drops cleanup_host_binding_with_event while it runs
                # (also in 0.8.59), and the released collector here was stopped, not closed.
                self.assertEqual(layout(fresh._connection), layout(ledger._connection))
            # The machine-local rows stay with this machine's ledger, untouched by the move.
            self.assertEqual((str(Path('/var/empty/owner/.codex/agent-orchestration') / folder / digest), digest),
                             ledger.launch_record(project_id))


if __name__ == '__main__':
    unittest.main()
