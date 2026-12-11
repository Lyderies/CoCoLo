"""S46r (RT-2, RT-3; owner decisions 1357, 1358, 1361): a review is routed by its declared job type.

Before S46r every learning-review task was family `security`, risk `high`, so every review got the strongest
worker and verifier. These tests check the spec's `task` object, the worker and verifier tasks the runner builds
from it, and where those tasks land through the shipped policy and the real router.
"""

from __future__ import annotations

# ruff: noqa: I001 -- tests.support bootstraps the native package import path.

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

import tests.support  # noqa: F401
from test_framework import requirements
from tests.test_review_runner import FakeCli
from tests.test_routing_risk import POLICY_PATH, enable_providers

from codex_agents import refusal_steps, review_runner, routing
from codex_agents.routing import load_policy, route_task

TYPES = ('lookup', 'summary', 'bounded_research', 'open_research', 'confirmation', 'code_review',
         'design_review', 'security_review', 'verification')

# The policy cell each job type is meant to reach (family, shape) — RESEARCH-0.4.0-model-routing-deep.md s5.
CELLS = {
    'lookup': ('inventory', 'exploratory'),
    'summary': ('inventory', 'exploratory'),
    'bounded_research': ('research', 'exploratory'),
    'open_research': ('research', 'judgment'),
    'confirmation': ('coding', 'exploratory'),
    'code_review': ('coding', 'exploratory'),
    'design_review': ('planning', 'synthesis'),
    'security_review': ('security', 'default'),
    'verification': ('verification', 'bounded'),
}


def task_block(job='code_review', risk='medium', reason='', prior=()):
    return {'type': job, 'risk': risk, 'reason': reason, 'prior_findings': list(prior)}


def valid_block(job, risk='medium'):
    if job == 'security_review':
        risk = 'high'  # RT2-REVIEW-1: a security review is always high risk (keeps its Opus verifier)
    reason = 'touches sign-in custody' if job in ('security_review', 'design_review') or risk == 'high' else ''
    prior = ['HIGH-1'] if job == 'confirmation' else []
    return task_block(job, risk, reason, prior)


def review_task_for(block):
    return review_runner.review_task('t-' + block['type'], block, 'review it', ['reviews/x'])


class ReviewTaskSpecTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / 'project'
        (self.root / 'reviews' / 'x').mkdir(parents=True)
        self.work = Path(temporary.name) / 'work'
        self.state = Path(temporary.name) / 'state'
        self.state.mkdir(mode=0o700)
        key = self.state / 'digest.key'
        key.write_bytes(bytes(range(32)))
        key.chmod(0o600)
        self.spec = {'id': 'rev1', 'summary': 'a review', 'packet': 'reviews/x', 'context': ['reviews/x/README.md'],
                     'objective': 'review it', 'verify_objective': 'check it', 'expected_output': 'findings',
                     'evidence': [{'id': 'a', 'description': 'point a'}], 'task': valid_block('code_review')}

    def run_step(self, step, cli, spec=None):
        return review_runner.run(step, spec or self.spec, self.work, self.root, cli=cli, state_root=self.state)

    @requirements('RT2-REVIEW-1')
    def test_a_spec_without_a_valid_task_is_refused_before_any_step(self):
        bad = {
            'missing': None,
            'not an object': 'code_review',
            'unknown type': task_block('implementation'),
            'code-writing type': task_block('mechanical_change'),
            'critical risk': task_block(risk='critical'),
            'extra key': {**task_block(), 'family': 'security'},
            'missing key': {k: v for k, v in task_block().items() if k != 'reason'},
            'security without reason': task_block('security_review', 'high', ''),
            'design without reason': task_block('design_review', 'medium', ''),
            'high risk without reason': task_block('code_review', 'high', ''),
            'confirmation without prior findings': task_block('confirmation', 'low'),
            'empty prior finding': task_block('confirmation', 'low', prior=['']),
            'reason not a string': task_block(reason=3),
            'security review below high risk': task_block('security_review', 'medium', 'touches sign-in custody'),
            'security review at low risk': task_block('security_review', 'low', 'touches sign-in custody'),
        }
        for label, block in bad.items():
            with self.subTest(label):
                cli = FakeCli()
                spec = {k: v for k, v in self.spec.items() if k != 'task'}
                if block is not None:
                    spec['task'] = block
                with self.assertRaises(review_runner.ReviewError) as stopped:
                    self.run_step('worker', cli, spec)
                self.assertEqual('review_invalid_spec', stopped.exception.reason_code)
                self.assertEqual([], cli.calls)

    @requirements('RT2-REVIEW-1')
    def test_every_review_job_type_with_its_required_fields_is_accepted(self):
        for job in TYPES:
            for risk in ('low', 'medium', 'high'):
                with self.subTest(job=job, risk=risk):
                    review_runner.check_spec({**self.spec, 'task': valid_block(job, risk)}, self.root)

    @requirements('RT2-REVIEW-2')
    def test_the_worker_task_follows_the_job_type_and_the_spec_risk(self):
        seen = {}
        for job in TYPES:
            with self.subTest(job=job):
                cli = FakeCli()
                work = self.work.with_name('work-' + job)
                review_runner.run('worker', {**self.spec, 'task': valid_block(job, 'low')}, work, self.root,
                                  cli=cli, state_root=self.state)
                task = json.loads((work / 'task.json').read_text())
                self.assertEqual('high' if job == 'security_review' else 'low', task['risk'])
                self.assertEqual(CELLS[job][0], task['family'])
                seen[job] = {k: task[k] for k in ('family', 'operation', 'complexity', 'ambiguity',
                                                   'context_breadth', 'acceptance_strength')}
        self.assertNotEqual(seen['confirmation'], seen['security_review'])
        self.assertEqual(len(TYPES), len({json.dumps(v, sort_keys=True) for v in seen.values()}))

    @requirements('RT2-REVIEW-3')
    def test_the_verifier_task_names_the_worker_family_and_carries_the_spec_risk(self):
        cli = FakeCli()
        self.spec['task'] = valid_block('confirmation', 'low')
        self.run_step('worker', cli)
        self.run_step('verify', cli)
        vtask = json.loads((self.work / 'vtask.json').read_text())
        self.assertEqual(('verification', 'coding', 'low'),
                         (vtask['family'], vtask['verification_for_family'], vtask['risk']))


    @requirements('RT2-REVIEW-3')
    def test_the_verify_step_refuses_a_task_changed_since_the_worker_step(self):
        cli = FakeCli()
        self.spec['task'] = valid_block('security_review')
        self.run_step('worker', cli)
        changed = dict(self.spec, task=valid_block('confirmation', 'low'))
        with self.assertRaises(review_runner.ReviewError) as caught:
            self.run_step('verify', cli, changed)
        self.assertEqual('review_task_changed', caught.exception.reason_code)
        self.assertFalse((self.work / 'vtask.json').exists())

    @requirements('RT2-REVIEW-3')
    def test_a_type_only_or_risk_only_change_is_refused_and_no_verifier_is_routed(self):
        # Acceptance correction (round 2, LOW 3): each field alone; the fake CLI records every call, so "no verifier routed"
        # is shown by the absence of any call after the worker's, not only by a missing vtask.json.
        for changed in (valid_block('code_review', 'high'), valid_block('bounded_research', 'medium')):
            with self.subTest(changed=changed):
                self.setUp()
                cli = FakeCli()
                self.spec['task'] = valid_block('code_review', 'medium')
                self.run_step('worker', cli)
                calls = len(cli.calls)
                with self.assertRaises(review_runner.ReviewError) as caught:
                    self.run_step('verify', cli, dict(self.spec, task=changed))
                self.assertEqual('review_task_changed', caught.exception.reason_code)
                self.assertEqual(calls, len(cli.calls))

    @requirements('RT2-REVIEW-3')
    def test_a_missing_or_foreign_worker_task_record_refuses_the_verify_step(self):
        # Acceptance correction (round 2, custody): the saved task is read only through the runner's own load(): a missing
        # file is review_stage_not_ready and a file the runner did not write (other mode) is review_stage_not_runner_written.
        for damage, code in (('missing', 'review_stage_not_ready'), ('foreign', 'review_stage_not_runner_written')):
            with self.subTest(damage=damage):
                self.setUp()
                cli = FakeCli()
                self.run_step('worker', cli)
                saved = self.work / 'task.json'
                if damage == 'missing':
                    saved.rename(self.work / 'task.json.moved')
                else:
                    saved.chmod(0o644)
                calls = len(cli.calls)
                with self.assertRaises(review_runner.ReviewError) as caught:
                    self.run_step('verify', cli)
                self.assertEqual(code, caught.exception.reason_code)
                self.assertEqual(calls, len(cli.calls))


class ReviewTaskRoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy = enable_providers(deepcopy(load_policy(POLICY_PATH)))

    def worker_task(self, job, risk):
        return review_runner.review_task('t-' + job, valid_block(job, risk), 'review it', ['reviews/x'])

    def expected_first(self, job, risk):
        family, shape = CELLS[job]
        bands = self.policy.get('risk_candidates', {}).get(family, {}).get(shape, {})
        candidates = bands.get(risk) or self.policy['provider_candidates'][family][shape]
        first = candidates[0]
        if 'model' not in first:  # the Codex policy entry: the family route's own model
            route = self.policy['routes']['families'][family][shape]
            return first['provider'], route['model'], route['effort']
        return first['provider'], first['model'], first['effort']

    @requirements('RT2-REVIEW-4')
    def test_each_job_type_reaches_its_intended_policy_cell(self):
        for job in TYPES:
            for risk in ('low', 'medium', 'high'):
                with self.subTest(job=job, risk=risk):
                    route = route_task(self.worker_task(job, risk), self.policy, primary_provider='claude')
                    self.assertEqual(CELLS[job][0], route['routed_family'])
                    # Review round 1, gap c: the exact policy cell (family and shape), not only the first candidate.
                    # _candidate returns the policy's own route object for the chosen cell.
                    cell, _, family = routing._candidate(self.worker_task(job, risk), self.policy, frozenset())
                    self.assertEqual(CELLS[job][0], family)
                    self.assertIs(self.policy['routes']['families'][CELLS[job][0]][CELLS[job][1]], cell)
                    self.assertEqual(self.expected_first(job, risk),
                                     (route['provider'], route['model'], route['effort']))

    @requirements('RT2-REVIEW-4')
    def test_a_confirmation_and_a_security_review_route_differently_and_security_stays_strong(self):
        confirm = route_task(self.worker_task('confirmation', 'low'), self.policy, primary_provider='claude')
        security = route_task(self.worker_task('security_review', 'high'), self.policy, primary_provider='claude')
        self.assertNotEqual((confirm['model'], confirm['effort']), (security['model'], security['effort']))
        self.assertEqual(('codex', 'gpt-6-astra', 'high'), (security['provider'], security['model'], security['effort']))
        self.assertEqual(('claude-opus-5-5', 'high'), (security['verifier']['model'], security['verifier']['effort']))
        self.assertEqual(('claude-sonnet-5-5', 'medium'), (confirm['verifier']['model'], confirm['verifier']['effort']))

    @requirements('RT2-REVIEW-1')
    def test_an_accepted_security_review_keeps_the_strong_worker_and_verifier_child(self):
        # The verifier child is routed from its own task (verifier_task), not from the worker route's advertised
        # verifier; at low or medium risk it would fall to claude-sonnet-5-5 medium, hence the high-risk floor.
        block = valid_block('security_review')
        worker = route_task(review_task_for(block), self.policy, primary_provider='claude')
        verifier = route_task(review_runner.verifier_task('t-v', block, 'check it', ['reviews/x'], worker['provider'],
                                                          'd' * 64), self.policy, primary_provider='claude')
        self.assertEqual(('codex', 'gpt-6-astra', 'high'), (worker['provider'], worker['model'], worker['effort']))
        self.assertEqual(('claude', 'claude-opus-5-5', 'high'),
                         (verifier['provider'], verifier['model'], verifier['effort']))

    @requirements('RT2-REVIEW-5')
    def test_the_shipped_policy_starts_review_cells_on_the_evidence_favoured_models(self):
        def first_two(cells):
            return [(c['provider'], c['model'], c['effort']) for c in cells[:2]]
        p = self.policy
        for risk in ('low', 'medium'):
            self.assertEqual([('codex', 'gpt-6-luna', 'high'), ('claude', 'claude-haiku-5-5', 'high')],
                             first_two(p['risk_candidates']['verification']['bounded'][risk]))
        # High and critical bounded verification keep the shared cell (unchanged by S46r).
        self.assertEqual([('codex', 'gpt-6.1-sol', 'high'), ('claude', 'claude-opus-5-5', 'high')],
                         first_two(p['provider_candidates']['verification']['bounded']))
        self.assertNotIn('high', p['risk_candidates']['verification']['bounded'])
        self.assertEqual([('codex', 'gpt-6.1-sol', 'low'), ('claude', 'claude-haiku-5-5', 'medium')],
                         first_two(p['risk_candidates']['research']['exploratory']['low']))
        for cells in (p['risk_candidates']['research']['exploratory']['medium'],
                      p['risk_candidates']['research']['judgment']['low'],
                      p['risk_candidates']['research']['judgment']['medium']):
            self.assertEqual([('codex', 'gpt-6.1-sol', 'medium'), ('claude', 'claude-sonnet-5-5', 'medium')],
                             first_two(cells))
        self.assertEqual([('codex', 'gpt-6-astra', 'high'), ('claude', 'claude-opus-5-5', 'high')],
                         first_two(p['provider_candidates']['security']['default']))


class ReviewTaskRefusalTextTests(unittest.TestCase):
    @requirements('RT2-REVIEW-6')
    def test_the_bad_spec_next_step_names_the_task_object_and_its_types(self):
        text = refusal_steps.next_step('review_invalid_spec')
        self.assertIn('task', text)
        for job in TYPES:
            self.assertIn(job, text)


if __name__ == '__main__':
    unittest.main()
