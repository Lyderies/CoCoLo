import io
import json
import sys
import unittest
from contextlib import nullcontext, redirect_stdout
from unittest import mock

from tests import test_review_runner as fixtures
from codex_agents import installed_helpers, refusal_steps, review_runner, runner_proc
from test_framework import requirements


REFUSAL = {'ready': False, 'reason_code': 'dispatch_unavailable',
           'error': 'synthetic child error', 'next_step': 'synthetic child guidance'}
WHY = 'A fake step CLI gives exact output bytes and process flags without a service or provider.'


class DispatchRefusalTests(unittest.TestCase):
    def setUp(self):
        from tests.test_bridge import cli

        fixture = fixtures.ReviewRunnerTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.main = cli.main
        self.work = fixture.work
        spec = self.work.parent / 'spec.json'
        spec.write_text(json.dumps(fixture.spec))
        argv = ['cli.py', 'learning-review', 'worker', '--project-root', str(fixture.root),
                '--spec', str(spec), '--work-dir', str(self.work), '--state-root', str(fixture.state)]
        self.enterContext(mock.patch.object(sys, 'argv', argv))
        self.enterContext(mock.patch.object(review_runner, '_claude_primary_caller', return_value=False))
        self.enterContext(mock.patch.object(installed_helpers, 'protected_helper',
                                            return_value=nullcontext(fixture.root / 'cli.py')))

    def review(self, raw, *, returncode=2, timed_out=False, cut=False, step='dispatch', review_exit=2):
        fake = fixtures.FakeCli()

        def run(argv, **unused):
            name, *args = argv[7:]
            if name == step:
                return runner_proc.Result(returncode, raw, b'synthetic child stderr', timed_out, cut)
            return runner_proc.Result(0, json.dumps(fake(name, *args)).encode(), b'', False, False)

        output = io.StringIO()
        with mock.patch.object(runner_proc, 'run', side_effect=run), redirect_stdout(output):
            self.assertEqual(review_exit, self.main())
        saved = {'dispatch': 'dispatch.json', 'learning-open-host-run': 'open.json'}[step]
        return json.loads(output.getvalue()), json.loads((self.work / saved).read_text())

    @requirements('RU-F3-1', why_not_scenario=WHY)
    def test_bare_refusal_keeps_its_reason_and_gets_fixed_guidance(self):
        reply, saved = self.review(json.dumps(REFUSAL).encode())
        expected = {'ready': False, 'reason_code': 'dispatch_unavailable', 'step': 'dispatch',
                    'next_step': refusal_steps.next_step('dispatch_unavailable')}
        self.assertEqual(expected, saved)
        self.assertEqual({**expected, 'error': 'review stopped'}, reply)

    @requirements('RU-F3-1', why_not_scenario=WHY)
    def test_optional_fields_keep_the_refusal_and_only_a_known_cause(self):
        from codex_agents.dispatch_api import DISPATCH_CAUSES

        cases = [
            *({'cause': cause, 'detail': 'synthetic child detail'} for cause in sorted(DISPATCH_CAUSES)),
            {'cause': 'prepare_refused'},
            {'cause': 'unclassified', 'detail': None},
            {'detail': 'synthetic child detail'},
            {'detail': 'worker_failed'},
        ]
        for extra in cases:
            with self.subTest(extra=extra):
                reply, saved = self.review(json.dumps({**REFUSAL, **extra}).encode())
                expected = {'ready': False, 'reason_code': 'dispatch_unavailable', 'step': 'dispatch',
                            'next_step': refusal_steps.next_step('dispatch_unavailable')}
                if 'cause' in extra:
                    expected['cause'] = extra['cause']
                self.assertEqual({**expected, 'error': 'review stopped'}, reply)
                self.assertEqual(expected, saved)

    @requirements('RU-F3-2', why_not_scenario=WHY)
    def test_only_well_formed_refusals_from_completed_steps_get_through(self):
        raw = json.dumps({**REFUSAL, 'cause': 'prepare_refused'}).encode()
        cases = (
            (raw.replace(b'dispatch_unavailable', b'dispatch_unregistered'), {}),
            (raw.replace(b'prepare_refused', b'worker_failed'), {}),
            (raw.replace(b'"prepare_refused"', b'[]'), {}),
            (raw[:-1] + b', "cause": "prepare_refused"}', {}),
            (raw[:-1] + b', "unexpected": true}', {}),
            (raw[:-1] + b', "detail": {}}', {}),
            (raw[:-1], {}),
            (b'synthetic non-JSON output', {}),
            (raw, {'timed_out': True}),
            (raw, {'cut': True}),
            (raw, {'returncode': -15}),
        )
        for output, flags in cases:
            with self.subTest(output=output, flags=flags):
                reply, saved = self.review(output, **flags)
                for refusal in (reply, saved):
                    self.assertEqual('review_step_unreadable', refusal['reason_code'])
                    self.assertNotIn('cause', refusal)
                    self.assertNotIn('detail', refusal)
        # The same complete stdout must be rejected for a cut or timed-out capture and accepted otherwise.
        reply, _ = self.review(raw)
        self.assertEqual('dispatch_unavailable', reply['reason_code'])

    @requirements('RU-F3-1', 'RU-F3-2', why_not_scenario=WHY)
    def test_exit_zero_extended_refusal_uses_the_refusal_rules(self):
        raw = json.dumps({**REFUSAL, 'cause': 'prepare_refused', 'detail': 'synthetic detail'}).encode()
        reply, saved = self.review(raw, returncode=0)
        expected = {'ready': False, 'reason_code': 'dispatch_unavailable', 'step': 'dispatch',
                    'cause': 'prepare_refused', 'next_step': refusal_steps.next_step('dispatch_unavailable')}
        self.assertEqual(expected, saved)
        self.assertEqual({**expected, 'error': 'review stopped'}, reply)

        reply, saved = self.review(raw[:-1] + b', "cause": "prepare_refused"}', returncode=0)
        self.assertEqual({'ready': False, 'reason_code': 'review_step_unreadable',
                          'step': 'dispatch', 'rejection_rule': 'duplicate_key'}, saved)
        self.assertEqual({**saved, 'error': 'review stopped',
                          'next_step': refusal_steps.next_step('review_step_unreadable')}, reply)

        successful = {'ready': True, **fixtures.FakeCli()('dispatch')}
        reply, saved = self.review(json.dumps(successful).encode(), returncode=0, review_exit=0)
        self.assertIs(True, reply['ready'])
        self.assertEqual(successful, saved)

    @requirements('RU-F3-1', 'RU-F3-3', why_not_scenario=WHY)
    def test_login_retry_requires_the_original_four_fields(self):
        step = 'learning-open-host-run'
        busy = {**REFUSAL, 'reason_code': 'cocolo_login_busy'}
        reply, saved = self.review(json.dumps(busy).encode(), step=step)
        self.assertEqual('cocolo_login_busy', reply['reason_code'])
        self.assertEqual({'ready': False, 'reason_code': 'cocolo_login_busy'}, saved)

        for extra in ({'cause': 'prepare_refused'}, {'detail': None},
                      {'cause': 'prepare_refused', 'detail': 'synthetic detail'}):
            with self.subTest(extra=extra):
                reply, saved = self.review(json.dumps({**busy, **extra}).encode(), step=step)
                self.assertEqual({'ready': False, 'reason_code': 'review_step_unreadable',
                                  'step': step, 'rejection_rule': 'unexpected_login_retry'}, saved)
                self.assertEqual({**saved, 'error': 'review stopped',
                                  'next_step': refusal_steps.next_step('review_step_unreadable')}, reply)

    @requirements('RU-F3-3', why_not_scenario=WHY)
    def test_unavailable_refusal_guidance_reports_the_fixed_rejection_rule(self):
        next_step = refusal_steps.next_step

        def fail_dispatch_guidance(code, retry_at=None):
            if code == 'dispatch_unavailable':
                raise RuntimeError('synthetic guidance failure')
            return next_step(code, retry_at)

        with mock.patch.object(refusal_steps, 'next_step', side_effect=fail_dispatch_guidance):
            reply, saved = self.review(json.dumps(REFUSAL).encode())
        self.assertEqual({'ready': False, 'reason_code': 'review_step_unreadable',
                          'step': 'dispatch', 'rejection_rule': 'refusal_guidance_unavailable'}, saved)
        self.assertEqual({**saved, 'error': 'review stopped',
                          'next_step': next_step('review_step_unreadable')}, reply)

    @requirements('RU-F3-2', 'RU-F3-3', why_not_scenario=WHY)
    def test_rejections_report_a_fixed_rule_in_the_command_and_saved_reply(self):
        raw = json.dumps(REFUSAL).encode()
        cases = (
            ('unknown_reason_code', raw.replace(b'dispatch_unavailable', b'synthetic_unknown'), {}),
            ('unknown_cause', raw[:-1] + b', "cause": "synthetic unknown"}', {}),
            ('duplicate_key', raw[:-1] + b', "ready": false}', {}),
            ('invalid_json', b'synthetic non-JSON output', {}),
            ('invalid_envelope', raw[:-1] + b', "rejection_rule": "synthetic fake rule"}', {}),
            ('invalid_envelope', json.dumps({k: v for k, v in REFUSAL.items() if k != 'error'}).encode(), {}),
            ('invalid_envelope', json.dumps({**REFUSAL, 'next_step': None}).encode(), {}),
            ('unexpected_login_retry', raw.replace(b'dispatch_unavailable', b'cocolo_login_busy'), {}),
            ('step_timeout', raw, {'timed_out': True}),
            ('output_cut', raw, {'cut': True}),
            ('unconfirmed_exit', raw, {'returncode': None}),
        )
        for rule, output, flags in cases:
            with self.subTest(rule=rule, output=output, flags=flags):
                reply, saved = self.review(output, **flags)
                self.assertEqual({'ready': False, 'reason_code': 'review_step_unreadable',
                                  'step': 'dispatch', 'rejection_rule': rule}, saved)
                self.assertEqual({**saved, 'error': 'review stopped',
                                  'next_step': refusal_steps.next_step('review_step_unreadable')}, reply)
