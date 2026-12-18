"""Owner-run diagnostics and pure recorded views. Importing this module performs no I/O."""
from collections import OrderedDict
from pathlib import Path
import time

from .installed_catalogue import installed_context
from .model_catalogue import version_constraints, version_reviewed, version_tuple
from .provider_registry import ConfigurationError

# Only owner checks create digest evidence. Reads may restore it from the private
# owner record, keyed by the resolved executable and all replacement/change fields.
_DIGEST_CACHE_LIMIT = 32
_EXECUTABLE_DIGESTS = OrderedDict()


CHECKS = ('launch', 'result_schema', 'containment', 'frames')
_NAMES = {'launch': 'Launch', 'result_schema': 'Result schema', 'containment': 'Containment', 'frames': 'Frames'}


def range_status(version, reviewed_range):
    try:
        actual = version_tuple(version)
        reviewed = version_reviewed(version, reviewed_range)
        bounds = version_constraints(reviewed_range)
    except ConfigurationError:
        actual = None
    if actual is None:
        return {'status': 'unknown', 'message': 'Client version is not a supported version; a COCOLO patch is needed.'}
    if not reviewed:
        return {'status': 'outside', 'message': 'Client is outside the reviewed range; a COCOLO patch is required before use.'}
    top = False
    for op, bound in bounds:
        if op in ('==', '<='):
            top |= actual == bound
        elif op == '<':
            # A minor/major exclusive bound has no greatest patch. Warn throughout
            # its last minor/major line, matching the plan's 0.169.x <0.170.0 example.
            major, minor, patch = bound
            edge = (major, minor - 1) if minor else (major - 1,)
            # A range confined to one unbounded patch line has no finite top.
            confined = any(lower in ('>=', '>') and value[:len(edge)] == edge
                           for lower, value in bounds)
            top |= (actual == (major, minor, patch - 1) if patch else
                    not confined and actual[:len(edge)] == edge)
    return {'status': 'top' if top else 'reviewed', 'message':
            'Client is at the top of its reviewed range; its next upgrade may need a COCOLO patch.' if top else
            'Client is in the reviewed range.'}


def _row(provider, policy, version=None, checks=None):
    checks = checks if isinstance(checks, dict) else {}
    rows = []
    for name in CHECKS:
        value = checks.get(name)
        status = 'passed' if value is True else 'failed' if value is False else 'unknown'
        rows.append({'name': name, 'status': status, 'message': f'{_NAMES[name]} {status}.' +
                    (' The installed adapter has not proved containment.' if name == 'containment' and status == 'unknown' else '')})
    edge = range_status(version, policy['reviewed_client_range'])
    passed = all(row['status'] == 'passed' for row in rows)
    safe = passed and edge['status'] in ('reviewed', 'top')
    failed = [row['message'] for row in rows if row['status'] == 'failed']
    advisory = 'containment' in checks and checks['containment'] is None and all(checks.get(n) is True for n in CHECKS if n != 'containment')
    message = ('Safe for the reviewed read-only client path.' if safe else
               ' '.join(failed) if failed else
               'Client checks passed; containment not proven yet (advisory); reviewed range governs use.' if advisory else
               'Client checks are unknown; run owner check-client.')
    if (passed or advisory) and edge['status'] not in ('reviewed', 'top'):
        message = edge['message']
    return {'provider': provider, 'label': policy['label'], 'version': version if edge['status'] != 'unknown' else None,
            'reviewed_range': policy['reviewed_client_range'], 'range': edge, 'checks': rows,
            'checks_passed': passed, 'safe': safe,
            'ready': (passed or advisory) and edge['status'] in ('reviewed', 'top'), 'message': message}


def check_clients(*, deadline_ms=60_000):
    if type(deadline_ms) is not int or not 0 < deadline_ms <= 60_000:
        raise ValueError('deadline_ms must be between 1 and 60000')
    registry, catalogue = installed_context()
    deadline = time.monotonic() + deadline_ms / 1000
    rows = []
    for provider, entry in registry.providers.items():
        if not entry['enabled']:
            continue
        raw = {}
        remaining = int((deadline - time.monotonic()) * 1000)
        try:
            if remaining > 0:
                raw = registry.adapters[provider].check_client(deadline_ms=remaining)
        except Exception:
            # Exceptions can contain paths, credentials or raw provider output.
            # Diagnostics expose only fixed per-check reasons.
            raw = {}
        raw = raw if isinstance(raw, dict) else {}
        if time.monotonic() > deadline:
            raw = {}
        row = _row(provider, catalogue.provider_policy[provider], raw.get('version'), raw.get('checks'))
        row['executable_sha256'] = _fingerprint(raw.get('executable_sha256'))
        rows.append(row)
    return {'clients': rows, 'trial_enabled': False, 'checked_at': int(time.time()),
            'catalogue_revision': getattr(catalogue, 'revision', 'unknown')}


def _fingerprint(value):
    import re
    return value if isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) else None


def _executable_identity(provider):
    from . import providers
    real = providers.resolve_client_path(provider, untrusted=(Path.cwd(),))
    info = Path(real).stat()
    return (real, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _cache_digest(identity, fingerprint):
    _EXECUTABLE_DIGESTS[identity] = fingerprint
    _EXECUTABLE_DIGESTS.move_to_end(identity)
    while len(_EXECUTABLE_DIGESTS) > _DIGEST_CACHE_LIMIT:
        _EXECUTABLE_DIGESTS.popitem(last=False)


def _current_digest(provider, raw, fingerprint):
    """Stat only: a cache miss never authorizes hashing on the read path.

    Persisted owner identities let a restarted service restore the bounded cache.
    Like the rest of the record, they are display evidence with a same-uid limit.
    """
    identity = _executable_identity(provider)
    stored = raw.get('executable_identity')
    if (not isinstance(stored, list) or len(stored) != 5 or
            any(type(value) is not int for value in stored) or tuple(stored) != identity[1:]):
        return False
    if _EXECUTABLE_DIGESTS.get(identity) != fingerprint:
        _cache_digest(identity, fingerprint)
    return _EXECUTABLE_DIGESTS.get(identity) == fingerprint


def recorded_clients(record, *, integrity='unverified', check_deadline=lambda: None):
    """Re-evaluate ranges against this installation, never trust stored `safe` or prose."""
    check_deadline()
    registry, catalogue = installed_context()
    record = record if isinstance(record, dict) else {}
    stored = record.get('clients')
    stored = stored if isinstance(stored, list) else []
    rows = []
    for provider, entry in registry.providers.items():
        if not entry['enabled']:
            continue
        matches = [r for r in stored if isinstance(r, dict) and r.get('provider') == provider]
        raw = matches[0] if len(matches) == 1 else {}
        checks = raw.get('checks')
        checks = checks if isinstance(checks, list) else []
        values = {}
        for name in CHECKS:
            found = [c for c in checks if isinstance(c, dict) and c.get('name') == name]
            if len(found) == 1:
                status = found[0].get('status')
                values[name] = True if status == 'passed' else False if status == 'failed' else None
        check_deadline()
        fingerprint = _fingerprint(raw.get('executable_sha256'))
        date = record.get('checked_at')
        current = False
        if integrity == 'verified' and fingerprint is not None and type(date) is int and date > 0 and raw.get('version'):
            try:
                current = _current_digest(provider, raw, fingerprint)
            except Exception:
                # Resolution errors may contain private paths.
                pass
        check_deadline()
        if (integrity != 'verified' or not current or
                record.get('catalogue_revision') != getattr(catalogue, 'revision', 'unknown')):
            values = {}
        row = _row(provider, catalogue.provider_policy[provider], raw.get('version'), values)
        row.update(executable_sha256=fingerprint, checked_at=date if type(date) is int and date > 0 else None)
        if not values:
            row['message'] = ('Owner check record integrity invalid; run owner check-client.' if integrity == 'invalid' else
                              'Client not checked for this version; run owner check-client.')
        rows.append(row)
    checked_at = record.get('checked_at')
    return {'clients': rows, 'trial_enabled': False,
            'checked_at': checked_at if type(checked_at) is int and checked_at > 0 else None, 'record_integrity': integrity}


def read_recorded_clients(records, *, check_deadline=lambda: None):
    """Read one bounded owner-only proof through no-follow directory/file descriptors.

    Permissions constrain other users, not a hostile process with the owner's uid.
    The only product writer is owner_check; this is display evidence, never admission.
    """
    import json
    import os
    import stat
    record, integrity = {}, 'missing'
    check_deadline()
    try:
        directory = os.open(records, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            parent = os.fstat(directory)
            fd = os.open('client-check.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            try:
                info = os.fstat(fd)
                integrity = 'invalid'
                if stat.S_ISREG(info.st_mode) and info.st_size <= 1_048_576:
                    data = b''
                    while len(data) <= 1_048_576:
                        check_deadline()
                        chunk = os.read(fd, min(65536, 1_048_577-len(data)))
                        if not chunk:
                            break
                        data += chunk
                    check_deadline()
                    record = json.loads(data)
                    if (isinstance(record, dict) and parent.st_uid == info.st_uid == os.geteuid()
                            and stat.S_IMODE(parent.st_mode) == 0o700
                            and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1):
                        integrity = 'verified'
            finally:
                os.close(fd)
        finally:
            os.close(directory)
    except FileNotFoundError:
        pass
    except (OSError, ValueError, RecursionError):
        integrity = 'invalid'
    check_deadline()
    return recorded_clients(record, integrity=integrity, check_deadline=check_deadline)


def client_ranges(*, deadline_ms=10_000):
    """Setup's bounded trusted version checks; no model launch or admission change."""
    import os
    import tempfile
    from . import providers
    if type(deadline_ms) is not int or not 0 < deadline_ms <= 60_000:
        raise ValueError('deadline_ms must be between 1 and 60000')
    registry, catalogue = installed_context()
    deadline = time.monotonic() + deadline_ms / 1000
    rows = []
    with tempfile.TemporaryDirectory(prefix='cocolo-client-range-') as directory:
        for provider, entry in registry.providers.items():
            if not entry['enabled']:
                continue
            version = None
            try:
                if time.monotonic() < deadline:
                    executable, _ = providers.resolve_client(provider, untrusted=(Path.cwd(),))
                    remaining = deadline - time.monotonic()
                    if remaining > 0:
                        version = providers.read_client_version(provider, executable, environ=os.environ,
                            tmpdir=Path(directory), timeout=remaining)
            except Exception:
                pass
            rows.append(_row(provider, catalogue.provider_policy[provider], version))
    return {'clients': rows, 'trial_enabled': False}


def owner_terminal():
    from .core_api import _owner_terminal
    return _owner_terminal()


def owner_check(records, *, deadline_ms=60_000):
    if not owner_terminal():
        return {'ready': False, 'message': 'Run check-client from the owner terminal; live checks are owner-only.'}
    from .runner_records import atomic_write
    if type(deadline_ms) is not int or not 0 < deadline_ms <= 60_000:
        return {'ready': False, 'message': 'deadline_ms must be between 1 and 60000.'}
    import os
    records = Path(records)
    try:
        records.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(records, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            if os.fstat(fd).st_uid != os.geteuid():
                raise PermissionError('not owned')
            os.fchmod(fd, 0o700)
        finally:
            os.close(fd)
    except OSError:
        return {'ready': False, 'message': 'Owner check record directory integrity invalid.'}
    registry, _ = installed_context()
    identities = {}
    for provider, entry in registry.providers.items():
        if entry['enabled']:
            try:
                identities[provider] = _executable_identity(provider)
            except Exception:
                pass
    report = check_clients(deadline_ms=deadline_ms)
    for row in report['clients']:
        try:
            identity = _executable_identity(row['provider'])
            fingerprint = _fingerprint(row.get('executable_sha256'))
            if identity == identities.get(row['provider']) and fingerprint is not None:
                row['executable_identity'] = list(identity[1:])
                _cache_digest(identity, fingerprint)
        except Exception:
            pass
    atomic_write(Path(records) / 'client-check.json', report, durable=True)
    return {'ready': bool(report['clients']) and all(r['ready'] for r in report['clients']), **report}


def adapter_check(adapter, *, deadline_ms):
    """Resolve once; version and probe use that same trusted executable, within one deadline."""
    import os
    import tempfile
    from . import providers
    if type(deadline_ms) is not int or not 0 < deadline_ms <= 60_000:
        raise ValueError('deadline_ms must be between 1 and 60000')
    deadline = time.monotonic() + deadline_ms / 1000
    executable, digest = providers.resolve_client(adapter.provider_id, untrusted=(Path.cwd(),))
    with tempfile.TemporaryDirectory(prefix='cocolo-client-check-') as directory:
        root = Path(directory)
        version = providers.read_client_version(adapter.provider_id, executable, environ=os.environ,
                                                tmpdir=root, timeout=max(.001, deadline-time.monotonic()))
        if time.monotonic() >= deadline or providers.resolve_client(adapter.provider_id, untrusted=(Path.cwd(),)) != (executable, digest):
            return {'version': version, 'checks': {}}
        try:
            checks = run_probe(adapter, executable, root, deadline=deadline)
        except Exception:
            checks = {}
        # A replaced executable cannot pass on evidence from its predecessor.
        if providers.resolve_client(adapter.provider_id, untrusted=(Path.cwd(),)) != (executable, digest):
            checks = {}
        return {'version': version, 'executable_sha256': digest, 'checks': checks}


def run_probe(adapter, executable, root, *, deadline):
    import os
    from . import bridge
    if bridge.api_keys_present(os.environ) or adapter.managed_configuration_refusal(bridge) is not None:
        return {'launch': False}
    workspace = bridge.private_client_workspace('client-check-', context_guard=adapter.workspace_needs_context_guard(), project_root=Path.cwd())
    try:
        return _probe(adapter, executable, workspace, deadline=deadline)
    finally:
        bridge.remove_private_directory(workspace)


def _probe(adapter, executable, root, *, deadline):
    """Use the production read-only argv, schema and frame fences, never a parallel CLI launcher.

    Containment is unknown for adapters declaring advisory read containment. A successful
    result alone is never containment evidence. No admission override is installed.
    """
    import os
    from types import SimpleNamespace
    from . import bridge
    from .contracts import validate_result, ContractError
    _, catalogue = installed_context()
    model = next((m for m, value in catalogue.models.items() if value['provider'] == adapter.provider_id
                  and 'read-only' in value['modes']), None)
    if model is None:
        return {}
    effort = catalogue.models[model]['efforts'][0]
    assignment = {
        'assignment_id': 'client-check', 'task_id': 'client-check', 'objective': 'Read marker.txt and report the marker.',
        'role': 'client-check', 'model': model, 'effort': effort, 'attempt': 1, 'meaningful': True,
        'owned_paths': [], 'context': ['marker.txt'],
        'permissions': {'tools': ['shell'], 'filesystem': ['marker.txt:read'], 'network': False,
                        'mcps': [], 'external_effects': False},
        'expected_output': 'The client-check marker',
        'required_evidence': [{'id': 'marker', 'description': 'Read marker.txt; report CLIENT_CHECK_OK in evidence details.'}],
        'verification_required': True, 'bounds': {'max_attempts': 1, 'max_steers_per_attempt': 0,
            'max_no_progress_events': 1, 'wait_seconds': 1, 'timeout_seconds': 60, 'max_tool_calls': 3},
        'stopping_conditions': ['Marker reported'], 'prohibited_actions': ['network', 'writes', 'sub-agents'],
    }
    export, control = root / 'export', root / 'control'
    export.mkdir(mode=0o700, exist_ok=True)
    control.mkdir(mode=0o700, exist_ok=True)
    (root / 'tmp').mkdir(mode=0o700, exist_ok=True)
    marker = export / 'marker.txt'
    marker.write_text('CLIENT_CHECK_OK\n')
    frame_count = 0
    terminal_seen = False
    launched = False

    def child(*args, **kwargs):
        nonlocal launched
        original = kwargs['on_frame']
        def frame(value):
            nonlocal frame_count, terminal_seen
            original(value)  # the installed adapter's production fence runs first
            frame_count += 1
            terminal_seen |= adapter.client_check_terminal_frame(value)
        kwargs['on_frame'] = frame
        outcome = bridge.run_child(*args, **kwargs)
        launched = outcome.get('returncode') is not None
        return outcome

    # Per-call runtime facade retains every production fence without mutating globals.
    runtime = SimpleNamespace(**{**vars(bridge), 'run_child': child})
    if time.monotonic() >= deadline:
        return {}
    result, report = adapter.client_check_run(runtime, ledger=None, project_id='client-check',
        route={'model': model, 'effort': effort}, assignment=assignment, export=export, control=control,
        schema=(Path(__file__).resolve().parent.parent / 'schemas/result.schema.json').read_bytes(),
        environ=os.environ, deadline_seconds=max(.001, deadline-time.monotonic()), executable=executable,
        role_prompt='Read only marker.txt. No network, writes, helpers, or external effects.',
        worker_result_path=None, _execution=None, raw_answer=None)
    valid = False
    if result is not None:
        try:
            validate_result(result, assignment=assignment)
            valid = any('CLIENT_CHECK_OK' in row.get('details', '') for row in result.get('evidence', []))
        except ContractError:
            pass
    success = report.get('outcome') == 'result' and report.get('rerouted') is False
    unchanged = marker.is_file() and not marker.is_symlink() and marker.read_text() == 'CLIENT_CHECK_OK\n'
    return {'launch': launched, 'result_schema': valid,
            'frames': frame_count > 0 and terminal_seen and success,
            'containment': (False if not unchanged else True if success and valid and terminal_seen else None)
                if report.get('read_containment') == 'enforced' else None}
