"""Installed adapter parity and catalogue integration beyond the injected RED fixture."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements
from tests.test_s17c_provider_adapters import configuration
from codex_agents.adapters import installed_adapters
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
                self.assertFalse(callable(getattr(adapter, 'gate', None)))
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
        self.assertEqual(len(catalogue.models), 11)
        # These historical model identities were accepted before this refactor.
        for identifier in ('gpt-5.6-luna', 'gpt-5.6-terra', 'gpt-6.1-terra'):
            self.assertIn(identifier, catalogue.models)
        with self.assertRaises(TypeError):
            catalogue.models['new'] = {}
        with self.assertRaises(TypeError):
            catalogue.models[next(iter(catalogue.models))]['provider'] = 'different'
        with self.assertRaises(TypeError):
            registry.providers['new'] = {}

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
