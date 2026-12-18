"""D1297: restart fixtures must not leave abandoned workers in the test process."""
import inspect
import threading
import time
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests import test_account_lane_restart as restart_tests


class LaneRestartThreadTests(unittest.TestCase):
    __why_not_scenario__ = 'Runs the real signature restart test suite and checks its in-process thread lifetime.'

    @requirements('GL-LANE-THREADS-L1', 'GL-LANE-THREADS-L2', 'GL-LANE-THREADS-L3')
    @unittest.skipUnless(restart_tests.SIGNATURE_WORKER, 'needs the macOS sandbox-exec policy or Linux')
    def test_signature_restart_cases_leave_no_worker_threads(self):
        self.check_suite(unittest.defaultTestLoader.loadTestsFromTestCase(restart_tests.SignatureLaneRestartTests))

    @requirements('GL-LANE-THREADS-L1', 'GL-LANE-THREADS-L2')
    @unittest.skipUnless(restart_tests.SIGNATURE_WORKER, 'needs the macOS sandbox-exec policy or Linux')
    def test_unconfirmed_execution_cleanup_leaves_no_worker_threads(self):
        self.check_suite(unittest.TestSuite([restart_tests.SignatureLaneRestartTests(
            'test_M8_an_execution_whose_child_cannot_be_proven_gone_holds_the_restart')]))

    @requirements('GL-LANE-THREADS-L4')
    @unittest.skipUnless(restart_tests.SIGNATURE_WORKER, 'needs the macOS sandbox-exec policy or Linux')
    def test_billing_restart_cases_leave_no_worker_threads(self):
        self.check_suite(unittest.defaultTestLoader.loadTestsFromTestCase(restart_tests.BillingLaneRestartTests))

    @requirements('GL-LANE-THREADS-L4')
    @unittest.skipUnless(restart_tests.SIGNATURE_WORKER, 'needs the macOS sandbox-exec policy or Linux')
    def test_billing_partial_bootstrap_cleanup_leaves_no_worker_threads(self):
        class BillingBootstrap(restart_tests.BillingLaneRestartTests):
            def setUp(self):
                with mock.patch.object(restart_tests.AccountObservationJobs, 'bootstrap', side_effect=RuntimeError('bootstrap')):
                    with self.assertRaisesRegex(RuntimeError, 'bootstrap'):
                        super().setUp()

            def runTest(self):
                self.assertTrue(any(thread.name == 'signature-fixed-worker' for thread in threading.enumerate()))
        self.check_suite(unittest.TestSuite([BillingBootstrap('runTest')]))

    @requirements('GL-LANE-THREADS-L5', 'GL-LANE-THREADS-L6', 'GL-LANE-THREADS-L7')
    def test_every_restart_case_leaves_no_worker_threads(self):
        classes = [cls for _, cls in inspect.getmembers(restart_tests, inspect.isclass)
                   if cls.__module__ == restart_tests.__name__ and issubclass(cls, unittest.TestCase)]
        self.assertTrue(classes)
        for cls in classes:
            for name in unittest.defaultTestLoader.getTestCaseNames(cls):
                with self.subTest(case=f'{cls.__name__}.{name}'):
                    self.check_suite(unittest.TestSuite([cls(name)]))

    @requirements('GL-LANE-THREADS-L5', 'GL-LANE-THREADS-L6')
    @unittest.skipUnless(restart_tests.SIGNATURE_WORKER, 'needs the macOS sandbox-exec policy or Linux')
    def test_billing_observation_bootstrap_cleanup_leaves_no_worker_threads(self):
        bootstrap = restart_tests.AccountObservationJobs.bootstrap

        def interrupted(jobs):
            bootstrap(jobs)
            raise RuntimeError('after observation bootstrap')

        class BillingBootstrap(restart_tests.BillingLaneRestartTests):
            def setUp(self):
                with mock.patch.object(restart_tests.AccountObservationJobs, 'bootstrap', interrupted):
                    with self.assertRaisesRegex(RuntimeError, 'after observation bootstrap'):
                        super().setUp()

            def runTest(self):
                self.assertTrue(any(thread.name == 'account-observation' for thread in threading.enumerate()))
        self.check_suite(unittest.TestSuite([BillingBootstrap('runTest')]))

    @requirements('GL-LANE-THREADS-L5', 'GL-LANE-THREADS-L6')
    def test_shared_cleanup_releases_all_worker_names_after_body(self):
        from codex_agents import account_ingress, account_observation_jobs, learning_store
        modules = (restart_tests.signature_worker_pool, account_observation_jobs, learning_store, account_ingress)
        names = ('signature-fixed-worker', 'account-observation', 'codex-agents-collector', 'account-ingress')
        workers = restart_tests.AbandonedWorkers(self)
        gates, threads = [], []
        try:
            for module, name in zip(modules, names):
                gate = module.threading.Event()
                thread = module.threading.Thread(target=gate.wait, name=name, daemon=True)
                gates.append(gate)
                threads.append(thread)
                thread.start()
            self.assertTrue(all(thread.is_alive() for thread in threads))
            self.assertTrue(all(not gate.is_set() for gate in gates))
            workers.stop()
            self.assertEqual([], [thread.name for thread in threads if thread.is_alive()])
        finally:
            for gate in gates:
                gate.set()
            for thread in threads:
                thread.join(5)

    def check_suite(self, suite):
        before = set(threading.enumerate())
        result = unittest.TestResult()
        suite.run(result)
        deadline = time.monotonic() + 5
        while True:
            remaining = [thread for thread in threading.enumerate()
                         if thread not in before and thread.name in {'account-observation', 'signature-fixed-worker',
                                             'codex-agents-collector', 'account-ingress'}]
            if not remaining or time.monotonic() >= deadline:
                break
            for thread in remaining:
                thread.join(max(0, deadline - time.monotonic()))
        self.assertEqual([], remaining, 'restart cases leaked service worker threads')
        self.assertTrue(result.wasSuccessful(), repr(result.errors + result.failures))
        self.assertGreater(result.testsRun, 0)
        self.assertEqual([], result.skipped)
