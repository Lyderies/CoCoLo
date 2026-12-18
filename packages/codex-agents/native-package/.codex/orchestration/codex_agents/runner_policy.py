"""RT-18 default policy; loaded explicitly, never at module import by a client."""
DEFAULT_POLICY = {'command': ['claude'],
 'permission_mode': 'auto',
 'codex_command': ['codex'],
 'codex_sandbox': 'workspace-write',
 'codex_exit_wait_s': 10,
 'codex_turn_timeout_s': 3600,
 'codex_window_stop_pct': 90,
 'codex_poll_s': 2,
 'codex_call_grace_s': 120,
 'codex_weights': {'cached': 0.1, 'output': 8},
 # Optional owner limits within the installed Codex reviewed range.
 'codex_version_min': None,
 'codex_version_max': None,
 'autocompact_tokens': 320000,
 'soft_tokens': 200000,
 'hard_tokens': 250000,
 'alert_tokens': 300000,
 'soft_max_responses_without_marker': 40,
 'alert_no_safe_point_s': 900,
 'first_context_max': 120000,
 'min_session_responses': 25,
 'min_session_seconds': 1800,
 'max_handoffs_per_hour': 2,
 'max_handoffs_per_day': 8,
 'max_failed_starts': 2,
 'max_crash_restarts': 3,
 'crash_window_s': 3600,
 'crash_backoff_s': [120, 240, 480],
 'git_timeout_s': 10,
 'session_budget_usd': 25.0,
 'daily_budget_usd': 100.0,
 'owner_quiet_s': 20,
 'close_wait_s': 30,
 'handoff_timeout_s': 300,
 'start_timeout_s': 120,
 'max_handoff_tokens': 2500,
 'lock_files': ['.orch/MERGE_LOCK', '.orch/WIDE_PASS_LOCK', '.orch/INSTALL_LOCK'],
 'children_check': None,
 'children_check_timeout_s': 15,
 'failed_start_backoff_s': 1.0,
 'stop_after_handoffs': None,
 'default_model': 'claude-sonnet-5-5',
 'default_effort': 'medium',
 'required_sections': ['State', 'Open children', 'Git state', 'Next actions', 'Verify first'],
 'preamble': 'You are the orchestrator, continuing from a hand-off written by your previous session. Read '
             'the hand-off below, run its verify-first commands, then continue with its next actions. Do not '
             'repeat finished work.',
 'template': '',
 'default_provider': 'claude',
 'models_requiring_reason': ['claude-opus-5-5']}


# GL-STORE-2: product ceilings, never sourced from policy, environment or project files.
# Zero refuses further spending/restarts/handoffs; stop_after_handoffs=None disables only that optional stop.
CAP_BOUNDS = (
    ('session_budget_usd', 10000, False),
    ('daily_budget_usd', 100000, False),
    ('max_handoffs_per_hour', 100, True),
    ('max_handoffs_per_day', 1000, True),
    ('max_crash_restarts', 100, True),
    ('max_failed_starts', 100, True),
    ('hard_tokens', 2000000, True),
    ('stop_after_handoffs', 1000, True),
)
POLICY_NAME = 'runner-policy.json'
POLICY_MAX_BYTES = 64 * 1024
PATH_REFUSAL = ('Runner policy files must live in owner state and use the installed policy loader; '
                'use cocolo orch policy to change caps. Caller-selected files are refused.')


def cap_errors(policy):
    errors = []
    for name, maximum, integer in CAP_BOUNDS:
        value = policy.get(name)
        if name == 'stop_after_handoffs' and value is None:
            continue
        # Exact types reject bool and coercion; the bounded comparison also rejects NaN and infinities,
        # without converting a huge integer to float (which could overflow).
        if type(value) not in ((int,) if integer else (int, float)) or not 0 <= value <= maximum:
            kind = 'an integer' if integer else 'a finite number'
            errors.append(f'{name} must be {kind} between 0 and {maximum}; value rejected')
    return errors


def _owner_only():
    import os
    from .child_launch import CHILD_SESSION_MARKER
    if CHILD_SESSION_MARKER in os.environ:
        raise ValueError('Runner policy is owner-only; a child cannot read or change owner policy.')


def decode_policy(text):
    """Strict JSON object: duplicate keys and nonfinite values never choose policy authority."""
    import json

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('duplicate policy field')
            result[key] = value
        return result

    def constant(value):
        raise ValueError('nonfinite policy value is refused')

    try:
        value = json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
    except (ValueError, RecursionError, UnicodeError):
        raise ValueError('Runner policy must be a valid JSON object with unique fields and finite numbers.') from None
    if type(value) is not dict:
        raise ValueError('Runner policy must be a JSON object.')
    return value


def _validated(overrides, *, with_bytes=False):
    from copy import deepcopy
    import json
    from .runner import validate_policy
    if type(overrides) is not dict or any(key not in DEFAULT_POLICY for key in overrides):
        raise ValueError('Runner policy contains unknown fields or is not an object.')
    try:
        encoded = (json.dumps(overrides, allow_nan=False, sort_keys=True) + '\n').encode('utf-8')
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ValueError('Runner policy contains an invalid value.') from None
    if len(encoded) > POLICY_MAX_BYTES:
        raise ValueError('Runner policy exceeds 64 KiB; value rejected.')
    for key, allowed in {'command': ['claude'], 'codex_command': ['codex']}.items():
        if key in overrides and overrides[key] != allowed:
            raise ValueError(key + ' is not in the installed command allow-list')
    policy = deepcopy(DEFAULT_POLICY)
    policy.update(deepcopy(overrides))
    try:
        errors = validate_policy(policy)
    except Exception:
        raise ValueError('Runner policy contains an invalid value.') from None
    if errors:
        raise ValueError('; '.join(errors))
    return (policy, encoded) if with_bytes else policy


def _policy_folder(store):
    """Check every owner-state component using the descriptors used to reach the policy."""
    import os
    import stat
    from . import runner_store
    state = store.root.parent.parent.parent
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = None
    try:
        fd = os.open(state, flags)
        for part in (*store.root.relative_to(state).parts, None):
            info = os.fstat(fd)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
                raise runner_store.StoreRefused('store_not_private')
            if part is not None:
                child = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = child
        result, fd = fd, None  # the caller owns the successfully checked descriptor
        return result
    except FileNotFoundError:
        raise runner_store.StoreRefused('store_missing') from None
    except OSError:
        raise runner_store.StoreRefused(
            'store_unsafe', 'The runner policy folder could not be checked safely; nothing was changed. '
            'Restore an accessible, owner-only state folder without links and try again.') from None
    finally:
        if fd is not None:
            os.close(fd)


def _read(store):
    """Read through anchored descriptors under the store lock; no caller-supplied policy path."""
    import os
    import stat
    from . import runner_records, runner_store
    store.check_anchor(store.root)
    folder = _policy_folder(store)
    try:
        try:
            expected = os.stat(POLICY_NAME, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            return {}
        try:
            fd = runner_records.open_regular(POLICY_NAME, dir_fd=folder)
        except FileNotFoundError:
            raise runner_store.StoreRefused('store_unsafe') from None
        try:
            before = os.fstat(fd)
            if (expected.st_dev, expected.st_ino, expected.st_size, expected.st_mtime_ns, expected.st_ctime_ns) != (
                    before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns):
                raise runner_store.StoreRefused('store_unsafe')
            if before.st_nlink != 1 or before.st_uid != os.geteuid() or stat.S_IMODE(before.st_mode) & 0o077:
                raise runner_store.StoreRefused('store_unsafe')
            if before.st_size > POLICY_MAX_BYTES:
                raise ValueError('Runner policy exceeds 64 KiB; value rejected.')
            raw = runner_records._read_fd(fd, POLICY_MAX_BYTES)
            after = os.fstat(fd)
            if (before.st_size, before.st_mtime_ns, before.st_ctime_ns, before.st_nlink) != (
                    after.st_size, after.st_mtime_ns, after.st_ctime_ns, after.st_nlink):
                raise runner_store.StoreRefused('store_unsafe')
        finally:
            os.close(fd)
    finally:
        os.close(folder)
    if len(raw) > POLICY_MAX_BYTES:
        raise ValueError('Runner policy exceeds 64 KiB; value rejected.')
    return decode_policy(raw)


def read_owner_policy(project, *, state_root=None):
    """Only the registry decides the store. state_root is a host/test seam, never a policy CLI option."""
    from . import runner_store
    _owner_only()
    store = runner_store.open_store(project, state_root)
    with store.locked():
        return _validated(_read(store))


def update_owner_policy(project, changes, *, state_root=None):
    """Owner command's atomic read/validate/write transaction; invalid changes preserve the old bytes."""
    from . import runner_store
    _owner_only()
    _validated(changes)
    store = runner_store.open_store(project, state_root)
    with store.locked():
        previous = _read(store)
        _validated(previous)  # corrupt policy cannot be silently repaired by a partial update
        updated = {**previous, **changes}
        policy, encoded = _validated(updated, with_bytes=True)
        store.write(POLICY_NAME, encoded)
        return policy
