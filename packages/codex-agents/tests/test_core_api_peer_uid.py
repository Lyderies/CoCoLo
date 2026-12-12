"""API-3 peer identity: a connection from another uid is refused before any method runs (PLAN-0.4.0-terminal.md
section 9; PLAN-0.4.0-v2.md SW-13: proved on Linux CI with a second user made there).

The product check (codex_agents/core_api.py): `peer_uid(sock)` reads the kernel's peer credentials (SO_PEERCRED on
Linux, LOCAL_PEERCRED on macOS) and `CoreService._serve` compares them with `expected_uid` (the effective uid) before
the connection's first line is read. A mismatch, or credentials that cannot be read, writes one refusal row
({"method": "connection", "outcome": "peer_uid_refused"}) to audit.jsonl and closes the connection with no reply.

Two parts:
- PeerCheckTests (every system): the in-process core with the kernel read patched to report another uid (or none).
  Shows the check runs before any line is read and that it is the check, not the patch, that refuses: disabling the
  comparison in core_api.py turns these red (docs/requirements/api3/mutation.txt).
- TwoUsersTests (Linux CI only): a real throwaway user, the real headless core process, the socket widened so file
  permissions cannot be the reason, and the core's own peer check as the only thing between them. Elsewhere each
  test SKIPS with its reason, so API-3 reports only_skipped (never a vacuous pass). On Linux CI a skip or a missing
  test FAILS the run: API-3 is marked ci_proof_platform Linux (API3-R1).
- ThrowawayUserTests (every system, API3-R2): TwoUsersTests' own setUp and cleanups against a faked sudo and user
  database: a partly made or timed-out user is removed and verified gone; an existing account is never touched.
- ProofWiringTests (API3-R1): the catalogue mark, the integration stage and the Linux CI command that enforce it.
"""
import json
import os
import pwd
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import tests.support as support
from tests.core_api_support import CoreCase, core_api, read_jsonl

REQUIREMENT = ('API-3', 'Peer identity is a property of a real unix-socket connection between two processes of '
                        'different users: the kernel supplies the uid, so the proof is a real socket, a real core '
                        'process and a real second user.')

REFUSED_ROW = {"caller": "anonymous", "method": "connection", "outcome": "peer_uid_refused"}
INITIALIZE = b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocol":"1.0"}}\n'
# A line that, if any method ran, would leave a trace: a reply, or a refusal row for a method before initialize.
STATE_GET = b'{"jsonrpc":"2.0","id":2,"method":"state.get","params":{}}\n'


def requirement(function):
    return __import__('test_framework').requirements(REQUIREMENT[0], why_not_scenario=REQUIREMENT[1])(function)


def exchange(path, lines, seconds=10.0):
    """Connect, send the lines, read until the server closes. Returns (bytes received, how it ended)."""
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(seconds)
    try:
        s.connect(path)
        try:
            s.sendall(b"".join(lines))
        except (BrokenPipeError, ConnectionResetError):
            return b"", "closed while sending"
        got = b""
        try:
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    return got, "closed"
                got += chunk
                if got.count(b"\n") >= len(lines):
                    return got, "answered"
        except ConnectionResetError:
            return got, "reset"
    finally:
        s.close()


def refusal_rows(records):
    return [{k: v for k, v in row.items() if k != "ts"} for row in read_jsonl(records / "audit.jsonl")]


class PeerCheckTests(CoreCase):
    """The check itself, on any system: the kernel read is patched to report another uid."""
    start_service = False

    def setUp(self):
        super().setUp()
        self.start(expected_uid=os.geteuid())  # the shipped policy: the effective uid
        self.commands_before = (self.records / "commands.jsonl").read_bytes()

    def assert_refused_before_any_method(self, reported):
        with mock.patch.object(self.mod, "peer_uid", return_value=reported) as read:
            got, ended = exchange(self.socket, [INITIALIZE, STATE_GET])
        self.assertTrue(read.called, "the core never read the peer's credentials")
        self.assertEqual(b"", got, "a refused peer got a reply")
        self.assertIn(ended, ("closed", "reset", "closed while sending"))
        self.assertEqual([REFUSED_ROW], refusal_rows(self.records))  # the documented refusal, and no method row
        self.assertEqual(self.commands_before, (self.records / "commands.jsonl").read_bytes())

    def test_another_uid_is_refused_before_any_method(self):
        self.assert_refused_before_any_method(os.geteuid() + 1)

    def test_unreadable_peer_credentials_are_refused(self):
        self.assert_refused_before_any_method(None)  # fail closed

    def test_control_the_same_client_is_served_when_the_uid_matches(self):
        got, ended = exchange(self.socket, [INITIALIZE])
        self.assertEqual("answered", ended)
        self.assertEqual(1, json.loads(got.splitlines()[0])["id"])
        self.assertNotIn(REFUSED_ROW, refusal_rows(self.records))

    def test_peer_uid_reads_the_kernel_credentials(self):
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        self.assertEqual(os.geteuid(), self.mod.peer_uid(a))
        self.assertEqual(os.geteuid(), self.mod.peer_uid(b))


# --- the real second user (Linux CI) ------------------------------------------------------------

def _sudo():
    return shutil.which("sudo") or "/usr/bin/sudo"


def account_uid(name):
    try:
        return pwd.getpwnam(name).pw_uid
    except KeyError:
        return None


def two_user_skip_reason():
    """None when this machine can make and act as a throwaway second user, else why not (the skip reason).

    Asked again by every test (no cache), so one transient `sudo -n true` failure cannot skip both. A skip here is
    never the end of it on Linux CI: API-3 is marked ci_proof_platform Linux, so the CI run fails when either test
    skips there (API3-R1, scripts/test_framework.ci_proof_failures and the requirement gate)."""
    if not sys.platform.startswith("linux"):
        return "API-3 two-user proof runs on Linux CI only (this is %s)" % sys.platform
    # COCOLO_TEST_CI only: workers never see GITHUB_ACTIONS (parallel_tests.worker_environment turns it into this).
    if os.environ.get("COCOLO_TEST_CI") != "1":
        return "API-3 two-user proof creates a system user, so it runs only on CI (COCOLO_TEST_CI is not 1)"
    for tool in ("useradd", "userdel", "timeout"):
        if not (shutil.which(tool) or os.path.exists("/usr/sbin/" + tool)):
            return "API-3 two-user proof needs %s" % tool
    try:
        ok = subprocess.run([_sudo(), "-n", "true"], stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    if not ok:
        return "API-3 two-user proof needs passwordless sudo (sudo -n true failed)"
    return None


# Runs as the second user: connect, send, read until the server closes. Never raises; prints one JSON line.
CLIENT = r"""
import json, os, socket, sys
out = {"uid": os.geteuid(), "connected": False, "reply": "", "ended": None}
s = socket.socket(socket.AF_UNIX)
s.settimeout(10)
try:
    s.connect(sys.argv[1])
    out["connected"] = True
    try:
        s.sendall(sys.argv[2].encode())
        while True:
            chunk = s.recv(65536)
            if not chunk:
                out["ended"] = "closed"
                break
            out["reply"] += chunk.decode("utf-8", "replace")
            if out["reply"].count("\n") >= sys.argv[2].count("\n"):
                out["ended"] = "answered"
                break
    except (BrokenPipeError, ConnectionResetError) as error:
        out["ended"] = type(error).__name__
    except socket.timeout:
        out["ended"] = "timeout"
except OSError as error:
    out["connect_error"] = "%s errno=%s" % (type(error).__name__, error.errno)
print(json.dumps(out))
"""

CORE = r"""
import sys
sys.path.insert(0, sys.argv[1])
from codex_agents import core_api
sys.exit(core_api.main(["--records", sys.argv[2], "--socket", sys.argv[3]]))
"""


class TwoUsersTests(unittest.TestCase):
    """A real second uid against the real core, on Linux CI."""

    def setUp(self):
        reason = two_user_skip_reason()  # at run time (never at import), per test so each one records its skip
        if reason:
            self.skipTest(reason)
        self.user = "cocoloapi3%s" % secrets.token_hex(4)
        # API3-R2: never use (or later delete) an account this test did not make.
        self.assertIsNone(account_uid(self.user), "throwaway user name %s already exists" % self.user)
        # Removal is registered BEFORE useradd, so a failed, partial or timed-out creation is removed too.
        self.addCleanup(self.remove_user)
        self.run_root(["useradd", "--system", "--no-create-home", "--user-group", "--shell", "/usr/sbin/nologin",
                       self.user])
        self.uid = account_uid(self.user)
        self.assertIsNotNone(self.uid, "useradd reported success but %s does not exist" % self.user)
        self.assertNotEqual(os.geteuid(), self.uid)
        # /tmp, not the worker TMPDIR: the second user must be able to reach the socket through every parent.
        self.dir = Path(tempfile.mkdtemp(dir="/tmp", prefix="api3"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.records = self.dir / "records"
        self.records.mkdir(mode=0o700)
        for name in ("units.jsonl", "events.jsonl", "inbox.jsonl", "commands.jsonl"):
            (self.records / name).write_text("")
        (self.records / "state.json").write_text("{}")
        self.socket = str(self.dir / "s" / "o.sock")
        self.python = self.second_user_python()

    @staticmethod
    def root(argv):
        """argv as root. `timeout` runs as root too and ends the tool itself, so a slow useradd or userdel is never
        left running after this returns (the outer timeout is only a backstop)."""
        return subprocess.run([_sudo(), "-n", "timeout", "-k", "5", "50", *argv], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=70)

    def run_root(self, argv):
        result = self.root(argv)
        self.assertEqual(0, result.returncode, "%s: %s" % (argv[0], result.stderr.strip()))

    def remove_user(self):
        """userdel; 'no such user' (exit 6) counts as removed. Then the account must really be gone."""
        try:
            result = self.root(["userdel", self.user])
            detail = "userdel exit %d: %s" % (result.returncode, result.stderr.strip())
            removed = result.returncode in (0, 6)
        except subprocess.TimeoutExpired:
            detail, removed = "userdel timed out", False
        uid = account_uid(self.user)
        self.assertTrue(removed and uid is None, "throwaway user %s still exists or was not removed (uid %s; %s)"
                        % (self.user, uid, detail))

    def as_user(self, argv, seconds=30):
        return subprocess.run([_sudo(), "-n", "-u", self.user, "--", *argv], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=seconds, cwd="/")

    def second_user_python(self):
        for candidate in (sys.executable, "/usr/bin/python3"):
            if candidate and self.as_user([candidate, "-I", "-B", "-c", "pass"]).returncode == 0:
                return candidate
        self.fail("no python the second user can run (setup error, not a product result)")

    def widen(self):
        """Every parent searchable and the socket writable by anyone: only the peer check is left to refuse."""
        os.chmod(self.dir, 0o711)
        os.chmod(os.path.dirname(self.socket), 0o711)
        os.chmod(self.socket, 0o666)
        self.assertEqual(0o666, stat.S_IMODE(os.stat(self.socket).st_mode))

    def connect_as_second_user(self, lines):
        result = self.as_user([self.python, "-I", "-B", "-c", CLIENT, self.socket, lines.decode()])
        self.assertEqual(0, result.returncode, result.stderr)
        out = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(self.uid, out["uid"], "the client did not run as the second user")
        self.assertTrue(out["connected"], "the socket was not reachable: %s" % out.get("connect_error"))
        return out

    def start_real_core(self):
        """The shipped headless core (`python -m codex_agents.core_api`), as this (the runner) user."""
        proc = subprocess.Popen([sys.executable, "-I", "-B", "-c", CORE, str(support.ORCHESTRATION_ROOT),
                                 str(self.records), self.socket], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd="/")

        def stop():  # by its own pid, never by pattern
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(10)
            for stream in (proc.stdout, proc.stderr):
                stream.close()
        self.addCleanup(stop)
        deadline = time.monotonic() + 20
        while True:
            if proc.poll() is not None:
                self.fail("the core exited: %s" % proc.stderr.read().decode(errors="replace"))
            probe = socket.socket(socket.AF_UNIX)
            try:
                probe.connect(self.socket)
                break
            except OSError:
                self.assertLess(time.monotonic(), deadline, "the core never listened")
                time.sleep(0.05)
            finally:
                probe.close()
        return proc

    @requirement
    def test_another_uid_is_refused_by_the_real_core_before_any_method(self):
        self.start_real_core()
        self.widen()
        rows_before = refusal_rows(self.records)
        out = self.connect_as_second_user(INITIALIZE + STATE_GET)
        self.assertEqual("", out["reply"], "the other uid got a reply: a method ran")
        self.assertIn(out["ended"], ("closed", "ConnectionResetError", "BrokenPipeError"))
        self.assertEqual(rows_before + [REFUSED_ROW], refusal_rows(self.records))  # one refusal, no method row
        self.assertEqual(b"", (self.records / "commands.jsonl").read_bytes())
        # Control: the same widened socket serves the owner, so the core is up and the refusal is per uid.
        got, ended = exchange(self.socket, [INITIALIZE])
        self.assertEqual("answered", ended)
        self.assertEqual(1, json.loads(got.splitlines()[0])["id"])

    @requirement
    def test_control_the_same_second_user_is_served_when_the_core_expects_its_uid(self):
        """Same user, same widened socket, same client: only expected_uid differs, and now a method runs. So the
        refusal above comes from the peer-uid comparison, not from file permissions or sudo."""
        service = core_api().CoreService(str(self.records), self.socket, expected_uid=self.uid)
        service.start()
        self.addCleanup(service.stop)
        self.widen()
        out = self.connect_as_second_user(INITIALIZE)
        self.assertEqual("answered", out["ended"])
        self.assertEqual(1, json.loads(out["reply"].splitlines()[0])["id"])
        self.assertNotIn(REFUSED_ROW, refusal_rows(self.records))


# --- API3-R1 / API3-R2: the proof cannot vanish into a skip, and the throwaway user never outlives it -------------

def tagged(requirement_id, why):
    return __import__('test_framework').requirements(requirement_id, why_not_scenario=why)


class FakeAccounts:
    """Stands in for sudo, useradd, userdel and the user database: no real account is made on this machine."""
    NAME = "cocoloapi3feedc0de"

    def __init__(self, useradd="ok", userdel="ok", present=()):
        self.useradd, self.userdel = useradd, userdel
        self.users = {name: os.geteuid() + 1000 for name in present}
        self.calls = []
        self.real_run = subprocess.run

    def run(self, argv, *args, **kwargs):
        argv = [str(word) for word in argv]
        if not argv or argv[0] != _sudo():
            return self.real_run(argv, *args, **kwargs)
        self.calls.append(argv)
        tool = next((word for word in argv if word in ("useradd", "userdel")), None)
        done = lambda code: subprocess.CompletedProcess(argv, code, "", "fake %s exit %d" % (tool or argv[1], code))  # noqa: E731
        if tool == "useradd":
            if self.NAME in self.users:
                return done(9)  # useradd: name in use
            if self.useradd != "fail":
                self.users[self.NAME] = os.geteuid() + 1000
            if self.useradd == "timeout_after_create":
                raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))
            return done(1 if self.useradd in ("fail", "fail_after_create") else 0)
        if tool == "userdel":
            if self.NAME not in self.users:
                return done(6)  # userdel: no such user
            if self.userdel != "ok_but_stays":
                del self.users[self.NAME]
            return done(0)
        return done(1)  # `sudo -u <user> python`: no python for the second user, so setUp stops after creation

    def getpwnam(self, name):
        if name not in self.users:
            raise KeyError(name)
        return pwd.struct_passwd((name, "x", self.users[name], self.users[name], "", "/", "/usr/sbin/nologin"))

    def tools(self):
        return [next((word for word in argv if word in ("useradd", "userdel")), "sudo -u") for argv in self.calls]


class ThrowawayUserTests(unittest.TestCase):
    """API3-R2 on any system: TwoUsersTests' setUp and cleanups run against FakeAccounts."""

    def run_setup(self, accounts):
        case = TwoUsersTests("test_another_uid_is_refused_by_the_real_core_before_any_method")
        result = unittest.TestResult()
        module = sys.modules[__name__]
        with mock.patch.object(module, "two_user_skip_reason", return_value=None), \
                mock.patch.object(secrets, "token_hex", return_value=FakeAccounts.NAME[len("cocoloapi3"):]), \
                mock.patch.object(subprocess, "run", accounts.run), \
                mock.patch.object(pwd, "getpwnam", accounts.getpwnam), \
                mock.patch.object(TwoUsersTests, "start_real_core", side_effect=AssertionError("the body must not run")):
            case.run(result)
        self.assertEqual([], result.skipped, "an account problem is a failure, never a skip")
        return [text for _, text in result.errors + result.failures]

    @tagged("API3-R2", "Faked sudo and user database: a partly made or timed-out throwaway user is still removed.")
    def test_a_partly_created_user_is_removed_and_verified_gone(self):
        for useradd in ("timeout_after_create", "fail_after_create"):
            with self.subTest(useradd=useradd):
                accounts = FakeAccounts(useradd=useradd)
                problems = self.run_setup(accounts)
                self.assertEqual(1, len(problems), problems)  # the failed creation itself, reported
                self.assertEqual(["useradd", "userdel"], accounts.tools())
                self.assertEqual({}, accounts.users, "the partly made user was left behind")

    @tagged("API3-R2", "Faked sudo and user database: userdel 'no such user' (exit 6) counts as removed.")
    def test_a_user_that_was_never_made_counts_as_removed(self):
        accounts = FakeAccounts(useradd="fail")
        problems = self.run_setup(accounts)
        self.assertEqual(1, len(problems), problems)
        self.assertIn("useradd", problems[0])
        self.assertEqual(["useradd", "userdel"], accounts.tools())

    @tagged("API3-R2", "Faked sudo and user database: removal is verified, and a leftover account fails the test.")
    def test_removal_is_verified_and_tools_run_under_timeout_as_root(self):
        accounts = FakeAccounts()
        problems = self.run_setup(accounts)
        self.assertEqual(1, len(problems), problems)  # only the (faked) missing python for the second user
        self.assertEqual(["useradd", "sudo -u", "sudo -u", "userdel"], accounts.tools())
        self.assertEqual({}, accounts.users)
        for argv in (accounts.calls[0], accounts.calls[-1]):  # timeout runs as root and ends the tool itself
            self.assertEqual([_sudo(), "-n", "timeout"], argv[:3])
        accounts = FakeAccounts(userdel="ok_but_stays")
        problems = self.run_setup(accounts)
        self.assertEqual(2, len(problems), problems)
        self.assertIn("still exists", problems[1])

    @tagged("API3-R2", "Faked user database: an account that already has the name is never used or deleted.")
    def test_an_existing_account_with_the_name_is_never_touched(self):
        accounts = FakeAccounts(present=[FakeAccounts.NAME])
        problems = self.run_setup(accounts)
        self.assertEqual(1, len(problems), problems)
        self.assertIn("already exists", problems[0])
        self.assertEqual([], accounts.tools())
        self.assertIn(FakeAccounts.NAME, accounts.users)


class ProofWiringTests(unittest.TestCase):
    """API3-R1: the Linux CI run can neither skip nor leave out the two-user proof without failing."""

    @tagged("API3-R1", "Reads the requirement catalogue, stage list and CI workflow that decide where the proof runs.")
    def test_the_two_user_proof_is_marked_for_linux_and_runs_in_the_linux_integration_job(self):
        root = support.REPOSITORY_ROOT.parent.parent
        catalogue = json.loads((root / "scripts" / "test-requirements.json").read_text())
        self.assertEqual("Linux", catalogue["API-3"]["ci_proof_platform"])
        self.assertEqual(sorted("codex:tests.test_core_api_peer_uid.TwoUsersTests." + name
                                for name in dir(TwoUsersTests) if name.startswith("test_")), catalogue["API-3"]["checks"])
        stages = json.loads((root / "scripts" / "test-stages.json").read_text())
        self.assertEqual("integration", stages["codex:tests.test_core_api_peer_uid"])
        workflow = (root / ".github" / "workflows" / "ci.yml").read_text()
        job = workflow.split("\n  integration:\n", 1)[1].split("\n\n  ", 1)[0]
        self.assertIn("runs-on: ubuntu-latest", job)
        command = next(line for line in job.splitlines() if "parallel_tests.py" in line)
        self.assertIn("--stage integration", command)
        self.assertIn("--include-ci-only", command)  # the CI marker that turns a skipped marked proof into a failure


if __name__ == "__main__":
    unittest.main()
