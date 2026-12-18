"""Lazy installed configuration access for legacy record and routing consumers.

Importing client modules never reads configuration or persistence. Loaders accept
explicit immutable contexts; the installed accessor is only for legacy APIs that
have no context parameter yet. Active operations retain their original snapshots.
"""

from collections.abc import Sequence, Mapping
from functools import lru_cache
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from .contracts import CatalogueSet as CatalogueSet
from .model_catalogue import load_catalogue
from .provider_registry import load_registry


_CURRENT_CONTEXT = ContextVar('provider_catalogue_context', default=None)


def installed_context():
    context = _CURRENT_CONTEXT.get() or _default_context()
    # Callers that resolve installed configuration also establish the matching
    # pure admission policy in their execution context. Cold metadata callers
    # retain the immutable historical compatibility snapshot without I/O.
    from .learning_contracts import _ADMISSION_SEMANTICS
    _ADMISSION_SEMANTICS.set(dict(context[0].adapters))
    return context


@lru_cache(maxsize=1)
def _default_context():
    return load_context(Path(__file__).resolve().parent.parent / 'config')


@contextmanager
def using_context(registry, catalogue):
    """Bind one validated snapshot for legacy call graphs without global mutation."""
    from .learning_contracts import _ADMISSION_SEMANTICS
    semantics_token = _ADMISSION_SEMANTICS.set(dict(registry.adapters))
    token = _CURRENT_CONTEXT.set((registry, catalogue))
    try:
        yield
    finally:
        _CURRENT_CONTEXT.reset(token)
        _ADMISSION_SEMANTICS.reset(semantics_token)


@lru_cache(maxsize=1)
def installed_policy():
    from .immutable_import import snapshot, parse_json
    root = Path(__file__).resolve().parent.parent / 'config'
    return parse_json(snapshot(root / 'routing-policy.json', 1_048_576))


def load_context(configuration_root):
    from .adapters import installed_adapters
    root = Path(configuration_root)
    registry = load_registry(root / 'provider-registry.json', trusted_adapters=installed_adapters())
    catalogue = load_catalogue(root / 'model-catalogue.json', registry=registry)
    return registry, catalogue


class ProviderSequence(Sequence):
    def __getitem__(self, index):
        return tuple(installed_context()[0].providers)[index]

    def __len__(self):
        return len(installed_context()[0].providers)


class ProviderPolicies(Mapping):
    def __getitem__(self, provider):
        return installed_context()[1].provider_policy[provider]['egress']

    def __iter__(self):
        return iter(installed_context()[1].provider_policy)

    def __len__(self):
        return len(installed_context()[1].provider_policy)


def model_provider(model):
    return installed_context()[1].provider_for_model(model)


def model_belongs_to(model, provider):
    registry, catalogue = installed_context()
    return isinstance(model, str) and model in catalogue.models and catalogue.models[model]['provider'] == provider


def selected_model(name):
    return installed_context()[1].routes[name]


def usage_fields(model):
    registry, catalogue = installed_context()
    return registry.adapters[catalogue.provider_for_model(model)].usage_fields


def provider_adapter(provider):
    return installed_context()[0].resolve_provider(provider)


def bootstrap_providers():
    """Installed providers whose adapter declares `billing_bootstrap`: the ones whose pass evidence admission keeps.

    Enabled or not (S17c PP-8.10): disabling a provider stops new selection, it must not let retention prune the
    first-pass and latest-reading evidence a later re-enable needs. Claude's stays protected even if its adapter
    is absent (the frozen historical set)."""
    from .adapters.admission_sql import HISTORICAL_BOOTSTRAP
    registry = installed_context()[0]
    return tuple(sorted({provider for provider, adapter in registry.adapters.items()
                         if getattr(adapter, 'billing_bootstrap', False) is True} | set(HISTORICAL_BOOTSTRAP)))


def verifier_role(provider):
    # Family -> role policy is configuration, while catalogue ownership remains
    # authoritative for the role id itself.
    policy = installed_policy()
    adapter = provider_adapter(provider)
    roles = adapter.policy_roles(policy)
    return roles['verification']


def billing_probe_provider():
    """Only the configured probe route can select a billing probe adapter."""
    registry, catalogue = installed_context()
    model = catalogue.routes.get('billing_probe')
    if model is None:
        from .provider_registry import ConfigurationError
        raise ConfigurationError('capability_unsupported', 'billing_probe: no configured probe route')
    provider = catalogue.provider_for_model(model)
    adapter = registry.resolve_provider(provider)
    if not getattr(adapter, 'needs_billing_probe', False):
        from .provider_registry import ConfigurationError
        raise ConfigurationError('capability_unsupported', f'{provider}: billing probe unavailable')
    return provider


def host_provider(host_client):
    return installed_context()[0].resolve_host_client(host_client).provider_id


def provider_host(provider):
    registry, _ = installed_context()
    registry.resolve_provider(provider)
    hosts = registry.providers[provider]['host_clients']
    if len(hosts) != 1:
        from .provider_registry import ConfigurationError
        raise ConfigurationError('capability_unsupported', f'{provider}: explicit host client required')
    return hosts[0]
