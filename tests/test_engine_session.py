"""ONE-EXE U2: the setup engine (`setup.sh --engine`) and its duplex protocol on fds 3 and 4.

Real entry point: `bash setup.sh --engine` through the test's stand-in python3, fds 3/4 real pipes, a pty on fds 0-2.
Focused unit tests drive the Engine class over in-process pipes (no process)."""
import json
import os
import signal
import sys
import time
import unittest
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

    skipped = ("setUp", "make_project", "apply_count", "ops_lines", "scratch_entries", "assert_no_working_files_left",
               "_reap", "_kill_and_wait", "finish")

    for _name in skipped:
        locals()[_name] = base.WizardTerminalTests.__dict__[_name]
    del _name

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
    @requirements('ONE-9c', why_not_scenario='The same engine process runs set-up, a cancelled update and a cancelled set-up, one after another.')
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
        # An update, cancelled by SIGTERM at its first step: stopped, the same engine process, still serving.
        for run_id, method in ((11, "update.run"), (12, "setup.run")):
            client.send({"jsonrpc": "2.0", "id": run_id, "method": method, "params": {"project": str(project)}})
            client.until(lambda m: m.get("method", "").startswith("ui."))
            os.kill(self.pid, signal.SIGTERM)
            reply, _ = self.converse(client, run_id, Answerer(project, checks, hook=lambda m: "skip"))
            self.assertEqual("stopped", reply["result"]["status"], reply)
        client.send({"jsonrpc": "2.0", "id": 13, "method": "initialize", "params": {}})
        self.assertEqual(-32600, client.until(lambda m: m.get("id") == 13)["error"]["code"])  # same process, own state machine
        self.assertEqual(pid, self.pid_of_engine())
        client.send({"jsonrpc": "2.0", "id": 14, "method": "shutdown"})
        self.assertEqual(0, self.finish(timeout=20))
        self.assert_no_working_files_left()

    def plain_tty(self) -> str:
        self.drain_tty()
        return self.transcript[-800:]

    def pid_of_engine(self) -> int:
        return self.pid  # the bash process execs the engine: one pid for the whole window session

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


class EngineUnitTests(unittest.TestCase):
    """The Engine over in-process pipes: bounds, deadlines, question ids, hand-over; no process."""

    def pair(self, **options):
        from setup_wizard import engine
        req_r, req_w = os.pipe()
        rep_r, rep_w = os.pipe()
        for fd in (req_r, req_w, rep_r, rep_w):
            self.addCleanup(lambda fd=fd: os.close(fd) if _open(fd) else None)
        options.setdefault("preload", lambda: None)  # the real preload loads this clone's code into a process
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


if __name__ == "__main__":
    unittest.main()
