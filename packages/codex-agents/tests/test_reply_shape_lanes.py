"""Fail-closed controls for the release-only service replay."""
import ast
import copy
import hashlib
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from tests import test_reply_shape_live as live


def original_contract():
    tree = ast.parse(Path(live.__file__).read_text())
    # The standalone fixture context was extracted from observed(). Keep the
    # original hash for every other declaration, including all imports.
    tree.body = [node for node in tree.body if not (
        isinstance(node, ast.FunctionDef) and node.name == 'driver_context')]
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == 'LiveReplyShapeTests':
            node.body = [item for item in node.body if getattr(item, 'name', None) != 'observed']
    return hashlib.sha256(ast.dump(tree).encode()).hexdigest()


@live.requirements('RS-B-B4m-2', why_not_scenario='Inject failures into the service replay coordinator.')
class ReplayBoundaryTests(unittest.TestCase):
    def setUp(self):
        from tests import reply_lanes
        self.lanes = reply_lanes

    def test_original_recorder_groups_exclusions_and_all_five_checks_are_intact(self):
        self.assertEqual(original_contract(), 'e41221c0f47138c42f80d2c18f9f7a60f44fa7487a59c4cf5e6dd1648f8bff8d')
        a, b, c = live.DRIVERS
        self.assertEqual(self.lanes.plan(live.DRIVERS), (
            a, (b[0], b[1][:7] + b[1][8:]), (b[0], (b[1][7],)), c))
        self.assertEqual(b[1][7], 'test_project_driver')
        self.assertEqual([23, 13, 6], [len(names) for group, names in live.DRIVERS])

    def test_every_expected_test_and_its_terminal_outcome_are_required(self):
        record = dict(ids=['tests.a.T.test_x', 'tests.a.T.test_y'],
                      events=[['tests.a.T.test_x', 'ok'], ['tests.a.T.test_y', 'ok']],
                      count=2, sources={'a': 'a' * 64}, token='unique', pid=123,
                      seen={'account.test': [['x']]}, bad={}, diagnostics='', complete=True)
        def verify(candidate):
            return self.lanes.validate(candidate, record['sources'], 'unique', 123)
        self.assertEqual(verify(record), [])
        for key, value in (('ids', []), ('events', record['events'][:1]),
                           ('events', list(reversed(record['events']))),
                           ('events', [record['events'][0]] * 2), ('count', 1), ('complete', False),
                           ('pid', 124), ('token', 'stale'), ('sources', {'a': 'b' * 64}),
                           ('seen', {'account.test': [['x', 'x']]}), ('bad', []), ('extra', 1)):
            with self.subTest(field=key), self.assertRaises(ValueError):
                verify({**record, key: value})
        for outcome in ('skipped', 'unexpectedSuccess', 'failure', 'error'):
            changed = copy.deepcopy(record)
            changed['events'][0][1] = outcome
            self.assertIn('tests.a.T.test_x', str(verify(changed)))
        for malformed in (b'', b'{}{}', b'{"key":1,"key":2}', b'{"unfinished":'):
            with self.subTest(data=malformed), self.assertRaises(ValueError):
                self.lanes.decode(malformed)

    def test_missing_duplicate_and_failed_results_cannot_prove_shared_coverage(self):
        bundle = [('group', {'seen': {'op': [['x']]}, 'bad': {}}, []),
                  ('group', {'seen': {'op': [['x', 'y']]}, 'bad': {'op': [['z']]}}, ['test failure'])]
        result = self.lanes.combine(live.Recorder(), bundle)
        self.assertEqual(result.seen['op'], {('x',), ('x', 'y')})
        self.assertEqual(result.bad['op'], {('z',)})
        self.assertEqual(result.driver_failures[0][0], 'group')
        for indices in ([0, 1, 2], [0, 1, 1, 3], [0, 1, 2, 3, 4]):
            with self.subTest(indices=indices), self.assertRaises(ValueError):
                self.lanes.require_all(indices, 4)

    def test_missing_association_or_digest_reuse_with_a_different_operation_is_visible(self):
        table = self.lanes.Associations()
        table['digest'] = 'account.first'
        table['digest'] = 'account.first'
        table['digest'] = 'history.second'
        self.assertEqual(table.get('digest'), 'history.second')
        self.assertIsNone(table.get('unknown'))
        self.assertEqual(table.conflicts, [('account.first', 'history.second')])
        recorder = live.Recorder()
        with self.lanes.track(recorder) as trace, mock.patch.object(
                live.account_service.AccountService, '_billing_reply',
                lambda this: this._reply({}, result={'value': True})), mock.patch.object(
                live.account_service.AccountService, '_reply', staticmethod(lambda *a, **k: None)):
            import contextlib
            with contextlib.ExitStack() as stack:
                for patch in recorder.patches():
                    stack.enter_context(patch)
                account = live.account_service.AccountService
                account._billing_reply(account.__new__(account))
                account._reply({}, result={'value': True})
                recorder.note('account.project', {'CANARY-private': True})
        self.assertEqual(trace.missing, 1)
        self.assertEqual(trace.attributed, {'account.billing_probe': 1})
        self.assertNotIn('account.project', recorder.seen)
        self.assertNotIn('account.project', recorder.bad)

    def test_wrong_origin_and_changed_source_are_refused(self):
        pins = self.lanes.sources(('test_project_driver',))
        self.assertIn('test_project_driver', pins)
        with self.assertRaises(ValueError):
            self.lanes.check_origin(live, Path(__file__), pins['test_project_driver'])
        with self.assertRaises(ValueError):
            self.lanes.check_origin(live, Path(live.__file__), '0' * 64)

    def test_nonzero_crash_truncation_and_oversized_output_fail_closed(self):
        for program in ('raise SystemExit(7)', 'print("partial")', 'print("x" * 2000000)'):
            with self.subTest(program=program), self.assertRaises(self.lanes.LaneError):
                self.lanes.exchange([sys.executable, '-I', '-B', '-c', program],
                                    time.monotonic() + 5, limit=4096)

    def test_timeout_and_coordinator_exit_reap_owned_children_and_grandchildren(self):
        for terminate in (False, True):
            with self.subTest(terminate=terminate), tempfile.TemporaryDirectory() as directory:
                marker = Path(directory) / 'started'
                tree = ('import os, pathlib, subprocess, sys, time\n'
                        'child = subprocess.Popen([sys.executable, "-I", "-c", "import time;time.sleep(30)"], '
                        'close_fds=False)\n'
                        'pathlib.Path(sys.argv[1]).write_text(str(os.getpid()) + " " + str(child.pid))\n'
                        'time.sleep(30)')
                cmd = [sys.executable, '-I', '-B', '-c', tree, str(marker)]
                if terminate:
                    program = ('import sys,time;sys.path.insert(0,sys.argv[1]);'
                               'from tests.reply_lanes import exchange;exchange(sys.argv[2:],time.monotonic()+20)')
                    parent = subprocess.Popen([sys.executable, '-I', '-B', '-c', program,
                                               str(live.REPOSITORY_ROOT), *cmd])
                    try:
                        for _ in range(100):
                            if marker.exists() and marker.stat().st_size:
                                break
                            time.sleep(0.04)
                    finally:
                        parent.kill()
                        parent.wait(timeout=3)
                    self.assertEqual(parent.returncode, -signal.SIGKILL)
                else:
                    with self.assertRaises(self.lanes.LaneError):
                        self.lanes.exchange(cmd, time.monotonic() + 1)
                pids = list(map(int, marker.read_text().split()))
                self.assertEqual(len(pids), 2)
                for pid in pids:
                    for _ in range(100):
                        try:
                            os.kill(pid, 0)
                        except ProcessLookupError:
                            break
                        time.sleep(0.04)
                    else:
                        self.fail('owned lane descendant survived cleanup')


    def test_one_real_module_discovers_and_completes_all_ordered_cases(self):
        modules = ('test_project_orchestration',)
        group, result, issues = self.lanes.run_one('outcomes/lanes', modules, time.monotonic() + 45)
        self.assertEqual('outcomes/lanes', group)
        self.assertEqual(issues, [])
        self.assertGreater(result['count'], 0)
        self.assertTrue(all(name.startswith('tests.test_project_orchestration.') for name in result['ids']))
        self.assertEqual(result['ids'], [name for name, _ in result['events']])

    def test_duplicate_missing_or_wrong_module_cannot_supply_replay_results(self):
        expected = ('test_a', 'test_b')
        for ids in (['tests.test_a.T.test_x'], ['tests.test_a.T.test_x', 'tests.test_c.T.test_z'],
                    ['tests.test_b.T.test_x', 'tests.test_a.T.test_z']):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.lanes.check_modules(expected, ids)

    def test_incomplete_proof_invalidates_even_individual_outer_selectors(self):
        from tests.reply_lanes import replay
        failure = self.lanes.LaneError('no terminal record')
        with mock.patch.object(self.lanes, 'run_one', side_effect=failure) as run:
            with self.assertRaisesRegex(self.lanes.LaneError, 'no terminal record'):
                replay(live)
            self.assertEqual(run.call_count, 4)
        methods = unittest.defaultTestLoader.getTestCaseNames(live.LiveReplyShapeTests)
        self.assertEqual(len(methods), 5)
        with mock.patch.object(live.LiveReplyShapeTests, 'recorder', None), \
                mock.patch.object(self.lanes, 'run_one', side_effect=failure) as run:
            for name in methods:
                with self.subTest(name=name), self.assertRaises(self.lanes.LaneError):
                    getattr(live.LiveReplyShapeTests(name), name)()
            self.assertEqual(run.call_count, 4)

    def test_coordinator_accepts_all_lanes_once_and_retains_original_group_failures(self):
        from tests.reply_lanes import replay
        def fake(group, modules, deadline):
            issues = ['nested check failed'] if modules == ('test_project_driver',) else []
            return group, {'seen': {'op': [[modules[0]]]}, 'bad': {}}, issues
        with mock.patch.object(self.lanes, 'run_one', side_effect=fake) as run:
            recorder = replay(live)
        self.assertEqual(run.call_count, 4)
        self.assertEqual(len({call.args[2] for call in run.call_args_list}), 1)
        self.assertEqual(len(recorder.seen['op']), 4)
        self.assertEqual([name for name, _ in recorder.driver_failures], ['outcomes/lanes'])

    def test_equal_digest_or_compatible_shape_cannot_move_an_observation(self):
        from tests.reply_provenance import Proof
        proof = Proof()
        proof.active = self
        proof.register('account', 'd', 'account.first')
        proof.register('history', 'd', 'history.second')
        self.assertTrue(proof.errors)
        for service, op in [('history', 'account.first'), ('account', 'account.other')]:
            with self.subTest(service=service, op=op):
                proof = Proof()
                proof.active = self
                proof.register('account', 'd', 'account.first')
                proof.observe(service, 'd', op, {'identical': True})
                self.assertTrue(proof.errors)
        proof = Proof()
        proof.active = self
        proof.register('account', 'd', 'account.first')
        proof.active = unittest.TestCase()
        proof.observe('account', 'd', 'account.first', {'identical': True})
        self.assertTrue(proof.errors)

    def test_frame_requires_one_exact_direct_call_and_no_registered_or_billing_mapping(self):
        from tests.reply_provenance import Proof, FRAME
        from tests import test_account_api as api
        case = api.AccountApiTests(FRAME.split('.')[-1])
        case.projects = ['prj_' + 'a' * 32]
        request = case.request('account.owner_public_key', identity='r' * 160)
        labels = dict(request_id=request.request_id, project_id=request.project_id,
                      runtime_digest=request.runtime_digest, request_digest=api.account_request_digest(request))
        result = dict.fromkeys(('fingerprint', 'last_replaced_at_ms', 'public_key',
                                'replacements', 'sequence', 'state'), 1)
        code = getattr(case, case._testMethodName).__code__
        for change in ('registered', 'billing', 'caller', 'digest', 'fields', 'other', 'duplicate', 'absent', 'ok'):
            with self.subTest(change=change):
                proof = Proof()
                proof.active = case if change != 'other' else self
                if change == 'registered':
                    proof.register('account', labels['request_digest'], request.operation)
                for _ in range({'duplicate': 2, 'absent': 0}.get(change, 1)):
                    proof.frame({**labels, 'request_digest': 'other'} if change == 'digest' else labels,
                                None if change == 'caller' else code,
                                'account.billing_probe' if change == 'billing' else None,
                                {} if change == 'fields' else result)
                if change == 'ok':
                    proof.require_frame([FRAME], True)
                    self.assertEqual(proof.frames, 1)
                    self.assertFalse(proof.errors)
                else:
                    with self.assertRaises(ValueError):
                        proof.require_frame([FRAME], True)
        with self.assertRaises(ValueError):
            Proof().require_frame([], True)

    def test_real_frame_is_separate_from_real_owner_responses(self):
        group, report, issues = self.lanes.run_one('account/history', ('test_account_api',), time.monotonic() + 60)
        self.assertEqual(issues, [])
        self.assertEqual(report['proof']['frames'], 1)
        self.assertEqual(report['proof']['unexplained'], 0)
        self.assertTrue(report['seen']['account.owner_public_key'])
        self.assertGreater(report['proof']['real'], 0)
        self.assertEqual(group, 'account/history')
