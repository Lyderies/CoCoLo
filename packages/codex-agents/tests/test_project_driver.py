"""A bridged Codex run driven by the project host from open to released capacity.

The collector, the account services and the project host run as threads of
this process, so the fake provider clients the bridge tests trust are the ones
they resolve. Everything else is the product path: the in-process CLI, the
hosts' enrollment, the run driver and the original owners.
"""
import base64
import functools
import dataclasses
import io
import contextlib
import sqlite3
import json
import argparse
import os
import socket
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.support import ORCHESTRATION_ROOT, status_when_ready, test_bound
from tests.learning_support import attest_provider
from tests.service_harness import ServiceHarness
from tests.test_bridge import (
    CLEAN, PARENT_GRANT, RATE_LIMIT, CliTestCase, cli, git, init_frame, null_filled, result, result_frame,
)

from codex_agents import codex_preparation, codex_worker, host_paths, learning_store, project_driver
from codex_agents.account_api import AccountClient, AccountError
from codex_agents.rate_limit_contracts import RateLimitError
from codex_agents.liveness_clock import LivenessLimits

SECOND = 1_000_000_000


class DriverHarness(ServiceHarness, CliTestCase):
    """In-process collector, account and project hosts; the CLI and run driver are the product."""
    primary = 'codex'  # Which primary host class drives the CLI.
    # S13C-1: the project driver's sweep runs every 0.1 s here instead of every second (the TESTSPEED3-5 technique, now
    # for every driver-based class). Nothing in these modules asserts the one-second cadence; a class that needs the
    # product's own value sets this to None. The patch ends with the test, so the value is restored.
    sweep_seconds = 0.1

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # S13C-1 (TESTSPEED3-3 for every driver-based class): the separate dispatches (and, in the lost-run tests, the
        # separate host process) of one class share one bytecode cache outside the source tree.
        cls.dispatch_pycache = tempfile.mkdtemp(prefix='driver-pyc-')
        cls.addClassCleanup(shutil.rmtree, cls.dispatch_pycache, ignore_errors=True)
        # S13C-1: the per-user Darwin temp directory `getconf` reports never changes during a test, but every
        # `temp_roots()` call (some twenty-five per run, from each git and executable-location check) starts a
        # `getconf` process. The class asks once; the answer is the product's own function's answer.
        patcher = mock.patch.object(host_paths, 'darwin_directory', functools.cache(host_paths.darwin_directory))
        patcher.start()
        cls.addClassCleanup(patcher.stop)

    def setUp(self):
        if self.sweep_seconds is not None:
            patcher = mock.patch.object(project_driver, 'SWEEP_SECONDS', self.sweep_seconds)
            patcher.start()
            self.addCleanup(patcher.stop)
        super().setUp()
        if self.primary == 'claude':
            patcher = mock.patch.dict(os.environ)
            patcher.start()
            self.addCleanup(patcher.stop)
            os.environ.pop('CODEX_THREAD_ID', None)
            os.environ.pop('CODEX_SESSION_ID', None)
            os.environ.update(CLAUDECODE='1', CLAUDE_CODE_SESSION_ID='claude-primary')
        self.admit('codex')
        self.start_services()

    def open_run(self, project=None):
        project = project or self.project
        name = project.name + '-'
        task = self.write(name + 'task.json', self.task())
        route = self.cli_for(project, 'learning-route', '--task', task)
        assigned = self.assignment_for(route)
        context = ('--task', task, '--assignment', self.write(name + 'assignment.json', assigned),
                   '--parent-grant', self.write(name + 'grant.json', PARENT_GRANT))
        route_path = self.write(name + 'route.json', route)
        orchestration = self.cli_for(project, 'learning-open-orchestration')
        opened = self.cli_for(project, 'learning-open-host-run', *context, '--route', route_path,
                              '--orchestration-handle', orchestration['orchestration_handle'])
        return context, route_path, orchestration['orchestration_handle'], opened['run_handle']

    def attempt(self, command, *arguments):
        """Run one command for the project; returns (exit code, report) without asserting either."""
        stdout = io.StringIO()
        argv = ['cli.py', command, '--state-root', str(self.state.root), '--project-root', str(self.project), *arguments]
        with mock.patch.object(sys, 'argv', argv), mock.patch.object(cli, 'BUNDLE_ROOT', self.bundle), \
                contextlib.redirect_stdout(stdout):
            code = cli.main()
        return code, json.loads(stdout.getvalue())

    def released_reply(self, command, *target):
        """CAND1-CANCEL-1: after a confirmed cancel the slot is freed at once, so within a few seconds the run is
        no longer held and the command answers the plain 'run control refused' reply (exit 2, not ready)."""
        deadline = time.monotonic() + 20
        while True:
            code, reply = self.attempt(command, *target)
            if code == 2 or time.monotonic() > deadline:
                return code, reply
            time.sleep(0.2)

    def executions(self):
        return [i for i in self.invocations('codex') if 'exec' in i['argv']]

    def cli_any(self, command, *arguments):
        """The CLI's reply whatever its exit status, for a command polled until it is ready."""
        from tests.test_bridge import cli as cli_module
        stdout = io.StringIO()
        argv = ["cli.py", command, "--state-root", str(self.state.root), "--project-root", str(self.project),
                *arguments]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(cli_module, "BUNDLE_ROOT", self.bundle), \
                contextlib.redirect_stdout(stdout):
            cli_module.main()
        return json.loads(stdout.getvalue())

    def wait_for_launches(self, count, processes, seconds):
        """Wait as before for `count` children to launch; on timeout, say why (Linux load failures,
        0.4.0 O3): how many launched, and each dispatch's exit status and the end of its output."""
        launched = lambda: [i for i in self.invocations('codex') if 'exec' in i['argv']]  # noqa: E731
        try:
            self.wait_for(lambda: len(launched()) == count, seconds=seconds)
        except AssertionError:
            report = []
            for process in processes:
                if process.poll() is None:
                    report.append('still running')
                    continue
                output, errors = process.communicate(timeout=5)
                report.append(f'exit {process.returncode}: {output.decode(errors="replace")[-400:]!r} '
                              f'{errors.decode(errors="replace")[-200:]!r}')
            self.fail(f'{len(launched())} of {count} children launched within {seconds} s; dispatches: '
                      f'{report}; driver stops: {self.stopped_runs[-6:]}')

    dispatch_pycache = None  # set per class by setUpClass

    def separate_preview(self, *arguments, expected=0):
        """A real preview CLI cannot share the serving host's process-wide admission policy."""
        env = {name: os.environ[name] for name in ('PATH', 'TMPDIR', 'LANG', 'LC_ALL') if name in os.environ}
        env['HOME'] = str(self.user_settings)
        if self.primary == 'claude':
            env.update(CLAUDECODE='1', CLAUDE_CODE_SESSION_ID='claude-primary')
        else:
            env['CODEX_THREAD_ID'] = 'driver-primary'
        run = subprocess.run(
            [sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
             str(Path(__file__).with_name('driver_preview.py')), str(self.bundle), str(self.tools),
             '--state-root', str(self.state.root), '--project-root', str(self.project), *arguments],
            env=env, cwd=self.temporary.name, stdin=subprocess.DEVNULL, capture_output=True,
            text=True, timeout=60, check=False)
        self.assertEqual(expected, run.returncode, (run.stdout, run.stderr))
        return json.loads(run.stdout)

    def separate_dispatch(self, context, route_path, run_handle, project=None):
        """A second primary process waits on dispatch while this one inspects the run."""
        env = {k: v for k, v in os.environ.items() if not any(m in k.upper() for m in ('API_KEY', 'ACCESS_TOKEN', 'SECRET'))}
        for name in ('CLAUDECODE', 'CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID'):
            env.pop(name, None)
        if self.primary == 'claude':
            env.update(CLAUDECODE='1', CLAUDE_CODE_SESSION_ID='claude-primary')
        else:
            env['CODEX_THREAD_ID'] = 'driver-primary'
        # TESTSPEED3-3: a class that sets `dispatch_pycache` (a directory) lets its separate dispatches share one bytecode
        # cache outside the source tree, so only the first compiles the runtime; the arguments after the interpreter
        # flags are the same.
        flags = ['-I', '-B', '-S'] if self.dispatch_pycache is None else ['-I', '-S', '-X', 'pycache_prefix=' + self.dispatch_pycache]
        process = subprocess.Popen([sys.executable, *flags, str(ORCHESTRATION_ROOT / 'cli.py'), 'dispatch',
            '--state-root', str(self.state.root), '--project-root', str(project or self.project), *context,
            '--route', route_path, '--run-handle', run_handle], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        return process



class ReviewResultBodyTests(DriverHarness):
    """Disposable hosts with a synthetic provider. No live review artifacts or provider calls."""
    __why_not_scenario__ = 'Observe the real store and the CLI result read inside one disposable service fixture.'

    @__import__('test_framework').requirements('B2-OUTCOME')
    def test_unchanged_dispatch_body_records_after_the_cli_file_round_trip(self):
        self.check_body('ordinary')

    @__import__('test_framework').requirements('B2-OUTCOME')
    def test_changed_summary_still_refuses_the_record(self):
        self.check_body('changed')

    @__import__('test_framework').requirements('B2-OUTCOME')
    def test_review_of_an_update_instruction_preserves_the_exact_provider_body(self):
        self.check_body('instruction')

    @__import__('test_framework').requirements('B2-OUTCOME')
    def test_review_runner_records_an_ordinary_result_without_rewriting_evidence(self):
        self.runner_result('ordinary')

    @__import__('test_framework').requirements('B2-OUTCOME')
    def test_review_runner_records_a_mention_of_the_update_command_as_evidence(self):
        self.runner_result('instruction')

    @__import__('test_framework').requirements('B2-OUTCOME')
    def test_replacing_a_bare_quote_with_a_project_command_is_still_a_mismatch(self):
        self.check_body('substituted')

    @__import__('test_framework').requirements('B2-OUTCOME')
    def test_redaction_after_dispatch_protects_saved_files_and_stops_recording(self):
        self.runner_result('redaction')

    def runner_result(self, case):
        from codex_agents import review_runner
        from codex_agents.client_runtime import ResultReadClient
        from codex_agents.project_history import ProjectHistory
        from codex_agents.learning_contracts import canonical_json

        packet = self.project / 'review-input'
        packet.mkdir()
        (packet / 'note.txt').write_text('Fixture for result storage.')
        agent = '.codex/agents/codex_agents_researcher.toml'
        mapping = '.codex/orchestration/project-agent-routing.json'
        (self.project / agent).parent.mkdir(parents=True, exist_ok=True)
        (self.project / mapping).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.bundle / agent, self.project / agent)
        (self.project / mapping).write_text(json.dumps(dict(version=1, roles=dict(research='codex_agents_researcher'))))
        git(self.project, 'add', 'review-input/note.txt', agent, mapping)
        git(self.project, 'commit', '-qm', 'Add synthetic review input')
        spec = dict(id='trial', summary='Review the test note', packet='review-input',
                    context=['review-input/note.txt'], objective='Read the marker',
                    verify_objective='Check the marker', expected_output='Report the marker',
                    evidence=[dict(id='marker', description='Check the test note')],
                    task=dict(type='bounded_research', risk='high', reason='Fixture', prior_findings=[]))
        work = Path(self.temporary.name) / 'review-output'
        answer = dict(result(), assignment_id='trial-a1', summary='Review evidence.')
        detail = 'Example: ./setup.sh --update' if case == 'instruction' else 'Example: upgrade guide'
        synthetic_home = '/fixture/test-owner'
        if case == 'redaction':
            detail = synthetic_home + '/note.txt'
        answer['evidence'][0]['details'] = detail
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(answer)))
        write, read, parse = ProjectHistory._write_result_file, ResultReadClient.read_result, cli._json_input
        writes, reads, files, reports = [], [], [], []

        def stored(history, binding, body, digest):
            value = write(history, binding, body, digest)
            writes.append((binding, json.loads(body)))
            return value

        def readback(client, binding, digest):
            body = read(client, binding, digest)
            reads.append((binding, json.loads(body)))
            return body

        def parsed(path):
            value = parse(path)
            if path == str(work / 'result.json'):
                files.append(json.loads(canonical_json(value)))
            return value

        def invoke(command, *args):
            self.assertEqual(tuple(args[-4:]), ('--project-root', str(self.project.resolve()),
                                               '--state-root', str(self.state.root)))
            # Dispatch itself can read the result too. Count only the independent recording read.
            scope = (mock.patch.object(ResultReadClient, 'read_result', readback)
                     if command == 'learning-record-host-result' else contextlib.nullcontext())
            with scope:
                code, reply = self.attempt(command, *args[:-4])
            if command == 'learning-route' and 'agent_type' not in reply:
                self.fail((command, code, reply.get('reason_code'), sorted(reply)))
            if command == 'dispatch' and not code:
                reports.append(reply['result'])
            if code and command != 'learning-record-host-result':
                self.fail((command, code, reply.get('reason_code')))
            return reply

        # Simulate a home alias known to the runner but absent when the writer saved the body.
        redact = review_runner.redact_home

        def runner_redaction(reply):
            return redact(redact(reply), (synthetic_home,))

        with mock.patch.object(review_runner, 'redact_home', runner_redaction if case == 'redaction' else redact), \
                mock.patch.object(ProjectHistory, '_write_result_file', stored), \
                mock.patch.object(cli, '_json_input', parsed):
            try:
                review_runner.run('worker', spec, work, self.project, cli=invoke, state_root=self.state.root)
                stopped = None
            except review_runner.ReviewError as exc:
                if exc.reason_code == 'review_step_unreadable' and exc.__context__ is not None:
                    raise exc.__context__ from exc
                stopped = exc.reason_code
        self.assertEqual((1, 1, 1, 1), tuple(map(len, (writes, reads, reports, files))), stopped)
        self.assertTrue(writes[0][0] == reads[0][0])
        saved, received = writes[0][1], reads[0][1]
        values = dict(stored=saved, displayed=reports[0], parsed=files[0], read=received)
        self.assertTrue(all(len(canonical_json(value)) <= 16384 for value in values.values()))
        flags = {a + '_' + b: canonical_json(left) == canonical_json(right)
                 for i, (a, left) in enumerate(values.items()) for b, right in list(values.items())[i+1:]}
        info = dict(case=case, pairs=flags, stopped=stopped,
                    evidence_original=saved['evidence'][0]['details'] == detail,
                    received_marker=(work / 'worker.json').exists())
        self.assertTrue(info['evidence_original'])
        for filename in ('dispatch.json', 'result.json'):
            text = (work / filename).read_text()
            self.assertNotIn(str(Path.home()), text)
            if case == 'redaction':
                self.assertNotIn(synthetic_home, text)
                self.assertIn('~/note.txt', text)
        if case == 'redaction':
            self.assertTrue(flags['stored_read'] and flags['stored_displayed'])
            self.assertFalse(flags['parsed_read'])
            self.assertEqual('recheck_result_mismatch', stopped)
            self.assertFalse(info['received_marker'])
            self.assertNotIn('host_outcome_digest', json.loads((work / 'record.json').read_text()))
            return
        self.assertTrue(all(flags.values()), info)
        self.assertIsNone(stopped)
        self.assertTrue(info['received_marker'])

    def check_body(self, case):
        from codex_agents.client_runtime import ResultReadClient
        from codex_agents.learning_contracts import canonical_json
        from codex_agents.project_history import ProjectHistory
        from codex_agents.setup_command import update_command

        context, route, _, handle = self.open_run()
        answer = result()
        answer['summary'] = ('Compare ./setup.sh --update with the documented retry.' if case in ('instruction', 'substituted')
                             else 'Ordinary result with café and a quoted "label".')
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(answer)))
        writes, reads, parsed = [], [], []
        store, read, parse = ProjectHistory._write_result_file, ResultReadClient.read_result, cli._json_input

        def stored(history, binding, body, digest):
            value = store(history, binding, body, digest)
            writes.append((binding, json.loads(body)))
            return value

        def readback(client, binding, digest):
            body = read(client, binding, digest)
            reads.append((binding, json.loads(body)))
            return body

        def input_value(path):
            value = parse(path)
            if str(path) == submitted:
                parsed.append(json.loads(canonical_json(value)))
            return value

        with mock.patch.object(ProjectHistory, '_write_result_file', stored):
            dispatched = self.cli('dispatch', *context, '--route', route, '--run-handle', handle)
        self.assertEqual('result', dispatched['bridge_report']['outcome'])
        self.assertEqual(1, len(writes))
        display = dispatched['result']
        handed = {**display, 'summary': 'Deliberately different.'} if case == 'changed' else display
        if case == 'substituted':
            named = update_command(self.project.resolve())
            handed = {**display, 'summary': answer['summary'].replace('./setup.sh --update', named)}
        submitted = self.write('submitted.json', handed)
        observation = self.write('observation.json', dict(run_handle=handle, result_attempts=[
            dict(status='accepted', reason_code=None, receipt_id=None)]))
        with mock.patch.object(cli, '_json_input', input_value), mock.patch.object(ResultReadClient, 'read_result', readback):
            code, reply = self.attempt('learning-record-host-result', *context, '--route', route,
                                       '--result', submitted, '--observation', observation)
        self.assertEqual((1, 1), (len(parsed), len(reads)))
        self.assertTrue(writes[0][0] == reads[0][0])
        saved, received = writes[0][1], reads[0][1]
        values = dict(stored=saved, displayed=display, parsed=parsed[0], read=received)
        self.assertTrue(all(len(canonical_json(value)) <= 16384 for value in values.values()))
        flags = {a + '_' + b: canonical_json(left) == canonical_json(right)
                 for i, (a, left) in enumerate(values.items()) for b, right in list(values.items())[i+1:]}
        expanded = answer['summary'].replace('./setup.sh --update', update_command(self.project.resolve()))
        info = dict(case=case, pairs=flags, code=code, reason=reply.get('reason_code'),
                    stored_summary_original=saved['summary'] == answer['summary'],
                    qualified_only=display != saved and display == {**saved, 'summary': expanded})
        self.assertTrue(info['stored_summary_original'] and flags['stored_read'], info)
        self.assertTrue(flags['stored_displayed'], info)
        if case in ('changed', 'substituted'):
            self.assertFalse(flags['parsed_read'])
            self.assertEqual((2, 'recheck_result_mismatch'), (code, reply.get('reason_code')))
        else:
            self.assertTrue(all(flags.values()), info)
            self.assertEqual(0, code)
            self.assertTrue(reply['ready'])


class ProjectDriverTests(DriverHarness):
    @__import__('test_framework').requirements('B2-OUTCOME', why_not_scenario='Real CLI and service boundaries check stored-result recheck refusals, immediate recording or orchestration counts after recovery (B2, decision 119 A).')
    def test_the_host_prepares_claims_dispatches_and_releases_a_bridged_codex_run(self):
        # 0.3.3 requirement C1, carried here (PLAN T8 driver slice 2): a busy day of readings, about ten
        # times a live project's, still opens and dispatches. 4,096 records and 2 MiB fit, at the open
        # and at its claim.
        self.busy_day('provider_headroom', 1800)
        self.busy_day('provider_billing', 700)
        task = self.write('task.json', self.task())
        route = self.cli('learning-route', '--task', task)
        self.assertEqual(('codex', 'bridge'), (route['provider'], route['dispatch']))
        assigned = self.assignment_for(route)
        context = ('--task', task, '--assignment', self.write('assignment.json', assigned),
                   '--parent-grant', self.write('grant.json', PARENT_GRANT))
        route_path = self.write('route.json', route)
        orchestration = self.cli('learning-open-orchestration')
        opened = self.cli('learning-open-host-run', *context, '--route', route_path,
                          '--orchestration-handle', orchestration['orchestration_handle'])
        self.assertEqual(('admitted', True), (opened['admission'], opened['project_host_registered']))
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        # Only the opening host class can prepare and dispatch its run (carried here, PLAN T8 driver
        # slice 5): the other primary is refused, nothing is launched or claimed for it.
        with mock.patch.dict(os.environ):
            for name in ('CLAUDECODE', 'CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID'):
                os.environ.pop(name, None)
            if self.primary == 'claude':
                os.environ['CODEX_THREAD_ID'] = 'other-primary'
            else:
                os.environ.update(CLAUDECODE='1', CLAUDE_CODE_SESSION_ID='other-primary')
            foreign = self.cli('dispatch', *context, '--route', route_path, '--run-handle', opened['run_handle'],
                               expected=2)
        self.assertEqual('host_client_mismatch', foreign['reason_code'])
        self.assertEqual([], [i for i in self.invocations('codex') if 'exec' in i['argv']])
        with mock.patch.object(self, 'assertEqual', side_effect=lambda *a: unittest.TestCase.assertEqual(
                self, *a[:2], (a[2] if len(a) > 2 else '') + ' driver stopped at %r' % (self.stopped_runs,))):
            dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', opened['run_handle'])
        self.assertEqual('result', dispatched['bridge_report']['outcome'])
        argv = [i for i in self.invocations('codex') if 'exec' in i['argv']][0]['argv']
        self.assertIn('--ignore-rules', argv)
        self.assertEqual('read-only', argv[argv.index('-s') + 1])
        self.assertEqual(1, len([i for i in self.invocations('codex') if 'exec' in i['argv']]))
        self.assertEqual('retained', dispatched['bridge_report']['capacity_state'])

        observation = self.write('observation.json', {'run_handle': opened['run_handle'], 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        made_up = {**dispatched['result'], 'summary': 'A verdict the child never gave.'}
        refused = self.cli('learning-record-host-result', *context, '--route', route_path,
                           '--result', self.write('made-up.json', made_up), '--observation', observation, expected=2)
        self.assertEqual('recheck_result_mismatch', refused['reason_code'])  # B2-5 (decision 92 A / 119 A): a body that is not the stored one has its own reason
        recorded = self.cli('learning-record-host-result', *context, '--route', route_path,
                            '--result', self.write('result.json', dispatched['result']), '--observation', observation)
        self.assertRegex(recorded['host_outcome_digest'], '^[0-9a-f]{64}$')
        self.assertEqual(route['model'], recorded['outcome']['model'])
        # Recording lets the host finish: terminal accepted, cleanup confirmed, capacity released.
        self.wait_for(lambda: ('driver', 'retiring', 'released') in self.stopped_runs, seconds=30)
        self.assertEqual([], [entry for entry in self.stopped_runs if len(entry) == 2 and entry[0] in
                              {'recording_open', 'claiming', 'registering', 'terminal', 'releasing'}])

    def test_a_running_child_reports_live_status_and_stops_on_cancellation(self):
        context, route_path, orchestration, run_handle = self.open_run()
        # The child starts, then goes quiet well inside every bound.
        self.frames('codex', [{'type': 'thread.started', 'thread_id': 'quiet-child'}, {'sleep': 30},
                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        process = self.separate_dispatch(context, route_path, run_handle)
        target = ('--orchestration-handle', orchestration, '--run-handle', run_handle)
        self.wait_for(lambda: [i for i in self.invocations('codex') if 'exec' in i['argv']], seconds=30)

        status = self.cli('learning-run-status', *target)
        self.assertEqual(('attempt', 'running', False), (status['kind'], status['cancellation_state'], status['durable']))
        self.assertIn(status['health'], {'starting', 'active'})
        self.assertIsNone(status['stop_reason'])
        # Another host class cannot inspect or stop this run.
        with mock.patch.dict(os.environ):
            for name in ('CLAUDECODE', 'CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID'):
                os.environ.pop(name, None)
            if self.primary == 'claude':
                os.environ['CODEX_THREAD_ID'] = 'other-primary'
            else:
                os.environ.update(CLAUDECODE='1', CLAUDE_CODE_SESSION_ID='other-primary')
            foreign = self.cli('learning-cancel-run', *target, expected=2)
        self.assertEqual('control_not_authorized', foreign['reason_code'])

        # A handle nobody was given, in this orchestration or a made-up one, shows and stops nothing
        # (carried here, PLAN T8 driver slice 6).
        for forged in (('--orchestration-handle', orchestration, '--run-handle', 'hrn_' + 'f' * 48),
                       ('--orchestration-handle', 'orc_' + 'f' * 48, '--run-handle', run_handle)):
            for command in ('learning-run-status', 'learning-cancel-run'):
                with self.subTest(command=command, forged=forged[1][:8] + forged[3][:8]):
                    code, refused = self.attempt(command, *forged)
                    self.assertEqual((2, False), (code, refused['ready']))
                    self.assertNotIn('health', refused)
        self.assertEqual('running', self.cli('learning-run-status', *target)['cancellation_state'])

        started = time.monotonic()
        cancelled = self.cli('learning-cancel-run', *target)
        self.assertEqual(('cancel_requested', True), (cancelled['stop_reason'], cancelled['stop_requested']))
        self.assertIn(cancelled['cancellation_state'], {'stop_requested', 'cleanup_confirmed'})
        # A second cancel keeps the first decision.
        self.assertEqual(cancelled['stop_reason'], self.cli('learning-cancel-run', *target)['stop_reason'])
        output, errors = process.communicate(timeout=30)
        self.assertLess(time.monotonic() - started, 20)  # Long before the child's own 30-second sleep ends.
        self.assertEqual(0, process.returncode, (output + errors).decode(errors='replace'))
        dispatched = json.loads(output)
        self.assertEqual('cancelled', dispatched['bridge_report']['terminal_state'])
        # CAND1-CANCEL-1 (owner decision 670): the confirmed cancel freed the slot at once, so the run is no longer
        # held: its status and a repeated cancel answer the plain released reply, not the live view.
        for command in ('learning-run-status', 'learning-cancel-run'):
            with self.subTest(command=command):
                code, released = self.released_reply(command, *target)
                self.assertEqual((2, False), (code, released['ready']))
                self.assertEqual('run control refused', released['error'])
        # Dispatching the same handle again never starts another child.
        code, repeated = self.attempt('dispatch', *context, '--route', route_path, '--run-handle', run_handle)
        self.assertEqual(1, len(self.executions()))
        if code == 0:
            self.assertEqual(dispatched['bridge_report']['terminal_state'], repeated['bridge_report']['terminal_state'])
            self.assertEqual(dispatched['result'], repeated['result'])
        else:
            self.assertFalse(repeated['ready'])

    def test_while_a_child_runs_other_commands_leave_it_and_the_shared_services_alone(self):
        """One live run carries four checks (PLAN T8 driver slice 3): routing and preflight, another
        project's registration, migration, and an owner ledger command, each while the child runs."""
        from codex_agents.collector_client import CollectorClient
        from codex_agents.collector_contracts import CollectorError

        context, route_path, orchestration, run_handle = self.open_run()
        gate = self.tools / 'codex-gate'
        self.frames('codex', [{'type': 'thread.started', 'thread_id': 'busy-child'}, {'wait_for': str(gate)},
                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        process = self.separate_dispatch(context, route_path, run_handle)
        # Released even when a check fails, so the child never outlives the test.
        self.addCleanup(lambda: gate.parent.is_dir() and not gate.exists() and gate.write_text('go'))
        self.wait_for(lambda: [i for i in self.invocations('codex') if 'exec' in i['argv']], seconds=30)

        def still_running():
            status = self.cli('learning-run-status', '--orchestration-handle', orchestration, '--run-handle', run_handle)
            self.assertEqual(('running', None), (status['cancellation_state'], status['stop_reason']))

        # Routing, validation and preflight never open the ledger or pause the collector.
        task = self.write('other-task.json', {**self.task(), 'id': 'task-other'})
        with mock.patch.object(learning_store.LearningLedger, '__init__', side_effect=AssertionError('ledger opened')), \
                mock.patch.object(cli, 'CollectorMaintenance', side_effect=AssertionError('collector paused')):
            route = self.cli('learning-route', '--task', task)
            assigned = {**self.assignment_for(route), 'assignment_id': 'other', 'task_id': 'task-other'}
            other = ('--task', task, '--assignment', self.write('other-assignment.json', assigned),
                     '--parent-grant', self.write('grant.json', PARENT_GRANT))
            self.assertEqual(assigned, self.cli('validate-assignment', *other))
            self.assertTrue(self.cli('result-preflight', *other)['ready'])
        still_running()

        # A new project registers, observes and completes the owner's signed billing
        # attestation while the child runs, without ever pausing the collector.
        newcomer = Path(self.temporary.name) / 'newcomer'
        newcomer.mkdir()
        git(newcomer, 'init', '-q')
        with mock.patch.object(cli, 'CollectorMaintenance', side_effect=AssertionError('collector paused')), \
                mock.patch.object(learning_store.LearningLedger, '__init__', side_effect=AssertionError('ledger opened')):
            registered = self.cli_for(newcomer, 'learning-register')
            self.assertRegex(registered['project_id'], '^prj_[0-9a-f]{32}$')
            observed = self.cli_for(newcomer, 'provider-observe', '--provider', 'codex')
            identity = observed['records'][0]
            self.assertEqual('provider_identity', identity['record_type'])
            grant = self.write('newcomer-grant.json', {
                'version': 1, 'provider': 'codex', 'account_fingerprint': identity['account_fingerprint'],
                'no_paid_overage': True, 'no_usage_credits': True, 'issued_at': 2})
            unsigned = self.cli_for(newcomer, 'learning-record-billing-attestation', '--provider', 'codex',
                                    '--grant', grant)
            from tests.learning_support import sign_owner_payload
            signature = sign_owner_payload(self.owner_key, base64.b64decode(unsigned['signing_payload_b64']),
                                           'newcomer-attestation')
            signed = self.cli_for(newcomer, 'learning-record-billing-attestation', '--provider', 'codex',
                                  '--grant', grant, '--signature', str(signature))
            self.assertTrue(signed['ready'])
        still_running()

        # Migration reports and refuses; a drained-only shutdown is refused; nothing opens a store.
        client = CollectorClient(self.state.socket, timeout=5)
        self.assertEqual({'moved': False, 'has_learning': False, 'drained': False, 'activation_pending': False,
                          'earlier_version_runs': {'holding': 0, 'finished_by_ms': None}},
                         client.learning_migration(self.project))
        with self.assertRaises(CollectorError) as busy:
            client.shutdown(only_if_drained=True)
        self.assertEqual('collector_busy', busy.exception.code)
        with mock.patch.object(learning_store.LearningLedger, '__init__', side_effect=AssertionError('ledger opened')):
            self.assertEqual({'ready': True, 'state': 'not_needed', 'can_start_now': False,
                              'earlier_version_runs': {'holding': 0, 'finished_by_ms': None}},
                             self.cli('learning-migrate-project', '--status'))
            refused = self.cli_for(self.project, 'learning-migrate-project', expected=2)
        self.assertEqual('migration_not_drained', refused['reason_code'])
        still_running()

        # A command that needs the ledger to itself says why it cannot have it; the
        # shared services and the child keep running.
        refused = self.cli_for(self.project, 'learning-backup-project', '--file-id', 'while_running',
                               '--expires-in-seconds', '3600', expected=2)
        self.assertIn('a child run is active; nothing was changed', refused['error'])
        still_running()

        gate.write_text('go')
        output, errors = process.communicate(timeout=60)
        self.assertEqual(0, process.returncode, (output + errors).decode(errors='replace'))
        dispatched = json.loads(output)
        self.assertEqual('result', dispatched['bridge_report']['outcome'])
        observation = self.write('busy-observation.json', {'run_handle': run_handle, 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        self.cli('learning-record-host-result', *context, '--route', route_path,
                 '--result', self.write('busy-result.json', dispatched['result']), '--observation', observation)
        # Terminal acceptance and capacity release reached the account services.
        self.wait_for(lambda: ('driver', 'retiring', 'released') in self.stopped_runs, seconds=60)
        self.assertTrue(client.learning_migration(self.project)['drained'])
        # status_ledger_busy is the designed "again in a moment" answer; re-read it (bounded), then require exit 0 as cli did.
        code, status = status_when_ready(lambda: self.attempt('learning-status'))
        self.assertEqual(0, code, status)
        lifecycle = status['ingestion']['managed_lifecycle']
        self.assertEqual((1, 1, 0), (lifecycle['host_runs_opened'], lifecycle['host_runs_terminal'],
                                     lifecycle['host_runs_pending']))

    def test_a_run_whose_preparation_fails_says_which_stage_stopped_it(self):
        context, route_path, _, run_handle = self.open_run()
        with mock.patch.object(codex_preparation.bridge, 'codex_managed_configuration_present', return_value=True):
            refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        self.assertEqual('preparation_managed_configuration', refused['reason_code'], refused)
        self.assertEqual([], [i for i in self.invocations('codex') if 'exec' in i['argv']])
        # 0.3.2 requirements, carried here (PLAN T8 driver slice 7; from runs admitted whose dispatch
        # failed before they claimed a slot). D1: a child launches only after its claim, so replacing
        # the collector or a project service of another version never waits for an unclaimed run.
        # D2: the learning move counts it until its binding expires; then it can never be claimed.
        ledger = self.collector_ledger
        self.assertEqual(0, ledger._connection.execute("SELECT COUNT(*) FROM active_run_capacity").fetchone()[0])
        self.assertTrue(ledger.drained(children_only=True))                              # D1
        self.assertFalse(ledger.drained())                                               # D2, before expiry
        expires = ledger._connection.execute("SELECT MAX(expires_at_ms) FROM host_run_bindings").fetchone()[0]
        with mock.patch.object(ledger, '_clock_ms', return_value=expires + 1):
            self.assertTrue(ledger.drained())                                            # D2, after expiry

    def report_for(self, handle):
        store = sqlite3.connect('file:' + str(next(self.state.root.glob('projects/*/history.sqlite3'))) + '?mode=ro',
                                uri=True)
        try:
            for (content,) in store.execute('SELECT content FROM project_orchestration_checkpoints ORDER BY sequence DESC'):
                snapshot = json.loads(content)['snapshot']
                if snapshot['orchestration_handle'] == handle:
                    return self.cli('learning-orchestration-report', '--orchestration-id', snapshot['orchestration_id'])
        finally:
            store.close()
        self.fail('orchestration not found')

    def test_R6_a_run_that_fails_before_its_open_is_in_the_report_as_abandoned_with_its_reason(self):
        context, route_path, handle, run_handle = self.open_run()
        with mock.patch.object(codex_preparation.bridge, 'codex_managed_configuration_present', return_value=True):
            refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        self.assertEqual('preparation_managed_configuration', refused['reason_code'], refused)
        report = self.report_for(handle)
        runs = report['runs']
        self.assertEqual((0, 1, 1, 1, 0, 0), (runs['opened'], runs['admitted'], runs['failed_before_open'],
                                              runs['abandoned'], runs['pending'], runs['terminal']), report)
        self.assertEqual({'preparation_managed_configuration': 1}, runs['failed_before_open_reasons'])
        self.assertEqual(0, report['qa']['passed'] + report['qa']['failed'] + report['qa']['pending'])

    def test_R6_a_run_that_fails_reserving_its_lease_is_reported_with_its_reason(self):
        from codex_agents import project_history
        from codex_agents.history_contracts import HistoryError
        context, route_path, handle, run_handle = self.open_run()
        with mock.patch.object(project_history.ProjectHistory, '_check_result_capacity',
                               side_effect=HistoryError('history_result_capacity')):
            refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        self.assertEqual('result_capacity_full', refused['reason_code'], refused)
        runs = self.report_for(handle)['runs']
        self.assertEqual((0, 1, 1, 1, 0), (runs['opened'], runs['admitted'], runs['failed_before_open'],
                                           runs['abandoned'], runs['pending']), runs)
        self.assertEqual({'result_capacity_full': 1}, runs['failed_before_open_reasons'])

    def registered_rows(self):
        store = sqlite3.connect('file:' + str(next(self.state.root.glob('projects/*/history.sqlite3'))) + '?mode=ro',
                                uri=True)
        try:
            return store.execute('SELECT run_id,attempt,failed_reason FROM project_registered_runs').fetchall()
        finally:
            store.close()

    def test_R6_6_a_run_whose_registration_cannot_be_written_is_refused_before_preparation(self):
        from codex_agents import project_history
        from codex_agents.history_contracts import HistoryError
        with mock.patch.object(project_history.ProjectHistory, 'record_registered_run',
                               side_effect=HistoryError('history_service_unavailable')), \
                mock.patch.object(codex_preparation.CodexPreparationLane, 'submit') as submit:
            context, route_path, _, run_handle = self.open_run()
            refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        self.assertEqual('run_failed', refused['reason_code'], refused)
        submit.assert_not_called()
        self.assertEqual([], self.registered_rows())

    def test_R6_a_run_that_fails_with_its_lease_armed_before_its_open_is_reported_with_its_reason(self):
        from codex_agents import project_history
        from codex_agents.history_contracts import HistoryError
        context, route_path, handle, run_handle = self.open_run()
        with mock.patch.object(project_history.ProjectHistory, 'record_host_open',
                               side_effect=HistoryError('history_service_unavailable')):
            refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        self.assertEqual('run_failed', refused['reason_code'], refused)
        runs = self.report_for(handle)['runs']
        self.assertEqual((0, 1, 1, 1, 0), (runs['opened'], runs['admitted'], runs['failed_before_open'],
                                           runs['abandoned'], runs['pending']), runs)
        self.assertEqual({'run_failed': 1}, runs['failed_before_open_reasons'])

    def test_R6_10_a_failure_after_the_open_committed_is_not_recorded_as_before_the_open(self):
        from codex_agents import project_history
        from codex_agents.history_contracts import HistoryError
        original = project_history.ProjectHistory.record_host_open

        def committed_then_failed(store, *args, **kwargs):
            original(store, *args, **kwargs)
            raise HistoryError('history_service_unavailable')

        context, route_path, handle, run_handle = self.open_run()
        with mock.patch.object(project_history.ProjectHistory, 'record_host_open', committed_then_failed):
            self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        self.wait_for(lambda: self.registered_rows() and True, seconds=10)
        self.assertEqual([None], [row[2] for row in self.registered_rows()])
        runs = self.report_for(handle)['runs']
        self.assertEqual((1, 1, 0), (runs['opened'], runs['admitted'], runs['failed_before_open']), runs)

    def test_R6_15_a_registration_that_found_no_room_is_written_without_a_prepare(self):
        from codex_agents import result_persistence
        from codex_agents.history_contracts import HistoryError
        original, calls = result_persistence.ResultPersistenceLane.report_registered_run, []

        def busy_twice(lane, *args):
            calls.append(1)
            if len(calls) <= 2:
                raise HistoryError('history_writer_busy')
            return original(lane, *args)
        with mock.patch.object(result_persistence.ResultPersistenceLane, 'report_registered_run', busy_twice):
            self.open_run()
            self.wait_for(lambda: len(self.registered_rows()) == 1, seconds=30)

    def test_R6_16_a_prepare_waiting_on_a_closed_writer_is_refused(self):
        from codex_agents import result_persistence
        from codex_agents.history_contracts import HistoryError
        with mock.patch.object(result_persistence.ResultPersistenceLane, 'report_registered_run',
                               side_effect=HistoryError('history_service_unavailable')), \
                mock.patch.object(codex_preparation.CodexPreparationLane, 'submit') as submit:
            context, route_path, _, run_handle = self.open_run()
            refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        self.assertEqual('run_failed', refused['reason_code'], refused)
        submit.assert_not_called()

    def test_R6_18_a_registered_run_the_host_abandons_is_reported_run_failed(self):
        _, _, handle, run_handle = self.open_run()
        self.wait_for(lambda: len(self.registered_rows()) == 1, seconds=30)
        self.cli('learning-classify-host-run-abandoned', '--run-handle', run_handle, '--reason', 'owner_cancelled')
        self.wait_for(lambda: [row[2] for row in self.registered_rows()] == ['run_failed'], seconds=30)
        runs = self.report_for(handle)['runs']
        self.assertEqual((1, 1, 0), (runs['admitted'], runs['failed_before_open'], runs['pending']), runs)

    def test_R6_20_21_abandoning_a_run_waiting_on_its_registration_answers_its_prepare_and_reports_nothing(self):
        from codex_agents import result_persistence
        from codex_agents import project_driver
        never = result_persistence._EarlierLeases('register')  # stays queued: the writer never answers it
        drivers, advance = [], project_driver.RunDriver._advance

        def seen(driver, run):
            drivers.append(driver)
            return advance(driver, run)
        reports = mock.Mock(side_effect=AssertionError('no failure report may be sent'))
        with mock.patch.object(result_persistence.ResultPersistenceLane, 'report_registered_run',
                               return_value=never), mock.patch.object(project_driver.RunDriver, '_advance', seen), \
                mock.patch.object(result_persistence.ResultPersistenceLane, 'report_failed_before_open', reports):
            context, route_path, _, run_handle = self.open_run()
            process = self.separate_dispatch(context, route_path, run_handle)
            self.wait_for(lambda: drivers and any(run.state == 'recording_registration'
                                                  for run in drivers[-1]._runs.values()), seconds=30)
            self.cli('learning-classify-host-run-abandoned', '--run-handle', run_handle, '--reason', 'owner_cancelled')
            output, _ = process.communicate(timeout=30)
            self.assertEqual('run_abandoned', json.loads(output)['reason_code'], output)
            self.assertTrue(drivers[-1]._reports)  # held while its registration is queued
            never.state, never.reason = 'failed', 'history_conflict'  # refused after all: still no report
            self.wait_for(lambda: not drivers[-1]._reports, seconds=10)
        reports.assert_not_called()
        self.assertEqual([], self.registered_rows())

    def test_R6_a_run_that_opens_is_counted_once_by_its_open(self):
        context, route_path, handle, run_handle = self.open_run()
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle)
        runs = self.report_for(handle)['runs']
        self.assertEqual((1, 1, 0, {}), (runs['opened'], runs['admitted'], runs['failed_before_open'],
                                         runs['failed_before_open_reasons']), runs)

    def test_a_run_refused_before_or_inside_preparation_names_the_refusal(self):
        # local-routing's 0.8.17 test still saw only run_unavailable, 0.3 s after dispatch.
        cases = (
            ('submit', codex_preparation.PreparationError('preparation_full'), 'preparation_full'),
            ('submit', codex_preparation.PreparationError('preparation_not_authorized'), 'preparation_not_authorized'),
            ('build', RuntimeError('unexpected'), 'preparation_failed_at_read_paths'),
        )
        for where, error, reason in cases:
            with self.subTest(reason=reason, where=where):
                context, route_path, _, run_handle = self.open_run()
                patch = (mock.patch.object(codex_preparation.CodexPreparationLane, 'submit', side_effect=error)
                         if where == 'submit' else mock.patch.object(
                             codex_preparation.bridge, 'assignment_read_paths', side_effect=error))
                with patch:
                    refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle,
                                       expected=2)
                self.assertEqual(reason, refused['reason_code'], refused)
        self.assertEqual([], [i for i in self.invocations('codex') if 'exec' in i['argv']])

    def test_C8_three_children_of_one_project_run_at_once_a_fourth_is_refused_and_each_can_be_cancelled(self):
        # 0.3.3 requirement C8 (owner): a pool of six, at most three per project. One project's three
        # dispatches, started together, are all claimed and launched; a fourth of the same project is
        # refused by that project's own limit; and cancelling each of the three works (with four or
        # more a cancellation was not always carried out).
        runs = [self.open_run() for _ in range(4)]
        # Far longer than the test: each child ends only because it is cancelled.
        self.frames('codex', [{'type': 'thread.started', 'thread_id': 'one-of-three'}, {'sleep': 600},
                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        processes = [self.separate_dispatch(run[0], run[1], run[3]) for run in runs[:3]]
        launched = lambda: len([i for i in self.invocations('codex') if 'exec' in i['argv']])  # noqa: E731
        self.wait_for(lambda: launched() == 3, seconds=90)
        fourth = runs[3]
        refused = self.cli('dispatch', *fourth[0], '--route', fourth[1], '--run-handle', fourth[3], expected=2)
        self.assertEqual('preparation_full', refused['reason_code'], refused)
        self.assertEqual(3, launched())
        children = [i for i in self.invocations('codex') if 'exec' in i['argv']]
        for child in children:
            os.killpg(child['pgid'], 0)  # All three are alive together.
        for run, process in zip(runs, processes):
            started = time.monotonic()
            self.cli('learning-cancel-run', '--orchestration-handle', run[2], '--run-handle', run[3])
            output, errors = process.communicate(timeout=60)
            self.assertEqual(0, process.returncode, (output + errors).decode(errors='replace'))
            self.assertEqual('cancelled', json.loads(output)['bridge_report']['terminal_state'])
            self.assertLess(time.monotonic() - started, 30)
        for child in children:
            with self.assertRaises(ProcessLookupError):  # Every child's process group is gone.
                os.killpg(child['pgid'], 0)

    def busy_day(self, kind, count):
        """Add `count` copies of the account's latest `kind` reading from the last few hours, as a
        busy account records them; through a second connection, as the services keep running."""
        import hashlib
        from codex_agents.learning_contracts import canonical_json
        connection = sqlite3.connect(self.state.root / 'learning.sqlite3', timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            template = connection.execute(
                "SELECT project_id, source, content FROM records WHERE record_type=? "
                "ORDER BY observed_at_ms DESC LIMIT 1", (kind,)).fetchone()
            sequence = connection.execute("SELECT MAX(source_sequence) FROM records").fetchone()[0]
            now = int(time.time() * 1000)
            with connection:
                for index in range(count):
                    record = json.loads(bytes(template['content']))
                    observed = now - 60_000 - index * 10_000
                    record.update(record_id=f"{kind}:{hashlib.sha256(f'busy-{kind}-{index}'.encode()).hexdigest()}",
                                  observed_at_ms=observed)
                    content = canonical_json(record)
                    sequence += 1
                    connection.execute(
                        "INSERT INTO records(project_id,record_id,record_type,source,source_sequence,observed_at_ms,"
                        "ingested_at_ms,expires_at_ms,content,content_digest,late) VALUES(?,?,?,?,?,?,?,?,?,?,0)",
                        (template['project_id'], record['record_id'], kind, template['source'], sequence, observed,
                         observed, observed + 90 * 86_400_000, content, hashlib.sha256(content).hexdigest()))
        finally:
            connection.close()

    def test_C1_more_than_a_capture_holds_is_refused_plainly_and_changes_nothing(self):
        # Over 4,096 records the open says so, and records no run.
        self.busy_day('provider_headroom', 4200)
        bindings = "SELECT COUNT(*) FROM host_run_bindings"
        before = self.collector_ledger._connection.execute(bindings).fetchone()[0]
        name = self.project.name + '-'
        task = self.write(name + 'task.json', self.task())
        route = self.cli_for(self.project, 'learning-route', '--task', task)
        assigned = self.assignment_for(route)
        context = ('--task', task, '--assignment', self.write(name + 'assignment.json', assigned),
                   '--parent-grant', self.write(name + 'grant.json', PARENT_GRANT))
        orchestration = self.cli_for(self.project, 'learning-open-orchestration')
        refused = self.cli('learning-open-host-run', *context, '--route', self.write(name + 'route.json', route),
                           '--orchestration-handle', orchestration['orchestration_handle'], expected=2)
        self.assertEqual('admission_capture_limit', refused['reason_code'], refused)
        self.assertEqual(before, self.collector_ledger._connection.execute(bindings).fetchone()[0])

    def assert_refused_claim_closes(self, seconds=20):
        from codex_agents import signature_job_intake
        from codex_agents.admission_inputs import AdmissionCaptureError
        context, route_path, _, run_handle = self.open_run()
        original = signature_job_intake.SignatureJobIntake.capture_admission

        def claim_over_limit(intake, project_id, provider, work_limits, anchor_ms=None):
            if anchor_ms is not None:
                raise AdmissionCaptureError("admission_capture_limit")
            return original(intake, project_id, provider, work_limits, anchor_ms)
        with mock.patch.object(signature_job_intake.SignatureJobIntake, 'capture_admission', autospec=True,
                               side_effect=claim_over_limit):
            refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        self.assertEqual('admission_capture_limit', refused['reason_code'], refused)
        deadline = time.monotonic() + seconds
        while True:
            closed = self.cli_any('learning-classify-host-run-abandoned', '--run-handle', run_handle,
                                  '--reason', 'recovery_unavailable')
            if closed.get('ready') or time.monotonic() > deadline:
                break
            time.sleep(0.5)
        self.assertEqual((True, 'already_closed'), (closed.get('ready'), closed.get('classification')), closed)

    def test_C2_a_claim_refused_without_a_receipt_settles_by_itself(self):
        # 0.3.3 requirement C2 (live testing): the open was admitted, its one
        # dispatch was refused at the claim with admission_capture_limit and no receipt, and two
        # minutes later the abandonment command still answered history_conflict. A claim refused
        # without a receipt is fenced by the account; the run then closes by itself, holds no
        # capacity, can never be claimed, and the command says it is already closed.
        from codex_agents import signature_job_intake
        from codex_agents.admission_inputs import AdmissionCaptureError
        context, route_path, _, run_handle = self.open_run()
        original = signature_job_intake.SignatureJobIntake.capture_admission

        def claim_over_limit(intake, project_id, provider, work_limits, anchor_ms=None):
            if anchor_ms is not None:  # Only a claim passes its open's anchor.
                raise AdmissionCaptureError("admission_capture_limit")
            return original(intake, project_id, provider, work_limits, anchor_ms)
        with mock.patch.object(signature_job_intake.SignatureJobIntake, 'capture_admission', autospec=True,
                               side_effect=claim_over_limit):
            refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        self.assertEqual('admission_capture_limit', refused['reason_code'], refused)
        deadline = time.monotonic() + 30
        while True:
            closed = self.cli_any('learning-classify-host-run-abandoned', '--run-handle', run_handle,
                                  '--reason', 'recovery_unavailable')
            if closed.get('ready') or time.monotonic() > deadline:
                break
            time.sleep(0.5)
        self.assertEqual((True, 'already_closed', 'never_claimed'),
                         (closed.get('ready'), closed.get('classification'), closed.get('capacity_state')), closed)
        ledger = self.collector_ledger
        self.assertEqual(0, ledger._connection.execute("SELECT COUNT(*) FROM active_run_capacity").fetchone()[0])
        self.assertEqual(('abandoned',), tuple(ledger._connection.execute(
            "SELECT binding_state FROM host_run_bindings").fetchone()))
        self.assertEqual([], [i for i in self.invocations('codex') if 'exec' in i['argv']])

    def test_a_run_whose_client_changed_after_preparation_says_so(self):
        context, route_path, _, run_handle = self.open_run()
        original = codex_preparation.CodexPreparationLane.prepared

        def changed(lane, handle):
            value = original(lane, handle)
            return dataclasses.replace(value, client_identity=('/srv/other/codex', 'f' * 64))
        with mock.patch.object(codex_preparation.CodexPreparationLane, 'prepared', autospec=True, side_effect=changed):
            refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        self.assertEqual('run_client_changed', refused['reason_code'], refused)
        self.assertEqual([], [i for i in self.invocations('codex') if 'exec' in i['argv']])

    def test_a_slow_enrolled_driver_sender_cannot_stall_the_host(self):
        from codex_agents.client_runtime import read_runtime_hint
        from codex_agents.service_enrollment import enrollment_preamble, proof_directory, read_capability

        _, control, _ = read_runtime_hint(self.paths, self.project)
        driver = control.parent / 'run.sock'
        frame = b'{"attempt":1,"inputs_digest":"' + b'0' * 64 + b'","operation":"run.prepare","protocol":1,"run_handle":"hrn_x"}'
        line = enrollment_preamble(read_capability(self.paths, self.project, 'host'), 'host', 'codex-host-v1', 1, frame,
                                   proof_directory(driver), context=b'{}')
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as slow:
            slow.connect(str(driver))
            slow.sendall(line + b'\n' + frame[:10])  # Enrolled, then the request trickles in.
            started = time.monotonic()
            opened = self.cli('learning-open-orchestration')
            self.assertEqual('active', opened['status'])
            self.assertLess(time.monotonic() - started, 2)
            slow.sendall(frame[10:20])
            slow.settimeout(5)
            self.assertEqual(b'', slow.recv(1))  # Dropped at its absolute deadline, unanswered.

    def test_an_undispatched_run_is_abandoned_only_by_its_host_class_and_never_launches(self):
        context, route_path, orchestration, run_handle = self.open_run()
        with mock.patch.dict(os.environ):
            for name in ('CLAUDECODE', 'CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID'):
                os.environ.pop(name, None)
            if self.primary == 'claude':
                os.environ['CODEX_THREAD_ID'] = 'other-primary'
            else:
                os.environ.update(CLAUDECODE='1', CLAUDE_CODE_SESSION_ID='other-primary')
            foreign = self.cli('learning-classify-host-run-abandoned', '--run-handle', run_handle,
                               '--reason', 'owner_cancelled', expected=2)
        self.assertEqual('host_client_mismatch', foreign['reason_code'])
        abandoned = self.cli('learning-classify-host-run-abandoned', '--run-handle', run_handle,
                             '--reason', 'owner_cancelled')
        self.assertEqual(('abandoned', 'never_claimed'), (abandoned['classification'], abandoned['capacity_state']))
        self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        self.assertEqual([], [i for i in self.invocations('codex') if 'exec' in i['argv']])

    def test_a_service_left_by_another_version_is_replaced_only_when_no_run_is_active(self):
        from codex_agents.client_runtime import runtime_hint_path
        from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST

        # The project was updated while its service idled: the running service is another version's.
        hint = runtime_hint_path(self.paths, self.project)
        value = json.loads(hint.read_text())
        value['scope']['runtime_digest'] = 'f' * 64
        replacement = hint.with_suffix('.tmp')
        replacement.write_text(json.dumps(value, sort_keys=True, separators=(',', ':')))
        replacement.chmod(0o600)
        os.replace(replacement, hint)
        from codex_agents.collector_client import CollectorClient
        from codex_agents.collector_contracts import CollectorError

        with mock.patch.object(cli.CollectorMaintenance, 'acquire',
                               side_effect=CollectorError('a child run is active', code='collector_busy')):
            refused = self.cli_for(self.project, 'learning-open-orchestration', expected=2)
        self.assertEqual('project_service_other_version', refused['reason_code'])
        self.assertIn('try again when none is running', refused['error'])
        self.assertTrue(hint.exists())  # Nothing was stopped.
        # With no run active anywhere the collector is stopped for the moment (so no run can
        # be claimed), the old service is asked to stop, and this version's services take over.
        def stop_started_collector():
            try:
                CollectorClient(self.state.socket, timeout=2).shutdown()
            except Exception:
                pass  # The harness may already have stopped everything.

        self.addCleanup(stop_started_collector)
        # D1772: the replacement service is a new process that the command waits for at most START_TIMEOUT_SECONDS (8 s, bound
        # as a default argument, so not patchable). A CI runner running many modules at once took longer, and the
        # command reported `orchestration_client_unavailable`. The product wait is unchanged; this test waits for the
        # same start up to a minute, as the project-start tests do.
        patcher = mock.patch.object(cli, 'ensure_project_host',
                                    functools.partial(cli.ensure_project_host, timeout=60.0))
        patcher.start()
        self.addCleanup(patcher.stop)
        opened = self.cli('learning-open-orchestration')
        self.assertRegex(opened['orchestration_handle'], '^orc_[0-9a-f]{48}$')
        self.assertEqual(COLLECTOR_RUNTIME_DIGEST, json.loads(hint.read_text())['scope']['runtime_digest'])
        self.assertEqual('active', self.cli('learning-orchestration-status', '--orchestration-handle',
                                            opened['orchestration_handle'])['status'])

    def test_a_replacement_that_lost_the_race_leaves_the_current_service_alone(self):
        from codex_agents.client_runtime import runtime_hint_path
        from codex_agents.collector_contracts import CollectorError, CollectorRestartError
        from codex_agents.project_host_client import project_host_serving, withdraw_project_host

        self.cli('learning-open-orchestration')  # This version's service serves the project.
        hint = runtime_hint_path(self.paths, self.project)
        published = hint.read_bytes()
        directory = Path(json.loads(published)['dispatch_endpoint']).parent
        arguments = argparse.Namespace(state_root=self.state.root, project_root=self.project)
        # Two commands saw another version's service; the first replaced it. The second
        # looks again once it holds maintenance, and withdraws nothing.
        maintenance = mock.Mock()
        with mock.patch.object(cli.CollectorMaintenance, 'acquire', return_value=maintenance), \
                mock.patch.object(cli, 'withdraw_project_host', side_effect=AssertionError('withdrawn')), \
                mock.patch.object(cli.LearningLedger, '__init__', side_effect=AssertionError('ledger opened')):
            self.assertTrue(cli._replace_other_version_host(arguments))
        maintenance.resume.assert_called_once_with()
        # The withdrawal itself reads the hint again, whatever its caller saw.
        self.assertTrue(withdraw_project_host(self.state.root, self.project, directory))
        self.assertEqual(published, hint.read_bytes())
        self.assertTrue(project_host_serving(self.state.root, self.project))
        # The service published under the lock a withdrawal takes: while one holds it the
        # other waits, so a hint is never withdrawn in the instant it is published.
        import fcntl
        from codex_agents.project_host_client import HINT_LOCK
        held = os.open(directory / HINT_LOCK, os.O_RDWR)
        try:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertFalse(withdraw_project_host(self.state.root, self.project, directory, timeout=0.3))
        finally:
            os.close(held)
        self.assertEqual(published, hint.read_bytes())
        # A collector that does not start again is reported, not passed over.
        maintenance = mock.Mock()
        maintenance.resume.side_effect = CollectorError('collector did not become healthy')
        with mock.patch.object(cli.CollectorMaintenance, 'acquire', return_value=maintenance), \
                self.assertRaises(CollectorRestartError) as stopped:
            cli._replace_other_version_host(arguments)
        self.assertIn('did not start again', str(stopped.exception))

    def test_a_service_asked_to_stop_finishes_the_run_it_holds(self):
        from codex_agents.client_runtime import runtime_hint_path

        context, route_path, orchestration, run_handle = self.open_run()
        gate = self.tools / 'codex-gate'
        self.frames('codex', [{'type': 'thread.started', 'thread_id': 'busy-child'}, {'wait_for': str(gate)},
                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        process = self.separate_dispatch(context, route_path, run_handle)
        self.addCleanup(lambda: gate.parent.is_dir() and not gate.exists() and gate.write_text('go'))
        self.wait_for(lambda: [i for i in self.invocations('codex') if 'exec' in i['argv']], seconds=30)
        # Its hint is withdrawn (as a replacement or a migration would) while the child
        # runs: the service is not found by new commands, but it does not drop the run.
        runtime_hint_path(self.paths, self.project).unlink()
        gate.write_text('go')  # The child finishes only after the hint is gone (PLAN T8 driver slice 4).
        output, errors = process.communicate(timeout=60)
        self.assertEqual(0, process.returncode, (output + errors).decode(errors='replace'))
        self.assertEqual('result', json.loads(output)['bridge_report']['outcome'])
        self.assertNotIn(('driver', 'stopping', 'cancelled'), self.stopped_runs)


class LifecycleBoundaryTests(DriverHarness):
    """End-to-end checks of boundaries that are otherwise only tested below the project service."""

    @__import__('test_framework').requirements('B2-OUTCOME', why_not_scenario='Real CLI and service boundaries check stored-result recheck refusals, immediate recording or orchestration counts after recovery (B2, decision 119 A).')
    def test_an_invalid_result_is_fenced_with_its_reason_and_recorded_exactly_once(self):
        context, route_path, orchestration, run_handle = self.open_run()
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        invalid = {**null_filled(result()), 'evidence': [], 'summary': 'CANARY-rejected-answer'}
        (self.tools / 'codex-last-message.json').write_text(json.dumps(invalid))
        dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle)
        report = dispatched['bridge_report']
        # Fenced as a failure with a typed reason; the rejected answer itself is not passed on.
        self.assertNotEqual('result', report['outcome'])
        self.assertNotIn('CANARY', json.dumps(dispatched))
        self.assertIn('effective_bounds', report)
        self.assertEqual(('invalid_result', 'failed', 'missing_evidence'), (
            report['outcome'], report['terminal_state'], report['result_validation_reason_code']))
        self.assertEqual('failed', dispatched['result']['execution_state'])
        observation = self.write('invalid-observation.json', {
            'run_handle': run_handle, 'result_attempts': [{'status': 'accepted', 'reason_code': None, 'receipt_id': None}],
            **({'terminal_state': report['terminal_state']} if report.get('terminal_state') else {})})
        record = ('learning-record-host-result', *context, '--route', route_path,
                  '--result', self.write('fenced-result.json', dispatched['result']), '--observation', observation)
        # The caller cannot turn the fenced failure into a pass.
        softened = {**dispatched['result'], 'semantic_verdict': 'pass', 'status': 'completed', 'execution_state': 'completed'}
        code, refused = self.attempt('learning-record-host-result', *context, '--route', route_path,
                                     '--result', self.write('softened.json', softened), '--observation', observation)
        self.assertEqual((2, 'recheck_result_mismatch'), (code, refused['reason_code']))  # B2-5 (decision 92 A / 119 A)
        recorded = self.cli(*record)
        self.assertFalse(recorded['outcome']['accepted'])
        self.assertEqual('missing_evidence', recorded['dispatch_diagnostics']['result_validation_reason_code'])
        self.assertNotIn('CANARY', json.dumps(recorded))
        # Once recorded the host lets the run go; recording it again adds nothing.
        self.wait_for(lambda: ('driver', 'retiring', 'released') in self.stopped_runs, seconds=30)
        code, again = self.attempt(*record)
        # (requirement) D1 (RS-D-2, K4): the record no longer needs the service to hold the run, so recording it
        # again after the host let it go is the same admission (one outcome, below), not a refusal.
        self.assertEqual((0, recorded['host_outcome_digest']), (code, again['host_outcome_digest']))
        store = sqlite3.connect('file:' + str(next(self.state.root.glob('projects/*/history.sqlite3')))
                                + '?mode=ro', uri=True)
        self.addCleanup(store.close)
        self.assertEqual(1, store.execute("SELECT COUNT(*) FROM records WHERE record_type='outcome'").fetchone()[0])
        self.assertEqual([], [row for row in store.execute('SELECT content FROM records')
                              if b'CANARY' in bytes(row[0])])

    def test_the_preview_names_exactly_what_the_child_is_then_given(self):
        task = self.write('task.json', self.task())
        route = self.cli('learning-route', '--task', task)
        context = ('--task', task, '--assignment', self.write('assignment.json', self.assignment_for(route)),
                   '--parent-grant', self.write('grant.json', PARENT_GRANT))
        with mock.patch.object(learning_store.LearningLedger, '__init__', side_effect=AssertionError('ledger opened')):
            preview = self.separate_preview(*context)
        self.assertTrue(preview['preflight_only'])
        self.assertFalse(preview['admission_created'])
        route_path = self.write('route.json', route)
        orchestration = self.cli('learning-open-orchestration')
        opened = self.cli('learning-open-host-run', *context, '--route', route_path,
                          '--orchestration-handle', orchestration['orchestration_handle'])
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', opened['run_handle'])
        self.assertEqual('result', dispatched['bridge_report']['outcome'])
        self.assertEqual(sorted(item['path'] for item in preview['files']), sorted(self.executions()[0]['files']))
        self.assertEqual(preview['capabilities']['model'], route['model'])
        self.assertEqual(preview['capabilities']['sandbox'], 'read-only')


STARTUP_WHY = ('Real CLI and service boundaries: an open landing inside the start-up memory recovery is registered '
               'and dispatches as without the delay (RS-B-4 final fix, review 040-memholds-r2c).')


class StartupRecoverOpenTests(DriverHarness):
    """RS-B-4 (final fix, review 040-memholds-r2c): an open that arrives while the service's start-up memory
    recovery is still under way is registered once that recovery is done, and its dispatch answers as it would
    without the delay. The service's start-up recovery is put on its writer only once the open's run.register
    has been taken by the driver, so the open always lands inside it; nothing here sleeps or depends on load.
    (Holding the writer itself would also hold the orchestration open the test needs first.)"""

    def setUp(self):
        from codex_agents import result_persistence
        self.recover_held, self.memory_at_register, self.recover_fails = threading.Event(), [], False
        self.deferred = None
        original_configure, original_request = (result_persistence.ResultPersistenceLane.configure_memory,
                                                project_driver.RunDriver._request)
        test = self

        class Deferred:
            """The start-up recovery's request, as the driver sees it: queued until it is put on the writer."""
            def __init__(self, lane, arguments):
                self.lane, self.arguments, self.real = lane, arguments, None

            def start(self):
                if self.real is None:
                    self.real = (SimpleNamespace(state='failed', reason='history_unavailable') if test.recover_fails
                                 else self.lane.memory_hold(*self.arguments))

            state = property(lambda self: 'queued' if self.real is None else self.real.state)
            reason = property(lambda self: None if self.real is None else self.real.reason)

        def configure(lane, journal):
            # The real attachment; only the queueing of its recovery is deferred.
            lane.memory_hold = lambda *arguments: Deferred(lane, arguments)
            try:
                self.deferred = original_configure(lane, journal)
            finally:
                del lane.memory_hold
            self.recover_held.set()
            return self.deferred

        def request(driver, connection, enrolled, raw):
            if b'"run.register"' not in raw:
                return original_request(driver, connection, enrolled, raw)
            self.memory_at_register.append(driver._memory_start.state)
            try:
                return original_request(driver, connection, enrolled, raw)
            finally:
                self.deferred.start()

        for owner, name, value in ((result_persistence.ResultPersistenceLane, 'configure_memory', configure),
                                   (project_driver.RunDriver, '_request', request)):
            patcher = mock.patch.object(owner, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        super().setUp()

    def open_during_recovery(self):
        task = self.write('task.json', self.task())
        route = self.cli('learning-route', '--task', task)
        context = ('--task', task, '--assignment', self.write('assignment.json', self.assignment_for(route)),
                   '--parent-grant', self.write('grant.json', PARENT_GRANT))
        route_path = self.write('route.json', route)
        orchestration = self.cli('learning-open-orchestration')
        self.assertTrue(self.recover_held.is_set(), 'the start-up recovery was not held')
        opened = self.cli('learning-open-host-run', *context, '--route', route_path,
                          '--orchestration-handle', orchestration['orchestration_handle'])
        self.assertEqual(['queued'], self.memory_at_register, 'the register did not arrive during the recovery')
        return context, route_path, opened

    def registered_rows(self):
        store = sqlite3.connect('file:' + str(next(self.state.root.glob('projects/*/history.sqlite3'))) + '?mode=ro',
                                uri=True)
        try:
            return store.execute('SELECT run_id,attempt,failed_reason FROM project_registered_runs').fetchall()
        finally:
            store.close()

    @__import__('test_framework').requirements('RS-B-4', why_not_scenario=STARTUP_WHY)
    def test_an_open_during_the_start_up_recovery_is_registered_and_dispatches(self):
        context, route_path, opened = self.open_during_recovery()
        self.assertEqual(('admitted', True), (opened['admission'], opened['project_host_registered']),
                         self.stopped_runs)
        self.wait_for(lambda: len(self.registered_rows()) == 1, seconds=30)
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', opened['run_handle'])
        self.assertEqual('result', dispatched['bridge_report']['outcome'], self.stopped_runs)
        self.assertEqual(1, len(self.executions()))

    @__import__('test_framework').requirements('RS-B-4', why_not_scenario=STARTUP_WHY)
    def test_R6_16_a_during_the_start_up_recovery_dispatch_still_answers_run_failed(self):
        # The exact R6_16_a scenario (the registration report refused by the writer), with the open landing inside
        # the start-up recovery: dispatch answers the required run_failed, never dispatch_unavailable.
        from codex_agents import result_persistence
        from codex_agents.history_contracts import HistoryError
        with mock.patch.object(result_persistence.ResultPersistenceLane, 'report_registered_run',
                               side_effect=HistoryError('history_service_unavailable')), \
                mock.patch.object(codex_preparation.CodexPreparationLane, 'submit') as submit:
            context, route_path, opened = self.open_during_recovery()
            refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', opened['run_handle'],
                               expected=2)
        self.assertEqual('run_failed', refused['reason_code'], (refused, self.stopped_runs))
        self.assertTrue(opened['project_host_registered'], self.stopped_runs)
        submit.assert_not_called()

    @__import__('test_framework').requirements('RS-B-4', why_not_scenario=STARTUP_WHY)
    def test_a_failed_start_up_recovery_refuses_the_waiting_register_as_an_unavailable_service(self):
        # Compatibility, not a red claim: when the recovery itself fails, the waiting register gets the answer an
        # unavailable service gave before this unit (refused history_service_unavailable; the open is left
        # unregistered and its dispatch answers dispatch_unavailable, as before).
        self.recover_fails = True
        context, route_path, opened = self.open_during_recovery()
        self.assertEqual(('admitted', False), (opened['admission'], opened['project_host_registered']))
        # S10 review r1: the open first asks the driver whether a new run may open (run.check, ready), then registers.
        self.assertEqual([('ready', None), ('refused', 'history_service_unavailable')],
                         [(entry[2].get('state'), entry[2].get('reason_code')) for entry in self.stopped_runs
                          if entry[0] == 'client' and isinstance(entry[2], dict)], self.stopped_runs)
        self.assertEqual([], self.registered_rows())
        refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', opened['run_handle'],
                           expected=2)
        self.assertEqual('dispatch_unavailable', refused['reason_code'], refused)


class RefusedRegistrationViewTests(DriverHarness):
    """RS-B-4 final fix with W5: a run whose registration report is refused leaves the driver's memory at once (M7),
    yet a prepare that arrives after that, within FAILED_VIEW_SECONDS, still reads its failure (run_failed),
    never dispatch_unavailable. The dispatch is sent only once the driver has dropped the run (event-coordinated)."""

    @__import__('test_framework').requirements('RS-B-4', why_not_scenario=STARTUP_WHY)
    def test_R6_16_a_a_prepare_after_the_failed_run_left_memory_still_answers_run_failed(self):
        from codex_agents import result_persistence
        from codex_agents.history_contracts import HistoryError
        released, original = [], project_driver.RunDriver._release_failed

        def release(driver, run):
            original(driver, run)
            if run.state == 'released':
                released.append((driver, run.key))
        with mock.patch.object(result_persistence.ResultPersistenceLane, 'report_registered_run',
                               side_effect=HistoryError('history_service_unavailable')), \
                mock.patch.object(project_driver.RunDriver, '_release_failed', release), \
                mock.patch.object(codex_preparation.CodexPreparationLane, 'submit') as submit:
            context, route_path, _, run_handle = self.open_run()
            self.wait_for(lambda: released and released[-1][1][0] == run_handle
                          and released[-1][1] not in released[-1][0]._runs, seconds=30)
            refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        self.assertEqual('run_failed', refused['reason_code'], (refused, self.stopped_runs))
        submit.assert_not_called()


class WarmUpGateTests(unittest.TestCase):
    """LRS-6, LRS-7: a final answer never changes; the start-up checks are visible. No service is started."""

    def driver(self, *, listed, swept, lost=None, fenced=None, failures=None, now=5.0):
        driver = object.__new__(project_driver.RunDriver)
        driver._earlier_listed, driver._swept = listed, swept
        driver._lost, driver._fenced, driver._earlier_fences = lost or {}, fenced or {}, {}
        driver._clock, driver._warm_started, driver._warm_failures = (lambda: now), 2.0, failures or {}
        return driver

    def test_LRS_6_each_start_up_condition_alone_keeps_run_settling_before_any_known_entry(self):
        for listed, swept in ((False, True), (True, False), (False, False)):
            for known in ({'lost': {'h': ('codex', 'released')}}, {'fenced': {'h': 'codex'}}, {}):
                with self.subTest(listed=listed, swept=swept, known=sorted(known)):
                    reply = self.driver(listed=listed, swept=swept, **known)._unheld_reply('h', 'codex')
                    self.assertEqual({'state': 'failed', 'reason_code': 'run_settling'}, reply)

    def test_LRS_6_after_both_conditions_the_known_answers_are_unchanged(self):
        both = dict(listed=True, swept=True)
        self.assertEqual('run_lost', self.driver(**both, lost={'h': ('codex', 'released')})._unheld_reply('h', 'codex')['reason_code'])
        self.assertEqual('run_lost_held', self.driver(**both, lost={'h': ('codex', 'held')})._unheld_reply('h', 'codex')['reason_code'])
        self.assertEqual('run_closed', self.driver(**both, fenced={'h': 'codex'})._unheld_reply('h', 'codex')['reason_code'])
        self.assertEqual('history_not_authorized', self.driver(**both, fenced={'h': 'claude'})._unheld_reply('h', 'codex')['reason_code'])
        self.assertEqual({'state': 'refused', 'reason_code': 'history_orchestration_unavailable'},
                         self.driver(**both)._unheld_reply('h', 'codex'))

    def test_LRS_7_the_warm_up_report_names_state_phase_and_fixed_code(self):
        self.assertEqual(('warming', 3000, None, None), self.driver(listed=False, swept=False).warm_up())
        self.assertEqual(('ready', 3000, None, None), self.driver(listed=True, swept=True).warm_up())
        self.assertEqual(('failing', 3000, 'sweep', 'sweep_failed'),
                         self.driver(listed=True, swept=False, failures={'sweep': 'sweep_failed'}).warm_up())
        self.assertEqual(('failing', 3000, 'listing', 'history_service_unavailable'),
                         self.driver(listed=False, swept=False, failures={'sweep': 'sweep_failed',
                                                                          'listing': 'history_service_unavailable'}).warm_up())


class HostRestartTests(DriverHarness):
    """The project host stops mid-run and starts again: nothing is claimed that is not known."""

    def test_after_a_host_restart_the_run_is_reported_lost_and_the_primary_can_continue(self):
        # The project host the harness started is replaced by one this test can stop alone.
        context, route_path, orchestration, run_handle = self.open_run()
        self.frames('codex', [{'type': 'thread.started', 'thread_id': 'orphan'}, {'sleep': 30},
                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        process = self.separate_dispatch(context, route_path, run_handle)
        self.wait_for(lambda: [i for i in self.invocations('codex') if 'exec' in i['argv']], seconds=30)
        target = ('--orchestration-handle', orchestration, '--run-handle', run_handle)
        self.assertIn(self.cli('learning-run-status', *target)['health'], {'starting', 'active', 'quiet'})
        self.restart_host()
        process.communicate(timeout=60)
        # The new host does not know the old run: it is lost (abandoned, outcome unknown), never an outcome.
        # LRS-3 (setup only): while the new host warms up it answers run_settling; wait, bounded, for it to know.
        self.wait_for(lambda: self.cli('learning-run-status', *target, expected=2)['reason_code'] != 'run_settling',
                      seconds=30)
        after = self.cli('learning-run-status', *target, expected=2)
        self.assertFalse(after['ready'])
        self.assertNotIn('health', after)
        self.assertEqual(('run_lost', 'abandoned', 'unknown'),
                         (after['reason_code'], after['terminal_state'], after['outcome']))
        # The stopped host settled it on its way out, once its child and watchdog were gone:
        # no release receipt is invented, but the binding is abandoned and the slot no longer counts.
        # Corrected for O0b RS-A-2 (requirement): the slot is now released as `lost`, for good, its release
        # digest the written decision's (the register's receipt), never a completion receipt.
        unsettled = [tuple(row) for row in self.ledger._connection.execute(
            'SELECT a.released_at_ms IS NOT NULL,a.release_digest IS r.receipt,r.release_kind,h.binding_state,'
            'h.abandoned_reason,EXISTS(SELECT 1 FROM capacity_completions c WHERE c.project_id=a.project_id '
            'AND c.handle_digest=a.handle_digest) FROM active_run_capacity a '
            'JOIN host_run_bindings h ON h.project_id=a.project_id AND h.handle_digest=a.handle_digest '
            "JOIN run_holds r ON r.project_id=a.project_id AND r.kind='run_slot' AND r.identity=a.handle_digest")]
        self.assertEqual([(1, 1, 'lost', 'abandoned', 'service_lost', 0)], unsettled)
        self.assertTrue(self.ledger.drained())
        # The primary carries on: a new run in the same orchestration routes, opens and runs.
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        task = self.write('next-task.json', {**self.task(), 'id': 'task-next'})
        route = self.cli('learning-route', '--task', task)
        assigned = {**self.assignment_for(route), 'assignment_id': 'next', 'task_id': 'task-next'}
        nxt = ('--task', task, '--assignment', self.write('next-assignment.json', assigned),
               '--parent-grant', self.write('grant.json', PARENT_GRANT))
        nxt_route = self.write('next-route.json', route)
        opened = self.cli('learning-open-host-run', *nxt, '--route', nxt_route, '--orchestration-handle', orchestration)
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled({**result(), 'assignment_id': 'next'})))
        dispatched = self.cli('dispatch', *nxt, '--route', nxt_route, '--run-handle', opened['run_handle'])
        self.assertEqual('result', dispatched['bridge_report']['outcome'])
        # The earlier run's claim keeps no completion receipt, and neither child was started twice.
        # Corrected for O0b RS-A-2 (requirement): it is released as `lost` (its decision written), not completed.
        claims = [tuple(row) for row in self.ledger._connection.execute(
            "SELECT a.released_at_ms IS NOT NULL,r.release_kind FROM active_run_capacity a JOIN run_holds r "
            "ON r.project_id=a.project_id AND r.kind='run_slot' AND r.identity=a.handle_digest "
            "ORDER BY a.claimed_at_ms")]
        self.assertEqual(2, len(claims))
        self.assertEqual((1, 'lost'), claims[0])
        self.assertEqual(2, len([i for i in self.invocations('codex') if 'exec' in i['argv']]))

    def test_LRS_2_a_fresh_host_still_warming_up_says_run_settling_never_the_generic_refusal(self):
        """LRS-1/LRS-2: before the new host's first sweep is collected, an earlier host's run is not 'not found'."""
        context, route_path, orchestration, run_handle = self.open_run()
        self.frames('codex', [{'type': 'thread.started', 'thread_id': 'orphan'}, {'sleep': 30},
                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        process = self.separate_dispatch(context, route_path, run_handle)
        self.wait_for(lambda: [i for i in self.invocations('codex') if 'exec' in i['argv']], seconds=30)
        target = ('--orchestration-handle', orchestration, '--run-handle', run_handle)
        host = [t for t in self.threads if t.name.startswith('test-project-host-')][0]
        self._host_stop.set()
        host.join(20)
        self.assertFalse(host.is_alive())
        self.threads.remove(host)
        process.communicate(timeout=60)
        # The new host's first sweep is held: it has not been collected, so nothing is known about earlier runs.
        original, gate, entered = project_driver.RunDriver._settle_lost, threading.Event(), threading.Event()

        def held(driver, own):
            if not own:
                entered.set()
                gate.wait(60)
            return original(driver, own)
        try:
            with mock.patch.object(project_driver.RunDriver, '_settle_lost', held):
                self.start_project_host(self.project)
                self.wait_for(entered.is_set, seconds=30)
                during = self.cli('learning-run-status', *target, expected=2)
                self.assertEqual(('run_settling', False), (during['reason_code'], during['ready']))
                self.assertNotIn('terminal_state', during)
                self.assertNotIn('outcome', during)
                self.assertIn('again', during['error'])
                gate.set()
                self.wait_for(lambda: self.cli('learning-run-status', *target, expected=2)['reason_code']
                              != 'run_settling', seconds=30)
        finally:
            gate.set()
        after = self.cli('learning-run-status', *target, expected=2)
        self.assertEqual(('run_lost', 'abandoned', 'unknown'),
                         (after['reason_code'], after['terminal_state'], after['outcome']))

    def test_LRS_7_a_failing_first_sweep_is_shown_in_status_with_its_phase_and_fixed_code(self):
        host = [t for t in self.threads if t.name.startswith('test-project-host-')][0]
        self._host_stop.set()
        host.join(20)
        self.assertFalse(host.is_alive())
        self.threads.remove(host)
        with mock.patch.object(project_driver.RunDriver, '_settle_lost', side_effect=RuntimeError('/secret/path boom')):
            self.start_project_host(self.project)
            self.wait_for(lambda: ((self.cli('learning-status').get('project_service') or {}).get('warm_up') or {})
                          .get('state') == 'failing', seconds=30)
            service = self.cli('learning-status')['project_service']
        self.assertEqual(('failing', 'sweep', 'sweep_failed'), tuple(service['warm_up'][k] for k in (
            'state', 'failed_phase', 'last_failure_code')))
        self.assertIn('last check failed (sweep_failed)', service['summary'])
        self.assertNotIn('secret', json.dumps(service))

    def test_LRS_5_a_failed_first_sweep_keeps_the_host_warming_up(self):
        """Decision 228: only a collected sweep result ends the warm-up."""
        from concurrent.futures import Future
        driver = object.__new__(project_driver.RunDriver)
        driver._clock, driver._next_sweep, driver._lost, driver._swept = (lambda: 0.0), 1e9, {}, False
        driver._warm_failures = {}  # LRS-7 state the sweep step now also keeps (setup only)
        failed = Future()
        failed.set_exception(RuntimeError('sweep failed'))
        driver._sweep = failed
        driver._sweep_lost()
        self.assertFalse(driver._swept)
        done = Future()
        done.set_result({'h': ('host', 'released')})
        driver._sweep = done
        driver._sweep_lost()
        self.assertTrue(driver._swept)
        self.assertEqual({'h': ('host', 'released')}, driver._lost)

    def restart_host(self):
        """Stop the running project host and start a fresh one for the same project."""
        host = [t for t in self.threads if t.name.startswith('test-project-host-')][0]
        self._host_stop.set()
        host.join(20)
        self.assertFalse(host.is_alive())
        self.threads.remove(host)
        self.start_project_host(self.project)

    def setUp(self):
        self._host_stop = threading.Event()
        original = DriverHarness.start_project_host

        def first(harness, project, stop=None):
            return original(harness, project, stop or self._host_stop)

        with mock.patch.object(DriverHarness, 'start_project_host', first):
            super().setUp()


    def test_034_R7_a_finished_run_whose_result_was_never_recorded_no_longer_blocks_close(self):
        """0.3.4 R7 (local-routing orc_0f42): the reply was lost, then the service restarted. Dispatching
        again is no longer possible and classification refuses a leased run, so in 0.8.29 the
        orchestration could never close. The account's verified release proves the run is over."""
        context, route_path, orchestration, run_handle = self.open_run()
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle)

        def released():
            # The account's release, acknowledged in the project store (read without the service).
            import sqlite3
            for path in self.state.root.rglob('history.sqlite3'):
                connection = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)
                try:
                    if connection.execute('SELECT COUNT(*) FROM project_cleanup_reservations '
                                          'WHERE account_release_digest IS NOT NULL').fetchone()[0]:
                        return True
                except sqlite3.Error:
                    pass
                finally:
                    connection.close()
            return False
        self.wait_for(released, seconds=30)
        self.restart_host()
        closed = self.cli('learning-close-orchestration', '--orchestration-handle', orchestration, '--status', 'failed')
        self.assertEqual('failed', closed['status'], closed)


class ManyRunsTests(DriverHarness):
    """A long-lived service runs more children than it tracks at once (four), one after another."""

    worker_once = None  # Set below to HostVerificationTests.worker.
    verifier = None
    verified = None

    def recorded_run(self, name, orchestration):
        task = self.write(name + '-task.json', {**self.task(), 'id': 'task-' + name})
        route = self.cli('learning-route', '--task', task)
        assigned = {**self.assignment_for(route), 'assignment_id': name, 'task_id': 'task-' + name}
        context = ('--task', task, '--assignment', self.write(name + '-assignment.json', assigned),
                   '--parent-grant', self.write('grant.json', PARENT_GRANT))
        route_path = self.write(name + '-route.json', route)
        opened = self.cli('learning-open-host-run', *context, '--route', route_path,
                          '--orchestration-handle', orchestration)
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled({**result(), 'assignment_id': name})))
        with mock.patch.object(self, 'assertEqual', side_effect=lambda *a: unittest.TestCase.assertEqual(
                self, *a[:2], (a[2] if len(a) > 2 else '') + ' driver stopped at %r' % (self.stopped_runs[-30:],))):
            dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', opened['run_handle'])
        self.assertEqual('result', dispatched['bridge_report']['outcome'], self.stopped_runs[-30:])
        observation = self.write(name + '-observation.json', {'run_handle': opened['run_handle'], 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        self.cli('learning-record-host-result', *context, '--route', route_path,
                 '--result', self.write(name + '-result.json', dispatched['result']), '--observation', observation)
        return opened['run_handle']

    def worker(self):
        """The worker, then four more recorded runs: more than the service tracks at once."""
        orchestration, worker_result, digest = self.worker_once()
        for index in range(4):
            self.recorded_run('later%d' % index, orchestration)
        return orchestration, worker_result, digest

    def test_a_verifier_and_qa_of_an_early_run_work_after_later_runs_pushed_it_past_four(self):
        from tests.test_bridge import passing_check_report
        worker, verifier, verifier_assignment, verifier_result = self.verified()
        with mock.patch.object(cli, 'run_operational_check_suite',
                               side_effect=lambda _root, **_scratch: passing_check_report()):
            checks = self.cli('learning-run-operational-checks', '--host-outcome-digest', worker,
                              '--verifier-host-outcome-digest', verifier)
        self.assertTrue(checks['checks_passed'])
        qa = self.cli('learning-record-operational-qa', '--host-outcome-digest', worker,
                      '--verifier-host-outcome-digest', verifier, '--check-receipt', checks['check_receipt'],
                      '--evaluator-assignment', self.write('eval-assignment.json', json.loads(
                          Path(self.temporary.name, 'project-assignment.json').read_text())),
                      '--evaluator-result', str(Path(self.temporary.name, 'worker-result.json')),
                      '--verifier-assignment', self.write('ver-assignment.json', verifier_assignment),
                      '--verifier-result', self.write('ver-result.json', verifier_result))
        self.assertTrue(qa['ready'])
        self.assertIn('accepted', json.dumps(qa))
        self.assertEqual(6, len([i for i in self.invocations('codex') if 'exec' in i['argv']]))

    def test_status_of_a_run_the_service_has_forgotten_answers_not_found(self):
        orchestration = self.cli('learning-open-orchestration')['orchestration_handle']
        run_handle = self.recorded_run('only', orchestration)
        # Recorded, released and retired: the service no longer tracks it.
        self.wait_for(lambda: ('driver', 'retiring', 'released') in self.stopped_runs, seconds=30)
        status = self.cli('learning-run-status', '--orchestration-handle', orchestration, '--run-handle', run_handle,
                          expected=2)
        self.assertEqual((False, 'control_attempt_not_found'), (status['ready'], status['reason_code']))
        self.assertNotIn('health', status)


class HostVerificationTests(DriverHarness):
    """A verifier of a host-driven worker is opened, prepared and run through the same host."""

    def worker(self):
        context, route_path, orchestration, run_handle = self.open_run()
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle)
        observation = self.write('observation.json', {'run_handle': run_handle, 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        recorded = self.cli('learning-record-host-result', *context, '--route', route_path,
                            '--result', self.write('worker-result.json', dispatched['result']),
                            '--observation', observation)
        return orchestration, dispatched['result'], recorded['host_outcome_digest']

    def verifier(self, orchestration, digest, **changes):
        task = {**self.task(), 'id': 'verify-1', 'objective': 'Independently verify the research result',
                'family': 'verification', 'verification_for_family': 'research',
                'verification_for_provider': 'codex', 'verification_for_outcome': digest,
                'owned_paths': ['source.txt'], **changes}
        task_path = self.write('verifier-task.json', task)
        route = self.cli('learning-route', '--task', task_path)
        assigned = self.assignment_for(route, assignment_id='verify-assignment-1', task_id='verify-1',
                                       objective=task['objective'], context=[digest], owned_paths=['source.txt'],
                                       verification_required=route['verification_required'])
        context = ('--task', task_path, '--assignment', self.write('verifier-assignment.json', assigned),
                   '--parent-grant', self.write('grant.json', PARENT_GRANT))
        return route, assigned, context, self.write('verifier-route.json', route)

    def verified(self):
        orchestration, worker_result, digest = self.worker()
        route, assigned, context, route_path = self.verifier(orchestration, digest)
        self.assertEqual(('codex', 'bridge'), (route['provider'], route['dispatch']))
        opened = self.cli('learning-open-host-run', *context, '--route', route_path,
                          '--orchestration-handle', orchestration)
        self.assertEqual(('admitted', True), (opened['admission'], opened['project_host_registered']))
        (self.tools / 'codex-last-message.json').write_text(
            json.dumps(null_filled({**result(), 'assignment_id': assigned['assignment_id']})))
        with mock.patch.object(self, 'assertEqual', side_effect=lambda *a: unittest.TestCase.assertEqual(
                self, *a[:2], (a[2] if len(a) > 2 else '') + ' driver stopped at %r' % (self.stopped_runs,))):
            dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', opened['run_handle'])
        self.assertEqual('result', dispatched['bridge_report']['outcome'])
        invocation = [i for i in self.invocations('codex') if 'exec' in i['argv']][-1]
        self.assertEqual(['.orchestration-input/worker-result.json', 'source.txt'], invocation['files'])
        placed = invocation['reserved_inputs']['worker-result.json']
        self.assertEqual(worker_result, json.loads(placed['content']))
        self.assertEqual('0o400', placed['mode'])  # Read-only, and the prompt names it.
        self.assertIn('.orchestration-input/worker-result.json', invocation['stdin'])
        observation = self.write('verifier-observation.json', {'run_handle': opened['run_handle'], 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        recorded = self.cli('learning-record-host-result', *context, '--route', route_path,
                            '--result', self.write('verifier-result.json', dispatched['result']),
                            '--observation', observation)
        self.assertRegex(recorded['host_outcome_digest'], '^[0-9a-f]{64}$')
        return digest, recorded['host_outcome_digest'], assigned, dispatched['result']

    def test_a_verifier_gets_the_recorded_worker_result_through_the_host(self):
        self.verified()

    def test_operational_qa_of_a_host_worker_and_verifier_goes_through_the_project(self):
        worker, verifier, verifier_assignment, verifier_result = self.verified()
        from tests.test_bridge import passing_check_report
        with mock.patch.object(cli, 'run_operational_check_suite',
                               side_effect=lambda _root, **_scratch: passing_check_report()):
            checks = self.cli('learning-run-operational-checks', '--host-outcome-digest', worker,
                              '--verifier-host-outcome-digest', verifier)
        self.assertTrue(checks['checks_passed'])
        files = {'--evaluator-assignment': self.write('eval-assignment.json', json.loads(
                     Path(self.temporary.name, 'project-assignment.json').read_text())),
                 '--evaluator-result': str(Path(self.temporary.name, 'worker-result.json')),
                 '--verifier-assignment': self.write('ver-assignment.json', verifier_assignment),
                 '--verifier-result': self.write('ver-result.json', verifier_result)}
        qa = self.cli('learning-record-operational-qa', '--host-outcome-digest', worker,
                      '--verifier-host-outcome-digest', verifier, '--check-receipt', checks['check_receipt'],
                      *[item for pair in files.items() for item in pair])
        self.assertTrue(qa['ready'])
        self.assertIn('accepted', json.dumps(qa))
        # A verifier assignment that is not the recorded one (here relabelled) is refused.
        relabelled = {**files, '--verifier-assignment': self.write('relabelled.json', {
            **verifier_assignment, 'role': 'another_verification_worker'})}
        refused = self.cli('learning-record-operational-qa', '--host-outcome-digest', worker,
                           '--verifier-host-outcome-digest', verifier, '--check-receipt', checks['check_receipt'],
                           *[item for pair in relabelled.items() for item in pair], expected=2)
        self.assertFalse(refused['ready'])
        with mock.patch.object(learning_store.LearningLedger, '__init__', side_effect=AssertionError('legacy ledger')):
            again = self.cli('learning-record-operational-qa', '--host-outcome-digest', worker,
                             '--verifier-host-outcome-digest', verifier, '--check-receipt', checks['check_receipt'],
                             *[item for pair in files.items() for item in pair])
        # A repeat is the same committed QA, now reported as known; no legacy ledger is opened.
        self.assertEqual((False, True), (qa['known'], again['known']))
        same = {'known', 'learning_cycle'}  # Each call runs its own learning cycle.
        self.assertEqual({k: v for k, v in qa.items() if k not in same},
                         {k: v for k, v in again.items() if k not in same})
        self.assertEqual('available', qa['learning_cycle']['summary_state'])

    def test_accepted_reconnaissance_of_the_same_task_is_trusted_routing_evidence(self):
        base = self.task()
        original_worker = self.worker

        def reconnaissance():
            # The worker's task does not yet know how broad the work is.
            with mock.patch.object(self, 'task', return_value={**base, 'context_breadth': 'unknown'}):
                return original_worker()

        with mock.patch.object(self, 'worker', reconnaissance):
            worker, verifier, verifier_assignment, verifier_result = self.verified()
        hard = {**base, 'operation': 'end_to_end', 'complexity': 'extreme', 'ambiguity': 'high',
                'context_breadth': 'cross_system', 'routing_evidence_refs': ['outcome:' + worker]}
        hard_path = self.write('hard-task.json', hard)
        plain = self.cli('learning-route', '--task', self.write('plain-task.json', {**hard, 'routing_evidence_refs': []}))
        # Recorded but not yet through QA: cited evidence is refused, not ignored.
        with mock.patch.object(cli, '_learning_ledger', side_effect=AssertionError('ledger path')):
            early = self.cli('learning-route', '--task', hard_path, expected=2)
        self.assertFalse(early['ready'])
        from tests.test_bridge import passing_check_report
        with mock.patch.object(cli, 'run_operational_check_suite',
                               side_effect=lambda _root, **_scratch: passing_check_report()):
            checks = self.cli('learning-run-operational-checks', '--host-outcome-digest', worker,
                              '--verifier-host-outcome-digest', verifier)
        qa = self.cli('learning-record-operational-qa', '--host-outcome-digest', worker,
                      '--verifier-host-outcome-digest', verifier, '--check-receipt', checks['check_receipt'],
                      '--evaluator-assignment', self.write('eval-assignment.json', json.loads(
                          Path(self.temporary.name, 'project-assignment.json').read_text())),
                      '--evaluator-result', str(Path(self.temporary.name, 'worker-result.json')),
                      '--verifier-assignment', self.write('ver-assignment.json', verifier_assignment),
                      '--verifier-result', self.write('ver-result.json', verifier_result))
        self.assertTrue(qa['ready'])
        with mock.patch.object(learning_store.LearningLedger, '__init__', side_effect=AssertionError('ledger opened')), \
                mock.patch.object(cli, 'CollectorMaintenance', side_effect=AssertionError('collector paused')):
            routed = self.cli('learning-route', '--task', hard_path)
            self.assertIn('hard_end_to_end_evidence', json.dumps(routed))
            self.assertNotIn('hard_end_to_end_evidence', json.dumps(plain))
            # The same evidence cited for another task, or for another family, is refused.
            for change in ({'id': 'another-task'}, {'family': 'coding'}):
                with self.subTest(change=change):
                    other = self.cli('learning-route', '--task', self.write('other-task.json', {**hard, **change}),
                                     expected=2)
                    self.assertFalse(other['ready'])
        # Evidence this service does not hold is left to the ledger, never assumed.
        unknown = self.write('unknown-task.json', {**hard, 'routing_evidence_refs': ['outcome:' + 'f' * 64]})
        with mock.patch.object(cli, '_learning_ledger', side_effect=learning_store.LedgerError("routing evidence is not QA accepted")):
            self.assertFalse(self.cli('learning-route', '--task', unknown, expected=2)['ready'])
        # Once the project's learning lives in its own store, the ledger's frozen copy
        # cannot vouch for a run: the owner may have rejected it since.
        from codex_agents.collector_client import CollectorClient
        self.assertTrue(CollectorClient(self.state.socket, timeout=5).learning_moved_if_empty(self.project))
        with mock.patch.object(cli, '_learning_ledger', side_effect=AssertionError('ledger path')):
            self.assertFalse(self.cli('learning-route', '--task', unknown, expected=2)['ready'])
            self.assertIn('hard_end_to_end_evidence', json.dumps(self.cli('learning-route', '--task', hard_path)))

    def test_a_complete_orchestration_never_opens_the_ledger_or_pauses_the_collector(self):
        from tests.test_bridge import passing_check_report

        with mock.patch.object(learning_store.LearningLedger, '__init__', side_effect=AssertionError('ledger opened')), \
                mock.patch.object(cli, 'CollectorMaintenance', side_effect=AssertionError('collector paused')), \
                mock.patch.object(cli, '_learning_ledger', side_effect=AssertionError('ledger path')):
            self.assertTrue(self.cli('learning-status')['active'])
            worker, verifier, verifier_assignment, verifier_result = self.verified()
            with mock.patch.object(cli, 'run_operational_check_suite',
                                   side_effect=lambda _root, **_scratch: passing_check_report()):
                checks = self.cli('learning-run-operational-checks', '--host-outcome-digest', worker,
                                  '--verifier-host-outcome-digest', verifier)
            qa = self.cli('learning-record-operational-qa', '--host-outcome-digest', worker,
                          '--verifier-host-outcome-digest', verifier, '--check-receipt', checks['check_receipt'],
                          '--evaluator-assignment', self.write('eval-assignment.json', json.loads(
                              Path(self.temporary.name, 'project-assignment.json').read_text())),
                          '--evaluator-result', str(Path(self.temporary.name, 'worker-result.json')),
                          '--verifier-assignment', self.write('ver-assignment.json', verifier_assignment),
                          '--verifier-result', self.write('ver-result.json', verifier_result))
            self.assertEqual('available', qa['learning_cycle']['summary_state'])
            store = sqlite3.connect('file:' + str(next(self.state.root.glob('projects/*/history.sqlite3')))
                                    + '?mode=ro', uri=True)
            self.addCleanup(store.close)
            orchestration = json.loads(store.execute(
                'SELECT content FROM project_orchestration_checkpoints ORDER BY sequence DESC LIMIT 1').fetchone()[0])['snapshot']
            handle = orchestration['orchestration_handle']
            self.assertEqual('active', self.cli('learning-orchestration-status', '--orchestration-handle', handle)[
                'current']['snapshot']['status'])
            report = self.cli('learning-orchestration-report', '--orchestration-id', orchestration['orchestration_id'])
            self.assertEqual(1, report['qa']['passed'])
            closed = self.cli('learning-close-orchestration', '--orchestration-handle', handle, '--status', 'completed')
            self.assertEqual('completed', closed['current']['snapshot']['status'])

    def test_owner_learning_commands_work_on_a_project_whose_learning_lives_in_its_own_store(self):
        from codex_agents.collector_client import CollectorClient
        from tests.learning_support import sign_owner_payload
        from tests.test_bridge import passing_check_report

        worker, verifier, verifier_assignment, verifier_result = self.verified()
        with mock.patch.object(cli, 'run_operational_check_suite',
                               side_effect=lambda _root, **_scratch: passing_check_report()):
            checks = self.cli('learning-run-operational-checks', '--host-outcome-digest', worker,
                              '--verifier-host-outcome-digest', verifier)
        self.cli('learning-record-operational-qa', '--host-outcome-digest', worker,
                 '--verifier-host-outcome-digest', verifier, '--check-receipt', checks['check_receipt'],
                 '--evaluator-assignment', self.write('eval-assignment.json', json.loads(
                     Path(self.temporary.name, 'project-assignment.json').read_text())),
                 '--evaluator-result', str(Path(self.temporary.name, 'worker-result.json')),
                 '--verifier-assignment', self.write('ver-assignment.json', verifier_assignment),
                 '--verifier-result', self.write('ver-result.json', verifier_result))
        # Nothing to copy from the ledger: the project is simply marked as living in its own store.
        client = CollectorClient(self.state.socket, timeout=5)
        self.assertTrue(client.learning_moved_if_empty(self.project))
        self.assertEqual('complete', self.cli('learning-status')['learning_migration'])
        with mock.patch.object(learning_store.LearningLedger, '__init__', side_effect=AssertionError('ledger opened')), \
                mock.patch.object(cli, 'CollectorMaintenance', side_effect=AssertionError('collector paused')):
            cycle = self.cli('learning-run-cycle')  # An explicit cycle reports in full.
            self.assertTrue(cycle['ready'])
            self.assertEqual(([], 0), (cycle['mined_case_ids'], cycle['expired_records']))
            self.assertEqual(0, cycle['analysis']['owner_feedback_excluded'])
            analysis = self.cli('learning-analyze', '--as-of-ms', '1', '--max-age-ms', '86400000')
            self.assertEqual(set(cycle['analysis']), set(analysis['analysis']))
            mined = self.cli_for(self.project, 'learning-mine-case', '--source-outcome-id', 'x', '--task', 'missing.json',
                                 '--criteria-digest', 'a' * 64, '--lineage-digest', 'b' * 64, expected=2)
            self.assertFalse(mined['ready'])
            # The verified worker outcome and the case mined from it.
            store = sqlite3.connect('file:' + str(next(self.state.root.glob('projects/*/history.sqlite3')))
                                    + '?mode=ro', uri=True)
            self.addCleanup(store.close)
            cases = [json.loads(row[0]) for row in store.execute(
                "SELECT content FROM records WHERE record_type='evaluation_case'")]
            self.assertEqual(1, len(cases))
            outcome = json.loads(store.execute("SELECT content FROM records WHERE record_id=?",
                                               (cases[0]['source_outcome_id'],)).fetchone()[0])
            review = ('learning-review-case', '--case-id', cases[0]['record_id'], '--review-digest', 'd' * 64,
                      '--similarity-group-digest', 'e' * 64, '--destination', 'promotion_holdout', '--freeze')
            reviewed = self.cli(*review)
            self.assertEqual((True, 'promotion_holdout', True, cases[0]['record_id']), (
                reviewed['stored'], reviewed['record']['corpus_state'], reviewed['record']['frozen'],
                reviewed['record']['supersedes_case_id']))
            self.assertEqual('available', reviewed['learning_cycle']['summary_state'])
            self.assertFalse(self.cli(*review)['stored'])  # The same review again is the same record.
            # A development case enters a controlled corpus once.
            again = self.cli_for(self.project, 'learning-review-case', '--case-id', cases[0]['record_id'],
                                 '--review-digest', 'f' * 64, '--similarity-group-digest', 'e' * 64,
                                 '--destination', 'canary', expected=2)
            self.assertEqual('case_review_refused', again['reason_code'])
            self.assertIn('controlled corpus', again['error'])
            missing = self.cli_for(self.project, 'learning-review-case', '--case-id', 'no-such-case',
                                   '--review-digest', 'd' * 64, '--similarity-group-digest', 'e' * 64,
                                   '--destination', 'canary', expected=2)
            self.assertEqual('case_unknown', missing['reason_code'])
            # The owner rejects the run: signed, checked by the account owner, kept with its signature.
            feedback = ('learning-record-feedback', '--run-id', outcome['run_id'], '--label', 'rejected',
                        '--reason-code', 'incorrect', '--observed-at-ms', '5')
            unsigned = self.cli(*feedback)
            self.assertTrue(unsigned['requires_signature'])
            payload = base64.b64decode(unsigned['signing_payload_b64'])
            forged = self.write('forged.sig', 'not a signature')
            refused = self.cli_for(self.project, *feedback, '--signature', forged, expected=2)
            self.assertEqual('owner record signature is invalid', refused['error'])
            signature = sign_owner_payload(self.owner_key, payload, 'feedback-signature')
            stored = self.cli(*feedback, '--signature', str(signature))
            self.assertEqual((True, 'rejected'), (stored['stored'], stored['record']['label']))
            self.assertFalse(self.cli(*feedback, '--signature', str(signature))['stored'])
            unknown = ('learning-record-feedback', '--run-id', 'run-nobody-ran', '--label', 'rejected',
                       '--reason-code', 'incorrect', '--observed-at-ms', '5')
            unknown_signature = sign_owner_payload(
                self.owner_key, base64.b64decode(self.cli(*unknown)['signing_payload_b64']), 'unknown-signature')
            self.assertEqual('feedback_run_unknown', self.cli_for(
                self.project, *unknown, '--signature', str(unknown_signature), expected=2)['reason_code'])
            after = self.cli('learning-run-cycle')
            self.assertEqual(1, after['analysis']['owner_feedback_excluded'])
            # Statistics of the orchestration, from the project's own records.
            orchestration = json.loads(store.execute(
                'SELECT content FROM project_orchestration_checkpoints ORDER BY sequence DESC LIMIT 1').fetchone()[0])['snapshot']
            statistics = self.cli('learning-orchestration-report', '--orchestration-id', orchestration['orchestration_id'])
            self.assertEqual(('active', 2, 2, 0), (statistics['status'], statistics['runs']['opened'],
                                                   statistics['runs']['terminal'], statistics['runs']['pending']))
            self.assertEqual({'passed': 1, 'failed': 0, 'pending': 0, 'attention_required': False}, statistics['qa'])
            self.assertEqual(2, sum(statistics['by_role'].values()))
            self.assertEqual({'bridge': 2}, statistics['by_agent_type'])
            self.assertNotIn('source.txt', json.dumps(statistics))
        self.assertEqual(1, store.execute('SELECT COUNT(*) FROM project_owner_attestations').fetchone()[0])
        self.assertEqual(1, store.execute("SELECT COUNT(*) FROM records WHERE record_type='feedback'").fetchone()[0])
        self.assertTrue(self.ledger.learning_moved(self.project_id))

    def recorded_worker(self, orchestration, task_id):
        """One more Codex worker in the same orchestration, dispatched and recorded."""
        task = {**self.task(), 'id': task_id}
        task_path = self.write(task_id + '.json', task)
        route = self.cli('learning-route', '--task', task_path)
        assigned = {**self.assignment_for(route), 'assignment_id': task_id + '-assignment', 'task_id': task_id}
        context = ('--task', task_path, '--assignment', self.write(task_id + '-assignment.json', assigned),
                   '--parent-grant', self.write('grant.json', PARENT_GRANT))
        route_path = self.write(task_id + '-route.json', route)
        opened = self.cli('learning-open-host-run', *context, '--route', route_path,
                          '--orchestration-handle', orchestration)
        worker_result = {**result(), 'assignment_id': assigned['assignment_id']}
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(worker_result)))
        dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', opened['run_handle'])
        observation = self.write(task_id + '-observation.json', {'run_handle': opened['run_handle'], 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        recorded = self.cli('learning-record-host-result', *context, '--route', route_path,
                            '--result', self.write(task_id + '-result.json', dispatched['result']),
                            '--observation', observation)
        return {'digest': recorded['host_outcome_digest'], 'assignment': assigned, 'result': dispatched['result']}

    def bound_verifier(self, orchestration, task_id, worker, *, context_digest=None, expected=0):
        task = {**self.task(), 'id': task_id, 'objective': 'Independently verify the research result',
                'family': 'verification', 'verification_for_family': 'research',
                'verification_for_provider': 'codex', 'verification_for_outcome': worker['digest'],
                'owned_paths': ['source.txt']}
        task_path = self.write(task_id + '.json', task)
        route = self.cli('learning-route', '--task', task_path)
        assigned = self.assignment_for(route, assignment_id=task_id + '-assignment', task_id=task_id,
                                       objective=task['objective'], context=[context_digest or worker['digest']],
                                       owned_paths=['source.txt'], verification_required=False)
        context = ('--task', task_path, '--assignment', self.write(task_id + '-assignment.json', assigned),
                   '--parent-grant', self.write('grant.json', PARENT_GRANT))
        route_path = self.write(task_id + '-route.json', route)
        opened = self.cli('learning-open-host-run', *context, '--route', route_path,
                          '--orchestration-handle', orchestration, expected=expected)
        if expected:
            return opened
        verifier_result = {**result(), 'assignment_id': assigned['assignment_id']}
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(verifier_result)))
        dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', opened['run_handle'])
        observation = self.write(task_id + '-observation.json', {'run_handle': opened['run_handle'], 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        recorded = self.cli('learning-record-host-result', *context, '--route', route_path,
                            '--result', self.write(task_id + '-result.json', dispatched['result']),
                            '--observation', observation)
        return {'digest': recorded['host_outcome_digest'], 'assignment': assigned, 'result': dispatched['result']}

    def checks(self, worker, verifier, expected=0):
        from tests.test_bridge import passing_check_report
        with mock.patch.object(cli, 'run_operational_check_suite',
                               side_effect=lambda _root, **_scratch: passing_check_report()):
            return self.cli('learning-run-operational-checks', '--host-outcome-digest', worker['digest'],
                            '--verifier-host-outcome-digest', verifier['digest'], expected=expected)

    def record_qa(self, worker, verifier, receipt, expected=0):
        files = {'--evaluator-assignment': self.write('qa-worker-assignment.json', worker['assignment']),
                 '--evaluator-result': self.write('qa-worker-result.json', worker['result']),
                 '--verifier-assignment': self.write('qa-verifier-assignment.json', verifier['assignment']),
                 '--verifier-result': self.write('qa-verifier-result.json', verifier['result'])}
        return self.cli('learning-record-operational-qa', '--host-outcome-digest', worker['digest'],
                        '--verifier-host-outcome-digest', verifier['digest'], '--check-receipt', receipt,
                        *[item for pair in files.items() for item in pair], expected=expected)

    def test_qa_binds_the_verifier_to_the_outcome_it_was_opened_for(self):
        orchestration = self.cli('learning-open-orchestration')['orchestration_handle']
        worker_a = self.recorded_worker(orchestration, 'task-a')
        worker_b = self.recorded_worker(orchestration, 'task-b')
        # Bound to A, but its assignment names B: refused before anything opens.
        refused = self.bound_verifier(orchestration, 'verify-x', worker_a, context_digest=worker_b['digest'],
                                      expected=2)
        self.assertFalse(refused['ready'])
        verifier_a = self.bound_verifier(orchestration, 'verify-a', worker_a)
        # The verifier opened for A cannot stand in for B's verification.
        self.assertFalse(self.checks(worker_b, verifier_a, expected=2)['ready'])
        checks = self.checks(worker_a, verifier_a)
        self.assertTrue(checks['checks_passed'])
        # Nor can A's receipt be spent on B's QA.
        self.assertFalse(self.record_qa(worker_b, verifier_a, checks['check_receipt'], expected=2)['ready'])
        self.assertTrue(self.record_qa(worker_a, verifier_a, checks['check_receipt'])['ready'])

    def test_a_verifier_bound_to_the_wrong_provider_family_or_orchestration_is_refused(self):
        orchestration, _, digest = self.worker()
        for name, changes in {'provider': {'verification_for_provider': 'claude'},
                              'family': {'verification_for_family': 'coding'}}.items():
            with self.subTest(wrong=name):
                route, assigned, context, route_path = self.verifier(orchestration, digest, **changes)
                refused = self.cli('learning-open-host-run', *context, '--route', route_path,
                                   '--orchestration-handle', orchestration, expected=2)
                self.assertNotEqual('admitted', refused.get('admission'))
        other = self.cli('learning-open-orchestration')['orchestration_handle']
        route, assigned, context, route_path = self.verifier(orchestration, digest)
        refused = self.cli('learning-open-host-run', *context, '--route', route_path,
                           '--orchestration-handle', other, expected=2)
        self.assertNotEqual('admitted', refused.get('admission'))
        self.assertFalse([i for i in self.invocations('codex') if 'exec' in i['argv']][1:])  # Only the worker ran.

    def test_a_verifier_of_an_unknown_or_unrecorded_outcome_is_refused(self):
        orchestration, _, digest = self.worker()
        route, assigned, context, route_path = self.verifier(orchestration, 'f' * 64)
        refused = self.cli('learning-open-host-run', *context, '--route', route_path,
                           '--orchestration-handle', orchestration, expected=2)
        self.assertNotEqual('admitted', refused.get('admission'))


class HostClaudeVerificationTests(HostVerificationTests):
    """The verifier of a Codex worker is a bridged Claude child, for a Claude primary."""
    primary = 'claude'

    def admit(self, provider):
        fingerprint = super().admit(provider)
        if provider == 'codex':
            super().admit('claude')
            from tests.test_bridge import FIXTURES_ROOT
            name = 'claude_agents_verification_worker'  # The routed Claude verifier's installed agent.
            (self.bundle / f'.claude/agents/{name}.md').write_text(
                (FIXTURES_ROOT / f'claude/{name}.md').read_text().replace('\n---\n', '\nmaxTurns: 8\n---\n', 1))
        return fingerprint

    def verified(self):
        orchestration, worker_result, digest = self.worker()  # Routed to Codex: Claude is not enabled yet.
        config = self.project / '.codex/orchestration/provider-routing.json'
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({'version': 1, 'providers': {'codex': {'enabled': True},
                                      'claude': {'enabled': True}}, 'codex_primary_may_bridge_to_claude': True}))
        git(self.project, 'add', '.')
        git(self.project, 'commit', '-qm', 'Both providers')
        route, assigned, context, route_path = self.verifier(orchestration, digest)
        self.assertEqual(('claude', 'bridge'), (route['provider'], route['dispatch']))
        opened = self.cli('learning-open-host-run', *context, '--route', route_path,
                          '--orchestration-handle', orchestration)
        self.assertEqual(('admitted', True), (opened['admission'], opened['project_host_registered']))
        # The client reports the model the route requested.
        self.frames('claude', [init_frame(model=route['model']), RATE_LIMIT, result_frame(json.dumps(
            {**result(), 'assignment_id': assigned['assignment_id']}))])
        dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', opened['run_handle'])
        self.assertEqual('result', dispatched['bridge_report']['outcome'])
        invocation = [i for i in self.invocations('claude') if '-p' in i['argv']][-1]
        self.assertIn('.orchestration-input/worker-result.json', invocation['files'])
        self.assertEqual(worker_result, json.loads(invocation['reserved_inputs']['worker-result.json']['content']))
        observation = self.write('verifier-observation.json', {'run_handle': opened['run_handle'], 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        recorded = self.cli('learning-record-host-result', *context, '--route', route_path,
                            '--result', self.write('verifier-result.json', dispatched['result']),
                            '--observation', observation)
        return digest, recorded['host_outcome_digest'], assigned, dispatched['result']


class ClaudePrimaryDriverTests(ProjectDriverTests):
    """Path B: a Claude primary bridges the same Codex child through the same host."""
    primary = 'claude'


class ClaudeChildHarness(DriverHarness):
    """Path C: a Codex primary bridges a Claude child (`claude -p`) through the same host."""

    def admit(self, provider):
        # Before the services start: the account is also attested for Claude and
        # the project routes its children to Claude.
        fingerprint = super().admit(provider)
        if provider == 'codex':
            super().admit('claude')
            config = self.project / '.codex/orchestration/provider-routing.json'
            config.parent.mkdir(parents=True, exist_ok=True)
            config.write_text(json.dumps({'version': 1, 'providers': {'codex': {'enabled': False},
                                          'claude': {'enabled': True}}, 'codex_primary_may_bridge_to_claude': True}))
            git(self.project, 'add', '.')
            git(self.project, 'commit', '-qm', 'Bridge Claude children')
        return fingerprint

    def open_claude_run(self):
        context, route_path, orchestration, run_handle = self.open_run()
        route = json.loads(Path(route_path).read_text())
        self.assertEqual(('claude', 'bridge'), (route['provider'], route['dispatch']))
        return context, route_path, orchestration, run_handle, route['model']

    def dispatch_claude(self, context, route_path, run_handle):
        with mock.patch.object(self, 'assertEqual', side_effect=lambda *a: unittest.TestCase.assertEqual(
                self, *a[:2], (a[2] if len(a) > 2 else '') + ' driver stopped at %r' % (self.stopped_runs,))):
            return self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle)


class ClaudeChildDriverTests(ClaudeChildHarness):
    def test_the_host_runs_a_claude_child_and_its_rate_limit_reaches_the_account(self):
        context, route_path, orchestration, run_handle, model = self.open_claude_run()
        self.frames('claude', [init_frame(model=model), {'type': 'assistant', 'message': {
            'id': 'msg_1', 'model': model, 'content': [{'type': 'text', 'text': 'Reading.'}]}},
            RATE_LIMIT, result_frame()])
        recorders, original = [], project_driver._RateLimitRecorder.__init__

        def remember(recorder, *args):
            recorders.append(recorder)
            return original(recorder, *args)

        with mock.patch.object(project_driver._RateLimitRecorder, '__init__', remember):
            dispatched = self.dispatch_claude(context, route_path, run_handle)
        report = dispatched['bridge_report']
        self.assertEqual(('result', 'claude', 'enforced'), (report['outcome'], report['provider'], report['read_containment']))
        self.assertEqual({'exit_code', 'result_frame_seen', 'result_subtype', 'error_code'},
                         set(report['client_diagnostics']))
        self.assertEqual((1, False), (report['rate_limit_events'], report['rate_limit_record_failed']))
        self.assertGreaterEqual(report['rate_limit_records_kept'], 1)
        argv = [i for i in self.invocations('claude') if '-p' in i['argv']]
        self.assertEqual(1, len(argv))
        self.assertEqual('Read,Glob,Grep', argv[0]['argv'][argv[0]['argv'].index('--tools') + 1])
        observation = self.write('observation.json', {'run_handle': run_handle, 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        recorded = self.cli('learning-record-host-result', *context, '--route', route_path,
                            '--result', self.write('result.json', dispatched['result']), '--observation', observation)
        self.assertRegex(recorded['host_outcome_digest'], '^[0-9a-f]{64}$')
        self.wait_for(lambda: ('driver', 'retiring', 'released') in self.stopped_runs, seconds=30)
        # The run is finished: the account takes no further rate-limit event for it.
        with self.assertRaises(RateLimitError):
            recorders[0].record_claude_rate_limit_event(
                self.project_id, run_handle=run_handle, rate_limit_info=RATE_LIMIT['rate_limit_info'])

    def test_l6_1_a_tool_the_client_denied_is_reported_in_the_dispatch_reply(self):
        # L6.1: the denial the client reports reaches the reply as fixed fields (count and tool names), no inputs.
        context, route_path, orchestration, run_handle, model = self.open_claude_run()
        frame = result_frame()
        frame['permission_denials'] = [{'tool_name': 'Write', 'tool_input': {'file_path': '/PRIVATE-CANARY'}}]
        self.frames('claude', [init_frame(model=model), frame])
        dispatched = self.dispatch_claude(context, route_path, run_handle)
        report = dispatched['bridge_report']
        self.assertEqual(('claude_tool_not_allowed', 'failed'), (report['outcome'], report['terminal_state']))
        self.assertIn('claude_tool_not_allowed', dispatched['result']['summary'])
        self.assertEqual({'count': 1, 'tools': ['Write']}, report['permission_denials'])
        self.assertNotIn('PRIVATE-CANARY', json.dumps(dispatched))

    def test_l6_2_open_refuses_an_uncommitted_read_path_before_any_admission(self):
        # L6.2: dispatch-preflight refuses an uncommitted read path; open refuses it the same way, admitting nothing.
        task = self.write('l6-task.json', self.task())
        route = self.cli_for(self.project, 'learning-route', '--task', task)
        (self.project / 'draft-l6.txt').write_text('uncommitted\n')
        assigned = self.assignment_for(route, context=['draft-l6.txt'])
        common = ('--task', task, '--assignment', self.write('l6-assignment.json', assigned),
                  '--parent-grant', self.write('l6-grant.json', PARENT_GRANT))
        route_path = self.write('l6-route.json', route)
        orchestration = self.cli_for(self.project, 'learning-open-orchestration')['orchestration_handle']
        started = []
        preflight = self.separate_preview(*common, expected=2)
        with mock.patch.object(cli, '_start_project_host', side_effect=lambda *a, **k: started.append(a)), \
                mock.patch.object(cli, 'check_backend', side_effect=lambda *a, **k: started.append(a)):
            opened = self.cli_for(self.project, 'learning-open-host-run', *common, '--route', route_path,
                                  '--orchestration-handle', orchestration, expected=2)
        self.assertEqual([], started)   # no host start and no backend call before the refusal
        self.assertEqual(preflight['reason'], opened['reason'])
        connection = self.collector_ledger._connection
        for table in ('host_run_bindings', 'active_run_capacity'):
            self.assertEqual(0, connection.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0], table)

    @__import__('test_framework').requirements('A4D-5', why_not_scenario='The in-process CLI open with the shape checks stubbed; the route resolution and the read-path check are the product.')
    def test_l6_2_a_supplied_non_bridge_route_that_resolves_to_bridge_is_refused_before_admission(self):
        from codex_agents.bridge import BridgeRefused
        task = self.write('l6b-task.json', self.task())
        route = self.cli_for(self.project, 'learning-route', '--task', task)
        # A granted read path that is not committed (an ungranted one is refused as not granted instead).
        (self.project / 'draft-l6b.txt').write_text('uncommitted\n')
        assigned = self.assignment_for(route, context=['draft-l6b.txt'])
        assigned['permissions'] = {**assigned['permissions'], 'filesystem': [
            *assigned['permissions']['filesystem'], 'draft-l6b.txt:read']}
        common = ('--task', task, '--assignment', self.write('l6b-assignment.json', assigned),
                  '--parent-grant', self.write('l6b-grant.json', PARENT_GRANT))
        route_path = self.write('l6b-route.json', {**route, 'dispatch': 'native'})
        orchestration = self.cli_for(self.project, 'learning-open-orchestration')['orchestration_handle']
        started, order = [], []
        resolve, read_paths = cli._installed_route, cli._refuse_uncommitted_read_paths

        def resolved(*a, **k):
            order.append('route')
            return resolve(*a, **k)

        def checked(*a, **k):
            order.append('read_paths')
            return read_paths(*a, **k)

        def opened(start):
            # The supplied route is accepted as supplied (shape checks and the changed-route comparison are stubbed);
            # the installed route it is refreshed to is the bridge route.
            with mock.patch.object(cli, '_start_project_host', side_effect=start), \
                    mock.patch.object(cli, 'validate_assignment'), mock.patch.object(cli, '_same_route', return_value=True), \
                    mock.patch.object(cli, '_installed_route', side_effect=resolved), \
                    mock.patch.object(cli, '_refuse_uncommitted_read_paths', side_effect=checked):
                return self.cli_for(self.project, 'learning-open-host-run', *common, '--route', route_path,
                                    '--orchestration-handle', orchestration, expected=2)

        refused = opened(lambda *a, **k: started.append(a))
        self.assertEqual([], started)
        # A4D-5: the specific refusal, made by the check after the route was resolved to a bridge route.
        self.assertEqual(('dispatch refused', 'read_path_not_committed'), (refused.get('error'), refused.get('reason_code')),
                         json.dumps(refused))
        self.assertEqual(['route', 'read_paths'], order)
        connection = self.collector_ledger._connection
        for table in ('host_run_bindings', 'active_run_capacity'):
            self.assertEqual(0, connection.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0], table)
        # The same route over a committed context passes that check and reaches the host start (stopped there).
        git(self.project, 'add', 'draft-l6b.txt')
        git(self.project, 'commit', '-qm', 'Committed context')
        order.clear()

        def stop_at_start(*a, **k):
            started.append(a)
            raise BridgeRefused('test stop at the host start')

        passed = opened(stop_at_start)
        self.assertEqual(['route', 'read_paths'], order)
        self.assertEqual(1, len(started))
        self.assertNotEqual('read_path_not_committed', passed.get('reason_code'), passed)

    def test_a_running_claude_child_reports_live_status_and_stops_on_cancellation(self):
        context, route_path, orchestration, run_handle, model = self.open_claude_run()
        # The child starts and does some work, then goes quiet well inside every bound.
        self.frames('claude', [init_frame(model=model), {'type': 'assistant', 'message': {
            'id': 'msg_1', 'model': model, 'content': [{'type': 'text', 'text': 'Reading.'}]}},
            {'sleep': 30}, result_frame()])
        process = self.separate_dispatch(context, route_path, run_handle)
        target = ('--orchestration-handle', orchestration, '--run-handle', run_handle)
        self.wait_for(lambda: [i for i in self.invocations('claude') if '-p' in i['argv']], seconds=30)
        self.wait_for(lambda: self.cli('learning-run-status', *target)['health'] in {'active', 'quiet'}, seconds=20)
        status = self.cli('learning-run-status', *target)
        self.assertEqual(('attempt', 'running'), (status['kind'], status['cancellation_state']))
        self.assertIsNone(status['stop_reason'])
        started = time.monotonic()
        cancelled = self.cli('learning-cancel-run', *target)
        self.assertEqual(('cancel_requested', True), (cancelled['stop_reason'], cancelled['stop_requested']))
        output, errors = process.communicate(timeout=30)
        self.assertLess(time.monotonic() - started, 20)  # The child never emits another event.
        self.assertEqual(0, process.returncode, (output + errors).decode(errors='replace'))
        self.assertEqual('cancelled', json.loads(output)['bridge_report']['terminal_state'])
        # CAND1-CANCEL-1 (owner decision 670): the slot was freed at once, so the status is the plain released reply.
        code, released = self.released_reply('learning-run-status', *target)
        self.assertEqual((2, False, 'run control refused'), (code, released['ready'], released['error']))

    def test_a_prohibited_tool_stops_the_claude_child_at_once(self):
        context, route_path, orchestration, run_handle, model = self.open_claude_run()
        # The child asks for a tool outside its read-only set and would then keep going.
        self.frames('claude', [init_frame(model=model), {'type': 'assistant', 'message': {
            'id': 'msg_1', 'model': model, 'content': [
                {'type': 'tool_use', 'id': 'toolu_1', 'name': 'Bash', 'input': {'command': 'CANARY-COMMAND'}}]}},
            {'sleep': 30}, result_frame()])
        started = time.monotonic()
        dispatched = self.dispatch_claude(context, route_path, run_handle)
        self.assertLess(time.monotonic() - started, 20)
        report = dispatched['bridge_report']
        self.assertNotEqual('result', report['outcome'])
        self.assertIn('claude_tool_not_allowed', json.dumps(report))
        self.assertNotIn('CANARY', json.dumps(dispatched))

    def test_reasoning_and_tool_content_never_reach_status_or_the_project_store(self):
        context, route_path, orchestration, run_handle, model = self.open_claude_run()
        self.frames('claude', [init_frame(model=model), {'type': 'assistant', 'message': {
            'id': 'msg_1', 'model': model, 'content': [
                {'type': 'thinking', 'thinking': 'CANARY-PRIVATE-REASONING'},
                {'type': 'text', 'text': 'CANARY-PRIVATE-TEXT'},
                {'type': 'tool_use', 'id': 'toolu_1', 'name': 'Read', 'input': {'file_path': 'CANARY-PRIVATE-PATH'}}]}},
            {'type': 'user', 'message': {'role': 'user', 'content': [
                {'type': 'tool_result', 'tool_use_id': 'toolu_1', 'content': 'CANARY-PRIVATE-OUTPUT'}]}},
            {'wait_for': str(self.tools / 'claude-gate')}, result_frame()])
        process = self.separate_dispatch(context, route_path, run_handle)
        gate = self.tools / 'claude-gate'
        self.addCleanup(lambda: gate.parent.is_dir() and not gate.exists() and gate.write_text('go'))
        target = ('--orchestration-handle', orchestration, '--run-handle', run_handle)
        self.wait_for(lambda: [i for i in self.invocations('claude') if '-p' in i['argv']], seconds=30)
        self.wait_for(lambda: self.cli('learning-run-status', *target)['health'] in {'active', 'quiet'}, seconds=20)
        status = self.cli('learning-run-status', *target)
        # Status is counts and states: bounded, and none of what the child thought, said or read.
        self.assertNotIn('CANARY', json.dumps(status))
        self.assertLess(len(json.dumps(status)), 4096)
        gate.write_text('go')  # The child finishes only after its live status was read (PLAN T8 driver slice 4).
        output, errors = process.communicate(timeout=60)
        self.assertEqual(0, process.returncode, (output + errors).decode(errors='replace'))
        dispatched = json.loads(output)
        self.assertNotIn('CANARY', json.dumps(dispatched['bridge_report']))
        observation = self.write('observation.json', {'run_handle': run_handle, 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        recorded = self.cli('learning-record-host-result', *context, '--route', route_path,
                            '--result', self.write('result.json', dispatched['result']), '--observation', observation)
        self.assertNotIn('CANARY', json.dumps(recorded))
        self.wait_for(lambda: ('driver', 'retiring', 'released') in self.stopped_runs, seconds=30)
        # Nothing the services keep on disk holds it either: the stores, their journals, the hints.
        kept = [path for path in self.state.root.rglob('*') if path.is_file() and b'CANARY' in path.read_bytes()]
        self.assertEqual([], kept)

    def test_a_paid_usage_event_stops_the_claude_child_at_once(self):
        context, route_path, orchestration, run_handle, model = self.open_claude_run()
        paid = {**RATE_LIMIT, 'rate_limit_info': {**RATE_LIMIT['rate_limit_info'], 'isUsingOverage': True,
                                                  'overageStatus': 'allowed'}}
        # Mid-message, with partial streaming on: the stop is still immediate.
        self.frames('claude', [init_frame(model=model),
                               {'type': 'stream_event', 'event': {'type': 'message_start', 'message': {
                                   'id': 'msg_1', 'model': model}}},
                               {'type': 'stream_event', 'event': {'type': 'content_block_delta', 'index': 0, 'delta': {
                                   'type': 'text_delta', 'text': 'Working'}}},
                               paid, {'sleep': 30}, result_frame()])
        started = time.monotonic()
        dispatched = self.dispatch_claude(context, route_path, run_handle)
        self.assertLess(time.monotonic() - started, 20)
        argv = [i for i in self.invocations('claude') if '-p' in i['argv']][-1]['argv']
        self.assertIn('--include-partial-messages', argv)
        self.assertEqual(('paid_usage_observed', 'failed'),
                         (dispatched['bridge_report']['outcome'], dispatched['bridge_report']['terminal_state']))
        self.assertGreater(dispatched['bridge_report']['rate_limit_records_kept'], 0)
        # The account kept the restriction, so the next Claude child on this account is refused.
        task = self.write('next-task.json', {**self.task(), 'id': 'task-2'})
        route = self.cli('learning-route', '--task', task)
        assigned = {**self.assignment_for(route), 'assignment_id': 'next-assignment', 'task_id': 'task-2'}
        refused = self.cli('learning-open-host-run', '--task', task, '--assignment', self.write('next.json', assigned),
                           '--parent-grant', context[5], '--route', self.write('next-route.json', route),
                           '--orchestration-handle', orchestration, expected=2)
        self.assertIn('paid', refused['reason_code'])


class ClaudePrimaryClaudeChildTests(ClaudeChildDriverTests):
    """Path D: a Claude primary's Claude child is a separate `claude -p` process run by the same host."""
    primary = 'claude'


class ClaudeOnlyVerificationTests(ClaudeChildHarness):
    """With Codex disabled, a Claude worker's verifier is Claude too, which QA does not accept."""

    def admit(self, provider):
        fingerprint = super().admit(provider)
        if provider == 'codex':
            from tests.test_bridge import FIXTURES_ROOT
            name = 'claude_agents_verification_worker'
            (self.bundle / f'.claude/agents/{name}.md').write_text(
                (FIXTURES_ROOT / f'claude/{name}.md').read_text().replace('\n---\n', '\nmaxTurns: 8\n---\n', 1))
        return fingerprint

    def run_claude(self, context, route_path, orchestration, assignment_id):
        opened = self.cli('learning-open-host-run', *context, '--route', route_path,
                          '--orchestration-handle', orchestration)
        self.frames('claude', [init_frame(model=json.loads(Path(route_path).read_text())['model']), RATE_LIMIT, result_frame(json.dumps(
            {**result(), 'assignment_id': assignment_id}))])
        dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', opened['run_handle'])
        self.assertEqual('result', dispatched['bridge_report']['outcome'])
        observation = self.write(assignment_id + '-observation.json', {
            'run_handle': opened['run_handle'],
            'result_attempts': [{'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        recorded = self.cli('learning-record-host-result', *context, '--route', route_path,
                            '--result', self.write(assignment_id + '-result.json', dispatched['result']),
                            '--observation', observation)
        return recorded['host_outcome_digest']

    def test_a_same_provider_claude_verifier_is_refused_by_qa(self):
        orchestration = self.cli('learning-open-orchestration')['orchestration_handle']
        task = self.write('task.json', self.task())
        route = self.cli('learning-route', '--task', task)
        self.assertEqual(('claude', 'bridge'), (route['provider'], route['dispatch']))
        assigned = self.assignment_for(route)
        context = ('--task', task, '--assignment', self.write('assignment.json', assigned),
                   '--parent-grant', self.write('grant.json', PARENT_GRANT))
        worker = self.run_claude(context, self.write('route.json', route), orchestration, assigned['assignment_id'])
        verify = {**self.task(), 'id': 'verify-1', 'objective': 'Independently verify the research result',
                  'family': 'verification', 'verification_for_family': 'research',
                  'verification_for_provider': 'claude', 'verification_for_outcome': worker,
                  'owned_paths': ['source.txt']}
        verify_path = self.write('verify-task.json', verify)
        verifier_route = self.cli('learning-route', '--task', verify_path)
        self.assertEqual(('claude', 'bridge', 'claude_agents_verification_worker'),
                         (verifier_route['provider'], verifier_route['dispatch'], verifier_route['role']))
        verifier_assigned = self.assignment_for(
            verifier_route, assignment_id='verify-assignment-1', task_id='verify-1', objective=verify['objective'],
            context=[worker], owned_paths=['source.txt'], verification_required=False)
        verifier_context = ('--task', verify_path,
                            '--assignment', self.write('verify-assignment.json', verifier_assigned),
                            '--parent-grant', self.write('grant.json', PARENT_GRANT))
        verifier = self.run_claude(verifier_context, self.write('verify-route.json', verifier_route), orchestration,
                                   'verify-assignment-1')
        from tests.test_bridge import passing_check_report
        with mock.patch.object(cli, 'run_operational_check_suite',
                               side_effect=lambda _root, **_scratch: passing_check_report()):
            refused = self.cli('learning-run-operational-checks', '--host-outcome-digest', worker,
                               '--verifier-host-outcome-digest', verifier, expected=2)
        self.assertEqual('operational QA admission rejected', refused['error'])


class ClaudeRestrictionDeliveryTests(ClaudeChildHarness):
    def test_an_undelivered_paid_event_reaches_the_account_before_the_run_finishes(self):
        context, route_path, orchestration, run_handle, model = self.open_claude_run()
        paid = {**RATE_LIMIT, 'rate_limit_info': {**RATE_LIMIT['rate_limit_info'], 'isUsingOverage': True,
                                                  'overageStatus': 'allowed', 'padding': 'x' * 10_000}}
        self.frames('claude', [init_frame(model=model), paid, {'sleep': 30}, result_frame()])
        original, calls = AccountClient.record_rate_limit_event, []

        def unreachable_once(client, *args, **options):
            calls.append(options['request_id'])
            if len(calls) == 1:
                raise AccountError('account_unavailable')
            return original(client, *args, **options)

        with mock.patch.object(AccountClient, 'record_rate_limit_event', unreachable_once):
            dispatched = self.dispatch_claude(context, route_path, run_handle)
            self.assertEqual('rate_limit_event_invalid', dispatched['bridge_report']['outcome'])
            self.wait_for(lambda: ('driver', 'reporting', 'terminal') in self.stopped_runs, seconds=30)
        self.assertEqual(2, len(calls))
        self.assertEqual(calls[0], calls[1])  # The same request, so the account keeps it once.
        task = self.write('next-task.json', {**self.task(), 'id': 'task-2'})
        route = self.cli('learning-route', '--task', task)
        assigned = {**self.assignment_for(route), 'assignment_id': 'next-assignment', 'task_id': 'task-2'}
        refused = self.cli('learning-open-host-run', '--task', task, '--assignment', self.write('next.json', assigned),
                           '--parent-grant', context[5], '--route', self.write('next-route.json', route),
                           '--orchestration-handle', orchestration, expected=2)
        self.assertIn('paid', refused['reason_code'])

    def held_paid_event(self, limits, *, unreachable_first):
        """A paid event that is not accepted live still reaches the account before the terminal."""
        context, route_path, orchestration, run_handle, model = self.open_claude_run()
        paid = {**RATE_LIMIT, 'rate_limit_info': {**RATE_LIMIT['rate_limit_info'], 'isUsingOverage': True,
                                                  'overageStatus': 'allowed'}}
        self.frames('claude', [init_frame(model=model), paid, {'sleep': 30}, result_frame()])
        original, calls = AccountClient.record_rate_limit_event, []

        def record(client, *args, **options):
            calls.append(options['request_id'])
            if unreachable_first and len(calls) == 1:
                raise AccountError('account_unavailable')
            return original(client, *args, **options)

        with mock.patch.multiple(project_driver, **limits), \
                mock.patch.object(AccountClient, 'record_rate_limit_event', record):
            dispatched = self.dispatch_claude(context, route_path, run_handle)
            self.assertEqual('rate_limit_event_invalid', dispatched['bridge_report']['outcome'])
            self.wait_for(lambda: ('driver', 'reporting', 'terminal') in self.stopped_runs, seconds=30)
        task = self.write('next-task.json', {**self.task(), 'id': 'task-2'})
        route = self.cli('learning-route', '--task', task)
        assigned = {**self.assignment_for(route), 'assignment_id': 'next-assignment', 'task_id': 'task-2'}
        refused = self.cli('learning-open-host-run', '--task', task, '--assignment', self.write('next.json', assigned),
                           '--parent-grant', context[5], '--route', self.write('next-route.json', route),
                           '--orchestration-handle', orchestration, expected=2)
        self.assertIn('paid', refused['reason_code'])
        return calls

    def test_an_event_past_the_run_cap_is_held_and_delivered(self):
        calls = self.held_paid_event({'MAX_RUN_RATE_LIMIT_EVENTS': 0}, unreachable_first=False)
        self.assertEqual(1, len(calls))  # Not sent live; delivered once before the terminal.

    def test_events_past_the_pending_limit_are_folded_and_delivered(self):
        calls = self.held_paid_event({'MAX_PENDING_RATE_LIMITS': 0}, unreachable_first=True)
        self.assertEqual(2, len(calls))
        self.assertTrue(calls[1].endswith('-merged'))

    def test_a_client_changed_after_the_account_observed_it_is_never_launched(self):
        context, route_path, orchestration, run_handle, model = self.open_claude_run()
        self.frames('claude', [init_frame(model=model), result_frame()])
        with mock.patch.object(codex_worker, '_client_digest', return_value='0' * 64):
            refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        self.assertEqual('dispatch_unavailable', refused['reason_code'])
        self.assertFalse([i for i in self.invocations('claude') if '-p' in i['argv']])


class ClaudeSilenceCutoffTests(ClaudeChildHarness):
    liveness = LivenessLimits(5 * SECOND, SECOND, 2 * SECOND, 3 * SECOND)

    def test_the_host_stops_a_claude_child_that_goes_silent_after_init(self):
        context, route_path, orchestration, run_handle, model = self.open_claude_run()
        self.frames('claude', [init_frame(model=model), {'type': 'assistant', 'message': {
            'id': 'msg_1', 'model': model, 'content': [{'type': 'text', 'text': 'Starting.'}]}},
            {'sleep': 30}, result_frame()])
        started = time.monotonic()
        dispatched = self.dispatch_claude(context, route_path, run_handle)
        self.assertLess(time.monotonic() - started, 20)  # Cut off by silence, not by the child's own end.
        self.assertEqual(('work_silence', 'timed_out'),
                         (dispatched['bridge_report']['outcome'], dispatched['bridge_report']['terminal_state']))
        status = self.cli('learning-run-status', '--orchestration-handle', orchestration, '--run-handle', run_handle)
        self.assertEqual('work_silence', status['stop_reason'])


class SilenceCutoffTests(DriverHarness):
    # Trusted startup policy, shortened so the silence cutoff happens within the test.
    liveness = LivenessLimits(5 * SECOND, SECOND, 2 * SECOND, 3 * SECOND)

    def test_the_host_stops_a_silent_child_without_any_request(self):
        context, route_path, orchestration, run_handle = self.open_run()
        self.frames('codex', [{'type': 'thread.started', 'thread_id': 'silent-child'},
                              {'type': 'turn.started'}, {'sleep': 30},
                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        started = time.monotonic()
        process = self.separate_dispatch(context, route_path, run_handle)
        target = ('--orchestration-handle', orchestration, '--run-handle', run_handle)
        self.wait_for(lambda: [i for i in self.invocations('codex') if 'exec' in i['argv']], seconds=30)
        seen = set()
        while process.poll() is None and time.monotonic() - started < 25:
            status = self.cli('learning-run-status', *target)
            seen.add(status['health'])
            time.sleep(.2)
        output, errors = process.communicate(timeout=30)
        self.assertLess(time.monotonic() - started, 20)  # Cut off by silence, not by the child's own end.
        self.assertEqual(0, process.returncode, (output + errors).decode(errors='replace'))
        dispatched = json.loads(output)
        self.assertEqual('timed_out', dispatched['bridge_report']['terminal_state'])
        final = self.cli('learning-run-status', *target)
        self.assertEqual('work_silence', final['stop_reason'])
        self.assertTrue({'quiet', 'stale'} & seen, seen)


ManyRunsTests.worker_once = HostVerificationTests.worker
ManyRunsTests.verifier = HostVerificationTests.verifier
ManyRunsTests.verified = HostVerificationTests.verified


class StoredContextRestartTests(DriverHarness):
    """Slice D1 (RS-D D5, RS-D-2): a run's record context is in the project store, so a successor service of the
    same runtime finishes what the stopped one began: its record, its verifier, QA and routing evidence."""

    def setUp(self):
        self._host_stop = threading.Event()
        original = DriverHarness.start_project_host

        def first(harness, project, stop=None):
            return original(harness, project, stop or self._host_stop)

        with mock.patch.object(DriverHarness, 'start_project_host', first):
            super().setUp()

    def stop_host(self):
        host = [t for t in self.threads if t.name.startswith('test-project-host-')][0]
        self._host_stop.set()
        host.join(20)
        self.assertFalse(host.is_alive())
        self.threads.remove(host)
        self._host_stop = threading.Event()

    def restart_host(self):
        """Stop the running project host and start a fresh one for the same project: nothing in memory is kept."""
        self.stop_host()
        self.start_project_host(self.project, self._host_stop)

    def stored_context(self, run_handle):
        """The run's stored context row, read from the project store without the service."""
        for path in self.state.root.rglob('history.sqlite3'):
            connection = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)
            try:
                row = connection.execute('SELECT state,host_class FROM project_result_contexts WHERE run_handle=?',
                                         (run_handle,)).fetchone()
                if row is not None:
                    return tuple(row)
            except sqlite3.Error:
                pass
            finally:
                connection.close()
        return None

    @__import__('test_framework').requirements('B2-OUTCOME', 'A4D-5', why_not_scenario='Real CLI and service boundaries check stored-result recheck refusals, immediate recording or orchestration counts after recovery (B2, decision 119 A).')
    def test_D1_a_result_on_disk_before_its_record_is_recorded_by_the_next_service_from_the_stored_context(self):
        from codex_agents import result_persistence, service_record
        context, route_path, orchestration, run_handle = self.open_run()
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        # A4D-5 (the D1 crash window): the service stops after the result body is committed and before its outcome
        # is recorded. Its own recording (B2: at publish time, and the backstop pass) never runs before the stop.
        with mock.patch.object(result_persistence.ResultPersistenceLane, '_record_published', lambda *a, **k: None), \
                mock.patch.object(service_record, 'record_pass', lambda *a, **k: {}):
            dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle)
            self.assertEqual('result', dispatched['bridge_report']['outcome'])
            # The child's result body is on disk and committed; nothing has recorded it. The service stops here.
            self.assertEqual(('committed', self.primary + '-host-v1'), self.stored_context(run_handle))
            self.assertEqual(0, self.recorder_rows())
            self.stop_host()
        self.start_project_host(self.project, self._host_stop)
        # A4D-5 (review F3): the restarted service records the committed result by itself, before any explicit
        # record request could, within a bounded time; the recorder is the service, never the primary.
        host, deadline = self.primary + '-host-v1', time.monotonic() + 30
        while ((self.stored_context(run_handle), self.recorder_rows()) != (('recorded', host), 1)
               and time.monotonic() < deadline):
            time.sleep(0.1)
        self.assertEqual((('recorded', host), 1), (self.stored_context(run_handle), self.recorder_rows()))
        self.assertEqual(['service'], self.recorded_by())
        observation = self.write('observation.json', {'run_handle': run_handle, 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        recorded = self.cli('learning-record-host-result', *context, '--route', route_path,
                            '--result', self.write('result.json', dispatched['result']), '--observation', observation)
        self.assertRegex(recorded['host_outcome_digest'], '^[0-9a-f]{64}$')
        self.assertEqual(('recorded', self.primary + '-host-v1'), self.stored_context(run_handle))
        # Recording again after one more restart is the same admission, never a second one.
        self.restart_host()
        again = self.cli('learning-record-host-result', *context, '--route', route_path,
                         '--result', self.write('result.json', dispatched['result']), '--observation', observation)
        self.assertEqual(recorded['host_outcome_digest'], again['host_outcome_digest'])
        self.assertEqual(1, len(self.executions()))
        self.assertEqual(1, self.recorder_rows())  # exactly one recovered outcome
        self.assertEqual(['service'], self.recorded_by())  # still the restarted service's own recording

    def recorded_by(self):
        """Who recorded each outcome the project store holds (read without the service)."""
        found = []
        for path in self.state.root.rglob('history.sqlite3'):
            connection = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)
            try:
                found += [row[0] for row in connection.execute(
                    'SELECT recorded_by FROM project_result_recorders ORDER BY record_id')]
            except sqlite3.Error:
                pass
            finally:
                connection.close()
        return found

    def recorder_rows(self):
        """How many outcomes the project store holds a recorder for (read without the service)."""
        count = 0
        for path in self.state.root.rglob('history.sqlite3'):
            connection = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)
            try:
                count += connection.execute('SELECT COUNT(*) FROM project_result_recorders').fetchone()[0]
            except sqlite3.Error:
                pass
            finally:
                connection.close()
        return count

    def test_A1_after_restarts_a_verifier_qa_and_routing_evidence_still_find_the_recorded_originals(self):
        orchestration = self.cli('learning-open-orchestration')['orchestration_handle']
        base = self.task()
        with mock.patch.object(self, 'task', return_value={**base, 'context_breadth': 'unknown'}):
            worker = self.recorded_worker(orchestration, base['id'])  # reconnaissance of the task below
        self.restart_host()
        verifier = self.bound_verifier(orchestration, 'verify-after-restart', worker)
        self.restart_host()
        checks = self.checks(worker, verifier)
        self.assertTrue(checks['checks_passed'])
        self.restart_host()
        self.assertTrue(self.record_qa(worker, verifier, checks['check_receipt'])['ready'])
        self.restart_host()
        hard = {**base, 'operation': 'end_to_end', 'complexity': 'extreme', 'ambiguity': 'high',
                'context_breadth': 'cross_system', 'routing_evidence_refs': ['outcome:' + worker['digest']]}
        routed = self.cli('learning-route', '--task', self.write('hard-task.json', hard))
        self.assertIn('hard_end_to_end_evidence', json.dumps(routed))
        self.assertEqual(2, len(self.executions()))

    def test_D1_a_host_holding_recorded_workers_stops_at_the_ordinary_idle_time(self):
        """The 12-hour retaining idle rule is gone: nothing a recorded worker needs is in the service's memory."""
        from codex_agents import project_service
        from codex_agents.client_runtime import runtime_hint_path
        self.stop_host()
        reports = []
        stopped = self._host_stop.is_set
        thread = threading.Thread(daemon=True, name='test-project-host-idle', target=lambda: reports.append(
            project_service.serve_project(self.state.root, self.project, stopped=lambda: self.stop.is_set() or stopped(),
                                          bundle_root=self.bundle, idle_stop_ns=8 * SECOND)))
        self.threads.append(thread)
        thread.start()
        self.wait_for(lambda: runtime_hint_path(self.paths, self.project).exists())
        orchestration = self.cli('learning-open-orchestration')['orchestration_handle']
        self.recorded_worker(orchestration, 'task-idle')
        thread.join(90)
        self.assertFalse(thread.is_alive(), 'a host holding a recorded worker did not stop when idle')
        self.assertEqual([{'ready': True, 'stopped': True}], reports)


for _name in ('recorded_worker', 'bound_verifier', 'checks', 'record_qa'):
    setattr(StoredContextRestartTests, _name, getattr(HostVerificationTests, _name))


class HostRedactionBindingTests(DriverHarness):
    """A4D-5 (R0886-P1 with the real host): the host digests the child's result with the home folder shown as `~`,
    so the review runner's own redaction of the reply changes no digested body; a body that differs from the
    digested one is refused by the real host's record step (the review stops, it never passes)."""

    @__import__('test_framework').requirements('A4D-5', why_not_scenario='Real CLI, project host and record step; only the provider client is a fake.')
    def test_the_host_digests_the_redacted_body_and_refuses_a_changed_one(self):
        home = str(host_paths.account_home())
        context, route_path, orchestration, run_handle = self.open_run()
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        body = null_filled(result())
        body['summary'] = 'read ' + home + '/notes/a.md:3'
        (self.tools / 'codex-last-message.json').write_text(json.dumps(body))
        dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle)
        self.assertEqual('result', dispatched['bridge_report']['outcome'])
        self.assertEqual('read ~/notes/a.md:3', dispatched['result']['summary'])
        self.assertNotIn(home + '/', json.dumps(dispatched))
        # The runner saves the reply through the same redaction: the body it records is the digested one.
        saved = host_paths.redact_home(dispatched)['result']
        self.assertEqual(dispatched['result'], saved)
        observation = self.write('observation.json', {'run_handle': run_handle, 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        changed = {**saved, 'summary': 'read /elsewhere/notes/a.md:3'}
        refused = self.cli('learning-record-host-result', *context, '--route', route_path,
                           '--result', self.write('changed.json', changed), '--observation', observation, expected=2)
        self.assertEqual('recheck_result_mismatch', refused['reason_code'])
        recorded = self.cli('learning-record-host-result', *context, '--route', route_path,
                            '--result', self.write('saved.json', saved), '--observation', observation)
        self.assertRegex(recorded['host_outcome_digest'], '^[0-9a-f]{64}$')


class SharedPoolTests(DriverHarness):
    """0.3.3 requirement C8 end to end: three projects share the machine's pool of six."""

    def admit(self, provider):
        fingerprint = super().admit(provider)
        self.others = []
        for name in ('second', 'third'):
            root = Path(self.temporary.name) / name
            root.mkdir()
            (root / 'source.txt').write_text(name + ' marker\n')
            git(root, 'init', '-q')
            git(root, 'config', 'user.email', 'tests@example.invalid')
            git(root, 'config', 'user.name', 'Bridge Tests')
            git(root, 'add', '.')
            git(root, 'commit', '-qm', name)
            project = self.ledger.register_project(root, now_ms=1)
            identity = self.ledger.observe_provider(project, provider, project_root=self.tools, environ=CLEAN)[0]
            attest_provider(self.ledger, project, self.owner_key, provider, identity['account_fingerprint'])
            self.others.append(root)
        return fingerprint

    def test_C8_six_children_across_projects_run_at_once_and_a_seventh_is_claim_busy(self):
        second, third = self.others
        self.start_project_host(second)
        self.start_project_host(third)
        runs = [(self.project, self.open_run(self.project)) for _ in range(3)]
        runs += [(second, self.open_run(second)) for _ in range(3)]
        seventh = self.open_run(third)
        self.frames('codex', [{'type': 'thread.started', 'thread_id': 'one-of-six'}, {'sleep': 600},
                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        processes = [self.separate_dispatch(run[0], run[1], run[3], project) for project, run in runs]
        launched = lambda: [i for i in self.invocations('codex') if 'exec' in i['argv']]  # noqa: E731
        self.wait_for_launches(6, processes, 120)
        for child in launched():
            os.killpg(child['pgid'], 0)  # All six are alive together.
        refused = self.cli_for(third, 'dispatch', *seventh[0], '--route', seventh[1], '--run-handle', seventh[3],
                               expected=2)
        self.assertEqual('claim_busy', refused['reason_code'], refused)
        self.assertEqual(6, len(launched()))
        for (project, run), process in zip(runs, processes):
            self.cli_for(project, 'learning-cancel-run', '--orchestration-handle', run[2], '--run-handle', run[3])
            output, errors = process.communicate(timeout=60)
            self.assertEqual(0, process.returncode, (output + errors).decode(errors='replace'))


class TwoProjectTests(DriverHarness):
    def admit(self, provider):
        # A second registered, admitted project with its own host, sharing the account.
        self.second = Path(self.temporary.name) / 'second'
        self.second.mkdir()
        (self.second / 'source.txt').write_text('second marker\n')
        git(self.second, 'init', '-q')
        git(self.second, 'config', 'user.email', 'tests@example.invalid')
        git(self.second, 'config', 'user.name', 'Bridge Tests')
        git(self.second, 'add', '.')
        git(self.second, 'commit', '-qm', 'second')
        fingerprint = super().admit(provider)
        second = self.ledger.register_project(self.second, now_ms=1)
        identity = self.ledger.observe_provider(second, provider, project_root=self.tools, environ=CLEAN)[0]
        attest_provider(self.ledger, second, self.owner_key, provider, identity['account_fingerprint'])
        return fingerprint

    def test_two_projects_run_children_at_once_and_cancelling_one_leaves_the_other(self):
        self.start_project_host(self.second)
        first = self.open_run(self.project)
        second = self.open_run(self.second)
        self.frames('codex', [{'type': 'thread.started', 'thread_id': 'overlapping-child'}, {'sleep': 30},
                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        processes = [self.separate_dispatch(first[0], first[1], first[3], self.project),
                     self.separate_dispatch(second[0], second[1], second[3], self.second)]
        self.wait_for_launches(2, processes, 40)
        targets = [('--orchestration-handle', run[2], '--run-handle', run[3]) for run in (first, second)]
        for project, target in zip((self.project, self.second), targets):
            status = self.cli_for(project, 'learning-run-status', *target)
            self.assertEqual('running', status['cancellation_state'])
        # Neither project can see the other's run.
        foreign = self.cli_for(self.second, 'learning-run-status', *targets[0], expected=2)
        self.assertIn(foreign['reason_code'], {'control_not_authorized', 'control_attempt_not_found', 'control_wrong_scope'})

        cancelled = self.cli_for(self.project, 'learning-cancel-run', *targets[0])
        self.assertEqual('cancel_requested', cancelled['stop_reason'])
        output, errors = processes[0].communicate(timeout=30)
        self.assertEqual(0, processes[0].returncode, (output + errors).decode(errors='replace'))
        self.assertEqual('cancelled', json.loads(output)['bridge_report']['terminal_state'])
        # The other project's child is still running, untouched.
        self.assertIsNone(processes[1].poll())
        other = self.cli_for(self.second, 'learning-run-status', *targets[1])
        self.assertEqual(('running', None), (other['cancellation_state'], other['stop_reason']))
        self.cli_for(self.second, 'learning-cancel-run', *targets[1])
        output, errors = processes[1].communicate(timeout=30)
        self.assertEqual(0, processes[1].returncode, (output + errors).decode(errors='replace'))

    def test_one_projects_service_stopping_leaves_the_others_child_answering_and_finishing(self):
        stop_second = threading.Event()
        self.start_project_host(self.second, stop_second)
        second_host = self.threads[-1]
        first = self.open_run(self.project)
        second = self.open_run(self.second)
        self.frames('codex', [{'type': 'thread.started', 'thread_id': 'stalled-child'}, {'sleep': test_bound(8)},
                              {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        processes = [self.separate_dispatch(first[0], first[1], first[3], self.project),
                     self.separate_dispatch(second[0], second[1], second[3], self.second)]
        self.wait_for_launches(2, processes, 40)
        targets = [('--orchestration-handle', run[2], '--run-handle', run[3]) for run in (first, second)]

        def timed_status(project, target, expected=0):
            started = time.monotonic()
            report = self.cli_for(project, 'learning-run-status', *target, expected=expected)
            # Control requests answer promptly while both children stall.
            self.assertLess(time.monotonic() - started, 2.0)
            return report

        for project, target in zip((self.project, self.second), targets):
            self.assertEqual('running', timed_status(project, target)['cancellation_state'])
        # The second project's service stops while its child runs.
        stop_second.set()
        second_host.join(30)
        self.assertFalse(second_host.is_alive())
        processes[1].communicate(timeout=30)
        self.assertFalse(timed_status(self.second, targets[1], expected=2)['ready'])
        # The first project's child is untouched: it still answers, and finishes with its result.
        self.assertEqual(('running', None), tuple(timed_status(self.project, targets[0])[name]
                                                  for name in ('cancellation_state', 'stop_reason')))
        output, errors = processes[0].communicate(timeout=60)
        self.assertEqual(0, processes[0].returncode, (output + errors).decode(errors='replace'))
        dispatched = json.loads(output)
        self.assertEqual('result', dispatched['bridge_report']['outcome'])
        observation = self.write('first-observation.json', {'run_handle': first[3], 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        recorded = self.cli('learning-record-host-result', *first[0], '--route', first[1],
                            '--result', self.write('first-result.json', dispatched['result']),
                            '--observation', observation)
        self.assertRegex(recorded['host_outcome_digest'], '^[0-9a-f]{64}$')


if __name__ == '__main__':
    unittest.main()
