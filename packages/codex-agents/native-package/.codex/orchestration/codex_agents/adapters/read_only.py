"""Shared mechanics for installed read-only adapters; no provider inference.

A stop request uses the owner's execution supervisor. Only the shared lifecycle can
prove process death and release capacity; a request is never a terminal receipt.
"""
from ..child_launch import child_launch, native_refusal
from copy import deepcopy
import json
import os
from pathlib import Path
import time
import tempfile

from ..provider_registry import ConfigurationError
from ..contained_arguments import contained_arguments


class ReadOnlyAdapter:
    def prepare_container_bridge(self, execution, arguments, stdin_data, workspace):
        """Bind the adapter's bridge plan only when this owned run uses containers."""
        from ..owned_execution import ExecutionTicket
        if type(execution) is not ExecutionTicket or not execution.container_enabled():
            return False
        execution.prepare_container(self, {'bridge_argv': tuple(arguments), 'bridge_stdin': stdin_data,
                                          'workspace': str(workspace)}, workspace)
        return True

    def container_bridge_command(self, request, executable):
        self._container_bridge_request(request)
        root = request['workspace'].rstrip('/')
        def mapped(value, option):
            path = Path(value)
            if (not path.is_absolute() or '..' in path.parts
                    or not (value == root or value.startswith(root + '/'))
                    or not Path(os.path.realpath(value)).is_relative_to(Path(os.path.realpath(root)))):
                raise ValueError('contained bridge path is outside the mapped workspace')
            if option in {'-o', '--output-last-message'} and value == root + '/control/last-message.json':
                return '/tmp/cocolo-last-message.json'
            return '/workspace' + value[len(root):]

        try:
            arguments = contained_arguments(self.provider_id, request['bridge_argv'][1:], mapped)
        except ValueError as exc:
            raise ValueError(f'contained bridge: {exc}') from None
        return ('/bin/sh', '-c', 'cd /workspace/export && exec "$@"', 'cocolo-reader', executable, *arguments)

    @staticmethod
    def _container_bridge_request(request):
        required = {'bridge_argv', 'bridge_stdin', 'workspace'}
        if (not isinstance(request, dict) or not required <= request.keys()
                or request.keys() - required - {'prompt'}
                or not isinstance(request['workspace'], str) or not os.path.isabs(request['workspace'])
                or not isinstance(request['bridge_argv'], (tuple, list))
                or any(not isinstance(value, str) or '\0' in value for value in request['bridge_argv'])):
            raise ValueError('invalid contained bridge request; owner fields are not accepted')

    def container_bridge_stdin(self, request):
        from ..bridge import MAX_STDIN_BYTES
        self._container_bridge_request(request)
        raw = request['bridge_stdin']
        if type(raw) is not bytes or len(raw) > MAX_STDIN_BYTES:
            raise ValueError('invalid contained bridge stdin')
        root = request['workspace'] + '/'
        # Claude's stream JSON (and context JSON embedded in prompts) escapes quotes,
        # backslashes and non-ASCII characters. Replace encoded spellings before raw text.
        mapped = raw
        for encoded in (json.dumps(root)[1:-1].encode(), json.dumps(root, ensure_ascii=False)[1:-1].encode(), root.encode()):
            mapped = mapped.replace(encoded, b'/workspace/')
        if len(mapped) > MAX_STDIN_BYTES:
            raise ValueError('mapped contained bridge stdin is too large')
        return mapped

    def check_client(self, *, deadline_ms):
        from ..client_check import adapter_check
        return adapter_check(self, deadline_ms=deadline_ms)

    def stop(self, run_id, *, deadline_ms):
        from ..owned_execution import ExecutionCustodyError, ExecutionSupervisor
        if type(deadline_ms) is not int or deadline_ms <= 0:
            raise ValueError('stop deadline_ms must be positive')
        if type(run_id) is not ExecutionSupervisor:
            raise ExecutionCustodyError()
        run_id.request_stop()
        return {'state': 'stop_requested'}

    def health(self, *, deadline_ms):
        from .. import providers
        if type(deadline_ms) is not int or not 0 < deadline_ms <= 60_000:
            raise ValueError('health deadline_ms must be between 1 and 60000')
        deadline = time.monotonic() + deadline_ms / 1000
        refusal = native_refusal(self.provider_id, 'restricted')
        if refusal is not None:  # GL-SCOPE-1: unavailable here, in plain words, while a runner session exists
            return {'provider': self.provider_id, 'status': 'unavailable', 'message': refusal}
        try:
            executable, _ = providers.resolve_client(self.provider_id)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('client resolution deadline')
            with tempfile.TemporaryDirectory(prefix='provider-health-') as directory:
                launch = child_launch(self.provider_id, [executable, '--version'],
                    providers.client_environment({}, Path(directory)), purpose='diagnostic')
                output = providers._bounded_output(
                    launch.argv, environment=launch.environment,
                    timeout=remaining, popen=providers.subprocess.Popen,
                )
        except providers.ObservationError as exc:
            if exc.reason_code == 'observation_timed_out':
                raise TimeoutError(f'{self.provider_id}: diagnostics timed out') from exc
            if exc.reason_code != 'client_unavailable':
                raise
            return {'provider': self.provider_id, 'status': 'unavailable',
                    'message': f'{self.provider_id}: trusted client is unavailable'}
        version = self.parse_client_version(output)
        if time.monotonic() >= deadline:
            raise TimeoutError('client version deadline')
        from ..installed_catalogue import installed_context
        from ..model_catalogue import version_reviewed
        policy = installed_context()[1].provider_policy[self.provider_id]
        if version is None or not version_reviewed(version, policy['reviewed_client_range']):
            return {'provider': self.provider_id, 'status': 'unavailable',
                    'message': f'{self.provider_id}: client version is not reviewed'}
        return {'provider': self.provider_id, 'status': 'ok',
                'message': f'{self.provider_id}: reviewed client {version}; login is not checked'}

    def normalize_usage(self, raw):
        if not isinstance(raw, dict):
            raw = {}
        def count(field):
            value = raw.get(field)
            return value if type(value) is int and value >= 0 else None
        return {field: count(field) for field in ('input_tokens', 'output_tokens', 'limit', 'reset_at_ms')}

    def normalize_observation(self, raw):
        """Interpret actual identity/billing/headroom evidence, retaining unknowns."""
        from ..admission_metadata import _headroom_state
        raw = raw if isinstance(raw, dict) else {}
        identity, billing, headroom = (raw.get(name) for name in ('identity', 'billing', 'headroom'))
        identity = identity if isinstance(identity, dict) and identity.get('provider') == self.provider_id else None
        billing = billing if isinstance(billing, dict) and billing.get('provider') == self.provider_id else None
        headroom = headroom if isinstance(headroom, dict) and headroom.get('provider') == self.provider_id else None
        fingerprint = identity.get('account_fingerprint') if identity is not None else None
        if billing is not None and billing.get('account_fingerprint') != fingerprint:
            billing = None
        if headroom is not None and headroom.get('account_fingerprint') != fingerprint:
            headroom = None
        eligible = None if identity is None else self.identity_refusal(identity) is None
        paid = None if billing is None else billing.get('paid_usage_usable')
        windows = [] if headroom is None else headroom['windows']
        used = [w['used_percent'] for w in windows if w['used_percent'] is not None]
        resets = [w['resets_at'] for w in windows if w['resets_at'] is not None]
        state = None if headroom is None else _headroom_state(self.provider_id, headroom,
                            headroom['observed_at_ms'], unknown_when_unmeasured=True)
        return {'identity': fingerprint if eligible else None,
                'billing_eligible': None if eligible is None or paid is None else eligible and paid is False,
                'spend_allowed': None if billing is None else self.spend_allowed(billing),
                'headroom_percent': None if not used else 100 - max(used),
                'capacity_available': raw.get('capacity_available'),
                'available': None if state is None else state != 'exhausted',
                'limit': None, 'reset_at_ms': min(resets, default=None)}

    def capture(self, raw):
        fields = {'observed_model', 'usage', 'activity', 'raw_result', 'final_result', 'terminal_state'}
        if not isinstance(raw, dict) or raw.keys() != fields:
            raise ConfigurationError('record_invalid', f'{self.provider_id}: capture fields')
        # Do not turn malformed usage into unknown: the shared envelope validator
        # must reject it. Valid client-specific usage enters via normalize_usage.
        usage = raw['usage']
        if not isinstance(usage, dict) or usage.keys() - {'input_tokens', 'output_tokens', 'limit', 'reset_at_ms'}:
            raise ConfigurationError('record_invalid', f'{self.provider_id}: capture usage')
        result = deepcopy(raw)
        result['usage'] = {field: usage.get(field) for field in ('input_tokens', 'output_tokens', 'limit', 'reset_at_ms')}
        return result

    def admission_input_join(self, compatibility_join):
        """Retain the installed indexed evidence window and legacy query hooks."""
        return compatibility_join

    def status_rank(self, status):
        return 0

    def restriction_windows(self, record):
        return record['windows']
