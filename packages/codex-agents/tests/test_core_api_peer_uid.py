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
  test SKIPS with its reason, so API-3 reports only_skipped (never a vacuous pass).
"""
import functools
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


@functools.cache
def two_user_skip_reason():
    """None when this machine can make and act as a throwaway second user, else why not (the skip reason)."""
    if not sys.platform.startswith("linux"):
        return "API-3 two-user proof runs on Linux CI only (this is %s)" % sys.platform
    if os.environ.get("GITHUB_ACTIONS") != "true" and os.environ.get("COCOLO_TEST_CI") != "1":
        return "API-3 two-user proof creates a system user, so it runs only on CI (GITHUB_ACTIONS/COCOLO_TEST_CI unset)"
    for tool in ("useradd", "userdel"):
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
        self.run_root(["useradd", "--system", "--no-create-home", "--user-group", "--shell", "/usr/sbin/nologin",
                       self.user])
        self.addCleanup(self.run_root, ["userdel", self.user])
        self.uid = pwd.getpwnam(self.user).pw_uid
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

    def run_root(self, argv):
        result = subprocess.run([_sudo(), "-n", *argv], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                timeout=60)
        self.assertEqual(0, result.returncode, "%s: %s" % (argv[0], result.stderr.strip()))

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


if __name__ == "__main__":
    unittest.main()
