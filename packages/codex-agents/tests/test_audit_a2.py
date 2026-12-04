"""Audit A2 fixes (docs/requirements/audit-a2/REQUIREMENTS.md): restart recovery signals only a proven child (A2-P1),
the local API refuses malformed parameters before effects (A2-I1), read clients see no secret-shaped activity text
(A2-A2), the recovery hint quotes the root (A2-P2) and host command errors carry no paths (A2-P3).

A2-P1 simulates pid reuse deterministically: the kernel record reader, the clock and os.killpg are fakes, so no real
process is ever signalled.
"""
from __future__ import annotations

import json
from pathlib import Path
import shlex
import signal
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests import test_learning_store as store_tests
from tests.core_api_support import CoreCase, jsonl
from tests.support import SHORT_TMP

from codex_agents import host_commands, project_start

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_framework import requirements  # noqa: E402

WHY_FAKES = 'Pid reuse is simulated deterministically with a fake kernel record reader, clock and signal sender.'
WHY_CORE = 'The core API service in this process with its real handlers and records folder.'
WHY_UNIT = 'A pure function of its inputs.'

PID = 4242
BIRTH = '1700000000.000001'
LATER_BIRTH = '1700000500.000002'


class FakeLedger:
    """The starter's ledger steps for one outstanding claim, recorded."""

    def __init__(self, row):
        self.row = dict(row)
        self.finished = []
        self.released = []
        self.children = []

    def outstanding_starts(self, *, after='', limit=64):
        return [dict(self.row)] if self.row.get('attempt') and self.row['project_id'] > after else []

    def start_record(self, project_id):
        return dict(self.row) if project_id == self.row['project_id'] else {}

    def finish_start(self, project_id, attempt, *, outcome, reason, now_ms, child_pid=None, **policy):
        if self.row.get('attempt') == attempt:
            self.finished.append((outcome, reason))
            self.row.update(attempt=None, child_pid=None, child_birth=None)

    def release_start(self, project_id, attempt, *, now_ms):
        self.released.append(attempt)
        self.row.update(attempt=None)

    def set_start_child(self, project_id, attempt, pid, *, birth=None):
        self.children.append((project_id, attempt, pid, birth))
        if self.row.get('attempt') == attempt:
            self.row.update(child_pid=pid, child_birth=birth)


class Kernel:
    """A fake process table: pid -> (parent, group, birth, exited); records every signal sent."""

    def __init__(self):
        self.table = {}
        self.signals = []
        self.now_ms = 10_000_000

    def record(self, pid):
        return self.table.get(int(pid))

    def killpg(self, group, sig):
        if sig != 0:
            self.signals.append((int(group), sig))
        if not any(entry[1] == int(group) for entry in self.table.values()):
            raise ProcessLookupError(group)


class StarterHarness(unittest.TestCase):
    def setUp(self):
        self.kernel = Kernel()
        patches = [
            mock.patch.object(project_start.process_tree, 'process_record', self.kernel.record),
            mock.patch.object(project_start.os, 'killpg', self.kernel.killpg),
            mock.patch.object(project_start, '_now_ms', lambda: self.kernel.now_ms),
            mock.patch.object(project_start.project_host_client, 'project_host_serving', lambda *a, **k: False),
            mock.patch.object(project_start, 'START_TIMEOUT_SECONDS', 1.0),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def starter(self, row):
        ledger = FakeLedger({'project_id': 'prj_a', 'attempt': 'att1', 'claimed_at_ms': 0,
                             'canonical_root': '/nonexistent/project', **row})
        server = types.SimpleNamespace(ledger=ledger, state=types.SimpleNamespace(root='/nonexistent/state'),
                                       _sweeps_stop=threading.Event(), sweep_error=None)
        return project_start.ProjectStarter(server), ledger

    def alive(self, birth=BIRTH):
        self.kernel.table[PID] = (1, PID, birth, False)


class RestartRecoveryIdentityTests(StarterHarness):
    """A2-P1: never a signal by a persisted number alone."""

    @requirements('A2-P1', why_not_scenario=WHY_FAKES)
    def test_A2_P1_a_reused_pid_is_never_signalled_and_the_claim_ends_as_the_child_gone(self):
        starter, ledger = self.starter({'child_pid': PID, 'child_birth': BIRTH})
        self.alive(LATER_BIRTH)  # the child ended while the collector was down; a later process holds its number
        starter._reconcile_stranded()
        starter._watch_reserved()
        self.assertEqual([], self.kernel.signals)
        self.assertEqual([('failed', 'service_ended')], ledger.finished)

    @requirements('A2-P1', why_not_scenario=WHY_FAKES)
    def test_A2_P1_an_unprovable_identity_is_left_alone_and_reported_plainly(self):
        starter, ledger = self.starter({'child_pid': PID, 'child_birth': None})  # a claim recorded without birth
        self.alive()
        starter._reconcile_stranded()
        for _ in range(3):
            self.kernel.now_ms += 10_000
            starter._watch_reserved()
        self.assertEqual([], self.kernel.signals)
        # B0886R1-GROUP (assertions.md): custody and the slot are held while its group lives, then it is reported
        self.assertEqual([], ledger.finished)
        self.assertEqual(['att1'], list(starter._reserved))
        del self.kernel.table[PID]  # the unproven group ends by itself
        starter._watch_reserved()
        self.assertEqual([], self.kernel.signals)
        self.assertEqual([('failed', 'child_unverified')], ledger.finished)

    @requirements('A2-P1', why_not_scenario=WHY_FAKES)
    def test_A2_P1_a_verified_child_gets_a_graceful_stop_before_sigkill(self):
        starter, ledger = self.starter({'child_pid': PID, 'child_birth': BIRTH})
        self.alive()
        starter._reconcile_stranded()
        self.assertEqual([(PID, signal.SIGTERM)], self.kernel.signals)  # graceful first, to its own group
        starter._watch_reserved()
        self.assertEqual([(PID, signal.SIGTERM)], self.kernel.signals)  # no SIGKILL inside the grace
        self.kernel.now_ms += int(project_start.STOP_GRACE_SECONDS * 1000) + 1
        starter._watch_reserved()
        self.assertEqual([(PID, signal.SIGTERM), (PID, signal.SIGKILL)], self.kernel.signals)
        del self.kernel.table[PID]
        starter._watch_reserved()
        self.assertEqual([('failed', 'start_timeout')], ledger.finished)

    @requirements('A2-P1', why_not_scenario=WHY_FAKES)
    def test_A2_P1_a_pid_reused_during_the_grace_gets_no_sigkill(self):
        starter, ledger = self.starter({'child_pid': PID, 'child_birth': BIRTH})
        self.alive()
        starter._reconcile_stranded()
        self.alive(LATER_BIRTH)  # the child ended on SIGTERM and its number was reused at once
        self.kernel.now_ms += int(project_start.STOP_GRACE_SECONDS * 1000) + 1
        starter._watch_reserved()
        self.assertEqual([(PID, signal.SIGTERM)], self.kernel.signals)
        self.assertEqual([('failed', 'start_timeout')], ledger.finished)

    @requirements('A2-P1', why_not_scenario=WHY_FAKES)
    def test_A2_P1_project_ownership_is_rechecked_in_the_ledger_before_a_signal(self):
        starter, ledger = self.starter({'child_pid': PID, 'child_birth': BIRTH})
        self.alive()
        original = ledger.start_record
        ledger.start_record = lambda project_id: {**original(project_id), 'child_birth': LATER_BIRTH}
        starter._reconcile_stranded()
        self.kernel.now_ms += 60_000
        starter._watch_reserved()
        self.assertEqual([], self.kernel.signals)

    @requirements('A2-P1', why_not_scenario=WHY_FAKES)
    def test_A2_P1_the_starter_records_its_child_s_birth_with_the_pid(self):
        starter, ledger = self.starter({'child_pid': None})
        self.alive()
        claim = types.SimpleNamespace(project_id='prj_a', attempt='att1')
        self.assertTrue(starter._record_child(claim, PID))
        self.assertEqual([('prj_a', 'att1', PID, BIRTH)], ledger.children)

    @requirements('A2-P1', why_not_scenario=WHY_FAKES)
    def test_A2_P1_an_adopted_unrecorded_child_is_recorded_with_its_birth(self):
        starter, ledger = self.starter({'child_pid': None, 'claimed_at_ms': self.kernel.now_ms})  # not timed out
        self.alive()
        with mock.patch.object(project_start, '_find_child', lambda *a: PID):
            starter._reconcile_stranded()
        self.assertEqual([('prj_a', 'att1', PID, BIRTH)], ledger.children)
        self.assertEqual([], self.kernel.signals)


class LeaderlessGroupTests(unittest.TestCase):
    """B0886R1-GROUP: a real disposable leader exits and leaves a live descendant in its own process group."""

    def setUp(self):
        import os
        import subprocess
        import time
        self.now_ms = 10_000_000
        for patch in (mock.patch.object(project_start, '_now_ms', lambda: self.now_ms),
                      mock.patch.object(project_start.project_host_client, 'project_host_serving', lambda *a, **k: False),
                      mock.patch.object(project_start, 'START_TIMEOUT_SECONDS', 1.0)):
            patch.start()
            self.addCleanup(patch.stop)
        # its own session (setsid, like the starter's child); the leader exits once its stdin closes
        self.leader = subprocess.Popen(['/bin/sh', '-c', 'sleep 60 & echo $!; read line'], stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, text=True, start_new_session=True)
        self.descendant = int(self.leader.stdout.readline())
        self.addCleanup(self._stop_descendant)
        self.birth = project_start._leader_birth(self.leader.pid)
        self.assertTrue(self.birth)
        self.leader.stdin.close()
        self.leader.wait(timeout=10)  # the leader exited and is reaped: no record under its pid any more
        self.leader.stdout.close()
        deadline = time.monotonic() + 5
        while project_start.process_tree.process_record(self.leader.pid) is not None and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertIsNone(project_start.process_tree.process_record(self.leader.pid))
        self.assertTrue(project_start._group_alive(self.leader.pid))  # the descendant keeps the group alive
        self.os = os

    def _stop_descendant(self):
        try:
            self.os.kill(self.descendant, signal.SIGKILL)  # by its own pid, never by pattern
        except (ProcessLookupError, PermissionError):
            pass

    def _wait_group_gone(self):
        import time
        deadline = time.monotonic() + 10
        while project_start._group_alive(self.leader.pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(project_start._group_alive(self.leader.pid))

    @requirements('A2-P1', 'B0886R1-GROUP', why_not_scenario='Real disposable processes; only the clock, the timeout and '
                                                              'the host-serving probe are fixed, and the ledger is a recorder.')
    def test_an_exited_leader_with_a_live_group_member_keeps_custody_and_the_slot_and_is_never_signalled(self):
        ledger = FakeLedger({'project_id': 'prj_a', 'attempt': 'att1', 'claimed_at_ms': self.now_ms,
                             'canonical_root': '/nonexistent/project', 'child_pid': self.leader.pid,
                             'child_birth': self.birth})
        server = types.SimpleNamespace(ledger=ledger, state=types.SimpleNamespace(root='/nonexistent/state'),
                                       _sweeps_stop=threading.Event(), sweep_error=None)
        starter = project_start.ProjectStarter(server)
        sent = []
        real_killpg = project_start.os.killpg

        def killpg(group, sig):
            if sig != 0:
                sent.append((group, sig))
            return real_killpg(group, sig)
        with mock.patch.object(project_start.os, 'killpg', killpg):
            starter._reconcile_stranded()  # the collector restarts: the stranded claim is reconciled
            self.assertEqual([], ledger.finished)  # custody kept while a member of the group may live
            self.assertEqual(['att1'], list(starter._reserved))  # its capacity reservation is held
            for _ in range(3):  # past twice the start timeout: still no signal by a number whose leader is gone
                self.now_ms += 10_000
                starter._watch_reserved()
            self.assertEqual([], sent)
            self.assertEqual([], ledger.finished)
            self.assertEqual(['att1'], list(starter._reserved))
            self.os.kill(self.descendant, 0)  # never signalled: still running
            self._stop_descendant()
            self._wait_group_gone()
            starter._watch_reserved()  # the group is proven empty: custody ends and the slot is freed
        self.assertEqual([], sent)
        self.assertEqual([('failed', 'child_unverified')], ledger.finished)
        self.assertEqual({}, starter._reserved)


class LedgerBirthTests(unittest.TestCase):
    """A2-P1: the claim keeps the child's birth (additive project_starts.child_birth) on a real ledger."""

    def setUp(self):
        self.fixture = store_tests.LearningStoreTests(methodName='runTest')
        with mock.patch.object(store_tests, 'TEMP_ROOT', SHORT_TMP):
            self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.ledger = self.fixture.ledger
        self.project = self.fixture.project_a_id
        copy = str(Path('/var/empty/owner/.codex/agent-orchestration')
                   / host_commands.project_digest(Path(self.fixture.project_a).resolve()) / ('a' * 64))
        self.ledger.record_launch(self.project, copy, 'a' * 64)
        self.ledger.mark_wakes_due([(self.project, str(self.fixture.project_a), None, None)], now_ms=1_000)

    @requirements('A2-P1', why_not_scenario='The ledger step on a real ledger.')
    def test_A2_P1_the_claim_keeps_the_child_s_pid_and_birth_and_a_new_claim_clears_them(self):
        claim = self.ledger.claim_due_starts(now_ms=1_000, limit=64)[0]
        self.ledger.set_start_child(self.project, claim.attempt, PID, birth=BIRTH)
        row = self.ledger.outstanding_starts()[0]
        self.assertEqual((PID, BIRTH), (row['child_pid'], row['child_birth']))
        self.assertEqual(BIRTH, self.ledger.start_record(self.project)['child_birth'])
        self.ledger.release_start(self.project, claim.attempt, now_ms=1_001)
        self.assertIsNone(self.ledger.start_record(self.project)['child_birth'])


    @requirements('A2-P1', why_not_scenario='The ledger step on a real ledger.')
    def test_A2_P1_a_ledger_from_before_the_column_gains_it_and_its_shape_stays_readable(self):
        from codex_agents import learning_store
        connection = self.ledger._connection
        connection.execute('ALTER TABLE project_starts DROP COLUMN child_birth')
        legacy = tuple(row[1] for row in connection.execute('PRAGMA table_info(project_starts)'))
        self.assertEqual(learning_store.LEGACY_LOCAL_TABLE_COLUMNS['project_starts'], legacy)
        for _ in range(2):  # additive and idempotent
            self.ledger._initialize_launch_and_wake()
        self.assertEqual(learning_store.LOCAL_TABLE_COLUMNS['project_starts'],
                         tuple(row[1] for row in connection.execute('PRAGMA table_info(project_starts)')))
        import runpy
        script = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts' / 'backup_installed_project.py'),
                                run_name='audit_a2_check')
        self.assertEqual(learning_store.LEGACY_LOCAL_TABLE_COLUMNS, script['LEGACY_LOCAL_TABLE_COLUMNS'])
        self.assertEqual(learning_store.LOCAL_TABLE_COLUMNS, script['LOCAL_TABLE_COLUMNS'])


class WireDecoderTests(CoreCase):
    """A2-I1: non-standard JSON constants are a parse error on the wire."""

    def raw(self, line):
        client = self.mod.CoreClient(self.socket)
        self.clients.append(client)
        self.addCleanup(client.close)
        client._connect()
        client._sock.sendall(line + b'\n')
        return json.loads(client._reader.readline())

    @requirements('A2-I1', why_not_scenario=WHY_CORE)
    def test_A2_I1_nan_and_infinity_on_the_wire_are_parse_errors(self):
        for constant in (b'NaN', b'Infinity', b'-Infinity'):
            with self.subTest(constant=constant):
                reply = self.raw(b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocol":"1.0","x":'
                                 + constant + b'}}')
                self.assertEqual('parse_error', reply['error']['data']['code'])


class ParameterGateTests(CoreCase):
    """A2-I1: state-changing methods refuse unknown, nested or non-finite fields before any effect."""

    def owner(self):
        return self.mod.in_process(self.service, self.mod._mint_token(str(self.records), 'owner'))

    def initialized(self):
        client = self.owner()
        client.call('initialize', {'protocol': self.mod.PROTOCOL_VERSION})
        return client

    def refused(self, client, method, params):
        try:
            client.call(method, params)
        except self.mod.ApiError as error:
            return error.code
        self.fail('%s %r was allowed' % (method, params))

    def commands(self):
        path = self.records / 'commands.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    @requirements('A2-I1', why_not_scenario=WHY_CORE)
    def test_A2_I1_control_methods_refuse_unknown_fields_before_confirmation(self):
        client = self.initialized()
        for method in ('control.stop', 'control.pause', 'control.resume', 'control.handoff'):
            with self.subTest(method=method):
                self.assertEqual('invalid_params', self.refused(client, method, {'id': 'U-0001'}))
        self.assertEqual([], [row for row in self.commands() if row.get('type') == 'command'])

    @requirements('A2-I1', why_not_scenario=WHY_CORE)
    def test_A2_I1_a_confirmed_stop_with_a_nested_unknown_field_writes_no_command(self):
        client = self.initialized()
        nested = {}
        for _ in range(40):
            nested = {'n': nested}
        self.assertEqual('invalid_params', self.refused(client, 'control.stop', {'restrict': nested}))
        self.assertEqual([], [row for row in self.commands() if row.get('type') == 'command'])

    @requirements('A2-I1', why_not_scenario=WHY_CORE)
    def test_A2_I1_state_changing_methods_refuse_unknown_fields(self):
        client = self.initialized()
        cases = {
            'unit.verdict': {'id': 'U-0001', 'verdict': 'pass', 'scope': 'all'},
            'unit.message': {'id': 'U-0001', 'text': 'hi', 'urgent': True},
            'unit.cancel': {'id': 'U-0001', 'force': True},
            'decision.answer': {'id': 'D-1', 'choice': 'a', 'also': 'b'},
            'query.reply': {'query_id': 'Q-1', 'text': 'x', 'extra': 1},
            'query.ask': {'text': 'what?', 'mode': 'records_only', 'forward_to': 'x'},
            'routing.set': {'profile': 'p', 'providers': [], 'rows': [], 'note': 'x'},
        }
        for method, params in cases.items():
            with self.subTest(method=method):
                self.assertEqual('invalid_params', self.refused(client, method, params))
        self.assertEqual([], [row for row in self.commands() if row.get('type') == 'command'])

    @requirements('A2-I1', why_not_scenario=WHY_CORE)
    def test_A2_I1_non_finite_numbers_and_deep_trees_are_refused_for_every_method(self):
        client = self.initialized()
        deep = []
        for _ in range(40):
            deep = [deep]
        for method, params in (('messages.list', {'since': float('nan')}),
                               ('query.reply', {'query_id': 'Q-1', 'text': 'x', 'tokens_used': float('inf')}),
                               ('units.list', {'filter': deep})):
            with self.subTest(method=method):
                try:
                    self.service.handle(client.session, method, params)
                except self.mod.ApiError as error:
                    self.assertEqual('invalid_params', error.code)
                else:
                    self.fail('%s was allowed' % method)

    @requirements('A2-I1', why_not_scenario=WHY_CORE)
    def test_A2_I1_known_fields_still_work(self):
        client = self.initialized()
        try:
            client.call('control.stop', {})
        except self.mod.ApiError as error:
            self.assertEqual('confirm_required', error.code)
            confirm = error.data['confirm_id']
        self.assertEqual('stop_requested', client.call('control.stop', {'confirm_id': confirm})['outcome'])
        self.assertEqual('recorded', client.call('unit.verdict', {'id': 'U-0001', 'verdict': 'pass'})['outcome'])


class ActivityRedactionTests(CoreCase):
    """A2-A2: free text served to read clients has secret-shaped runs removed."""

    SECRETS = ('password=hunter2-very-secret', 'sk-ABCDEFGHIJKLMNOP', 'Bearer abcdef.ghijkl')

    @requirements('A2-A2', why_not_scenario=WHY_CORE)
    def test_A2_A2_units_activity_redacts_secret_shaped_output(self):
        jsonl(self.records / 'activity.jsonl', [
            {'unit_id': 'U-0001', 'ts': 1, 'kind': 'output', 'text': 'export ' + self.SECRETS[0]},
            {'unit_id': 'U-0001', 'ts': 2, 'kind': 'tool', 'name': 'shell', 'text': 'curl -H "' + self.SECRETS[2]
             + '" key ' + self.SECRETS[1]},
            {'unit_id': 'U-0001', 'ts': 3, 'kind': 'output', 'text': 'all tests passed'}])
        reply = self.client('read').call('units.activity', {'id': 'U-0001'})
        text = json.dumps(reply)
        for secret in self.SECRETS:
            self.assertNotIn(secret.split('=')[-1].split()[-1], text)
        self.assertIn('[removed]', text)
        self.assertEqual('all tests passed', reply['tail'][-1]['text'])
        self.assertEqual('shell', reply['calls'][0]['name'])

    @requirements('A2-A2', why_not_scenario=WHY_CORE)
    def test_A2_A2_messages_list_redacts_secret_shaped_text(self):
        jsonl(self.records / 'messages.jsonl', [
            {'id': 'M-1', 'ts': 1, 'role': 'agent', 'text': 'use token: ghp_ABCDEFGHIJKLMNOPQRST', 'unit_id': 'U-0001'}])
        reply = self.client('read').call('messages.list', {})
        self.assertNotIn('ghp_ABCDEFGHIJKLMNOPQRST', json.dumps(reply))
        self.assertEqual('M-1', reply['messages'][0]['id'])


class RecoveryHintTests(unittest.TestCase):
    @requirements('A2-P2', why_not_scenario=WHY_UNIT)
    def test_A2_P2_the_recovery_hint_quotes_the_root_as_one_word(self):
        for root in ('/tmp/a;touch pwned', '/tmp/$(id)', '/tmp/with space', '/tmp/plain'):
            with self.subTest(root=root):
                line = project_start.recovery_line({'parked_reason': 'service_ended'}, Path(root), 0)
                command = line.rsplit(': ', 1)[1]
                words = shlex.split(command)
                self.assertEqual(['run', 'learning-start-project-service', '--project-root', root], words)
                migration = project_start.recovery_line({'outcome': 'migration'}, Path(root), 0)
                self.assertEqual(root, shlex.split(migration.rsplit(': ', 1)[1])[-1])


class PathFreeErrorTests(unittest.TestCase):
    SECRET_PATH = '/var/empty/private-owner-folder/project'

    @requirements('A2-P3', why_not_scenario=WHY_UNIT)
    def test_A2_P3_runtime_copy_problem_carries_no_path(self):
        error = PermissionError(13, 'Permission denied', self.SECRET_PATH)
        with mock.patch.object(host_commands, 'trusted_location_problem', side_effect=error):
            problem = host_commands.runtime_copy_problem(Path('/nonexistent/copy'), Path('/nonexistent/root'))
        self.assertIsNotNone(problem)
        self.assertNotIn(self.SECRET_PATH, problem)
        self.assertNotIn('/', problem)

    @requirements('A2-P3', why_not_scenario=WHY_UNIT)
    def test_A2_P3_bytecode_launch_recording_error_carries_no_path(self):
        import bytecode_runtime
        with tempfile.TemporaryDirectory(dir=SHORT_TMP) as folder:
            copy = Path(folder) / ('a' * 64)
            (copy / '.codex' / 'orchestration').mkdir(parents=True)
            error = FileNotFoundError(2, 'No such file or directory', self.SECRET_PATH)
            with mock.patch.object(bytecode_runtime, 'runtime_digest', side_effect=error), \
                    self.assertRaises(host_commands.HostCommandError) as raised:
                host_commands.verified_launch_bytecode_digest(copy)
        self.assertNotIn(self.SECRET_PATH, str(raised.exception))
        self.assertNotIn('/', str(raised.exception))


if __name__ == '__main__':
    unittest.main()
