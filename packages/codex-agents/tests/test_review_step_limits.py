"""110L: every review step has its own time limit and reply cap, each at least its job's real budget.

review_runner.project_cli used to give every step 15 s and 1 MiB, so a real dispatch (up to PREPARE_WAIT_SECONDS plus the
child's time), a first billing probe and the operational checks were cut and shown as `review_step_unreadable` (D1819).
The budgets here are derived from the product's own constants, never copied.
"""
import ast
import contextlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from codex_agents import review_runner, runner_proc
from test_framework import requirements

ORCHESTRATION = Path(review_runner.__file__).parent

# Every review step the runner may run (its `call(..., '<name>', ...)` literals are checked against this list by AST).
BILLING_PROBE = ('--billing-probe',)


def _called_steps() -> set[str]:
    """The command names review_runner._run passes to its `call` (second positional argument, a string literal)."""
    tree = ast.parse((ORCHESTRATION / 'review_runner.py').read_text())
    names = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'call'
                and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)):
            names.add(node.args[1].value)
    return names


def _checks_manifest(root: Path, timeouts: list[int]) -> None:
    folder = root / '.codex' / 'orchestration'
    folder.mkdir(parents=True, exist_ok=True)
    entry = lambda name, seconds: {'check_id': name, 'driver': 'python-wrapper', 'argv': ['./x'],  # noqa: E731
                                   'executable_sha256': '0' * 64, 'interpreter_sha256': None, 'runtime_tree': None,
                                   'timeout_seconds': seconds}
    half = max(1, len(timeouts) // 2)
    (folder / 'operational-checks.json').write_text(json.dumps({
        'version': 1,
        'deterministic_checks': [entry('d%d' % i, s) for i, s in enumerate(timeouts[:half])],
        'security_checks': [entry('s%d' % i, s) for i, s in enumerate(timeouts[half:])]}))


class ReviewStepLimitTests(unittest.TestCase):
    def setUp(self):
        self.project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        _checks_manifest(self.project, [20, 20])

    def limits(self, name, *args):
        return review_runner.step_limits(name, args, self.project)

    @requirements('L110-3')
    def test_every_step_the_runner_calls_is_in_the_limit_table(self):
        steps = _called_steps()
        self.assertGreaterEqual(len(steps), 10, steps)
        for name in sorted(steps):
            with self.subTest(step=name):
                self.assertIn(name, review_runner.REVIEW_STEPS, 'a review step with no entry in the limit table')
        for name in review_runner.REVIEW_STEPS:
            self.assertIn(name, steps, 'a table entry for a step the runner never runs')

    @requirements('L110-1', 'L110-3')
    def test_dispatch_limit_covers_prepare_child_wait_and_stop_wait(self):
        from codex_agents.client_runtime import DISPATCH_STOP_WAIT_SECONDS
        from codex_agents.contracts import effective_dispatch_limits
        from codex_agents.preparation_reasons import PREPARE_WAIT_SECONDS
        bounds = {'bounds': dict(review_runner.REVIEW_CHILD_BOUNDS)}
        seconds, _ = effective_dispatch_limits(bounds, bounds)
        budget = PREPARE_WAIT_SECONDS + (seconds + 60) + DISPATCH_STOP_WAIT_SECONDS
        timeout, _ = self.limits('dispatch')
        self.assertGreater(timeout, budget, 'the limit must leave a margin over the whole dispatch budget')
        self.assertGreater(budget, 15)

    @requirements('L110-1', 'L110-3')
    def test_billing_probe_limit_covers_the_probe_deadline_and_its_socket_wait(self):
        from codex_agents.bridge import PROBE_DEADLINE_SECONDS
        timeout, _ = self.limits('provider-observe', *BILLING_PROBE)
        self.assertGreater(timeout, PROBE_DEADLINE_SECONDS)
        plain, _ = self.limits('provider-observe')
        self.assertGreaterEqual(plain, 60, 'a plain observation waits on the account socket up to 60 s')
        self.assertLess(plain, timeout)

    @requirements('L110-1', 'L110-3')
    def test_operational_checks_limit_covers_the_manifest_timeouts_and_is_bounded(self):
        timeout, _ = self.limits('learning-run-operational-checks')
        self.assertGreater(timeout, 40)
        _checks_manifest(self.project, [600, 900, 1200, 1800])
        longer, _ = self.limits('learning-run-operational-checks')
        self.assertGreater(longer, 4500)
        _checks_manifest(self.project, [1800] * 64)
        biggest, _ = self.limits('learning-run-operational-checks')
        self.assertEqual(review_runner.OPERATIONAL_CHECKS_MAX_SECONDS, biggest, 'a huge manifest is bounded')
        (self.project / '.codex/orchestration/operational-checks.json').write_text('not json')
        unreadable, _ = self.limits('learning-run-operational-checks')
        self.assertGreaterEqual(unreadable, 60, 'an unreadable manifest is refused quickly by the CLI itself')

    @requirements('T110-2')
    def test_operational_checks_limit_is_derived_from_the_manifest_path_the_product_reads(self):
        from codex_agents import installed_helpers
        manifest = self.project / '.codex' / 'orchestration' / 'operational-checks.json'
        fallback = review_runner.OPEN_STEP_SECONDS + review_runner.STEP_MARGIN_SECONDS
        self.assertEqual(120, fallback)
        timeouts = [300, 450, 600, 900]  # sums well above the 120 s fallback
        _checks_manifest(self.project, timeouts)
        self.assertTrue(manifest.is_file(), 'the manifest is at the path the CLI and the validator read')
        expected = (sum(timeouts) + len(timeouts) * review_runner.OPERATIONAL_CHECK_START_SECONDS
                    + review_runner.STEP_MARGIN_SECONDS)
        self.assertGreater(expected, fallback)
        self.assertEqual((expected, 2 << 20), self.limits('learning-run-operational-checks'))
        # project_cli hands exactly this derived value to the process runner
        with mock.patch.object(installed_helpers, 'protected_helper',
                               return_value=contextlib.nullcontext(self.project / 'cli.py')), \
                mock.patch.object(review_runner, '_claude_primary_caller', return_value=True), \
                mock.patch.object(runner_proc, 'run',
                                  return_value=runner_proc.Result(0, b'{"ready":true}', b'', False, False)) as run:
            review_runner.project_cli(self.project)('learning-run-operational-checks')
        self.assertEqual(expected, run.call_args.kwargs['timeout'])
        # a manifest anywhere else is not read: only the fallback applies
        manifest.rename(self.project / 'operational-checks.json')
        self.assertEqual(fallback, self.limits('learning-run-operational-checks')[0])

    @requirements('L110-1', 'L110-3')
    def test_open_record_and_close_steps_get_about_a_minute(self):
        for name in ('learning-open-orchestration', 'learning-open-host-run', 'learning-record-host-result',
                     'learning-record-operational-qa', 'learning-close-orchestration', 'learning-route',
                     'validate-assignment', 'result-preflight'):
            with self.subTest(step=name):
                timeout, _ = self.limits(name)
                self.assertGreaterEqual(timeout, 60)
                self.assertLessEqual(timeout, 120)

    @requirements('L110-2', 'L110-3')
    def test_reply_caps_have_headroom_over_the_largest_legitimate_reply(self):
        from codex_agents.result_contracts import MAX_RESULT_BODY_BYTES
        _, cap = self.limits('dispatch')
        self.assertGreaterEqual(cap, MAX_RESULT_BODY_BYTES + (1 << 20), 'a 1 MiB result plus its wrapper must fit')
        for name in review_runner.REVIEW_STEPS:
            with self.subTest(step=name):
                _, cap = self.limits(name)
                self.assertGreaterEqual(cap, 2 << 20)

    @requirements('L110-1')
    def test_a_command_that_is_not_a_review_step_keeps_fifteen_seconds_and_one_mebibyte(self):
        self.assertEqual((15, 1 << 20), self.limits('learning-update-check'))
        self.assertEqual((15, 1 << 20), self.limits('inventory'))

    @requirements('L110-1', 'L110-2')
    def test_project_cli_hands_the_table_to_the_process_runner_on_both_paths(self):
        from codex_agents import installed_helpers
        for claude in (True, False):
            for name, args in (('dispatch', ()), ('provider-observe', BILLING_PROBE),
                               ('learning-run-operational-checks', ())):
                with self.subTest(claude=claude, step=name), \
                        mock.patch.object(installed_helpers, 'protected_helper',
                                          return_value=contextlib.nullcontext(self.project / 'cli.py')), \
                        mock.patch.object(review_runner, '_claude_primary_caller', return_value=claude), \
                        mock.patch.object(runner_proc, 'run',
                                          return_value=runner_proc.Result(0, b'{"ready":true}', b'', False, False)) as run:
                    self.assertEqual({'ready': True}, review_runner.project_cli(self.project)(name, *args))
                expected = review_runner.step_limits(name, args, self.project)
                self.assertEqual(expected, (run.call_args.kwargs['timeout'], run.call_args.kwargs['limit']))
                self.assertGreater(expected[0], 15 if name != 'learning-run-operational-checks' else 40)

    @requirements('L110-3')
    def test_socket_client_timeouts_on_the_review_path_cover_their_jobs(self):
        """Each literal client timeout on the review path, by (function, client class), against the job it serves.
        Short ones are deliberate: a per-poll exchange (DispatchClient, 2 s) is repeated until the child ends, and an
        unacknowledged cancel (ControlClient, 2 s) is never counted as a confirmed cleanup."""
        from codex_agents.service_transport import MAX_TIMEOUT_SECONDS
        tree = ast.parse((ORCHESTRATION / 'client_runtime.py').read_text())
        found = {}
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef):
                continue
            for node in ast.walk(function):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                        and node.func.id in {'AccountClient', 'ControlClient', 'DispatchClient'}):
                    for keyword in node.keywords:
                        if keyword.arg == 'timeout':
                            found.setdefault((function.name, node.func.id), []).append(ast.unparse(keyword.value))
        jobs = {
            # (function, client): (minimum seconds the job can take, why this timeout is enough or deliberately short)
            ('open_codex_client', 'AccountClient'): (10, 'one local socket request that opens a run'),
            ('observe_provider_client', 'AccountClient'): (60, 'the account service answers a plain observation'),
            # The transport refuses any wait over MAX_TIMEOUT_SECONDS (60 s), so the probe's socket wait is already at the
            # largest value that exists. The probe's own deadline (120 s) is longer: handed to the primary as H-L110-1.
            ('billing_probe_client', 'AccountClient'): (MAX_TIMEOUT_SECONDS, 'at the transport maximum, deliberately'),
            ('dispatch_codex_client', 'DispatchClient'): (2, 'deliberately short: one poll of a repeated exchange'),
            ('_dispatch_enrolled', 'ControlClient'): (2, 'deliberately short: an unacknowledged cancel is not confirmed'),
        }
        for key, (minimum, why) in jobs.items():
            with self.subTest(client=key, why=why):
                self.assertIn(key, found, 'the review-path client moved: update this list')
                for text in found[key]:
                    seconds = ast.literal_eval(text)
                    self.assertGreaterEqual(seconds, minimum, why)


if __name__ == '__main__':
    unittest.main()
