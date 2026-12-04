"""S1-H1b: every refusal names its next step (PLAN H1b-1 to H1b-3).

**LEGACY-H1B — Listed refusal codes have a plain next step.**
Every code in the union of OPEN_REASON_CODES, DISPATCH_REASONS, START_REASONS, SERVICE_REFUSALS and
HISTORY_REASON_CODES resolves to a non-default next step that starts with an uppercase ASCII letter, contains no
forward or backward slash, is 11 to 241 characters long, and ends with a full stop or closing parenthesis.

## Test implementation

"""
import re
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))

import tests.support  # noqa: F401
from codex_agents import refusal_steps
from codex_agents.account_open_contracts import OPEN_REASON_CODES
from codex_agents.client_runtime import START_REASONS
from codex_agents.dispatch_api import DISPATCH_REASONS
from codex_agents.history_contracts import HISTORY_REASON_CODES
from codex_agents.service_transport import SERVICE_REFUSALS

CODES = sorted(set(OPEN_REASON_CODES) | set(DISPATCH_REASONS) | set(START_REASONS) | set(SERVICE_REFUSALS)
               | set(HISTORY_REASON_CODES))


class RefusalStepTests(unittest.TestCase):
    @__import__('test_framework').requirements('LEGACY-H1B', why_not_scenario='Exhaustive reason-code union and text-shape checks cover refusal families beyond one lifecycle scenario.')
    def test_H1b_2_every_listed_code_has_its_own_or_its_familys_step(self):
        for code in CODES:
            with self.subTest(code=code):
                step = refusal_steps.next_step(code)
                self.assertNotEqual(refusal_steps.DEFAULT, step)
                self.assertRegex(step, r"^[A-Z][^/\\\\]{9,239}[.)]$")  # plain text, no path

    def test_H1b_1_specific_codes_name_their_specific_step(self):
        for code, words in (('route_stale', 'route again'),
                            ('result_capacity_full', 'learning-close-orchestration'),
                            ('result_capacity_busy', 'running'),  # O10 RC-1
                            ('open_service_other_version', 'learning-start-project-service'),
                            ('billing_attestation_missing', 'attest.py')):
            with self.subTest(code=code):
                self.assertIn(words, refusal_steps.next_step(code))

    def test_RC_1_busy_step_says_running_children_reserve_room_and_closing_helps(self):
        """Owner decision 670 (wording gap after a cancel): the busy refusal is true for a cancelled run too, since its
        result stays written until its orchestration is closed (proof: test_result_lifetime)."""
        step = refusal_steps.next_step('result_capacity_busy')
        for words in ('used up', 'running children reserve room', 'finished results stay until closed', 'still-open',
                      'unattended closes wait for retention', 'learning-close-orchestration'):
            self.assertIn(words, step)
        self.assertNotIn('full', step)  # that is result_capacity_full

    def test_H1b_1_3_a_printed_refusal_carries_its_next_step_and_keeps_its_fields(self):
        import contextlib
        import io
        import json
        from tests.test_bridge import cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._print({'ready': False, 'error': 'dispatch unavailable', 'reason_code': 'claim_busy'})
        printed = json.loads(out.getvalue())
        self.assertEqual(('dispatch unavailable', 'claim_busy', refusal_steps.next_step('claim_busy')),
                         (printed['error'], printed['reason_code'], printed['next_step']))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._print({'ready': True, 'reason_code': None})  # not a refusal: unchanged
        self.assertNotIn('next_step', json.loads(out.getvalue()))

    def test_PC6_printed_cooldown_renders_retry_in_local_time(self):
        import contextlib
        import io
        import json
        from datetime import datetime
        from tests.test_bridge import cli
        retry = '2026-11-23T12:34:00Z'
        local = datetime.fromisoformat(retry.replace('Z', '+00:00')).astimezone().strftime('%H:%M')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._print({'ready': False, 'reason_code': 'probe_cooldown', 'retry_at': retry})
        step = json.loads(out.getvalue())['next_step']
        self.assertIn('wait until ' + local, step)
        self.assertNotIn('did not complete', step)
        self.assertEqual('The billing probe did not complete: wait a moment and run provider-observe again.',
                         refusal_steps.next_step('probe_unavailable'))

    def test_PC3_the_probe_cooldown_names_its_wait_and_other_probe_failures_keep_the_generic_text(self):
        step = refusal_steps.next_step('probe_cooldown')
        self.assertNotIn('did not complete', step)
        self.assertIn('five minutes', step)
        self.assertIn('provider-observe', step)
        self.assertRegex(step, r"^[A-Z][^/\\\\]{9,239}[.)]$")
        self.assertEqual("The billing probe did not complete: wait a moment and run provider-observe again.",
                         refusal_steps.next_step('probe_unavailable'))

    def test_LOW4_the_probe_cooldown_text_does_not_say_that_reuse_is_forbidden(self):
        step = refusal_steps.next_step('probe_cooldown')
        self.assertNotIn('only one', step)
        self.assertIn('A fresh billing probe is not allowed within five minutes of the last one that passed', step)

    def test_E2a_6_the_wake_stale_step_does_not_claim_another_service_is_running(self):
        """0.8.60 fix round (decision 247): the code also covers a conflicting body and an unallocated epoch."""
        step = refusal_steps.next_step('wake_stale')
        self.assertIn('out of date or conflicts', step)
        for claim in ('newer', 'while that service runs', 'older'):
            self.assertNotIn(claim, step)

    def test_PC3_a_printed_probe_cooldown_refusal_carries_the_cooldown_step(self):
        import contextlib
        import io
        import json
        from tests.test_bridge import cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._print({'ready': False, 'reason_code': 'probe_cooldown'})
        printed = json.loads(out.getvalue())
        self.assertEqual(refusal_steps.next_step('probe_cooldown'), printed['next_step'])
        self.assertNotIn('did not complete', printed['next_step'])

    def test_result_validation_codes_name_the_contract_step(self):
        from codex_agents.contracts import RESULT_VALIDATION_REASON_CODES
        for code in RESULT_VALIDATION_REASON_CODES:
            with self.subTest(code=code):
                self.assertEqual(refusal_steps.RESULT_STEP, refusal_steps.next_step(code))

    def test_H1b_review_a_supplied_next_step_is_always_replaced_by_the_tables(self):
        import contextlib
        import io
        import json
        from tests.test_bridge import cli
        for supplied in (None, 'do something else /a/path'):
            with self.subTest(supplied=supplied):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    cli._print({'ready': False, 'reason_code': 'claim_busy', 'next_step': supplied})
                self.assertEqual(refusal_steps.next_step('claim_busy'), json.loads(out.getvalue())['next_step'])

    def test_H1b_review_steps_never_advise_getting_around_a_rule(self):
        step = refusal_steps.next_step('preparation_managed_configuration')
        self.assertIn('owner', step)  # the configuration's owner decides, not the person refused
        self.assertNotIn('remove', step.lower())
        self.assertNotIn('without it', step)
        self.assertNotIn('one structural repair is allowed', refusal_steps.RESULT_STEP)  # not true of every code

    def test_H1b_verifier_every_refusal_gets_a_step_and_no_step_advises_an_unsafe_action(self):
        import contextlib
        import io
        import json
        from tests.test_bridge import cli
        # H1b-1 refined: a not-ready reply without a reason code is a report (host-command reports and
        # validation reports), not a refusal, and gets no step.
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._print({'ready': False, 'error': 'something unavailable'})
        self.assertNotIn('next_step', json.loads(out.getvalue()))
        self.assertIn('no run is active', refusal_steps.next_step('history_service_unavailable'))
        run = refusal_steps.next_step('run_lost_held')
        self.assertIn('learning-run-status', run)
        self.assertLess(run.index('learning-run-status'), run.index('abandoned'))  # check before classifying

    @__import__('test_framework').requirements('L8.3', why_not_scenario='One fixed text; the lifecycle check L8.3 drives the close itself.')
    def test_L8_3_an_unfinished_orchestration_close_names_the_runs_status_not_a_service_restart(self):
        """T7 S2 finding 1: a close refused while a run is unfinished says to check the runs and wait (a lost run is
        settled by the next service), never to restart the service, which changes nothing."""
        step = refusal_steps.next_step('history_orchestration_pending')
        self.assertIn('learning-run-status', step)
        self.assertIn('learning-close-orchestration', step)
        self.assertNotIn('restart', step)

    def test_an_unknown_code_gets_the_default(self):
        self.assertEqual(refusal_steps.DEFAULT, refusal_steps.next_step('something_new'))
        self.assertEqual(refusal_steps.DEFAULT, refusal_steps.next_step(None))
        self.assertTrue(re.search('learning-status', refusal_steps.DEFAULT))


if __name__ == '__main__':
    unittest.main()
