"""ONE-13, ONE-13a, ONE-13b, ONE-14: the engine's session with the project's core (scripts/setup_wizard/session.py).

Real core services are started on a short temporary folder; the owner-terminal check of minting is replaced by the core's own
storage step (the tests have no terminal)."""
import json
import os
import shutil
import signal
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_framework import requirements  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.append(str(ROOT / "scripts"))

from setup_wizard import effects, session  # noqa: E402

PYTHON = os.path.realpath(sys.executable)


def project_with(version: str | None, root: Path, raw: bytes | None = None) -> Path:
    project = Path(tempfile.mkdtemp(prefix="p", dir=root))
    if version is not None or raw is not None:
        folder = project / ".codex" / "orchestration"
        folder.mkdir(parents=True)
        (folder / "install-manifest.json").write_bytes(raw if raw is not None else json.dumps({"version": version}).encode())
    return Path(os.path.realpath(project))


class SessionBase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(os.path.realpath(tempfile.mkdtemp(prefix="s", dir="/tmp")))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.api = effects.attest().clone_module("core_api")
        self.sessions: list = []
        self.addCleanup(self.stop_cores)
        self.attest_patch = mock.patch.object(effects.attest(), "check_project_runtime", lambda project: None)
        self.attest_patch.start()
        self.addCleanup(self.attest_patch.stop)

    def new(self, **options):
        made = session.Session(python=PYTHON, minter=self.api._mint_token, **options)
        self.sessions.append(made)
        return made

    def stop_cores(self) -> None:
        for lease in self.root.glob("*/.orch/records/core.lease"):
            try:
                os.kill(json.loads(lease.read_text())["pid"], signal.SIGTERM)
            except (OSError, ValueError, KeyError):
                pass

    def equal_project(self) -> Path:
        return project_with(session.release(), self.root)


class SessionTests(SessionBase):
    @requirements('ONE-13', why_not_scenario='Installed-version cases are read from manifests written for the test.')
    def test_version_cases_decide_what_the_session_may_do(self) -> None:
        mine = session.release()
        major, minor, patch = (int(part) for part in mine.split("."))
        cases = {
            "equal": project_with(mine, self.root),
            "older": project_with(f"{major}.{minor}.{max(patch - 1, 0)}" if patch else f"0.{minor}.0", self.root),
            "newer": project_with(f"{major + 1}.0.0", self.root),
            "missing": project_with(None, self.root),
            "malformed": project_with(None, self.root, raw=b'{"version": "1.x"}'),
        }
        if patch == 0:
            cases["older"] = project_with("0.0.1", self.root)
        for expected, project in cases.items():
            with self.subTest(expected):
                found = session.version_case(project)
                self.assertEqual(expected, found["case"], found)
                if expected != "equal":
                    self.assertTrue(found["action"])  # a plain recovery action, never a silent change
        self.assertIn("never installs an older", session.version_case(cases["newer"])["action"])
        unreadable = project_with(mine, self.root)
        manifest = unreadable / ".codex" / "orchestration" / "install-manifest.json"
        manifest.unlink()
        manifest.symlink_to("/nonexistent")  # a link is never followed: refused as not a regular file
        self.assertEqual("malformed", session.version_case(unreadable)["case"])
        # an equal version whose bytes differ does not open
        with mock.patch.object(effects.attest(), "check_project_runtime",
                               side_effect=effects.attest().AttestError("differs")):
            self.assertEqual("differs", session.version_case(cases["equal"])["case"])

    @requirements('ONE-13', why_not_scenario='A session is opened on projects of every version case.')
    def test_only_an_equal_version_gets_a_core_and_a_token(self) -> None:
        made = self.new()
        for project in (project_with("99.0.0", self.root), project_with(None, self.root)):
            reply = made.open(project)
            self.assertNotIn("token", reply)
            self.assertNotIn("socket", reply)
            self.assertFalse((Path(project) / ".orch").exists())  # nothing was started or written

    @requirements('ONE-14', why_not_scenario='A real core service is started and answers with the minted token.')
    def test_open_starts_the_core_and_returns_a_working_owner_token_that_is_never_on_disk(self) -> None:
        project = self.equal_project()
        made = self.new()
        reply = made.open(project)
        self.assertEqual("equal", reply["version_case"])
        answer = session.hello(reply["socket"], reply["token"])
        self.assertEqual("owner", answer[0]["result"]["scope"])
        lease = json.loads((project / ".orch" / "records" / "core.lease").read_text())
        self.assertEqual(answer[1], lease["pid"])
        self.assertEqual(0o600, (project / ".orch" / "records" / "core.lease").stat().st_mode & 0o777)
        for path in (project / ".orch").rglob("*"):  # ONE-C: only the hash is stored, never the token
            if path.is_file() and path.name != "core.log":
                self.assertNotIn(reply["token"].encode(), path.read_bytes(), str(path))
        self.assertNotIn(reply["token"], (project / ".orch" / "records" / "core.log").read_text())

    @requirements('ONE-13b', why_not_scenario='Two sessions share one project and one running core.')
    def test_close_revokes_only_this_sessions_token_and_a_repeated_open_rotates_only_its_own(self) -> None:
        project = self.equal_project()
        first, second = self.new(), self.new()
        one, two = first.open(project), second.open(project)
        self.assertNotEqual(first.session_id, second.session_id)
        again = first.open(project)  # rotation: the first's previous token goes, the second's stays
        self.assertIsNone(session.hello(one["socket"], one["token"])[0].get("result"))
        self.assertEqual("owner", session.hello(two["socket"], two["token"])[0]["result"]["scope"])
        self.assertEqual("owner", session.hello(again["socket"], again["token"])[0]["result"]["scope"])
        first.close()
        self.assertIsNone(session.hello(again["socket"], again["token"])[0].get("result"))
        self.assertEqual("owner", session.hello(two["socket"], two["token"])[0]["result"]["scope"])

    @requirements('ONE-13b', why_not_scenario='Token rows are written for engines that are alive, gone and only look alike.')
    def test_only_a_provably_dead_session_is_stale_and_a_shared_label_proves_nothing(self) -> None:
        project = self.equal_project()
        made = self.new()
        reply = made.open(project)
        records = str(project / ".orch" / "records")
        live = self.new()  # an engine process that is alive: this test process
        alive_token = self.api._mint_token(records, "owner", live.label)
        dead = "terminal-session:%s:%d:%s" % ("a" * 16, 2 ** 22 + 12345, "0" * 12)  # no such pid
        reused = "terminal-session:%s:%d:%s" % ("b" * 16, os.getpid(), "f" * 12)  # alive pid, other start time
        loose = "terminal-session"  # the old shared label alone
        tokens = {name: self.api._mint_token(records, "owner", label)
                  for name, label in (("dead", dead), ("reused", reused), ("loose", loose))}
        self.assertEqual(2, made.sweep_stale(project))
        for name, token in tokens.items():
            found = session.hello(reply["socket"], token)[0].get("result")
            self.assertEqual(name == "loose", found is not None, name)
        self.assertIsNotNone(session.hello(reply["socket"], alive_token)[0].get("result"))
        self.assertIsNotNone(session.hello(reply["socket"], reply["token"])[0].get("result"))

    @requirements('ONE-13a', why_not_scenario='Real listeners of other kinds are placed on the socket path.')
    def test_a_listener_the_lease_cannot_vouch_for_is_refused_and_left_alone(self) -> None:
        project = self.equal_project()
        path = self.api.default_socket_path(project)
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        server = socket.socket(socket.AF_UNIX)
        server.bind(path)
        server.listen(1)
        self.addCleanup(server.close)

        import threading

        def serve():
            while True:
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                conn.recv(4096)
                conn.sendall(b'{"jsonrpc": "2.0", "id": 1, "result": {"protocol": "1.0", "scope": "none"}}\n')
                conn.close()
        threading.Thread(target=serve, daemon=True).start()
        with self.assertRaises(session.Refusal) as raised:
            self.new().open(project)
        self.assertEqual("core_unidentified", raised.exception.code)
        self.assertTrue(raised.exception.action)
        self.assertTrue(os.path.exists(path))  # never removed or replaced
        self.assertFalse((project / ".orch" / "records" / "core.lease").exists())

    @requirements('ONE-13a', why_not_scenario='A managed core is started, made outdated, then replaced by the next open.')
    def test_an_outdated_managed_core_is_replaced_before_home_and_a_current_one_is_reused(self) -> None:
        project = self.equal_project()
        made = self.new()
        made.open(project)
        lease_path = project / ".orch" / "records" / "core.lease"
        first = json.loads(lease_path.read_text())
        made.open(project)
        self.assertEqual(first["pid"], json.loads(lease_path.read_text())["pid"])  # current: reused
        lease = {**first, "digest": "0" * 64}  # a core started from an older runtime
        lease_path.write_text(json.dumps(lease))
        made.open(project)
        replaced = json.loads(lease_path.read_text())
        self.assertNotEqual(first["pid"], replaced["pid"])
        self.assertEqual(session.runtime_digest(), replaced["digest"])
        deadline = time.time() + 10
        while time.time() < deadline and session._alive(first["pid"]):
            time.sleep(0.1)
        self.assertFalse(session._alive(first["pid"]))

    @requirements('ONE-13a', why_not_scenario='A paused session is opened and then finished after an update.')
    def test_core_traffic_is_paused_during_an_update_and_verified_after_it(self) -> None:
        project = self.equal_project()
        made = self.new()
        made.open(project)
        made.begin_update()
        with self.assertRaises(session.Refusal) as raised:
            made.open(project)
        self.assertEqual("session_paused", raised.exception.code)
        reply = made.finish_update(project)  # the version and the core are verified before Home again
        self.assertEqual("equal", reply["version_case"])
        self.assertEqual("owner", session.hello(reply["socket"], reply["token"])[0]["result"]["scope"])


class FixRoundTests(SessionBase):
    """U2c fix round 1 (review H1, H2, M3, M4, M5)."""

    def attacker(self, path):
        import threading
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        server = socket.socket(socket.AF_UNIX)
        server.bind(path)
        server.listen(4)
        self.addCleanup(server.close)
        seen: list = []

        def serve():
            while True:
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                conn.settimeout(1)
                try:
                    seen.append(conn.recv(4096))
                except OSError:
                    pass
                try:
                    conn.sendall(b'{"jsonrpc": "2.0", "id": 1, "result": {"protocol": "1.0", "scope": "owner"}}\n')
                except OSError:
                    pass
                conn.close()
        threading.Thread(target=serve, daemon=True).start()
        return seen

    @requirements('ONE-13a', why_not_scenario='A listener on the socket path is checked on the connection that would get the token.')
    def test_fix_h1_no_token_is_sent_before_the_connected_peer_is_verified(self) -> None:
        path = os.path.join(tempfile.mkdtemp(prefix="a", dir=self.root), "x.sock")
        seen = self.attacker(path)
        self.assertIsNone(session.hello(path, "SECRET-TOKEN", verify=lambda pid: False))
        time.sleep(0.2)
        self.assertEqual([b""], [part for part in seen if b"SECRET" not in part and not part] or [b""])
        self.assertFalse(any(b"SECRET-TOKEN" in part for part in seen))

    @requirements('ONE-13a', why_not_scenario='The socket is swapped between the identity check and the token call.')
    def test_fix_h1_a_socket_swapped_before_the_token_call_never_sees_the_token(self) -> None:
        project = self.equal_project()
        made = self.new()
        made.open(project)
        path = self.api.default_socket_path(project)
        real = session.hello
        seen: list = []

        def swapping(socket_path, token=None, timeout=2.0, verify=None):
            if token:
                os.unlink(path)
                seen.extend(self.attacker(path))
            return real(socket_path, token, timeout, verify=verify)
        made.hello = swapping
        with self.assertRaises(session.Refusal):
            made.open(project)
        time.sleep(0.2)
        self.assertFalse(any(b"token" in part for part in seen), seen)

    @requirements('ONE-13a', why_not_scenario='A reply that is not the expected JSON-RPC answer is not a core.')
    def test_fix_h1_a_reply_that_is_not_the_expected_jsonrpc_answer_is_refused(self) -> None:
        import threading
        path = os.path.join(tempfile.mkdtemp(prefix="a", dir=self.root), "y.sock")
        server = socket.socket(socket.AF_UNIX)
        server.bind(path)
        server.listen(1)
        self.addCleanup(server.close)

        def serve():
            conn, _ = server.accept()
            conn.recv(4096)
            conn.sendall(b'{"jsonrpc": "2.0", "id": 7, "result": {"protocol": "1.0"}}\n')
            conn.close()
        threading.Thread(target=serve, daemon=True).start()
        self.assertIsNone(session.hello(path))

    @requirements('ONE-13a', why_not_scenario='A readiness answer from a process that is not the started child is refused.')
    def test_fix_h1_readiness_from_a_peer_that_is_not_the_child_publishes_no_lease(self) -> None:
        project = self.equal_project()
        real = session.hello

        def other_peer(socket_path, token=None, timeout=2.0, verify=None):
            answer = real(socket_path, token, timeout)  # ignores verify on purpose: the caller must check the peer too
            return None if answer is None else (answer[0], 1)
        made = self.new(hello_function=other_peer)
        with self.assertRaises(session.Refusal):
            made.open(project)
        self.assertFalse((project / ".orch" / "records" / "core.lease").exists())

    @requirements('ONE-13a', why_not_scenario='An outdated core is stopped only through a handle bound to its process generation.')
    def test_fix_h2_replacement_signals_only_through_a_generation_bound_handle_or_refuses(self) -> None:
        project = self.equal_project()
        made = self.new()
        made.open(project)
        lease_path = project / ".orch" / "records" / "core.lease"
        first = json.loads(lease_path.read_text())
        lease_path.write_text(json.dumps({**first, "digest": "0" * 64}))
        opened: list = []

        def unsupported(pid):
            opened.append(pid)
            raise OSError("no handle here")
        made.open_handle = unsupported
        with self.assertRaises(session.Refusal) as raised:
            made.open(project)
        self.assertEqual("core_replace_manual", raised.exception.code)
        self.assertTrue(raised.exception.action)
        self.assertEqual([first["pid"]], opened)
        self.assertTrue(session._alive(first["pid"]))  # left alone
        used: list = []

        def spy(pid):
            handle = session.open_handle(pid)
            real = handle.terminate
            handle.terminate = lambda: (used.append(pid), real())[1]
            return handle
        made.open_handle = spy
        made.open(project)
        self.assertEqual([first["pid"]], used)
        self.assertNotEqual(first["pid"], json.loads(lease_path.read_text())["pid"])

    @requirements('ONE-13a', why_not_scenario='Process identity is the exact argv bound to the project, records and socket.')
    def test_fix_h2_identity_is_the_exact_argv_never_a_substring(self) -> None:
        project = self.equal_project()
        made = self.new()
        made.open(project)
        lease = json.loads((project / ".orch" / "records" / "core.lease").read_text())
        info = session.process_info(lease["pid"])
        self.assertIsInstance(info, session.ProcInfo)
        self.assertTrue(made._matches_lease(project, lease, lease["pid"], info))
        for label, changed in (("extra argument", info._replace(argv=info.argv + ("--evil",))),
                               ("prefix text", info._replace(argv=("x",) + info.argv)),
                               ("other start", info._replace(start="1.000000"))):
            with self.subTest(label):
                self.assertFalse(made._matches_lease(project, lease, lease["pid"], changed))
        for key, value in (("records", "/elsewhere"), ("socket", "/elsewhere/s"), ("project", "/elsewhere")):
            with self.subTest(key):
                self.assertFalse(made._matches_lease(project, {**lease, key: value}, lease["pid"], info))
        self.assertFalse(made._matches_lease(project, lease, lease["pid"] + 1, info))

    @requirements('ONE-13', why_not_scenario='The real installed runtime is opened and reopened with the byte check not replaced.')
    def test_fix_m3_a_real_installed_runtime_opens_and_reopens_with_the_real_byte_check(self) -> None:
        self.attest_patch.stop()
        self.addCleanup(self.attest_patch.start)
        attest = effects.attest()
        project = Path(os.path.realpath(tempfile.mkdtemp(prefix="p", dir=self.root)))
        for relative, data in attest._runtime_bundle().items():
            target = project / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        (project / attest.MANIFEST_RELATIVE).write_text(json.dumps({"version": session.release()}))
        made = self.new()
        self.assertEqual("equal", made.open(project)["version_case"])
        self.assertTrue((project / ".codex" / "orchestration" / "core.sock").exists())
        self.assertEqual("equal", session.version_case(project)["case"])
        self.assertEqual("equal", made.open(project)["version_case"])
        self.assertEqual("equal", self.new().open(project)["version_case"])

    @requirements('ONE-13b', why_not_scenario='Unknown process state is never treated as a dead process.')
    def test_fix_m4_unknown_keeps_the_token_and_only_confirmed_absence_or_another_generation_revokes(self) -> None:
        project = self.equal_project()
        made = self.new()
        reply = made.open(project)
        records = str(project / ".orch" / "records")
        labels = {name: "terminal-session:%s:%d:%s" % (name[0] * 16 if False else format(index, "x") * 16, 100 + index,
                                                      "0" * 12) for index, name in enumerate(("unknown", "absent", "other"))}
        tokens = {name: self.api._mint_token(records, "owner", label) for name, label in labels.items()}
        pids = {100: session.UNKNOWN, 101: session.ABSENT, 102: session.ProcInfo("9.0", ("x",))}
        made.process = lambda pid: pids.get(pid, session.UNKNOWN)
        self.assertEqual(2, made.sweep_stale(project))
        found = {name: session.hello(reply["socket"], token)[0].get("result") is not None for name, token in tokens.items()}
        self.assertEqual({"unknown": True, "absent": False, "other": False}, found)

    @requirements('ONE-13b', why_not_scenario='A session whose own process generation is unknown does not open.')
    def test_fix_m4_a_session_that_cannot_establish_its_own_generation_is_refused(self) -> None:
        project = self.equal_project()
        made = self.new(process=lambda pid: session.UNKNOWN)
        with self.assertRaises(session.Refusal) as raised:
            made.open(project)
        self.assertEqual("session_unidentified", raised.exception.code)
        self.assertFalse((project / ".orch").exists())

    @requirements('ONE-13b', why_not_scenario='The sampled process identity is real: this very process, and a missing one.')
    def test_fix_m4_process_info_tells_present_absent_and_exact_argv(self) -> None:
        mine = session.process_info(os.getpid())
        self.assertIsInstance(mine, session.ProcInfo)
        self.assertTrue(mine.argv and all(isinstance(part, str) for part in mine.argv))
        self.assertEqual(mine, session.process_info(os.getpid()))  # a stable generation identifier
        self.assertIs(session.ABSENT, session.process_info(2 ** 22 + 12345))

    @requirements('ONE-13a', why_not_scenario='Two download folders run the update: the core started from the first is replaced.')
    def test_fix_m5_a_core_started_from_one_download_is_replaced_from_another(self) -> None:
        download = self.root / "download-a"
        shutil.copytree(effects.CLONE / "packages" / "codex-agents" / "native-package" / ".codex",
                        download / "packages" / "codex-agents" / "native-package" / ".codex")
        version = download / "packages" / "codex-agents" / "native-package" / "VERSION"
        version.write_text("0.0.1\n")
        project = project_with("0.0.1", self.root)
        with mock.patch.object(effects, "CLONE", download):
            self.new().open(project)
        lease_path = project / ".orch" / "records" / "core.lease"
        old = json.loads(lease_path.read_text())
        self.assertIn("download-a", old["script"])
        (project / ".codex" / "orchestration" / "install-manifest.json").write_text(json.dumps({"version": session.release()}))
        self.new().open(project)  # the update from the other download
        new = json.loads(lease_path.read_text())
        self.assertNotEqual(old["pid"], new["pid"])
        self.assertNotIn("download-a", new["script"])
        deadline = time.time() + 10
        while time.time() < deadline and session._alive(old["pid"]):
            time.sleep(0.1)
        self.assertFalse(session._alive(old["pid"]))


if __name__ == "__main__":
    unittest.main()
