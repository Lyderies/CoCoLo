"""Recurring fix (stale collector, 21 November 2026): a review result without a verdict is refused.

A null or missing semantic_verdict on a result for a review (security reviewer or verification worker) was
filled in from the legacy status projection as "pass". It is now refused, never filled in. Results for
other roles keep the legacy projection.
"""
import json
import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests.support  # noqa: F401
from codex_agents.bridge import remove_optional_nulls
from codex_agents.contracts import ResultContractError, validate_result
from tests import golive_native_paths
from tests import test_bridge
from tests import test_contracts
from codex_agents import bridge
from test_framework import requirements
from tests.learning_support import assignment, fake_provider_tools


def body(**changes):
    return {'assignment_id': 'assignment-1', 'status': 'completed', 'summary': 'Reviewed', 'artifacts': [],
            'evidence': [{'criterion_id': 'line-marker', 'type': 'review', 'reference': 'review:x',
                          'outcome': 'pass', 'details': 'ok'}],
            'unverified_claims': [], 'remaining_risks': [], **changes}


class ReviewVerdictRequiredTests(unittest.TestCase):
    def assignment(self, role):
        return {**test_contracts.ContractTests('test_assignment_accepts_bounded_input').assignment(), 'role': role}

    def test_a_missing_verdict_on_a_review_result_is_refused_not_passed(self):
        for role in ('codex_agents_security_reviewer', 'claude_agents_security_reviewer',
                     'codex_agents_verification_worker', 'claude_agents_verification_worker'):
            with self.subTest(role=role), self.assertRaises(ResultContractError) as refused:
                validate_result(body(), assignment=self.assignment(role))
            self.assertEqual('missing_required_fields', refused.exception.reason_code)
            self.assertIn('semantic_verdict', str(refused.exception))

    def test_a_null_verdict_after_the_strict_schema_is_refused_not_passed(self):
        """GUARD on 8ec26a08 (no contract code has changed since): a null verdict on a review, completed or
        blocked, is refused as missing_required_fields, never filled in. Against bf78c373 the completed cases
        are already guards and the blocked cases are red there (they reached invalid_status), as is
        test_a_blocked_review_without_a_verdict_is_refused_not_read_as_blocked."""
        original = json.loads(test_bridge.RESULT_SCHEMA)
        for status in ('completed', 'blocked'):
            normalized = remove_optional_nulls(test_bridge.null_filled(body(status=status)), original)
            for refused_body in (normalized, {**body(status=status), 'semantic_verdict': None}):
                with self.subTest(status=status, normalized=refused_body is normalized), \
                        self.assertRaises(ResultContractError) as refused:
                    validate_result(refused_body, assignment=self.assignment('codex_agents_security_reviewer'))
                self.assertEqual('missing_required_fields', refused.exception.reason_code)

    def test_a_blocked_review_without_a_verdict_is_refused_not_read_as_blocked(self):
        # status "blocked" is projected to a completed run with the verdict "blocked"; the review still has to
        # state it. Likewise an explicit completed execution_state with the verdict left out.
        for role in ('codex_agents_security_reviewer', 'claude_agents_verification_worker'):
            for changes in ({'status': 'blocked'}, {'execution_state': 'completed'},
                            {'status': 'blocked', 'execution_state': 'completed', 'semantic_verdict': None}):
                with self.subTest(role=role, changes=changes), self.assertRaises(ResultContractError) as refused:
                    validate_result(body(**changes), assignment=self.assignment(role))
                self.assertEqual('missing_required_fields', refused.exception.reason_code)

    def test_a_blocked_review_that_states_its_verdict_is_accepted(self):
        checked = validate_result(body(status='blocked', semantic_verdict='blocked'),
                                  assignment=self.assignment('codex_agents_security_reviewer'))
        self.assertEqual('blocked', checked['semantic_verdict'])
        validate_result(body(status='blocked'), assignment=self.assignment('codex_agents_researcher'))

    def test_an_explicit_verdict_is_accepted_and_other_roles_keep_the_legacy_projection(self):
        checked = validate_result(body(semantic_verdict='ready'),
                                  assignment=self.assignment('codex_agents_security_reviewer'))
        self.assertEqual('ready', checked['semantic_verdict'])
        validate_result(body(), assignment=self.assignment('codex_agents_researcher'))
        # A failed review run states no verdict by design (not-applicable), never a pass.
        validate_result(body(status='failed', evidence=[]),
                        assignment=self.assignment('codex_agents_security_reviewer'))


class ReviewLaunchFieldsTests(unittest.TestCase):
    __why_not_scenario__ = 'Provider launch/schema contracts use a local fake CLI and metadata discovery subprocesses, without a service journey.'
    """R0885: actual fake-client output through the bridge parser and result fence."""
    __why_not_scenario__ = 'Fake Codex and Claude clients with the real schema builder and validator prove the result contract; the live provider probe is recorded separately (LIVE-PROBE-review-verdict.md).'

    def setUp(self):
        # D1727: the launch's personal-instructions check reads <account home>/.codex; a CI runner has none.
        golive_native_paths.account_home(self)

    def assigned(self, role='codex_agents_security_reviewer'):
        return {**assignment(), 'role': role, 'model': 'gpt-6-astra'}

    def answer(self, **changes):
        value = bridge.result_preflight(self.assigned())['template']
        value['summary'] = 'Reviewed source.txt.'
        value['evidence'][0].update(type='review', reference='source.txt:1', details='Marker checked.')
        return {**value, **changes}

    def fake_codex(self, value):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            tools, control, export = (root / name for name in ('tools', 'control', 'export'))
            fake_provider_tools(tools)
            control.mkdir()
            export.mkdir()
            (tools / 'codex-last-message.json').write_text(json.dumps(test_bridge.null_filled(value)))
            (tools / 'codex-frames.jsonl').write_text(json.dumps({
                'type': 'turn.completed', 'usage': {'input_tokens': 10, 'output_tokens': 5}}) + '\n')
            assigned = self.assigned()
            def fixture_process(argv, *, stdin_data, environment, cwd, on_frame, **_):
                # Exercise FAKE_CHILD and the real launch/parser/fence. Process supervision has its
                # own native tests; this result-contract test also runs in a process-list sandbox.
                completed = subprocess.run(argv, input=stdin_data, env=environment, cwd=cwd,
                                           capture_output=True, timeout=5)
                self.assertEqual(0, completed.returncode, completed.stderr)
                for line in completed.stdout.splitlines():
                    on_frame(json.loads(line))
                return {'returncode': completed.returncode, 'abort': None}

            with mock.patch.object(bridge, 'run_child', side_effect=fixture_process):
                parsed, report = bridge.run_codex(
                    ledger=None, project_id='fixture', route={'model': 'gpt-6-astra', 'effort': 'high'},
                    assignment=assigned, export=export, control=control, schema=test_bridge.RESULT_SCHEMA,
                    environ={'PATH': os.defpath}, deadline_seconds=5, executable=str(tools / 'codex'),
                    role_prompt='Review the marker.')
            strict = json.loads((control / 'result.schema.json').read_text())
            self.assertEqual('result', report['outcome'], report)
            self.assertEqual('gpt-6-astra', report['observed_model'])
            self.assertEqual(5, report['usage']['output_tokens'])
            return parsed, report, strict

    @requirements('R0885-RESULT')
    def test_schema_does_not_offer_the_null_verdict_that_the_fake_child_gets_fenced_for(self):
        parsed, report, strict = self.fake_codex(self.answer(semantic_verdict=None))
        self.assertNotIn('semantic_verdict', parsed)
        _, report, fenced, _, terminal, reason = bridge.prepare_dispatch_result(self.assigned(), parsed, report)
        self.assertEqual((True, 'failed', 'missing_required_fields'), (fenced, terminal, reason))
        with self.assertRaisesRegex(ResultContractError, 'missing required fields: semantic_verdict'):
            validate_result(parsed, assignment=self.assigned())
        # Red before the fix: this null is legal in the exact --output-schema sent to FAKE_CHILD.
        self.assertNotIn({'type': 'null'}, strict['properties']['semantic_verdict'].get('anyOf', []))

    @requirements('R0885-RESULT')
    def test_correct_positive_and_negative_fake_reviews_validate_without_repair(self):
        for verdict, outcome in (('ready', 'pass'), ('not-ready', 'fail'), ('blocked', 'not_run')):
            value = self.answer(semantic_verdict=verdict, status='blocked' if verdict == 'blocked' else 'completed')
            value['evidence'][0]['outcome'] = outcome
            with self.subTest(verdict=verdict):
                parsed, report, _ = self.fake_codex(value)
                checked = validate_result(parsed, assignment=self.assigned())
                finished, _, fenced, _, _, reason = bridge.prepare_dispatch_result(self.assigned(), parsed, report)
                self.assertEqual(verdict, checked['semantic_verdict'])
                self.assertEqual(parsed, finished)
                self.assertEqual((False, None), (fenced, reason))

    @requirements('R0885-RESULT')
    def test_both_provider_launches_require_review_verdicts_and_preserve_the_published_schema(self):
        original = json.loads(test_bridge.RESULT_SCHEMA)
        for provider in ('codex', 'claude'):
            for role in ('security_reviewer', 'verification_worker'):
                with self.subTest(provider=provider, role=role), tempfile.TemporaryDirectory() as folder:
                    root = Path(folder)
                    argv, _, normalization = bridge.provider_adapter(provider).bridge_launch(
                        bridge, route={'model': 'gpt-6-astra', 'effort': 'high'},
                        assignment=self.assigned(f'{provider}_agents_{role}'), role_prompt='Review.',
                        export=root, control=root, schema=test_bridge.RESULT_SCHEMA, executable='/fixture/client',
                        **({'max_turns': 8} if provider == 'claude' else {}))
                    strict = (json.loads(Path(argv[argv.index('--output-schema') + 1]).read_text())
                              if provider == 'codex' else json.loads(argv[argv.index('--json-schema') + 1]))
                    self.assertEqual(original, normalization)
                    self.assertEqual(original['properties']['semantic_verdict'], strict['properties']['semantic_verdict'])
                    self.assertEqual(original, json.loads(test_bridge.RESULT_SCHEMA))

    @requirements('R0885-RESULT')
    def test_evidence_coverage_and_uniqueness_still_refuse_bad_reviews(self):
        good = self.answer(semantic_verdict='ready')
        for evidence, reason in (([], 'missing_evidence'), (good['evidence'] * 2, 'duplicate_criterion')):
            with self.subTest(reason=reason), self.assertRaises(ResultContractError) as refused:
                validate_result({**good, 'evidence': evidence}, assignment=self.assigned())
            self.assertEqual(reason, refused.exception.reason_code)

    @requirements('R0885-RESULT')
    def test_nonreview_legacy_and_failed_review_results_keep_their_contract(self):
        original, strict = bridge.codex_schemas(test_bridge.RESULT_SCHEMA, assignment=assignment())
        self.assertEqual(bridge.strict_output_schema(original), json.loads(strict))
        legacy = self.answer()
        for key in test_bridge.OPTIONAL_RESULT_KEYS:
            legacy.pop(key, None)
        self.assertEqual(legacy, validate_result(legacy, assignment=assignment()))
        failed = self.answer(status='failed', execution_state='failed', semantic_verdict='not-applicable', evidence=[])
        self.assertEqual(failed, validate_result(failed, assignment=self.assigned()))

    @requirements('R0885-RESULT')
    def test_requirement_catalogue_and_module_registration_have_no_metadata_errors(self):
        import parallel_tests
        with contextlib.redirect_stdout(io.StringIO()):
            *_, errors = parallel_tests.metadata()
        self.assertEqual([], errors)
        print(json.dumps({'metadata_errors': errors}))


if __name__ == '__main__':
    unittest.main()
