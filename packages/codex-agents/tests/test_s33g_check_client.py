"""TERM-15: catalogue-driven client diagnostics; no subprocess or socket is opened."""
import importlib
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from tests import support  # noqa: F401 -- bootstrap package path
from tests import golive_native_paths
from test_framework import requirements


class ClientCheckTests(unittest.TestCase):
    def api(self):
        return importlib.import_module('codex_agents.client_check')

    def context(self, version='1.8.0', checks=None):
        adapter = SimpleNamespace(check_client=mock.Mock(return_value={
            'version': version, 'checks': checks if checks is not None else {
                name: True for name in ('launch', 'result_schema', 'containment', 'frames')}}))
        registry = SimpleNamespace(providers={'third': {'enabled': True}}, adapters={'third': adapter})
        catalogue = SimpleNamespace(provider_policy={'third': {
            'label': 'Third client', 'reviewed_client_range': '>=1.0.0,<1.10.0'}})
        return registry, catalogue

    @requirements('S33G-RANGE')
    def test_outside_top_inside_unknown_and_numeric_boundaries(self):
        api = self.api()
        for version, expected in [('1.10.0', 'outside'), ('0.9.0', 'outside'),
                                  ('1.9.12', 'top'), ('1.8.99', 'reviewed'), (None, 'unknown'),
                                  ('garbage', 'unknown')]:
            with self.subTest(version=version):
                row = api.range_status(version, '>=1.0.0,<1.10.0')
                self.assertEqual(row['status'], expected)
                if expected == 'outside':
                    self.assertIn('COCOLO patch', row['message'])
                if expected == 'top':
                    self.assertIn('top', row['message'])
        self.assertEqual(api.range_status('1.2.2', '>=1.0.0,<1.2.3')['status'], 'top')
        self.assertEqual(api.range_status('1.2.3', '<=1.2.3')['status'], 'top')

    @requirements('S33G-CHECK')
    def test_all_checks_run_through_third_adapter_and_fail_closed(self):
        api = self.api()
        for broken in (None, 'launch', 'result_schema', 'containment', 'frames'):
            checks = {name: name != broken for name in api.CHECKS}
            context = self.context(checks=checks)
            with mock.patch.object(api, 'installed_context', return_value=context):
                report = api.check_clients(deadline_ms=2000)
            row = report['clients'][0]
            context[0].adapters['third'].check_client.assert_called_once()
            self.assertLessEqual(context[0].adapters['third'].check_client.call_args.kwargs['deadline_ms'], 2000)
            self.assertEqual(row['safe'], broken is None)
            self.assertEqual({c['name'] for c in row['checks']}, set(api.CHECKS))
            if broken:
                self.assertIn('failed', row['message'])
        for bad in ({}, {'launch': 'yes'}, {name: True for name in api.CHECKS} | {'frames': 1}):
            with mock.patch.object(api, 'installed_context', return_value=self.context(checks=bad)):
                self.assertFalse(api.check_clients()['clients'][0]['safe'])

    @requirements('S33G-CHECK')
    def test_adapter_errors_and_outside_version_cannot_claim_safe(self):
        api = self.api()
        for error in (TimeoutError('private /path token'), RuntimeError('secret')):
            context = self.context()
            context[0].adapters['third'].check_client.side_effect = error
            with mock.patch.object(api, 'installed_context', return_value=context):
                row = api.check_clients()['clients'][0]
            self.assertFalse(row['safe'])
            self.assertNotIn('private', json.dumps(row))
            self.assertNotIn('secret', json.dumps(row))
        with mock.patch.object(api, 'installed_context', return_value=self.context(version='2.0.0')):
            row = api.check_clients()['clients'][0]
        self.assertFalse(row['safe'])
        self.assertTrue(all(c['status'] == 'passed' for c in row['checks']))

    @requirements('S33G-READ')
    def test_read_scope_returns_recorded_checks_without_executing_client(self):
        api = self.api()
        from codex_agents import core_api
        context = self.context(version='1.10.0')
        with tempfile.TemporaryDirectory() as directory:
            records = Path(directory)
            (records / 'client-check.json').write_text(json.dumps({'clients': [
                {'provider': 'third', 'version': '1.10.0', 'checks': []}]}))
            service = core_api.CoreService(records, records / 'NEVER.sock')
            token = core_api._mint_token(records, 'read')
            client = core_api.in_process(service, token)
            client.call('initialize', {'protocol': '1.0'})
            with mock.patch.object(api, 'installed_context', return_value=context):
                row = client.call('clients.get')['clients'][0]
            self.assertEqual(row['range']['status'], 'outside')
            self.assertFalse(row['safe'])
            context[0].adapters['third'].check_client.assert_not_called()
            self.assertEqual(client.call('schema.get')['methods']['clients.get']['scope'], 'read')
            self.assertEqual(client.call('clients.get').get('trial_enabled'), False)

    @requirements('S33G-OWNER')
    def test_cli_owner_gate_precedes_adapter_execution(self):
        api = self.api()
        import cli
        with mock.patch.object(api, 'check_clients') as run, mock.patch.object(api, 'owner_terminal', return_value=False):
            with mock.patch('sys.argv', ['cli.py', 'check-client', '--records', '/unused']):
                with mock.patch('sys.stdout'):
                    self.assertEqual(cli.main(), 2)
            run.assert_not_called()

    @requirements('S33G-CHECK')
    def test_builtin_adapter_probe_uses_production_fences_with_fake_child(self):
        api = self.api()
        from codex_agents.adapters import installed_adapters
        from codex_agents import bridge, providers
        for adapter in installed_adapters().values():
            with self.subTest(provider=adapter.provider_id):
                with mock.patch.object(providers, 'resolve_client', return_value=('/fake/client', 'a'*64)), \
                     mock.patch.object(providers, 'read_client_version', return_value='1.0.0'), \
                     mock.patch.object(api, 'run_probe', return_value={'launch': True, 'result_schema': True,
                                                                      'containment': True, 'frames': True}) as probe:
                    result = adapter.check_client(deadline_ms=1000)
                self.assertEqual(result['version'], '1.0.0')
                self.assertTrue(all(result['checks'].values()))
                probe.assert_called_once()
                self.assertTrue(callable(bridge.run_child))

    @requirements('S33G-CHECK')
    def test_production_probe_uses_real_schema_argv_and_frame_fences_with_fake_process(self):
        golive_native_paths.sessions_root(self)  # never the developer's real owner state (fresh CI runners have none)
        golive_native_paths.account_home(self)  # nor the developer's ~/.codex (fresh CI runners have none)
        api = self.api()
        from codex_agents import bridge
        from codex_agents.adapters import installed_adapters
        from codex_agents.contracts import result_preflight
        for adapter in installed_adapters().values():
            def fake_child(argv, **kwargs):
                model = argv[argv.index('--model')+1] if '--model' in argv else argv[argv.index('-m')+1]
                result = result_preflight(captured['assignment'])['template']
                result['summary'] = 'Marker read'
                result['evidence'][0].update(reference='marker.txt', details='CLIENT_CHECK_OK')
                on_frame = kwargs['on_frame']
                if '--json-schema' in argv:
                    self.assertIn('--strict-mcp-config', argv)
                    self.assertEqual(argv[argv.index('--tools')+1], 'Read,Glob,Grep')
                    on_frame({'type': 'system', 'subtype': 'init', 'model': model, 'apiKeySource': 'none',
                        'plugins': [], 'mcp_servers': [], 'tools': ['Read', 'Glob', 'Grep', 'StructuredOutput'],
                        'claude_code_version': '2.1.311', 'permissionMode': 'dontAsk'})
                    on_frame({'type': 'result', 'subtype': 'success', 'is_error': False, 'structured_output': result})
                else:
                    self.assertIn('--ignore-user-config', argv)
                    self.assertEqual(argv[argv.index('-s')+1], 'read-only')
                    Path(argv[argv.index('-o')+1]).write_text(json.dumps(result))
                    on_frame({'type': 'turn.completed', 'model': model, 'usage': {}})
                return {'returncode': 0, 'abort': None}
            captured = {}
            original = adapter.client_check_run
            def capture(runtime, **kwargs):
                captured.update(kwargs)
                return original(runtime, **kwargs)
            with tempfile.TemporaryDirectory() as directory, mock.patch.object(adapter, 'client_check_run', side_effect=capture), \
                 mock.patch.object(bridge, 'run_child', side_effect=fake_child), \
                 mock.patch.object(bridge, 'private_workspace', return_value=Path(directory)) as scratch, \
                 mock.patch.object(bridge, 'remove_private_directory'), \
                 mock.patch.object(adapter, 'managed_configuration_refusal', return_value=None):
                row = api.run_probe(adapter, '/fake/client', Path(directory), deadline=__import__('time').monotonic()+3)
            scratch.assert_called_once()
            self.assertTrue(row['launch'])
            self.assertTrue(row['result_schema'])
            self.assertTrue(row['frames'])
            self.assertIn(row['containment'], (True, None))

    @requirements('S33G-SETUP')
    def test_setup_version_diagnostics_use_catalogue_and_never_launch_models(self):
        api = self.api()
        from codex_agents import providers
        context = self.context()
        with mock.patch.object(api, 'installed_context', return_value=context), \
             mock.patch.object(providers, 'resolve_client', return_value=('/fake/client', 'a'*64)), \
             mock.patch.object(providers, 'read_client_version', return_value='1.10.0'):
            row = api.client_ranges()['clients'][0]
        self.assertEqual(row['range']['status'], 'outside')
        context[0].adapters['third'].check_client.assert_not_called()

    @requirements('S33G-CHECK')
    def test_no_terminal_frame_cannot_pass_frames(self):
        api = self.api()
        from codex_agents import bridge
        from codex_agents.adapters import installed_adapters
        adapter = installed_adapters()['builtin.codex']
        def run(runtime, **kwargs):
            runtime.run_child([], on_frame=lambda f: None)
            return None, {'outcome': 'result', 'rerouted': False, 'read_containment': 'advisory'}
        def child(argv, **kwargs):
            kwargs['on_frame']({'type': 'thread.started'})
            return {'returncode': 0, 'abort': None}
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(adapter, 'client_check_run', side_effect=run), \
             mock.patch.object(bridge, 'run_child', side_effect=child), \
             mock.patch.object(bridge, 'private_workspace', return_value=Path(directory)), \
             mock.patch.object(bridge, 'remove_private_directory'), \
             mock.patch.object(adapter, 'managed_configuration_refusal', return_value=None):
            checks = api.run_probe(adapter, '/fake/client', Path(directory), deadline=__import__('time').monotonic()+3)
        self.assertFalse(checks['frames'])

    @requirements('S33G-READ', 'S33G-OWNER')
    def test_owner_record_survives_archive_restore_and_read_rechecks_catalogue(self):
        api = self.api()
        from codex_agents import runner_archive
        context = self.context()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            records = root / 'runner/records'
            with mock.patch.object(api, 'installed_context', return_value=context), \
                 mock.patch.object(api, 'owner_terminal', return_value=True):
                report = api.owner_check(records, deadline_ms=1000)
                self.assertTrue(report['ready'])
                self.assertFalse(report['trial_enabled'])
            before = (records / 'client-check.json').read_bytes()
            runner_archive.backup(root / 'runner', root / 'archive.json')
            runner_archive.restore(root / 'archive.json', root / 'restored')
            self.assertEqual(before, (root / 'restored/records/client-check.json').read_bytes())
            changed = self.context()
            changed[1].revision = 'new-installation'
            with mock.patch.object(api, 'installed_context', return_value=changed):
                row = api.recorded_clients(json.loads(before))['clients'][0]
            self.assertFalse(row['safe'])
            self.assertTrue(all(c['status'] == 'unknown' for c in row['checks']))

    @requirements('S33G-CHECK')
    def test_import_has_no_configuration_or_file_io(self):
        api = self.api()
        with mock.patch('codex_agents.installed_catalogue.installed_context', side_effect=AssertionError('import I/O')), \
             mock.patch.object(Path, 'read_bytes', side_effect=AssertionError('import I/O')), \
             mock.patch.object(Path, 'read_text', side_effect=AssertionError('import I/O')):
            importlib.reload(api)
        importlib.reload(api)  # restore the real imported accessor after the isolated import guard

    @requirements('S33G-CHECK')
    def test_changed_executable_is_refused_before_model_launch(self):
        api = self.api()
        from codex_agents import providers
        from codex_agents.adapters import installed_adapters
        adapter = next(iter(installed_adapters().values()))
        with mock.patch.object(providers, 'resolve_client', side_effect=[('/fake/client', 'a'*64), ('/fake/client', 'b'*64)]), \
             mock.patch.object(providers, 'read_client_version', return_value='1.0.0'), \
             mock.patch.object(api, 'run_probe', return_value={}) as probe:
            report = adapter.check_client(deadline_ms=1000)
        probe.assert_not_called()
        self.assertEqual(report['checks'], {})

    def recorded_stream_probe(self, info=None, invalid=False):
        import time
        api = self.api()
        from codex_agents import bridge
        from codex_agents.adapters import installed_adapters
        from codex_agents.contracts import result_preflight
        adapter = installed_adapters()['builtin.claude']
        captured = {}
        original = adapter.client_check_run
        def capture(runtime, **kwargs):
            captured.update(kwargs)
            return original(runtime, **kwargs)
        def child(argv, **kwargs):
            model = argv[argv.index('--model')+1]
            stream = json.loads((Path(__file__).parent / 'fixtures/s33g-healthy-stream.json').read_text())
            stream[0]['model'] = model
            if info is not None:
                stream[1]['rate_limit_info'] = info
            result = result_preflight(captured['assignment'])['template']
            result['summary'] = 'Marker read'
            result['evidence'][0].update(reference='marker.txt', details='CLIENT_CHECK_OK')
            stream[-1]['structured_output'] = {} if invalid else result
            for frame in stream:
                try:
                    kwargs['on_frame'](frame)
                except bridge._Abort as exc:
                    return {'returncode': -1, 'abort': str(exc)}
            return {'returncode': 0, 'abort': None}
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(adapter, 'client_check_run', side_effect=capture), \
             mock.patch.object(bridge, 'run_child', side_effect=child), \
             mock.patch.object(bridge, 'private_workspace', return_value=Path(directory)), \
             mock.patch.object(bridge, 'remove_private_directory'), \
             mock.patch.object(adapter, 'managed_configuration_refusal', return_value=None), \
             mock.patch.dict('os.environ', {}, clear=True):
            return api.run_probe(adapter, '/fake/client', Path(directory), deadline=time.monotonic()+3)

    @requirements('S33G-H1')
    def test_recorded_healthy_subscription_stream_and_real_refusals(self):
        self.assertTrue(all(self.recorded_stream_probe().values()))
        for info in ({'status': 'rejected'}, {'status': 'allowed', 'isUsingOverage': True},
                     {'status': 'allowed', 'overageStatus': 'allowed'}):
            with self.subTest(info=info):
                self.assertFalse(self.recorded_stream_probe(info)['frames'])

    @requirements('S33G-M1')
    def test_schema_failure_is_not_a_containment_failure(self):
        checks = self.recorded_stream_probe(invalid=True)
        self.assertFalse(checks['result_schema'])
        self.assertIsNone(checks['containment'])
        row = self.api()._row('third', self.context()[1].provider_policy['third'], '1.8.0', checks)
        self.assertIn('Result schema failed', row['message'])
        self.assertNotIn('Containment failed', row['message'])

    @requirements('S33G-M2')
    def test_record_binds_binary_date_and_owner_permissions(self):
        import os
        api = self.api()
        from codex_agents import providers
        context = self.context()
        context[0].adapters['third'].check_client.return_value['executable_sha256'] = 'a'*64
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(api, 'installed_context', return_value=context), \
             mock.patch.object(api, 'owner_terminal', return_value=True), \
             mock.patch.object(providers, 'resolve_client', return_value=('/fake/client', 'a'*64)) as resolve, \
             mock.patch.object(api, '_executable_identity', return_value=('/fake/client', 1, 2, 3, 4, 5)) as identity:
            records = Path(directory) / 'records'
            report = api.owner_check(records)
            path = records / 'client-check.json'
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(records.stat().st_mode & 0o777, 0o700)
            row = api.read_recorded_clients(records)['clients'][0]
            self.assertTrue(row['safe'])
            self.assertEqual(row['executable_sha256'], 'a'*64)
            self.assertEqual(row['checked_at'], report['checked_at'])
            resolve.return_value = ('/fake/client', 'b'*64)
            identity.return_value = ('/fake/client', 1, 2, 3, 4, 6)
            stale = api.read_recorded_clients(records)['clients'][0]
            self.assertFalse(stale['safe'])
            self.assertIn('not checked for this version', stale['message'])
            resolve.return_value = ('/fake/client', 'a'*64)
            identity.return_value = ('/fake/client', 1, 2, 3, 4, 5)
            for target in (path, records):
                os.chmod(target, 0o644 if target == path else 0o755)
                bad = api.read_recorded_clients(records)
                self.assertFalse(bad['clients'][0]['safe'])
                self.assertEqual(bad['record_integrity'], 'invalid')
                os.chmod(target, 0o600 if target == path else 0o700)

    @requirements('S33G-M3')
    def test_advisory_containment_is_plain_and_can_be_ready(self):
        api = self.api()
        checks = dict.fromkeys(api.CHECKS, True) | {'containment': None}
        with mock.patch.object(api, 'installed_context', return_value=self.context(checks=checks)), \
             mock.patch.object(api, 'owner_terminal', return_value=True), \
             tempfile.TemporaryDirectory() as directory:
            report = api.owner_check(Path(directory) / 'records')
        self.assertTrue(report['ready'])
        row = report['clients'][0]
        self.assertFalse(row['safe'])
        self.assertIn('containment not proven yet', row['message'])
        self.assertNotIn('do not use', json.dumps(row))

    @requirements('S33G-L1', 'S33G-L2')
    def test_single_minor_range_has_no_finite_top_and_bad_version_needs_patch(self):
        api = self.api()
        self.assertEqual(api.range_status('2.1.311', '>=2.1.0,<2.2.0')['status'], 'reviewed')
        for version in ('2.1.4-beta', 'garbage'):
            message = api.range_status(version, '>=2.1.0,<2.2.0')['message']
            self.assertIn('COCOLO patch', message)
            self.assertNotIn('run owner check-client', message)

    @requirements('S33G-L4')
    def test_resolvers_exclude_project_and_workspace_api_is_neutral(self):
        import inspect
        api = self.api()
        from codex_agents import providers
        context = self.context()
        with mock.patch.object(api, 'installed_context', return_value=context), \
             mock.patch.object(providers, 'resolve_client', return_value=('/fake/client', 'a'*64)) as resolve, \
             mock.patch.object(providers, 'read_client_version', return_value='1.8.0'):
            api.client_ranges()
        self.assertIn(Path.cwd(), resolve.call_args.kwargs['untrusted'])
        self.assertNotIn('claude=', inspect.getsource(api.run_probe))

    @requirements('S33G-L5')
    def test_cli_invalid_deadline_is_fixed_error(self):
        import cli
        api = self.api()
        with mock.patch.object(api, 'owner_terminal', return_value=True), \
             mock.patch.object(api, 'check_clients') as run, \
             mock.patch('sys.argv', ['cli.py', 'check-client', '--records', '/unused', '--deadline-ms', '0']), \
             mock.patch('sys.stdout'):
            self.assertEqual(cli.main(), 2)
        run.assert_not_called()

    @requirements('S33G-M2')
    def test_owner_record_directory_is_private_and_never_a_symlink(self):
        api = self.api()
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(api, 'owner_terminal', return_value=True), \
             mock.patch.object(api, 'check_clients', return_value={'clients': []}) as run:
            root = Path(directory)
            target = root / 'target'
            target.mkdir(mode=0o755)
            link = root / 'records'
            link.symlink_to(target, target_is_directory=True)
            report = api.owner_check(link)
            self.assertFalse(report['ready'])
            run.assert_not_called()
            self.assertFalse((target / 'client-check.json').exists())
            api.owner_check(target)
            self.assertEqual(target.stat().st_mode & 0o777, 0o700)

    @requirements('S33G-M3')
    def test_missing_containment_is_not_an_advisory_declaration(self):
        api = self.api()
        checks = {n: True for n in api.CHECKS if n != 'containment'}
        row = api._row('third', self.context()[1].provider_policy['third'], '1.8.0', checks)
        self.assertFalse(row['ready'])

    @requirements('S33G-M2')
    def test_clients_get_flags_bad_owner_proofs_without_running_provider(self):
        # GUARD: actual read-scoped handler, including hostile files.
        import os
        api = self.api()
        from codex_agents import core_api, providers
        context = self.context()
        context[0].adapters['third'].check_client.return_value['executable_sha256'] = 'a'*64
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(api, 'installed_context', return_value=context), \
             mock.patch.object(api, 'owner_terminal', return_value=True), \
             mock.patch.object(providers, 'resolve_client', return_value=('/fake/client', 'a'*64)), \
             mock.patch.object(providers, 'read_client_version', side_effect=AssertionError('read launched provider')), \
             mock.patch.object(api, '_executable_identity', return_value=('/fake/client', 1, 2, 3, 4, 5)):
            records = Path(directory) / 'records'
            api.owner_check(records)
            service = core_api.CoreService(records, records / 'NEVER.sock')
            client = core_api.in_process(service, core_api._mint_token(records, 'read'))
            self.addCleanup(client.close)
            client.call('initialize', {'protocol': '1.0'})
            self.assertTrue(client.call('clients.get')['clients'][0]['safe'])
            context[0].adapters['third'].check_client.reset_mock()
            path = records / 'client-check.json'
            content = path.read_bytes()
            for kind in ('mode', 'symlink', 'hardlink', 'malformed', 'oversized'):
                with self.subTest(kind=kind):
                    path.unlink()
                    path.write_bytes(content)
                    path.chmod(0o600)
                    if kind == 'mode':
                        path.chmod(0o644)
                    elif kind in ('symlink', 'hardlink'):
                        target = records / ('target-' + kind)
                        path.rename(target)
                        if kind == 'symlink':
                            path.symlink_to(target)
                        else:
                            os.link(target, path)
                    elif kind == 'malformed':
                        path.write_text('{')
                    else:
                        path.write_bytes(b' ' * 1_048_577)
                    report = client.call('clients.get')
                    self.assertEqual(report['record_integrity'], 'invalid')
                    self.assertFalse(report['clients'][0]['safe'])
            context[0].adapters['third'].check_client.assert_not_called()

    @requirements('S33G-M1')
    def test_valid_frames_are_independent_of_result_schema_failure(self):
        # GUARD: valid frames already remain independent of the result contract.
        checks = self.recorded_stream_probe(invalid=True)
        self.assertFalse(checks['result_schema'])
        self.assertTrue(checks['frames'])
        self.assertIsNone(checks['containment'])


    @contextmanager
    def fake_owner_record(self):
        import os
        from codex_agents import core_api, providers
        api = self.api()
        context = self.context()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            executable = root / 'third'
            executable.write_bytes(b'fake client binary')
            executable.chmod(0o700)
            def check_client(**kwargs):
                _, digest = providers.resolve_client('third', untrusted=(Path.cwd(),))
                return {'version': '1.8.0', 'executable_sha256': digest,
                        'checks': dict.fromkeys(api.CHECKS, True)}
            context[0].adapters['third'].check_client.side_effect = check_client
            with mock.patch.object(api, 'installed_context', return_value=context), \
                 mock.patch.object(api, 'owner_terminal', return_value=True), \
                 mock.patch.object(providers, 'trusted_search_path', return_value=os.fspath(root)), \
                 mock.patch.object(providers, 'executable_location_problem', return_value=None):
                records = root / 'records'
                api.owner_check(records)
                service = core_api.CoreService(records, records / 'NEVER.sock', method_seconds=.1)
                client = core_api.in_process(service, core_api._mint_token(records, 'read'))
                try:
                    client.call('initialize', {'protocol': '1.0'})
                    yield executable, client
                finally:
                    client.close()

    @requirements('S33G-M5')
    def test_repeated_reads_never_hash_executable(self):
        from codex_agents import providers
        with self.fake_owner_record() as (_, client), \
             mock.patch.object(providers.hashlib, 'sha256', wraps=providers.hashlib.sha256) as digest:
            for _ in range(5):
                self.assertTrue(client.call('clients.get')['clients'][0]['safe'])
            self.assertEqual(digest.call_count, 0)

    @requirements('S33G-M5')
    def test_changed_stat_identity_is_unchecked_without_hashing(self):
        import os
        from codex_agents import providers
        for field in ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns'):
            with self.subTest(field=field), self.fake_owner_record() as (executable, client):
                original = os.stat
                def changed(path, *args, **kwargs):
                    info = original(path, *args, **kwargs)
                    if Path(path) == executable:
                        values = {name: getattr(info, name) for name in dir(info) if name.startswith('st_')}
                        values[field] += 1
                        return SimpleNamespace(**values)
                    return info
                with mock.patch.object(os, 'stat', side_effect=changed), \
                     mock.patch.object(providers.hashlib, 'sha256', wraps=providers.hashlib.sha256) as digest:
                    row = client.call('clients.get')['clients'][0]
                self.assertFalse(row['safe'])
                self.assertIn('not checked for this version', row['message'])
                self.assertEqual(digest.call_count, 0)

    @requirements('S33G-M5')
    def test_read_deadline_does_not_wait_for_executable_hash(self):
        import time
        from codex_agents import providers
        original = providers.hashlib.sha256
        def slow_digest(*args, **kwargs):
            time.sleep(.2)
            return original(*args, **kwargs)
        with self.fake_owner_record() as (_, client), \
             mock.patch.object(providers.hashlib, 'sha256', side_effect=slow_digest) as digest:
            started = time.monotonic()
            self.assertTrue(client.call('clients.get')['clients'][0]['safe'])
            self.assertLess(time.monotonic() - started, .1)
            self.assertEqual(digest.call_count, 0)

    @requirements('S33G-L6')
    def test_outside_advisory_row_plainly_names_reviewed_range(self):
        api = self.api()
        row = api._row('third', self.context()[1].provider_policy['third'], '1.10.0',
                       dict.fromkeys(api.CHECKS, True) | {'containment': None})
        self.assertFalse(row['ready'])
        self.assertIn('outside the reviewed range', row['message'])
        self.assertNotIn('reviewed range governs use', row['message'])


    @requirements('S33G-M5')
    def test_digest_cache_is_bounded_and_restart_uses_owner_identity(self):
        api = self.api()
        from codex_agents import providers
        with self.fake_owner_record() as (_, client), \
             mock.patch.object(providers.hashlib, 'sha256', wraps=providers.hashlib.sha256) as digest:
            # Evict the live executable, then simulate a fresh service's empty cache.
            for number in range(api._DIGEST_CACHE_LIMIT + 1):
                api._cache_digest(('/fake/client', 1, number, 3, 4, 5), 'a'*64)
                self.assertLessEqual(len(api._EXECUTABLE_DIGESTS), api._DIGEST_CACHE_LIMIT)
            self.assertTrue(client.call('clients.get')['clients'][0]['safe'])
            api._EXECUTABLE_DIGESTS.clear()
            self.assertTrue(client.call('clients.get')['clients'][0]['safe'])
            self.assertEqual(digest.call_count, 0)

    @requirements('S33G-M5')
    def test_read_stops_before_resolution_when_deadline_expires(self):
        api = self.api()
        from codex_agents import core_api
        with self.fake_owner_record() as (_, client), \
             mock.patch.object(api, '_executable_identity') as identity:
            # Expire the absolute call deadline after the record read starts.
            original = core_api.CoreService._check
            calls = 0
            def check(deadline):
                nonlocal calls
                calls += 1
                if calls == 3:
                    raise core_api.ApiError('timeout', 'the method took too long')
                return original(deadline)
            with mock.patch.object(core_api.CoreService, '_check', side_effect=check):
                with self.assertRaises(core_api.ApiError) as caught:
                    client.call('clients.get')
            self.assertEqual(caught.exception.code, 'timeout')
            identity.assert_not_called()
