"""Audit A4-D (project driver, live review path): docs/requirements/audit-a4d/REQUIREMENTS.md.

A clean stop is reported only after a complete lost-run sweep with nothing pending (A4D-1); a usage cutoff resend waits
for the original preparation's confirmed retirement, also across a restart (A4D-2); a usage cancel with no recovery is
refused (A4D-3); one usage entry's failure never stops the host step, a resend reservation is durable before it shows,
and the review record is written only after finish verified the stage bindings (A4D-4).
"""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import launch_journal, project_driver
from tests import test_review_runner as review_base

WHY = ('The production driver methods on an in-memory driver with a real launch journal or usage journal in a '
       'disposable folder; no service, socket or provider process.')
HANDLE = 'hrn_' + 'a' * 48
OTHER = 'hrn_' + 'b' * 48


def _folder(test):
    temporary = tempfile.TemporaryDirectory()
    test.addCleanup(temporary.cleanup)
    folder = Path(temporary.name) / 'launches'
    folder.mkdir(mode=0o700)
    return folder


def _intent(journal, handle=HANDLE):
    token = launch_journal.new_process_token()
    journal.process_intent(token, run_handle=handle, attempt=1, host_client='codex-host-v1',
                           lease={'run_handle': handle}, identity_digest='c' * 64, claim_request_id='claim-' + handle[-4:],
                           storage_evidence=b'{}', workspace=None)
    return token


def _bare_driver(journal):
    """The fields settle_on_exit and _settle_lost read, with nothing else of a service."""
    driver = object.__new__(project_driver.RunDriver)
    driver._journal = journal
    driver._containers = driver._recovery = driver._memory = driver._removal_pool = None
    driver._usage_executor = driver._usage_reader = None
    driver._sweeper, driver._executor = ThreadPoolExecutor(1), ThreadPoolExecutor(1)
    driver._call = SimpleNamespace()
    driver._settled_retry, driver._settled_checked = {}, frozenset()
    driver._earlier_admitted, driver._fenced, driver._intent_fences = {}, {}, {}
    driver._remove_workspace = lambda workspace: True
    driver._preamble, driver._owner_name = None, 'test-audit-a4d'
    driver._clock = time.monotonic
    return driver


class CleanStopTests(unittest.TestCase):
    """A4D-1 (F1, HIGH): a clean stop only after a complete sweep with nothing pending and nothing held."""

    def journal(self, folder):
        journal = launch_journal.LaunchJournal(folder)
        self.addCleanup(journal.release)
        return journal

    @requirements('A4D-1', why_not_scenario=WHY)
    def test_an_unreadable_journal_entry_is_not_a_clean_stop(self):
        folder = _folder(self)
        unreadable = folder / ('brg_' + 'e' * 32 + '.json')
        unreadable.write_bytes(b'not json')
        os.chmod(unreadable, 0o600)
        driver = _bare_driver(self.journal(folder))
        swept = driver._settle_lost(True)
        self.assertIs(False, swept.complete)
        self.assertFalse(driver.settle_on_exit())

    @requirements('A4D-1', why_not_scenario=WHY)
    def test_this_instances_leftover_process_intent_is_held_not_a_clean_stop(self):
        folder = _folder(self)
        journal = self.journal(folder)
        _intent(journal)  # a failed _forget_intent, or a hand-over whose claim had no answer
        driver = _bare_driver(journal)
        swept = driver._settle_lost(True)
        self.assertIn(HANDLE, swept.pending)
        self.assertEqual(('codex-host-v1', 'held'), swept[HANDLE])
        self.assertFalse(driver.settle_on_exit())
        # The intent is left for the next service, unchanged.
        later = self.journal(folder)
        self.assertEqual(['intent'], [entry['state'] for entry in later.entries()])

    def older_intent(self, folder):
        older = launch_journal.LaunchJournal(folder)
        _intent(older)
        older.release()  # its service stopped: its lock is free
        return self.journal(folder)

    @requirements('A4D-1', why_not_scenario=WHY)
    def test_an_older_intent_that_settles_to_nothing_known_is_not_a_clean_stop(self):
        driver = _bare_driver(self.older_intent(_folder(self)))
        swept = driver._settle_lost(True)
        self.assertIn(HANDLE, swept.pending)
        self.assertFalse(driver.settle_on_exit())

    @requirements('A4D-1', why_not_scenario=WHY)
    def test_an_older_intent_whose_settlement_meets_an_account_error_is_not_a_clean_stop(self):
        driver = _bare_driver(self.older_intent(_folder(self)))
        driver._settle_intent = mock.Mock(side_effect=project_driver.AccountError('account_unavailable'))
        self.assertFalse(driver.settle_on_exit())
        driver._settle_intent.assert_called()

    @requirements('A4D-1', why_not_scenario=WHY)
    def test_an_empty_mapping_is_clean_only_when_the_sweep_reached_every_entry(self):
        folder = _folder(self)
        older = launch_journal.LaunchJournal(folder)
        for handle in (HANDLE, OTHER):
            token = _intent(older, handle)
            older._write(token, {**older.entry(token), 'state': 'settled', 'outcome': 'fenced',
                                 'settled_at_ms': int(time.time() * 1000)})  # recent: not pruned
        older.release()
        with mock.patch.object(launch_journal, 'MAX_ENTRIES', 1):
            driver = _bare_driver(self.journal(folder))
            swept = driver._settle_lost(True)
            self.assertEqual({}, dict(swept))
            self.assertIs(False, swept.complete)  # one listing saw one of the two entries
            self.assertFalse(driver.settle_on_exit())
        driver = _bare_driver(self.journal(folder))
        self.assertTrue(driver.settle_on_exit())  # every entry seen, nothing pending, nothing held
        # A result that does not say it is complete (a plain mapping) is never a clean stop.
        driver = _bare_driver(self.journal(folder))
        driver._settle_lost = lambda own: {}
        self.assertFalse(driver.settle_on_exit())


def _retiring_run(prepared='prep-1'):
    return project_driver._Run(
        key=(HANDLE, 1), scope=None, host_client='owner-1', run_id='run', inputs_digest='0' * 64,
        prospective=SimpleNamespace(task={'id': 't', 'routing_evidence_refs': []}, assignment={'attempt': 1},
                                    route={'provider': 'provider-a'}, parent_grant={},
                                    orchestration_handle='orc_' + 'b' * 48),
        state='retiring', prepared=prepared, usage_cutoff=True, binding='binding-1', released_at=0.0)


class _Preparation:
    """The preparation lane's snapshot and retire, with the state each test sets."""

    def __init__(self, state):
        self.state, self.retired = state, []

    def snapshot(self, handle):
        return {'state': self.state, 'reason_code': None}

    def retire(self, handle):
        if self.state not in {'cleaned', 'failed'}:
            raise RuntimeError('preparation_busy')
        self.retired.append(handle)

    def retry_cleanup(self, handle):
        pass


def _usage_driver(test, clock, preparation):
    driver = object.__new__(project_driver.RunDriver)
    driver._usage, driver._runs = {}, {}
    driver._wall_clock = lambda: clock[0]
    driver._clock = time.monotonic
    driver._usage_executor, driver._usage_reader = mock.Mock(), None
    driver._executor = mock.Mock()
    driver._runtime = SimpleNamespace(persistence=None)
    driver._preparation = preparation
    driver._memory = None
    driver._dispatch = mock.Mock()
    driver._retired, driver._forgetting, driver._record_due = {}, {}, {}
    driver._giving_back, driver._cleanup_retry = [], {}
    temporary = tempfile.TemporaryDirectory()
    test.addCleanup(temporary.cleanup)
    driver._usage_path = Path(temporary.name) / 'usage-recovery.json'
    driver._scope = SimpleNamespace(project_id='project')
    return driver


def _due(driver, clock):
    """The account's own reset has passed for the cutoff recovery: only the cleanup gate is left."""
    entry = driver._usage[HANDLE]
    entry['recovery'].reset_at_ms, entry['reset_source'] = clock[0], 'account'
    return entry


class CutoffRetirementGateTests(unittest.TestCase):
    """A4D-2 (F2, MED): a cutoff resend waits for the original preparation's confirmed retirement."""

    @requirements('A4D-2', why_not_scenario=WHY)
    def test_an_unknown_cleanup_never_authorises_a_resend_until_the_preparation_is_retired(self):
        clock = [10_000_000]
        preparation = _Preparation('unknown')
        driver = _usage_driver(self, clock, preparation)
        driver._advance(_retiring_run())
        self.assertIn(HANDLE, driver._usage)
        self.assertEqual(['prep-1'], driver._giving_back)
        _due(driver, clock)
        for _ in range(3):
            driver._step_usage()
            clock[0] += project_driver.USAGE_RETRY_MIN_MS
        driver._usage_executor.submit.assert_not_called()
        self.assertEqual('usage_exhausted', driver._usage[HANDLE]['recovery'].state)
        # The given-back preparation is observed clean and retired: the gate opens, durably.
        preparation.state = 'cleaned'
        driver._retire_given_back()
        self.assertEqual(['prep-1'], preparation.retired)
        stored = json.loads(driver._usage_path.read_text())['requests'][HANDLE]
        self.assertEqual(([HANDLE, 1], True), (stored['cut'], stored['cut_retired']))
        driver._step_usage()
        driver._usage_executor.submit.assert_called_once()
        self.assertEqual('resending', driver._usage[HANDLE]['recovery'].state)

    @requirements('A4D-2', why_not_scenario=WHY)
    def test_a_cleaned_preparation_authorises_the_resend(self):
        clock = [10_000_000]
        preparation = _Preparation('cleaned')
        driver = _usage_driver(self, clock, preparation)
        driver._advance(_retiring_run())
        self.assertEqual(['prep-1'], preparation.retired)
        _due(driver, clock)
        driver._step_usage()
        driver._usage_executor.submit.assert_called_once()

    def restarted(self, driver, clock):
        again = _usage_driver(self, clock, _Preparation('unknown'))
        again._usage_path, again._scope = driver._usage_path, driver._scope
        again._load_usage()
        return again

    @requirements('A4D-2', why_not_scenario=WHY)
    def test_the_gate_survives_a_restart_from_the_stored_identity(self):
        clock = [10_000_000]
        driver = _usage_driver(self, clock, _Preparation('unknown'))
        driver._advance(_retiring_run())
        _due(driver, clock)
        driver._persist_usage()
        # A new service: nothing of the original run is in its memory, so absence from _runs proves nothing.
        again = self.restarted(driver, clock)
        recovery = again._usage[HANDLE]['recovery']
        self.assertEqual('failed', recovery.state)
        self.assertTrue(recovery.message.isprintable())
        for _ in range(3):
            again._step_usage()
            clock[0] += project_driver.USAGE_RETRY_MIN_MS
        again._usage_executor.submit.assert_not_called()
        # A retirement confirmed before the stop is kept: the restarted service may resend.
        clock = [10_000_000]
        cleaned = _usage_driver(self, clock, _Preparation('cleaned'))
        cleaned._advance(_retiring_run())
        _due(cleaned, clock)
        cleaned._persist_usage()
        again = self.restarted(cleaned, clock)
        self.assertEqual('usage_exhausted', again._usage[HANDLE]['recovery'].state)
        again._step_usage()
        again._usage_executor.submit.assert_called_once()

    @requirements('A4D-2', why_not_scenario=WHY)
    def test_a_cutoff_entry_without_a_stored_retirement_is_never_resent(self):
        clock = [10_000_000]
        driver = _usage_driver(self, clock, _Preparation('cleaned'))
        run = _retiring_run()
        driver._queue_usage_cutoff(run)  # no confirmation given: unknown
        _due(driver, clock)
        driver._step_usage()
        driver._usage_executor.submit.assert_not_called()

    def resent_run_cut_off(self, driver, clock):
        """A first request's resend opens run A, which is refused before launch and whose preparation is retired; the
        rerouted run B is then cut off, leaving this host's runs with its own cleanup unknown (never retired)."""
        recovery = project_driver.UsageRecovery(HANDLE, {'id': 't'}, owner='owner-1')
        recovery.refused(reset_at_ms=clock[0])
        self.assertTrue(recovery.begin_resend(now_ms=clock[0], actor='cocolo'))
        first, second = (OTHER, 1), ('hrn_' + 'c' * 48, 1)
        entry = driver._usage[HANDLE] = {'recovery': recovery, 'originals': {}, 'reset_source': 'account',
                                         'active': first, 'future': None}
        driver._note_retired(first)  # A's preparation is confirmed retired while A is the active run
        entry['active'] = second  # the rerouted open (the helper thread sets the new active run)
        done = Future()
        done.set_result({'ready': True, 'open': {'terminal_state': 'usage_exhausted'}, 'route': {'provider': 'p'}})
        entry['future'] = done
        driver._step_usage()  # collects B's cutoff: B is no longer in this host's runs
        self.assertEqual('usage_exhausted', recovery.state)
        return entry, second

    @requirements('A4D-2', why_not_scenario=WHY)
    def test_a_resent_run_cut_off_again_gates_on_its_own_retirement_never_an_earlier_runs(self):
        clock = [10_000_000]
        driver = _usage_driver(self, clock, _Preparation('unknown'))
        entry, second = self.resent_run_cut_off(driver, clock)
        # B's own preparation was never confirmed retired: A's confirmation does not carry over to B.
        self.assertEqual((second, False), (entry['cut'], entry['cut_retired']))
        stored = json.loads(driver._usage_path.read_text())['requests'][HANDLE]
        self.assertEqual(list(second), stored['cut'])
        self.assertNotIn('cut_retired', stored)
        _due(driver, clock)
        for _ in range(3):
            clock[0] += project_driver.USAGE_RETRY_MIN_MS
            driver._step_usage()
        driver._usage_executor.submit.assert_not_called()
        # After a restart the stored gate holds too: it stops plainly, never resent.
        again = self.restarted(driver, clock)
        self.assertEqual('failed', again._usage[HANDLE]['recovery'].state)
        for _ in range(3):
            clock[0] += project_driver.USAGE_RETRY_MIN_MS
            again._step_usage()
        again._usage_executor.submit.assert_not_called()
        # Control: B's own preparation confirmed retired opens the gate.
        driver._note_retired(second)
        driver._step_usage()
        driver._usage_executor.submit.assert_called_once()


class UsageCancelTests(unittest.TestCase):
    """A4D-3 (MED): a usage cancel with no recovery is refused, never taken as a recorded hint."""

    @requirements('A4D-3', why_not_scenario=WHY)
    def test_a_usage_cancel_without_a_recovery_is_refused_and_changes_no_run(self):
        driver = object.__new__(project_driver.RunDriver)
        run = project_driver._Run(key=(HANDLE, 1), scope=None, host_client='owner-1', run_id='run',
                                  inputs_digest='0' * 64, prospective=None, state='ready')
        driver._usage, driver._runs, driver._record_due = {}, {run.key: run}, {}
        driver._reply = mock.Mock()
        request = {'operation': 'run.usage_cancel', 'run_handle': HANDLE, 'attempt': 1, 'inputs_digest': '0' * 64}
        driver._answer('connection', SimpleNamespace(host_client='owner-1'), request, {})
        self.assertEqual({'state': 'refused', 'reason_code': 'usage_recovery_not_found'},
                         driver._reply.call_args.args[1])
        self.assertEqual((False, False), (run.result_admitted, run.record_due))


class UsageStepContainmentTests(unittest.TestCase):
    """A4D-4: one usage entry's failure is contained; a reservation is durable before it shows."""

    def driver(self, clock):
        driver = _usage_driver(self, clock, _Preparation('cleaned'))
        driver._closed = False
        for name in ('_read_intake', '_retire_given_back', '_step_removals', '_forget_retired', '_sweep_lost',
                     '_settle_own_ended', '_fence_earlier', '_expire_results', '_send_reports', '_withdraw_opens'):
            setattr(driver, name, mock.Mock())
        return driver

    @staticmethod
    def waiting(handle, reset_at_ms, **extra):
        recovery = project_driver.UsageRecovery(handle, {'id': handle}, owner='owner-1')
        recovery.refused(reset_at_ms=reset_at_ms)
        return {'recovery': recovery, 'future': None, 'originals': {}, **extra}

    @requirements('A4D-4', why_not_scenario=WHY)
    def test_a_failed_persist_is_contained_and_never_leaves_the_recovery_resending(self):
        clock = [10_000_000]
        driver = self.driver(clock)
        driver._usage[HANDLE] = due = self.waiting(HANDLE, clock[0], reset_source='account')
        driver._usage[OTHER] = self.waiting(OTHER, None)  # needs a reset read
        reader = driver._usage_executor
        reader.submit.return_value = Future()  # a send or read still under way
        with mock.patch.object(project_driver.RunDriver, '_persist_usage', side_effect=OSError('disk full')):
            driver.step()  # never raises
        for name in ('_sweep_lost', '_settle_own_ended', '_fence_earlier', '_withdraw_opens'):
            getattr(driver, name).assert_called_once()
        # The due resend was not reserved: nothing persisted, nothing changed in memory, nothing sent.
        self.assertEqual(('waiting_for_usage', 0), (due['recovery'].state, due['recovery'].resets))
        self.assertIsNone(due['future'])
        self.assertNotIn('attempted_at', due)
        # The other entry still advanced: its reset read was submitted.
        self.assertEqual([OTHER], [call.args[2]['recovery'].request_id for call in reader.submit.call_args_list])
        # Once the journal can be written, the reservation is made once and persisted before the send.
        reader.submit.reset_mock()
        driver.step()
        sends = [call for call in reader.submit.call_args_list if call.args[1] == driver._send_usage]
        self.assertEqual(1, len(sends))
        self.assertEqual('resending', due['recovery'].state)
        stored = json.loads(driver._usage_path.read_text())['requests'][HANDLE]['recovery']
        self.assertEqual(('resending', 1), (stored['state'], stored['resets']))

    @requirements('A4D-4', why_not_scenario=WHY)
    def test_a_send_that_cannot_be_submitted_is_never_left_resending(self):
        clock = [10_000_000]
        driver = self.driver(clock)
        driver._usage[HANDLE] = due = self.waiting(HANDLE, clock[0], reset_source='account')
        driver._usage[OTHER] = self.waiting(OTHER, None)  # needs a reset read
        executor = driver._usage_executor

        def submit(enrolled, function, entry):
            if function == driver._send_usage:
                raise RuntimeError('cannot schedule new futures after shutdown')
            return Future()  # a reset read still under way
        executor.submit.side_effect = submit
        driver.step()  # never raises
        for name in ('_sweep_lost', '_settle_own_ended', '_fence_earlier', '_withdraw_opens'):
            getattr(driver, name).assert_called_once()
        # Nothing was sent (the send never started): one of its two chances is used and it waits again for a
        # measured reset; it is not left resending with no send in flight, in memory or on disk.
        recovery = due['recovery']
        self.assertEqual(('waiting_for_usage', 1, None, None), (recovery.state, recovery.resets,
                                                                 recovery.reset_at_ms, due['future']))
        stored = json.loads(driver._usage_path.read_text())['requests'][HANDLE]['recovery']
        self.assertEqual(('waiting_for_usage', 1), (stored['state'], stored['resets']))
        # The other entry still advanced: its reset read was submitted.
        self.assertIn(OTHER, [call.args[2]['recovery'].request_id for call in executor.submit.call_args_list])
        # A second send that cannot start ends the recovery plainly: it never stays busy.
        recovery.reset_at_ms, due['reset_source'] = clock[0], 'account'
        clock[0] += project_driver.USAGE_RETRY_MIN_MS
        driver.step()
        self.assertEqual(('failed', 2, None), (recovery.state, recovery.resets, due['future']))
        stored = json.loads(driver._usage_path.read_text())['requests'][HANDLE]['recovery']
        self.assertEqual('failed', stored['state'])


class ReviewRecordAfterFinishTests(unittest.TestCase):
    """A4D-4: the durable review record is written from verified stage results, in finish, never in verify."""

    guard_real_state = review_base.ReviewRunnerTests.guard_real_state
    state_kw = review_base.ReviewRunnerTests.state_kw
    run_step = review_base.ReviewRunnerTests.run_step

    def setUp(self):
        review_base.ReviewRunnerTests.setUp(self)
        (self.root / '.orch').mkdir()

    def reviews(self):
        from codex_agents import spiral_records
        return spiral_records.read_reviews(self.root / '.orch' / 'records')

    @requirements('A4D-4', why_not_scenario=WHY)
    def test_the_record_is_written_after_finish_verified_the_bindings(self):
        cli = review_base.FakeCli()
        self.run_step('worker', cli)
        self.run_step('verify', cli)
        self.assertEqual([], self.reviews())  # child bodies are not yet verified
        self.run_step('finish', cli)
        self.assertEqual(['rev1'], [row['review_id'] for row in self.reviews()])

    @requirements('A4D-4', why_not_scenario=WHY)
    def test_a_finish_that_refuses_a_changed_result_writes_no_record(self):
        from codex_agents import review_runner
        cli = review_base.FakeCli()
        self.run_step('worker', cli)
        self.run_step('verify', cli)
        path = self.work / 'vresult.json'
        path.write_text(json.dumps({**json.loads(path.read_text()),
                                    'evidence': [{'details': 'CRITICAL made up by the child'}]}))
        os.chmod(path, 0o600)
        with self.assertRaises(review_runner.ReviewError):
            self.run_step('finish', cli)
        self.assertEqual([], self.reviews())


if __name__ == '__main__':
    unittest.main()
