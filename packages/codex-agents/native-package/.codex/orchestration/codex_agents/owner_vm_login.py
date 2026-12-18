"""Owner-only Linux VM sign-in: cli.py vm-sign-in PROVIDER NAME.

Fresh trusted sign-in state is never populated from a workload or the owner's
provider home. Only the selected credential is published; no raw identity is stored.
The runner and activation settings are untouched.
"""
import argparse
import ctypes
import fcntl
import os
import re
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

from . import login_store, providers
from .adapters.app_server import ReadOnlyAppServerSession
from .child_launch import child_launch, refuse_native
from .collector_paths import CollectorPaths


CREDENTIAL_FILES = {'codex': 'auth.json', 'claude': '.credentials.json'}


def _enable_subreaper():
    # The owner command is a dedicated process. Adopt orphaned descendants even if
    # they detach into another session, so writer absence can be proved after reaping.
    if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
        raise OSError('cannot establish sign-in descendant custody')


def _check_deadline(deadline):
    if time.monotonic() >= deadline:
        raise TimeoutError('sign-in writer inspection expired')


def _validated_process_view(rows, *, deadline=None):
    by_pid = {}
    for entry, _, _, parent in rows:
        if deadline is not None:
            _check_deadline(deadline)
        by_pid[int(entry.name)] = parent
    if by_pid.get(os.getpid()) != os.getppid() or os.getppid() not in by_pid:
        raise ValueError('incomplete sign-in process view')
    return rows


def _process_metadata(*, deadline=None):
    """Linux process metadata only; bounded, with no argv/environment/credential reads."""
    if deadline is None:
        deadline = time.monotonic() + 1
    _check_deadline(deadline)
    rows = []
    with os.scandir('/proc') as entries:
        for entry in entries:
            _check_deadline(deadline)
            if not entry.name.isdecimal():
                continue
            try:
                path = Path(entry.path)
                fields = (path / 'stat').read_text().rsplit(')', 1)[1].split()
                _check_deadline(deadline)
                rows.append((path, int(fields[2]), int(fields[3]), int(fields[1])))
            except (FileNotFoundError, ProcessLookupError):
                continue
    return _validated_process_view(rows, deadline=deadline)


def _session_gone(session, *, deadline=None):
    if deadline is None:
        deadline = time.monotonic() + 1
    try:
        _check_deadline(deadline)
        _validated_process_view(_process_metadata(deadline=deadline), deadline=deadline)
        # Positive ECHILD is required even when snapshot churn hides an adopted writer.
        while True:
            _check_deadline(deadline)
            try:
                child, _ = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                break
            if child == 0:
                return False
        rows = _validated_process_view(_process_metadata(deadline=deadline), deadline=deadline)
        for _, group, sid, parent in rows:
            _check_deadline(deadline)
            if (session is not None and (group == session or sid == session)) or parent == os.getpid():
                return False
        _check_deadline(deadline)
        return True
    except (OSError, ValueError, IndexError):
        return False


def _wait_for_exit(process, *, timeout):
    """Observe exit without releasing the child PID/group anchor."""
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired('provider sign-in', timeout)
        result = os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        if result is not None:
            return result.si_status if result.si_code == os.CLD_EXITED else -result.si_status
        time.sleep(min(0.01, remaining))


class _AnchoredProcess:
    """Observer interface: waits observe exit; only transaction cleanup reaps."""
    def __init__(self, process, cleanup=None):
        self._process = process
        self._cleanup = cleanup

    def __getattr__(self, name):
        if name in {'pid', 'stdin', 'stdout', 'stderr'}:
            return getattr(self._process, name)
        raise AttributeError(name)

    def wait(self, timeout=None):
        if timeout is None:
            raise ValueError('sign-in observer requires a bounded wait')
        return _wait_for_exit(self._process, timeout=timeout)

    def poll(self):
        result = os.waitid(os.P_PID, self._process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        if result is None:
            return None
        return result.si_status if result.si_code == os.CLD_EXITED else -result.si_status

    def send_signal(self, sig):
        # WNOWAIT proves this is still our unreaped child before any numeric signal.
        os.waitid(os.P_PID, self._process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        if os.getpgid(self.pid) != self.pid or os.getsid(self.pid) != self.pid:
            raise ValueError('sign-in observer lost its private session')
        os.killpg(self.pid, sig)

    def kill(self):
        self.send_signal(signal.SIGKILL)

    def terminate(self):
        self.send_signal(signal.SIGTERM)

    def anchored_cleanup(self):
        if self._cleanup is None:
            raise ValueError('sign-in observer has no transaction cleanup')
        return self._cleanup()


def _remove_staging(home, *, deadline, root_identity=None):
    """Remove only opened directory identities, relative to pinned descriptors."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC

    def same(left, right):
        return (left.st_dev, left.st_ino) == (right.st_dev, right.st_ino)

    def remove(parent, name, expected=None):
        _check_deadline(deadline)
        before = os.stat(name, dir_fd=parent, follow_symlinks=False)
        directory = os.open(name, flags, dir_fd=parent)
        try:
            opened = os.fstat(directory)
            if not same(before, opened) or expected is not None and not same(expected, opened):
                raise ValueError('sign-in staging directory changed')
            with os.scandir(directory) as entries:
                for entry in entries:
                    _check_deadline(deadline)
                    info = os.stat(entry.name, dir_fd=directory, follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode):
                        remove(directory, entry.name, info)
                    else:
                        _check_deadline(deadline)
                        os.unlink(entry.name, dir_fd=directory)
                    _check_deadline(deadline)
            _check_deadline(deadline)
            if not same(os.stat(name, dir_fd=parent, follow_symlinks=False), opened):
                raise ValueError('sign-in staging directory changed')
            os.rmdir(name, dir_fd=parent)
            # The final successful rmdir is completion, even if it used the last tick.
        finally:
            os.close(directory)

    _check_deadline(deadline)
    parent = os.open(home.parent, flags)
    try:
        remove(parent, home.name, root_identity)
    finally:
        os.close(parent)


def _staging_idle(home):
    """A replacement subreaper cannot prove custody of a previous one's writers.

    Session/cwd absence is insufficient: a detached writer may still hold an open
    credential descriptor. Only the owner can reconcile retained staging.
    """
    return False


def _stop_writers(process, *, deadline=None):
    """Signal only while an unreaped child anchors the private group/session."""
    if deadline is None:
        deadline = time.monotonic() + 4
    try:
        if process.returncode is None:
            try:
                os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            except ChildProcessError:
                pass  # no longer our anchor; never signal a reused group
            else:
                if os.getpgid(process.pid) != process.pid or os.getsid(process.pid) != process.pid:
                    return False
                os.killpg(process.pid, signal.SIGKILL)
        _check_deadline(deadline)
        process.wait(timeout=min(3, deadline - time.monotonic()))
        while not _session_gone(process.pid, deadline=deadline):
            _check_deadline(deadline)
            time.sleep(min(0.01, max(0, deadline - time.monotonic())))
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


class ProviderSignIn:
    """Trusted persistence and identity source for a single fresh selected sign-in.

    This object belongs to the owner command, never the workload. Keeping the fresh
    home through observation prevents selected-login/owner-home cache substitution.
    Existing entry defaults deliberately remain unavailable.
    """
    available = True

    def __init__(self, state):
        self.state = state
        self.home = None
        self.selected = None
        self.processes = []
        self.writers_gone = True
        self.launch_uncertain = False
        self.staging_lock = None
        self.cleanup_deadline = None
        self.cleanup_expired = False
        self.observation_started = None
        self.expired_attempts = set()
        self.staging_fd = None
        self.staging_identity = None
        self.staging_removed = False

    def _resume_cleanup(self):
        # Observation is active provider work, not part of the cleanup allowance.
        # Preserve the remaining allowance rather than starting another budget.
        if self.observation_started is not None:
            if self.cleanup_deadline is not None:
                self.cleanup_deadline += time.monotonic() - self.observation_started
            self.observation_started = None

    def _cleanup_budget(self):
        self._resume_cleanup()
        if self.cleanup_expired:
            raise TimeoutError('sign-in cleanup already expired; retain staging')
        if self.cleanup_deadline is None:
            self.cleanup_deadline = time.monotonic() + 4
        try:
            _check_deadline(self.cleanup_deadline)
        except TimeoutError:
            self.cleanup_expired = True
            raise
        return self.cleanup_deadline

    def _stop_writer(self, process):
        self._resume_cleanup()
        if self.cleanup_deadline is None:
            self.cleanup_deadline = time.monotonic() + 4
        if id(process) in self.expired_attempts:
            return False
        # Always enter the anchored termination helper, including at expiry. Its
        # deadline bounds waiting/inspection, never the ownership-checked signal.
        gone = _stop_writers(process, deadline=self.cleanup_deadline)
        try:
            self._cleanup_budget()
        except TimeoutError:
            self.expired_attempts.add(id(process))
            return False
        return gone

    def _cleanup_writers(self):
        self.processes = [process for process in self.processes if not self._stop_writer(process)]
        self.writers_gone = not self.processes and not self.launch_uncertain

    def environment(self):
        return {
            'HOME': str(self.home), 'PATH': providers.trusted_search_path(),
            'LANG': 'C.UTF-8', 'TMPDIR': str(self.home / 'tmp'),
            'XDG_CONFIG_HOME': str(self.home / '.config'),
            'XDG_CACHE_HOME': str(self.home / '.cache'),
            'XDG_DATA_HOME': str(self.home / '.local/share'),
            'XDG_STATE_HOME': str(self.home / '.local/state'),
            'CODEX_HOME': str(self.home / '.codex'),
            'CLAUDE_CONFIG_DIR': str(self.home / '.claude'),
        }

    def _login(self, provider, executable):
        _enable_subreaper()
        arguments = ['login', '--device-auth'] if provider == 'codex' else ['auth', 'login']
        launch = child_launch(provider, [executable, *arguments], self.environment(), purpose='login')
        self.writers_gone = False
        self.launch_uncertain = True
        process = subprocess.Popen(launch.argv, env=launch.environment, cwd=self.home,
                                   start_new_session=True, umask=0o077)
        self.processes.append(process)
        (self.home / f'.session-{process.pid}').touch(mode=0o600, exist_ok=True)
        self.launch_uncertain = False
        try:
            # The owner follows the browser link in their terminal; no captured login output.
            return _wait_for_exit(process, timeout=600) == 0
        finally:
            self.writers_gone = self._stop_writer(process)
            if self.writers_gone:
                self.processes.remove(process)

    def _observation_popen(self, argv, **kwargs):
        provider = self.selected.provider
        tail = ['app-server', '--listen', 'stdio://'] if provider == 'codex' else ['auth', 'status', '--json']
        environment = self.environment()
        pipes = {'stdin': subprocess.PIPE if provider == 'codex' else subprocess.DEVNULL,
                 'stdout': subprocess.PIPE, 'stderr': subprocess.DEVNULL}
        launch = child_launch(provider, [self.executable, *tail], environment,
                              path='observation' if provider == 'codex' else 'restricted',
                              purpose='model' if provider == 'codex' else 'diagnostic')
        allowed = {'env': launch.environment, 'cwd': self.home, 'start_new_session': True, **pipes}
        if list(argv) not in ([self.executable, *tail], launch.argv) or any(
                key not in allowed or value != allowed[key] for key, value in kwargs.items()):
            raise ValueError('unexpected sign-in observation launch')
        _enable_subreaper()
        self.writers_gone = False
        self.launch_uncertain = True
        process = subprocess.Popen(launch.argv, cwd=self.home, env=launch.environment,
                                   start_new_session=True, umask=0o077, **pipes)
        self.processes.append(process)
        (self.home / f'.session-{process.pid}').touch(mode=0o600, exist_ok=True)
        self.launch_uncertain = False
        return _AnchoredProcess(process, lambda: self._stop_writer(process))

    def _credential_descriptor(self):
        source = self.home / ('.' + self.selected.provider) / CREDENTIAL_FILES[self.selected.provider]
        login_store._private_directory(source.parent)
        fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) != 0o600 or not 0 < info.st_size <= 262144):
                raise ValueError('unsafe sign-in credential metadata')
            return source, fd
        except BaseException:
            os.close(fd)
            raise

    def _publish(self):
        self._cleanup_budget()
        selected = self.selected
        login_store.validate_login(selected, require_writer=True)
        source, fd = self._credential_descriptor()
        try:
            # Same state filesystem: rename the opaque file once, with no userspace content copy.
            # EXDEV refuses safely; no partial credential is ever staged inside the workload mount.
            current, opened = source.lstat(), os.fstat(fd)
            if (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino):
                return False
            os.fsync(fd)
            self._cleanup_budget()
            os.replace(source, selected.path / CREDENTIAL_FILES[selected.provider])
            for folder in (source.parent, selected.path):
                directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        finally:
            os.close(fd)
        return True

    def _prepare_staging(self):
        lock = self.state.root / '.vm-signin.lock'
        fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
                raise ValueError('unsafe sign-in staging lock')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.staging_lock = fd
        except BaseException:
            os.close(fd)
            raise
        deadline = time.monotonic() + 4
        with os.scandir(self.state.root) as entries:
            for entry in entries:
                _check_deadline(deadline)
                if not entry.name.startswith('.vm-signin-'):
                    continue
                home = Path(entry.path)
                login_store._private_directory(home)
                _check_deadline(deadline)
                if not _staging_idle(home):
                    raise ValueError('previous sign-in writers could not be confirmed stopped')
                _remove_staging(home, deadline=deadline)
        _check_deadline(deadline)
        self.home = Path(tempfile.mkdtemp(prefix='.vm-signin-', dir=self.state.root))
        self.staging_fd = os.open(self.home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        current, opened = self.home.lstat(), os.fstat(self.staging_fd)
        self.staging_identity = opened
        if (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino):
            raise ValueError('sign-in staging directory changed')

    def prepare(self):
        # Called by the owner entry before reserving/invalidation of any identity.
        self._prepare_staging()

    def _sweep_legacy(self, selected):
        """Best-effort owner-only cleanup; bounded work, no dispatch-path I/O."""
        directory = None
        try:
            deadline = time.monotonic() + 0.1
            directory = os.open(selected.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            changed = False
            with os.scandir(directory) as entries:
                for index, entry in enumerate(entries):
                    if index >= 128 or time.monotonic() >= deadline:
                        break
                    if not re.fullmatch(r"\.signin-[0-9a-f]{16}", entry.name):
                        continue
                    try:
                        info = os.stat(entry.name, dir_fd=directory, follow_symlinks=False)
                        if stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1:
                            os.unlink(entry.name, dir_fd=directory)
                            changed = True
                    except OSError:
                        pass
            if changed:
                os.fsync(directory)
        except OSError:
            pass
        finally:
            if directory is not None:
                os.close(directory)

    def commit(self, selected):
        refuse_native(selected.provider, 'restricted')
        login_store.validate_login(selected, require_writer=True)
        if self.selected is not None:
            raise ValueError('a fresh sign-in transaction is required')
        self.selected = selected
        self._sweep_legacy(selected)
        # Inside the private state root, outside every login mount. No existing state is copied in.
        if self.home is None or self.staging_lock is None:
            raise ValueError('sign-in staging must be reserved before invalidation')
        for name in ('tmp', '.codex', '.claude', '.config', '.cache', '.local', '.local/share', '.local/state'):
            (self.home / name).mkdir(mode=0o700)
        if selected.provider == 'codex':
            config = self.home / '.codex/config.toml'
            config.write_text('cli_auth_credentials_store = "file"\n')
            config.chmod(0o600)
        executable, self.client_digest = providers.resolve_client(selected.provider, untrusted=(self.state.root,))
        self.executable = executable
        if not self._login(selected.provider, executable) or not self.writers_gone:
            return False
        # Keep the sole credential in the fresh provider home through observation.
        _, fd = self._credential_descriptor()
        os.close(fd)
        return True

    def observe(self, selected):
        try:
            if selected is not self.selected or self.home is None or not self.writers_gone:
                return None
            self.observation_started = time.monotonic()
            refuse_native(selected.provider, 'observation')
            environment = self.environment()
            if selected.provider == 'codex':
                # Reuse the bounded read-only wire, replacing only its owner-home environment
                # factory. The normal trusted client resolver and method allowlist stay intact.
                runtime = SimpleNamespace(**vars(providers))
                runtime.client_environment = lambda caller, tmpdir: dict(environment)
                session = ReadOnlyAppServerSession(runtime, self.home, environ=environment,
                    tmpdir=self.home / 'tmp', popen=self._observation_popen,
                    timeout=providers.OBSERVATION_TIMEOUT_SECONDS, untrusted=(self.state.root,))
                try:
                    if (session.client_path, session.client_sha256) != (self.executable, self.client_digest):
                        return None
                    session.request('initialize', {'clientInfo': {'name': 'cocolo_vm_signin', 'version': '1'}})
                    session.notify('initialized')
                    records = providers.parse_codex_rate_limits(session.request('account/rateLimits/read', {}),
                        digest_key=self.state.digest_key(), observed_at_ms=int(time.time() * 1000),
                        client=(self.executable, self.client_digest))
                    identity = records[0]
                finally:
                    session.close()
            else:
                if providers.resolve_client('claude', untrusted=(self.state.root,)) != (self.executable, self.client_digest):
                    return None
                launch = child_launch('claude', [self.executable, 'auth', 'status', '--json'],
                                      environment, purpose='diagnostic')
                raw = providers._bounded_output(launch.argv, environment=launch.environment,
                    timeout=providers.OBSERVATION_TIMEOUT_SECONDS, popen=self._observation_popen)
                identity = providers.parse_claude_auth_status(raw, digest_key=self.state.digest_key(),
                    observed_at_ms=int(time.time() * 1000), client=(self.executable, self.client_digest))
            self._cleanup_writers()
            if not self.writers_gone or identity.get('logged_in') is not True:
                return None
            # Observation may refresh a token. Persist its final credential before binding.
            self._cleanup_budget()
            return identity['account_fingerprint'] if self._publish() else None
        finally:
            self._resume_cleanup()
            self._cleanup_writers()

    def close(self):
        try:
            self._cleanup_writers()
            if self.staging_removed:
                return True
            deadline = self._cleanup_budget()
            if self.launch_uncertain:
                if _session_gone(None, deadline=deadline):
                    self.launch_uncertain = False
            self.writers_gone = not self.processes and not self.launch_uncertain
            if not self.writers_gone:
                return False
            if self.home is not None:
                _remove_staging(self.home, deadline=deadline, root_identity=self.staging_identity)
            self.staging_removed = True
            return True
        except TimeoutError:
            self.cleanup_expired = True
            return False
        except Exception:
            return False
        finally:
            if self.staging_fd is not None:
                os.close(self.staging_fd)
                self.staging_fd = None
            if self.staging_lock is not None:
                os.close(self.staging_lock)
                self.staging_lock = None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-root', type=Path)
    parser.add_argument('provider', choices=login_store.PROVIDERS)
    parser.add_argument('name')
    args = parser.parse_args(argv)
    if login_store._sign_in_contained():
        print('CoCoLo sign-in runs only on the trusted VM side; nothing was changed.')
        return 1
    if not sys.platform.startswith('linux'):
        print('CoCoLo provider sign-in requires the Linux VM; nothing was changed.')
        return 1
    transaction = None
    cleanup_complete = True
    try:
        state = CollectorPaths(args.state_root)
        state.digest_key()  # existing account key, never create a second fingerprint namespace
        transaction = ProviderSignIn(state)
        result = login_store.owner_vm_sign_in(state.root, args.provider, args.name,
                                             persistence=transaction, identity_source=transaction)
    except KeyboardInterrupt:
        result = 'CoCoLo binding status uncertain, run vm-sign-in again.'
    except Exception:
        result = 'CoCoLo VM sign-in could not be prepared; check its state and sign in again.'
    finally:
        if transaction is not None:
            cleanup_complete = transaction.close()
            if not cleanup_complete:
                if transaction.writers_gone:
                    print('CoCoLo sign-in writers stopped; staging removal incomplete; private sign-in state was retained.')
                else:
                    print('CoCoLo sign-in writers could not be confirmed stopped; private sign-in state was retained.')
    print(result)
    return 0 if cleanup_complete and result == 'CoCoLo sign-in identity is bound.' else 1
