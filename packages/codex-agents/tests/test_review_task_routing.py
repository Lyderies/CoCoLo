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
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from tests.support import resolved_codex
from test_framework import requirements
from tests.test_review_runner import FakeCli
from tests.test_routing_risk import POLICY_PATH, enable_providers

from codex_agents import refusal_steps, review_runner, routing
from codex_agents.admission_metadata import ProviderStateSnapshot
from codex_agents.contracts import ContractError
from codex_agents.learning_contracts import content_digest
from codex_agents.routing import load_policy, route_task

TYPES = ('lookup', 'summary', 'bounded_research', 'open_research', 'confirmation', 'code_review',
         'design_review', 'security_review', 'verification')

# The policy cell each job type is meant to reach (family, shape) — RESEARCH-0.4.0-model-routing-deep.md s5.
CELLS = {
    'lookup': ('inventory', 'exploratory'),
    'summary': ('inventory', 'exploratory'),
    'bounded_research': ('research', 'bounded_research'),
    'open_research': ('research', 'judgment'),
    'confirmation': ('coding', 'exploratory'),
    'code_review': ('coding', 'judgment'),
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

    def route_with_client(self, task, version, policy=None):
        return route_task(task, policy or self.policy, primary_provider='claude', **resolved_codex(version))

    @requirements('CC-1')
    def test_security_worker_uses_runnable_astra_for_resolved_client(self):
        # R109R-1 (D1797): the security worker is Claude Opus; Astra is the Codex verifier and keeps the client fallback.
        task = self.worker_task('security_review', 'high')
        for version, model in ((None, 'gpt-6-astra'), ('0.169.0', 'gpt-6-astra'),
                               ('0.177.0', 'gpt-6.3-astra'), ('0.177.1', 'gpt-6.3-astra')):
            with self.subTest(version=version):
                route = self.route_with_client(task, version)
                self.assertEqual(('claude', 'claude-opus-5-5', 'high'),
                                 (route['provider'], route['model'], route['effort']))
                verifier = route['verifier']
                self.assertEqual(('codex', model, 'medium'),
                                 (verifier['provider'], verifier['model'], verifier['effort']))
                fallbacks = [row['client_model_fallback'] for row in route['availability']['candidates']
                             if 'client_model_fallback' in row]
                self.assertEqual(model == 'gpt-6-astra', bool(fallbacks))
                if fallbacks:
                    self.assertEqual({'from': 'gpt-6.3-astra', 'to': model, 'effort': 'medium',
                                      'client_version': version, 'minimum_client_version': '0.177.0'},
                                     fallbacks[0])

    @requirements('CC-1')
    def test_eligible_alternatives_use_each_models_resolved_client(self):
        policy = deepcopy(self.policy)
        codex = {'model': 'gpt-6.3-astra', 'effort': 'high'}
        claude = {'model': 'claude-sonnet-5-5', 'effort': 'high'}
        policy['routes']['families']['security']['default']['alternatives'] = [codex, claude]
        # R109R-1: the shipped security cell now starts on Claude; this test exercises the Codex worker's alternatives.
        policy['provider_candidates']['security']['default'].sort(key=lambda entry: entry['provider'] != 'codex')
        task = self.worker_task('security_review', 'high')
        registry, catalogue = routing.installed_context()
        gated_claude = replace(catalogue, models={
            **catalogue.models,
            claude['model']: {**catalogue.models[claude['model']], 'minimum_client_version': '2.1.100'},
        })

        for test_catalogue, claude_version, expected in (
            (catalogue, None, [claude]),
            (gated_claude, '2.1.150', [claude]),
            (gated_claude, '2.1.50', []),
        ):
            with self.subTest(claude_version=claude_version):
                snapshot = ProviderStateSnapshot('fixture-project', 1, {
                    'codex': {'state': 'ample', 'client_version': '0.169.0'},
                    'claude': {'state': 'ample', 'client_version': claude_version},
                })
                with patch.object(routing, 'installed_context', return_value=(registry, test_catalogue)):
                    route = route_task(task, policy, primary_provider='claude',
                                       provider_snapshot=snapshot, project_id='fixture-project')
                self.assertEqual('codex', route['provider'])
                self.assertEqual([{'model': 'gpt-6-astra', 'effort': 'medium'}, *expected],
                                 route['selection']['eligible'])

    @requirements('CC-1')
    def test_advertised_and_dispatched_verifiers_use_resolved_client(self):
        policy = deepcopy(self.policy)
        policy['verification']['by_risk']['high'] = {'model': 'gpt-6.3-astra', 'effort': 'high'}
        block = valid_block('design_review', 'high')
        task = review_task_for(block)
        for snapshot, version, model in ((False, None, 'gpt-6-astra'), (True, None, 'gpt-6-astra'),
                                         (True, '0.169.0', 'gpt-6-astra'), (True, '0.177.1', 'gpt-6.3-astra')):
            with self.subTest(snapshot=snapshot, version=version):
                options = resolved_codex(version) if snapshot else {}
                worker = route_task(task, policy, primary_provider='claude', **options)
                self.assertEqual('claude', worker['provider'])
                child_task = review_runner.verifier_task('t-v', block, 'check it', ['reviews/x'],
                                                         worker['provider'], 'd' * 64)
                child = route_task(child_task, policy, primary_provider='claude', **options)
                for route, selection in ((worker, worker['verifier']), (child, child)):
                    self.assertEqual(('codex', model, 'high'),
                                     (selection['provider'], selection['model'], selection['effort']))
                    audit = [row for row in route['availability']['candidates'] if 'client_model_fallback' in row]
                    expected = [] if model == 'gpt-6.3-astra' else [{
                        'phase': 'verifier', 'provider': 'codex', 'client_model_fallback': {
                            'from': 'gpt-6.3-astra', 'to': model, 'effort': 'high',
                            'client_version': version, 'minimum_client_version': '0.177.0',
                        },
                    }]
                    self.assertEqual(expected, audit)

    @requirements('CC-1')
    def test_verifier_substitution_preserves_the_floor_and_independence(self):
        block = valid_block('design_review', 'high')
        worker = review_task_for(block)
        child = review_runner.verifier_task('t-v', block, 'check it', ['reviews/x'], 'claude', 'd' * 64)
        registry, catalogue = routing.installed_context()
        too_weak = 'gpt-6.1-sol'
        restricted = deepcopy(self.policy)
        restricted['provider_routing']['providers']['codex']['models'] = [too_weak]
        restricted['provider_config_digest'] = content_digest(restricted['provider_routing'])
        for fallbacks, policy, expected in (
            ((too_weak, 'gpt-6-astra'), self.policy, 'gpt-6-astra'),
            ((too_weak,), self.policy, None),
            ((too_weak,), restricted, None),
        ):
            custom = replace(catalogue, fallbacks={**catalogue.fallbacks, 'gpt-6.3-astra': fallbacks})
            with patch.object(routing, 'installed_context', return_value=(registry, custom)):
                for task in (worker, child):
                    with self.subTest(fallbacks=fallbacks, restricted=policy is restricted, family=task['family']):
                        if expected is None:
                            with self.assertRaisesRegex(ContractError, 'same-provider fallback.*verifier floor'):
                                self.route_with_client(task, '0.169.0', policy)
                            continue
                        route = self.route_with_client(task, '0.169.0', policy)
                        verifier = route['verifier'] if task is worker else route
                        if task is worker:
                            self.assertEqual(('claude', 'claude-opus-5-5', 'medium'),
                                             (route['provider'], route['model'], route['effort']))
                        self.assertEqual(('codex', expected, 'low'),
                                         (verifier['provider'], verifier['model'], verifier['effort']))
                        self.assertTrue(verifier.get('independent', True))

    @requirements('CC-1')
    def test_client_capability_refuses_when_same_provider_fallback_is_excluded(self):
        policy = deepcopy(self.policy)
        policy['provider_routing']['providers']['codex']['models'] = ['gpt-6.3-astra']
        policy['provider_config_digest'] = content_digest(policy['provider_routing'])
        with self.assertRaisesRegex(ContractError, r'gpt-6\.3-astra.*0\.177\.0.*0\.169\.0'):
            self.route_with_client(self.worker_task('security_review', 'high'), '0.169.0', policy)
        policy['verification']['by_risk']['high'] = {'model': 'gpt-6.3-astra', 'effort': 'high'}
        with self.assertRaisesRegex(ContractError, r'gpt-6\.3-astra.*0\.177\.0.*0\.169\.0'):
            self.route_with_client(self.worker_task('design_review', 'high'), '0.169.0', policy)

    @requirements('AS-6')
    def test_per_provider_cell_first_choices_for_every_review_type_and_risk(self):
        """Reorder each cell to exercise both provider choices, not production priority."""
        expected = {
            'lookup': ('claude-haiku-5-5', 'medium', 'gpt-6-luna', 'high'),
            'summary': ('claude-haiku-5-5', 'medium', 'gpt-6-luna', 'high'),
            'bounded_research': ('claude-sonnet-5-5', 'high', 'gpt-6-luna', 'high'),
            'open_research': ('claude-sonnet-5-5', 'medium', 'gpt-6.1-sol', 'medium'),
            'confirmation': ('claude-sonnet-5-5', 'medium', 'gpt-6.2-sol', 'medium'),
            'code_review': ('claude-sonnet-5-5', 'high', 'gpt-6.1-sol', 'high'),
            'design_review': ('claude-opus-5-5', 'medium', 'gpt-6.3-astra', 'low'),
            'security_review': ('claude-opus-5-5', 'high', 'gpt-6.3-astra', 'medium'),
            'verification': ('claude-haiku-5-5', 'high', 'gpt-6-luna', 'high'),
        }
        for job in review_runner.REVIEW_TYPES:
            for risk in ('low', 'medium', 'high'):
                if job == 'security_review' and risk != 'high':
                    continue
                with self.subTest(job=job, risk=risk):
                    task = self.worker_task(job, risk)
                    cell, _, family = routing._candidate(task, self.policy, frozenset())
                    self.assertIs(self.policy['routes']['families'][family][CELLS[job][1]], cell)
                    for provider, index in (('claude', 0), ('codex', 2)):
                        only = deepcopy(self.policy)
                        family, shape = CELLS[job]
                        entries = only.get('risk_candidates', {}).get(family, {}).get(shape, {}).get(risk)
                        if entries is None:
                            entries = only['provider_candidates'][family][shape]
                        entries.sort(key=lambda entry: entry['provider'] != provider)
                        route = route_task(task, only, primary_provider=provider, **resolved_codex('0.177.1'))
                        self.assertEqual((expected[job][index], expected[job][index + 1]),
                                         (route['model'], route['effort']))

    def expected_first(self, job, risk):
        family, shape = CELLS[job]
        bands = self.policy.get('risk_candidates', {}).get(family, {}).get(shape, {})
        candidates = bands.get(risk) or self.policy['provider_candidates'][family][shape]
        first = candidates[0]
        if 'model' not in first:  # the Codex policy entry: the family route's own model
            route = self.policy['routes']['families'][family][shape]
            return first['provider'], route['model'], route['effort']
        return first['provider'], first['model'], first['effort']

    @requirements('AS-6')
    def test_judgment_review_verifier_floor_in_production_order(self):
        # Each tuple is one rung in the review table; ties are valid floors.
        ranks = {
            ('claude-sonnet-5-5', 'medium'): 1,
            ('gpt-6.2-sol', 'medium'): 1,
            ('gpt-6.1-sol', 'medium'): 1,
            ('claude-sonnet-5-5', 'high'): 2,
            ('gpt-6.1-sol', 'high'): 2,
            ('claude-opus-5-5', 'medium'): 3,
            ('gpt-6.3-astra', 'low'): 3,
            ('claude-opus-5-5', 'high'): 4,
            ('gpt-6.3-astra', 'medium'): 4,
        }
        for job in ('confirmation', 'code_review', 'design_review', 'security_review'):
            for risk in (('high',) if job == 'security_review' else ('low', 'medium', 'high')):
                with self.subTest(job=job, risk=risk):
                    worker = self.route_with_client(self.worker_task(job, risk), '0.177.1')
                    verifier = worker['verifier']
                    other = 'codex' if worker['provider'] == 'claude' else 'claude'
                    self.assertEqual(other, verifier['provider'])
                    self.assertGreaterEqual(ranks[(verifier['model'], verifier['effort'])],
                                            ranks[(worker['model'], worker['effort'])])
                    if risk in ('low', 'medium'):
                        self.assertEqual(risk, verifier['risk_band'])
                    child = route_task(review_runner.verifier_task('t-v', valid_block(job, risk), 'check it',
                                                                    ['reviews/x'], worker['provider'], 'd' * 64),
                                       self.policy, primary_provider='claude', **resolved_codex('0.177.1'))
                    self.assertEqual((verifier['provider'], verifier['model'], verifier['effort']),
                                     (child['provider'], child['model'], child['effort']))

    @requirements('AS-6')
    def test_allowed_floor_admits_independent_verifier_after_excluded_risk_model(self):
        policy = deepcopy(self.policy)
        policy['verification']['by_risk']['low'] = {'model': 'gpt-6-luna', 'effort': 'low'}
        policy['provider_routing']['providers']['codex']['models'] = ['gpt-6.1-sol']
        policy['provider_config_digest'] = content_digest(policy['provider_routing'])

        route = route_task(self.worker_task('code_review', 'low'), policy, primary_provider='claude')
        self.assertEqual('claude', route['provider'])
        self.assertEqual(('codex', 'gpt-6.1-sol', 'high'),
                         (route['verifier']['provider'], route['verifier']['model'],
                          route['verifier']['effort']))

    @requirements('AS-6')
    def test_excluded_floor_cannot_route_as_independent_verifier(self):
        policy = deepcopy(self.policy)
        policy['verification']['by_risk']['low'] = {'model': 'gpt-6-luna', 'effort': 'low'}
        policy['provider_routing']['providers']['codex']['models'] = ['gpt-6-luna']
        policy['provider_config_digest'] = content_digest(policy['provider_routing'])

        route = route_task(self.worker_task('code_review', 'low'), policy, primary_provider='claude')
        self.assertEqual('claude', route['provider'])
        self.assertEqual('claude', route['verifier']['provider'])
        self.assertFalse(route['verifier']['independent'])

    @requirements('RT2-REVIEW-4')
    def test_each_job_type_reaches_its_intended_policy_cell(self):
        for job in TYPES:
            for risk in ('low', 'medium', 'high'):
                with self.subTest(job=job, risk=risk):
                    route = self.route_with_client(self.worker_task(job, risk), '0.177.1')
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
        security = self.route_with_client(self.worker_task('security_review', 'high'), '0.177.1')
        self.assertNotEqual((confirm['model'], confirm['effort']), (security['model'], security['effort']))
        self.assertEqual(('claude', 'claude-opus-5-5', 'high'), (security['provider'], security['model'], security['effort']))
        self.assertEqual(('gpt-6.3-astra', 'medium'), (security['verifier']['model'], security['verifier']['effort']))
        self.assertEqual(('gpt-6.1-sol', 'medium'), (confirm['verifier']['model'], confirm['verifier']['effort']))

    @requirements('RT2-REVIEW-1')
    def test_an_accepted_security_review_keeps_the_strong_worker_and_verifier_child(self):
        # The verifier child is routed from its own task (verifier_task), not from the worker route's advertised
        # verifier; at low or medium risk it would fall to claude-sonnet-5-5 medium, hence the high-risk floor.
        block = valid_block('security_review')
        worker = self.route_with_client(review_task_for(block), '0.177.1')
        verifier = route_task(review_runner.verifier_task('t-v', block, 'check it', ['reviews/x'], worker['provider'],
                                                          'd' * 64), self.policy, primary_provider='claude', **resolved_codex('0.177.1'))
        self.assertEqual(('claude', 'claude-opus-5-5', 'high'), (worker['provider'], worker['model'], worker['effort']))
        self.assertEqual(('codex', 'gpt-6.3-astra', 'medium'),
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
        self.assertEqual([('codex', 'gpt-6-luna', 'high'), ('claude', 'claude-haiku-5-5', 'high')],
                         first_two(p['provider_candidates']['verification']['bounded']))
        self.assertNotIn('high', p['risk_candidates']['verification']['bounded'])
        self.assertEqual([('codex', 'gpt-6.1-sol', 'low'), ('claude', 'claude-sonnet-5-5', 'medium')],
                         first_two(p['risk_candidates']['research']['exploratory']['low']))
        self.assertEqual([('codex', 'gpt-6.1-sol', 'medium'), ('claude', 'claude-sonnet-5-5', 'medium')],
                         first_two(p['risk_candidates']['research']['exploratory']['medium']))
        for risk in ('low', 'medium'):
            self.assertEqual([('claude', 'claude-sonnet-5-5', 'medium'), ('codex', 'gpt-6.1-sol', 'medium')],
                             first_two(p['risk_candidates']['research']['judgment'][risk]))
        self.assertEqual([('claude', 'claude-opus-5-5', 'high'), ('codex', 'gpt-6.3-astra', 'medium')],
                         first_two(p['provider_candidates']['security']['default']))


class ModelTable109rTests(unittest.TestCase):
    """109r (D1797, owner answering Q1797): security reviews work on Claude Opus and verify on Codex Astra 6.3."""

    @classmethod
    def setUpClass(cls):
        cls.policy = enable_providers(deepcopy(load_policy(POLICY_PATH)))

    def worker(self, version):
        task = review_runner.review_task('t-sec', valid_block('security_review'), 'review it', ['reviews/x'])
        return route_task(task, self.policy, primary_provider='claude', **resolved_codex(version))

    @requirements('R109R-1')
    def test_security_review_high_routes_opus_worker_and_astra_63_verifier(self):
        block = valid_block('security_review')
        for primary in ('claude', 'codex'):
            with self.subTest(primary=primary):
                task = review_runner.review_task('t-sec', block, 'review it', ['reviews/x'])
                worker = route_task(task, self.policy, primary_provider=primary, **resolved_codex('0.177.1'))
                self.assertEqual(('claude', 'claude-opus-5-5', 'high'),
                                 (worker['provider'], worker['model'], worker['effort']))
                self.assertEqual(('codex', 'gpt-6.3-astra', 'medium'),
                                 (worker['verifier']['provider'], worker['verifier']['model'],
                                  worker['verifier']['effort']))
                child = route_task(review_runner.verifier_task('t-v', block, 'check it', ['reviews/x'],
                                                               worker['provider'], 'd' * 64),
                                   self.policy, primary_provider=primary, **resolved_codex('0.177.1'))
                self.assertEqual(('codex', 'gpt-6.3-astra', 'medium'),
                                 (child['provider'], child['model'], child['effort']))

    @requirements('R109R-1')
    def test_security_verifier_falls_back_to_astra_6_on_an_older_codex_client(self):
        for version in (None, '0.169.0'):
            with self.subTest(version=version):
                worker = self.worker(version)
                self.assertEqual(('claude', 'claude-opus-5-5', 'high'),
                                 (worker['provider'], worker['model'], worker['effort']))
                verifier = worker['verifier']
                self.assertEqual(('codex', 'gpt-6-astra', 'medium'),
                                 (verifier['provider'], verifier['model'], verifier['effort']))
                self.assertTrue(verifier.get('independent', True))

    @requirements('R109R-1')
    def test_security_cell_keeps_one_candidate_of_each_provider(self):
        cell = [(c['provider'], c['model'], c['effort'])
                for c in self.policy['provider_candidates']['security']['default']]
        self.assertEqual([('claude', 'claude-opus-5-5', 'high'), ('codex', 'gpt-6.3-astra', 'medium')], cell)
        self.assertEqual({'codex': {'model': 'gpt-6.3-astra', 'effort': 'medium'},
                          'claude': {'model': 'claude-opus-5-5', 'effort': 'high'}},
                         self.policy['verification']['by_cell']['security.default'])

    @requirements('R109R-2')
    def test_no_research_cell_routes_haiku_as_a_worker(self):
        research = {'provider_candidates': self.policy['provider_candidates']['research'],
                    'risk_candidates': self.policy['risk_candidates']['research']}
        self.assertNotIn('claude-haiku-5-5', json.dumps(research))
        bounded = self.policy['provider_candidates']['research']['bounded'][0]
        self.assertEqual(('claude', 'claude-sonnet-5-5', 'high'),
                         (bounded['provider'], bounded['model'], bounded['effort']))
        low = self.policy['risk_candidates']['research']['exploratory']['low']
        self.assertEqual([('codex', 'gpt-6.1-sol', 'low'), ('claude', 'claude-sonnet-5-5', 'medium')],
                         [(c['provider'], c['model'], c['effort']) for c in low])

    @requirements('R109R-3')
    def test_other_cells_are_unchanged(self):
        def cell(entries):
            return [(c['provider'], c['model'], c['effort']) for c in entries]
        pc = self.policy['provider_candidates']
        self.assertEqual([('claude', 'claude-sonnet-5-5', 'high'), ('codex', 'gpt-6-luna', 'high')],
                         cell(pc['research']['bounded_research']))
        self.assertEqual([('claude', 'claude-sonnet-5-5', 'medium'), ('codex', 'gpt-6.1-sol', 'medium')],
                         cell(pc['research']['judgment']))
        self.assertEqual([('claude', 'claude-haiku-5-5', 'medium'), ('codex', 'gpt-6-luna', 'high')],
                         cell(pc['inventory']['exploratory']))
        self.assertEqual([('codex', 'gpt-6-luna', 'high'), ('claude', 'claude-haiku-5-5', 'high')],
                         cell(pc['verification']['bounded']))
        self.assertEqual(('gpt-6.3-astra', 'medium'),
                         (self.policy['routes']['families']['security']['default']['model'],
                          self.policy['routes']['families']['security']['default']['effort']))
        self.assertEqual({'codex': {'model': 'gpt-6.3-astra', 'effort': 'low'},
                          'claude': {'model': 'claude-opus-5-5', 'effort': 'medium'}},
                         self.policy['verification']['by_cell']['planning.synthesis'])


class ReviewTaskRefusalTextTests(unittest.TestCase):
    @requirements('RT2-REVIEW-6')
    def test_the_bad_spec_next_step_names_the_task_object_and_its_types(self):
        text = refusal_steps.next_step('review_invalid_spec')
        self.assertIn('task', text)
        for job in TYPES:
            self.assertIn(job, text)


if __name__ == '__main__':
    unittest.main()
