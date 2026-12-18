"""Part 2 of the D1758 split of test_cli_observation_runtime by test (decisions 423/490/528 precedent): the tests moved here run exactly once, verbatim; the fixture and the other tests stay in test_cli_observation_runtime."""
import json
import threading
import unittest
from unittest import mock

from tests.learning_support import attest_provider, trusted_tools

from codex_agents import providers


from tests.test_cli_observation_runtime import CliObservationRuntimeTests as _Home  # noqa: E402


class CliObservationRuntimeTests(_Home):
    def test_owner_signed_credits_waiver_is_current_on_known_reply_and_revocation_during_encoding_withholds_it(self):
        path = self.backend.tools/'codex-result.json'
        fixture = json.loads(path.read_text())
        fixture['rateLimits']['credits']['hasCredits'] = True
        path.write_text(json.dumps(fixture))
        with trusted_tools(self.backend.tools):
            code, first = self.take(self.start(identity='credit-original'))
        self.assertEqual(0, code, first)
        billing = next(r for r in first['records'] if r['record_type'] == 'provider_billing')
        self.assertEqual((True, False), (billing['paid_usage_usable'], billing['paid_usage_waived_by_attestation']))
        attest_provider(self.ledger, self.projects[0], self.backend.fixture.base/'test-owner-key', 'codex',
                        billing['account_fingerprint'], credits_spending_disabled=True)
        original, revoked = self.service._reply, []
        def revoke_after_encoding(labels, *, result=None, reason=None):
            raw = original(labels, result=result, reason=reason)
            if result is not None and 'records' in result and not revoked:
                self.ledger._connection.execute("DELETE FROM records WHERE record_type='billing_attestation'")
                revoked.append(True)
            return raw
        with mock.patch.object(providers, 'observe_codex', side_effect=AssertionError('waiver projection reprobed')):
            code, waived = self.take(self.start(identity='credit-original'))
            self.assertEqual(0, code, waived)
            observed = next(r for r in waived['records'] if r['record_type'] == 'provider_billing')
            self.assertEqual((True, True), (observed['paid_usage_usable'], observed['paid_usage_waived_by_attestation']))
            self.assertEqual((True, first['observed_at_ms']), (waived['known'], waived['observed_at_ms']))
            with mock.patch.object(self.service, '_reply', new=revoke_after_encoding):
                code, refused = self.take(self.start(identity='credit-original'))
            self.assertEqual((2, 'observation_not_authorized'), (code, refused['reason_code']))
            code, current = self.take(self.start(identity='credit-original'))
        self.assertEqual(0, code, current)
        observed = next(r for r in current['records'] if r['record_type'] == 'provider_billing')
        self.assertFalse(observed['paid_usage_waived_by_attestation'])
        self.assertEqual(first['observed_at_ms'], current['observed_at_ms'])
        self.assertEqual(1, self.ledger._connection.execute('SELECT COUNT(*) FROM account_observation_origins').fetchone()[0])

    def test_invalid_identity_and_phase_or_missing_account_runtime_never_fall_back(self):
        for options in ({'identity': 'PRIVATE INVALID ID'}, {'identity': 'x'*161},
                        {'extra': ('--phase', 'before')},
                        {'extra': ('--run-handle', 'hrn_'+'0'*48)}):
            code, reply = self.take(self.start(**options))
            self.assertEqual((2, 'observation_invalid_request'), (code, reply['reason_code']))
            if 'identity' in options:
                self.assertNotIn('request_id', reply)
            self.assertNotIn('PRIVATE INVALID ID', json.dumps(reply))
        code, reply = self.take(self.start(extra=('--run-handle', 'hrn_'+'0'*48, '--phase', 'before')))
        self.assertEqual((2, 'observation_not_authorized'), (code, reply['reason_code']))
        # A stale or foreign service hint means COCOLO's services cannot be reached, which
        # is not a provider client problem: attest.py then says to run setup, not to sign in.
        self.hint(self.projects[0], self.roots[0], version=1)
        code, reply = self.take(self.start())
        self.assertEqual((2, 'account_unavailable'), (code, reply['reason_code']))
        self.hint(self.projects[0], self.roots[0], digest='f'*64)
        code, reply = self.take(self.start())
        self.assertEqual((2, 'account_unavailable'), (code, reply['reason_code']))
        self.assertEqual(0, self.backend.provider_rows())
        self.assertEqual(0, self.ledger._connection.execute('SELECT COUNT(*) FROM account_observation_origins').fetchone()[0])

    def test_default_authorization_failure_reserves_no_request_and_claude_probe_flags_do_not_become_observations(self):
        self.allowed = False
        code, reply = self.take(self.start())
        self.assertEqual((2, 'account_not_authorized'), (code, reply['reason_code']))
        for provider, extra in (('codex', ('--billing-probe',)),
                ('claude', ('--billing-probe', '--request-id', 'not-an-ordinary-probe'))):
            code, reply = self.take(self.start(provider=provider, extra=extra))
            self.assertEqual(2, code, reply)
        self.assertEqual(0, self.backend.provider_rows())
        self.assertEqual(0, self.ledger._connection.execute('SELECT COUNT(*) FROM account_observation_origins').fetchone()[0])

    def test_held_first_project_observation_does_not_block_second_fresh_cli_or_owner_read(self):
        entered, resume = threading.Event(), threading.Event()
        self.gates.append(resume)
        original = providers.observe_codex
        def held(root, **options):
            if root == self.roots[0]:
                entered.set()
                # D1758: a safety release only, the test releases the hold itself (resume.set below, stop() sets it
                # too). The 10 s safety release may have expired during second-CLI startup; the exact CI run 4
                # ordering was not reproduced (CI run 4: "1 != 0").
                if not resume.wait(60):
                    raise RuntimeError('fixture held observation expired')
            return original(root, **options)
        with trusted_tools(self.backend.tools), mock.patch.object(providers, 'observe_codex', new=held):
            first = self.start(identity='held-first')
            self.wait(entered.is_set)
            second = self.start(identity='second-project', root=self.roots[1])
            code, reply = self.take(second)
            self.assertEqual(0, code, reply)
            self.assertIsNone(first.poll())
            self.assertEqual('active', self.views.project(self.projects[1])['status'])
            self.assertEqual(1, self.jobs.snapshot()['active'])
            resume.set()
            code, reply = self.take(first)
            self.assertEqual(0, code, reply)


for _name in dir(_Home):  # every other test of the class runs in test_cli_observation_runtime
    if _name.startswith("test") and _name not in vars(CliObservationRuntimeTests):
        setattr(CliObservationRuntimeTests, _name, None)
del _Home


if __name__ == "__main__":
    unittest.main()
