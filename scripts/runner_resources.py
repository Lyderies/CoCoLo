"""Memory admission and PID/birth-identity custody for the test runner. No import-time I/O."""
import ctypes
import errno
import functools
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

from e2e_processes import identity, UNINSPECTABLE

# Conservative reservation, including descendants; measurement/provenance in TESTING-framework.md.
DEFAULT_WORKER_RSS_MIB = 1024
MIB = 1024 * 1024
MIN_FREE_MEMORY_PERCENT = 20


def default_jobs(cpus, available, worker_rss):
    return max(1, min(max(1, (cpus or 2) - 2), available // worker_rss))


def available_memory():
    if sys.platform.startswith('linux'):
        fields = dict(re.findall(r'^(\w+):\s+(\d+)', Path('/proc/meminfo').read_text(), re.M))
        return int(fields['MemAvailable']) * 1024
    output = subprocess.run(['vm_stat'], capture_output=True, text=True, check=True, timeout=5).stdout
    page = int(re.search(r'page size of (\d+) bytes', output)[1])
    return page * sum(int(re.search(rf'Pages {kind}:\s+(\d+)', output)[1])
                      for kind in ('free', 'inactive', 'speculative'))


def swap_usage():
    if sys.platform.startswith('linux'):
        fields = dict(re.findall(r'^(\w+):\s+(\d+)', Path('/proc/meminfo').read_text(), re.M))
        total = int(fields['SwapTotal']) * 1024
        return total, total - int(fields['SwapFree']) * 1024
    output = subprocess.run(['sysctl', 'vm.swapusage'], capture_output=True, text=True, check=True, timeout=5).stdout
    values = {key: float(value) * (MIB if unit == 'M' else 1024 * MIB)
              for key, value, unit in re.findall(r'(total|used)\s*=\s*([\d.]+)([MG])', output)}
    return values['total'], values['used']


def free_memory_percent():
    """Current reclaimable memory, independent of stale swap allocation."""
    if sys.platform.startswith('linux'):
        fields = dict(re.findall(r'^(\w+):\s+(\d+)', Path('/proc/meminfo').read_text(), re.M))
        total = int(fields['MemTotal'])
        if total <= 0:
            raise ValueError('invalid MemTotal')
        free = 100 * int(fields['MemAvailable']) / total
    elif sys.platform == 'darwin':
        output = subprocess.run(['memory_pressure', '-Q'], capture_output=True,
                                text=True, check=True, timeout=5).stdout
        match = re.search(r'System-wide memory free percentage:\s*(\d+(?:\.\d+)?)%', output)
        if match is None:
            raise ValueError('missing memory pressure percentage')
        free = float(match[1])
    else:
        raise ValueError('memory admission requires macOS or Linux')
    if not 0 <= free <= 100:
        raise ValueError('invalid free memory percentage')
    return free


def check_heavy_run(heavy, override):
    if not heavy or override:
        return
    try:
        free = free_memory_percent()
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as error:
        raise ValueError('cannot inspect memory before heavy run; use --ignore-memory-check only on CI') from error
    if free < MIN_FREE_MEMORY_PERCENT:
        raise ValueError(f'memory is {free:g}% free; minimum {MIN_FREE_MEMORY_PERCENT}% for a heavy run; '
                         'wait for memory to recover, or use --ignore-memory-check on CI')


def _darwin_environment(pid):
    libc = ctypes.CDLL(None, use_errno=True)
    mib = (ctypes.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2
    buffer = ctypes.create_string_buffer(1024 * 1024)
    size = ctypes.c_size_t(len(buffer))
    if libc.sysctl(mib, 3, buffer, ctypes.byref(size), None, 0):
        code = ctypes.get_errno()
        if code in (errno.ESRCH, errno.EINVAL, errno.EIO):
            # macOS returns EIO when an exiting process no longer has an argument/environment image.
            return {}
        # Any other failure (EPERM, ENOMEM for a large image, ...): uninspectable, skip it — never abort cleanup.
        return {}
    data = buffer.raw[:size.value]
    argc = int.from_bytes(data[:4], sys.byteorder)
    rest = data[4:]
    end = rest.find(b'\0')
    if end < 0:
        return {}
    parts = rest[end:].lstrip(b'\0').split(b'\0')
    return dict(item.decode(errors='surrogateescape').split('=', 1) for item in parts[argc:] if b'=' in item)


def process_samples():
    """PID -> (birth identity, initial environment). Never match executable names or command strings."""
    if sys.platform.startswith('linux'):
        pids = [int(p.name) for p in Path('/proc').iterdir() if p.name.isdigit()]
    elif sys.platform == 'darwin':
        lib = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
        capacity = lib.proc_listpids(1, 0, None, 0)  # PROC_ALL_PIDS
        if capacity <= 0:
            raise PermissionError('cannot enumerate processes for test-run custody')
        buffer = (ctypes.c_int * (capacity // 4 + 1024))()
        count = lib.proc_listpids(1, 0, buffer, ctypes.sizeof(buffer))
        if count <= 0:
            raise PermissionError('cannot enumerate processes for test-run custody')
        pids = list(buffer[:count // 4])
    else:
        raise RuntimeError('test-run process custody requires macOS or Linux')
    result = {}
    for pid in pids:
        if pid <= 1 or pid == os.getpid():
            continue
        try:
            birth = identity(pid)
            if birth in (None, UNINSPECTABLE):
                continue
            env = (_darwin_environment(pid) if sys.platform == 'darwin' else
                   dict(part.decode(errors='surrogateescape').split('=', 1)
                        for part in Path(f'/proc/{pid}/environ').read_bytes().split(b'\0') if b'=' in part))
            if identity(pid) == birth:
                result[pid] = birth, env
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue  # Other users' processes grant no ownership; vanished PIDs are already gone.
    return result


def stop_process(pid, birth):
    for sig, duration in ((signal.SIGTERM, .3), (signal.SIGKILL, 1.)):
        if identity(pid) != birth:
            return
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            return
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            try:
                os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                pass
            if identity(pid) != birth:
                return
            time.sleep(.01)
    raise RuntimeError(f'test process leak pid={pid} did not exit')


def reap_marked_processes(marker, unit=None):
    leaks = []
    # Rescan after termination: a child can fork while its parent is being stopped.
    for _ in range(4):
        matched = []
        for pid, (birth, env) in process_samples().items():
            if (env.get('COCOLO_TEST_CUSTODY') == marker and
                    (unit is None or env.get('COCOLO_TEST_UNIT_TOKEN') == unit) and identity(pid) == birth):
                matched.append((pid, birth))
        if not matched:
            return leaks
        for pid, birth in matched:
            stop_process(pid, birth)
            row = {'pid': pid, 'identity': birth, 'unit': unit}
            leaks.append(row)
            print(f'TEST PROCESS LEAK: pid={pid} identity={birth} unit={unit or "run-end"}; stopped', flush=True)
    raise RuntimeError('test processes kept forking during custody cleanup')


def with_process_custody(function):
    """Include preflight/discovery and interrupted runs in custody; nested runners get distinct ownership."""
    @functools.wraps(function)
    def owned(*args, **kwargs):
        def terminated(signum, frame):
            raise SystemExit(128 + signum)

        marker = os.urandom(16).hex()
        previous = os.environ.get('COCOLO_TEST_CUSTODY')
        previous_term = signal.signal(signal.SIGTERM, terminated)
        os.environ['COCOLO_TEST_CUSTODY'] = marker
        try:
            return function(*args, **kwargs)
        finally:
            try:
                reap_marked_processes(marker)
            finally:
                signal.signal(signal.SIGTERM, previous_term)
                if previous is None:
                    os.environ.pop('COCOLO_TEST_CUSTODY', None)
                else:
                    os.environ['COCOLO_TEST_CUSTODY'] = previous
    return owned
