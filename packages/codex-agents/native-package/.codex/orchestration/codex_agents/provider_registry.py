"""Trusted installed adapters. Configuration selects objects; it never imports code."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from .immutable_import import snapshot, parse_json
from types import MappingProxyType
from typing import Any, Protocol

MODES = frozenset({'read-only', 'contained-write'})


class ConfigurationError(ValueError):
    def __init__(self, reason_code: str, message: str):
        self.reason_code = reason_code
        super().__init__(message)


class ProviderAdapter(Protocol):
    provider_id: str
    version: str
    api_version: int
    efforts: tuple[str, ...]
    modes: tuple[str, ...]

    def prepare(self, request: dict) -> Any: ...
    def launch(self, prepared: Any) -> dict: ...
    def stop(self, run_id: str, *, deadline_ms: int) -> dict: ...
    def health(self, *, deadline_ms: int) -> dict: ...
    def normalize_observation(self, raw: Any) -> dict: ...
    def normalize_usage(self, raw: Any) -> dict: ...
    def capture(self, raw: Any) -> dict: ...


class ContainerProviderAdapter(ProviderAdapter, Protocol):
    """S20 optional contained-login/command interface on installed adapter objects.

    Host read-only adapters keep the base interface. Container callers require
    these command builders; they never resolve a host client or owner login.
    """
    def container_login_command(self) -> tuple[str, ...]: ...
    def container_command(self, request: dict) -> tuple[str, ...]: ...
    def container_stdin(self, request: dict) -> bytes: ...


def fail(code, field, value):
    raise ConfigurationError(code, f'{field}: {value!r}')


def closed(value, fields, label):
    if not isinstance(value, dict):
        fail('field_unknown', label, value)
    extra = value.keys() - fields
    missing = fields - value.keys()
    if extra or missing:
        fail('field_unknown', label, sorted(extra or missing))
    return value


def string(value, field):
    if not isinstance(value, str) or not value or len(value) > 4096:
        fail('field_unknown', field, value)
    return value


def strings(value, field, *, nonempty=False):
    if not isinstance(value, list) or (nonempty and not value):
        fail('field_unknown', field, value)
    seen = set()
    for item in value:
        string(item, field)
        if item in seen:
            fail('duplicate_id', field, item)
        seen.add(item)
    return value


def read_configuration(path, fields):
    def pairs(items):
        answer = {}
        for key, value in items:
            if key in answer:
                fail('duplicate_key', 'JSON key', key)
            answer[key] = value
        return answer

    try:
        raw = snapshot(path, 1_048_576)
        if len(raw) > 1_048_576:
            fail('field_unknown', 'configuration size', len(raw))
        data = parse_json(raw, object_pairs_hook=pairs,
                          parse_constant=lambda value: fail('field_unknown', 'JSON number', value))
    except ConfigurationError:
        raise
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        raise ConfigurationError('field_unknown', f'configuration {path}: {exc}') from exc
    closed(data, fields, 'configuration')
    if type(data['schema_version']) is not int or data['schema_version'] != 1:
        fail('schema_unsupported', 'schema_version', data['schema_version'])
    string(data['revision'], 'revision')
    return data


def freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(map(freeze, value))
    return value


def thaw(value):
    if isinstance(value, Mapping):
        return {key: thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return list(map(thaw, value))
    return value


@dataclass(frozen=True)
class Registry:
    revision: str
    providers: Mapping
    adapters: Mapping
    hosts: Mapping
    retained: Mapping

    def resolve_provider(self, provider_id):
        if not isinstance(provider_id, str) or provider_id not in self.providers:
            fail('provider_unknown', 'provider', provider_id)
        if not self.providers[provider_id]['enabled']:
            fail('provider_disabled', 'provider', provider_id)
        return self.adapters[provider_id]

    def resolve_host_client(self, host_client_id):
        if not isinstance(host_client_id, str) or host_client_id not in self.hosts:
            fail('provider_unknown', 'host_client', host_client_id)
        return self.resolve_provider(self.hosts[host_client_id])

    def pinned_adapter(self, route):
        pin = (route['provider'], route['adapter_version'])
        if pin not in self.retained:
            fail('version_unsupported', 'pinned adapter', pin)
        return self.retained[pin]


def write_gate_ready(adapter, *, run_id=None, attempt_id=None):
    """Only the trusted adapter can attest its enabled, live bound transport."""
    ready = getattr(adapter, 'gate_ready', None)
    try:
        return (getattr(adapter, 'write_transport_enabled', False) is True
                and callable(getattr(adapter, 'gate', None)) and callable(ready)
                and ready(run_id=run_id, attempt_id=attempt_id) is True)
    except Exception:
        return False


def load_registry(path, *, trusted_adapters):
    data = read_configuration(path, {'schema_version', 'revision', 'providers'})
    if not isinstance(data['providers'], list):
        fail('field_unknown', 'providers', data['providers'])
    providers, adapters, hosts, retained = {}, {}, {}, {}
    for entry in data['providers']:
        closed(entry, {'id', 'adapter', 'adapter_version', 'enabled', 'host_clients'}, 'provider')
        provider = string(entry['id'], 'provider.id')
        from .stored_providers import valid_provider_id
        if not valid_provider_id(provider):  # S17c PP-8.4: the one syntax stores and wires rely on
            fail('field_unknown', 'provider.id', provider)
        if provider in providers:
            fail('duplicate_id', 'provider.id', provider)
        key = string(entry['adapter'], 'adapter')
        if key not in trusted_adapters:
            fail('adapter_untrusted', 'adapter', key)
        adapter = trusted_adapters[key]
        if adapter.provider_id != provider:
            fail('provider_mismatch', 'adapter.provider_id', provider)
        if type(adapter.api_version) is not int or adapter.api_version != 1:
            fail('version_unsupported', 'api_version', adapter.api_version)
        if entry['adapter_version'] != adapter.version:
            fail('version_unsupported', 'adapter_version', entry['adapter_version'])
        string(adapter.version, 'adapter_version')
        if type(entry['enabled']) is not bool:
            fail('field_unknown', 'enabled', entry['enabled'])
        strings(entry['host_clients'], 'host_clients')
        for mode in adapter.modes:
            if mode not in MODES:
                fail('capability_unsupported', provider, mode)
        if 'contained-write' in adapter.modes and not write_gate_ready(adapter):
            fail('capability_unsupported', 'write gate', provider)
        for host in entry['host_clients']:
            if host in hosts:
                fail('duplicate_id', 'host_clients', host)
            hosts[host] = provider
        providers[provider], adapters[provider] = entry, adapter
    # Only installer-supplied objects are addressable by active-run pins. Never
    # substitute the current provider version for a retained version.
    for adapter in trusted_adapters.values():
        pin = (adapter.provider_id, adapter.version)
        if pin in retained and retained[pin] is not adapter:
            fail('duplicate_id', 'installed adapter version', pin)
        retained[pin] = adapter
    return Registry(data['revision'], freeze(providers), MappingProxyType(adapters),
                    freeze(hosts), MappingProxyType(retained))
