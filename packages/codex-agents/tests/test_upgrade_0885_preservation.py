"""B0886R1-UPGRADE: data produced by real 0.8.85 code (7ef0adf5) is opened by this build and verified and reused.

The 0.8.85 tree is taken from this repository's own objects (`git archive 7ef0adf5`) and run in a separate Python
process with its own package and its own test fixtures (the same fixtures 0.8.85 tested itself with). It produces a
project ledger with an outstanding start claim, a test receipt with raw output and a literal private command (as
0.8.85 kept them), an unsealed usage record and a review history. This build then backs up and opens the ledger and
settles the claim, loads, verifies and reuses the receipt, reads the usage record and seals it on the next reading,
and reads and extends the review history. Requirements: docs/requirements/b0886r1/REQUIREMENTS.md.
"""
from __future__ import annotations

import io
from contextlib import closing
import json
import os
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from test_framework import requirements
from tests.support import REPOSITORY_ROOT, TEMP_ROOT

FROM_REF = '7ef0adf5'  # 0.8.85 (cleaned history)
FROM_VERSION = '0.8.85'
REPO = Path(__file__).resolve().parents[3]
PROVIDER = 'codex'
NOW = 1_800_000_000_000
SECRET_LINE = 'PRIVATE-FILE-CONTENT-marker-0885'
TOKEN_ARGUMENT = '--token=' + 'supersecret' + 'value0885'
WHY = ('Real 0.8.85 code in its own process produces the data; this build opens it through its own stores. No '
       'service or provider runs: the receipt runner is the fake container both builds test with.')

# Run by 0.8.85's own Python package, with its own test fixtures, in a separate process.
PRODUCER = r'''
import json, os, sys, tempfile
from pathlib import Path
archive, out = Path(sys.argv[1]), Path(sys.argv[2])
sys.path[:0] = [str(archive / 'packages/codex-agents'), str(archive / 'scripts')]


class Kept:  # the fixtures' own temporary folders outlive this process (the product's are untouched)
    def __init__(self, *args, dir=None, **kwargs):
        self.name = tempfile.mkdtemp(dir=dir)

    def cleanup(self):
        pass


import types
import tests.support  # noqa: F401
from tests import test_learning_store as store_tests, test_test_receipt as receipt_tests
from codex_agents import host_commands, spiral_records
kept = types.ModuleType('tempfile')
kept.__dict__.update(tempfile.__dict__)
kept.TemporaryDirectory = Kept
for fixtures in (store_tests, receipt_tests):
    fixtures.tempfile, fixtures.TEMP_ROOT = kept, str(out)
version = (archive / 'packages/codex-agents/native-package/VERSION').read_text().strip()

receipt_case = receipt_tests.Candidate(methodName='runTest')
receipt_case.setUp()
home = os.path.expanduser('~')
command = receipt_tests.COMMAND + (sys.argv[3], home + '/private/fixture.json')
output = ('%s\n%s/project/src/app.py line 3\n' % (sys.argv[4], home)).encode()
stderr = ('Traceback: %s\n%s\nRan 3 tests in 0.001s\n\nOK\n' % (home, sys.argv[4])).encode()
receipt_case.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
envelope = receipt_case.envelope()
issued = receipt_case.ensure(envelope, command=command, runner=receipt_tests.FakeRunner(output=output, stderr=stderr))
assert issued.ok, issued
(out / 'envelope.json').write_bytes(envelope.envelope)  # the extracted change as 0.8.85 sealed it

ledger_case = store_tests.LearningStoreTests(methodName='runTest')
ledger_case.setUp()
ledger, project = ledger_case.ledger, ledger_case.project_a_id
copy = str(Path('/var/empty/owner/.codex/agent-orchestration')
           / host_commands.project_digest(Path(ledger_case.project_a).resolve()) / ('a' * 64))
ledger.record_launch(project, copy, 'a' * 64)
ledger.mark_wakes_due([(project, str(ledger_case.project_a), None, None)], now_ms=1_000)
claim = ledger.claim_due_starts(now_ms=1_000, limit=64)[0]
gone = __import__('subprocess').Popen(['/usr/bin/true'])
gone.wait()  # a child that already ended: the claim it left is outstanding
ledger.set_start_child(project, claim.attempt, gone.pid)
ledger._connection.close()

records = Path(ledger_case.project_a) / '.orch' / 'records'
spiral_records.note_usage(records, 'codex', dict(primary=dict(used_percent=42, resets_at=@RESET@),
                                                 observed=@OBSERVED@), @NOW@)
for number in range(2):
    spiral_records.write_review(records, review_id='r%d' % number, step_id='S35', ended_ms=@NOW@ + number,
                                severity=2)
print(json.dumps(dict(version=version, state_root=str(ledger_case.state_root), project_root=str(ledger_case.project_a),
                      project_id=project, attempt=claim.attempt, child_pid=gone.pid, records=str(records),
                      owner=str(receipt_case.project), base_commit=receipt_case.base_commit,
                      receipts=str(receipt_case.store_root), key=issued.body['key'], command=list(command),
                      envelope=str(out / 'envelope.json'))))
'''.replace('@RESET@', str(NOW // 1000 + 3600)).replace('@OBSERVED@', str(NOW // 1000)).replace('@NOW@', str(NOW))


def archive(destination: Path) -> Path:
    git = '/usr/bin/git' if os.path.exists('/usr/bin/git') else 'git'
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    packed = subprocess.run([git, '-C', str(REPO), 'archive', FROM_REF, 'packages/codex-agents', 'scripts'],
                            capture_output=True, stdin=subprocess.DEVNULL, env=env, timeout=120)
    if packed.returncode != 0:
        raise unittest.SkipTest('0.8.85 (%s) is not in this clone (a shallow checkout)' % FROM_REF)
    destination.mkdir()
    subprocess.run(['/usr/bin/tar', '-x', '-C', str(destination)], input=packed.stdout, check=True, timeout=120)
    return destination


def sealed_envelope(path: Path):
    """A patch envelope from its own sealed bytes (every field is checked against them by verify_envelope)."""
    import base64
    from codex_agents import patch_out, workspace
    raw = path.read_bytes()
    document = json.loads(raw)
    manifest = tuple(workspace.ManifestEntry(row['path'], row['mode'], row['size'], row['sha256'])
                     for row in document['manifest'])
    return patch_out.PatchEnvelope(document['base_commit'], document['base_manifest_digest'], manifest,
                                   document['manifest_digest'], base64.b64decode(document['patch']),
                                   document['patch_digest'], raw)


def private_owner_state(test):
    """D1716: the git admission this process runs under needs an existing private owner state folder. Give the test its
    own (a private temporary account home with .local/state/codex-agents, 0700); the product check itself is untouched."""
    from codex_agents import host_paths
    directory = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
    test.addCleanup(directory.cleanup)
    home = Path(os.path.realpath(directory.name)) / 'home'
    home.mkdir(mode=0o700)
    state = home
    for name in ('.local', 'state', 'codex-agents'):
        state = state / name
        state.mkdir(mode=0o700)
    stack = mock.patch.object(host_paths, 'account_home', return_value=home)
    environment = mock.patch.dict(os.environ, {'XDG_STATE_HOME': ''})

    class Both:
        def __enter__(self):
            stack.__enter__()
            environment.__enter__()

        def __exit__(self, *exc):
            environment.__exit__(*exc)
            stack.__exit__(*exc)
    return Both()


@requirements('B0886R1-UPGRADE', 'A3-UPGRADE', why_not_scenario=WHY)
class Upgrade0885PreservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        base = Path(os.path.realpath(cls.temp.name))
        # Never the developer's real owner state: a fresh CI runner has none, and the spawn guard then refuses `git archive`.
        from codex_agents import child_launch
        sessions = mock.patch.object(child_launch, 'runner_sessions_root', return_value=base / child_launch.RUNNER_SESSIONS_FOLDER)
        sessions.start()
        cls.addClassCleanup(sessions.stop)
        old = archive(base / 'rel-0885')
        out = base / 'made-by-0885'
        out.mkdir()
        env = {key: value for key, value in os.environ.items() if not key.startswith(('GIT_', 'PYTHON'))}
        env.update(TMPDIR=str(out), COCOLO_SKIP_REAL_PODMAN='1')
        done = subprocess.run([sys.executable, '-I', '-B', '-c', PRODUCER, str(old), str(out), TOKEN_ARGUMENT,
                               SECRET_LINE], capture_output=True, text=True, env=env, cwd=str(out), timeout=240)
        if done.returncode != 0:
            raise AssertionError('0.8.85 did not produce its data: ' + done.stderr[-3000:])
        cls.made = json.loads(done.stdout.strip().splitlines()[-1])

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_the_data_was_made_by_0885(self):
        self.assertEqual(FROM_VERSION, self.made['version'])

    def test_the_0885_ledger_backs_up_opens_and_its_outstanding_claim_is_settled(self):
        from codex_agents import project_start
        from codex_agents.learning_adapters import load_client_capabilities
        from codex_agents.learning_store import LearningLedger, LearningState, authorize_collector_runtime
        from tests.support import ORCHESTRATION_ROOT
        path = Path(self.made['state_root']) / 'learning.sqlite3'
        tool = runpy.run_path(str(REPOSITORY_ROOT / 'scripts/backup_installed_project.py'), run_name='b0886r1')
        with closing(sqlite3.connect(path)) as connection:
            schema = int(connection.execute('PRAGMA user_version').fetchone()[0])
            tool['check_inventory'](connection, schema)  # this build's backup accepts the 0.8.85 ledger as it is
            legacy = {row[1] for row in connection.execute('PRAGMA table_info(project_starts)')}
        self.assertNotIn('child_birth', legacy)
        state = LearningState(Path(self.made['state_root']))
        authorize_collector_runtime(state, ORCHESTRATION_ROOT / 'cli.py')  # setup's update authorises this runtime
        ledger = LearningLedger(state, client_capabilities=load_client_capabilities(
            ORCHESTRATION_ROOT / 'config' / 'learning-clients.json'))
        self.addCleanup(ledger._connection.close)
        (row,) = ledger.outstanding_starts()
        self.assertEqual((self.made['project_id'], self.made['attempt'], self.made['child_pid'], None),
                         (row['project_id'], row['attempt'], row['child_pid'], row['child_birth']))
        server = types.SimpleNamespace(ledger=ledger, state=state, _sweeps_stop=threading.Event(), sweep_error=None)
        starter = project_start.ProjectStarter(server)
        with mock.patch.object(project_start.project_host_client, 'project_host_serving', lambda *a, **k: False):
            starter._reconcile_stranded()
        self.assertEqual([], ledger.outstanding_starts())  # its child is gone: the claim ends, nothing is signalled
        record = ledger.start_record(self.made['project_id'])
        self.assertEqual(('failed', 'service_ended'), (record.get('outcome'), record.get('reason')))
        with closing(sqlite3.connect(path)) as connection:
            tool['check_inventory'](connection, int(connection.execute('PRAGMA user_version').fetchone()[0]))

    def test_the_0885_receipt_is_rewritten_redacted_verified_and_reused(self):
        from codex_agents import test_receipt
        from tests import test_test_receipt as receipt_tests
        store_root = Path(self.made['receipts'])
        path = store_root / (self.made['key'] + '.json')
        raw = path.read_bytes()
        self.assertIn(SECRET_LINE.encode(), raw)  # 0.8.85 kept the raw output and the literal command
        self.assertIn(TOKEN_ARGUMENT.encode(), raw)
        shown = test_receipt.redacted_body(json.loads(raw))  # a review bundle published by 0.8.85, shown now
        self.assertNotIn(SECRET_LINE, json.dumps(shown))
        self.assertNotIn(TOKEN_ARGUMENT, json.dumps(shown))
        self.enterContext(private_owner_state(self))  # D1716: e2e stage has no worker hook; a runner has no owner state
        case = receipt_tests.Candidate(methodName='runTest')
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.project, case.base_commit = Path(self.made['owner']), self.made['base_commit']
        case.store_root = store_root
        envelope = sealed_envelope(Path(self.made['envelope']))  # the change 0.8.85 extracted, offered again
        command = tuple(self.made['command'])
        store = case.store()
        loaded = store.load(self.made['key'])
        self.assertTrue(loaded.ok, repr(loaded))
        self.assertEqual(test_receipt.REDACTION, loaded.body['redaction'])
        for private in (SECRET_LINE, TOKEN_ARGUMENT):
            self.assertNotIn(private.encode(), path.read_bytes())
        verified = test_receipt.verify_envelope(envelope)
        self.assertTrue(verified.ok, repr(verified))
        checked = store.verify(loaded, verified, command, receipt_tests.IMAGE)
        self.assertTrue(checked.ok, repr(checked))
        runner = receipt_tests.FakeRunner()
        reused = case.ensure(envelope, command=command, runner=runner)
        self.assertTrue(reused.ok and reused.reused, repr(reused))
        self.assertEqual([], runner.requests)  # nothing ran again

    def test_the_0885_usage_and_review_history_read_and_are_extended(self):
        from codex_agents import spiral_records
        from codex_agents.runner import Runner, load_policy
        records = Path(self.made['records'])
        seal_root = Path(self.made['state_root'])
        self.assertNotIn('seal', json.loads((records / 'usage.json').read_text()))
        self.assertEqual(42, spiral_records.read_usage(records, seal_root=seal_root)[PROVIDER]['used_pct'])
        self.assertIsNone(spiral_records.launch_block(records, NOW, PROVIDER, spiral_records.limits(), 0,
                                                      seal_root=seal_root))
        runner = Runner(records.parent.parent, load_policy(), out=io.StringIO(), clock=lambda: NOW / 1000 + 1,
                        settings_root=seal_root)
        runner.session.provider = PROVIDER
        runner._note_window(dict(primary=dict(used_percent=97, resets_at=NOW / 1000 + 3600), observed=NOW / 1000 + 1))
        self.assertIn('seal', json.loads((records / 'usage.json').read_text()))
        self.assertTrue(runner._launch_usage_block(PROVIDER).startswith('USAGE LIMIT'))
        self.assertEqual(['r0', 'r1'], [row['review_id'] for row in spiral_records.read_reviews(records)])
        spiral_records.write_review(records, review_id='r2', step_id='S35', ended_ms=NOW + 2, severity=1)
        self.assertEqual(['r0', 'r1', 'r2'], [row['review_id'] for row in spiral_records.read_reviews(records)])


if __name__ == '__main__':
    unittest.main()
