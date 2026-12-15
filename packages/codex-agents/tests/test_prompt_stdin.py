"""Owner 927: exercise adapter launches through the real stdin pump, with fake providers."""
import json
import inspect
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements
from codex_agents import bridge
from tests import golive_native_paths
from tests.learning_support import assignment
from tests.test_container_runtime import RuntimeCase


class PromptStdinTests(unittest.TestCase):
    __why_not_scenario__ = "Real stdin pipes with fake providers and mocked custody; no owner services or provider calls."

    def setUp(self):
        # D1761: a Codex launch reads the account's home for its personal-instructions check; a CI runner has no ~/.codex.
        golive_native_paths.account_home(self)

    def launch(self, provider, *, prompt=None, writer=None, child=None, deadline=3, deliver_stdin=True,
               worker_result_path=None):
        marker = "OWNER_927_UNIQUE_STDIN_MARKER_8ca57 --settings=owner-input"
        assigned = assignment()
        assigned['objective'] = marker
        child_prompt = bridge.child_prompt
        expected = prompt if prompt is not None else child_prompt(assigned, worker_result_path=worker_result_path)
        frames, processes, argv = [], [], []

        def popen(arguments, **kwargs):
            argv.extend(arguments)
            process = subprocess.Popen([sys.executable, '-I', '-B', '-c', child or
                "import json,sys; print(json.dumps({'stdin':sys.stdin.read()}), flush=True)"], **kwargs)
            processes.append(process)
            return process

        tree = SimpleNamespace(identify=lambda _: True, root_birth='fake',
            root_exited=lambda: processes[0].poll() is not None, terminate=lambda *, owned_process=None: None)
        self.assertIn('owned_process', inspect.signature(tree.terminate).parameters,
                      'the custody fake must accept the production terminate keyword')
        run_child = bridge.run_child
        outcomes = []

        def run(arguments, **kwargs):
            kwargs['on_frame'] = frames.append
            if not deliver_stdin:
                # Pre-927 transport: the child had DEVNULL stdin. Compare classifications
                # against that transport without changing either adapter's result handling.
                kwargs.pop('stdin_data')
            outcome = run_child(arguments, **kwargs, popen=popen)
            outcomes.append(outcome)
            return outcome

        with tempfile.TemporaryDirectory() as directory, mock.patch.object(bridge, 'tracking_available', return_value=True), \
                mock.patch.object(bridge, 'ProcessTree', return_value=tree), \
                mock.patch.object(bridge, 'process_table', return_value={}), \
                mock.patch.object(bridge, '_track'), \
                mock.patch.object(bridge, '_WatchdogOwner') as watchdog, \
                mock.patch.object(bridge, 'run_child', side_effect=run), \
                mock.patch.object(bridge, 'child_prompt',
                    **({'return_value': expected} if prompt is not None else {'wraps': child_prompt})):
            watchdog.return_value.reap.return_value = True
            root = Path(directory)
            options = dict(ledger=object(), project_id='probe', route={'model': 'fixture', 'effort': 'high'},
                assignment=assigned, role_prompt='verified package role', export=root, control=root,
                environ={}, deadline_seconds=deadline, executable='/fake/provider',
                worker_result_path=worker_result_path,
                schema=(ORCHESTRATION_ROOT / 'schemas/result.schema.json').read_bytes())
            if provider == 'claude':
                options.update(run_handle='probe', max_turns=1)
            with mock.patch.object(bridge.os, 'write', side_effect=writer or os.write):
                _, self.last_report = getattr(bridge, 'run_' + provider)(**options)
        self.assertTrue(all(process.returncode is not None for process in processes))
        return expected, argv, frames, outcomes

    @requirements('PROMPT-STDIN-927')
    def test_codex_task_absent_from_argv_present_on_closed_stdin(self):
        expected, argv, frames, outcomes = self.launch('codex')
        self.assertNotIn('OWNER_927_UNIQUE_STDIN_MARKER_8ca57', ' '.join(argv))
        self.assertEqual(argv[-1], '-')
        self.assertEqual(frames, [{'stdin': expected}])
        self.assertEqual(outcomes, [{'returncode': 0, 'abort': None}])

    @requirements('PROMPT-STDIN-927')
    def test_claude_task_absent_from_argv_present_on_closed_stdin(self):
        expected, argv, frames, outcomes = self.launch('claude')
        self.assertNotIn('OWNER_927_UNIQUE_STDIN_MARKER_8ca57', ' '.join(argv))
        self.assertEqual(argv[argv.index('--input-format') + 1], 'stream-json')
        self.assertEqual(argv[argv.index('--output-format') + 1], 'stream-json')
        self.assertEqual(json.loads(frames[0]['stdin']),
            {'type': 'user', 'message': {'role': 'user', 'content': expected}})
        self.assertEqual(outcomes, [{'returncode': 0, 'abort': None}])

    @requirements('PROMPT-STDIN-927')
    def test_verifier_worker_result_path_reaches_both_providers_on_stdin(self):
        path = bridge.VERIFIER_WORKER_RESULT_PATH
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                expected, argv, frames, outcomes = self.launch(provider, worker_result_path=path)
                self.assertIn(path, expected)
                prompt = frames[0]['stdin']
                if provider == 'claude':
                    prompt = json.loads(prompt)['message']['content']
                self.assertEqual(expected, prompt)
                self.assertNotIn(path, ' '.join(argv))
                self.assertEqual(outcomes, [{'returncode': 0, 'abort': None}])

    @requirements('PROMPT-STDIN-927')
    def test_partial_writes_and_eagain_preserve_utf8_while_draining_output(self):
        write = os.write
        calls = []

        def partial(fd, raw):
            calls.append(len(raw))
            if len(calls) % 3 == 1:
                raise BlockingIOError(11, 'try again')
            return write(fd, raw[:1024])

        prompt = '\u00e9' * 50_000
        child = "import json,sys; print(json.dumps({'started': 'x'*100_000}),flush=True); print(json.dumps({'stdin':sys.stdin.read()}),flush=True)"
        expected, _, frames, outcomes = self.launch('codex', prompt=prompt, writer=partial, child=child)
        self.assertEqual(frames, [{'started': 'x' * 100_000}, {'stdin': expected}])
        self.assertGreater(len(calls), 3)
        self.assertIsNone(outcomes[0]['abort'])

    @requirements('PROMPT-STDIN-927')
    def test_child_that_never_reads_stdin_is_stopped_at_deadline(self):
        _, _, _, outcomes = self.launch('codex', prompt='x' * 100_000,
            child='import time; time.sleep(30)', deadline=0.1)
        self.assertEqual(outcomes[0]['abort'], 'timed_out')

    @requirements('PROMPT-STDIN-927')
    def test_early_exit_preserves_status_frames_and_adapter_outcome(self):
        for provider in ('codex', 'claude'):
            for read in ('', 'sys.stdin.buffer.read(1); '):
                with self.subTest(provider=provider, read=bool(read)):
                    child = ("import sys; " + read +
                        "print('{\"exiting\":true}',flush=True); sys.exit(23)")
                    options = dict(prompt='x' * 500_000, child=child)
                    _, _, old_frames, old_outcomes = self.launch(provider, **options, deliver_stdin=False)
                    old_report = self.last_report['outcome']
                    _, _, frames, outcomes = self.launch(provider, **options)
                    self.assertEqual(old_outcomes, [{'returncode': 23, 'abort': None}])
                    self.assertEqual(outcomes, old_outcomes)
                    self.assertEqual(frames, old_frames)
                    self.assertEqual(self.last_report['outcome'], old_report)
                    self.assertEqual(old_report, 'child_reported_error' if provider == 'codex' else 'missing_result')

    @requirements('PROMPT-STDIN-927')
    def test_successful_exit_with_closed_stdin_preserves_status_and_frames(self):
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                child = "import os; os.close(0); print('{\"completed\":true}',flush=True)"
                options = dict(prompt='x' * 500_000, child=child)
                _, _, old_frames, old_outcomes = self.launch(provider, **options, deliver_stdin=False)
                old_report = self.last_report['outcome']
                _, _, frames, outcomes = self.launch(provider, **options)
                self.assertEqual(old_outcomes, [{'returncode': 0, 'abort': None}])
                self.assertEqual(outcomes, old_outcomes)
                self.assertEqual(frames, old_frames)
                self.assertEqual(self.last_report['outcome'], old_report)

    @requirements('PROMPT-STDIN-927')
    def test_stdout_eof_before_input_delivery_preserves_child_exit(self):
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                _, _, _, outcomes = self.launch(provider, prompt='x' * 500_000,
                    child='import os,time,sys; os.close(1); time.sleep(0.05); sys.exit(23)')
                self.assertEqual(outcomes, [{'returncode': 23, 'abort': None}])

    @requirements('PROMPT-STDIN-927')
    def test_failure_to_spawn_remains_launch_failed(self):
        with mock.patch.object(bridge, 'tracking_available', return_value=True), \
                mock.patch.object(bridge, '_WatchdogOwner') as watchdog:
            watchdog.return_value.reap.return_value = True
            outcome = bridge.run_child(['/fake/provider', '-'], environment={}, cwd=Path('/tmp'),
                deadline_seconds=1, on_frame=lambda _: None, stdin_data=b'task',
                popen=mock.Mock(side_effect=FileNotFoundError('no client')))
        self.assertEqual(outcome, {'returncode': None, 'abort': 'launch_failed'})

    @requirements('PROMPT-STDIN-927')
    def test_stdin_size_bound_refuses_before_spawn(self):
        with mock.patch.object(bridge, 'tracking_available', return_value=True), \
                mock.patch.object(bridge, '_OWNED_POPEN') as popen:
            outcome = bridge.run_child(['/fake/provider', '-'], environment={}, cwd=Path('/tmp'),
                deadline_seconds=1, on_frame=lambda _: None, stdin_data=b'x' * (1_048_576 + 1), popen=popen)
        self.assertEqual(outcome, {'returncode': None, 'abort': 'launch_failed'})
        popen.assert_not_called()

    @requirements('PROMPT-STDIN-927')
    def test_other_adapter_task_commands_do_not_contain_task_text(self):
        from codex_agents.adapters import installed_adapters
        marker = 'OWNER_927_OTHER_LAUNCH_TASK'
        # Fixture (D1679, 109-B): the Codex adapter names its container login home explicitly (S20/S47E-R2 refuse an
        # unnamed one); a private empty folder is that home. The assertions are unchanged.
        home = Path(tempfile.mkdtemp(prefix='p927-codex-home-'))
        os.chmod(home, 0o700)
        for provider, adapter in installed_adapters().items():
            extra = {'container_home': home} if adapter.provider_id == 'codex' else {}
            with self.subTest(provider=provider):
                self.assertNotIn(marker, ' '.join(adapter.container_command({'prompt': marker}, **extra)))
                raw = adapter.container_stdin({'prompt': marker})
                if adapter.provider_id == 'claude':
                    self.assertEqual(json.loads(raw)['message']['content'], marker)
                else:
                    self.assertEqual(raw, marker.encode())

    @requirements('PROMPT-STDIN-927')
    def test_gated_claude_task_is_on_stdin_at_spawn(self):
        from codex_agents.adapters.claude import ClaudeAdapter
        from codex_agents import hook_config
        marker = 'OWNER_927_GATED_TASK'
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(ClaudeAdapter, '_gate_settings_sources', return_value='fixture'), \
                mock.patch.object(hook_config, 'read_gate_settings', return_value=b'{}'):
            launch = ClaudeAdapter().gated_launch(marker, settings='/trusted/settings.json',
                cwd=str(Path(directory).resolve()), environ={})

            def spawn(argv, **kwargs):
                self.assertNotIn(marker, ' '.join(argv))
                self.assertEqual(json.loads(kwargs['stdin'].read())['message']['content'], marker)
                return 'fake-child'

            self.assertEqual(launch.spawn(spawn), 'fake-child')
            launch._prompt = 'changed after checking'
            never = mock.Mock()
            with self.assertRaises(ValueError):
                launch.spawn(never)
            never.assert_not_called()

    @requirements('PROMPT-STDIN-927')
    def test_guarded_podman_input_uses_an_inherited_file_and_closes_it(self):
        from codex_agents import container_runtime as cr
        marker = b'OWNER_927_GUARDED_TASK'
        inputs = []

        def popen(argv, **kwargs):
            self.assertNotIn(marker.decode(), ' '.join(argv))
            inputs.append(kwargs['stdin'])
            self.assertEqual(inputs[-1].read(), marker)
            return SimpleNamespace(returncode=0)

        with mock.patch.object(cr.subprocess, 'Popen', side_effect=popen), \
                mock.patch.object(cr, '_await_status', return_value=0), \
                mock.patch.object(cr, '_end_group'):
            with self.assertRaises(ValueError):
                cr.run_guarded(['fake-podman', 'exec', '-i', 'container'], 1,
                    stdin_data=b'x' * (bridge.MAX_STDIN_BYTES + 1))
            self.assertEqual(inputs, [])
            result = cr.run_guarded(['fake-podman', 'exec', '-i', 'container'], 1, stdin_data=marker)
        self.assertEqual(result.returncode, 0)
        self.assertTrue(inputs[0].closed)

    @requirements('PROMPT-STDIN-927')
    def test_probe_uses_adapter_arguments_real_schema_and_temporary_state(self):
        import probe_prompt_stdin as probe
        from codex_agents.adapters import installed_adapters
        for provider in ('codex', 'claude'):
            adapter = next(value for value in installed_adapters().values() if value.provider_id == provider)
            with self.subTest(provider=provider), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                with mock.patch.object(type(adapter), 'bridge_launch', wraps=adapter.bridge_launch) as build:
                    argv, raw, export, control = probe.build_launch(provider, '/trusted/client', root, 'fixture')
                build.assert_called_once()
                self.assertNotIn(probe.MARKER, ' '.join(argv))
                self.assertIn(probe.MARKER.encode(), raw)
                self.assertIn(b'Reply with the word PROBE-OK', raw)
                self.assertEqual(export, root / 'export')
                self.assertEqual(control, root / 'control')
                _, strict = bridge.codex_schemas((ORCHESTRATION_ROOT / 'schemas/result.schema.json').read_bytes())
                if provider == 'codex':
                    self.assertEqual((control / 'result.schema.json').read_bytes(), strict)
                else:
                    self.assertEqual(argv[argv.index('--json-schema') + 1].encode(), strict)

    @requirements('PROMPT-STDIN-927')
    def test_prompt_bound_applies_to_utf8_and_encoded_claude_message(self):
        for prompt, stream_json in (('\u00e9' * (bridge.MAX_STDIN_BYTES // 2 + 1), False),
                                     ('x' * bridge.MAX_STDIN_BYTES, True), ('\ud800', False)):
            with self.subTest(stream_json=stream_json), self.assertRaises(bridge.BridgeRefused):
                bridge.prompt_stdin(prompt, stream_json=stream_json)
        self.assertEqual(len(bridge.prompt_stdin('x' * bridge.MAX_STDIN_BYTES)), bridge.MAX_STDIN_BYTES)


class ContainerPromptStdinTests(RuntimeCase):
    __why_not_scenario__ = "Fake podman proves input delivery before the existing gate; no real containers or services."

    @requirements('PROMPT-STDIN-927')
    def test_container_input_bound_refuses_before_create_then_accepts_a_new_task(self):
        self.assert_refused(self.launch(self.spec(stdin_data=b'x' * (bridge.MAX_STDIN_BYTES + 1))),
                            'invalid_spec')
        self.assertFalse(self.podman.calls)
        self.assertTrue(self.launch(self.spec(stdin_data=b'next task')).ok)

    @requirements('PROMPT-STDIN-927')
    def test_input_is_written_before_the_container_gate_opens(self):
        from codex_agents import container_runtime as cr
        marker = b'OWNER_927_CONTAINER_TASK'
        writes = []

        def write_input(argv, timeout, raw):
            self.assertFalse(any(call[-2:] == ('touch', cr.GATE_FILE) for call in self.podman.calls))
            self.assertNotIn(marker.decode(), ' '.join(argv))
            writes.append(raw)
            return cr.PodmanResult(0, '', '')

        self.podman.write_input = write_input
        result = self.launch(self.spec(command=('codex', 'exec', '-'), stdin_data=marker))
        self.assertTrue(result.ok, result)
        self.assertEqual(writes, [marker])
        self.assertNotIn(marker.decode(), ' '.join(self.podman.commands('create')[0]))

    @requirements('PROMPT-STDIN-927')
    def test_failed_container_input_never_opens_gate_and_cleans_up(self):
        from codex_agents import container_runtime as cr
        self.podman.write_input = lambda *args: cr.PodmanResult(1, '', 'failed')
        result = self.launch(self.spec(stdin_data=b'owner task'))
        self.assert_refused(result, 'start_check_failed')
        self.assertTrue(result.cleanup.gone)
        self.assertFalse(any(call[-2:] == ('touch', cr.GATE_FILE) for call in self.podman.calls))
