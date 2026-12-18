"""One bounded, user-editable settings source for S9, S10, S19b and S35 (every HM-SPIRAL limit).

No persistence access at import. Call load(account_state_root) to reload. All
consumers use this file, typed values, validation and whole-file fallback.
S19b: the optional `machine` key is CoCoLo's podman machine setting (setup stores
it with `store_machine` after the owner's yes); its folder safety and size floors
are the runtime's checks at use (container_runtime.machine_spec_refusal).
"""
from dataclasses import dataclass, fields
import json
import os
from pathlib import Path
import re
import stat
import tempfile

SETTINGS_BYTES = 4096
MAX_SETTING_INTEGER = 2 ** 63 - 1
MIN_BYTES = 1024 ** 2
FILENAME = 'user-settings.json'
WARNING = 'The user settings could not be read; the default limits are in force.'
MACHINE_KEYS = ('name', 'memory_mib', 'cpus', 'disk_gib', 'workspace_root', 'workspace_base')
MAX_FOLDER_CHARACTERS = 1024
DAY_MS = 24 * 60 * 60 * 1000
# S35: (minimum, maximum) of each spiral limit. A value past its range would switch its alarm off (review
# 040-s35-build HIGH-4), so the ranges are closed; the warning percentage must stay below the stop percentage.
SPIRAL_RANGES = {
    'no_merge_warning_ms': (60_000, 7 * DAY_MS),
    'run_stall_ms': (60_000, DAY_MS),
    'review_round_limit': (2, 20),
    'usage_warning_percent': (1, 98),
    'usage_stop_percent': (2, 100),
    'usage_check_max_age_ms': (60_000, DAY_MS),
    'scope_growth_percent': (100, 1000),
    'drift_window_ms': (60 * 60 * 1000, 7 * DAY_MS),
    'drift_share_percent': (1, 99),
    'drift_min_total_ms': (0, DAY_MS),
}
_MACHINE_NAME = re.compile(r"cocolo(-[a-z0-9]{1,24})?")  # container_runtime's own rule (pinned by S19b tests)


@dataclass(frozen=True)
class MachineSetting:
    """S19b-1: CoCoLo's machine as stored. `spec()` is the runtime's MachineSpec of it."""

    name: str
    memory_mib: int
    cpus: int
    disk_gib: int
    workspace_root: str
    workspace_base: str

    def spec(self):
        from .container_runtime import MachineSpec
        return MachineSpec(name=self.name, workspace_root=self.workspace_root, memory_mib=self.memory_mib,
                           cpus=self.cpus, disk_gib=self.disk_gib, workspace_base=self.workspace_base)

    def stored(self) -> dict:
        return {key: getattr(self, key) for key in MACHINE_KEYS}


@dataclass(frozen=True)
class UserSettings:
    store_size_bytes: int = 8 * 1024 ** 3
    store_growth_bytes_per_day: int = 1024 ** 3
    disk_free_bytes: int = 2 * 1024 ** 3
    disk_free_percent: int = 5
    no_merge_warning_ms: int = 90 * 60 * 1000
    memory_available_percent: int = 10
    # S35 HM-SPIRAL (owner decisions 52, 341: every spiral limit is the user's, with the decided defaults).
    run_stall_ms: int = 10 * 60 * 1000
    review_round_limit: int = 3
    usage_warning_percent: int = 70
    usage_stop_percent: int = 90
    usage_check_max_age_ms: int = 10 * 60 * 1000
    scope_growth_percent: int = 100
    drift_window_ms: int = 24 * 60 * 60 * 1000
    drift_share_percent: int = 50
    drift_min_total_ms: int = 10 * 60 * 1000
    machine: MachineSetting | None = None
    warning: str | None = None


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def _folder(value) -> bool:
    return (type(value) is str and value.startswith('/') and 0 < len(value) <= MAX_FOLDER_CHARACTERS
            and '\0' not in value)


def machine_setting(value) -> MachineSetting:
    """S19b-1: the stored shape, strictly; ValueError (fixed text) for anything else."""
    if type(value) is not dict or set(value) != set(MACHINE_KEYS):
        raise ValueError('the machine setting must have exactly ' + ', '.join(MACHINE_KEYS))
    if type(value['name']) is not str or _MACHINE_NAME.fullmatch(value['name']) is None:
        raise ValueError("the machine setting must name CoCoLo's own machine (cocolo or cocolo-<suffix>)")
    for key in ('memory_mib', 'cpus', 'disk_gib'):
        if type(value[key]) is not int or not 1 <= value[key] <= MAX_SETTING_INTEGER:
            raise ValueError(f'the machine setting {key} must be a whole number of at least 1')
    for key in ('workspace_root', 'workspace_base'):
        if not _folder(value[key]):
            raise ValueError(f'the machine setting {key} must be an absolute folder path')
    return MachineSetting(**value)


def _read(path):
    """The file's settings dict; FileNotFoundError when absent, ValueError/OSError when unusable."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError('unavailable settings')
        raw = stream.read(SETTINGS_BYTES + 1)
    if len(raw) > SETTINGS_BYTES:
        raise ValueError('oversized settings')
    data = json.loads(raw, object_pairs_hook=_unique)
    keys = {field.name for field in fields(UserSettings)} - {'warning'}
    if type(data) is not dict or set(data) - keys:
        raise ValueError('unknown settings')
    for key, value in data.items():
        if key == 'machine':
            machine_setting(value)
            continue
        minimum, maximum = MIN_BYTES, MAX_SETTING_INTEGER
        if key in ('disk_free_percent', 'memory_available_percent'):
            minimum, maximum = 1, 99
        elif key in SPIRAL_RANGES:
            minimum, maximum = SPIRAL_RANGES[key]
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError('invalid limit')
    defaults = UserSettings()
    if (data.get('usage_warning_percent', defaults.usage_warning_percent)
            >= data.get('usage_stop_percent', defaults.usage_stop_percent)):
        raise ValueError('invalid limit')
    return data


def load(root, *, path=None):
    """Missing file uses defaults; invalid file returns defaults and plain warning."""
    try:
        data = _read(Path(path) if path is not None else Path(root) / FILENAME)
        if 'machine' in data:
            data = {**data, 'machine': machine_setting(data['machine'])}
        return UserSettings(**data)
    except FileNotFoundError:
        return UserSettings()
    except (OSError, ValueError, RecursionError):
        return UserSettings(warning=WARNING)


class StoreRefused(ValueError):
    """The setting was not stored; the message is fixed, plain text and the file is as it was."""


def store_machine(root, setting) -> MachineSetting:
    """S19b-1a: write the `machine` key, keeping every other key; owner-only, atomic, never through a link."""
    try:
        checked = machine_setting(setting.stored() if isinstance(setting, MachineSetting) else setting)
    except ValueError as error:
        raise StoreRefused(str(error)) from None
    folder = Path(root)
    target = folder / FILENAME
    try:
        data = _read(target)
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError, RecursionError):
        raise StoreRefused('user-settings.json could not be read or is invalid, so the machine setting was not '
                           'stored; fix the file (see docs/configuration.md) and run setup again') from None
    data = {**data, 'machine': checked.stored()}
    raw = (json.dumps(data, indent=2, sort_keys=True) + '\n').encode('utf-8')
    if len(raw) > SETTINGS_BYTES:
        raise StoreRefused('the settings would be larger than user-settings.json may be, so nothing was stored')
    try:
        info = os.lstat(folder)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise StoreRefused('the state folder is not a folder of yours, so the machine setting was not stored')
        if os.path.islink(target):
            raise StoreRefused('user-settings.json is a link, so the machine setting was not stored')
        descriptor, temporary = tempfile.mkstemp(dir=folder, prefix='.user-settings-', suffix='.tmp')
    except StoreRefused:
        raise
    except OSError:
        raise StoreRefused('the state folder could not be written, so the machine setting was not stored') from None
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    except OSError:
        raise StoreRefused('user-settings.json could not be written, so the machine setting was not stored') from None
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return checked
