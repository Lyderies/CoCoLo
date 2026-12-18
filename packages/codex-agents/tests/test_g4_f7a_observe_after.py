"""H-N21: production driver entries, real account/project ledgers, synthetic providers."""
from types import SimpleNamespace
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests import test_golive_recovery as recovery_fixture
from codex_agents import container_launch, launch_journal, project_driver
from codex_agents.learning_contracts import keyed_digest, parse_bounded_json


@requirements('G4F7A-UNCERTAIN', 'G4F7A-IDENTITY', why_not_scenario=(
    'Real driver, launcher, journal, account ledger and project store; synthetic engine/provider transport, no services.'))
class ProductionObserveAfterTests(unittest.TestCase):
    def setUp(self):
        # Compose the existing ledger fixture without inheriting/rediscovering its tests.
        self.case = recovery_fixture.RealLedgerRecoveryTests(methodName='runTest')
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.observations = []

    def recover(self, *, fingerprint=None, failure=None):
        case = self.case
        case.finish_helpers()
        case.restart()
        self.assertEqual({}, case.launcher._bound, 'restart must use a new launcher')

        def account(*args, **kwargs):
            if case.driver._call.context is not None:
                return case.client(*args, **kwargs)

            def observe(provider, **options):
                self.observations.append((provider, options))
                self.assertEqual('gone', case.journal.entry(case.token)['state'])
                self.assertTrue(case.journal.custody_closed(case.token))
                self.assertNotIn(case.started.name, case.podman.containers)
                if failure is not None:
                    raise failure
                return {'records': [{'record_type': 'provider_identity',
                                     'account_fingerprint': fingerprint or case.admitted}]}
            return SimpleNamespace(observe_provider=observe)

        with mock.patch.object(project_driver, 'AccountClient', account):
            result = case.driver._settle_lost(False)
            case.clock.now += container_launch.STOP_RETRY_MAX_SECONDS
            case.driver._settle_lost(False)
        return result

    def assert_uncertain(self):
        case = self.case
        entry = case.journal.entry(case.token)
        self.assertEqual('uncertain', entry.get('identity_pending'))
        self.assertIsNone(entry.get('identity_outcome'))
        self.assertEqual(('pending', None), case.binding())
        self.assertEqual([], case.replies)
        self.assertEqual([], case.steps, 'no project settlement may be opened')
        self.assertEqual([], case.fixture.store._connection.execute(
            'SELECT run_handle FROM project_account_settlements').fetchall())
        self.assertEqual(case.before_usage, case.usage())
        self.assertEqual(('released', 'process_gone'), case.slot())
        self.assertTrue(case.capacity_requests)
        self.assertTrue(all(request.capacity_only for request in case.capacity_requests))
        # Reopening the journal proves the uncertain decision survives another service restart.
        case.journal.release()
        journal = launch_journal.LaunchJournal(case.journal.directory)
        self.addCleanup(journal.release)
        self.assertEqual('uncertain', journal.entry(case.token)['identity_pending'])

    def assert_settled(self, outcome):
        case = self.case
        entry = case.journal.entry(case.token)
        self.assertEqual('settled', entry['state'])
        self.assertEqual(outcome, entry['identity_outcome'])
        self.assertEqual(('abandoned', 'service_lost'), case.binding())
        self.assertEqual(1, len(case.replies))
        self.assertEqual([(case.fixture.scope.run_handle, 'lost')], [tuple(row) for row in
            case.fixture.store._connection.execute(
                'SELECT run_handle,release_kind FROM project_account_settlements')])
        evidence = case.ledger._connection.execute(
            "SELECT evidence FROM run_holds WHERE kind='binding' AND identity=?",
            (keyed_digest(case.fixture.key, case.fixture.scope.run_handle),)).fetchone()[0]
        self.assertEqual(None if outcome == 'admitted' else outcome,
                         parse_bounded_json(evidence.encode()).get('outcome'))
        self.assertEqual(case.before_usage, case.usage())

    def test_restart_without_before_observation_persists_uncertain(self):
        # Crash after consuming the durable before evidence but before writing a decision.
        self.case.journal.consume_identity_observation(self.case.token)
        result = self.recover()
        self.assertIn(self.case.fixture.scope.run_handle, result.pending)
        self.assertEqual([], self.observations, 'current sign-in cannot replace missing run evidence')
        self.assert_uncertain()

    def test_child_lost_without_before_observation_persists_uncertain(self):
        case = self.case
        container = case.podman.containers.pop(case.started.name)
        case.podman._end(container, 137)
        case.journal.consume_identity_observation(case.token)
        self.recover()
        self.assert_uncertain()

    def test_new_launcher_value_error_through_completion_stays_uncertain(self):
        case = self.case
        case.restart()
        entry = case.journal.entry(case.token)
        case.journal.adopt(case.token, entry['instance'])
        # _advance uses the new launcher's empty in-memory before map, so the real
        # observe_after raises ValueError; the driver must persist uncertainty.
        case.after_through_driver(case.admitted)
        self.assertEqual('uncertain', case.journal.entry(case.token)['identity_pending'])
        self.recover()
        self.assert_uncertain()

    def test_lost_child_unavailable_observation_stays_uncertain(self):
        case = self.case
        container = case.podman.containers.pop(case.started.name)
        case.podman._end(container, 137)
        self.recover(failure=OSError('synthetic provider unavailable'))
        self.assertEqual(1, len(self.observations))
        self.assert_uncertain()

    def test_recovery_mismatch_never_settles_as_admitted(self):
        self.recover(fingerprint='b2' * 32)
        self.assertEqual(1, len(self.observations))
        self.assert_settled(container_launch.IDENTITY_MISMATCH)
        self.assertIsNone(self.case.store.bound_identity('codex', 'reader'))

    def test_recovery_matching_control_settles_normally(self):
        self.recover()
        self.assertEqual(1, len(self.observations))
        self.assert_settled('admitted')

    def test_completion_mismatch_never_settles_as_admitted(self):
        self.case.after_through_driver('b2' * 32)
        self.recover()
        self.assertEqual([], self.observations, 'recorded completion decision is not observed twice')
        self.assert_settled(container_launch.IDENTITY_MISMATCH)

    def test_completion_matching_control_settles_normally(self):
        self.case.after_through_driver(self.case.admitted)
        self.recover()
        self.assertEqual([], self.observations, 'recorded completion decision is not observed twice')
        self.assert_settled('admitted')
