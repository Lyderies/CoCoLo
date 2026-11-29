"""CAND1-QA-1: the QA read of a close after an update uses the scope recorded at the orchestration's open."""
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests import test_s37_r8b_close_after_update as base
from codex_agents import client_runtime

QA = {'not_accepted_reasons': ['x']}


class CloseQaScopeTests(base.CloseAfterUpdateTests):
    @requirements('CAND1-QA-1')
    def test_CAND1_QA_1_a_close_after_update_reads_qa_under_the_recorded_scope(self):
        self.update()
        asked = []

        class History:
            def __init__(self, endpoint, project_id, runtime_digest, **kwargs):
                self.runtime_digest = runtime_digest
                asked.append(runtime_digest)

            def orchestration_report(self, orchestration_id):
                # Only the scope the orchestration was opened under can read its report.
                return {'qa': QA} if self.runtime_digest == base.A else {}
        with self.transport([base.A]), mock.patch.object(client_runtime, 'HistoryClient', History):
            result = self.cli()
        self.assertTrue(result['opened_before_update'])
        self.assertEqual([base.A], asked)
        self.assertEqual(QA, result.get('qa'))

    @requirements('CAND1-QA-1')
    def test_CAND1_QA_1_a_close_without_an_update_still_reads_under_the_current_scope(self):
        asked = []

        class History:
            def __init__(self, endpoint, project_id, runtime_digest, **kwargs):
                asked.append(runtime_digest)

            def orchestration_report(self, orchestration_id):
                return {'qa': QA}
        with self.transport([]), mock.patch.object(client_runtime, 'HistoryClient', History):
            result = self.cli()
        self.assertNotIn('opened_before_update', result)
        self.assertEqual([base.A], asked)
        self.assertEqual(QA, result.get('qa'))


def load_tests(loader, tests, pattern):
    """Only this module's own tests: the inherited ones run in their own module."""
    suite = unittest.TestSuite()
    for name in loader.getTestCaseNames(CloseQaScopeTests):
        if name in CloseQaScopeTests.__dict__:
            suite.addTest(CloseQaScopeTests(name))
    return suite


if __name__ == '__main__':
    unittest.main()
