"""R4 regressions on disposable stores and in-process collector dispatch; no sockets."""
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import learning_source_image, refusal_steps
from codex_agents.account_claim_contracts import ClaimError
from codex_agents.history_contracts import HistoryError
from codex_agents.learning_store import CollectorServer, CRASHED_CLAIM_GRACE_MS
from tests import test_active_run_capacity as capacity
from tests import test_learning_source_image as source_image
from tests.test_bridge import BridgeTestCase, PARENT_GRANT, cli
from codex_agents.learning_engine import installed_execution_configuration


class RouteStaleTests(unittest.TestCase):
    @requirements('S37-R4a', why_not_scenario='CLI comparison with two installed execution digests, no service effects.')
    def test_preinstall_route_names_route_stale_and_route_again(self):
        before = {'provider': 'codex', 'dispatch': 'host', 'execution_configuration': {'package_digest': 'a' * 64}}
        after = deepcopy(before)
        after['execution_configuration']['package_digest'] = 'b' * 64
        args = SimpleNamespace(command='learning-open-host-run', host_client=None, project_root=Path('/tmp'),
            task='task', route='route', assignment='assignment', parent_grant=None, fallback_receipt=None)
        out = io.StringIO()
        with mock.patch.object(cli, 'build_parser') as parser, \
                mock.patch.object(cli, '_require_protected_runtime'), mock.patch.object(cli, '_require_own_roots'), \
                mock.patch.object(cli, '_json_input', side_effect=[{}, before, {}, None]), \
                mock.patch.object(cli, 'validate_assignment'), mock.patch.object(cli, 'load_effective_policy'), \
                mock.patch.object(cli, '_installed_route', return_value=after), contextlib.redirect_stdout(out):
            parser.return_value.parse_args.return_value = args
            self.assertEqual(2, cli.main())
        reply = json.loads(out.getvalue())
        self.assertEqual('route_stale', reply.get('reason_code'), reply)
        self.assertIn('route again', reply['error'].lower())
        self.assertIn('route again', reply['next_step'].lower())
        self.assertNotIn('input validation failed', reply['error'])
        self.assertNotIn('a' * 64, out.getvalue())

    @requirements('S37-R4a', why_not_scenario='An install change must refuse even when advisory provider selection also changes.')
    def test_preinstall_route_cannot_hide_behind_provider_refresh(self):
        before = {'provider': 'codex', 'dispatch': 'host', 'execution_configuration': {'package_digest': 'a' * 64}}
        after = {'provider': 'claude', 'dispatch': 'bridge', 'execution_configuration': {'package_digest': 'b' * 64}}
        args = SimpleNamespace(command='learning-open-host-run', host_client=None, project_root=Path('/tmp'),
            task='task', route='route', assignment='assignment', parent_grant=None, fallback_receipt=None)
        out = io.StringIO()
        with mock.patch.object(cli, 'build_parser') as parser, \
                mock.patch.object(cli, '_require_protected_runtime'), mock.patch.object(cli, '_require_own_roots'), \
                mock.patch.object(cli, '_json_input', side_effect=[{}, before, {}, None]), \
                mock.patch.object(cli, 'validate_assignment'), mock.patch.object(cli, 'load_effective_policy'), \
                mock.patch.object(cli, '_refuse_uncommitted_read_paths'), \
                mock.patch.object(cli, '_start_project_host', side_effect=AssertionError('stale route reached host start')), \
                mock.patch.object(cli, '_installed_route', return_value=after), contextlib.redirect_stdout(out):
            parser.return_value.parse_args.return_value = args
            self.assertEqual(2, cli.main())
        self.assertEqual('route_stale', json.loads(out.getvalue()).get('reason_code'))

    @requirements('S37-R4a', why_not_scenario='Real installed artifact snapshots before and after a disposable bundle refresh.')
    def test_real_package_artifact_refresh_invalidates_the_saved_route(self):
        case = BridgeTestCase()
        case.setUp()
        self.addCleanup(lambda: self.assertTrue(case.doCleanups()))
        self.addCleanup(case.tearDown)
        before = case.bridged_route('codex')
        changed = case.bundle / '.codex/orchestration/cli.py'
        changed.write_bytes(changed.read_bytes() + b'\n# disposable next install\n')
        after = deepcopy(before)
        after['execution_configuration'] = installed_execution_configuration(
            case.bundle, after, client_capability=case.clients['bridge-v1'])
        self.assertNotEqual(before['execution_configuration']['package_digest'],
                            after['execution_configuration']['package_digest'])
        args = SimpleNamespace(command='learning-open-host-run', host_client=None, project_root=case.project,
            task='task', route='route', assignment='assignment', parent_grant=None, fallback_receipt=None)
        out = io.StringIO()
        with mock.patch.object(cli, 'build_parser') as parser, \
                mock.patch.object(cli, '_require_protected_runtime'), mock.patch.object(cli, '_require_own_roots'), \
                mock.patch.object(cli, '_json_input', side_effect=[case.task(), before, case.assignment_for(before), PARENT_GRANT]), \
                mock.patch.object(cli, '_refuse_uncommitted_read_paths'), mock.patch.object(cli, 'load_effective_policy'), \
                mock.patch.object(cli, '_installed_route', return_value=after), contextlib.redirect_stdout(out):
            parser.return_value.parse_args.return_value = args
            self.assertEqual(2, cli.main())
        reply = json.loads(out.getvalue())
        self.assertEqual('route_stale', reply.get('reason_code'), reply)
        self.assertIn('route again', reply['error'])

    @requirements('S37-R4a', why_not_scenario='Fixed refusal text contract.')
    def test_route_stale_next_step_is_specific(self):
        self.assertIn('route again', refusal_steps.next_step('route_stale').lower())


class DrainAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.case = capacity.ActiveRunCapacityTests()
        self.case.setUp()
        self.addCleanup(lambda: self.assertTrue(self.case.doCleanups()))
        self.ledger = self.case.ledger
        self.server = CollectorServer(self.ledger)

    def stop_request(self, digest=None):
        return {'protocol': 1, 'op': 'shutdown_if_drained', **({} if digest is None else {'runtime_digest': digest})}

    @requirements('S37-R4b', why_not_scenario='Real crashed row with independently patched account clocks.')
    def test_drained_uses_account_clock_for_crashed_claim(self):
        self.case.case.claim()
        row = self.case.rows()[0]
        wall = row['deadline_at_ms'] + CRASHED_CLAIM_GRACE_MS + 1
        monotonic = row['execution_deadline_ns'] + CRASHED_CLAIM_GRACE_MS * 1_000_000 + 1
        with mock.patch.object(self.ledger, '_clock_ms', return_value=wall), \
                mock.patch.object(self.ledger, '_capacity_clock_reference', return_value=monotonic) as clock:
            self.assertTrue(self.ledger.drained(children_only=True))
            self.assertTrue(self.ledger.drained())
            self.assertEqual(2, clock.call_count)
        self.assertIsNone(self.case.rows()[0]['released_at_ms'])

    @requirements('S37-R4b', why_not_scenario='Read-only update check uses the same validated capacity-clock source.')
    def test_update_check_uses_account_clock(self):
        with mock.patch.object(type(self.ledger), '_capacity_clock_reference', return_value=123456) as clock:
            self.assertFalse(cli._update_check_children(self.ledger.state.database))
            clock.assert_called_once_with()

    @requirements('S37-R4b', why_not_scenario='Unavailable account clock must never authorize drain.')
    def test_unavailable_account_clock_refuses_drain(self):
        with mock.patch.object(self.ledger, '_capacity_clock_reference', side_effect=ClaimError('claim_unavailable')):
            self.assertFalse(self.ledger.drained())
            self.assertEqual({'ok': False, 'code': 'collector_busy'}, self.server._dispatch(self.stop_request()))
        self.assertFalse(self.server._stop.is_set())

    @requirements('S37-R4c', why_not_scenario='A real claim competes at the drain/stop boundary without a socket.')
    def test_one_lock_covers_drain_stop_and_later_admission(self):
        attempt = self.case.new_attempt()
        attempting, finished = threading.Event(), threading.Event()
        results, errors, held = [], [], []
        original = self.ledger.drained

        def claim():
            attempting.set()
            try:
                results.append(self.case.claim(attempt, 'drain-race'))
            except ClaimError as error:
                errors.append(error.reason_code)
            finally:
                finished.set()

        worker = threading.Thread(target=claim)

        def drained(**kwargs):
            value = original(**kwargs)
            held.append(self.ledger._lock._is_owned())
            worker.start()
            self.assertTrue(attempting.wait(3))
            if not held[-1]:
                self.assertTrue(finished.wait(3))
            return value

        with mock.patch.object(self.ledger, 'drained', side_effect=drained):
            reply = self.server._dispatch(self.stop_request())
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual([True], held, 'drain released the admission lock before stop')
        self.assertEqual({'ok': True}, reply)
        self.assertTrue(self.server._stop.is_set())
        self.assertEqual([], results)
        self.assertEqual(['claim_unavailable'], errors)
        self.assertEqual([], self.case.rows())
        with self.assertRaisesRegex(ClaimError, 'claim_unavailable'):
            self.case.claim(attempt, 'after-stop')

    @requirements('S37-R4c', why_not_scenario='A claim prepared before drain still rechecks admission at final commit.')
    def test_prepared_claim_cannot_commit_after_stop(self):
        attempt = self.case.new_attempt()
        project, launch = attempt
        from codex_agents.learning_store import COLLECTOR_RUNTIME_DIGEST
        context, known, reason, provider = self.ledger._claim_preflight(
            project, runtime_digest=COLLECTOR_RUNTIME_DIGEST, caller_scope='a' * 64,
            request_id='prepared-before-drain', launch=launch)
        self.assertIsNone(known)
        self.assertIsNone(reason)
        prepared = self.ledger._prepare_attestations(project, provider)
        self.assertEqual({'ok': True}, self.server._dispatch(self.stop_request()))
        with self.assertRaisesRegex(ClaimError, 'claim_unavailable'):
            self.ledger._claim_commit(context, prepared, reason)
        self.assertEqual([], self.case.rows())

    @requirements('S37-R4c', why_not_scenario='Foreign-runtime envelope through real dispatcher with active capacity.')
    def test_foreign_callers_cannot_stop_an_active_claim(self):
        self.case.case.claim()
        for digest in (None, 'f' * 64):
            with self.subTest(digest=digest):
                self.assertEqual({'ok': False, 'code': 'collector_busy'},
                                 self.server._dispatch(self.stop_request(digest)))
                self.assertFalse(self.server._stop.is_set())
        self.assertEqual(1, len(self.case.rows()))


class SourceImageClockTests(unittest.TestCase):
    @requirements('S37-R4b', why_not_scenario='Source-image boundary retains its fixed refusal on clock failure.')
    def test_unavailable_account_clock_refuses_capture(self):
        case = source_image.LearningSourceImageTests()
        case.setUp()
        self.addCleanup(lambda: self.assertTrue(case.doCleanups()))
        with mock.patch.object(case.source, '_capacity_clock_reference', side_effect=ClaimError('claim_unavailable')):
            with self.assertRaises(HistoryError) as caught:
                case.capture()
        self.assertEqual('history_unavailable', caught.exception.reason_code)


    @requirements('S37-R4b', why_not_scenario='Real source-image capture observes all drained decisions at account clock seam.')
    def test_capture_and_revalidation_use_account_clock(self):
        case = source_image.LearningSourceImageTests()
        case.setUp()
        self.addCleanup(lambda: self.assertTrue(case.doCleanups()))
        with mock.patch.object(case.source, '_capacity_clock_reference', return_value=123456) as clock, \
                mock.patch.object(learning_source_image, '_drained', wraps=learning_source_image._drained) as drained:
            case.capture()
        self.assertGreaterEqual(drained.call_count, 3)
        self.assertEqual(drained.call_count, clock.call_count)
        for call in drained.call_args_list:
            self.assertEqual(123456, call.args[2])
