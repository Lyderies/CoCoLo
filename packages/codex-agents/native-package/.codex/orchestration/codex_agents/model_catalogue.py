"""Versioned, explicit model ownership and selection policy; no name inference."""
from __future__ import annotations

from dataclasses import dataclass
import re
from collections.abc import Mapping

from .provider_registry import (MODES, closed, fail, freeze, read_configuration, string, strings)


def version_tuple(value):
    if value is None:
        return None
    if not isinstance(value, str) or re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value) is None:
        fail('version_unsupported', 'client_version', value)
    return tuple(map(int, value.split('.')))


def version_constraints(value):
    string(value, 'reviewed_client_range')
    result = []
    for term in value.split(','):
        match = re.fullmatch(r'(>=|<=|==|>|<)([0-9]+\.[0-9]+\.[0-9]+)', term.strip())
        if match is None:
            fail('version_unsupported', 'reviewed_client_range', value)
        result.append((match[1], version_tuple(match[2])))
    return result


def version_reviewed(value, constraints):
    actual = version_tuple(value)
    if actual is None:
        return False
    return all({'==': actual == bound, '>=': actual >= bound, '<=': actual <= bound,
                '>': actual > bound, '<': actual < bound}[op] for op, bound in version_constraints(constraints))


@dataclass(frozen=True)
class Catalogue:
    revision: str
    models: Mapping
    routes: Mapping
    roles: Mapping
    fallbacks: Mapping
    provider_policy: Mapping

    def provider_for_model(self, model):
        if not isinstance(model, str) or model not in self.models:
            fail('model_unknown', 'model', model)
        return self.models[model]['provider']

    def provider_for_role(self, role):
        if not isinstance(role, str) or role not in self.roles:
            fail('model_unknown', 'role', role)
        return self.provider_for_model(self.roles[role])

    def client_model_refusal(self, model, client_version):
        entry = self.models[model]
        minimum = entry.get('minimum_client_version')
        if minimum is None:
            return None
        try:
            actual = version_tuple(client_version)
        except ValueError:
            actual = None
        if actual is not None and actual >= version_tuple(minimum):
            return None
        resolved = 'unknown' if actual is None else client_version
        return f"{entry['provider']} model {model} requires client >= {minimum}; resolved version is {resolved}"


def load_catalogue(path, *, registry):
    data = read_configuration(path, {'schema_version', 'revision', 'models', 'routes', 'roles',
                                     'fallbacks', 'provider_policy'})
    models = {}
    if not isinstance(data['models'], list):
        fail('field_unknown', 'models', data['models'])
    for entry in data['models']:
        optional = {'minimum_client_version'} & entry.keys() if isinstance(entry, dict) else set()
        closed(entry, {'id', 'provider', 'client_aliases', 'efforts', 'modes', 'helper_models', 'probe_models'}
               | optional, 'model')
        if optional and version_tuple(entry['minimum_client_version']) is None:
            fail('version_unsupported', 'client_version', None)
        identifier = string(entry['id'], 'model.id')
        if identifier in models:
            fail('duplicate_id', 'model.id', identifier)
        provider = string(entry['provider'], 'provider')
        if provider not in registry.providers:
            fail('provider_unknown', 'provider', provider)
        adapter = registry.adapters[provider]  # Disabled models stay valid configuration.
        aliases = entry['client_aliases']
        if not isinstance(aliases, dict) or not aliases:
            fail('field_unknown', 'client_aliases', aliases)
        for host, alias in aliases.items():
            string(alias, 'client_aliases')
            if registry.hosts.get(host) != provider:
                fail('provider_mismatch', 'client_aliases', host)
        for field in ('efforts', 'modes', 'helper_models', 'probe_models'):
            strings(entry[field], field, nonempty=field in ('efforts', 'modes'))
        for field, supported in (('efforts', adapter.efforts), ('modes', set(adapter.modes) & MODES)):
            for value in entry[field]:
                if value not in supported:
                    fail('capability_unsupported', field, value)
        models[identifier] = entry

    def model_reference(identifier):
        if not isinstance(identifier, str) or identifier not in models:
            fail('model_unknown', 'model reference', identifier)

    for entry in models.values():
        for alias in entry['client_aliases'].values():
            if alias in models and models[alias]['provider'] != entry['provider']:
                fail('provider_mismatch', 'client model alias', alias)
        for identifier in (*entry['helper_models'], *entry['probe_models']):
            model_reference(identifier)
            if models[identifier]['provider'] != entry['provider']:
                fail('provider_mismatch', 'helper/probe model', identifier)
    for field in ('routes', 'roles', 'fallbacks', 'provider_policy'):
        if not isinstance(data[field], dict):
            fail('field_unknown', field, data[field])
        for name in data[field]:
            string(name, field)
    for field in ('routes', 'roles'):
        for identifier in data[field].values():
            model_reference(identifier)
    probe = data['routes'].get('billing_probe')
    if probe is not None and not any(
            probe in entry['probe_models'] for entry in models.values()
            if entry['provider'] == models[probe]['provider']):
        fail('capability_unsupported', 'billing_probe requires a declared probe model', probe)
    for identifier, fallbacks in data['fallbacks'].items():
        model_reference(identifier)
        strings(fallbacks, 'fallbacks')
        for fallback in fallbacks:
            model_reference(fallback)
    for provider, policy in data['provider_policy'].items():
        if provider not in registry.providers:
            fail('provider_unknown', 'provider_policy', provider)
        optional = {'children_per_account'} & policy.keys() if isinstance(policy, dict) else set()
        closed(policy, {'label', 'egress', 'reviewed_client_range'} | optional, 'provider_policy')
        if 'children_per_account' in policy:
            limit = policy['children_per_account']
            if type(limit) is not int or limit < 1:
                fail('field_unknown', 'children_per_account', limit)
        string(policy['label'], 'label')
        strings(policy['egress'], 'egress')
        for hostname in policy['egress']:
            if re.fullmatch(r'[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?', hostname) is None:
                fail('field_unknown', 'egress hostname', hostname)
        version_constraints(policy['reviewed_client_range'])
    for provider in registry.providers:
        if provider not in data['provider_policy']:
            fail('field_unknown', 'provider_policy missing', provider)
    return Catalogue(data['revision'], freeze(models), freeze(data['routes']), freeze(data['roles']),
                     freeze(data['fallbacks']), freeze(data['provider_policy']))


def catalogue_schema(schema, *, registry, catalogue):
    """Expand marked enum snapshots without changing any record fields or constraints.

    Shipped schemas retain the generated default enums for standalone tooling.
    Runtime consumers expand them against their validated installation snapshot,
    so adding a configured model requires no schema or Python edit.
    """
    from copy import deepcopy
    result = deepcopy(schema)
    choices = {'providers': registry.providers, 'models': catalogue.models, 'roles': catalogue.roles}

    def visit(node):
        if isinstance(node, dict):
            kind = node.get('x-catalogue-enum')
            if kind is not None:
                if kind not in choices:
                    fail('field_unknown', 'x-catalogue-enum', kind)
                nullable = None in node.get('enum', [])
                node['enum'] = [*sorted(choices[kind]), *([None] if nullable else [])]
            for child in node.values():
                visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)
    visit(result)
    return result


def load_catalogue_schema(path, *, registry, catalogue):
    from .immutable_import import snapshot, parse_json
    return catalogue_schema(parse_json(snapshot(path, 1 << 20)), registry=registry, catalogue=catalogue)
