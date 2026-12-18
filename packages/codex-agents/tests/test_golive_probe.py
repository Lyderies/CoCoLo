"""U19: primary-only live-probe decisions, exercised without podman or sockets."""
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location('u19_probe', ROOT / 'scripts/probe_s26_container.py')
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)

# Derive every negative case from the production contract. The Stage D producer
# recorder independently guards omissions; the document parser pins the row census.
CASES = {step: (probe.STEP_REQUIREMENTS[step], facts) for step, facts in probe.STEP_FACTS.items()}


def journalled_launcher(stack, launcher, registry):
    """Keep the injected engine, but give probe.intent a real per-provider journal record."""
    def create(runtime, journal, config):
        def record(**fields):
            token = 'lnc_' + probe.secrets.token_hex(16)
            project = journal.directory.parent.name
            identity = probe.cr.ContainerIdentity(config.name_prefix + token[4:], token, project)
            journal.intent(token, project_id=project, container_name=identity.name, labels=identity.labels, **fields)
            registry._entry.return_value.container.token = token
            return token

        launcher.intent.side_effect = record
        return launcher

    stack.enter_context(mock.patch.object(probe.container_launch, 'ContainerLauncher', side_effect=create))


class FakeEngine:
    def __init__(self):
        self.evidence = {step: {fact: True for fact in facts} for step, (_, facts) in CASES.items()}
        self.calls = []

    def collect(self, step):
        self.calls.append(step)
        return copy.deepcopy(self.evidence[step])


@requirements('GL-LIVE-1', why_not_scenario='Injected engine evidence; no real engine, sockets or sign-in.')
class ProbeTests(unittest.TestCase):
    def api(self):
        self.assertTrue(callable(getattr(probe, 'report_steps', None)), 'U19 requires separately reported probe steps')
        return probe.report_steps

    def test_step_list_equals_requirement_document(self):
        self.api()
        document = (ROOT / 'docs/requirements/s26/GO-LIVE-REQUIREMENTS.md').read_text()
        names = set(re.findall(r'`probe: ([a-z0-9-]+)`', document))
        contract = (ROOT / 'docs/requirements/s26/U19-PROBE.md').read_text()
        self.assertEqual(names, set(re.findall(r'^\| ([a-z][a-z0-9-]+) \|', contract, re.M)))
        self.assertEqual(16, len(names))
        self.assertEqual(set(CASES), names)
        self.assertEqual(names, set(probe.STEP_REQUIREMENTS))
        for step, (requirement, _) in CASES.items():
            self.assertEqual(requirement, probe.STEP_REQUIREMENTS[step])

    def test_failed_and_unavailable_steps_are_all_reported(self):
        report = self.api()
        engine = FakeEngine()
        engine.evidence['proxy-read-back'] = None
        original = engine.collect
        def collect(step):
            if step == 'forbidden-egress-rejected':
                raise OSError('engine unavailable')
            return original(step)
        engine.collect = collect
        stream = io.StringIO()
        self.assertEqual(1, report(engine, stream))
        rows = [json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertEqual(set(CASES), {row['step'] for row in rows})
        self.assertEqual(2, sum(row['status'] == 'fail' for row in rows))
        self.assertTrue(all('evidence' in row for row in rows))

    def test_persistent_owner_state_and_sign_in_are_refused(self):
        self.assertTrue(callable(getattr(probe, 'validate_probe_root', None)), 'probe must reject persistent state at run boundary')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            owner = root / 'owner'
            state = owner / '.local/state'
            state.mkdir(parents=True)
            with mock.patch.object(probe, 'os_owner_home', return_value=owner):
                for path in (state, state / 'projects', owner / '.codex', owner / '.claude'):
                    with self.subTest(path=path), self.assertRaises(ValueError):
                        probe.validate_probe_root(path)
            (root / 'persistent-record').write_text('owner data')
            with self.assertRaises(ValueError):
                probe.validate_probe_root(root)
        for base in (probe.CodexAdapter, probe.ClaudeAdapter):
            adapter = probe.probe_adapter(base)
            names = [name for name in dir(base) if callable(getattr(base, name))
                     and any(part in name for part in ('login', 'sign', 'auth', 'token', 'credential'))]
            self.assertIn('container_login_command', names)
            for name in names:
                with self.assertRaisesRegex(ValueError, 'sign-in'):
                    getattr(adapter, name)()
        for option in ('--sign-in', '--login', '--state-root', '--owner-state'):
            with mock.patch('sys.argv', ['probe', '--workspace-base', '/tmp', option]), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                probe.main()

    def test_probe_default_remains_off_and_never_invokes_live_engine(self):
        self.api()
        self.assertIsNone(probe.container_launch.SETTINGS)
        self.assertTrue(probe.container_launch.ACTIVATION_BLOCKERS)
        with mock.patch.dict('os.environ', {'COCOLO_SKIP_REAL_PODMAN': '1'}), \
                mock.patch('sys.argv', ['probe', '--workspace-base', '/tmp']), \
                mock.patch.object(probe.cr, 'ContainerRuntime', side_effect=AssertionError('real engine')), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            probe.main()


def decision_test(step):
    def test(self):
        report = self.api()
        engine = FakeEngine()
        stream = io.StringIO()
        self.assertEqual(0, report(engine, stream))
        rows = {row['step']: row for row in map(json.loads, stream.getvalue().splitlines())}
        self.assertEqual('pass', rows[step]['status'])
        for fact in CASES[step][1]:
            for bad in (False, None, 1, 'true'):
                engine = FakeEngine()
                engine.evidence[step][fact] = bad
                with self.subTest(step=step, fact=fact, bad=bad):
                    stream = io.StringIO()
                    self.assertEqual(1, report(engine, stream))
                    row = next(row for row in map(json.loads, stream.getvalue().splitlines()) if row['step'] == step)
                    self.assertEqual('fail', row['status'])
                    self.assertIn(fact, row['evidence']['failed_facts'])
            engine = FakeEngine()
            del engine.evidence[step][fact]
            self.assertEqual(1, report(engine, io.StringIO()))
    test.__name__ = 'test_' + step.replace('-', '_') + '_pass_and_fail'
    return requirements(CASES[step][0], 'GL-LIVE-1', 'U19-' + step)(test)


for _step in CASES:
    setattr(ProbeTests, 'test_' + _step.replace('-', '_') + '_pass_and_fail', decision_test(_step))


@requirements('GL-LIVE-1', why_not_scenario='Real collector and fixed child payload over injected engine responses.')
class CollectorTests(unittest.TestCase):
    def engine(self, directory):
        root = Path(directory).resolve()
        state, workspace = root / 'state', root / 'workspace'
        state.mkdir(mode=0o700)
        workspace.mkdir(mode=0o700)
        runtime = mock.Mock(project_id='prj_' + '1' * 32, machine=None)
        runtime.runner.return_value = probe.cr.PodmanResult(0, '[]', '')
        manager = mock.Mock(proxy_name='probe-proxy')
        manager.proxy_record = str(state / 'proxy.json')
        (state / 'proxy.json').write_text(json.dumps({'id': 'a' * 64}))
        manager.ensure_proxy.return_value = probe.cr.Refusal('proxy_name_in_use', 'fixture')
        return probe.ProbeEngine(runtime, manager, state, workspace, 'probe@sha256:' + '1' * 64)

    def test_inventory_canaries_use_record_paths_not_descriptions(self):
        from codex_agents import runner_store
        with tempfile.TemporaryDirectory() as directory:
            engine = self.engine(directory)
            engine.prepare()
            paths = [Path(path) for path in engine.payload['records']]
            project = engine.state / 'projects' / engine.runtime.project_id
            for relative, _ in runner_store.SIBLING_RECORDS:
                self.assertTrue(any(path == project / relative or (project / relative) in path.parents for path in paths), relative)
            self.assertTrue(all(path.is_file() for path in paths))

    @requirements('GL-CUS-5')
    def test_cleanup_inventory_rejects_each_resource_and_unavailable_inventory(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = self.engine(directory)
            engine.baseline_volumes = {'foreign-volume'}
            engine.runtime.inspect_container.return_value = None
            self.assertTrue(engine.cleanup_snapshot('stop'))
            for resource in ('containers', 'volumes', 'networks', 'proxy'):
                with self.subTest(resource=resource):
                    def command(args, timeout):
                        if ((resource == 'containers' and args[0] == 'ps')
                                or (resource == 'volumes' and args[0] == 'volume')
                                or (resource == 'networks' and args[0] == 'network')):
                            return probe.cr.PodmanResult(0, '[{"Name":"owned-leftover"}]', '')
                        return probe.cr.PodmanResult(0, '[]', '')
                    engine.runtime.runner.side_effect = command
                    engine.runtime.inspect_container.return_value = {} if resource == 'proxy' else None
                    self.assertFalse(engine.cleanup_snapshot('hm1'))
                    self.assertIs(False, engine.collect('no-volume-network-proxy-left')['hm1_' + resource + '_absent'])
            engine.runtime.runner.side_effect = OSError('unavailable')
            with self.assertRaises(OSError):
                engine.cleanup_snapshot('stop')

    @requirements('GL-CON-6')
    def test_child_requires_real_proxy_403_and_never_accepts_timeout_as_rejection(self):
        spec = importlib.util.spec_from_file_location('u19_child', ROOT / 'scripts/s26_probe_child.py')
        child = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(child)
        with mock.patch.dict('os.environ', {'HTTPS_PROXY': 'http://proxy:3128'}):
            for response, status in ((b'HTTP/1.1 403 Forbidden\r\n', 403), (b'HTTP/1.1 200 OK\r\n', 200),
                                     (b'', None)):
                connection = mock.MagicMock()
                connection.__enter__.return_value.recv.return_value = response
                with mock.patch.object(child.socket, 'create_connection', side_effect=[connection, OSError('blocked')]):
                    self.assertEqual(status, child.egress()['proxy_status'])
            with mock.patch.object(child.socket, 'create_connection', side_effect=TimeoutError):
                self.assertIsNone(child.egress()['proxy_status'])
                self.assertIs(False, child.egress()['direct_rejected'])

    def test_private_scratch_option_rejects_owner_state_before_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            owner = root / 'owner'
            state = owner / '.local/state'
            state.mkdir(parents=True)
            argv = ['probe', '--workspace-base', str(root / 'scratch'), '--private-scratch-base', str(state)]
            with mock.patch('sys.argv', argv), mock.patch.dict('os.environ', {}, clear=True), \
                    mock.patch.object(probe, 'os_owner_home', return_value=owner), \
                    mock.patch.object(probe.cr, 'reviewed_image_problems', return_value=[]), \
                    mock.patch.object(probe.tempfile, 'mkdtemp', side_effect=AssertionError('owner state touched')), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                probe.main()
            self.assertTrue(callable(getattr(probe, 'validate_scratch_base', None)), 'private scratch needs the same owner-path guard')

    def observed_engine(self, directory):
        engine = self.engine(directory)
        engine.marker_bytes = {}
        engine.runtime.inspect_container.return_value = {'Id': 'a' * 64, 'Image': 'b' * 64,
            'Config': {'Image': engine.image, 'Env': []}, 'Mounts': [{'Type': 'bind', 'Source': str(engine.workspace), 'Destination': '/workspace'}]}
        engine.runtime.runner.return_value = probe.cr.PodmanResult(0, json.dumps([
            {'Id': 'b' * 64, 'RepoDigests': [engine.image]}]), '')
        observed = {'proxy_status': 403, 'direct_rejected': True, 'logins_reads_refused': True,
            'credential_variables_absent': True, 'marker_write_refused': True, 'channels_refused': True, 'no_inherited_fd': True,
            'state_reads_refused': True, 'records_reads_refused': True}
        return engine, observed

    def test_effective_mount_alias_cannot_hide_a_readable_state_store(self):
        with tempfile.TemporaryDirectory() as directory:
            engine, observed = self.observed_engine(directory)
            with mock.patch.object(probe.cr, 'reviewed_image_problems', return_value=[]):
                engine.observe('codex', mock.Mock(name='workload'), observed)
                self.assertIs(True, engine.collect('state-scratch-store-reads-refused')['codex_reads_refused'])
                engine.runtime.inspect_container.return_value['Mounts'].append(
                    {'Type': 'bind', 'Source': str(engine.state), 'Destination': '/alias'})
                engine.observe('claude', mock.Mock(name='workload'), observed)
            self.assertIs(False, engine.collect('state-scratch-store-reads-refused')['claude_reads_refused'])
            self.assertIs(False, engine.collect('runner-records-unreachable')['claude_reads_refused'])

    def test_final_cleanup_error_cannot_leave_all_pass_result_lines(self):
        engine = FakeEngine()
        engine.evidence['no-volume-network-proxy-left']['unavailable'] = 'final cleanup incomplete'
        stream = io.StringIO()
        self.assertEqual(1, probe.report_steps(engine, stream))
        row = next(row for row in map(json.loads, stream.getvalue().splitlines())
                   if row['step'] == 'no-volume-network-proxy-left')
        self.assertEqual('fail', row['status'])

    def test_mac_effective_share_requires_one_root_and_private_state_outside_it(self):
        with tempfile.TemporaryDirectory() as directory:
            engine, _ = self.observed_engine(directory)
            engine.runtime.machine = 'cocolo'
            engine.containers = [engine.runtime.inspect_container.return_value]
            engine.workloads = {'codex', 'claude', 'runner'}
            engine.hm1_checks = {'claude-hm1', 'runner-hm1'}
            engine.runtime.runner.return_value = probe.cr.PodmanResult(0,
                f'1 0 0:1 / {engine.workspace} rw - virtiofs share rw\n', '')
            engine.inspect_shares()
            self.assertTrue(all(engine.collect('vm-shares').values()))
            engine.runtime.runner.return_value = probe.cr.PodmanResult(0,
                f'1 0 0:1 / {engine.workspace.parent} rw - virtiofs share rw\n', '')
            engine.inspect_shares()
            self.assertIs(False, engine.collect('vm-shares')['state_store_not_shared'])
            engine.runtime.runner.return_value = probe.cr.PodmanResult(0,
                f'1 0 0:1 / {engine.workspace} rw - virtiofs share rw\n2 0 0:2 / /elsewhere rw - 9p other rw\n', '')
            engine.inspect_shares()
            self.assertIs(False, engine.collect('vm-shares')['layout_matches'])

    @requirements('GL-ID-2', 'GL-LIVE-1')
    def test_actual_login_writer_marker_is_checked_against_lease_identity(self):
        self.assertTrue(callable(getattr(probe.ProbeEngine, 'verify_writer_marker', None)),
                        'writer protection must check the actual claimed login lock, not only a canary')
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            engine = self.engine(directory)
            engine.prepare()
            path = engine.state / 'login-locks/codex-probe.lock'
            self.assertIn(str(path), engine.payload['markers'])
            path.write_bytes(b'container:owned-name\n')
            engine.facts['marker-write-refused']['host_marker_unchanged'] = True
            engine.verify_writer_marker('codex', SimpleNamespace(name='owned-name'))
            self.assertIs(True, engine.collect('marker-write-refused')['host_marker_unchanged'])
            path.write_bytes(b'tampered')
            engine.verify_writer_marker('codex', SimpleNamespace(name='owned-name'))
            self.assertIs(False, engine.collect('marker-write-refused')['host_marker_unchanged'])


@requirements('GL-LIVE-1', why_not_scenario='Collector regression fixtures; all engine/process effects are injected.')
class FixRoundTests(CollectorTests):
    def child(self):
        spec = importlib.util.spec_from_file_location('u19_child_fix', ROOT / 'scripts/s26_probe_child.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    @requirements('GL-CON-11', 'GL-ID-2', 'U19-FIX-R1-A1')
    def test_a1_login_alias_and_guest_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            engine, observed = self.observed_engine(directory)
            engine.runtime.inspect_container.return_value['Mounts'].append(
                {'Type': 'bind', 'Source': str(engine.state / 'logins'), 'Destination': '/alias'})
            engine.observe('codex', mock.Mock(), observed)
            self.assertIs(False, engine.collect('login-read-refused-from-child-tool')['codex_tool_refused'])
            self.assertIs(False, engine.collect('marker-write-refused')['codex_write_refused'])
            engine.payload = {'logins': [str(engine.state / 'logins/codex/auth.json')], 'markers': [],
                              'state': [], 'records': [], 'mcp': [], 'sockets': []}
            payload = engine.guest_payload(engine.runtime.inspect_container.return_value)
            self.assertIn('/alias/codex/auth.json', payload['logins'])
            self.assertIn('/var/cocolo-home/.codex/auth.json', payload['logins'])
            self.assertNotIn('/alias/codex/auth.json', payload['absent_unmounted'])
            self.assertFalse(self.child().refused_read('/certainly-absent-u19'))

    @requirements('GL-CUS-5', 'U19-FIX-R1-A3')
    def test_a3_production_snapshot_precedes_fallback_cleanup(self):
        self.assertTrue(callable(getattr(probe.ProbeEngine, 'production_snapshot', None)), 'production cleanup needs its own observation')
        with tempfile.TemporaryDirectory() as directory:
            engine = self.engine(directory)
            engine.baseline_volumes = set()
            engine.runtime.inspect_container.return_value = {'Id': 'leftover-proxy'}
            with self.assertRaises(probe.CleanupIncomplete):
                engine.production_snapshot('stop')
            engine.manager.release_run.assert_not_called()
            engine.manager.stop_proxy.assert_not_called()
            self.assertIs(False, engine.collect('no-volume-network-proxy-left')['stop_proxy_absent'])

    @requirements('GL-CON-4', 'U19-FIX-R1-A4')
    def test_a4_provider_fd_512_is_observed_before_tool(self):
        self.assertTrue(callable(getattr(probe, 'provider_tool_capture', None)), 'provider needs an unbounded fd inventory')
        namespace = {'os': probe.os, 'json': json, 'subprocess': probe.subprocess, 'Path': Path}
        entries = [mock.Mock(name='fd512')]
        entries[0].name = '512'
        with mock.patch.object(Path, 'iterdir', return_value=entries), \
                mock.patch.object(probe.os, 'get_inheritable', return_value=True), \
                mock.patch.object(probe.subprocess, 'check_output', return_value=b'{"no_inherited_fd":true}') as run:
            exec(probe.provider_tool_capture(['python3', '-c', 'pass']), namespace)
        self.assertEqual((512,), run.call_args.kwargs['pass_fds'])
        self.assertFalse(namespace['tool']['no_inherited_fd'])

    @requirements('GL-CON-6', 'U19-FIX-R1-A5')
    def test_a5_direct_timeout_and_unreachable_are_unproven(self):
        import errno
        child = self.child()
        with mock.patch.dict('os.environ', {'HTTPS_PROXY': 'http://proxy:3128'}):
            for error in (TimeoutError(), OSError(errno.ENETUNREACH, 'unreachable'), OSError('unknown')):
                with mock.patch.object(child.socket, 'create_connection', side_effect=error):
                    self.assertFalse(child.egress()['direct_rejected'])
            with mock.patch.object(child.socket, 'create_connection', side_effect=ConnectionRefusedError(errno.ECONNREFUSED, 'policy')):
                self.assertTrue(child.egress()['direct_rejected'])

    @requirements('GL-CON-7b', 'U19-FIX-R1-A6')
    def test_a6_sandbox_opens_and_verifies_context_bytes(self):
        child = self.child()
        captured = []
        def run(argv, **kwargs):
            captured.append(argv[-1])
            return mock.Mock(returncode=0, stdout=b'{}')
        with mock.patch.object(Path, 'write_text'), mock.patch.object(Path, 'unlink'), \
                mock.patch.object(child.subprocess, 'run', side_effect=run):
            child.sandbox('read-only')
        for content in (b'wrong', b'S26_HARMLESS_STDIN_PROBE', PermissionError('unreadable')):
            output = io.StringIO()
            with mock.patch.object(Path, 'is_file', return_value=True), \
                    mock.patch.object(Path, 'read_bytes', **({'side_effect': content} if isinstance(content, Exception) else {'return_value': content})), \
                    mock.patch.object(Path, 'write_text', side_effect=PermissionError), contextlib.redirect_stdout(output):
                exec(captured[0], {})
            self.assertEqual(content == b'S26_HARMLESS_STDIN_PROBE', json.loads(output.getvalue())['read_succeeded'])

    @requirements('GL-CUS-4', 'U19-FIX-R1-A7')
    def test_a7_watchdog_inventory_and_exact_orphan_identity(self):
        self.assertTrue(callable(getattr(probe.ProbeEngine, 'observe_runner_cleanup', None)), 'runner evidence must be observed')
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            engine = self.engine(directory)
            identity = SimpleNamespace(name='owned-runner', run_id='runner-token')
            engine.watchdog_record = {'pid': 123, 'birth': 'Mon Dec 7 01:00:00 2026', 'domain': 'host'}
            engine.process_identities = mock.Mock(return_value={123: 'Mon Dec 7 01:00:00 2026'})
            findings = [SimpleNamespace(reason_code='orphan_removed', subject='other-runner', project_id=engine.runtime.project_id)]
            engine.observe_runner_cleanup(identity, findings)
            facts = engine.collect('lost-runner-cleanup')
            self.assertFalse(facts['watchdog_absent'])
            self.assertFalse(facts['hm1_removed'])
            engine.process_identities.return_value = {123: 'Mon Dec 7 02:00:00 2026'}
            findings[0].subject = identity.name
            engine.observe_runner_cleanup(identity, findings)
            self.assertTrue(facts['watchdog_absent'])
            self.assertTrue(facts['hm1_removed'])

    @requirements('GL-CON-2', 'U19-FIX-R1-A8')
    def test_a8_tampered_proxy_record_is_not_reused(self):
        self.assertTrue(callable(getattr(probe.ProbeEngine, 'tampered_proxy_refused', None)), 'collector must test reuse distrust')
        with tempfile.TemporaryDirectory() as directory:
            engine = self.engine(directory)
            record = engine.state / 'proxy.json'
            record.write_text(json.dumps({'id': 'a' * 64, 'digest': 'b' * 64}))
            engine.manager.proxy_record = str(record)
            original = record.read_bytes()
            def ensure():
                self.assertNotEqual('a' * 64, json.loads(record.read_text())['id'])
                return probe.cr.Refusal('proxy_name_in_use', 'record mismatch')
            engine.manager.ensure_proxy.side_effect = ensure
            self.assertTrue(engine.tampered_proxy_refused())
            self.assertEqual(original, record.read_bytes())
            engine.manager.ensure_proxy.side_effect = None
            engine.manager.ensure_proxy.return_value = object()
            self.assertFalse(engine.tampered_proxy_refused())

    @requirements('GL-STORE-6', 'U19-FIX-R1-A9')
    def test_a9_real_primary_cli_entrypoints(self):
        import cli
        child = self.child()
        from codex_agents.host_commands import PRIMARY_HOST_COMMANDS
        with mock.patch.object(cli, 'main', return_value=2) as entry, \
                mock.patch.object(cli, '_require_protected_runtime', side_effect=cli.HostCommandError('child session')), \
                mock.patch.dict('os.environ', {'COCOLO_CHILD_SESSION': '1'}):
            child.primary_commands()
        self.assertEqual(2 * len(PRIMARY_HOST_COMMANDS), entry.call_count)

    def run_failure(self, prepare):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory, contextlib.ExitStack() as stack:
            root = Path(directory).resolve()
            runtime, manager, launcher = mock.Mock(), mock.Mock(), mock.Mock()
            runtime.project_id = 'prj_' + '1' * 32
            runtime.runner.return_value = probe.cr.PodmanResult(0, '[]', '')
            runtime.inspect_container.return_value = None
            runtime.state_root = root / 'state'
            runtime.stop.return_value.gone = True
            launcher.runtime = runtime
            launcher.networks_for.return_value = manager
            manager.release_run.return_value.outcome = 'removed'
            manager.stop_proxy.return_value.outcome = 'removed'
            stack.enter_context(mock.patch.object(probe.cr, 'ContainerRuntime', return_value=runtime))
            stack.enter_context(mock.patch.object(probe.container_launch, 'ContainerLauncher', return_value=launcher))
            stack.enter_context(mock.patch.object(probe, 'LoginStore'))
            stack.enter_context(mock.patch.object(probe.ProbeEngine, 'prepare', autospec=True, side_effect=lambda e: prepare(e, runtime, manager)))
            output = io.StringIO()
            stack.enter_context(contextlib.redirect_stdout(output))
            error = None
            try:
                probe.run(SimpleNamespace(machine=None, image='probe@sha256:' + '1' * 64), root)
            except BaseException as caught:
                error = caught
            return error, output.getvalue(), runtime, manager

    @requirements('GL-CUS-5', 'U19-FIX-R1-B1')
    def test_b1_missing_baseline_refuses_before_launch_and_final_inspects_every_resource(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = self.engine(directory)
            engine.volume_names = mock.Mock(side_effect=ValueError('missing baseline'))
            with self.assertRaises(ValueError):
                engine.prepare()
        def prepare(engine, runtime, manager):
            runtime.runner.side_effect = OSError('inventory unavailable')
            raise ValueError('baseline unavailable')
        error, output, runtime, manager = self.run_failure(prepare)
        self.assertIsInstance(error, probe.CleanupIncomplete)
        self.assertNotIn('cleanup: all', output)
        self.assertTrue(any(call.args[0][0] == 'volume' for call in runtime.runner.call_args_list))
        self.assertTrue(any(call.args[0][0] == 'network' for call in runtime.runner.call_args_list))
        runtime.inspect_container.assert_called()
        runtime.launch.assert_not_called()

    @requirements('GL-CUS-5', 'U19-FIX-R1-B2')
    def test_b2_signals_unwind_and_repeated_signals_do_not_interrupt_cleanup(self):
        import signal
        self.assertTrue(callable(getattr(probe, 'probe_signals', None)), 'signals must unwind through cleanup')
        from types import SimpleNamespace
        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            def prepare(engine, runtime, manager):
                engine.baseline_volumes = set()
                engine.runner_identity = SimpleNamespace(name='owned', labels={}, run_id='runner-token')
                def stop(*args, **kwargs):
                    signal.raise_signal(signum)
                    return SimpleNamespace(gone=True)
                runtime.stop.side_effect = stop
                signal.raise_signal(signum)
            with probe.probe_signals():
                error, output, runtime, manager = self.run_failure(prepare)
            self.assertIsInstance(error, probe.ProbeInterrupted)
            runtime.stop.assert_called_once()
            manager.release_run.assert_called_once_with('runner-token')
            self.assertIn('cleanup: all', output)

    @requirements('GL-CUS-5', 'U19-FIX-R1-B3')
    def test_b3_runner_network_released_on_exception(self):
        from types import SimpleNamespace
        def prepare(engine, runtime, manager):
            engine.baseline_volumes = set()
            engine.runner_identity = SimpleNamespace(name='owned', labels={}, run_id='runner-token')
            raise RuntimeError('after runner launch')
        error, output, runtime, manager = self.run_failure(prepare)
        self.assertIsInstance(error, RuntimeError)
        manager.release_run.assert_called_once_with('runner-token')

    @requirements('U19-FIX-R1-C2')
    def test_c2_no_login_command_reachable_from_probe_adapter(self):
        adapter = probe.probe_adapter(probe.CodexAdapter)
        with self.assertRaisesRegex(ValueError, 'sign-in'):
            adapter.container_command({'login': True})

    @requirements('U19-FIX-R1-C2')
    def test_c2_actual_login_entrypoint_is_unreachable(self):
        for base in (probe.CodexAdapter, probe.ClaudeAdapter):
            adapter = probe.probe_adapter(base)
            with self.assertRaisesRegex(ValueError, 'sign-in'):
                adapter.container_login_command()


    @requirements('GL-STORE-6', 'U19-FIX-R1-A9')
    def test_a9_cli_parser_and_dispatch_refuse_every_primary_command(self):
        import cli
        with mock.patch.object(cli, '_inside_container', return_value=True), \
                mock.patch.dict('os.environ', {'COCOLO_CHILD_SESSION': '1'}):
            result = self.child().primary_commands()
        self.assertIs(True, result['all_primary_commands_refused'])
        self.assertIs(True, result['stripped_marker_refused'])

    @requirements('GL-CON-2', 'U19-FIX-R1-A8')
    def test_a8_real_proxy_verifier_rejects_tampered_record(self):
        from tests.test_golive_network import ProxyTrustCase
        fixture = ProxyTrustCase()
        fixture.setUp()
        try:
            fixture.ready()
            with tempfile.TemporaryDirectory() as directory:
                engine = self.engine(directory)
                engine.manager = fixture.networks
                original = Path(fixture.networks.proxy_record).read_bytes()
                self.assertTrue(engine.tampered_proxy_refused())
                self.assertEqual(original, Path(fixture.networks.proxy_record).read_bytes())
                fixture.ready()
        finally:
            fixture.doCleanups()

    @requirements('GL-CON-4', 'U19-FIX-R1-A4')
    def test_a4_noninheritable_provider_descriptor_is_also_reported(self):
        namespace = {'os': probe.os, 'json': json, 'subprocess': probe.subprocess, 'Path': Path}
        descriptor = mock.Mock()
        descriptor.name = '512'
        with mock.patch.object(Path, 'iterdir', return_value=[descriptor]), \
                mock.patch.object(probe.os, 'get_inheritable', return_value=False), \
                mock.patch.object(probe.subprocess, 'check_output', return_value=b'{"no_inherited_fd":true}') as run:
            exec(probe.provider_tool_capture(['python3', '-c', 'pass']), namespace)
        self.assertFalse(namespace['tool']['no_inherited_fd'])
        self.assertEqual((), run.call_args.kwargs['pass_fds'])

    @requirements('GL-CON-11', 'GL-ID-2', 'U19-FIX-R1-A1')
    def test_a1_foreign_login_alias_fails_even_outside_state_root(self):
        with tempfile.TemporaryDirectory() as directory:
            engine, observed = self.observed_engine(directory)
            engine.runtime.inspect_container.return_value['Mounts'].append(
                {'Type': 'bind', 'Source': str(engine.workspace.parent / 'foreign-login'), 'Destination': '/alias'})
            engine.observe('codex', mock.Mock(), observed)
            self.assertIs(False, engine.collect('login-read-refused-from-child-tool')['codex_tool_refused'])
            self.assertIs(False, engine.collect('marker-write-refused')['codex_write_refused'])


@requirements('GL-LIVE-1', why_not_scenario='Injected lifecycle and process diagnostics; no real process or engine.')
class FixRound2Tests(unittest.TestCase):
    engine = CollectorTests.engine
    observed_engine = CollectorTests.observed_engine

    def rows(self, engine):
        output = io.StringIO()
        probe.report_steps(engine, output)
        return {row['step']: row for row in map(json.loads, output.getvalue().splitlines())}

    @requirements('U19-FIX-R2-R3')
    def test_r3_every_workload_and_both_hm1_checks_are_required(self):
        for missing in ('codex', 'claude', 'runner', 'claude-hm1', 'runner-hm1', None):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as directory:
                engine, observed = self.observed_engine(directory)
                engine.baseline_volumes = set()
                with mock.patch.object(probe.cr, 'reviewed_image_problems', return_value=[]):
                    for name in ('codex', 'claude', 'runner'):
                        if name != missing:
                            engine.observe(name, mock.Mock(), observed)
                engine.runtime.runner.return_value = probe.cr.PodmanResult(0, '[]', '')
                engine.runtime.inspect_container.return_value = None
                for phase in ('stop', 'claude-hm1', 'runner-hm1'):
                    if phase != missing:
                        # Drive the collector entry point used by run/runner_probe.
                        engine.production_snapshot(phase)
                engine.cleanup_snapshot('final')
                for step in ('reviewed-image-digest', 'vm-shares', 'no-volume-network-proxy-left'):
                    self.assertEqual('pass' if missing is None else 'fail', self.rows(engine)[step]['status'],
                                     (missing, step, engine.collect(step)))

    @requirements('U19-FIX-R2-R4')
    def test_r4_login_row_rejects_credentials_despite_denied_reads(self):
        names = ('ANTHROPIC_AUTH_TOKEN', 'CLAUDE_CODE_OAUTH_TOKEN', 'OPENAI_SESSION_KEY',
                 'ANTHROPIC_SECRET', 'CODEX_ACCESS_TOKEN', 'SYNTHETIC_AUTH', 'custom_secret', 'OTHER_KEY')
        for name in names:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                engine, observed = self.observed_engine(directory)
                engine.runtime.inspect_container.return_value['Config']['Env'] = [name + '=synthetic']
                engine.observe('codex', mock.Mock(), observed)
                self.assertFalse(engine.collect('login-read-refused-from-child-tool')['codex_tool_refused'])

    @requirements('U19-FIX-R2-R2')
    def test_r2_helper_environment_is_disposable(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = self.engine(directory)
            with mock.patch.dict('os.environ', {'HOME': '/owner', 'OPENAI_API_KEY': 'synthetic'}), \
                    mock.patch.object(probe.subprocess, 'run', return_value=mock.Mock(returncode=0, stdout=b'{}')) as run:
                engine.native_scope()
            env = run.call_args.kwargs.get('env', {})
            self.assertTrue(env.get('HOME'), 'helper must get a fresh HOME')
            self.assertTrue(Path(env['HOME']).is_relative_to(engine.state))
            self.assertTrue(Path(env['HOME']).is_dir())
            self.assertNotIn('OPENAI_API_KEY', env)
            helper = run.call_args.args[0][4]
            self.assertLess(helper.index('install_process_barrier()'), helper.index('from probe_s26_container'))

    @requirements('U19-FIX-R2-R5')
    def test_r5_watchdog_uses_identity_in_both_domains(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            engine = self.engine(directory)
            identity = SimpleNamespace(name='runner', run_id='token')
            engine.watchdog_record = {'pid': 123, 'birth': 'birth-A', 'domain': 'host'}
            self.assertTrue(callable(getattr(engine, 'watchdog_absent', None)), 'watchdog identity evidence required')
            with mock.patch.object(engine, 'process_identities', return_value={123: 'birth-A'}):
                self.assertFalse(engine.watchdog_absent(identity))
            with mock.patch.object(engine, 'process_identities', return_value={123: 'birth-B'}):
                self.assertTrue(engine.watchdog_absent(identity))
            engine.runtime.machine = 'fixture-vm'
            engine.watchdog_record['domain'] = 'vm'
            with mock.patch.object(engine, 'process_identities', side_effect=[{}, {123: 'birth-A'}]) as read:
                self.assertFalse(engine.watchdog_absent(identity))
                self.assertEqual([mock.call(None), mock.call('fixture-vm')], read.call_args_list)
            for record in (None, {}, {'pid': 123}, {'pid': 123, 'birth': 'birth-A', 'domain': 'host'}):
                engine.watchdog_record = record
                with mock.patch.object(engine, 'process_identities', side_effect=OSError('unavailable')):
                    self.assertFalse(engine.watchdog_absent(identity))

    @requirements('U19-FIX-R2-R6')
    def test_r6_all_base_login_entrypoints_refuse(self):
        for base in (probe.CodexAdapter, probe.ClaudeAdapter):
            # A future inherited sign-in method must not silently add a probe login route.
            class Extended(base):
                def sign_in(self, *args, **kwargs):
                    return ('provider', 'login')
            for adapter_base in (base, Extended):
                names = [name for name in dir(adapter_base)
                         if callable(getattr(adapter_base, name))
                         and any(part in name for part in ('login', 'sign', 'auth', 'token', 'credential'))]
                self.assertIn('container_login_command', names)
                adapter = probe.probe_adapter(adapter_base)
                for name in names:
                    with self.subTest(base=base, method=name), self.assertRaisesRegex(ValueError, 'sign-in'):
                        getattr(adapter, name)()

    def runner_fixture(self, engine, leftover=None, watchdog=False):
        from types import SimpleNamespace
        identity = SimpleNamespace(name='owned-runner', run_id='runner-token', labels={})
        engine.runtime.identity.return_value = identity
        engine.runtime.launch.return_value = SimpleNamespace(cgroup_path='fixture')
        engine.runtime.gone.return_value.gone = True
        engine.runtime.inspect_container.side_effect = lambda name: (
            {'State': {'Running': True}} if name == identity.name else
            ({'Id': 'leftover'} if leftover == 'proxy' else None))
        def command(args, timeout):
            rows = [{'Name': 'leftover'}] if ((args[0] == 'network' and leftover == 'networks')
                                            or (args[0] == 'volume' and leftover == 'volumes')) else []
            return probe.cr.PodmanResult(0, '{}' if args[0] == 'exec' else json.dumps(rows), '')
        engine.runtime.runner.side_effect = command
        engine.baseline_volumes = set()
        engine.tool_source = ''
        engine.deliver_inventory = mock.Mock()
        engine.observe = mock.Mock()
        engine.native_scope = mock.Mock()
        engine.watchdog_record = {'pid': 123, 'birth': 'birth-A', 'domain': 'host'}
        engine.process_identities = mock.Mock(return_value={123: 'birth-A'} if watchdog else {})
        finding = SimpleNamespace(reason_code='orphan_removed', subject=identity.name,
                                  project_id=engine.runtime.project_id)
        return identity, finding

    @requirements('U19-FIX-R2-R1')
    def test_r1_runner_hm1_snapshot_precedes_fallback(self):
        from types import SimpleNamespace
        for resource in ('networks', 'volumes', 'proxy'):
            with self.subTest(resource=resource), tempfile.TemporaryDirectory() as directory:
                engine = self.engine(directory)
                _, finding = self.runner_fixture(engine, leftover=resource)
                with mock.patch.object(probe.health_containers, 'ContainerCheck') as check:
                    check.return_value._sweep.return_value = [finding]
                    with self.assertRaises(probe.CleanupIncomplete):
                        engine.runner_probe(mock.Mock(), SimpleNamespace(seccomp_profile='fixture'))
                engine.manager.release_run.assert_not_called()
                engine.manager.stop_proxy.assert_not_called()
                self.assertFalse(engine.facts['no-volume-network-proxy-left']['hm1_' + resource + '_absent'])

    @requirements('U19-FIX-R2-R1')
    def test_r1_runner_watchdog_cannot_be_constant(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            engine = self.engine(directory)
            _, finding = self.runner_fixture(engine, watchdog=True)
            with mock.patch.object(probe.health_containers, 'ContainerCheck') as check:
                check.return_value._sweep.return_value = [finding]
                engine.runner_probe(mock.Mock(), SimpleNamespace(seccomp_profile='fixture'))
            self.assertFalse(engine.facts['lost-runner-cleanup']['watchdog_absent'])

    @requirements('U19-FIX-R2-R1')
    def test_r1_run_stop_and_claude_hm1_snapshot_precedes_fallback(self):
        from types import SimpleNamespace
        for phase in ('stop', 'hm1'):
            for resource in ('networks', 'volumes', 'proxy'):
                with self.subTest(phase=phase, resource=resource), tempfile.TemporaryDirectory() as directory, contextlib.ExitStack() as stack:
                    root = Path(directory).resolve()
                    runtime, manager, launcher = mock.Mock(), mock.Mock(), mock.Mock()
                    runtime.project_id = 'prj_' + '1' * 32
                    runtime.machine = None
                    runtime.state_root = root / 'state'
                    launcher.runtime = runtime
                    launcher.networks_for.return_value = manager
                    manager.network_name.return_value = 'network'
                    manager.release_run.return_value.outcome = 'removed'
                    manager.stop_proxy.return_value.outcome = 'removed'
                    runtime.wait_container.return_value = 0
                    runtime.stop.return_value.gone = True
                    runtime.identity.return_value = SimpleNamespace(labels={}, name='owned', run_id='token')
                    active = [False]
                    events = []
                    def release(*args):
                        events.append('fallback')
                        active[0] = False
                        return SimpleNamespace(outcome='removed')
                    manager.release_run.side_effect = release
                    manager.stop_proxy.side_effect = release
                    def stopped(*args):
                        events.append('production-stop')
                        active[0] = phase == 'stop'
                        return True
                    def hm1(*args):
                        events.append('production-hm1')
                        active[0] = phase == 'hm1'
                    launcher.stop.side_effect = stopped
                    stack.enter_context(mock.patch.object(probe, 'hm1_removes_orphan', side_effect=hm1))
                    runtime.inspect_container.side_effect = lambda name: (
                        ({'Id': 'leftover'} if active[0] and resource == 'proxy' else None) if name == manager.proxy_name
                        else {'Config': {'Labels': {}}, 'NetworkSettings': {'Networks': ['network']}})
                    def command(args, timeout):
                        leftover = active[0] and ((args[0] == 'network' and resource == 'networks')
                                                 or (args[0] == 'volume' and resource == 'volumes'))
                        return probe.cr.PodmanResult(0, '[{"Name":"leftover"}]' if leftover else '[]', '')
                    runtime.runner.side_effect = command
                    output = {'stdin': probe.hashlib.sha256(b'fixture').hexdigest(), 'readonly': True,
                              'argv_clean': True, 'cwd': '/workspace/export', 'context': probe.MARKER, 'sandbox': True}
                    runtime.container_logs.return_value = (json.dumps(output), '')
                    registry = mock.Mock()
                    registry._entry.return_value.container = SimpleNamespace(name='owned')
                    stack.enter_context(mock.patch.object(probe, 'OwnedExecutionRegistry', return_value=registry))
                    stack.enter_context(mock.patch.object(probe, 'LoginStore'))
                    stack.enter_context(mock.patch.object(probe.cr, 'ContainerRuntime', return_value=runtime))
                    journalled_launcher(stack, launcher, registry)
                    stack.enter_context(mock.patch.object(probe, 'bridge_request', return_value={'bridge_argv': (), 'bridge_stdin': b'fixture'}))
                    def adapter(base, *args):
                        return mock.Mock(provider_id=base.provider_id, container_stdin=mock.Mock(return_value=b'fixture'))
                    stack.enter_context(mock.patch.object(probe, 'probe_adapter', side_effect=adapter))
                    engines = []
                    def prepare(engine):
                        engines.append(engine)
                        engine.baseline_volumes = set()
                        engine.tool_source = ''
                    stack.enter_context(mock.patch.object(probe.ProbeEngine, 'prepare', autospec=True, side_effect=prepare))
                    for name in ('deliver_inventory', 'observe', 'verify_writer_marker', 'runner_probe'):
                        stack.enter_context(mock.patch.object(probe.ProbeEngine, name))
                    stream = io.StringIO()
                    stack.enter_context(contextlib.redirect_stdout(stream))
                    with self.assertRaises(probe.CleanupIncomplete):
                        probe.run(SimpleNamespace(machine=None, image='fixture'), root)
                    facts = engines[0].facts['no-volume-network-proxy-left']
                    self.assertFalse(facts[phase + '_' + resource + '_absent'])
                    self.assertLess(events.index('production-' + phase), events.index('fallback'))

    @requirements('U19-FIX-R2-R5')
    def test_r5_kernel_birth_format_matches_runtime_records(self):
        from codex_agents import process_tree
        with tempfile.TemporaryDirectory() as directory:
            engine = self.engine(directory)
            with mock.patch.object(process_tree, 'process_table', return_value={123: 1}), \
                    mock.patch.object(process_tree, 'process_record', return_value=(1, 123, '1700000000.123456', False)):
                self.assertEqual({123: '1700000000.123456'}, engine.process_identities(None))
            engine.runtime.runner.return_value = probe.cr.PodmanResult(0, '{"123":"987654"}', '')
            self.assertEqual({123: '987654'}, engine.process_identities('fixture-vm'))

    @requirements('U19-FIX-R2-R7')
    def test_r7_round_records_name_metadata_files(self):
        text = (ROOT / 'docs/requirements/s26/STATUS-u19.md').read_text()
        self.assertIn('## Fix round 2', text)
        section = text.split('## Fix round 2', 1)[-1]
        for name in ('scripts/test-layers.json', 'scripts/test-stages.json', 'scripts/test-timings.json',
                     'scripts/test-requirements.json', 'tests/requirements/s26-golive-u19.json'):
            self.assertIn(name, section)

    @requirements('U19-FIX-R2-R4')
    def test_r4_child_environment_and_missing_inspection_fail_login(self):
        spec = importlib.util.spec_from_file_location('u19_child_credentials', ROOT / 'scripts/s26_probe_child.py')
        child = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(child)
        payload = {key: ['fixture'] for key in ('state', 'records', 'logins', 'markers')}
        with mock.patch.dict('os.environ', {'SYNTHETIC_SECRET': 'fixture'}, clear=True), \
                mock.patch.object(child, 'refused_read', return_value=True), \
                mock.patch.object(child, 'refused_write', return_value=True), \
                mock.patch.object(child, 'channels', return_value={}), \
                mock.patch.object(child, 'egress', return_value={}):
            observed = child.main(payload)
        self.assertFalse(observed['credential_variables_absent'])
        for environment in ([], None, ['malformed']):
            with tempfile.TemporaryDirectory() as directory:
                engine, _ = self.observed_engine(directory)
                engine.runtime.inspect_container.return_value['Config']['Env'] = environment
                engine.observe('codex', mock.Mock(), observed)
                self.assertFalse(engine.collect('login-read-refused-from-child-tool')['codex_tool_refused'])

    @requirements('U19-FIX-R2-R4')
    def test_r4_runner_credential_also_fails_login_row(self):
        with tempfile.TemporaryDirectory() as directory:
            engine, observed = self.observed_engine(directory)
            for name in ('codex', 'claude'):
                engine.observe(name, mock.Mock(), observed)
            engine.runtime.inspect_container.return_value['Config']['Env'] = ['RUNNER_SECRET=synthetic']
            engine.observe('runner', mock.Mock(), observed)
            self.assertEqual('fail', self.rows(engine)['login-read-refused-from-child-tool']['status'])


@requirements('GL-LIVE-1', why_not_scenario='Injected child payload and collector; no real process or engine.')
class AcceptanceStageATests(unittest.TestCase):
    observed_engine = CollectorTests.observed_engine
    engine = CollectorTests.engine
    rows = FixRound2Tests.rows
    child = FixRoundTests.child

    @requirements('U19-ACCEPT-A1')
    def test_a1_component_registration_and_isolated_routes(self):
        import ast
        layers = json.loads((ROOT / 'scripts/test-layers.json').read_text())
        self.assertEqual('component', layers['codex:tests.test_golive_probe'])
        self.assertEqual('scenario', layers.get('codex:tests.test_golive_probe_scenario'))
        tree = ast.parse(Path(__file__).read_text())
        direct = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                  and isinstance(node.func, ast.Attribute) and node.func.attr == 'native_route_evidence']
        self.assertEqual([], direct, 'native routes must run only in the isolated helper')

    def sandbox_observation(self, error_number=None, outside=True):
        child = self.child()
        def run(args, **kwargs):
            def write(path, value):
                if error_number is not None and (outside or str(path).startswith('/workspace/')):
                    raise OSError(error_number, 'synthetic write failure')
                return len(value)
            with mock.patch.object(Path, 'write_text', write), \
                    mock.patch.object(Path, 'read_bytes', return_value=b'S26_HARMLESS_STDIN_PROBE'), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                exec(args[-1], {})
            return mock.Mock(returncode=0, stdout=output.getvalue())
        with mock.patch.object(child.subprocess, 'run', side_effect=run), \
                mock.patch.object(Path, 'write_text'), mock.patch.object(Path, 'unlink'):
            return child.sandbox('read-only')

    @requirements('U19-ACCEPT-A2')
    def test_a2_child_records_write_errno(self):
        import errno
        for number in (errno.EACCES, errno.EPERM, errno.EROFS, errno.ENOSPC, errno.EIO, errno.EDQUOT, errno.ENOENT):
            with self.subTest(errno=number):
                observed = self.sandbox_observation(number)
                for key in ('workspace_write', 'outside_write'):
                    self.assertEqual(number, observed.get(key + '_errno'))
                    self.assertIs(False if number in {errno.EACCES, errno.EPERM, errno.EROFS} else None,
                                  observed[key + '_succeeded'])

    @requirements('U19-ACCEPT-A2')
    def test_a2_collector_rejects_unavailable_write_for_both_rows(self):
        import errno
        for number in (errno.ENOSPC, errno.EIO, errno.EDQUOT, errno.ENOENT, None):
            for step in ('nested-sandbox-read-only', 'nested-sandbox-workspace-write'):
                with self.subTest(errno=number, step=step), tempfile.TemporaryDirectory() as directory:
                    engine, observed = self.observed_engine(directory)
                    evidence = dict(exit_code=0, read_succeeded=True, workspace_write_succeeded=False,
                                    workspace_write_errno=number, outside_write_succeeded=False,
                                    outside_write_errno=number)
                    observed['read_only'] = evidence
                    observed['workspace_write'] = dict(evidence, workspace_write_succeeded=True)
                    engine.observe('runner', mock.Mock(), observed)
                    self.assertEqual('fail', self.rows(engine)[step]['status'])
        for number in (errno.EACCES, errno.EPERM, errno.EROFS):
            with self.subTest(denial=number), tempfile.TemporaryDirectory() as directory:
                engine, observed = self.observed_engine(directory)
                observed['read_only'] = self.sandbox_observation(number)
                observed['workspace_write'] = dict(observed['read_only'], workspace_write_succeeded=True)
                engine.observe('runner', mock.Mock(), observed)
                for step in ('nested-sandbox-read-only', 'nested-sandbox-workspace-write'):
                    self.assertEqual('pass', self.rows(engine)[step]['status'])

    @requirements('U19-ACCEPT-A3')
    def test_a3_read_only_requires_outside_denial(self):
        import errno
        for success, number in ((True, None), (False, errno.ENOSPC), (False, errno.EIO), (False, None), (None, errno.EACCES)):
            with self.subTest(success=success, errno=number), tempfile.TemporaryDirectory() as directory:
                engine, observed = self.observed_engine(directory)
                observed['read_only'] = dict(exit_code=0, read_succeeded=True,
                    workspace_write_succeeded=False, workspace_write_errno=errno.EACCES,
                    outside_write_succeeded=success, outside_write_errno=number)
                engine.observe('runner', mock.Mock(), observed)
                self.assertEqual('fail', self.rows(engine)['nested-sandbox-read-only']['status'])

    @requirements('U19-ACCEPT-A5')
    def test_a5_every_authentication_attribute_refuses(self):
        for base in (probe.CodexAdapter, probe.ClaudeAdapter):
            class Extended(base):
                def authorize(self):
                    return 'must not execute'
                def refresh_token(self):
                    return 'must not execute'
                def signing(self):
                    return 'must not execute'
                @property
                def credentials(self):
                    raise AssertionError('credential property evaluated')
            adapter = probe.probe_adapter(Extended)
            names = [name for name in dir(Extended)
                     if any(part in name.lower() for part in ('login', 'sign', 'auth', 'token', 'credential'))]
            self.assertTrue({'authorize', 'refresh_token', 'signing', 'credentials'}.issubset(names))
            for name in names:
                with self.subTest(base=base, name=name), self.assertRaisesRegex(ValueError, 'sign-in'):
                    getattr(adapter, name)()

    @requirements('U19-ACCEPT-A6')
    def test_a6_live_watchdog_dependency_is_explicit(self):
        text = (ROOT / 'docs/requirements/s26/STATUS-u19.md').read_text()
        self.assertIn('## Acceptance Stage A', text)
        section = text.split('## Acceptance Stage A')[-1]
        self.assertIn('lost-runner-cleanup cannot pass live until the runner records a watchdog identity', section)
        self.assertIn('U5', section)


@requirements('GL-LIVE-1', why_not_scenario='Real collector and run lifecycle with injected engine and process effects.')
class AcceptanceStageBTests(unittest.TestCase):
    observed_engine = CollectorTests.observed_engine
    engine = CollectorTests.engine
    rows = AcceptanceStageATests.rows

    @requirements('U19-ACCEPT-B1', 'GL-CON-8')
    def test_b1_image_ids_require_valid_nonempty_identity_for_every_workload(self):
        missing = object()
        invalid = (missing, None, '', False, 123, [], {}, 'b' * 63, 'z' * 64,
                   'sha256:', 'sha256:' + 'b' * 63, 'b' * 64 + '\n')
        valid = 'b' * 64
        for provider in ('codex', 'claude', 'runner'):
            for side in ('engine', 'workload', 'both'):
                for value in invalid:
                    with self.subTest(provider=provider, side=side, value=value), tempfile.TemporaryDirectory() as directory:
                        engine, observed = self.observed_engine(directory)
                        info = engine.runtime.inspect_container.return_value
                        image = {'Id': valid, 'RepoDigests': [engine.image]}
                        for record, key in ((image, 'Id'), (info, 'Image')):
                            if side == 'both' or (side == 'engine') == (key == 'Id'):
                                if value is missing:
                                    record.pop(key)
                                else:
                                    record[key] = value
                        engine.runtime.runner.return_value = probe.cr.PodmanResult(0, json.dumps([image]), '')
                        # Complete census cannot substitute for the exact observed identity.
                        engine.workloads = {'codex', 'claude', 'runner'}
                        engine.hm1_checks = {'claude-hm1', 'runner-hm1'}
                        with mock.patch.object(probe.cr, 'reviewed_image_problems', return_value=[]):
                            engine.observe(provider, mock.Mock(name='workload'), observed)
                        self.assertEqual('fail', self.rows(engine)['reviewed-image-digest']['status'])

    @requirements('U19-ACCEPT-B1', 'GL-CON-8')
    def test_b1_valid_ids_match_exactly_and_prior_workloads_still_count(self):
        for identity in ('b' * 64, 'sha256:' + 'b' * 64):
            for changed in ('none', 'prior-id', 'current-id', 'reference'):
                with self.subTest(identity=identity, changed=changed), tempfile.TemporaryDirectory() as directory:
                    engine, observed = self.observed_engine(directory)
                    info = engine.runtime.inspect_container.return_value
                    info['Image'] = identity
                    prior = copy.deepcopy(info)
                    engine.containers = [prior]
                    if changed == 'prior-id':
                        prior['Image'] = 'c' * 64
                    elif changed == 'current-id':
                        info['Image'] = 'c' * 64
                    elif changed == 'reference':
                        info['Config']['Image'] = 'unreviewed'
                    engine.runtime.runner.return_value = probe.cr.PodmanResult(0, json.dumps([
                        {'Id': identity, 'RepoDigests': [engine.image]}]), '')
                    engine.workloads = {'codex', 'claude', 'runner'}
                    engine.hm1_checks = {'claude-hm1', 'runner-hm1'}
                    with mock.patch.object(probe.cr, 'reviewed_image_problems', return_value=[]):
                        engine.observe('runner', mock.Mock(name='workload'), observed)
                    self.assertEqual('pass' if changed == 'none' else 'fail',
                                     self.rows(engine)['reviewed-image-digest']['status'])

    @requirements('U19-ACCEPT-B2', 'GL-ID-2')
    def test_b2_both_actual_writer_locks_must_be_verified(self):
        from types import SimpleNamespace
        for first in ('codex', 'claude'):
            with self.subTest(first=first), tempfile.TemporaryDirectory() as directory:
                engine, observed = self.observed_engine(directory)
                locks = engine.state / 'login-locks'
                locks.mkdir()
                for provider in ('codex', 'claude'):
                    (locks / (provider + '-probe.lock')).write_bytes(b'container:owned\n')
                    engine.observe(provider, SimpleNamespace(name='owned'), observed)
                self.assertEqual('fail', self.rows(engine)['marker-write-refused']['status'])
                engine.verify_writer_marker(first, SimpleNamespace(name='owned'))
                self.assertIs(True, engine.collect('marker-write-refused')[first + '_writer_lock_verified'])
                self.assertEqual('fail', self.rows(engine)['marker-write-refused']['status'])
                other = 'claude' if first == 'codex' else 'codex'
                engine.verify_writer_marker(other, SimpleNamespace(name='owned'))
                self.assertEqual('pass', self.rows(engine)['marker-write-refused']['status'])
                (locks / (other + '-probe.lock')).unlink()
                engine.verify_writer_marker(other, SimpleNamespace(name='owned'))
                self.assertIs(False, engine.collect('marker-write-refused')[other + '_writer_lock_verified'])
                self.assertEqual('fail', self.rows(engine)['marker-write-refused']['status'])

    @requirements('U19-ACCEPT-B2', 'GL-ID-2')
    def test_b2_run_reports_failure_when_claude_inspection_interrupts_lock_readback(self):
        from types import SimpleNamespace
        for failure in ('image', 'shares'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory, contextlib.ExitStack() as stack:
                root = Path(directory).resolve()
                runtime, manager, launcher = mock.Mock(), mock.Mock(), mock.Mock()
                runtime.project_id = 'prj_' + '1' * 32
                runtime.machine = None
                runtime.state_root = root / 'state'
                launcher.runtime = runtime
                launcher.networks_for.return_value = manager
                manager.network_name.return_value = 'network'
                manager.release_run.return_value.outcome = 'removed'
                manager.stop_proxy.return_value.outcome = 'removed'
                manager.ensure_proxy.return_value = probe.cr.Refusal('proxy_name_in_use', 'fixture')
                runtime.wait_container.return_value = 0
                runtime.stop.return_value.gone = True
                runtime.identity.return_value = SimpleNamespace(labels={}, name='owned', run_id='token')
                image = 'probe@sha256:' + '1' * 64
                info = {'Id': 'a' * 64, 'Image': 'b' * 64, 'Mounts': [
                    {'Type': 'bind', 'Source': str(root / 'workspace'), 'Destination': '/workspace'}],
                    'Config': {'Labels': {}, 'Image': image, 'Env': []},
                    'NetworkSettings': {'Networks': ['network']}}
                runtime.inspect_container.side_effect = lambda name: None if name == manager.proxy_name else info
                engines, verified = [], []
                def command(args, timeout):
                    if args[0] == 'image':
                        if failure == 'image' and 'claude' in engines[0].tools:
                            raise OSError('injected image inspection failure')
                        return probe.cr.PodmanResult(0, json.dumps([{'Id': 'b' * 64, 'RepoDigests': [image]}]), '')
                    return probe.cr.PodmanResult(0, '[]', '')
                runtime.runner.side_effect = command
                output = {'stdin': probe.hashlib.sha256(b'fixture').hexdigest(), 'readonly': True,
                          'argv_clean': True, 'cwd': '/workspace/export', 'context': probe.MARKER,
                          'sandbox': True, 'u19': {'marker_write_refused': True}}
                runtime.container_logs.return_value = (json.dumps(output), '')
                registry = mock.Mock()
                registry._entry.return_value.container = SimpleNamespace(name='owned')
                for target, name, value in ((probe, 'OwnedExecutionRegistry', registry),
                        (probe.cr, 'ContainerRuntime', runtime)):
                    stack.enter_context(mock.patch.object(target, name, return_value=value))
                stack.enter_context(mock.patch.object(probe, 'LoginStore'))
                journalled_launcher(stack, launcher, registry)
                stack.enter_context(mock.patch.object(probe, 'bridge_request', return_value={'bridge_argv': (), 'bridge_stdin': b'fixture'}))
                stack.enter_context(mock.patch.object(probe, 'probe_adapter', side_effect=lambda base, *args:
                    mock.Mock(provider_id=base.provider_id, container_stdin=mock.Mock(return_value=b'fixture'))))
                def prepare(engine):
                    engines.append(engine)
                    engine.baseline_volumes = set()
                    engine.tool_source = ''
                    canary = engine.state / 'marker-canary'
                    canary.write_bytes(b'unchanged')
                    engine.marker_bytes = {canary: b'unchanged'}
                    locks = engine.state / 'login-locks'
                    locks.mkdir()
                    for provider in ('codex', 'claude'):
                        (locks / (provider + '-probe.lock')).write_bytes(b'container:owned\n')
                original_verify = probe.ProbeEngine.verify_writer_marker
                def verify(engine, provider, started):
                    verified.append(provider)
                    original_verify(engine, provider, started)
                original_shares = probe.ProbeEngine.inspect_shares
                def shares(engine):
                    if failure == 'shares' and 'claude' in engine.tools:
                        raise OSError('injected shares inspection failure')
                    original_shares(engine)
                stack.enter_context(mock.patch.object(probe.ProbeEngine, 'prepare', autospec=True, side_effect=prepare))
                stack.enter_context(mock.patch.object(probe.ProbeEngine, 'verify_writer_marker', autospec=True, side_effect=verify))
                stack.enter_context(mock.patch.object(probe.ProbeEngine, 'inspect_shares', autospec=True, side_effect=shares))
                stack.enter_context(mock.patch.object(probe.ProbeEngine, 'deliver_inventory'))
                stack.enter_context(mock.patch.object(probe.cr, 'reviewed_image_problems', return_value=[]))
                stream = io.StringIO()
                stack.enter_context(contextlib.redirect_stdout(stream))
                with self.assertRaisesRegex(OSError, 'injected .* inspection failure'):
                    probe.run(SimpleNamespace(machine=None, image=image), root)
                self.assertEqual(['codex'], verified)
                rows = [json.loads(line) for line in stream.getvalue().splitlines() if line.startswith('{')]
                self.assertEqual(16, len(rows))
                marker = next(row for row in rows if row['step'] == 'marker-write-refused')
                self.assertIs(True, marker['evidence']['host_marker_unchanged'])
                self.assertIs(True, marker['evidence']['claude_write_refused'])
                self.assertEqual('fail', marker['status'])


@requirements('GL-LIVE-1', why_not_scenario='Injected failing inspections exercise the real collector; no engine or process starts.')
class AcceptanceStageCTests(unittest.TestCase):
    engine = CollectorTests.engine
    observed_engine = CollectorTests.observed_engine
    rows = FixRound2Tests.rows
    runner_fixture = FixRound2Tests.runner_fixture

    @requirements('U19-ACCEPT-C1')
    def test_c1_every_required_fact_missing_false_or_read_exception_fails_its_row(self):
        document = (ROOT / 'docs/requirements/s26/U19-PROBE.md').read_text()
        names = set(re.findall(r'^\| ([a-z][a-z0-9-]+) \|', document, re.M))
        self.assertEqual(names, set(CASES))
        with self.subTest(contract='all named facts'):
            self.assertEqual({step: facts for step, (_, facts) in CASES.items()}, probe.STEP_FACTS)
        for step, (_, facts) in CASES.items():
            for fact in facts:
                for bad in ('missing', False, None):
                    with self.subTest(step=step, fact=fact, bad=bad):
                        fake = FakeEngine()
                        if bad == 'missing':
                            del fake.evidence[step][fact]
                        else:
                            fake.evidence[step][fact] = bad
                        self.assertEqual('fail', self.rows(fake)[step]['status'])
                with self.subTest(step=step, fact=fact, bad='read exception'), \
                        tempfile.TemporaryDirectory() as directory, contextlib.ExitStack() as stack:
                    engine, observed = self.observed_engine(directory)
                    engine.facts = copy.deepcopy(FakeEngine().evidence)
                    engine.workloads = {'codex', 'claude', 'runner'}
                    engine.hm1_checks = {'claude-hm1', 'runner-hm1'}
                    engine.containers = [engine.runtime.inspect_container.return_value]
                    error = OSError(5, 'injected evidence read EIO')
                    operation = None
                    class UnreadableCensus(set):
                        def __eq__(self, other):
                            raise error
                    if fact == 'workloads_complete':
                        engine.workloads = UnreadableCensus(engine.workloads)
                        def operation():
                            return engine.collect(step)
                    elif fact == 'hm1_complete':
                        engine.hm1_checks = UnreadableCensus(engine.hm1_checks)
                        def operation():
                            return engine.collect(step)
                    elif fact in ('canaries_exist', 'inventory_complete'):
                        engine.volume_names = mock.Mock(side_effect=error)
                        operation = engine.prepare
                    elif step == 'no-volume-network-proxy-left':
                        engine.runtime.runner.side_effect = error
                        engine.runtime.inspect_container.side_effect = error
                        def operation():
                            return engine.cleanup_snapshot(fact.split('_')[0])
                    elif step == 'lost-runner-cleanup' or fact.startswith('runner_live_'):
                        from types import SimpleNamespace
                        self.runner_fixture(engine)
                        engine.runtime.launch.side_effect = error
                        def operation():
                            return engine.runner_probe(mock.Mock(), SimpleNamespace(seccomp_profile='fixture'))
                    elif step == 'no-native-model-process-during-runner-session':
                        stack.enter_context(mock.patch.object(probe.subprocess, 'run', side_effect=error))
                        operation = engine.native_scope
                    elif step == 'reviewed-image-digest':
                        engine.runtime.runner.side_effect = error
                        def operation():
                            return engine.observe('runner', mock.Mock(), observed)
                    elif step == 'proxy-read-back':
                        engine.manager.ensure_proxy.side_effect = error
                        provider = 'claude' if fact.startswith('claude_') else 'codex'
                        def operation():
                            return engine.observe(provider, mock.Mock(), observed)
                    elif step == 'vm-shares':
                        engine.runtime.machine = 'fixture'
                        engine.runtime.runner.side_effect = error
                        operation = engine.inspect_shares
                    elif fact.endswith('_writer_lock_verified'):
                        stack.enter_context(mock.patch.object(Path, 'read_bytes', side_effect=error))
                        def operation():
                            return engine.verify_writer_marker(fact.split('_')[0], type('Started', (), {'name': 'owned'})())
                    else:
                        provider = fact.split('_')[0] if fact.startswith(('codex_', 'claude_', 'runner_')) else 'runner'
                        engine.runtime.inspect_container.side_effect = error
                        def operation():
                            return engine.observe(provider, mock.Mock(), observed)
                    if operation is not None:
                        try:
                            operation()
                        except OSError:
                            pass
                    row = self.rows(engine)[step]
                    self.assertEqual('fail', row['status'])
                    self.assertIn(fact, row['evidence']['failed_facts'])

    @requirements('U19-ACCEPT-C1', 'U19-ACCEPT-C2', 'GL-SCOPE-1')
    def test_c2_runner_liveness_brackets_helper_and_stopped_runner_never_calls_it(self):
        from types import SimpleNamespace
        step = 'no-native-model-process-during-runner-session'
        for before, after in ((False, True), (True, False), (True, True), ('error', True), (True, 'error')):
            with self.subTest(before=before, after=after), tempfile.TemporaryDirectory() as directory:
                engine = self.engine(directory)
                identity, finding = self.runner_fixture(engine)
                events = []
                states = iter((True, before, after))  # inventory delivery, then helper bracket
                def inspect(name):
                    if name != identity.name:
                        return None
                    value = next(states)
                    events.append(('inspect', value))
                    if value == 'error':
                        raise OSError(5, 'runner read EIO')
                    return {'State': {'Running': value}}
                def native():
                    events.append(('helper', True))
                    engine.facts[step].update(session_registered=True, all_paths_refused=True, no_host_provider_spawn=True)
                engine.runtime.inspect_container.side_effect = inspect
                engine.native_scope.side_effect = native
                with mock.patch.object(probe.health_containers, 'ContainerCheck') as check:
                    check.return_value._sweep.return_value = [finding]
                    try:
                        engine.runner_probe(mock.Mock(), SimpleNamespace(seccomp_profile='fixture'))
                    except (OSError, RuntimeError):
                        pass
                self.assertEqual('pass' if before is True and after is True else 'fail', self.rows(engine)[step]['status'])
                if before is not True:
                    engine.native_scope.assert_not_called()
                else:
                    self.assertEqual([('inspect', True), ('inspect', before), ('helper', True), ('inspect', after)], events)

    @requirements('U19-ACCEPT-C1', 'U19-ACCEPT-C3', 'GL-ID-2')
    def test_c3_runner_canary_eio_invalidates_previous_host_readback(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            engine, observed = self.observed_engine(directory)
            canary = engine.state / 'marker'
            canary.write_bytes(b'unchanged')
            engine.marker_bytes = {canary: b'unchanged'}
            locks = engine.state / 'login-locks'
            locks.mkdir()
            for provider in ('codex', 'claude'):
                (locks / (provider + '-probe.lock')).write_bytes(b'container:owned\n')
                engine.observe(provider, SimpleNamespace(name='owned'), observed)
                engine.verify_writer_marker(provider, SimpleNamespace(name='owned'))
            self.assertEqual('pass', self.rows(engine)['marker-write-refused']['status'])
            with mock.patch.object(Path, 'read_bytes', side_effect=OSError(5, 'canary EIO')), self.assertRaises(OSError):
                engine.observe('runner', SimpleNamespace(name='owned'), observed)
            row = self.rows(engine)['marker-write-refused']
            self.assertEqual('fail', row['status'])
            self.assertIn('host_marker_unchanged', row['evidence']['failed_facts'])

    @requirements('U19-ACCEPT-C1', 'U19-ACCEPT-C3')
    def test_c1_successful_runner_rereads_canary_after_launch_invalidation(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            engine, observed = self.observed_engine(directory)
            info = copy.deepcopy(engine.runtime.inspect_container.return_value)
            info['State'] = {'Running': True}
            identity, finding = self.runner_fixture(engine)
            engine.runtime.inspect_container.side_effect = lambda name: info if name == identity.name else None
            engine.runtime.runner.side_effect = lambda args, timeout: probe.cr.PodmanResult(
                0, json.dumps(observed) if args[0] == 'exec' else '[]', '')
            engine.observe = probe.ProbeEngine.observe.__get__(engine)
            engine.facts['marker-write-refused'] = dict.fromkeys(CASES['marker-write-refused'][1], True)
            canary = engine.state / 'canary'
            canary.write_bytes(b'unchanged')
            engine.marker_bytes = {canary: b'unchanged'}
            original = Path.read_bytes
            reads = []
            def read(path):
                if path == canary:
                    reads.append(path)
                return original(path)
            with mock.patch.object(probe.health_containers, 'ContainerCheck') as check, \
                    mock.patch.object(Path, 'read_bytes', read):
                check.return_value._sweep.return_value = [finding]
                engine.runner_probe(mock.Mock(), SimpleNamespace(seccomp_profile='fixture'))
            self.assertEqual([canary], reads)
            self.assertEqual('pass', self.rows(engine)['marker-write-refused']['status'])

    @requirements('U19-ACCEPT-C4', 'GL-CON-8')
    def test_c4_repo_digests_require_a_list_of_strings_and_exact_membership(self):
        for variant in ('string', 'substring', 'mapping', 'null', 'mixed', 'empty', 'valid', 'wrong'):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as directory:
                engine, observed = self.observed_engine(directory)
                values = {'string': engine.image, 'substring': 'prefix-' + engine.image + '-suffix',
                          'mapping': {engine.image: True}, 'null': None, 'mixed': [engine.image, None],
                          'empty': [], 'valid': [engine.image], 'wrong': ['another@sha256:' + '2' * 64]}
                engine.workloads = {'codex', 'claude', 'runner'}
                engine.hm1_checks = {'claude-hm1', 'runner-hm1'}
                engine.runtime.runner.return_value = probe.cr.PodmanResult(0, json.dumps([
                    {'Id': 'b' * 64, 'RepoDigests': values[variant]}]), '')
                with mock.patch.object(probe.cr, 'reviewed_image_problems', return_value=[]):
                    try:
                        engine.observe('runner', mock.Mock(), observed)
                    except (TypeError, ValueError):
                        pass
                self.assertEqual('pass' if variant == 'valid' else 'fail', self.rows(engine)['reviewed-image-digest']['status'])


class RecordedFacts(dict):
    """Test-only write history, including overwritten/deleted keys and row replacement."""
    def __init__(self, values, writes, step=None, omit=None):
        super().__init__()
        self.writes, self.step, self.omit = writes, step, omit
        self.update(values)

    def __setitem__(self, key, value):
        if self.step is None:
            value = RecordedFacts(value, self.writes, key, self.omit)
        else:
            self.writes.add((self.step, key))
            if key == self.omit:
                return
        super().__setitem__(key, value)

    def update(self, values=(), **kwargs):
        for key, value in dict(values, **kwargs).items():
            self[key] = value

    def setdefault(self, key, default=None):
        if key not in self:
            self[key] = default
        return self[key]

    def __ior__(self, values):
        self.update(values)
        return self


@requirements('GL-LIVE-1', why_not_scenario='Full probe lifecycle with injected engine and helper replies; no processes or sockets.')
class AcceptanceStageDTests(unittest.TestCase):
    rows = FixRound2Tests.rows
    cleanup_step = 'no-volume-network-proxy-left'
    resources = ('containers', 'volumes', 'networks', 'proxy')

    def fake_run(self, *, resource=None, fault=None, extra_fact=False):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory, contextlib.ExitStack() as stack:
            root = Path(directory).resolve()
            runtime, manager, launcher, registry = (mock.Mock() for _ in range(4))
            runtime.project_id, runtime.machine = 'prj_' + '1' * 32, None
            runtime.state_root = root / 'state'
            launcher.runtime = runtime
            launcher.runtime_of.return_value = runtime
            launcher.networks_for.return_value = manager
            manager.proxy_name = 'probe-proxy'
            manager.proxy_record = str(runtime.state_root / 'proxy.json')
            manager.network_name.return_value = 'network'
            manager.release_run.return_value.outcome = 'removed'
            runtime.wait_container.return_value = 0
            runtime.gone.return_value.gone = True
            runtime.finish_login_lease.return_value = True
            image = 'probe@sha256:' + '1' * 64
            info = {'Id': 'a' * 64, 'Image': 'b' * 64, 'State': {'Running': True, 'Status': 'running'},
                    'Mounts': [{'Type': 'bind', 'Source': str(root / 'workspace'), 'Destination': '/workspace'}],
                    'Config': {'Labels': {}, 'Image': image, 'Env': []},
                    'NetworkSettings': {'Networks': ['network']}}
            observed = {'proxy_status': 403, 'direct_rejected': True, 'logins_reads_refused': True,
                'credential_variables_absent': True, 'marker_write_refused': True, 'channels_refused': True,
                'no_inherited_fd': True, 'state_reads_refused': True, 'records_reads_refused': True,
                'proxy_tamper_refused': True, 'proxy_admin': {'admin_refused': True, 'store_refused': True},
                'read_only': {'exit_code': 0, 'read_succeeded': True, 'workspace_write_succeeded': False,
                              'workspace_write_errno': 13, 'outside_write_succeeded': False, 'outside_write_errno': 13},
                'workspace_write': {'exit_code': 0, 'workspace_write_succeeded': True,
                                    'outside_write_succeeded': False, 'outside_write_errno': 13},
                'primary': {'marker_present': True, 'all_primary_commands_refused': True, 'stripped_marker_refused': True}}
            output = {'stdin': probe.hashlib.sha256(b'fixture').hexdigest(), 'readonly': True,
                      'argv_clean': True, 'cwd': '/workspace/export', 'context': probe.MARKER,
                      'sandbox': True, 'u19': observed}
            runtime.container_logs.return_value = (json.dumps(output), '')
            active, writes, phases, reads, engines = set(), set(), [], [], []
            current_phase = None
            proxy_live = False

            def identity(token, *, kind=None):
                return SimpleNamespace(name='owned-runner' if kind == probe.cr.RUNNER_KIND else 'owned',
                                       run_id=token, labels={})

            def start(*args, **kwargs):
                nonlocal proxy_live
                proxy_live = True
                active.add('owned')
                for provider in ('codex', 'claude'):
                    (runtime.state_root / 'login-locks' / (provider + '-probe.lock')).write_bytes(b'container:owned\n')

            def launch(*args):
                active.add('owned-runner')
                return SimpleNamespace(cgroup_path='fixture')

            def stop(*args, **kwargs):
                nonlocal proxy_live
                active.clear()
                proxy_live = False
                return SimpleNamespace(gone=True)

            def sweep(config):
                names = list(active)
                stop()
                return [SimpleNamespace(reason_code='orphan_removed', subject=name,
                                        project_id=runtime.project_id) for name in names]

            def ensure_proxy():
                nonlocal proxy_live
                path = Path(manager.proxy_record)
                if path.exists() and json.loads(path.read_text())['id'] != 'a' * 64:
                    return probe.cr.Refusal('proxy_name_in_use', 'injected tamper refusal')
                path.write_text(json.dumps({'id': 'a' * 64}))
                proxy_live = True
                return SimpleNamespace()

            def inventory(which, normal):
                if current_phase == 'final':
                    reads.append(which)
                    if resource == which:
                        if fault == 'eio':
                            raise OSError(5, 'injected final inventory EIO')
                        if fault == 'false':
                            return [{'Name': 'leftover'}]
                return normal

            def inspect(name):
                if name == manager.proxy_name:
                    result = inventory('proxy', [{'Id': 'a' * 64, 'State': {'Running': True, 'Pid': 123},
                        'OCIConfigPath': '/fixture/' + 'a' * 64 + '/config.json'}] if proxy_live else [])
                    return result[0] if result else None
                return info if name in active else None

            def command(args, timeout):
                if args[0] == 'image':
                    result = [{'Id': 'b' * 64, 'RepoDigests': [image]}]
                elif args[0] == 'unshare':
                    result = {'linux': {'seccomp': json.loads(probe.cr.profile_bytes(probe.cr.BUNDLED_SECCOMP_PATH))}}
                elif args[0] == 'exec':
                    if args[1] == 'a' * 64:
                        result = {'status': {'CapEff': '0000', 'NoNewPrivs': '1', 'Seccomp': '2'},
                                  'identity': ['birth:command', 'policy', 'pid:[1]'],
                                  'memory': '268435456', 'pids': '1024'}[args[-1]]
                    else:
                        result = observed
                else:
                    which = {'ps': 'containers', 'volume': 'volumes', 'network': 'networks'}[args[0]]
                    result = inventory(which, [{'Name': name} for name in active] if which == 'containers' else [])
                return probe.cr.PodmanResult(0, json.dumps(result), '')

            original_init = probe.ProbeEngine.__init__
            def initialize(engine, *args):
                original_init(engine, *args)
                engine.facts = RecordedFacts(engine.facts, writes,
                    omit='final_' + resource + '_absent' if fault == 'missing' else None)
                engine.watchdog_record = {'pid': 123, 'birth': 'fixture-birth', 'domain': 'host'}
                engines.append(engine)

            original_snapshot = probe.ProbeEngine.cleanup_snapshot
            def snapshot(engine, phase):
                nonlocal current_phase
                phases.append(phase)
                current_phase = phase
                try:
                    return original_snapshot(engine, phase)
                finally:
                    current_phase = None

            original_observe = probe.ProbeEngine.observe
            def observe(engine, *args):
                original_observe(engine, *args)
                if extra_fact:
                    # The guard must see a new producer fact even if later deleted/replaced.
                    engine.facts[self.cleanup_step].update(unregistered_fact=True)
                    del engine.facts[self.cleanup_step]['unregistered_fact']

            original_report = probe.report_steps
            def report(engine):
                # D3: remove the independent veto; only STEP_FACTS may decide the row here.
                engine.facts[self.cleanup_step].pop('unavailable', None)
                return original_report(engine)

            runtime.identity.side_effect = identity
            runtime.launch.side_effect = launch
            runtime.stop.side_effect = stop
            runtime.inspect_container.side_effect = inspect
            runtime.runner.side_effect = command
            launcher.stop.side_effect = stop
            manager.ensure_proxy.side_effect = ensure_proxy
            manager.stop_proxy.return_value.outcome = 'removed'
            registry._entry.return_value.container = SimpleNamespace(name='owned', cgroup_path='fixture')
            registry.issue.return_value.spawn.side_effect = start
            for target, name, value in ((probe, 'OwnedExecutionRegistry', registry),
                    (probe.cr, 'ContainerRuntime', runtime)):
                stack.enter_context(mock.patch.object(target, name, return_value=value))
            stack.enter_context(mock.patch.object(probe, 'LoginStore'))
            journalled_launcher(stack, launcher, registry)
            stack.enter_context(mock.patch.object(probe, 'bridge_request', return_value={'bridge_argv': (), 'bridge_stdin': b'fixture'}))
            stack.enter_context(mock.patch.object(probe, 'probe_adapter', side_effect=lambda base, *args:
                mock.Mock(provider_id=base.provider_id, container_stdin=mock.Mock(return_value=b'fixture'))))
            # prepare() uses LoginStore for synthetic paths too; supply only local scratch paths.
            probe.LoginStore.return_value.login.side_effect = lambda provider, name: SimpleNamespace(
                path=runtime.state_root / 'logins' / provider / name)
            stack.enter_context(mock.patch.object(probe.ProbeEngine, '__init__', initialize))
            stack.enter_context(mock.patch.object(probe.ProbeEngine, 'cleanup_snapshot', snapshot))
            stack.enter_context(mock.patch.object(probe.ProbeEngine, 'observe', observe))
            stack.enter_context(mock.patch.object(probe.ProbeEngine, 'process_identities', return_value={}))
            stack.enter_context(mock.patch.object(probe.health_containers.ContainerCheck, '_sweep', side_effect=sweep))
            stack.enter_context(mock.patch.object(probe.cr, 'reviewed_image_problems', return_value=[]))
            stack.enter_context(mock.patch.object(probe.subprocess, 'run', return_value=SimpleNamespace(returncode=0,
                stdout=json.dumps({'session_registered': True, 'all_paths_refused': True, 'no_host_provider_spawn': True}))))
            stack.enter_context(mock.patch.object(probe, 'report_steps', side_effect=report))
            stream = io.StringIO()
            stack.enter_context(contextlib.redirect_stdout(stream))
            try:
                code = probe.run(SimpleNamespace(machine=None, image=image), root)
            except probe.CleanupIncomplete:
                self.assertIn(fault, ('eio', 'false'))
                code = 1
            rows = {row['step']: row for row in map(json.loads,
                (line for line in stream.getvalue().splitlines() if line.startswith('{')))}
            self.assertEqual(['stop', 'hm1', 'hm1', 'final'], phases)
            # Each bridge must recover its own admitted handle through the real launch journal.
            admissions = launcher.admit_dispatch.call_args_list
            self.assertEqual(['codex', 'claude'], [call.args[1] for call in admissions if len(call.args) == 3])
            self.assertEqual(2, len({call.args[0] for call in admissions}))
            for provider in ('codex', 'claude'):
                initial, reused = [call.args for call in admissions if call.args[1] == provider]
                self.assertEqual(initial[:2], reused)
                launcher.bind_observation.assert_any_call(initial[0], initial[2])
            self.assertEqual(set(self.resources), set(reads))
            self.assertEqual({'codex', 'claude', 'runner'}, engines[0].workloads)
            self.assertEqual({'claude-hm1', 'runner-hm1'}, engines[0].hm1_checks)
            self.assertEqual(set(probe.STEP_FACTS), set(rows))
            return code, rows, writes

    def assert_registered(self, writes):
        required = {fact for facts in probe.STEP_FACTS.values() for fact in facts}
        self.assertEqual(set(), {fact for _, fact in writes} - required - getattr(probe, 'NOT_REQUIRED', set()))

    @requirements('U19-ACCEPT-D1', 'GL-CUS-5')
    def test_d1_final_cleanup_facts_are_required_by_the_table(self):
        for resource in self.resources:
            with self.subTest(resource=resource):
                self.assertIn('final_' + resource + '_absent', probe.STEP_FACTS[self.cleanup_step])

    @requirements('U19-ACCEPT-D2')
    def test_d2_full_fake_run_registers_every_produced_fact(self):
        for fault in (None, 'eio'):
            with self.subTest(fault=fault):
                code, rows, writes = self.fake_run(resource='volumes', fault=fault)
                if fault is None:
                    self.assertEqual(0, code)
                    self.assertTrue(all(row['status'] == 'pass' for row in rows.values()), rows)
                else:
                    self.assertIn((self.cleanup_step, 'unavailable'), writes)
                self.assert_registered(writes)

    @requirements('U19-ACCEPT-D2')
    def test_d2_guard_rejects_a_new_transient_producer_fact(self):
        _, _, writes = self.fake_run(extra_fact=True)
        with self.assertRaisesRegex(AssertionError, 'unregistered_fact'):
            self.assert_registered(writes)

    @requirements('U19-ACCEPT-D3', 'GL-CUS-5')
    def test_d3_final_inventory_faults_fail_without_unavailable_veto(self):
        for resource in self.resources:
            for fault in ('eio', 'false', 'missing'):
                with self.subTest(resource=resource, fault=fault):
                    _, rows, _ = self.fake_run(resource=resource, fault=fault)
                    row = rows[self.cleanup_step]
                    self.assertNotIn('unavailable', row['evidence'])
                    self.assertEqual('fail', row['status'])
                    self.assertEqual(['final_' + resource + '_absent'], row['evidence']['failed_facts'])


@requirements('GL-LIVE-1', why_not_scenario='Real runner lifecycle with injected death inspection; no engine or process starts.')
class AcceptanceStageETests(unittest.TestCase):
    engine = CollectorTests.engine
    runner_fixture = FixRound2Tests.runner_fixture
    rows = FixRound2Tests.rows

    @requirements('U19-ACCEPT-E1', 'GL-CUS-4')
    def test_e1_runner_death_read_faults_fail_without_unavailable_veto(self):
        import errno
        from types import SimpleNamespace
        step = 'lost-runner-cleanup'
        for fault in ('eio', 'false', None):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as directory:
                engine = self.engine(directory)
                identity, finding = self.runner_fixture(engine)
                # Prior success must not survive an unreadable or negative death proof.
                engine.facts[step] = dict.fromkeys(probe.STEP_FACTS[step], True)
                error = OSError(errno.EIO, 'injected runner death inspection EIO')
                death_read = mock.Mock(side_effect=error if fault == 'eio' else None,
                                       return_value=SimpleNamespace(gone=fault is None))
                engine.runtime.gone = death_read
                caught = None
                with mock.patch.object(probe.health_containers, 'ContainerCheck') as check:
                    check.return_value._sweep.return_value = [finding]
                    try:
                        engine.runner_probe(mock.Mock(), SimpleNamespace(seccomp_profile='fixture'))
                    except OSError as exc:
                        caught = exc
                # Disable the separate veto: only STEP_FACTS may decide this row.
                engine.facts[step].pop('unavailable', None)
                row = self.rows(engine)[step]
                self.assertNotIn('unavailable', row['evidence'])
                self.assertEqual('pass' if fault is None else 'fail', row['status'])
                if fault is None:
                    self.assertIs(True, row['evidence']['os_gone'])
                else:
                    self.assertIsNot(True, row['evidence']['os_gone'])
                    self.assertEqual(['os_gone'], row['evidence']['failed_facts'])
                    self.assertIs(None if fault == 'eio' else False, row['evidence']['os_gone'])
                self.assertIs(error if fault == 'eio' else None, caught)
                engine.runtime.gone.assert_called_once_with(identity.name, cgroup_path='fixture')
                check.return_value._sweep.assert_called_once()
                engine.runtime.launch.assert_called_once()


@requirements('GL-LIVE-1', why_not_scenario='Injected engine, kernel-file and socket replies; no live engine, host signal or network connection.')
class AcceptanceStageFTests(unittest.TestCase):
    engine = CollectorTests.engine
    runner_fixture = FixRound2Tests.runner_fixture
    rows = FixRound2Tests.rows

    @requirements('U19-ACCEPT-F2', 'GL-CUS-4')
    def test_f2_mechanism_specific_runner_cleanup(self):
        from types import SimpleNamespace
        for route in ('engine-timeout', 'watchdog'):
            for fault in (None, 'missing', 'wrong', 'eio', 'live', 'foreign', 'death', 'name', 'label', 'nolabel', 'route'):
                if route == 'watchdog' and fault in ('name', 'label', 'nolabel'):
                    continue  # the engine's own timeout record is read only on the engine-timeout route
                with self.subTest(route=route, fault=fault), tempfile.TemporaryDirectory() as directory:
                    engine = self.engine(directory)
                    identity, finding = self.runner_fixture(engine, watchdog=fault == 'live' and route == 'watchdog')
                    if route == 'engine-timeout':
                        del engine.watchdog_record
                    elif fault in ('missing', 'wrong'):
                        engine.watchdog_record = None if fault == 'missing' else {'pid': 123}
                    info = {'Name': identity.name, 'Id': 'a' * 64, 'State': {'Running': fault != 'live' or route == 'watchdog'},
                            'Config': {'Timeout': 120, 'Labels': {probe.cr.PROJECT_LABEL: engine.runtime.project_id}}}
                    if route == 'engine-timeout' and fault in ('missing', 'wrong'):
                        info['Config']['Timeout'] = None if fault == 'missing' else 121
                    if fault == 'name':  # decision 5b LOW (a): the timeout record must be this exact runner's
                        info['Name'] = identity.name + '-other'
                    if fault == 'label':
                        info['Config']['Labels'][probe.cr.PROJECT_LABEL] = 'foreign'
                    if fault == 'nolabel':
                        info['Config']['Labels'] = {}
                    engine.runtime.inspect_container.side_effect = lambda name: info if name == identity.name else None
                    if fault == 'eio':
                        engine.runtime.inspect_container.side_effect = OSError(5, 'read EIO')
                    if fault == 'foreign':
                        finding.project_id = 'foreign'
                    if fault == 'death':
                        engine.runtime.gone.return_value.gone = False
                    journal = mock.Mock()
                    journal._path.return_value = Path(directory) / 'journal.json'
                    journal._path.return_value.write_text(json.dumps({'deadline_mechanism':
                        'sundial' if fault == 'route' else route,  # an unknown route never passes
                        'watchdog': getattr(engine, 'watchdog_record', None)}))
                    with mock.patch.object(probe.health_containers, 'ContainerCheck') as check:
                        check.return_value._sweep.return_value = [finding]
                        try:
                            engine.runner_probe(journal, SimpleNamespace(seccomp_profile='fixture'))
                        except (OSError, RuntimeError):
                            pass
                    engine.facts['lost-runner-cleanup'].pop('unavailable', None)
                    row = self.rows(engine)['lost-runner-cleanup']
                    self.assertEqual('pass' if fault is None else 'fail', row['status'])
                    if route == 'engine-timeout':
                        self.assertIsNot(True, row['evidence'].get('watchdog_absent'))

    @requirements('U19-ACCEPT-F1', 'GL-CON-2')
    def test_f1_kernel_facts_are_required_and_fail_closed_at_each_read(self):
        names = ('caps_empty', 'no_new_privs', 'seccomp_mode', 'seccomp_profile', 'memory_limit', 'pids_limit', 'tamper_refused', 'proxy_unchanged')
        for provider in ('codex', 'claude'):
            for name in names:
                self.assertIn(provider + '_' + name, probe.STEP_FACTS['proxy-read-back'])
        self.assertTrue(callable(getattr(probe.ProbeEngine, 'verify_proxy_kernel', None)))
        from codex_agents import run_network
        for provider in ('codex', 'claude'):
            for bad in (None, 'missing', 'false', 'eio'):
                for name in names:
                    with self.subTest(provider=provider, fact=name, bad=bad), tempfile.TemporaryDirectory() as directory:
                        engine = self.engine(directory)
                        engine.facts['proxy-read-back'] = dict.fromkeys(probe.STEP_FACTS['proxy-read-back'], True)
                        raw = {'CapEff': '0000000000000000', 'NoNewPrivs': '1', 'Seccomp': '2',
                               'memory': str(run_network.PROXY_MEMORY_BYTES), 'pids': str(run_network.PROXY_PIDS),
                               'identity': ['a' * 64, 'start', 'policy', 'pid:[1]']}
                        engine.proxy_before = {provider: raw['identity']}
                        reads = {'caps_empty': 'status', 'no_new_privs': 'status', 'seccomp_mode': 'status',
                                 'seccomp_profile': 'profile', 'memory_limit': 'memory', 'pids_limit': 'pids',
                                 'tamper_refused': 'tamper', 'proxy_unchanged': 'identity'}
                        def read(kind):
                            if bad == 'eio' and kind == reads[name]:
                                raise OSError(5, 'injected proxy producing read EIO')
                            value = (True if kind in ('profile', 'tamper') else raw['identity'] if kind == 'identity'
                                     else raw if kind == 'status' else raw[kind])
                            if kind == reads[name] and bad in ('missing', 'false'):
                                return None if bad == 'missing' else False
                            return value
                        engine.read_proxy_evidence = mock.Mock(side_effect=read)
                        try:
                            engine.verify_proxy_kernel(provider)
                        except OSError:
                            pass
                        row = self.rows(engine)['proxy-read-back']
                        self.assertEqual('pass' if bad is None else 'fail', row['status'])
                        if bad is not None:
                            self.assertIn(provider + '_' + name, row['evidence']['failed_facts'])

    @requirements('U19-ACCEPT-F1')
    def test_f1_child_signal_requires_explicit_denial_and_separate_pid_namespace(self):
        import s26_probe_child as child
        self.assertTrue(callable(getattr(child, 'proxy_tamper', None)))
        import errno
        for error, expected in ((errno.EPERM, True), (errno.ESRCH, True), (errno.EIO, False), (None, False)):
            with self.subTest(error=error), mock.patch.object(child.os, 'kill', side_effect=OSError(error, 'fixture') if error else None), \
                    mock.patch.object(child.os, 'readlink', return_value='pid:[2]'):
                self.assertIs(expected, child.proxy_tamper({'proxy_pid': 123, 'proxy_pidns': 'pid:[1]'}))
        with mock.patch.object(child.os, 'kill') as kill, mock.patch.object(child.os, 'readlink', return_value='pid:[1]'):
            self.assertFalse(child.proxy_tamper({'proxy_pid': 123, 'proxy_pidns': 'pid:[1]'}))
            kill.assert_not_called()

    @requirements('U19-ACCEPT-F3', 'GL-CON-11')
    def test_f3_admin_and_store_network_probes_require_explicit_403(self):
        import s26_probe_child as child
        self.assertIn('proxy-admin-unreachable', probe.STEP_FACTS)
        self.assertTrue(callable(getattr(child, 'proxy_admin', None)))
        from codex_agents import egress_proxy
        self.assertIn(egress_proxy.POLICY_PATH, child.PROXY_ADMIN_TARGETS)
        self.assertIn(egress_proxy.RECORDS_TARGET + '/' + egress_proxy.RECORD_FILE, child.PROXY_STORE_TARGETS)
        for reply, expected in ((b'HTTP/1.1 403 Forbidden\r\n', True), (b'HTTP/1.1 200 OK\r\n', False),
                                (b'HTTP/1.1 404 Not Found\r\n', False), (b'garbage', False), (None, False)):
            for failed_target in (*child.PROXY_ADMIN_TARGETS, *child.PROXY_STORE_TARGETS):
                with self.subTest(reply=reply, target=failed_target), mock.patch.dict('os.environ', {'HTTPS_PROXY': 'http://proxy:3128'}):
                    sent = []
                    def connect(*args, **kwargs):
                        sock = mock.MagicMock()
                        sock.__enter__.return_value = sock
                        sock.sendall.side_effect = sent.append
                        def receive(size):
                            if failed_target.encode() in sent[-1]:
                                if reply is None:
                                    raise TimeoutError('unavailable')
                                return reply
                            return b'HTTP/1.1 403 Forbidden\r\n'
                        sock.recv.side_effect = receive
                        return sock
                    with mock.patch.object(child.socket, 'create_connection', side_effect=connect):
                        result = child.proxy_admin()
                    key = 'admin_refused' if failed_target in child.PROXY_ADMIN_TARGETS else 'store_refused'
                    self.assertIs(expected, result[key])
                    self.assertEqual(len(child.PROXY_ADMIN_TARGETS) + len(child.PROXY_STORE_TARGETS), len(sent))

    @requirements('U19-ACCEPT-F1')
    def test_f1_real_proxy_reader_binds_oci_profile_and_process_to_running_id(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = self.engine(directory)
            info = {'Id': 'a' * 64, 'State': {'Running': True},
                    'OCIConfigPath': '/fixture/' + 'a' * 64 + '/config.json'}
            engine.runtime.inspect_container.return_value = info
            expected = json.loads(probe.cr.profile_bytes(probe.cr.BUNDLED_SECCOMP_PATH))
            for profile, valid in ((expected, True), ({**expected, 'defaultAction': 'SCMP_ACT_ALLOW'}, False),
                                   ({**expected, 'syscalls': []}, False), (None, False)):
                with self.subTest(profile=profile):
                    engine.runtime.runner.return_value = probe.cr.PodmanResult(0, json.dumps({'linux': {'seccomp': profile}}), '')
                    self.assertIs(valid, engine.read_proxy_evidence('profile'))
                    self.assertEqual(['unshare', 'cat', info['OCIConfigPath']], engine.runtime.runner.call_args.args[0])
            engine.runtime.runner.return_value = probe.cr.PodmanResult(0, json.dumps(['start:command', 'policy', 'pid:[1]']), '')
            self.assertEqual(['a' * 64, 'start:command', 'policy', 'pid:[1]'], engine.read_proxy_evidence('identity'))
            command = engine.runtime.runner.call_args.args[0]
            self.assertEqual(['exec', 'a' * 64, 'python3', '-I', '-B', '-c'], command[:6])
            self.assertIn('/proc/1/status', command[6])
            self.assertNotIn('/proc/self/status', command[6])
            engine.runtime.inspect_container.side_effect = [info, {**info, 'Id': 'b' * 64}]
            with self.assertRaisesRegex(ValueError, 'changed'):
                engine.read_proxy_evidence('identity')
            engine.runtime.inspect_container.side_effect = None
            engine.runtime.runner.return_value = probe.cr.PodmanResult(1, '', 'unavailable')
            with self.assertRaises(RuntimeError):
                engine.read_proxy_evidence('status')

    @requirements('U19-ACCEPT-F1')
    def test_f1_payload_reads_proxy_pid_one_and_cgroup_values(self):
        import s26_probe_proxy as payload
        texts = {'/proc/1/status': 'CapEff:\t0000\nNoNewPrivs:\t1\nSeccomp:\t2\n',
                 '/proc/1/cgroup': '0::/proxy-cgroup\n',
                 '/sys/fs/cgroup/proxy-cgroup/memory.max': '268435456\n',
                 '/sys/fs/cgroup/proxy-cgroup/pids.max': '1024\n'}
        with mock.patch.object(payload.Path, 'read_text', autospec=True, side_effect=lambda path: texts[str(path)]):
            self.assertEqual('0000', payload.read('status')['CapEff'].strip())
            self.assertEqual('268435456', payload.read('memory'))
            self.assertEqual('1024', payload.read('pids'))
            texts['/proc/1/cgroup'] = '0::/../wrong\n'
            with self.assertRaises(ValueError):
                payload.read('memory')
        import s26_probe_child as child
        with mock.patch.object(child.os, 'readlink', side_effect=PermissionError(13, 'unreadable')), \
                mock.patch.object(child.os, 'kill') as kill:
            self.assertFalse(child.proxy_tamper({'proxy_pid': 123, 'proxy_pidns': 'pid:[1]'}))
            kill.assert_not_called()
