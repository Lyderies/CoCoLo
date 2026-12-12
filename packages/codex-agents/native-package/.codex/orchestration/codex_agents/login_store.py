"""S20: separate CoCoLo login authority, sanitized child plans and OS writer custody.

No persistence is accessed at import. Provider commands are owned by the installed
adapters. A transport must retain the returned lease until OS proof of gone; failure
after create must return a handle, not raise (an exception means no effects occurred).
Locks sit outside mounted login folders, so a child cannot unlink a writer's lock.
"""
from .child_launch import child_launch

from dataclasses import dataclass, field, replace
import fcntl
import os
import pwd
from pathlib import Path
import re
import stat
import threading

from .provider_registry import ContainerProviderAdapter

HOME = "/var/cocolo-home"
_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")
PROVIDERS = ("claude", "codex")
OWNER_STORES = (
    ".codex",
    ".claude",
    ".config",
    ".ssh",
    ".aws",
    ".git-credentials",
    ".gitconfig",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".kube",
    ".docker",
    ".azure",
    ".gnupg",
    "library",
)
# Child callers may add only lifecycle markers; config, loaders and agent sockets never pass through.
EXTRA_ENVIRONMENT = frozenset({"COCOLO_RUN_TAG", "COCOLO_TEST_MARKER", "TERM"})
PROXY_ENVIRONMENT = frozenset(
    {"HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "NO_PROXY", "no_proxy"}
)


class LoginBusy(RuntimeError):
    """The selected CoCoLo login already has a credential writer."""


def _plain_path(path):
    path = Path(path)
    if not path.is_absolute() or any(c in str(path) for c in ",:\n\0") or path.resolve() != path:
        raise ValueError("a plain absolute path without symlinks is required")
    return path


def os_owner_home():
    """The OS account, never an environment-selected HOME (no credential I/O)."""
    return Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()


def _identity(path):
    try:
        info = path.stat()
        return info.st_dev, info.st_ino
    except FileNotFoundError:
        return None


def paths_overlap(left, right):
    """Real paths plus directory identity catch symlink and bind/case aliases."""
    left, right = Path(left).resolve(), Path(right).resolve()
    if left.is_relative_to(right) or right.is_relative_to(left):
        return True
    lhs, rhs = _identity(left), _identity(right)
    return ((lhs is not None and any(_identity(p) == lhs for p in (right, *right.parents)))
            or (rhs is not None and any(_identity(p) == rhs for p in (left, *left.parents))))


def _safe_root(path, owner):
    # These lexical exclusions never open or stat any owner credential location.
    written, home = Path(str(path).casefold()), Path(str(owner).casefold())
    protected = [home / name for name in OWNER_STORES]
    protected += [home / '.local/share', Path('/library/keychains'),
                  Path('/run/user'), Path('/var/run/user')]
    for variable in ('CODEX_HOME', 'CLAUDE_CONFIG_DIR', 'SSH_AUTH_SOCK', 'XDG_RUNTIME_DIR'):
        value = os.environ.get(variable, '')
        if os.path.isabs(value):
            root = Path(value).parent if variable == 'SSH_AUTH_SOCK' else Path(value)
            protected.append(Path(str(root).casefold()))
    if written == home or home.is_relative_to(written):
        raise ValueError("a mount or login root must not include the owner home")
    if any(written.is_relative_to(p) or p.is_relative_to(written) for p in protected):
        raise ValueError("an owner credential, configuration or socket root is forbidden")
    if any(part.casefold() in OWNER_STORES or part.casefold().startswith(('com.apple.launchd.', 'ssh-'))
           for part in path.parts):
        raise ValueError("credential, provider and agent-socket folders are forbidden")
    local = home / '.local'
    if written == local or (written.is_relative_to(local) and not written.is_relative_to(local / 'state')):
        raise ValueError("owner local configuration/data stores are forbidden")
    return path


def _no_secret_descendants(path):
    # Inspect directory names only, within the authorized root; never enter a secret folder.
    for current, directories, files in os.walk(path, followlinks=False, onerror=_walk_error):
        for name in (*directories, *files):
            if name.casefold() in OWNER_STORES or name.casefold().startswith(('com.apple.launchd.', 'ssh-')):
                raise ValueError("the allowed root contains a credential or agent-socket folder")
        if '.local' in directories and (Path(current) / '.local/share').exists():
            raise ValueError("the allowed root contains a local data store")


def _walk_error(error):
    raise error


def safe_workspace(path, owner_home=None, *, workspace_base=None, state_root=None):
    path = _plain_path(path)
    owner = os_owner_home() if owner_home is None else _plain_path(owner_home)
    if workspace_base is None or state_root is None:
        raise ValueError("configured workspace_base and CoCoLo state root are required")
    base, state = _plain_path(workspace_base), _plain_path(state_root)
    if path == base or not path.is_relative_to(base):
        raise ValueError("the workspace must be inside the configured workspace_base")
    _safe_root(path, owner)
    _safe_root(state, owner)
    if paths_overlap(path, state):
        raise ValueError("the workspace and CoCoLo state root must not overlap")
    _no_secret_descendants(path)
    return path


def _private_directory(path, *, create=False):
    if create:
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            pass
    info = path.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o700
        or path.resolve() != path
    ):
        raise ValueError("CoCoLo login folders must be owned, 0700 and without symlinks")


@dataclass(frozen=True)
class Login:
    state_root: Path
    owner_home: Path = field(repr=False)
    provider: str
    name: str
    path: Path
    writer: object = field(default=None, repr=False, compare=False)


def validate_login(login, *, require_writer=False):
    if type(login) is not Login or login.provider not in PROVIDERS or not _NAME.fullmatch(login.name):
        raise ValueError("a selected CoCoLo login is required")
    _safe_root(_plain_path(login.state_root), _plain_path(login.owner_home))
    expected = login.state_root / "logins" / login.provider / login.name
    if login.path != expected:
        raise ValueError("the login is outside its CoCoLo layout")
    for folder in (login.state_root, login.state_root / "logins", login.path.parent, login.path):
        _private_directory(folder)
    if require_writer and (not isinstance(login.writer, LoginLease) or not login.writer.active):
        raise ValueError("the CoCoLo login has no active writer lease")
    return login


def login_mount(login):
    validate_login(login)
    return str(login.path), HOME + "/." + login.provider, True


def validate_extra_environment(extra):
    from .process_tree import RUN_TAG_VARIABLE

    if any(name not in EXTRA_ENVIRONMENT | PROXY_ENVIRONMENT | {RUN_TAG_VARIABLE} for name in extra):
        raise ValueError("only CoCoLo lifecycle environment markers may be supplied")
    for name in PROXY_ENVIRONMENT & extra.keys():
        value = extra[name]
        if name.lower() == "no_proxy":
            if value != "localhost,127.0.0.1,::1":
                raise ValueError("only the run proxy bypass list is allowed")
        elif not isinstance(value, str) or not re.fullmatch(r"http://[0-9.]+:[0-9]{1,5}", value):
            raise ValueError("only a numeric run proxy endpoint is allowed")
    if any(not isinstance(value, str) or "\0" in value for value in extra.values()):
        raise ValueError("invalid lifecycle environment value")


def child_environment(provider, extra=None):
    if provider is not None and provider not in PROVIDERS:
        raise ValueError("unknown installed login provider")
    extra = {} if extra is None else dict(extra)
    validate_extra_environment(extra)
    settings = (
        ("credential.helper", ""),
        ("credential.interactive", "false"),
        ("protocol.allow", "never"),
        ("protocol.file.allow", "always"),
        ("core.hooksPath", "/dev/null"),
    )
    env = {
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "file",
        "GIT_CONFIG_COUNT": str(len(settings)),
        "GIT_ASKPASS": "/bin/false",
        "SSH_ASKPASS": "/bin/false",
        "XDG_CONFIG_HOME": HOME + "/.config",
        "XDG_CACHE_HOME": HOME + "/.cache",
        "CODEX_HOME": HOME + "/.codex",
        "CLAUDE_CONFIG_DIR": HOME + "/.claude",
    }
    for i, (key, value) in enumerate(settings):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = key, value
    return {**env, **extra}


@dataclass(frozen=True)
class ChildPlan:
    command: tuple
    environment: dict
    mount: tuple
    login: Login
    stdin_data: bytes | None = field(default=None, repr=False)


class LoginLease:
    def __init__(self, fd, handle):
        self._fd, self.handle = fd, handle
        self._container = None
        self._guard = threading.Lock()

    @property
    def active(self):
        return self._fd is not None

    def claim(self, identity):
        with self._guard:
            if not self.active or self._container is not None:
                raise ValueError("the login lease is inactive or already assigned to a container")
            # Durable ownership lets a restarted runtime clear ONLY this container's marker.
            # Write before create; an intent with no engine effect is recoverable by the same stop.
            os.ftruncate(self._fd, 0)
            os.pwrite(self._fd, ("container:" + identity + "\n").encode(), 0)
            os.fsync(self._fd)
            self._container = identity

    def finish(self, *, gone):
        with self._guard:
            if gone is True and self._fd is not None:
                os.ftruncate(self._fd, 0)
                os.fsync(self._fd)
                os.close(self._fd)
                self._fd = None


class LoginStore:
    def __init__(self, state_root, *, owner_home=None):
        self.owner_home = os_owner_home() if owner_home is None else _plain_path(owner_home)
        self.root = _safe_root(_plain_path(state_root), self.owner_home)
        # Never mkdir parents through an owner store or silently adopt a public state folder.
        _private_directory(self.root, create=True)
        _private_directory(self.root / "logins", create=True)
        _private_directory(self.root / "login-locks", create=True)

    def login(self, provider, name):
        if provider not in PROVIDERS or not isinstance(name, str) or not _NAME.fullmatch(name):
            raise ValueError("unknown provider or invalid CoCoLo login name")
        base = self.root / "logins" / provider
        _private_directory(base, create=True)
        _private_directory(base / name, create=True)
        return validate_login(Login(self.root, self.owner_home, provider, name, base / name))

    def reserve(self, provider, name):
        """Nonblocking writer reservation BEFORE admission takes a slot.

        An empty, OS-locked marker is intentional: death before dispatch has no child to recover.
        `start`/`claim` durably mark actual use before any container effect.
        """
        selected = self.login(provider, name)
        # Both providers refresh credentials during execution; serialize all mutable login users.
        lock_root = self.root / "login-locks"
        _private_directory(lock_root)
        fd = os.open(
            lock_root / f"{selected.provider}-{name}.lock",
            os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
        )
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_nlink != 1
                or info.st_mode & 0o077
            ):
                raise ValueError("unsafe CoCoLo login writer lock")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise LoginBusy("this CoCoLo login already has a writer") from error
            if os.pread(fd, 16, 0):
                raise LoginBusy("the login has an unsettled writer; prove its container gone before recovery")
        except BaseException:
            os.close(fd)
            raise
        return replace(selected, writer=LoginLease(fd, None))

    def start(self, adapter: ContainerProviderAdapter, name, *, login=False, request=None, run, reserved=None):
        selected = self.reserve(adapter.provider_id, name) if reserved is None else validate_login(reserved, require_writer=True)
        lease = selected.writer
        try:
            if selected.state_root != self.root or (selected.provider, selected.name) != (adapter.provider_id, name):
                raise ValueError('the reserved login does not match this dispatch')
            if reserved is None:
                os.pwrite(lease._fd, b"active\n", 0)
                os.fsync(lease._fd)
            command = adapter.container_login_command() if login else adapter.container_command(request)
            stdin_data = None if login else adapter.container_stdin(request)
            launch = child_launch(selected.provider, command, child_environment(selected.provider),
                                  purpose='login' if login else 'model', path='container')
            plan = ChildPlan(tuple(launch.argv), launch.environment, login_mount(selected), selected, stdin_data)
            handle = run(plan)
        except BaseException as error:
            refusal = getattr(error, "refusal", None)
            cleanup = getattr(refusal, "cleanup", None)
            if (
                lease._container is not None
                and not (cleanup is not None and cleanup.gone)
            ):
                error.login_lease = lease  # caller retains custody and retries stop; never unlock on unknown
            else:
                lease.finish(gone=True)  # transport contract: exception means no create/effect
            raise
        lease.handle = handle
        return lease

    def recover_container(self, name):
        """Caller has OS proof of death. Clear only its exact durable marker, never a live fd holder.

        Legacy `active` markers have no binding and remain refused for owner reconciliation. S26 review r1: one
        unsafe or vanished lock file is skipped (never cleared, so its login stays refused) and named in the
        returned tuple; it never stops the recovery of the other files.
        """
        lock_root = self.root / 'login-locks'
        _private_directory(lock_root)
        expected = ('container:' + name + '\n').encode()
        skipped = []
        for path in lock_root.iterdir():
            if not re.fullmatch(r'(claude|codex)-[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}\.lock', path.name):
                continue
            try:
                fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
            except OSError:
                skipped.append(path.name)  # removed or replaced since the listing
                continue
            try:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or info.st_nlink != 1 or info.st_mode & 0o077):
                    skipped.append(path.name)  # unsafe CoCoLo login writer lock: left for the owner
                    continue
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                if os.pread(fd, len(expected) + 1, 0) == expected:
                    os.ftruncate(fd, 0)
                    os.fsync(fd)
            except OSError:
                skipped.append(path.name)
            finally:
                os.close(fd)
        return tuple(skipped)
