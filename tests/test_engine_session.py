"""ONE-EXE U2: the setup engine (`setup.sh --engine`) and its duplex protocol on fds 3 and 4.

Real entry point: `bash setup.sh --engine` through the test's stand-in python3, fds 3/4 real pipes, a pty on fds 0-2.
Focused unit tests drive the Engine class over in-process pipes (no process)."""
import json
import os
import signal
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_update_support import REGISTERED  # noqa: E402
import test_setup_sh as base  # noqa: E402  (a module, so its test classes are not discovered a second time here)
from test_setup_sh import SETUP, TOKEN  # noqa: E402
from test_framework import requirements  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.append(str(ROOT / "scripts"))


class Client:
    """The terminal's side of the protocol: one object per line, read with a deadline."""

    def __init__(self, to_engine: int, from_engine: int) -> None:
        self.out, self.inp, self.buffer, self.seen = to_engine, from_engine, b"", []

    def send(self, message) -> None:
        os.write(self.out, (message if isinstance(message, bytes) else json.dumps(message).encode()) + b"\n")

    def recv(self, timeout: float = 30.0):
        import select
        end = time.monotonic() + timeout
        while b"\n" not in self.buffer:
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.inp], [], [], left)[0]:
                raise TimeoutError(f"no message in {timeout}s; seen {self.seen[-10:]}")
            chunk = os.read(self.inp, 65536)
            if not chunk:
                return None
            self.buffer += chunk
        line, self.buffer = self.buffer.split(b"\n", 1)
        message = json.loads(line)
        self.seen.append(message)
        return message


    def until(self, wanted, timeout: float = 30.0):
        """The first message `wanted(message)` accepts (notifications in between are skipped)."""
        end = time.monotonic() + timeout
        while True:
            message = self.recv(max(end - time.monotonic(), 0.1))
            if message is None or wanted(message):
                return message


class EngineHarness(unittest.TestCase):
    """bash setup.sh --engine with fds 3/4 and a pty (the real pipes). The stand-in python3 environment of the real set-up
    tests is borrowed method by method (not inherited: a subclass would re-run every one of that class's tests)."""

    skipped = ("setUp", "_fixture_set_up", "make_project", "apply_count", "ops_lines", "scratch_entries", "assert_no_working_files_left",
               "_reap", "_kill_and_wait", "finish")

    for _name in skipped:
        locals()[_name] = base.WizardTerminalTests.__dict__[_name]
    del _name

    # The borrowed setUp reads this (docs/requirements/094/wizard-homes.md): explicit names only. These runs go through the
    # machine checks (owner version and login probes), which refuse a machine home whose private state folder is missing.
    established_home_tests = frozenset({
        "test_a_second_start_is_one_python_launch_and_session_open_reaches_an_authenticated_core",
        "test_a_set_up_over_the_protocol_authorises_apply_only_by_this_previews_answer_and_the_engine_survives_runs",
        "test_the_states_refuse_what_does_not_belong_and_a_malformed_line_leaves_the_run_untouched",
    })

    def why_differs(self, project: Path):
        """Run 8 R8-5 diagnostic (run 9: plus the interpreter keys): what check_project_runtime says, the project's
        .codex/orchestration names, the key folders under .cocolo-bytecode and the key the engine's python computes (bounded,
        scrubbed). Lazy: the key probe starts a Python, which must not count as a launch of the test's stand-in python3."""
        outer = self

        class Lazy:
            def __repr__(self):
                return outer._why_differs(project)
        return Lazy()

    def _why_differs(self, project: Path) -> str:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
        try:
            import attest
            try:
                attest.check_project_runtime(Path(project))
                said = "check_project_runtime: passes here"
            except Exception as exc:  # the message is the point
                said = "check_project_runtime: %s: %s" % (type(exc).__name__, exc)
            folder = Path(project) / ".codex" / "orchestration"
            names = sorted(str(item.relative_to(folder)) for item in folder.rglob("*"))[:80] if folder.is_dir() else []
            keys = sorted(str(item.relative_to(folder)) for item in folder.glob(".cocolo-bytecode/*/*"))
            import subprocess
            ran = subprocess.run(
                [str(self.fakes / "python3"), "-I", "-c",
                 "import sys; sys.path.insert(0, %r); import bytecode_runtime as b; print(sys.executable); print(b.interpreter_key())"
                 % str(folder)], capture_output=True, text=True, timeout=30)
            engine_key = (ran.stdout + ran.stderr).strip().replace("\n", " key=")
            said += "\nbytecode interpreter keys on disk: %s\nengine python (executable, key): %s" % (keys, engine_key)
        except Exception as exc:
            said, names = "diagnostic failed: %s" % exc, []
        return (said + "\nentries: " + ", ".join(names)).replace(str(Path.home()), "~")[:4000]

    def start_engine(self, cwd: Path, extra_env: dict | None = None) -> Client:
        import fcntl
        import pty
        import struct
        import termios
        keep = []
        for original in (*os.pipe(), *os.pipe()):  # moved above the low descriptors; the originals are closed
            keep.append(fcntl.fcntl(original, fcntl.F_DUPFD, 10))
            os.close(original)
        req_r, req_w, rep_r, rep_w = keep
        for fd in keep:
            os.set_inheritable(fd, False)
        env = dict(self.env, **(extra_env or {}))
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.dup2(req_r, 3)
            os.dup2(rep_w, 4)
            os.closerange(5, 256)
            os.chdir(cwd)
            os.execvpe("bash", ["bash", str(SETUP), "--engine"], env)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
        os.close(req_r)
        os.close(rep_w)
        self.addCleanup(self._reap)
        self.addCleanup(lambda: [os.close(fd) for fd in (req_w, rep_r) if _open(fd)])
        self.req_w = req_w
        return Client(req_w, rep_r)

    def drain_tty(self) -> None:
        import select
        while select.select([self.fd], [], [], 0)[0]:
            try:
                self.transcript += os.read(self.fd, 65536).decode(errors="replace")
            except OSError:
                return

    def initialize(self, client: Client) -> dict:
        client.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocol": 1, "release": "x"}})
        reply = client.recv(40)
        return reply


def _open(fd: int) -> bool:
    try:
        os.fstat(fd)
        return True
    except OSError:
        return False


class Answerer:
    """Answers the engine's ui.* requests the way the straight set-up test presses keys."""

    def __init__(self, project: Path, checks: Path, *, hook=None) -> None:
        self.project, self.checks, self.hook, self.questions = project, checks, hook, []

    def answer(self, message):
        method, params = message["method"], message.get("params", {})
        self.questions.append((message["id"], method, params))
        if self.hook is not None:
            held = self.hook(message)
            if held is not None:
                return held
        if method == "ui.ask_text":
            return {"text": str(self.checks) if "operational-checks" in params["prompt"] else str(self.project)}
        if method == "ui.toggles":
            state = params["state"]
            return {"state": ("0" if "Codex" in params["items"][0] else state[0]) + state[1:]}
        if method == "ui.menu":
            items = params["items"]
            for wanted in ("Not now", "Set up (recommended)", "Looks right, continue", "Install now", "Commit now"):
                for index, item in enumerate(items):
                    if item.startswith(wanted):
                        return {"index": index}
            return {"index": 0}
        return {}


class EngineSessionTests(EngineHarness):
    def converse(self, client, run_id, answerer, *, until=None):
        """Answer requests until the reply to `run_id`; returns (reply, notifications)."""
        notes = []
        while True:
            message = client.recv(60)
            self.assertIsNotNone(message, "the engine closed its output")
            if message.get("id") == run_id and "method" not in message:
                return message, notes
            if "method" in message and "id" in message:
                if message["method"] == "tty.handover" or message["method"].startswith("ui."):
                    result = answerer.answer(message)
                    if result == "skip":
                        continue
                    client.send({"jsonrpc": "2.0", "id": message["id"], "result": result})
            else:
                notes.append(message)
            if until is not None and until(message):
                return message, notes

    def env_for_run(self):
        self.attest_count = self.base / "attest.count"
        return {**REGISTERED, "FAKE_ATTEST": str(self.attest_count)}

    @requirements('ONE-11', why_not_scenario='Real bash setup.sh --engine with fds 3/4 pipes and a pty; the protocol conversation is the scenario.')
    def test_the_states_refuse_what_does_not_belong_and_a_malformed_line_leaves_the_run_untouched(self):
        project, checks = self.make_project()
        client = self.start_engine(project, self.env_for_run())
        client.send({"jsonrpc": "2.0", "id": 5, "method": "setup.run", "params": {"project": str(project)}})
        refused = client.recv(40)  # anything before initialize
        self.assertEqual(-32600, refused["error"]["code"], refused)
        client.send(b"{not json")
        self.assertEqual(-32700, client.recv(10)["error"]["code"])
        reply = self.initialize(client)
        self.assertEqual(1, reply["result"]["protocol"], reply)
        self.assertIsInstance(reply["result"]["engine_pid"], int)
        client.send({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocol": 1, "release": "x"}})
        self.assertEqual(-32600, client.recv(10)["error"]["code"])  # initialize only once
        client.send({"jsonrpc": "2.0", "id": 3, "method": "setup.run", "params": {"project": str(project)}})
        first = None
        while first is None:
            message = client.recv(60)
            if message.get("method", "").startswith("ui.") and "id" in message:
                first = message
        client.send({"jsonrpc": "2.0", "id": 4, "method": "setup.run", "params": {"project": str(project)}})
        busy = client.until(lambda m: m.get("id") == 4)
        self.assertEqual("busy", busy["error"]["data"]["code"], busy)  # one mutating run at a time
        client.send(b'[1,2')
        bad = client.until(lambda m: "error" in m and m.get("id") is None)
        self.assertEqual(-32700, bad["error"]["code"], bad)  # the bad line is refused, the run untouched
        client.send({"jsonrpc": "2.0", "id": 6, "method": "shutdown"})
        refused = client.until(lambda m: m.get("id") == 6)
        self.assertEqual("busy", refused["error"]["data"]["code"], refused)  # never mid-run
        os.kill(self.pid, signal.SIGTERM)  # the cancel of the run; the run's own reply says stopped
        reply, _ = self.converse(client, 3, Answerer(project, checks, hook=lambda m: "skip"))
        self.assertIn(reply["result"]["status"], ("stopped",), reply)
        self.assertEqual("none", reply["result"]["changed"])
        client.send({"jsonrpc": "2.0", "id": 7, "method": "shutdown"})
        self.assertEqual({}, client.until(lambda m: m.get("id") == 7)["result"])
        self.assertEqual(0, self.finish(timeout=20))

    @requirements('ONE-7', why_not_scenario='Real engine over real pipes: the owner answers the preview question; stale, duplicate and unknown ids are sent in between.')
    @requirements('ONE-9c', why_not_scenario='The same engine process runs set-up, a refused update (no trusted control-project record, decision 607) and a cancelled set-up, one after another.')
    @requirements('ONE-8', why_not_scenario='The real engine hands the terminal over for the billing hand-off; nothing secret is on the protocol.')
    def test_a_set_up_over_the_protocol_authorises_apply_only_by_this_previews_answer_and_the_engine_survives_runs(self):
        project, checks = self.make_project()
        client = self.start_engine(project, self.env_for_run())
        pid = self.initialize(client)["result"]["engine_pid"]
        probes = {"done": False}

        def hook(message):
            if message["method"] == "ui.menu" and "Install now" in message["params"]["items"] and not probes["done"]:
                probes["done"] = True
                qid = message["id"]
                self.assertEqual(0, self.apply_count(), "applied before the owner answered")
                client.send({"jsonrpc": "2.0", "id": "old:1", "result": {"index": 0}})  # unknown
                client.send({"jsonrpc": "2.0", "id": qid.rsplit(":", 1)[0] + ":zz", "result": {"index": 0}})  # stale digest
                client.send({"jsonrpc": "2.0", "id": qid, "result": {"index": 99}})  # invalid answer, question stays
                rejected = [client.recv(10) for _ in range(3)]
                self.assertEqual(["unknown", "stale", "invalid"], [r["params"]["reason"] for r in rejected], rejected)
                self.assertTrue(all(r["method"] == "ui.rejected" for r in rejected))
                self.assertEqual(0, self.apply_count(), "a wrong answer authorised the apply")
                client.send({"jsonrpc": "2.0", "id": qid, "result": {"index": 0}})  # the real answer
                client.send({"jsonrpc": "2.0", "id": qid, "result": {"index": 0}})  # a duplicate of it
                return "skip"  # the duplicate is rejected the next time the engine waits (checked from the notifications)
            return None
        client.send({"jsonrpc": "2.0", "id": 10, "method": "setup.run", "params": {"project": str(project)}})
        answerer = Answerer(project, checks, hook=hook)
        reply, notes = self.converse(client, 10, answerer)
        self.assertEqual("done", reply["result"]["status"], (reply, self.plain_tty()))
        self.assertEqual("some", reply["result"]["changed"])
        self.assertEqual(str(project), reply["result"]["project"])
        self.assertTrue(probes["done"])
        self.assertIn("duplicate", [n["params"]["reason"] for n in notes if n.get("method") == "ui.rejected"])
        self.assertGreater(self.apply_count(), 0)
        self.assertIn("tty.handover", [q[1] for q in answerer.questions])
        self.assertTrue(any(n.get("method") == "log.line" for n in notes), "the step log streams as it happens")
        wire = json.dumps(client.seen)
        self.assertNotIn(TOKEN, wire)
        # F4-ONE (decisions 607, 834): a real engine has no trusted control-project record, so update.run is refused before
        # anything starts (no question, no apply), with the plain way to update a project that is not the control project.
        before = self.apply_count()
        client.send({"jsonrpc": "2.0", "id": 11, "method": "update.run", "params": {"project": str(project)}})
        update_answers = Answerer(project, checks)
        reply, _ = self.converse(client, 11, update_answers)
        self.assertEqual([], update_answers.questions, "a refused update asks nothing")
        self.assertEqual(("failed", "none"), (reply["result"]["status"], reply["result"]["changed"]), reply)
        self.assertIn("./setup.sh --update", " ".join(reply["result"]["summary"]), reply)
        self.assertEqual(before, self.apply_count())
        # A set-up on the installed project, cancelled by SIGTERM at its first question: stopped, same process, still serving.
        for run_id, method in ((14, "setup.run"),):
            client.send({"jsonrpc": "2.0", "id": run_id, "method": method, "params": {"project": str(project)}})
            client.until(lambda m: m.get("method", "").startswith("ui."))
            os.kill(self.pid, signal.SIGTERM)
            reply, _ = self.converse(client, run_id, Answerer(project, checks, hook=lambda m: "skip"))
            self.assertEqual("stopped", reply["result"]["status"], reply)
        client.send({"jsonrpc": "2.0", "id": 13, "method": "initialize", "params": {}})
        self.assertEqual(-32600, client.until(lambda m: m.get("id") == 13)["error"]["code"])  # same process, own state machine
        self.assertEqual(pid, self.pid_of_engine())
        client.send({"jsonrpc": "2.0", "id": 15, "method": "shutdown"})
        self.assertEqual(0, self.finish(timeout=20))
        self.assert_no_working_files_left()

    @staticmethod
    def stop_core(project: Path) -> None:
        """The core service a session started is shared per project and outlives the window: stop this test's."""
        try:
            os.kill(json.loads((project / ".orch" / "records" / "core.lease").read_text())["pid"], signal.SIGTERM)
        except (OSError, ValueError, KeyError):
            pass

    def plain_tty(self) -> str:
        self.drain_tty()
        return self.transcript[-800:]

    def pid_of_engine(self) -> int:
        return self.pid  # the bash process execs the engine: one pid for the whole window session

    @requirements('ONE-14', why_not_scenario='Real engine over real pipes: set-up, then a second window start reaches an authenticated core with one Python launch.')
    @requirements('ONE-3', why_not_scenario='Real engine over real pipes: the launches of a normal start are counted by the stand-in python3.')
    def test_a_second_start_is_one_python_launch_and_session_open_reaches_an_authenticated_core(self):
        import shutil
        import socket as sockets
        import tempfile
        short = Path(os.path.realpath(tempfile.mkdtemp(prefix="s", dir="/tmp")))
        self.addCleanup(shutil.rmtree, short, True)
        project, checks = self.make_project(base=short)
        if len(str(project / ".codex" / "orchestration" / "core.sock")) > 100:
            self.skipTest("the core socket path would be too long for this machine")
        env = self.env_for_run()
        self.addCleanup(self.stop_core, project)
        client = self.start_engine(project, env)
        self.initialize(client)
        client.send({"jsonrpc": "2.0", "id": 10, "method": "setup.run", "params": {"project": str(project)}})
        reply, _ = self.converse(client, 10, Answerer(project, checks))
        self.assertEqual("done", reply["result"]["status"], reply)
        client.send({"jsonrpc": "2.0", "id": 11, "method": "shutdown"})
        self.assertEqual(0, self.finish(timeout=30))
        # The second start runs on a plain passthrough python3 (the launch is logged, then the real interpreter runs). Run 9 R8-5:
        # no `exec -a`: on Linux argv[0] sets sys.executable, so a script path there changes the interpreter key
        # (bytecode_runtime.interpreter_key) and the first start's .cocolo-bytecode folder reads as an extra entry. Like the
        # first start's stand-in, the real interpreter is exec'd by its own path, so both starts have one interpreter identity.
        launches = self.base / "launches.log"
        passthrough = self.fakes / "python3"
        passthrough.write_text('#!/bin/bash\necho "$*" >> "%s"\nexec "%s" "$@"\n' % (launches, base.TRUSTED_PY))
        passthrough.chmod(0o755)
        client = self.start_engine(project, env)
        self.initialize(client)
        client.send({"jsonrpc": "2.0", "id": 20, "method": "session.open", "params": {"project": str(project)}})
        opened = client.until(lambda m: m.get("id") == 20, 60)
        self.assertNotIn("error", opened, opened)
        result = opened["result"]
        self.assertEqual("equal", result["version_case"], (result, self.why_differs(project)))
        self.assertTrue(result["token"] and result["socket"] and result["session_id"])
        with sockets.socket(sockets.AF_UNIX) as sock:  # the token authenticates against the project's own core
            sock.settimeout(10)
            sock.connect(result["socket"])
            sock.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocol": "1.0", "token": result["token"]}}) + "\n").encode())
            answer = json.loads(sock.makefile().readline())
        self.assertIn("result", answer, answer)
        client.send({"jsonrpc": "2.0", "id": 21, "method": "session.close", "params": {}})
        self.assertEqual({"closed": True}, client.until(lambda m: m.get("id") == 21)["result"])
        client.send({"jsonrpc": "2.0", "id": 22, "method": "shutdown"})
        self.assertEqual(0, self.finish(timeout=30))
        found = [line for line in launches.read_text().splitlines() if "core_api.py" not in line]
        self.assertEqual(1, len(found), launches.read_text()[:2000])  # the engine; the core service is excluded by name

    @requirements('ONE-9', why_not_scenario='Real engine: the terminal closes its end mid-run; the engine cleans up and exits, nothing is left behind.')
    def test_end_of_input_mid_run_is_a_cancel_and_leaves_nothing_behind(self):
        project, checks = self.make_project()
        client = self.start_engine(project, self.env_for_run())
        self.initialize(client)
        client.send({"jsonrpc": "2.0", "id": 3, "method": "setup.run", "params": {"project": str(project)}})
        while not client.recv(60).get("method", "").startswith("ui."):
            pass
        os.close(self.req_w)  # the terminal is gone
        try:
            self.assertEqual(130, self.finish(timeout=30))
        except AssertionError:
            self.fail(self.plain_tty())
        self.assert_no_working_files_left()

    @requirements('ONE-15', why_not_scenario='Real engine: the reviewed method takes only the project path; the authoritative recheck refuses.')
    def test_reviewed_install_is_its_own_method_with_only_the_project_and_the_pythons_own_recheck(self):
        project, checks = self.make_project()
        client = self.start_engine(project, self.env_for_run())
        self.initialize(client)
        client.send({"jsonrpc": "2.0", "id": 3, "method": "install.reviewed",
                     "params": {"project": str(project), "gates": {"digest": True}}})
        self.assertEqual("invalid_params", client.recv(10)["error"]["data"]["code"])  # no gate booleans from Go
        client.send({"jsonrpc": "2.0", "id": 4, "method": "install.reviewed", "params": {"project": str(project)}})
        reply, _ = self.converse(client, 4, Answerer(project, checks))
        self.assertEqual("failed", reply["result"]["status"], reply)
        self.assertEqual("none", reply["result"]["changed"])
        self.assertIn("not connected", " ".join(reply["result"]["summary"]))
        client.send({"jsonrpc": "2.0", "id": 5, "method": "shutdown"})
        self.assertEqual(0, self.finish(timeout=20))


class KnownControlRecord:
    """F4-ONE (decision 607): a trusted control-project record naming another folder, so these unit tests' update.run may start.
    Without one (every real engine today) the control project is unknown and update.run is refused."""

    def inspect(self):
        from setup_wizard.terminal_actions import ReviewedStatus
        return ReviewedStatus("/elsewhere/control", "", False, {})

    def install(self, control, build):  # never reached by update.run
        raise AssertionError("install")


class EngineUnitTests(unittest.TestCase):
    """The Engine over in-process pipes: bounds, deadlines, question ids, hand-over; no process."""

    def pair(self, **options):
        from setup_wizard import engine
        req_r, req_w = os.pipe()
        rep_r, rep_w = os.pipe()
        for fd in (req_r, req_w, rep_r, rep_w):
            self.addCleanup(lambda fd=fd: os.close(fd) if _open(fd) else None)
        options.setdefault("preload", lambda check=None: None)  # the real preload loads this clone's code into a process
        return engine.Engine(req_r, rep_w, **options), Client(req_w, rep_r), engine

    @requirements('ONE-11', why_not_scenario='Unit: the writer and line reader are driven directly over pipes.')
    def test_the_writer_is_bounded_and_a_stalled_terminal_is_lost_after_its_deadline(self):
        eng, client, module = self.pair(stall_seconds=0.3)
        for number in range(200):  # nobody reads fd 4: the pipe fills, then the bounded queue, then the deadline
            try:
                eng.notify("log.line", {"text": "x" * 4000 + str(number)})
            except module.TerminalLost:
                break
        else:
            self.fail("an unread terminal never counted as lost")
        self.assertLessEqual(len(eng.channel.queue), module.QUEUE_LIMIT)

    @requirements('ONE-11', why_not_scenario='Unit: an oversize line is refused without ending the session.')
    def test_an_oversize_line_is_refused_and_the_next_request_still_works(self):
        eng, client, module = self.pair()
        from unittest import mock
        patch = mock.patch.object(module, "LINE_CAP", 2000)
        patch.start()
        self.addCleanup(patch.stop)
        client.send(b"x" * 3000)
        client.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocol": 1, "release": "r"}})
        eng.serve_until_ready(deadline=5)
        codes = [client.recv(5), client.recv(5)]
        self.assertEqual("too_large", codes[0]["error"]["data"]["code"], codes)
        self.assertEqual(1, codes[1]["result"]["protocol"])

    @requirements('ONE-11', why_not_scenario='Unit: initialize has its own 10 s deadline (shortened here).')
    def test_no_initialize_in_time_ends_the_session(self):
        eng, _client, module = self.pair()
        with self.assertRaises(module.TerminalLost):
            eng.serve_until_ready(deadline=0.3)

    @requirements('ONE-7', why_not_scenario='Unit: a question id is single use, run scoped, and a preview id dies with a changed plan.')
    def test_a_preview_answer_is_refused_when_the_plan_changed_after_the_question(self):
        eng, client, module = self.pair()
        eng.state = "running"
        eng.run_id = "r1"
        plan = {"digest": "aaaa"}
        qid = eng.next_qid(digest=lambda: plan["digest"])
        self.assertEqual("r1:1:aaaa", qid)
        eng.send_request("ui.menu", {"items": ["Install now"]}, qid)
        plan["digest"] = "bbbb"  # the preview changed while the question was open
        client.send({"jsonrpc": "2.0", "id": qid, "result": {"index": 0}})
        client.recv(5)  # the request
        with self.assertRaises(module.PreviewChanged):
            eng.wait_answer(qid, validate=lambda result: result)
        client.send({"jsonrpc": "2.0", "id": qid, "result": {"index": 0}})  # a late duplicate never authorises anything
        eng.pump(0.1)
        self.assertEqual("duplicate", client.recv(5)["params"]["reason"])

    @requirements('ONE-8', why_not_scenario='Unit: the hand-over asks first and prompts only after the terminal acknowledged.')
    def test_a_prompt_runs_only_after_the_terminal_acknowledged_the_hand_over_and_the_screen_always_comes_back(self):
        from setup_wizard import engine
        eng, client, _ = self.pair()
        eng.state = "running"
        eng.run_id = "r1"
        order = []
        terminal = engine.JsonTerminal(eng)
        client.send({"jsonrpc": "2.0", "id": "r1:1", "result": {}})
        with self.assertRaises(RuntimeError):
            with terminal.handover("attest"):
                order.append("prompt")
                self.assertEqual("handover", eng.state)
                raise RuntimeError("the prompt failed")
        self.assertEqual("running", eng.state)
        first = client.recv(5)
        second = client.until(lambda m: m.get("method") == "tty.done", 5)  # restored on every exit
        self.assertEqual("tty.handover", first["method"])
        self.assertEqual("tty.done", second["method"])
        self.assertEqual(["prompt"], order)
        eng2, client2, _ = self.pair()
        eng2.state, eng2.run_id = "running", "r2"
        terminal2 = engine.JsonTerminal(eng2)
        with self.assertRaises(engine.TerminalLost):  # never acknowledged: the prompt never starts
            os.close(client2.out)
            with terminal2.handover("attest"):
                order.append("must not run")
        self.assertEqual(["prompt"], order)

    @requirements('ONE-11', why_not_scenario='Unit: a mutating request id seen once is never run twice.')
    def test_a_repeated_mutating_request_is_refused_not_run_again(self):
        eng, client, module = self.pair()
        client.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocol": 1, "release": "r"}})
        eng.serve_until_ready(deadline=5)
        client.recv(5)
        client.send({"jsonrpc": "2.0", "id": 2, "method": "setup.run", "params": {}})
        client.send({"jsonrpc": "2.0", "id": 2, "method": "setup.run", "params": {}})
        got = eng.next_run_request(deadline=5)
        self.assertEqual("setup.run", got["method"])
        eng.state = "running"
        eng.pump(0.2)
        self.assertEqual("conflict", client.recv(5)["error"]["data"]["code"])

    @requirements('ONE-7a', why_not_scenario='Unit: a request is serviced inside a blocking operation and a blocking child wait (maximum interval SERVICE_INTERVAL).')
    def test_requests_are_serviced_while_an_operation_or_a_child_wait_blocks(self):
        import subprocess
        eng, client, module = self.pair()
        eng.state, eng.run_id = "running", "r1"
        for blocker in ("operation", "child"):
            client.send({"jsonrpc": "2.0", "id": "x" + blocker, "method": "setup.run", "params": {}})
            started = time.monotonic()
            with eng.servicing():
                if blocker == "operation":
                    end = time.monotonic() + 1.0
                    while time.monotonic() < end:
                        time.sleep(0.02)
                else:
                    subprocess.Popen(["sleep", "1"]).wait()
            reply = client.until(lambda m: m.get("id") == "x" + blocker, 2)
            self.assertEqual("busy", reply["error"]["data"]["code"], reply)
            self.assertLess(eng.serviced[-1] - started, 0.8, "serviced only after the blocking wait ended")

    @requirements('ONE-7a', why_not_scenario='Unit: the pump dispatches (not only buffers) while a full writer queue makes a push wait.')
    def test_a_full_writer_queue_still_dispatches_within_the_servicing_interval(self):
        eng, client, module = self.pair(stall_seconds=0.8)
        eng.state, eng.run_id = "running", "r1"
        client.send({"jsonrpc": "2.0", "id": "q1", "method": "setup.run", "params": {}})
        started = time.monotonic()
        with self.assertRaises(module.TerminalLost):  # nobody reads fd 4: the push waits for room until the stall deadline
            for number in range(500):
                eng.notify("log.line", {"text": "x" * 4000 + str(number)})
        self.assertTrue(eng.serviced, "nothing was dispatched while the push waited")
        self.assertLess(eng.serviced[0] - started, 0.5 + 0.3)

    @requirements('ONE-7', why_not_scenario='Unit: a preview question is never open without its validator.')
    def test_a_preview_answer_in_the_window_before_the_validator_is_refused(self):
        eng, client, module = self.pair()
        eng.state, eng.run_id = "running", "r1"
        plan = {"digest": "aaaa"}
        qid = eng.next_qid(digest=lambda: plan["digest"])
        bad = {"jsonrpc": "2.0", "id": qid, "result": {"index": False}}
        original = eng.channel.push

        def push_then_tick(message):  # the timer tick lands right after the question is sent, before wait_answer
            original(message)
            if message.get("id") == qid:
                client.send(bad)
                client.send({"jsonrpc": "2.0", "id": qid, "result": {"index": 0}})
                eng.pump(0.2)
        eng.channel.push = push_then_tick
        check = lambda r: isinstance(r, dict) and type(r.get("index")) is int and 0 <= r["index"] < 4  # noqa: E731
        eng.send_request("ui.menu", {"items": []}, qid, check)
        result = eng.wait_answer(qid, check)
        self.assertIs(int, type(result["index"]), "an invalid answer was accepted")
        self.assertEqual("invalid", client.until(lambda m: m.get("method") == "ui.rejected", 5)["params"]["reason"])
        with self.assertRaises(ValueError):  # a preview question without a validator cannot be asked at all
            eng.ask("ui.menu", {}, None, digest=lambda: "aaaa")

    @requirements('ONE-9', why_not_scenario='Unit: end of input inside a protected scope never unwinds it; the stop comes after.')
    def test_terminal_loss_inside_a_protected_scope_waits_for_the_scope_then_stops(self):
        from setup_wizard import inproc
        from setup_wizard.terminal import Stop
        eng, client, module = self.pair()
        eng.state, eng.run_id = "running", "r1"
        inproc.scope_hook = eng.scope_event
        self.addCleanup(setattr, inproc, "scope_hook", None)
        order = []

        def stop_handler(signum, frame):
            raise Stop(130)
        previous = signal.signal(signal.SIGTERM, stop_handler)
        self.addCleanup(signal.signal, signal.SIGTERM, previous)

        def operation(args):
            os.close(client.out)  # the terminal is gone
            eng.notify("log.line", {"text": "a nested log line"})
            eng.pump(0)  # nothing here may unwind the transaction
            order.append("written")
            return 0
        with self.assertRaises(Stop):
            inproc.guarded(operation, [], scope=5.0)
        self.assertEqual(["written"], order)
        self.assertTrue(eng.channel.dead)
        self.assertEqual("completed", eng.scope_outcomes[-1]["outcome"])
        self.assertTrue(eng.scope_outcomes[-1]["cancelled"])

    @requirements('ONE-9', why_not_scenario='Unit: cleanup and the proof ignore a lost terminal (UI writes dropped), then the loss is reported.')
    def test_final_proof_and_cleanup_do_not_depend_on_the_live_protocol(self):
        eng, client, module = self.pair()
        eng.state, eng.run_id = "running", "r1"
        os.close(client.out)
        with eng.hold():
            eng.pump(0.1)  # end of input inside the hold: noted, never raised
            eng.notify("log.line", {"text": "dropped"})
            eng.pump(0.05)  # waits (the proof's child wait), no exception
        with self.assertRaises(module.TerminalLost):
            eng.pump(0.05)

    @requirements('ONE-9', why_not_scenario='Unit: protected-scope events and the outcome reach the terminal and the final reply.')
    def test_protected_scope_events_and_outcome_are_published(self):
        from setup_wizard import inproc
        eng, client, module = self.pair()
        eng.state, eng.run_id = "running", "r1"
        inproc.scope_hook = eng.scope_event
        self.addCleanup(setattr, inproc, "scope_hook", None)
        inproc.guarded(lambda args: 0, [], scope=5.0)
        events = []
        while True:
            try:
                message = client.recv(0.5)
            except TimeoutError:
                break
            if message and message.get("method") == "run.state" and "scope" in message["params"]:
                events.append((message["params"]["event"], message["params"]["protected"]))
        self.assertEqual([("enter", True), ("exit", False)], events)
        self.assertEqual("completed", eng.scope_outcomes[-1]["outcome"])

    @requirements('ONE-8', why_not_scenario='Unit: a cancellation between the hand-over request and its acknowledgement still ends with tty.done.')
    def test_a_cancellation_before_the_acknowledgement_still_sends_tty_done(self):
        from setup_wizard import engine
        from setup_wizard.terminal import Stop
        eng, client, _ = self.pair()
        eng.state, eng.run_id = "running", "r1"
        terminal = engine.JsonTerminal(eng)

        def cancelled(timeout=0):
            raise Stop(130)
        eng.pump = cancelled  # SIGTERM lands while the engine waits for the acknowledgement
        with self.assertRaises(Stop):
            with terminal.handover("attest"):
                self.fail("the prompt must not start")
        methods = []
        while True:
            try:
                methods.append(client.recv(0.3)["method"])
            except TimeoutError:
                break
        self.assertIn("tty.handover", methods)
        self.assertEqual("tty.done", [m for m in methods if m.startswith("tty.")][-1])
        self.assertNotEqual("handover", eng.state)

    @requirements('ONE-11', why_not_scenario='Unit: initialize has ONE deadline that includes the preload.')
    def test_a_preload_that_overruns_the_initialize_deadline_gets_no_ready_reply(self):
        eng, client, module = self.pair(preload=lambda check=None: (time.sleep(0.5), check()))
        client.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocol": 1, "release": "r"}})
        with self.assertRaises(module.TerminalLost):
            eng.serve_until_ready(deadline=0.2)
        self.assertEqual("starting", eng.state)
        with self.assertRaises(TimeoutError):
            client.until(lambda m: m.get("id") == 1 and "result" in m, 0.3)

    @requirements('ONE-11', why_not_scenario='Unit: a reply whose error is not an object never breaks the engine.')
    def test_a_reply_with_a_malformed_error_is_handled(self):
        eng, client, module = self.pair()
        eng.state, eng.run_id = "running", "r1"
        qid = eng.next_qid()
        eng.send_request("ui.pause", {}, qid)
        client.send({"jsonrpc": "2.0", "id": qid, "error": "nope"})
        with self.assertRaises(module.Declined):
            eng.wait_answer(qid, validate=lambda r: True)

    @requirements('ONE-14', why_not_scenario='Unit: the engine serves session.open / session.close through U2c Session; refusals carry their action.')
    def test_session_open_and_close_are_served_and_refusals_carry_code_and_action(self):
        from setup_wizard.session import Refusal
        calls = []

        class FakeSession:
            def open(self, project):
                calls.append(("open", project))
                if project.endswith("refused"):
                    raise Refusal("core_not_ready", "The core did not accept the session.", "Try again.")
                return {"version_case": "equal", "action": "", "release": "1.2.3", "installed": "1.2.3",
                        "socket": "/tmp/x.sock", "session_id": "abc", "token": "T"}

            def close(self):
                calls.append(("close",))
                return {"closed": True}
        eng, client, module = self.pair(session=FakeSession())
        eng.state = "ready"
        client.send({"jsonrpc": "2.0", "id": 1, "method": "session.open", "params": {"project": "/p/ok"}})
        client.send({"jsonrpc": "2.0", "id": 2, "method": "session.open", "params": {"project": "/p/refused"}})
        client.send({"jsonrpc": "2.0", "id": 3, "method": "session.open", "params": {"project": "rel", "gates": 1}})
        client.send({"jsonrpc": "2.0", "id": 4, "method": "session.close", "params": {}})
        eng.pump(0.3)
        got = {}
        while len(got) < 4:
            message = client.recv(2)
            if "id" in message:
                got[message["id"]] = message
        self.assertEqual({"version_case", "action", "release", "installed", "socket", "session_id", "token", "control_project"}, set(got[1]["result"]))
        self.assertEqual(("core_not_ready", "Try again."), (got[2]["error"]["data"]["code"], got[2]["error"]["data"]["action"]))
        self.assertEqual("invalid_params", got[3]["error"]["data"]["code"])
        self.assertEqual({"closed": True}, got[4]["result"])
        self.assertEqual([("open", "/p/ok"), ("open", "/p/refused"), ("close",)], calls)
        eng.state = "running"  # never during a run
        client.send({"jsonrpc": "2.0", "id": 5, "method": "session.open", "params": {"project": "/p/ok"}})
        eng.pump(0.2)
        self.assertEqual("busy", client.until(lambda m: m.get("id") == 5)["error"]["data"]["code"])

    @requirements('ONE-13a', why_not_scenario='Unit: update.run pauses the session before and verifies it after, whatever the run did.')
    def test_an_update_pauses_the_session_first_and_verifies_it_after_even_when_stopped(self):
        from setup_wizard import engine
        from setup_wizard.session import Refusal
        order = []

        class FakeSession:
            def begin_update(self):
                order.append("begin")

            def finish_update(self, project):
                order.append(("finish", project))
                raise Refusal("core_replace_manual", "The old core could not be replaced.", "Stop it yourself.")

        class StubWizard:
            def __init__(self, term, **options):
                self.t, self.project, self.note, self.failed_any, self.providers_chosen = term, options["start"], {}, False, {}

            def main(self):
                order.append("run")
                raise engine.Stop(130)

            def cleanup(self):
                order.append("cleanup")

            def changed_state(self):
                return "none"

            def plan_digest(self):
                return "d"
        eng, client, module = self.pair(session=FakeSession(), reviewed=KnownControlRecord())
        eng.state, eng.run_id = "running", "r1"
        with unittest.mock.patch.object(engine, "EngineWizard", StubWizard):
            result = eng.execute("update.run", {"project": "/p"})
        self.assertEqual(["begin", "run", "cleanup", ("finish", "/p")], order)
        self.assertEqual("stopped", result["status"])
        self.assertIn("The old core could not be replaced. Stop it yourself.", result["summary"])

    def _update_fakes(self, order, begin_error=None, main_error=None, init_error=None):
        class FakeSession:
            def begin_update(self):
                order.append("begin")
                if begin_error:
                    raise begin_error

            def finish_update(self, project):
                order.append(("finish", project))

        class StubWizard:
            def __init__(self, term, **options):
                if init_error:
                    raise init_error
                self.t, self.project, self.note, self.failed_any, self.providers_chosen = term, options["start"], {}, False, {}

            def main(self):
                order.append("run")
                raise main_error

            def cleanup(self):
                order.append("cleanup")

            def changed_state(self):
                return "none"

            def plan_digest(self):
                return "d"
        return FakeSession(), StubWizard

    @requirements('ONE-13a', why_not_scenario='Unit: the post-update verification runs on every exit, terminal loss and construction failure included.')
    def test_an_update_verifies_the_session_after_terminal_loss_and_construction_failure(self):
        from setup_wizard import engine
        for kind in ("lost", "construct"):
            order = []
            fake, stub = self._update_fakes(order, main_error=engine.TerminalLost("gone"),
                                            init_error=RuntimeError("boom") if kind == "construct" else None)
            eng, client, module = self.pair(session=fake, reviewed=KnownControlRecord())
            eng.state, eng.run_id = "running", "r1"
            expected = engine.TerminalLost if kind == "lost" else RuntimeError
            with unittest.mock.patch.object(engine, "EngineWizard", stub), self.assertRaises(expected):
                eng.execute("update.run", {"project": "/p"})
            want = ["begin", "run", "cleanup", ("finish", "/p")] if kind == "lost" else ["begin", ("finish", "/p")]
            self.assertEqual(want, order, kind)

    @requirements('ONE-13a', why_not_scenario='Unit: a failed pause aborts the update before the wizard starts.')
    def test_an_update_whose_session_cannot_be_paused_does_not_start(self):
        from setup_wizard import engine
        order = []
        fake, stub = self._update_fakes(order, begin_error=OSError("no"), main_error=engine.Stop(0))
        eng, client, module = self.pair(session=fake, reviewed=KnownControlRecord())
        eng.state, eng.run_id = "running", "r1"
        with unittest.mock.patch.object(engine, "EngineWizard", stub):
            result = eng.execute("update.run", {"project": "/p"})
        self.assertEqual(["begin"], order)
        self.assertEqual("failed", result["status"])
        self.assertEqual("none", result["changed"])
        self.assertTrue(result["summary"])

    @requirements('ONE-15', why_not_scenario='Unit: control_project comes from the Python-side reviewed check, never from the client.')
    def test_session_open_reports_an_authoritative_control_project_flag(self):
        from setup_wizard.session import Refusal
        from setup_wizard.terminal_actions import ReviewedStatus

        class FakeSession:
            def open(self, project):
                if project.endswith("refused"):
                    raise Refusal("core_not_ready", "No.", "Try again.")
                return {"version_case": "older", "action": "Update.", "release": "2", "installed": "1"}

        class Adapter:
            def __init__(self, control):
                self.control = control

            def inspect(self):
                if self.control is None:
                    raise OSError("unreadable")
                return ReviewedStatus(self.control, "build", True, {})
        # F4-ONE (decision 607): no adapter (no trusted control-project record) and an unreadable one are unknown: null, not false.
        cases = [(Adapter("/p/control"), "/p/control", True, False), (Adapter("/p/control"), "/p/other", False, False),
                 (None, "/p/control", None, None), (Adapter(None), "/p/control", None, None)]
        for adapter, project, expected, expected_refused in cases:
            eng, client, _ = self.pair(session=FakeSession(), reviewed=adapter)
            eng.state = "ready"
            client.send({"jsonrpc": "2.0", "id": 1, "method": "session.open", "params": {"project": project}})
            client.send({"jsonrpc": "2.0", "id": 2, "method": "session.open", "params": {"project": project + "refused"}})
            client.send({"jsonrpc": "2.0", "id": 3, "method": "session.open", "params": {"project": project, "control_project": True}})
            eng.pump(0.3)
            got = {}
            while len(got) < 3:
                message = client.recv(2)
                if "id" in message:
                    got[message["id"]] = message
            with self.subTest(project=project, adapter=adapter is not None):
                self.assertIs(expected, got[1]["result"]["control_project"])  # also for an older install
                self.assertIs(expected_refused, got[2]["error"]["data"]["control_project"])  # a refusal carries it too (another path here)
                self.assertEqual("invalid_params", got[3]["error"]["data"]["code"])  # never a client-supplied value

    @requirements('ONE-15', why_not_scenario='Unit (F4-ONE, decision 825): the engine itself refuses update.run for the control '
                  'project and when its own control-project read fails, whatever the terminal decided.')
    def test_update_run_is_refused_by_the_engine_for_the_control_project_and_an_unreadable_control_read(self):
        from setup_wizard import engine
        from setup_wizard.terminal_actions import ReviewedStatus

        class Adapter:
            def __init__(self, control):
                self.control = control

            def inspect(self):
                if self.control is None:
                    raise OSError("unreadable")
                return ReviewedStatus(self.control, "build", True, {})

            def install(self, control, build):  # never reached here
                raise AssertionError("install")
        cases = [(Adapter("/p/control"), "/p/control", True), (Adapter(None), "/p/control", True),
                 (Adapter(""), "/p/control", True), (Adapter("/p/control"), "/p/other", False), (None, "/p/other", True)]  # 607: no record = unknown
        for adapter, project, refused in cases:
            order = []
            fake, stub = self._update_fakes(order, main_error=engine.Stop(0))
            eng, client, module = self.pair(session=fake, reviewed=adapter)
            eng.state, eng.run_id = "running", "r1"
            with self.subTest(project=project, adapter=None if adapter is None else adapter.control), \
                    unittest.mock.patch.object(engine, "EngineWizard", stub):
                result = eng.execute("update.run", {"project": project})
                if refused:
                    self.assertEqual([], order)  # no pause, no wizard, no verification: nothing started
                    self.assertEqual(("failed", "none"), (result["status"], result["changed"]))
                    self.assertTrue(any("control project" in line for line in result["summary"]), result["summary"])
                else:
                    self.assertEqual(["begin", "run", "cleanup", ("finish", project)], order)

    @requirements('ONE-15', why_not_scenario='Unit (F4-ONE, decisions 607, 834): without a trusted control-project record the '
                  'engine cannot tell the control project apart, so update.run is refused with the plain way to update instead.')
    def test_update_run_without_a_trusted_control_record_is_refused_with_the_setup_update_command(self):
        from setup_wizard import engine
        order = []
        fake, stub = self._update_fakes(order, main_error=engine.Stop(0))
        eng, client, module = self.pair(session=fake)  # no reviewed adapter: a normal download, as every real engine is today
        eng.state, eng.run_id = "running", "r1"
        with unittest.mock.patch.object(engine, "EngineWizard", stub):
            result = eng.execute("update.run", {"project": "/p/my project"})
        self.assertEqual([], order)  # refused before the pause, the wizard or any change
        self.assertEqual(("failed", "none"), (result["status"], result["changed"]))
        text = " ".join(result["summary"])
        self.assertIn("control project", text)
        self.assertIn("./setup.sh --update /p/my\\ project ", text)  # the exact command, quoted for the shell (SUW-3)
        self.assertIn("reviewed install", text)

    @requirements('ONE-15', why_not_scenario='Unit (decision 843 LOW): a refused setup.run on the control project must not advise '
                  '"try again when none is running"; only the busy refusals (a running child) keep that advice.')
    def test_the_control_project_refusal_does_not_say_to_try_again_when_none_is_running(self):
        from setup_wizard import flow

        self.assertNotIn("try again", flow.refused_update_hint("control_project"))
        self.assertIn("nothing was changed", flow.refused_update_hint("control_project"))
        self.assertIn("try again when none is running", flow.refused_update_hint("update_busy"))

    @requirements('ONE-15', why_not_scenario='Unit (F4-ONE finding 4): setup.run on an installed project offers Update in its own '
                  'menu; the engine wizard meets the same control-project refusal there, before the preview or any install.')
    def test_setup_run_on_an_installed_project_meets_the_same_control_refusal_before_the_installer(self):
        from types import SimpleNamespace

        from setup_wizard import engine, flow
        from setup_wizard.terminal_actions import ReviewedStatus

        class Adapter:
            def __init__(self, control):
                self.control = control

            def inspect(self):
                return ReviewedStatus(self.control, "build", True, {})
        for reviewed, folder, refused in ((None, "/p/a", True), (Adapter("/p/a"), "/p/a", True), (Adapter("/p/a"), "/p/b", False)):
            eng, client, module = self.pair(reviewed=reviewed)
            wizard = engine.EngineWizard.__new__(engine.EngineWizard)
            wizard.t = SimpleNamespace(engine=eng)
            with self.subTest(reviewed=reviewed is not None, folder=folder), unittest.mock.patch.object(
                    flow.Wizard, "update_refusal", return_value=None) as checked:
                got = wizard.update_refusal(folder)
                if refused:
                    self.assertIsNotNone(got)
                    code, sentence = got
                    self.assertIn("control project", sentence)
                    self.assertFalse(sentence.endswith("."), sentence)  # flow adds its own full stop
                    checked.assert_not_called()  # decided first: nothing of the update pre-check runs
                else:
                    self.assertIsNone(got)
                    checked.assert_called_once_with(folder)


if __name__ == "__main__":
    unittest.main()
