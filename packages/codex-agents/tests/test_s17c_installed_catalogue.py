"""Installed adapter parity and catalogue integration beyond the injected RED fixture."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tests.support import ORCHESTRATION_ROOT
from tests import golive_native_paths
from test_framework import requirements
from tests.test_s17c_provider_adapters import configuration
from codex_agents.adapters import installed_adapters
from codex_agents import child_launch
from codex_agents.installed_catalogue import installed_context, load_context
from codex_agents.model_catalogue import catalogue_schema, load_catalogue
from codex_agents.provider_registry import ConfigurationError, load_registry
from codex_agents.routing import route_registered


class InstalledCatalogueTests(unittest.TestCase):
    @requirements('PP-1.1', 'PP-2.1')
    def test_real_adapters_preserve_read_only_runner_arguments_and_results(self):
        from codex_agents import bridge
        for adapter in installed_adapters().values():
            with self.subTest(provider=adapter.provider_id):
                arguments = {'route': {'model': 'opaque'}, 'assignment': object(), 'raw_answer': {}}
                result = object()
                with mock.patch.object(bridge, 'run_' + adapter.provider_id, return_value=result) as runner:
                    self.assertIs(adapter.run_read_only(**arguments), result)
                    runner.assert_called_once_with(**arguments)
                self.assertEqual(adapter.modes, ('read-only',))
                self.assertTrue(callable(getattr(adapter, 'gate', None)))
                self.assertEqual(adapter.gate({}, {}, now_ms=0), {'decision': 'deny'})
                with self.assertRaises(ValueError):
                    adapter.prepare({'mode': 'contained-write', 'dispatch_context': {}})

    @requirements('PP-1.3', 'PP-6.1', 'PP-7.1')
    def test_installed_configuration_owns_all_legacy_models_roles_and_host_ids(self):
        registry, catalogue = load_context(ORCHESTRATION_ROOT / 'config')
        for provider, entry in registry.providers.items():
            for host in entry['host_clients']:
                self.assertIs(registry.resolve_host_client(host), registry.resolve_provider(provider))
        for role, identifier in catalogue.roles.items():
            self.assertEqual(catalogue.provider_for_role(role), catalogue.models[identifier]['provider'])
        # 0.8.91 (D1361): the exact installed model set, pinned; a model added or dropped must change this line.
        self.assertEqual(set(catalogue.models), {'claude-haiku-5-5', 'claude-opus-5-5', 'claude-sonnet-5-5', 'gpt-5.6-luna', 'gpt-5.6-sol', 'gpt-5.6-terra', 'gpt-6-astra', 'gpt-6-luna', 'gpt-6-sol', 'gpt-6.1-sol', 'gpt-6.1-terra', 'gpt-6.2-sol', 'gpt-6.3-astra'})
        # These historical model identities were accepted before this refactor.
        for identifier in ('gpt-5.6-luna', 'gpt-5.6-terra', 'gpt-6.1-terra'):
            self.assertIn(identifier, catalogue.models)
        with self.assertRaises(TypeError):
            catalogue.models['new'] = {}
        with self.assertRaises(TypeError):
            catalogue.models[next(iter(catalogue.models))]['provider'] = 'different'
        with self.assertRaises(TypeError):
            registry.providers['new'] = {}

    @requirements('S36D-R4-PLUGGABLE', 'PP-7.1')
    def test_children_per_account_policy_requires_positive_integer_or_absence(self):
        with tempfile.TemporaryDirectory() as directory:
            for value in (1, 2, 6):
                with self.subTest(valid=value):
                    config = configuration()
                    config[1]['provider_policy']['stubprov']['children_per_account'] = value
                    _, catalogue = self.fixture(directory, config)
                    self.assertEqual(value, catalogue.provider_policy['stubprov']['children_per_account'])
            for value in (None, True, False, 0, -1, 1.5, '1', [], {}):
                with self.subTest(invalid=value):
                    config = configuration()
                    config[1]['provider_policy']['stubprov']['children_per_account'] = value
                    with self.assertRaises(ConfigurationError) as caught:
                        self.fixture(directory, config)
                    self.assertEqual('field_unknown', caught.exception.reason_code)
                    self.assertIn('children_per_account', str(caught.exception))
            _, catalogue = self.fixture(directory, configuration())
            self.assertNotIn('children_per_account', catalogue.provider_policy['stubprov'])

    @requirements('S36D-R4-PLUGGABLE', 'GL-12')
    def test_installed_catalogue_preserves_current_serial_policy(self):
        _, catalogue = load_context(ORCHESTRATION_ROOT / 'config')
        self.assertEqual(1, catalogue.provider_policy['claude']['children_per_account'])
        self.assertNotIn('children_per_account', catalogue.provider_policy['codex'])

    def fixture(self, directory, config):
        data, models, adapters = config
        root = Path(directory)
        (root / 'registry.json').write_text(json.dumps(data))
        (root / 'catalogue.json').write_text(json.dumps(models))
        registry = load_registry(root / 'registry.json', trusted_adapters=adapters)
        catalogue = load_catalogue(root / 'catalogue.json', registry=registry)
        return registry, catalogue

    @requirements('PP-1.2', 'PP-6.1', 'PP-7.3', 'PP-8.1', 'PP-8.2')
    def test_every_marked_schema_uses_injected_catalogue_and_preserves_closed_shapes(self):
        with tempfile.TemporaryDirectory() as directory:
            registry, catalogue = self.fixture(directory, configuration(('stubprov',)))
            marked = 0
            for path in (ORCHESTRATION_ROOT / 'schemas').glob('*.json'):
                source = json.loads(path.read_text())
                original = deepcopy(source)
                expanded = catalogue_schema(source, registry=registry, catalogue=catalogue)
                self.assertEqual(source, original)
                self.assertIs(expanded['additionalProperties'], False)

                def compare(old, new):
                    nonlocal marked
                    if isinstance(old, dict):
                        self.assertEqual(old.keys(), new.keys())
                        kind = old.get('x-catalogue-enum')
                        for key in old:
                            if key == 'enum' and kind:
                                marked += 1
                                wanted = {'models': ['stub-model-1'], 'providers': ['stubprov'], 'roles': ['builder']}[kind]
                                self.assertEqual(new[key], wanted + ([None] if None in old[key] else []))
                            else:
                                compare(old[key], new[key])
                    elif isinstance(old, list):
                        self.assertEqual(len(old), len(new))
                        for left, right in zip(old, new):
                            compare(left, right)
                    else:
                        self.assertEqual(old, new)
                compare(source, expanded)
            self.assertEqual(marked, 10)

    @requirements('PP-7.1')
    def test_cross_provider_client_model_alias_is_rejected_before_effects(self):
        config = configuration()
        config[1]['models'][-1]['client_aliases']['stubprov-cli'] = 'gpt-fixture-1'
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(ConfigurationError) as caught:
            self.fixture(directory, config)
        self.assertEqual(caught.exception.reason_code, 'provider_mismatch')
        self.assertIn('gpt-fixture-1', str(caught.exception))
        self.assertTrue(all(not adapter.calls for adapter in config[2].values()))

    @requirements('PP-1.1', 'PP-6.1')
    def test_installed_context_is_reused_and_explicit_config_does_not_replace_it(self):
        original = installed_context()
        with tempfile.TemporaryDirectory() as directory:
            registry, catalogue = self.fixture(directory, configuration(('stubprov',)))
            route = route_registered({'provider': 'stubprov', 'model': 'stub-model-1',
                                      'effort': 'high', 'mode': 'read-only'}, registry=registry, catalogue=catalogue)
        self.assertEqual(route['provider'], 'stubprov')
        self.assertIs(installed_context(), original)

    @requirements('PP-1.2', 'PP-6.1', 'PP-7.3', 'PP-8.1')
    def test_existing_record_validator_uses_scoped_catalogue_with_closed_fields(self):
        from codex_agents.contracts import ContractError
        from codex_agents.installed_catalogue import using_context
        from codex_agents.learning_contracts import provider_for_model, validate_learning_record
        from tests.learning_support import event_record
        with tempfile.TemporaryDirectory() as directory:
            registry, catalogue = self.fixture(directory, configuration(('stubprov',)))
            record = event_record('opaque-event')
            record.update(model='stub-model-1', role='builder')
            with using_context(registry, catalogue):
                self.assertEqual(provider_for_model('stub-model-1'), 'stubprov')
                self.assertEqual(validate_learning_record(record), record)
                with self.assertRaises(ContractError):
                    validate_learning_record({**record, 'unexpected': True})
                with self.assertRaises(ContractError):
                    validate_learning_record({**record, 'role': 'unknown-role'})
            with self.assertRaises(ContractError):
                validate_learning_record(record)

    @requirements('PP-1.2', 'PP-6.1', 'PP-8.1')
    def test_existing_task_selector_selects_third_adapter_from_configuration(self):
        from tests.test_s17c_provider_adapters import StubAdapter
        from tests.test_contracts import ContractTests
        from codex_agents.installed_catalogue import using_context
        from codex_agents.learning_contracts import content_digest
        from codex_agents.routing import route_task

        class RoutingAdapter(StubAdapter):
            legacy_root_policy = False

            def policy_models(self, policy):
                return policy['providers'][self.provider_id]['models']

            def policy_roles(self, policy):
                return policy['providers'][self.provider_id]['roles']

            def bridge_allowed(self, primary, config):
                return True

            def agent_route(self, policy, family, *, task):
                return {'role': 'builder', 'agent_type': 'opaque_worker', 'sandbox_mode': 'read-only'}

        root = ORCHESTRATION_ROOT / 'config'
        registry_data = json.loads((root / 'provider-registry.json').read_text())
        catalogue_data = json.loads((root / 'model-catalogue.json').read_text())
        extra_registry, extra_catalogue, _ = configuration(('stubprov',))
        registry_data['providers'].extend(extra_registry['providers'])
        catalogue_data['models'].extend(extra_catalogue['models'])
        catalogue_data['roles'].update(extra_catalogue['roles'])
        catalogue_data['provider_policy'].update(extra_catalogue['provider_policy'])
        adapters = {**installed_adapters(), 'installed.stubprov': RoutingAdapter('stubprov')}
        policy = json.loads((root / 'routing-policy.json').read_text())
        policy['providers']['stubprov'] = {'models': {'stub-model-1': ['high']},
                                          'roles': {family: 'builder' for family in policy['roles']}}

        def candidates(value):
            if isinstance(value, list):
                return [{'provider': 'stubprov', 'model': 'stub-model-1', 'effort': 'high'}]
            return {key: candidates(child) for key, child in value.items()}

        policy['provider_candidates'] = candidates(policy['provider_candidates'])
        policy['provider_routing'] = {'version': 1, 'providers': {
            row['id']: {'enabled': True} for row in registry_data['providers']},
            'codex_primary_may_bridge_to_claude': False}
        policy['provider_config_digest'] = content_digest(policy['provider_routing'])
        task = ContractTests('runTest').task()
        task.update(family='inventory', meaningful=False)
        with tempfile.TemporaryDirectory() as directory:
            registry, catalogue = self.fixture(directory, (registry_data, catalogue_data, adapters))
            with using_context(registry, catalogue):
                route = route_task(task, policy)
        self.assertEqual((route['provider'], route['model'], route['role']), ('stubprov', 'stub-model-1', 'builder'))
        self.assertEqual(adapters['installed.stubprov'].calls, [])


class InstalledExecutionTests(unittest.TestCase):
    def setUp(self):
        golive_native_paths.sessions_root(self)  # never the developer's real owner state (fresh CI runners have none)

    @requirements('PP-2.1', 'PP-3.1')
    def test_real_write_transports_are_declared_but_refused_before_preparation(self):
        from codex_agents.providers import launch_registered
        registry, catalogue = installed_context()
        for provider in registry.providers:
            adapter = registry.resolve_provider(provider)
            transport = adapter.pre_effect_transport
            self.assertIs(transport['enabled'], False)
            self.assertTrue(transport['kind'])
            if provider == 'codex':
                self.assertEqual(transport['approvalPolicy'], 'untrusted')
            model = next(m for m, row in catalogue.models.items() if row['provider'] == provider)
            with mock.patch.object(adapter, 'prepare') as prepare:
                reply = launch_registered({'provider': provider, 'model': model, 'effort': 'high',
                                           'mode': 'contained-write'}, registry=registry, catalogue=catalogue)
                self.assertEqual(reply['reason_code'], 'capability_unsupported')
                prepare.assert_not_called()

    @requirements('PP-2.2', 'PP-5.2')
    def test_real_health_is_bounded_and_does_not_claim_an_unobserved_login(self):
        from codex_agents import providers
        from codex_agents.health_monitor import registered_provider_health
        registry, catalogue = installed_context()
        for provider in registry.providers:
            with mock.patch.object(providers, 'resolve_client', return_value=('/trusted/client', 'a' * 64)), \
                    mock.patch.object(providers, '_bounded_output', return_value=(
                        b'2.1.123 (Claude Code)' if provider == 'claude' else b'codex-cli 0.164.0')) as output:
                reply = registered_provider_health(provider, deadline_ms=37, registry=registry, catalogue=catalogue)
                self.assertEqual(reply['provider'], provider)
                self.assertEqual(reply['status'], 'ok')
                self.assertIn('login', reply['message'])
                self.assertLessEqual(output.call_args.kwargs['timeout'], .037)
            with self.assertRaises(ValueError):
                registry.resolve_provider(provider).health(deadline_ms=0)

    @requirements('PP-4.1', 'PP-5.1')
    def test_real_usage_and_capture_preserve_unknowns_and_observed_identity(self):
        from codex_agents.result_contracts import capture_registered_result
        from codex_agents.project_usage_report import registered_usage_report
        registry, catalogue = installed_context()
        for provider in registry.providers:
            model = next(m for m, row in catalogue.models.items() if row['provider'] == provider)
            route = route_registered({'provider': provider, 'model': model, 'effort': 'high', 'mode': 'read-only'},
                                     registry=registry, catalogue=catalogue)
            raw = {'observed_model': model, 'usage': {'input_tokens': 7, 'output_tokens': None},
                   'activity': ['reading'], 'raw_result': 'answer', 'final_result': {'ok': True},
                   'terminal_state': 'completed'}
            record = capture_registered_result(route, raw, registry=registry, catalogue=catalogue)
            self.assertEqual(record['observed_model'], model)
            self.assertEqual(record['usage'], {'input_tokens': 7, 'output_tokens': None,
                                               'limit': None, 'reset_at_ms': None})
            self.assertEqual(record['raw_result'], 'answer')
            self.assertEqual(record['final_result'], {'ok': True})
            self.assertEqual(registered_usage_report([{'provider': provider, 'raw': raw['usage']}],
                registry=registry, catalogue=catalogue)['providers'][provider], record['usage'])
            for malformed in ({**raw, 'invented': True}, {k: v for k, v in raw.items() if k != 'observed_model'}):
                with self.assertRaises(ValueError):
                    capture_registered_result(route, malformed, registry=registry, catalogue=catalogue)

    @requirements('PP-2.2', 'PP-8.3')
    def test_real_stop_requires_owned_ticket_and_never_signals_a_caller_pid(self):
        from codex_agents.owned_execution import ExecutionCustodyError, ExecutionSupervisor
        owner = mock.Mock()
        ticket = ExecutionSupervisor(owner)
        for adapter in installed_adapters().values():
            with self.assertRaises(ExecutionCustodyError):
                adapter.stop('12345', deadline_ms=10)
            reply = adapter.stop(ticket, deadline_ms=10)
            self.assertEqual(reply, {'state': 'stop_requested'})
        self.assertEqual(owner.supervisor_stop.call_count, 2)

    @requirements('PP-1.2', 'PP-8.1')
    def test_host_detection_uses_registered_adapter_markers_with_ambiguity_refusal(self):
        from codex_agents import hosts
        from codex_agents.installed_catalogue import using_context
        config = configuration(('stubprov',))
        adapter = config[2]['installed.stubprov']
        adapter.host_markers = lambda env: (bool(env.get('OPAQUE_HOST')), bool(env.get('OPAQUE_HOST')))
        with tempfile.TemporaryDirectory() as directory:
            registry, catalogue = InstalledCatalogueTests().fixture(directory, config)
            with using_context(registry, catalogue):
                self.assertEqual(hosts.detect_host_client({'OPAQUE_HOST': '1'}), 'stubprov-cli')
                with self.assertRaises(hosts.HostClientUnknown):
                    hosts.detect_host_client({})


def launch_transcript(module, provider):
    """Pure transport transcript; no client, native process, socket or clock wait."""
    from types import SimpleNamespace
    from tests.learning_support import assignment
    from codex_agents import providers
    model = 'claude-sonnet-5-5' if provider == 'claude' else 'gpt-6.1-sol'
    task_assignment = assignment()
    task_assignment.update(model=model)
    files = {}

    def private_file(path, content):
        files[str(path)] = content.decode()
        return path

    options = dict(ledger=object(), project_id='project', route={'model': model, 'effort': 'high'},
        assignment=task_assignment, role_prompt='fixture instructions', export=Path('/work/export'),
        control=Path('/work/control'), environ={'LANG': 'C.UTF-8'}, deadline_seconds=11,
        executable='/trusted/client', schema=b'{"type":"object","properties":{},"additionalProperties":false}')
    if provider == 'claude':
        options.update(run_handle='owned-run', max_turns=2)
    with mock.patch.object(module, '_private_file', side_effect=private_file), \
            mock.patch.object(module, 'run_child', return_value={'abort': 'cancelled', 'returncode': None}) as run, \
            mock.patch.object(module.time, 'monotonic', return_value=1.0), \
            mock.patch.object(providers, '_home', return_value='/trusted/account'), \
            mock.patch.object(providers, 'trusted_search_path', return_value='/trusted/bin'), \
            mock.patch.object(providers.pwd, 'getpwuid', return_value=SimpleNamespace(pw_name='fixture')), \
            mock.patch.object(child_launch, 'runner_session_active', return_value=None), \
            mock.patch.object(child_launch, 'check_codex_personal_instructions', return_value=None), \
            mock.patch('codex_agents.adapters.codex.check_codex_personal_instructions', return_value=None):
        # Fixture (D1679, 109-C): the faked account home '/trusted/account' does not exist; S47E-R2 correctly refuses a
        # Codex home it cannot lstat, so the check is set aside here (it has its own tests, test_s47e_personal_refusal).
        # D1334: no runner session (the U16 launch-time session check reads the owner's home, which this fixture fakes).
        result, report = getattr(module, 'run_' + provider)(**options)
        return {'argv': run.call_args.args[0], 'stdin': run.call_args.kwargs['stdin_data'].decode(), 'environment': run.call_args.kwargs['environment'],
                'cwd': str(run.call_args.kwargs['cwd']), 'deadline_seconds': run.call_args.kwargs['deadline_seconds'],
                'files': files, 'result': result, 'report': report}


class ReadOnlyTranscriptTests(unittest.TestCase):
    @requirements('PP-2.1', 'PP-4.1', 'PP-5.1')
    def test_launch_argv_environment_control_bytes_and_records_match_round_one(self):
        from codex_agents import bridge
        path = Path(__file__).parent / 'fixtures' / 's17c-read-only-transcripts.json'
        expected = json.loads(path.read_text())
        for provider, transcript in expected.items():
            with self.subTest(provider=provider):
                self.assertEqual(launch_transcript(bridge, provider), transcript)


class RealObservationTests(unittest.TestCase):
    def setUp(self):
        golive_native_paths.sessions_root(self)  # never the developer's real owner state (fresh CI runners have none)

    @requirements('PP-4.1', 'PP-4.2')
    def test_real_normalization_keeps_shared_spend_headroom_capacity_and_identity_gates(self):
        from codex_agents.admission_metadata import admit_registered
        registry, catalogue = installed_context()
        for provider in registry.providers:
            model = next(m for m, row in catalogue.models.items() if row['provider'] == provider)
            route = route_registered({'provider': provider, 'model': model, 'effort': 'high', 'mode': 'read-only'},
                                     registry=registry, catalogue=catalogue)
            common = {'provider': provider, 'account_fingerprint': 'a' * 64, 'observed_at_ms': 10}
            raw = {'identity': {**common, 'logged_in': True, 'auth_method': 'claude.ai',
                               'subscription_type': 'max', 'plan_type': 'pro'},
                   'billing': {**common, 'paid_usage_usable': False, 'spend_control_reached': False},
                   'headroom': {**common, 'status': 'allowed' if provider == 'claude' else None,
                        'windows': [{'used_percent': 20, 'resets_at': None, 'window_minutes': 300, 'scope': None}]},
                   'capacity_available': 1}
            normalized = registry.resolve_provider(provider).normalize_observation(raw)
            self.assertEqual(normalized['headroom_percent'], 80)
            self.assertIsNone(normalized['limit'])
            self.assertIsNone(normalized['reset_at_ms'])
            self.assertEqual(admit_registered(route, raw, registry=registry, catalogue=catalogue), {'decision': 'pass'})
            for used in (90, 92, 99.99):
                remaining = dict(raw, headroom={**raw['headroom'], 'windows': [
                    {**raw['headroom']['windows'][0], 'used_percent': used}]})
                self.assertEqual(admit_registered(route, remaining, registry=registry, catalogue=catalogue),
                                 {'decision': 'pass'})
            variants = [dict(raw, identity=None), dict(raw, capacity_available=0),
                        dict(raw, billing={**raw['billing'], 'paid_usage_usable': True}),
                        dict(raw, headroom={**raw['headroom'], 'windows': [
                            {**raw['headroom']['windows'][0], 'used_percent': 100}]})]
            if provider == 'codex':
                variants.append(dict(raw, billing={**raw['billing'], 'spend_control_reached': True}))
            for blocked in variants:
                self.assertEqual(admit_registered(route, blocked, registry=registry, catalogue=catalogue)['decision'], 'deny')

    @requirements('PP-2.2', 'PP-5.2')
    def test_real_health_names_unavailable_and_timed_out_clients(self):
        from codex_agents import providers
        from codex_agents.health_monitor import registered_provider_health
        registry, catalogue = installed_context()
        for provider in registry.providers:
            with mock.patch.object(providers, 'resolve_client', side_effect=providers.ObservationError(
                    'unavailable', 'client_unavailable')):
                finding = registered_provider_health(provider, deadline_ms=10,
                    registry=registry, catalogue=catalogue)['finding']
                self.assertEqual(finding, {'provider': provider, 'code': 'adapter_unavailable'})
            with mock.patch.object(providers, 'resolve_client', return_value=('/trusted/client', 'a' * 64)), \
                    mock.patch.object(providers, '_bounded_output', side_effect=providers.ObservationError(
                        'timeout', 'observation_timed_out')):
                finding = registered_provider_health(provider, deadline_ms=10,
                    registry=registry, catalogue=catalogue)['finding']
                self.assertEqual(finding, {'provider': provider, 'code': 'adapter_timeout'})


def probe_transcript(bridge_module, worker_module):
    from tests.test_bridge import PROBE_INIT, FAVOURABLE, result_frame
    observed = {}

    def transport(arguments, *, on_frame, **options):
        for frame in (PROBE_INIT, FAVOURABLE, result_frame('OK')):
            on_frame(deepcopy(frame))
        return {'abort': None, 'returncode': 0}

    with mock.patch.object(bridge_module, 'run_child', side_effect=transport):
        infos, reason = bridge_module._run_claude_billing_probe(['/trusted/client'], environment={},
            cwd=Path('/work/export'), deadline_seconds=3, execution=None, observed=observed)
    with mock.patch.object(worker_module.secrets, 'token_hex', return_value='f' * 64):
        raw, normalized_reason = worker_module._normalized(infos, reason,
            {'account_fingerprint': 'a' * 64}, 100, observed.get('client_version'))
    return {'infos': infos, 'reason': reason, 'observed': observed,
            'record_bytes': raw.decode(), 'normalized_reason': normalized_reason}


class BillingTranscriptTests(unittest.TestCase):
    def setUp(self):
        golive_native_paths.sessions_root(self)  # never the developer's real owner state (fresh CI runners have none)

    @requirements('PP-4.1', 'PP-5.1')
    def test_probe_protocol_and_normalized_record_bytes_match_round_one(self):
        from codex_agents import bridge, billing_probe_worker
        expected = json.loads((Path(__file__).parent / 'fixtures' / 's17c-probe-transcript.json').read_text())
        self.assertEqual(probe_transcript(bridge, billing_probe_worker), expected)


class SecurityCorrectionTests(unittest.TestCase):
    def setUp(self):
        golive_native_paths.sessions_root(self)  # never the developer's real owner state (fresh CI runners have none)

    fixture = InstalledCatalogueTests.fixture

    @requirements('PP-1.2', 'PP-8.3')
    def test_med1_literal_inventory_matches_adapters(self):
        import ast
        from codex_agents.runtime_files import RUNTIME_FILES
        from codex_agents.adapters import RUNTIME_FILES as adapter_files
        tree = ast.parse((ORCHESTRATION_ROOT / 'codex_agents/runtime_files.py').read_text())
        value = next(n.value for n in tree.body if isinstance(n, ast.Assign)
                     and any(isinstance(t, ast.Name) and t.id == 'RUNTIME_FILES' for t in n.targets))
        self.assertIsInstance(value, ast.Tuple)
        self.assertEqual(ast.literal_eval(value), RUNTIME_FILES)
        self.assertEqual(tuple(p for p in RUNTIME_FILES if p.startswith('codex_agents/adapters/')), adapter_files)

    @requirements('PP-8.3')
    def test_med1_takeover_literal_eval_without_predecessor_import(self):
        from codex_agents import takeover_preflight, learning_engine
        from codex_agents.runtime_files import RUNTIME_FILES, runtime_digest
        contents = {n: (ORCHESTRATION_ROOT / n).read_bytes() for n in RUNTIME_FILES}
        expected = {'version': 'test-predecessor', 'digest': runtime_digest(contents)}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'VERSION').write_text(expected['version'])
            managed = {'.codex/orchestration/' + k: v for k, v in contents.items()}
            with mock.patch.object(learning_engine, '_installed_managed_files', return_value=({}, managed)), \
                    mock.patch.object(takeover_preflight, '_accepted', side_effect=lambda v, r: v == expected):
                self.assertEqual(takeover_preflight.trusted_package(root, releases={}), expected)

    @requirements('PP-7.1')
    def test_med2_changed_installed_role_map_is_reported(self):
        from codex_agents import validation
        registry, catalogue = installed_context()
        original = json.loads((ORCHESTRATION_ROOT / 'config/routing-policy.json').read_text())
        for provider in ('codex', 'claude'):
            policy = deepcopy(original)
            roles = registry.adapters[provider].policy_roles(policy)
            roles['coding'] = roles['research']
            errors = []
            with mock.patch.object(validation, 'installed_policy', return_value=policy, create=True):
                validation._validate_agents(ORCHESTRATION_ROOT.parents[1], policy, errors,
                                            registry=registry, catalogue=catalogue)
            self.assertIn(f'routing policy {provider} role mapping must match package policy', errors)

    @requirements('PP-2.1')
    def test_low1_real_sandbox_mode_is_not_downgraded(self):
        from tests.test_contracts import ContractTests
        from codex_agents.routing import route_task
        from codex_agents.contracts import ContractError
        registry, _ = installed_context()
        policy = json.loads((ORCHESTRATION_ROOT / 'config/routing-policy.json').read_text())
        task = ContractTests('runTest').task()
        task.update(family='inventory', meaningful=False)
        with mock.patch.object(registry.resolve_provider('codex'), 'agent_route', return_value={
                'role': policy['roles']['inventory'], 'sandbox_mode': 'workspace-write'}):
            with self.assertRaises(ContractError):
                route_task(task, policy)

    @requirements('PP-2.1')
    def test_low1_final_check_maps_the_real_sandbox_mode(self):
        from codex_agents.routing import _registered_mode
        from codex_agents.contracts import ContractError
        self.assertEqual(_registered_mode('read-only'), 'read-only')
        self.assertEqual(_registered_mode('workspace-write'), 'contained-write')
        for unknown in ('danger-full-access', None, 'Read-Only'):
            with self.assertRaises(ContractError):
                _registered_mode(unknown)

    @requirements('PP-3.1')
    def test_low2_forged_allow_never_reaches_transport(self):
        from tests.test_s17c_provider_adapters import write_configuration, request, NOW
        from codex_agents.hook_config import registered_gate
        with tempfile.TemporaryDirectory() as directory:
            config = write_configuration()
            registry, catalogue = self.fixture(directory, config)
            route = route_registered(request(mode='contained-write'), registry=registry, catalogue=catalogue)
            effect = {'run_id': 'run-1', 'effect_id': 'effect-1', 'request_digest': 'a' * 64}
            decision = {**effect, 'outcome': 'allow', 'expires_at_ms': NOW + 100}
            reply = registered_gate(route, effect, decision, now_ms=NOW, registry=registry, catalogue=catalogue)
            self.assertEqual(reply['reason_code'], 'gate_decision_invalid')
            self.assertEqual(config[2]['installed.stubprov'].effects, [])
            self.assertEqual(config[2]['installed.stubprov'].calls, [])

    @requirements('PP-2.1', 'PP-5.1')
    def test_low3_dispatch_calls_registered_launch_and_capture(self):
        import ast
        import inspect
        from codex_agents import bridge
        tree = ast.parse(inspect.getsource(bridge.dispatch))
        calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        self.assertIn('launch_registered', calls)
        self.assertIn('capture_registered_result', calls)

    @requirements('PP-4.2')
    def test_low3_production_admission_calls_registered_boundary(self):
        from codex_agents import admission_metadata as admission
        with mock.patch.object(admission, 'admit_registered', wraps=admission.admit_registered) as boundary:
            answer = admission.evaluate_admission(provider='codex', identities=[], attestations=[], billing=[],
                headroom=[], prior_claude_admissions=set(), environ={}, now_ms=100)
        self.assertEqual(answer['reason_code'], 'admission_policy_unavailable')
        boundary.assert_called_once()

    @requirements('PP-2.2', 'PP-5.2')
    def test_low4_health_private_scratch_is_removed(self):
        from codex_agents import providers
        from codex_agents.health_monitor import registered_provider_health
        registry, catalogue = installed_context()
        seen = []
        def output(*args, **kwargs):
            scratch = Path(kwargs['environment']['TMPDIR'])
            self.assertNotEqual(scratch, Path('/tmp'))
            self.assertTrue(scratch.is_dir())
            self.assertEqual(scratch.stat().st_mode & 0o777, 0o700)
            seen.append(scratch)
            return b'codex-cli 0.164.0'
        with mock.patch.object(providers, 'resolve_client', return_value=('/trusted/client', 'a' * 64)), \
                mock.patch.object(providers, '_bounded_output', side_effect=output):
            reply = registered_provider_health('codex', deadline_ms=100, registry=registry, catalogue=catalogue)
        self.assertEqual(reply['status'], 'ok')
        self.assertEqual(len(seen), 1)
        self.assertFalse(seen[0].exists())

    @requirements('PP-6.1')
    def test_low4_admission_range_comes_from_catalogue(self):
        from codex_agents.routing import admission_settings
        policy = json.loads((ORCHESTRATION_ROOT / 'config/routing-policy.json').read_text())
        policy['providers']['codex']['client_versions'] = {'minimum': '99.0.0', 'maximum_exclusive': '100.0.0'}
        self.assertEqual(admission_settings(policy, 'codex')['client_versions'],
                         {'minimum': '0.164.0', 'maximum_exclusive': '0.178.0'})  # S47C-3: widened

    @requirements('PP-7.2')
    def test_low5_disabled_markers_still_make_mixed_host_unknown(self):
        from codex_agents.hosts import detect_host_client, HostClientUnknown
        from codex_agents.installed_catalogue import using_context
        data = json.loads((ORCHESTRATION_ROOT / 'config/provider-registry.json').read_text())
        for row in data['providers']:
            if row['id'] == 'claude':
                row['enabled'] = False
        models = json.loads((ORCHESTRATION_ROOT / 'config/model-catalogue.json').read_text())
        with tempfile.TemporaryDirectory() as directory:
            registry, catalogue = self.fixture(directory, (data, models, installed_adapters()))
            with using_context(registry, catalogue), self.assertRaises(HostClientUnknown):
                detect_host_client({'CODEX_THREAD_ID': 'thread', 'CLAUDECODE': '1'})

    @requirements('PP-6.1', 'PP-7.1')
    def test_low6_probe_route_requires_declared_probe_model(self):
        data = json.loads((ORCHESTRATION_ROOT / 'config/provider-registry.json').read_text())
        models = json.loads((ORCHESTRATION_ROOT / 'config/model-catalogue.json').read_text())
        models['routes']['billing_probe'] = 'claude-opus-5-5'
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(ConfigurationError) as caught:
            self.fixture(directory, (data, models, installed_adapters()))
        self.assertEqual(caught.exception.reason_code, 'capability_unsupported')
        self.assertIn('billing_probe', str(caught.exception))

    @requirements('PP-5.1')
    def test_low3_capture_preserves_unobserved_identity_and_terminal_state(self):
        from codex_agents.result_contracts import capture_registered_result
        registry, catalogue = installed_context()
        route = route_registered({'provider': 'codex', 'model': 'gpt-6.1-sol', 'mode': 'read-only', 'effort': 'high'},
                                 registry=registry, catalogue=catalogue)
        raw = {'observed_model': None, 'usage': {}, 'activity': [], 'raw_result': None,
               'final_result': None, 'terminal_state': None}
        record = capture_registered_result(route, raw, registry=registry, catalogue=catalogue)
        self.assertIsNone(record['observed_model'])
        self.assertIsNone(record['terminal_state'])
        self.assertIsNone(record['usage']['input_tokens'])
