"""CoCoLo 0.4.0 billing final gate, part named (0.8.75 split of test_billing_gate by test class, decision 423/439
precedent; tests moved verbatim): the named cases BR-16..BR-19, the service matrix, Part C (BR-21, the ledger's own
reuse path) and Part D (BR-22, the deny-record bound). The design, the interface and Parts A/B are described in
test_billing_gate.py, whose shared harness (Tap, ServiceTap, MutationsOwner, OwnerMatrixBase) these tests use.
"""
from __future__ import annotations

import json
import os
import time
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests import test_providers as fixtures

from codex_agents import admission_metadata
from codex_agents.account_billing_admission import PROBE_COOLDOWN_MS, PROBE_REUSE_MS
from codex_agents.contracts import ContractError
from codex_agents.providers import AdmissionDenied, claude_rate_limit_records
from tests.learning_support import trusted_tools

from tests.test_billing_gate import (  # the shared harness, defined once
    FAVOURABLE, KEY,
)


# ---- named cases: the requirements, one by one -----------------------------------------------------------




# ======================================================================================================
# Part C: BR-21, the ledger's own reuse path (LearningLedger.observe_claude_billing)
# ======================================================================================================
class LedgerReuseBase(unittest.TestCase):
    setUp = fixtures.AdmissionTests.setUp
    tearDown = fixtures.AdmissionTests.tearDown
    tick = fixtures.AdmissionTests.tick
    observe = fixtures.AdmissionTests.observe
    attest = fixtures.AdmissionTests.attest

    def ready_account(self, *, probe_records=True):
        self.identity = self.observe('claude')[0]
        self.attest('claude', self.identity['account_fingerprint'])
        self.fingerprint = self.identity['account_fingerprint']
        if probe_records:
            self.store(FAVOURABLE)

    def store(self, info, *, age=0, **options):
        at = self.clock - age
        records = claude_rate_limit_records(info, account_fingerprint=self.fingerprint, observed_at_ms=at, **options)
        self.ledger._store_provider_observations(self.project_id, records, timestamp=at)
        return records

    def probe(self, *, environ=None, plus=1000):
        with trusted_tools(self.tools), mock.patch.object(self.ledger, '_clock_ms', return_value=self.clock+plus), \
                mock.patch('codex_agents.claude_host.check_backend'), \
                mock.patch('codex_agents.bridge.claude_billing_probe', return_value=([FAVOURABLE_INFO], None)):
            return self.ledger.observe_claude_billing(self.project_id, project_root=self.tools,
                                                      environ={} if environ is None else environ)

    def denials(self, reason=None):
        rows = [json.loads(bytes(r[0])) for r in self.ledger._connection.execute(
            "SELECT content FROM records WHERE record_type='probe_admission' AND source='lifecycle'")]
        return [r for r in rows if r['decision'] == 'deny' and (reason is None or r['reason_code'] == reason)]


FAVOURABLE_INFO = FAVOURABLE


class BR21LedgerReuse(LedgerReuseBase):
    def test_BR21_guard_clean_probe_records_are_reused(self):
        self.ready_account()
        answer = self.probe()
        self.assertEqual('reused', answer['probe'], answer)

    def test_BR21_a_caller_supplied_environ_cannot_hide_the_process_api_key_on_a_reused_answer(self):
        """Reproduced on f0f43fbd: with ANTHROPIC_API_KEY set in the process, environ={} gives 'reused'."""
        self.ready_account()
        with mock.patch.dict(os.environ, KEY):
            with self.assertRaises(AdmissionDenied) as raised:
                self.probe(environ={})
        self.assertEqual('provider_api_key_present', raised.exception.reason_code)

    def test_BR21_a_key_in_the_passed_environ_is_still_refused(self):
        self.ready_account()
        with self.assertRaises((AdmissionDenied, ContractError)):  # the observation refuses a key by name
            self.probe(environ=dict(KEY))

    def test_BR21_the_cited_records_are_the_probe_s_own_and_never_a_run_record(self):
        """Reproduced on f0f43fbd: headroom[-1:] and the latest billing may be a finished child's (run_id) records,
        which the reply contract of the account path rejects."""
        self.ready_account()
        self.clock += 10
        self.store(FAVOURABLE, run_id='run-x', phase='during')
        answer = self.probe()
        self.assertEqual('reused', answer['probe'], answer)
        cited = [r for r in answer['records'] if r['record_type'] != 'provider_identity']
        self.assertTrue(cited)
        self.assertEqual([None] * len(cited), [r.get('run_id') for r in cited])
        self.assertEqual([None] * len(cited), [r.get('phase') for r in cited])

    def test_BR21_a_run_record_cannot_refresh_the_reuse_age_of_the_probe_s_billing(self):
        self.ready_account()
        self.clock += PROBE_REUSE_MS + 60_000   # the probe's own billing is now past the reuse age
        self.store(FAVOURABLE, run_id='run-y', phase='during')  # a child's fresh record must not stand in for it
        self.assertNotEqual('reused', self.probe(plus=1000)['probe'])

    def test_BR21_a_newer_run_record_that_is_not_ample_stops_the_reuse_as_it_does_on_the_account_path(self):
        self.ready_account()
        self.clock += 10
        warning = {**FAVOURABLE, 'status': 'allowed_warning'}
        self.store(warning, run_id='run-z', phase='during')
        self.assertNotEqual('reused', self.probe()['probe'])

    def test_PC4_launched_ledger_probe_persists_common_id(self):
        self.ready_account(probe_records=False)
        reply = self.probe()
        records = [r for r in reply['records'] if r['record_type'] != 'provider_identity']
        self.assertEqual(2, len(records))
        ids = {r['probe_id'] for r in records}
        self.assertEqual(1, len(ids))
        for record in records:
            stored = self.ledger._connection.execute('SELECT probe_id FROM records WHERE record_id=?',
                                                     (record['record_id'],)).fetchone()[0]
            self.assertEqual(record['probe_id'], stored)
        from tests.learning_support import backup_body
        path = self.ledger.create_sanitized_backup(self.project_id, file_id='pc4_provenance',
            expires_at_ms=time.time_ns()//1_000_000+600_000)
        body = backup_body(path, self.project_id)
        for record in records:
            row = next(r for r in body['tables']['records'] if r['record_id'] == record['record_id'])
            self.assertEqual(record['probe_id'], row['probe_id'])

    def test_PC5_ledger_complementary_half_failed_probes_with_equal_stamps_are_not_reused(self):
        self.ready_account(probe_records=False)
        p = claude_rate_limit_records(self.CONSTRAINED, account_fingerprint=self.fingerprint,
                                     observed_at_ms=self.clock, probe_id='a'*64)[1]
        q = claude_rate_limit_records(self.CONSTRAINED, account_fingerprint=self.fingerprint,
                                     observed_at_ms=self.clock, probe_id='b'*64)[0]
        self.ledger._store_provider_observations(self.project_id, [p, q], timestamp=self.clock)
        self.clock += 30_000
        self.store(self.CONSTRAINED, run_id='run-half', phase='during')
        self.assertNotEqual('reused', self.probe(plus=48_000)['probe'])

    def test_PC5_ledger_legacy_null_id_rows_remain_strict(self):
        self.ready_account(probe_records=False)
        self.store(self.CONSTRAINED)
        self.clock += 30_000
        self.store(self.CONSTRAINED, run_id='run-legacy', phase='during')
        self.assertNotEqual('reused', self.probe(plus=48_000)['probe'])

    def test_PC6_ledger_cooldown_retry_uses_latest_qualifying_pass(self):
        from datetime import datetime, timezone
        self.ready_account(probe_records=False)
        for offset in (-10_000, 20_000):
            decision = {'provider': 'claude', 'decision': 'pass', 'reason_code': 'admitted',
                        'admission_basis': 'bootstrap', 'account_fingerprint': self.fingerprint,
                        'evidence_digests': ['a'*64], 'observed_at_ms': self.clock + offset}
            with self.ledger._connection:
                self.ledger._store_probe_admission_locked(self.project_id, decision, timestamp=self.clock + offset)
        with self.assertRaises(AdmissionDenied) as raised:
            self.probe()
        self.assertEqual('probe_cooldown', raised.exception.reason_code)
        expected = datetime.fromtimestamp((self.clock+320_000)/1000, timezone.utc).isoformat().replace('+00:00', 'Z')
        self.assertEqual(expected, raised.exception.retry_at)

    # ---- PC-1..PC-2 (2026-11-22 probe reuse): the same rule on the ledger path -----------------------------
    CONSTRAINED = {**FAVOURABLE, 'status': 'allowed_warning',
                   'unifiedWindows': {'five_hour': {'utilization': 0.38, 'status': 'allowed'},
                                      'seven_day': {'utilization': 0.74, 'status': 'allowed_warning'}}}

    def probe_then_run(self, probe_info, run_info, *, between=30_000):
        self.ready_account(probe_records=False)
        self.store(probe_info, probe_id='a'*64)
        self.clock += between
        self.store(run_info, run_id='run-pc', phase='during')

    def test_PC1_a_run_record_as_constrained_as_the_probe_does_not_block_the_ledger_reuse(self):
        self.probe_then_run(self.CONSTRAINED, self.CONSTRAINED)
        answer = self.probe(plus=48_000)
        self.assertEqual('reused', answer['probe'], answer)

    def test_PC2_an_ample_probe_and_a_constrained_run_record_still_stop_the_ledger_reuse(self):
        self.probe_then_run(FAVOURABLE, self.CONSTRAINED)
        self.assertNotEqual('reused', self.probe(plus=48_000)['probe'])

    def test_PC2_a_constrained_probe_and_an_exhausted_run_record_still_stop_the_ledger_reuse(self):
        self.probe_then_run(self.CONSTRAINED, {**self.CONSTRAINED, 'status': 'rejected'})
        with self.assertRaises(AdmissionDenied) as raised:
            self.probe(plus=48_000)
        self.assertEqual('provider_exhausted', raised.exception.reason_code)

    def test_PC2_a_constrained_probe_and_a_paid_usage_run_record_still_stop_the_ledger_reuse(self):
        self.probe_then_run(self.CONSTRAINED, {**self.CONSTRAINED, 'isUsingOverage': True, 'overageStatus': 'allowed'})
        with self.assertRaises(AdmissionDenied) as raised:
            self.probe(plus=48_000)
        self.assertEqual('paid_usage_usable', raised.exception.reason_code)

    def test_PC2_an_equal_state_does_not_reuse_a_stale_probe_on_the_ledger_path(self):
        self.probe_then_run(self.CONSTRAINED, self.CONSTRAINED)
        self.assertNotEqual('reused', self.probe(plus=PROBE_REUSE_MS + 1_000)['probe'])

    # ---- MED-1 (fix round 1): the baseline is the headroom the SAME probe wrote as the reused billing -------
    def med1_case(self, q_at, run_at, request_at):
        """Ample probe P at 0; the constrained headroom of another probe Q at `q_at`, a constrained run record at
        `run_at`, the request at `request_at` (ms after P). Q's billing is not stored: P's stays the reused one."""
        self.ready_account(probe_records=False)
        self.store(FAVOURABLE)
        start = self.clock
        head = claude_rate_limit_records(self.CONSTRAINED, account_fingerprint=self.fingerprint,
                                         observed_at_ms=start + q_at)[0]
        self.ledger._store_provider_observations(self.project_id, [head], timestamp=start + q_at)
        self.clock = start + run_at
        self.store(self.CONSTRAINED, run_id='run-med1', phase='during')
        self.clock = start
        self.assertNotEqual('reused', self.probe(plus=request_at)['probe'])

    def test_MED1_ledger_another_probe_s_constrained_headroom_at_plus_30_s_is_not_the_baseline(self):
        self.med1_case(30_000, 40_000, 78_000)

    def test_MED1_ledger_another_probe_s_constrained_headroom_at_exactly_60_s_is_not_the_baseline(self):
        self.med1_case(60_000, 70_000, 78_000)

    def test_MED1_ledger_another_probe_s_headroom_stamped_after_the_request_is_not_the_baseline(self):
        self.med1_case(50_000, 40_000, 45_000)

    def test_MED1_ledger_another_probe_s_headroom_with_the_probes_own_stamp_is_not_the_baseline(self):
        self.med1_case(0, 40_000, 78_000)

    # ---- the shared gate function itself (G4): a reason code, or None when the yes may be built ----------
    def gate(self, **changes):
        arguments = dict(environ={}, process_environ={}, identity_at=1_000_000, reuse_at=1_000_000,
                         now_ms=1_100_000, since_ms=1_000_000-PROBE_REUSE_MS, reuse_ms=PROBE_REUSE_MS)
        arguments.update(changes)
        gate = getattr(admission_metadata, 'reuse_gate', None)
        self.assertIsNotNone(gate, 'there is no shared gate function')
        return gate(**arguments)

    def test_BR21_the_shared_gate_passes_clean_fresh_inputs(self):
        self.assertIsNone(self.gate())

    def test_BR21_the_shared_gate_refuses_a_key_in_either_environment(self):
        self.assertEqual('provider_api_key_present', self.gate(environ=dict(KEY)))
        self.assertEqual('provider_api_key_present', self.gate(process_environ=dict(KEY)))

    def test_BR21_the_shared_gate_refuses_billing_past_the_reuse_age_or_from_the_future(self):
        self.assertEqual('billing_unverified', self.gate(reuse_at=1_100_000-PROBE_REUSE_MS))   # exactly the age
        self.assertEqual('billing_unverified', self.gate(reuse_at=1_100_001))                  # stamped after now
        self.assertEqual('billing_unverified', self.gate(reuse_at=None))

    def test_BR21_the_shared_gate_refuses_an_identity_outside_its_window(self):
        self.assertEqual('provider_identity_missing', self.gate(identity_at=1_000_000-PROBE_REUSE_MS-1))
        self.assertEqual('provider_identity_missing', self.gate(identity_at=1_100_001))
        self.assertEqual('provider_identity_missing', self.gate(identity_at=None))

    def test_BR21_the_ledger_reuse_goes_through_the_shared_gate(self):
        self.assertTrue(hasattr(admission_metadata, 'reuse_gate'), 'there is no shared gate function')
        self.ready_account()
        with mock.patch.object(admission_metadata, 'reuse_gate', side_effect=AssertionError('gate reached')) as gate:
            with self.assertRaisesRegex(AssertionError, 'gate reached'):
                self.probe()
        gate.assert_called()


class BR22LedgerDenyRecords(LedgerReuseBase):
    def test_BR22_the_ledger_stores_one_deny_record_per_reason_and_account_per_window(self):
        self.identity = self.observe('claude')[0]  # no attestation
        for number in range(4):
            self.clock += 1
            with self.assertRaises(AdmissionDenied):
                self.probe(plus=1000+number)
        self.assertEqual(1, len(self.denials('billing_attestation_missing')))

    def test_BR22_the_ledger_stores_a_new_record_in_a_new_window(self):
        self.identity = self.observe('claude')[0]
        with self.assertRaises(AdmissionDenied):
            self.probe()
        self.clock += PROBE_COOLDOWN_MS + 1
        with self.assertRaises(AdmissionDenied):
            self.probe()
        self.assertEqual(2, len(self.denials('billing_attestation_missing')))

if __name__ == "__main__":
    unittest.main()
