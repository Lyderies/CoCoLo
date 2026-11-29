"""S40 round 3 (decision 748): stored results keep legacy usage values; new writes are strict.

Moved verbatim out of test_s40_standard: these tests start processes through the project QA fixtures, so they are scenario layer.
"""
import json
import unittest
from pathlib import Path
from unittest import mock

from test_framework import requirements

# -- Round 3 (decision 739): stored results keep legacy usage values; new writes are strict --

LEGACY_USAGE = {'latency_ms': 0.5}


def _old_writer(original):
    """publish_result as a 0.8.x writer ran it: usage was checked as any non-negative number."""
    from codex_agents import contracts, result_contracts

    def lenient(result, *, assignment, **_):
        contracts.validate_result({**result, 'usage': None}, assignment=assignment)
        return dict(result)

    def publish(store, *args, **kwargs):
        with mock.patch.object(result_contracts, 'validate_result', lenient):
            return original(store, *args, **kwargs)
    return publish


class StoredLegacyUsageTests(unittest.TestCase):
    """STD-33: a result an older version stored with `latency_ms: 0.5` is still read and settled after an upgrade."""
    __why_not_scenario__ = 'In-process project stores and real stored-read callers; the reader clients are faked.'

    def setUp(self):
        from codex_agents.project_history import ProjectHistory
        from tests import test_project_operational_qa as qa, test_project_worker_result as worker
        patches = []
        for module in (worker, qa):
            original = module.result
            patches.append(mock.patch.object(module, 'result', side_effect=lambda original=original: {
                **original(), 'usage': dict(LEGACY_USAGE)}))
        patches.append(mock.patch.object(ProjectHistory, 'publish_result', _old_writer(ProjectHistory.publish_result)))
        for item in patches:
            item.start()
        try:
            # The fixture's admit_host_result runs unpatched: project_history._admit_host_result is a stored read.
            self.pair = qa.ProjectOperationalQATests(methodName='runTest')
            self.pair.setUp()
        finally:
            for item in patches:
                item.stop()
        self.addCleanup(self.pair.doCleanups)
        worker_fixture = self.pair.worker
        self.binding, self.store = worker_fixture.binding, worker_fixture.store
        self.assignment = worker_fixture.fixture.assigned
        self.body = self.store.read_result(self.binding)
        self.assertEqual(0.5, json.loads(self.body)['usage']['latency_ms'])
        self.terminal = json.loads(self.store.record(worker_fixture.delivery.record_id).content)
        self.reference = {'terminal_record_id': worker_fixture.delivery.record_id,
                          'result_digest': worker_fixture.delivery.result_digest}

    @requirements('STD-33')
    def test_project_history_admits_the_stored_legacy_result(self):
        self.assertTrue(self.pair.worker_digest)  # project_history._admit_host_result, run in setUp
        self.assertTrue(self.pair.verifier_digest)

    @requirements('STD-33')
    def test_operational_qa_reads_and_settles_the_stored_legacy_results(self):
        scope = self.pair.call()  # project_operational_qa.operational_qa_inputs
        self.assertEqual(self.pair.worker_digest, scope['worker']['host_outcome_digest'])
        report = {'deterministic_checks': [{'check_id': 'tests', 'passed': True, 'evidence_digest': 'a' * 64}],
                  'security_checks': [{'check_id': 'security', 'passed': True, 'evidence_digest': 'b' * 64}],
                  'observed_at_ms': self.pair.fixture.base.stamp}
        receipt = self.store.issue_operational_check_receipt(self.pair.context, self.pair.worker_digest,
            self.pair.verifier_digest, report, request_id='s40-legacy', before_commit=lambda: None)['check_receipt']
        summary = self.store.commit_operational_qa(self.pair.context, self.pair.worker_digest,
            self.pair.verifier_digest, receipt, before_commit=lambda: None)  # project_qa_commit
        self.assertIn('accepted', summary)

    def _readers(self):
        """Fake reader clients over the real store: they return exactly the stored bytes and records."""
        import types
        store, binding = self.store, self.binding
        reference, terminal = self.reference, self.terminal
        worker = self.pair.worker_context

        class History:
            def __init__(self, *args, **kwargs):
                pass

            def worker_input(self, digest):
                return {'worker': worker.snapshot()[1], 'reference': reference}

            def verification_worker_reference(self, bound, digest):
                return reference

            def read_record(self, record_id):
                return {'record': terminal, 'metadata': {'source': 'host'}}

        class Reader:
            def __init__(self, *args, **kwargs):
                pass

            def read_result(self, bound, digest=None):
                return store.read_result(bound)
        return History, Reader, types.SimpleNamespace(project_id=binding.project_id,
            runtime_digest=binding.runtime_digest, matches_attempt=lambda bound: True)

    @requirements('STD-33')
    def test_the_project_driver_reads_the_stored_legacy_worker_result(self):
        import types
        from codex_agents import history_api, project_driver, result_read_api
        History, Reader, scope = self._readers()
        driver = types.SimpleNamespace(_call=types.SimpleNamespace(), _history_endpoint=Path('/private/tmp/s40.sock'),
                                       _scope=scope)
        with mock.patch.object(history_api, 'HistoryClient', History), \
                mock.patch.object(result_read_api, 'ResultReadClient', Reader):
            worker, result = project_driver.RunDriver._read_worker_result(
                driver, self.binding.orchestration_handle, self.pair.worker_digest, object())
        self.assertEqual(0.5, result['usage']['latency_ms'])
        self.assertEqual(self.binding, worker.binding)

    @requirements('STD-33')
    def test_verifier_preparation_reads_the_stored_legacy_worker_result(self):
        import types
        from codex_agents import codex_preparation
        History, Reader, scope = self._readers()
        worker = types.SimpleNamespace(binding=self.binding, assignment=self.assignment)
        prospective = types.SimpleNamespace(worker=worker, scope=scope,
            orchestration_handle=self.binding.orchestration_handle,
            task={'family': 'verification', 'verification_for_outcome': self.pair.worker_digest})
        with mock.patch.object(codex_preparation, 'HistoryClient', History), \
                mock.patch.object(codex_preparation, 'ResultReadClient', Reader):
            result = codex_preparation._worker_input(prospective, '/private/tmp/s40.sock')
        self.assertEqual(0.5, result['usage']['latency_ms'])

    @requirements('STD-33')
    def test_the_original_open_scope_reads_the_stored_legacy_worker_result(self):
        import types
        from codex_agents import project_open_scope
        worker = types.SimpleNamespace(binding=self.binding, assignment=self.assignment)

        class Context:
            @classmethod
            def from_snapshot(cls, value):
                return context

            def snapshot(self):
                return None, None
        context = Context()
        context.worker = worker
        proof = {'facts': {'worker': {'terminal_record_id': self.reference['terminal_record_id']}}}
        with mock.patch.object(project_open_scope, 'OpenScopeContext', Context), \
                mock.patch.object(project_open_scope, 'current_open_scope', return_value=proof):
            self.assertEqual(proof, project_open_scope.original_open_scope(self.store, context, before_reply=lambda: None))

    @requirements('STD-33')
    def test_a_new_write_with_a_fractional_count_is_refused_with_invalid_usage(self):
        from codex_agents import bridge, contracts, result_contracts
        from codex_agents.history_contracts import HistoryError
        legacy = json.loads(self.body)
        with self.assertRaises(contracts.ResultContractError) as raised:
            contracts.validate_result(legacy, assignment=self.assignment)
        self.assertEqual('invalid_usage', raised.exception.reason_code)
        self.assertEqual('invalid_usage', bridge._unrecordable(legacy, self.assignment)[1])
        with self.assertRaises(HistoryError):
            result_contracts.checked_result_body(self.body, self.assignment, self.terminal)
        # A stored read keeps every other usage rule.
        contracts.validate_result(legacy, assignment=self.assignment, stored=True)
        for value in (-1, True, '1', float('inf')):
            with self.subTest(value=value), self.assertRaises(contracts.ResultContractError) as raised:
                contracts.validate_result({**legacy, 'usage': {'latency_ms': value}}, assignment=self.assignment,
                                          stored=True)
            self.assertEqual('invalid_usage', raised.exception.reason_code)


if __name__ == '__main__':
    unittest.main()
