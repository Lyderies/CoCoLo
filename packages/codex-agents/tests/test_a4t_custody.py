"""Audit A4-T custody part (A4T-2, A4T-3): runner process custody by identity and descent, unknown is never empty,
and custody survives a runner crash.

Every fixture is a real disposable process. Each test reaps what it made by pid, and only after a fresh kernel record
shows the pid is still that process (start time from process_tree.process_record); the test's own Popen children are
reaped through their Popen. Nothing is ever signalled by pattern.
"""
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

import tests.support  # noqa: F401  (registers the FAKE_* environment seam)
from test_framework import requirements
from tests import test_s32_runner as runner_fixtures
from tests.support import ORCHESTRATION_ROOT, owner_state_environment

FIX = Path(__file__).parent / 'fixtures' / 's32'

# The leader forks a child that starts its own session (setsid) and ignores SIGTERM; once the child says it has done
# both (a byte on a pipe), the leader prints that child's pid, then waits for a line on stdin and exits.
SETSID_FIXTURE = (
    "import os, signal, sys, time\n"
    "r, w = os.pipe()\n"
    "pid = os.fork()\n"
    "if pid == 0:\n"
    "    os.setsid()\n"
    "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    "    os.write(w, b'x')\n"
    "    time.sleep(60)\n"
    "    os._exit(0)\n"
    "os.read(r, 1)\n"
    "sys.stdout.write('%d\\n' % pid)\n"
    "sys.stdout.flush()\n"
    "sys.stdin.readline()\n"
    "os._exit(0)\n")
# The leader starts a child in its own process group (which ignores SIGTERM), prints its pid and exits at once.
HOLDER_FIXTURE = (
    "import subprocess, sys\n"
    "c = subprocess.Popen([sys.executable, '-I', '-c', 'import signal, time; signal.signal(signal.SIGTERM, "
    "signal.SIG_IGN); time.sleep(60)'], stdout=subprocess.DEVNULL)\n"
    "sys.stdout.write('%d\\n' % c.pid)\n"
    "sys.stdout.flush()\n")
# An unrelated process that records every TERM, INT or HUP it receives and keeps running.
SENTINEL_FIXTURE = (
    "import signal, sys, time\n"
    "def hit(n, f):\n"
    "    open(sys.argv[1], 'a').write('%d\\n' % n)\n"
    "for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):\n"
    "    signal.signal(s, hit)\n"
    "print('ready', flush=True)\n"
    "end = time.time() + 60\n"
    "while time.time() < end:\n"
    "    time.sleep(0.1)\n")
RUNNER_CODE = (
    "import io, sys; sys.path[:0] = sys.argv[1:3]; import tests.support; sys.path.insert(0, sys.argv[3]); "
    "from pathlib import Path; from codex_agents.runner import Runner, load_policy; pol = load_policy(); "
    "pol.update(command=[sys.executable, '-I', '-B', sys.argv[5]], children_check=None, owner_quiet_s=0, "
    "close_wait_s=0.2, min_session_responses=1, min_session_seconds=0); "
    # Native fake-client crash fixture; real owner-store authorization is in test_g4f6_owner.
    "runner = Runner(Path(sys.argv[4]), pol, out=io.StringIO()); runner._require_contained_owner = lambda: None; "
    "sys.exit(runner.run(first_message='Continue the toy task.'))")


def birth(pid):
    """The kernel start time of a live (not exited) pid, else None."""
    from codex_agents import process_tree
    rec = process_tree.process_record(pid)
    return rec[2] if rec is not None and not rec[3] else None


def same_alive(pid, born):
    return born is not None and birth(pid) == born


def gone_within(pid, born, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not same_alive(pid, born):
            return True
        time.sleep(0.02)
    return not same_alive(pid, born)


def read_line(stream, seconds=10.0):
    ready, _, _ = select.select([stream], [], [], seconds)
    if not ready:
        raise AssertionError('the fixture printed nothing')
    return stream.readline()


class Base(unittest.TestCase):
    __why_not_scenario__ = 'Process custody boundaries with real disposable children, reaped by verified identity.'
    setUp_runner = runner_fixtures.RunnerTests.setUp
    runner = runner_fixtures.RunnerTests.runner

    def setUp(self):
        self.setUp_runner()
        from codex_agents import runner_proc
        self.rp = runner_proc
        self.addCleanup(self.forget_restored)

    def forget_restored(self):
        restore = getattr(self.rp, 'restore', None)
        if restore is not None:
            restore(None)

    def reap(self, pid, born):
        """SIGKILL a fixture by pid only while a fresh record shows it is still the process born at `born`."""
        if same_alive(pid, born):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            gone_within(pid, born)

    def own(self, popen):
        """Reap one of this test's own Popen children (its pid cannot be reused while unreaped)."""
        def done():
            if popen.poll() is None:
                popen.kill()
            popen.wait(5)
        self.addCleanup(done)
        return popen

    def group(self, script, **kw):
        g = self.rp.ProcGroup([sys.executable, '-I', '-c', script], **kw)
        self.addCleanup(self.release, g)
        return g

    def release(self, g):
        """Fixture cleanup for a group: end it if it can be proven empty, otherwise drop it from the module's
        registries (its processes are reaped by identity in the test's own cleanup)."""
        with mock.patch.object(self.rp, 'KILL_BOUND_S', 0.3):
            if not g.end(((signal.SIGKILL, 0.5),)):
                disown = getattr(self.rp, '_disown', None)
                if disown is not None:
                    disown(g)
                self.rp._unfinished.pop(g.pid, None)
        try:
            os.waitpid(g.pid, os.WNOHANG)
        except ChildProcessError:
            pass

    def fake_runner(self, **over):
        r = self.runner()
        r.policy.update(command=[sys.executable, '-I', '-B', str(FIX / 'fake_agent.py')], exit_linger_s=0.3,
                        close_wait_s=0.2, close_signal_wait_s=0.3, failed_start_backoff_s=0.01, crash_backoff_s=[0],
                        start_timeout_s=30, cleanup_replace_wait_s=2, cleanup_retry_s=0.05, **over)
        return r

    def keep_signals(self):
        for sig in (signal.SIGTERM, signal.SIGINT):
            self.addCleanup(signal.signal, sig, signal.getsignal(sig))

    def guarded(self, r, seen):
        """begin_session replaced by a probe: a call is recorded and the run stops (bounded on any code)."""
        def begin(*args):
            seen.append(args)
            r.request_stop('fixture')
            return False
        return mock.patch.object(r, 'begin_session', side_effect=begin)

    def starts(self, log):
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines() if '"start": true' in line]


class Identity(Base):
    @requirements('A4T-2')
    def test_launch_records_pid_start_time_parent_and_session(self):
        g = self.group(SETSID_FIXTURE)
        escapee = int(read_line(g._p.stdout))
        escapee_birth = birth(escapee)
        self.addCleanup(self.reap, escapee, escapee_birth)
        rec = g.record()
        self.assertEqual({'pid': g.pid, 'birth': birth(g.pid)}, rec['leader'])
        self.assertEqual(g.pid, rec['sid'])
        self.assertEqual(g.pid, rec['pgid'])
        self.assertEqual(os.getpid(), rec['parent']['pid'])
        self.assertEqual(birth(os.getpid()), rec['parent']['birth'])


class SetsidDescendant(Base):
    @requirements('A4T-2', 'A4T-3')
    def test_a_setsid_descendant_of_a_live_leader_is_stopped_before_end_reports_empty(self):
        g = self.group(SETSID_FIXTURE)
        escapee = int(read_line(g._p.stdout))
        escapee_birth = birth(escapee)
        self.addCleanup(self.reap, escapee, escapee_birth)
        self.assertNotEqual(g.pid, os.getsid(escapee), 'fixture: the descendant did not leave the session')
        ended = g.end(((signal.SIGTERM, 1), (signal.SIGKILL, 1)))
        self.assertTrue(gone_within(escapee, escapee_birth), 'end() left a setsid descendant running')
        self.assertTrue(ended)

    @requirements('A4T-2')
    def test_a_setsid_descendant_is_found_by_descent_and_stopped_after_its_leader_exits(self):
        g = self.group(SETSID_FIXTURE)
        escapee = int(read_line(g._p.stdout))
        escapee_birth = birth(escapee)
        self.addCleanup(self.reap, escapee, escapee_birth)
        end = time.monotonic() + 10
        while time.monotonic() < end and escapee not in [d['pid'] for d in g.record()['descendants']]:
            time.sleep(0.05)
        self.assertIn({'pid': escapee, 'birth': escapee_birth}, g.record()['descendants'])
        g.write('go\n')
        end = time.monotonic() + 10
        while time.monotonic() < end and not g.exited():
            time.sleep(0.02)
        self.assertTrue(g.exited())
        self.assertTrue(same_alive(escapee, escapee_birth), 'fixture: the descendant ended with its leader')
        self.assertEqual('live', g.custody().state)
        self.assertTrue(g.end(((None, 0.2), (signal.SIGTERM, 0.5), (signal.SIGKILL, 1))))
        self.assertTrue(gone_within(escapee, escapee_birth), 'the orphaned setsid descendant was not stopped')


class UnknownIsNotEmpty(Base):
    def exited_group(self, script="pass"):
        g = self.group(script, stdin=False)
        end = time.monotonic() + 10
        while time.monotonic() < end and not g.exited():
            time.sleep(0.02)
        self.assertTrue(g.exited())
        return g

    @requirements('A4T-3')
    def test_an_externally_reaped_leader_is_unknown_and_never_reported_ended(self):
        g = self.group(HOLDER_FIXTURE, stdin=False)
        holder = int(read_line(g._p.stdout))
        holder_birth = birth(holder)
        self.addCleanup(self.reap, holder, holder_birth)
        os.waitpid(g.pid, 0)        # something else collects the leader
        with mock.patch.object(self.rp, 'KILL_BOUND_S', 0.3):
            self.assertFalse(g.end(((signal.SIGTERM, 0.3), (signal.SIGKILL, 0.3))))
        c = g.custody()
        self.assertEqual('unknown', c.state)
        self.assertIn('collected by something else', c.reason)
        self.assertIn(g.pid, self.rp.unfinished())

    @requirements('A4T-3')
    def test_permission_error_at_the_enumeration_seam_is_unknown(self):
        g = self.exited_group()
        real_killpg = os.killpg

        def killpg(pgid, sig):
            if sig == 0:
                raise PermissionError(1, 'Operation not permitted')
            return real_killpg(pgid, sig)

        def denied(pgid):
            raise PermissionError(1, 'Operation not permitted')

        with mock.patch.object(self.rp, '_darwin_group', denied), mock.patch.object(self.rp, '_linux_group', denied), \
                mock.patch.object(self.rp.os, 'killpg', killpg), mock.patch.object(self.rp, 'KILL_BOUND_S', 0.3):
            self.assertFalse(g.end(((None, 0.2), (signal.SIGKILL, 0.2))))
            c = g.custody()
        self.assertEqual('unknown', c.state)
        self.assertIn('could not be listed', c.reason)
        self.assertTrue(g.end(((signal.SIGKILL, 1),)), 'once the group can be listed its emptiness is proven')

    @requirements('A4T-3')
    def test_an_unreadable_process_list_is_unknown(self):
        from codex_agents import process_tree
        g = self.exited_group()
        with mock.patch.object(process_tree, 'process_table', lambda *a, **k: None), \
                mock.patch.object(self.rp, 'KILL_BOUND_S', 0.3):
            self.assertFalse(g.end(((None, 0.2), (signal.SIGKILL, 0.2))))
            c = g.custody()
        self.assertEqual('unknown', c.state)
        self.assertIn('process list could not be read', c.reason)
        self.assertTrue(g.end(((signal.SIGKILL, 1),)))

    @requirements('A4T-3')
    def test_an_unknown_group_blocks_the_next_session_with_a_plain_reason(self):
        g = self.group(HOLDER_FIXTURE, stdin=False)
        holder = int(read_line(g._p.stdout))
        holder_birth = birth(holder)
        self.addCleanup(self.reap, holder, holder_birth)
        os.waitpid(g.pid, 0)
        with mock.patch.object(self.rp, 'KILL_BOUND_S', 0.3):
            g.end(((signal.SIGKILL, 0.3),))
        log = self.project / 'fake.jsonl'
        r = self.fake_runner()
        r.core.dir.mkdir(parents=True, exist_ok=True)
        with mock.patch.dict(os.environ, FAKE_LOG=str(log)), mock.patch.object(self.rp, 'KILL_BOUND_S', 0.3):
            self.assertFalse(r.begin_session('claude', 'claude-sonnet-5-5', 'medium', 'Start'))
        self.assertEqual([], self.starts(log), 'a session started while custody was unknown')
        self.assertEqual('cleanup_failed', r._stop)
        self.assertIn('collected by something else', r.display.out.getvalue())


class RunnerCrash(Base):
    def spawn_runner(self, log, **env):
        source = Path(__file__).resolve().parent.parent
        scripts = Path(__file__).resolve().parents[3] / 'scripts'
        proc = subprocess.Popen(
            [sys.executable, '-I', '-B', '-c', RUNNER_CODE, str(source), str(scripts), str(ORCHESTRATION_ROOT),
             str(self.project), str(FIX / 'fake_agent.py')],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            env={**os.environ, **owner_state_environment(self), 'FAKE_LOG': str(log), **env})
        return self.own(proc)

    def logged(self, log, key):
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines() if '"%s"' % key in line]

    @requirements('A4T-2')
    def test_a_restarted_runner_stops_a_crashed_runners_live_child_before_any_session(self):
        self.keep_signals()
        log = self.project / 'fake.jsonl'
        custody = self.project / '.orch' / 'custody.json'
        runner = self.spawn_runner(log, FAKE_HOLDER='1')
        end = time.monotonic() + 30
        while time.monotonic() < end and not (self.logged(log, 'user') and self.logged(log, 'child')):
            self.assertIsNone(runner.poll(), runner.stderr.read().decode() if runner.poll() is not None else '')
            time.sleep(0.05)
        leader = self.logged(log, 'start')[0]['pid']
        holder = self.logged(log, 'child')[0]['child']
        leader_birth, holder_birth = birth(leader), birth(holder)
        self.addCleanup(self.reap, leader, leader_birth)
        self.addCleanup(self.reap, holder, holder_birth)
        self.assertTrue(holder_birth, 'fixture: the holder is not running')
        recorded = json.loads(custody.read_text())          # written at launch, before the first message
        entry = [g for g in recorded['groups'] if g['leader']['pid'] == leader]
        self.assertEqual(1, len(entry))
        self.assertEqual(leader_birth, entry[0]['leader']['birth'])
        self.assertEqual(leader, entry[0]['sid'])
        self.assertEqual(runner.pid, entry[0]['parent']['pid'])
        runner.kill()               # the runner crashes; its child is not ended
        runner.wait(5)
        self.assertTrue(same_alive(holder, holder_birth), 'fixture: the crashed session left nothing running')

        seen = []
        r = self.fake_runner()

        def begin(*args):
            seen.append(same_alive(holder, holder_birth) or same_alive(leader, leader_birth))
            r.request_stop('fixture')
            return False

        with mock.patch.dict(os.environ, FAKE_LOG=str(log)), mock.patch.object(r, 'begin_session', side_effect=begin):
            r.run(first_message='Continue the toy task.')
        self.assertEqual([False], seen, 'a new session started while the crashed session still had a live process')
        self.assertFalse(same_alive(holder, holder_birth))

    @requirements('A4T-2', 'A4T-3')
    def test_a_mismatched_recorded_identity_blocks_every_session_and_is_never_signalled(self):
        self.keep_signals()
        hits = self.project / 'sentinel-hits'
        sentinel = self.own(subprocess.Popen([sys.executable, '-I', '-c', SENTINEL_FIXTURE, str(hits)],
                                             stdout=subprocess.PIPE, start_new_session=True))
        self.assertEqual('ready\n', read_line(sentinel.stdout).decode())
        boot = getattr(self.rp, 'boot_id', lambda: None)()
        state = self.project / '.orch'
        state.mkdir(mode=0o700)
        (state / 'custody.json').write_text(json.dumps({'version': 1, 'boot': boot, 'groups': [
            {'leader': {'pid': sentinel.pid, 'birth': '1.000000'}, 'pgid': sentinel.pid, 'sid': sentinel.pid,
             'boot': boot, 'descendants': []}]}))
        log = self.project / 'fake.jsonl'
        r = self.fake_runner()
        seen = []
        with mock.patch.dict(os.environ, FAKE_LOG=str(log)), self.guarded(r, seen):
            self.assertNotEqual(0, r.run(first_message='x'))
        self.assertEqual([], seen, 'a session start was attempted beside a process that may be the earlier one')
        self.assertEqual('cleanup_failed', r._stop)
        out = r.display.out.getvalue()
        self.assertIn('pid %d' % sentinel.pid, out)
        self.assertIn('different process', out)
        self.assertIsNone(sentinel.poll())
        self.assertFalse(hits.exists(), 'the unrelated process received a signal')

    @requirements('A4T-3')
    def test_an_unreadable_custody_record_blocks_and_a_reboot_retires_old_records(self):
        self.keep_signals()
        state = self.project / '.orch'
        state.mkdir(mode=0o700)
        (state / 'custody.json').write_text('{not json')
        log = self.project / 'fake.jsonl'
        r = self.fake_runner()
        blocked = []
        with mock.patch.dict(os.environ, FAKE_LOG=str(log)), self.guarded(r, blocked):
            self.assertNotEqual(0, r.run(first_message='x'))
        self.assertEqual([], blocked)
        self.assertIn('custody.json', r.display.out.getvalue())
        # A record from an earlier boot names processes that the restart ended: it does not block.
        (state / 'custody.json').write_text(json.dumps({'version': 1, 'boot': 'earlier-boot', 'groups': [
            {'leader': {'pid': os.getpid(), 'birth': '1.000000'}, 'boot': 'earlier-boot', 'descendants': []}]}))
        seen = []
        r2 = self.fake_runner()
        with mock.patch.dict(os.environ, FAKE_LOG=str(log)), self.guarded(r2, seen):
            r2.run(first_message='x')
        self.assertEqual(1, len(seen))



class OwnerRelease(Base):
    """A4T-4: `orch_runner.py release-custody` releases recorded custody only with proof, never signals anything,
    and replaces deleting custody.json by hand."""

    def release_cmd(self):
        import contextlib
        import io
        from codex_agents import runner as runner_module
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = runner_module.main(['release-custody', '--project', str(self.project)])
        return rc, out.getvalue()

    def write_custody(self, groups):
        state = self.project / '.orch'
        state.mkdir(mode=0o700, exist_ok=True)
        boot = getattr(self.rp, 'boot_id', lambda: None)()
        path = state / 'custody.json'
        path.write_text(json.dumps({'version': 1, 'boot': boot, 'groups': [dict(g, boot=boot) for g in groups]}))
        return path

    def sentinel(self, name='sentinel-hits'):
        hits = self.project / name
        proc = self.own(subprocess.Popen([sys.executable, '-I', '-c', SENTINEL_FIXTURE, str(hits)],
                                         stdout=subprocess.PIPE, start_new_session=True))
        self.assertEqual('ready\n', read_line(proc.stdout).decode())
        return proc, hits

    def exited_identity(self):
        """{pid, birth} of a process that ran and was reaped (its pid is absent now)."""
        from codex_agents import process_tree
        proc = subprocess.Popen([sys.executable, '-I', '-c', 'pass'], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, start_new_session=True)
        rec = process_tree.process_record(proc.pid)      # unreaped (maybe a zombie): still this process's record
        proc.wait(10)
        self.assertIsNotNone(rec, 'fixture: no record of the short process')
        return {'pid': proc.pid, 'birth': rec[2]}

    def released_events(self):
        events = self.project / '.orch' / 'events.jsonl'
        if not events.exists():
            return []
        return [e for e in map(json.loads, events.read_text().splitlines()) if e.get('kind') == 'custody_released']

    @requirements('A4T-4')
    def test_release_refuses_while_a_recorded_process_may_live_and_changes_nothing(self):
        sentinel, hits = self.sentinel()
        path = self.write_custody([{'leader': {'pid': sentinel.pid, 'birth': birth(sentinel.pid)},
                                    'pgid': sentinel.pid, 'sid': sentinel.pid, 'descendants': []}])
        before = path.read_bytes()
        rc, out = self.release_cmd()
        self.assertNotEqual(0, rc)
        self.assertIn('pid %d' % sentinel.pid, out)
        self.assertIn('still running', out)
        self.assertEqual(before, path.read_bytes(), 'a refused release changed the record')
        self.assertEqual([], self.released_events())
        path.write_text('{not json')
        rc, out = self.release_cmd()
        self.assertNotEqual(0, rc)
        self.assertIn('could not be read', out)
        self.assertEqual(b'{not json', path.read_bytes())
        self.assertIsNone(sentinel.poll())
        self.assertFalse(hits.exists(), 'release-custody signalled a process')

    @requirements('A4T-4')
    def test_release_refuses_while_an_absent_leaders_process_group_still_has_a_process(self):
        from codex_agents import process_tree
        leader = self.own(subprocess.Popen([sys.executable, '-I', '-c', HOLDER_FIXTURE], stdin=subprocess.DEVNULL,
                                           stdout=subprocess.PIPE, start_new_session=True))
        holder = int(read_line(leader.stdout))
        holder_birth = birth(holder)
        self.addCleanup(self.reap, holder, holder_birth)
        rec = process_tree.process_record(leader.pid)
        leader.wait(10)
        self.assertTrue(same_alive(holder, holder_birth), 'fixture: the group member is not running')
        path = self.write_custody([{'leader': {'pid': leader.pid, 'birth': rec[2]}, 'pgid': leader.pid,
                                    'sid': leader.pid, 'descendants': []}])
        before = path.read_bytes()
        rc, out = self.release_cmd()
        self.assertNotEqual(0, rc)
        self.assertIn('pid %d' % leader.pid, out)
        self.assertIn('process group', out)
        self.assertEqual(before, path.read_bytes())
        self.assertTrue(same_alive(holder, holder_birth), 'release-custody signalled a process')

    @requirements('A4T-4')
    def test_release_refuses_while_a_runner_holds_the_project(self):
        import fcntl
        path = self.write_custody([{'leader': self.exited_identity(), 'descendants': []}])
        before = path.read_bytes()
        fd = os.open(self.project / '.orch' / 'runner.lock', os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rc, out = self.release_cmd()
        self.assertNotEqual(0, rc)
        self.assertIn('runner is running', out)
        self.assertEqual(before, path.read_bytes())

    @requirements('A4T-4', 'A4T-2')
    def test_release_with_proof_records_what_it_released_and_lets_the_runner_start(self):
        self.keep_signals()
        sentinel, hits = self.sentinel()
        gone = self.exited_identity()
        reused = {'pid': sentinel.pid, 'birth': '1.000000'}     # that pid now has a different start time
        self.write_custody([
            {'leader': gone, 'pgid': gone['pid'], 'sid': gone['pid'], 'descendants': [reused]},
            {'leader': reused, 'pgid': reused['pid'], 'sid': reused['pid'], 'descendants': [],
             'lost': 'its first process was collected by something else'}])
        rc, out = self.release_cmd()
        self.assertEqual(0, rc, out)
        self.assertEqual([], json.loads((self.project / '.orch' / 'custody.json').read_text())['groups'])
        events = self.released_events()
        self.assertEqual(1, len(events))
        released = {(p['pid'], p['proof']) for p in events[0]['released']}
        self.assertIn((gone['pid'], 'absent'), released)
        self.assertIn((sentinel.pid, 'different'), released)
        self.assertEqual('owner', events[0]['by'])
        self.assertIn('released', out.lower())
        seen = []
        r = self.fake_runner()
        with mock.patch.dict(os.environ, FAKE_LOG=str(self.project / 'fake.jsonl')), self.guarded(r, seen):
            r.run(first_message='x')
        self.assertEqual(1, len(seen), 'the runner still blocked after the release')
        self.assertIsNone(sentinel.poll())
        self.assertFalse(hits.exists(), 'release-custody or the runner signalled an unrelated process')


# A group that waits for a line on stdin (it ends when the test closes its stdin or ends its group).
WAITING_FIXTURE = "import sys\nsys.stdin.readline()\n"


class TruncatedCustody(Base):
    """A4T-5: a custody record cut at CUSTODY_GROUPS_MAX never drops custody silently. The record says it was cut,
    custody counts as unknown (no new session starts) and release-custody refuses while the record is cut. The limit
    is patched small; the groups are real processes the test ends (each leader is this process's own child)."""

    def journal(self):
        snaps = []
        writer = snaps.append
        self.rp.set_journal(writer)
        self.addCleanup(self.rp.clear_journal, writer)
        return snaps

    @requirements('A4T-5')
    def test_a_snapshot_past_the_group_limit_says_so_and_custody_is_unknown(self):
        snaps = self.journal()
        with mock.patch.object(self.rp, 'CUSTODY_GROUPS_MAX', 2):
            groups = [self.group(WAITING_FIXTURE) for _ in range(3)]
            self.assertEqual(2, len(snaps[-1]['groups']))
            self.assertEqual({'limit': 2, 'groups': 3}, snaps[-1].get('truncated'), 'the cut record does not say so')
            left = self.rp.outstanding()
            self.assertEqual([self.rp.UNKNOWN], [c.state for _, c in left], left)
            self.assertIn('records at most 2', left[0][1].reason)
            # A session cannot start while custody is unknown, and the reason is shown in plain words.
            log = self.project / 'fake.jsonl'
            r = self.fake_runner()
            r.core.dir.mkdir(parents=True, exist_ok=True)
            with mock.patch.dict(os.environ, FAKE_LOG=str(log)), mock.patch.object(self.rp, 'KILL_BOUND_S', 0.3):
                self.assertFalse(r.begin_session('claude', 'claude-sonnet-5-5', 'medium', 'Start'))
            self.assertEqual([], self.starts(log), 'a session started while the custody record was cut')
            self.assertEqual('cleanup_failed', r._stop)
            self.assertIn('records at most 2', r.display.out.getvalue())
            # Back within the limit the record is whole again and nothing is unknown.
            groups[-1].close_stdin()
            self.assertTrue(groups[-1].end(((None, 5),)))
            self.assertNotIn('truncated', snaps[-1])
            self.assertEqual(sorted(g.pid for g in groups[:2]), sorted(e['pgid'] for e in snaps[-1]['groups']))
            self.assertEqual([], self.rp.outstanding())

    @requirements('A4T-5', 'A4T-2', 'A4T-4')
    def test_a_restored_cut_record_blocks_every_session_and_release_custody_refuses(self):
        self.keep_signals()
        state = self.project / '.orch'
        state.mkdir(mode=0o700)
        boot = self.rp.boot_id()
        gone = OwnerRelease.exited_identity(self)       # proven gone: on its own it would not block
        whole = {'version': 1, 'boot': boot, 'groups': [
            {'leader': gone, 'pgid': gone['pid'], 'sid': gone['pid'], 'descendants': [], 'boot': boot}]}
        path = state / 'custody.json'
        path.write_text(json.dumps(dict(whole, truncated={'limit': 256, 'groups': 300})))
        before = path.read_bytes()
        rc, out = OwnerRelease.release_cmd(self)
        self.assertNotEqual(0, rc, out)
        self.assertIn('cut at 256', out)
        self.assertEqual(before, path.read_bytes(), 'a refused release changed the record')
        self.assertEqual([], OwnerRelease.released_events(self))
        log = self.project / 'fake.jsonl'
        blocked = []
        r = self.fake_runner()
        with mock.patch.dict(os.environ, FAKE_LOG=str(log)), self.guarded(r, blocked):
            self.assertNotEqual(0, r.run(first_message='x'))
        self.assertEqual([], blocked, 'a session started from a cut custody record')
        self.assertIn('cut at 256', r.display.out.getvalue())
        # The restarted runner's own record keeps saying so, and release-custody still refuses it.
        kept = json.loads(path.read_text())
        self.assertTrue(any('cut at 256' in str(g.get('unverified')) for g in kept['groups']), kept)
        rc, out = OwnerRelease.release_cmd(self)
        self.assertNotEqual(0, rc, out)
        self.assertIn('cut at 256', out)
        # Control: the same record without the cut marker does not block.
        path.write_text(json.dumps(whole))
        seen = []
        r2 = self.fake_runner()
        with mock.patch.dict(os.environ, FAKE_LOG=str(log)), self.guarded(r2, seen):
            r2.run(first_message='x')
        self.assertEqual(1, len(seen), 'the whole record still blocked')


# The leader starts two children in its own process group (each ignores SIGTERM), prints their pids, then waits for a
# line on stdin.
TWO_CHILDREN_FIXTURE = (
    "import subprocess, sys\n"
    "code = 'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'\n"
    "kids = [subprocess.Popen([sys.executable, '-I', '-c', code], stdout=subprocess.DEVNULL) for _ in range(2)]\n"
    "sys.stdout.write(' '.join(str(k.pid) for k in kids) + '\\n')\n"
    "sys.stdout.flush()\n"
    "sys.stdin.readline()\n")


class TruncatedDescendants(Base):
    """A4T-6: a group whose started processes exceed CUSTODY_DESCENDANTS_MAX is marked in the record, its custody is
    unknown (no new session starts), a restored marked group stays unknown and release-custody refuses it. The cap is
    patched small; the fixture's children are reaped by pid only while a fresh record shows the same start time."""

    journal = TruncatedCustody.journal

    @requirements('A4T-6')
    def test_a_group_past_the_descendant_limit_is_marked_and_custody_is_unknown(self):
        snaps = self.journal()
        with mock.patch.object(self.rp, 'CUSTODY_DESCENDANTS_MAX', 1):
            g = self.group(TWO_CHILDREN_FIXTURE)
            kids = [int(p) for p in read_line(g._p.stdout).split()]
            births = [birth(p) for p in kids]
            for pid, born in zip(kids, births):
                self.addCleanup(self.reap, pid, born)
            self.assertEqual(self.rp.LIVE, g.custody().state)       # a fresh check adopts both children
            (entry,) = snaps[-1]['groups']
            self.assertEqual(1, len(entry['descendants']))
            self.assertEqual({'limit': 1, 'descendants': 2}, entry.get('descendants_truncated'),
                             'the cut group record does not say so')
            left = self.rp.outstanding()
            self.assertEqual([self.rp.UNKNOWN], [c.state for _, c in left], left)
            self.assertIn('lists at most 1 of the processes it started', left[0][1].reason)
            log = self.project / 'fake.jsonl'
            r = self.fake_runner()
            r.core.dir.mkdir(parents=True, exist_ok=True)
            with mock.patch.dict(os.environ, FAKE_LOG=str(log)), mock.patch.object(self.rp, 'KILL_BOUND_S', 0.3):
                self.assertFalse(r.begin_session('claude', 'claude-sonnet-5-5', 'medium', 'Start'))
            self.assertEqual([], self.starts(log), 'a session started while a group record was cut')
            self.assertIn('lists at most 1 of the processes it started', r.display.out.getvalue())
            # Ended (its whole group, children included), nothing is unknown any more.
            with mock.patch.object(self.rp, 'KILL_BOUND_S', 0.3):
                self.assertTrue(g.end(((signal.SIGKILL, 2),)))
            for pid, born in zip(kids, births):
                self.assertTrue(gone_within(pid, born), 'a fixture child outlived its group')
            self.assertEqual([], self.rp.outstanding())

    @requirements('A4T-6', 'A4T-2', 'A4T-4')
    def test_a_restored_marked_group_blocks_every_session_and_release_custody_refuses(self):
        self.keep_signals()
        state = self.project / '.orch'
        state.mkdir(mode=0o700)
        boot = self.rp.boot_id()
        gone = OwnerRelease.exited_identity(self)       # proven gone: on its own it would not block
        entry = {'leader': gone, 'pgid': gone['pid'], 'sid': gone['pid'], 'descendants': [], 'boot': boot}
        whole = {'version': 1, 'boot': boot, 'groups': [entry]}
        cut = {'version': 1, 'boot': boot, 'groups': [
            dict(entry, descendants_truncated={'limit': 1024, 'descendants': 2000})]}
        path = state / 'custody.json'
        path.write_text(json.dumps(cut))
        before = path.read_bytes()
        rc, out = OwnerRelease.release_cmd(self)
        self.assertNotEqual(0, rc, out)
        self.assertIn('lists at most 1024 of the processes it started', out)
        self.assertEqual(before, path.read_bytes(), 'a refused release changed the record')
        self.assertEqual([], OwnerRelease.released_events(self))
        log = self.project / 'fake.jsonl'
        blocked = []
        r = self.fake_runner()
        with mock.patch.dict(os.environ, FAKE_LOG=str(log)), self.guarded(r, blocked):
            self.assertNotEqual(0, r.run(first_message='x'))
        self.assertEqual([], blocked, 'a session started from a cut group record')
        self.assertIn('lists at most 1024 of the processes it started', r.display.out.getvalue())
        # The restarted runner's own record keeps the mark, and release-custody still refuses it.
        kept = json.loads(path.read_text())
        self.assertEqual([{'limit': 1024, 'descendants': 2000}],
                         [g.get('descendants_truncated') for g in kept['groups']], kept)
        rc, out = OwnerRelease.release_cmd(self)
        self.assertNotEqual(0, rc, out)
        self.assertIn('lists at most 1024 of the processes it started', out)
        # Control: the same group without the mark does not block.
        path.write_text(json.dumps(whole))
        seen = []
        r2 = self.fake_runner()
        with mock.patch.dict(os.environ, FAKE_LOG=str(log)), self.guarded(r2, seen):
            r2.run(first_message='x')
        self.assertEqual(1, len(seen), 'the unmarked record still blocked')



if __name__ == '__main__':
    unittest.main()



# --- A4-T custody fix round 1 (review a4t-custody + verifier) ---------------------------------------------------------
# Started by the test in a session of its own (an earlier runner's group); waits for a line, THEN forks a child that
# calls setsid and ignores SIGTERM (after the last journal write), prints the child's pid and stays alive.
LATE_SETSID_FIXTURE = (
    "import os, signal, sys, time\n"
    "sys.stdout.write('ready\\n'); sys.stdout.flush()\n"
    "sys.stdin.readline()\n"
    "r, w = os.pipe()\n"
    "pid = os.fork()\n"
    "if pid == 0:\n"
    "    os.setsid()\n"
    "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    "    os.write(w, b'x')\n"
    "    time.sleep(60)\n"
    "    os._exit(0)\n"
    "os.read(r, 1)\n"
    "sys.stdout.write('%d\\n' % pid); sys.stdout.flush()\n"
    "time.sleep(60)\n"
    "os._exit(0)\n")
# The leader forks a child that moves to a process group of its own (same session), prints its pid, waits for a line
# on stdin and exits.
SESSION_MOVER_FIXTURE = (
    "import os, sys, time\n"
    "r, w = os.pipe()\n"
    "pid = os.fork()\n"
    "if pid == 0:\n"
    "    os.setpgid(0, 0)\n"
    "    os.write(w, b'x')\n"
    "    time.sleep(60)\n"
    "    os._exit(0)\n"
    "os.read(r, 1)\n"
    "sys.stdout.write('%d\\n' % pid); sys.stdout.flush()\n"
    "sys.stdin.readline()\n"
    "os._exit(0)\n")
# The leader forks D, which calls setsid and prints its pid; once the file argv[1] exists D forks E (in D's session
# and group; E writes its pid to argv[2] after D has gone) and D exits at once (the classic daemon double fork without
# a second setsid). The leader waits for a line on stdin and exits.
DAEMON_FIXTURE = (
    "import os, sys, time\n"
    "go, out = sys.argv[1], sys.argv[2]\n"
    "r, w = os.pipe()\n"
    "pid = os.fork()\n"
    "if pid == 0:\n"
    "    os.setsid()\n"
    "    os.write(w, b'x')\n"
    "    end = time.time() + 30\n"
    "    while not os.path.exists(go) and time.time() < end:\n"
    "        time.sleep(0.02)\n"
    "    if os.fork() == 0:\n"
    "        time.sleep(0.3)\n"
    "        open(out + '.tmp', 'w').write(str(os.getpid()))\n"
    "        os.replace(out + '.tmp', out)\n"
    "        time.sleep(60)\n"
    "        os._exit(0)\n"
    "    os._exit(0)\n"
    "os.read(r, 1)\n"
    "sys.stdout.write('%d\\n' % pid); sys.stdout.flush()\n"
    "sys.stdin.readline()\n"
    "os._exit(0)\n")
SLEEPER = "import time\ntime.sleep(60)\n"


class FixRound1Custody(Base):
    """A4-T custody fix round 1: parent-chain adoption after a restart, session checks for unidentified records,
    persisted inspection uncertainty, the sessions and groups of recorded descendants, stale ownership before a group
    signal, journal failures, malformed records and a boot identity that is proof only when it can be trusted."""

    def started(self, script, *args, **kw):
        p = self.own(subprocess.Popen([sys.executable, '-I', '-c', script] + list(args), stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, start_new_session=True, **kw))
        return p

    def wait_for(self, fn, seconds=10.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if fn():
                return True
            time.sleep(0.02)
        return bool(fn())

    def entry(self, pid, born, boot, descendants=()):
        return {'leader': {'pid': pid, 'birth': born}, 'pgid': pid, 'sid': pid, 'boot': boot,
                'descendants': [{'pid': p, 'birth': b} for p, b in descendants]}

    @requirements('A4T-2')
    def test_a_restarted_runner_adopts_a_late_setsid_child_through_the_parent_chain_before_signalling(self):
        leader = self.started(LATE_SETSID_FIXTURE)
        self.assertEqual(b'ready\n', read_line(leader.stdout))
        lborn = birth(leader.pid)
        self.addCleanup(self.reap, leader.pid, lborn)
        boot = self.rp.boot_id()
        data = {'version': 1, 'boot': boot, 'groups': [self.entry(leader.pid, lborn, boot)]}   # the last journal write
        leader.stdin.write(b'go\n')
        leader.stdin.flush()
        child = int(read_line(leader.stdout))
        cborn = birth(child)
        self.addCleanup(self.reap, child, cborn)
        self.assertNotEqual(leader.pid, os.getsid(child), 'fixture: the child did not leave the session')
        group = [g for g in self.rp.restore(data) if g.pid == leader.pid][0]
        self.assertNotEqual('empty', group.custody().state)
        recorded = [d['pid'] for e in self.rp.snapshot()['groups'] for d in e.get('descendants', [])]
        self.assertIn(child, recorded, 'the child found through its live parent was not journalled')
        ended = group.end(((signal.SIGTERM, 1), (signal.SIGKILL, 1)))
        self.assertTrue(gone_within(child, cborn), 'the late setsid child survived the earlier session\'s end')
        self.assertTrue(ended)

    @requirements('A4T-3')
    def test_an_unidentified_record_is_not_empty_while_its_session_has_a_process(self):
        leader = self.started(SESSION_MOVER_FIXTURE)
        mover = int(read_line(leader.stdout))
        mborn = birth(mover)
        self.addCleanup(self.reap, mover, mborn)
        self.assertEqual(leader.pid, os.getsid(mover))
        self.assertNotEqual(leader.pid, os.getpgid(mover), 'fixture: the child did not leave the group')
        leader.stdin.write(b'\n')
        leader.stdin.flush()
        leader.wait(10)                 # the leader is gone and collected; its session still has the child
        boot = self.rp.boot_id()
        for data, legacy in ((None, [leader.pid]),
                             ({'version': 1, 'boot': boot, 'groups': [
                                 {'leader': {'pid': leader.pid, 'birth': None}, 'unverified': 'recorded without '
                                  'its start time', 'boot': boot}]}, ())):
            with self.subTest(legacy=bool(legacy)):
                group = [g for g in self.rp.restore(data, legacy) if g.pid == leader.pid][0]
                self.assertNotEqual('empty', group.custody().state, 'a session member was missed')
                self.assertFalse(group.end(((signal.SIGTERM, 0.2),)))
                self.assertTrue(same_alive(mover, mborn), 'an unidentified record signalled a process')

    @requirements('A4T-3')
    def test_inspection_uncertainty_is_journalled_and_survives_a_restart(self):
        g = self.group(SETSID_FIXTURE)
        escapee = int(read_line(g._p.stdout))
        eborn = birth(escapee)
        self.addCleanup(self.reap, escapee, eborn)
        real_record, real_gone = self.rp._record, self.rp._gone
        with mock.patch.object(self.rp, '_record', lambda pid: None if pid == escapee else real_record(pid)), \
                mock.patch.object(self.rp, '_gone', lambda pid: False if pid == escapee else real_gone(pid)):
            self.assertEqual('live', g.custody().state)
            data = self.rp.snapshot()
        entry = [e for e in data['groups'] if e['leader']['pid'] == g.pid][0]
        self.assertNotIn(escapee, [d['pid'] for d in entry['descendants']], 'fixture: it was adopted anyway')
        g.write('go\n')
        self.assertTrue(self.wait_for(g.exited))
        os.waitpid(g.pid, 0)            # the runner crashed: its leader was collected elsewhere
        self.assertTrue(same_alive(escapee, eborn))
        group = [x for x in self.rp.restore(data) if x.pid == g.pid][0]
        self.assertNotEqual('empty', group.custody().state, 'the uninspected process was forgotten by the restart')
        released, blockers = self.rp.release_check(data)
        self.assertTrue(blockers, 'release-custody would release a process that was never inspected')

    @requirements('A4T-2')
    def test_a_session_left_by_a_recorded_descendant_is_checked_after_it_exits(self):
        go, out = self.project / 'go', self.project / 'e.pid'
        g = self.rp.ProcGroup([sys.executable, '-I', '-c', DAEMON_FIXTURE, str(go), str(out)])
        self.addCleanup(self.release, g)
        daemon = int(read_line(g._p.stdout))
        self.assertTrue(self.wait_for(lambda: daemon in [d['pid'] for d in g.record()['descendants']]))
        go.write_text('')
        self.assertTrue(self.wait_for(out.exists))
        late = int(out.read_text())
        lborn = birth(late)
        self.addCleanup(self.reap, late, lborn)
        self.assertEqual(daemon, os.getsid(late), 'fixture: E is not in D\'s session')
        g.write('\n')
        self.assertTrue(self.wait_for(g.exited))
        with mock.patch.object(self.rp, 'KILL_BOUND_S', 0.5):
            ended = g.end(((signal.SIGTERM, 0.5), (signal.SIGKILL, 1)))
        self.assertTrue(gone_within(late, lborn), 'a process left in a recorded descendant\'s session survived')
        self.assertTrue(ended)

    @requirements('A4T-3')
    def test_a_group_is_never_signalled_through_stale_ownership(self):
        g = self.group(SLEEPER, stdin=False)
        os.kill(g.pid, signal.SIGKILL)  # still our unreaped child: the pid is safe to signal here
        os.waitpid(g.pid, 0)            # something else collects the leader
        real_killpg = os.killpg
        with mock.patch.object(self.rp.os, 'killpg', side_effect=real_killpg) as killpg:
            g.signal_group(signal.SIGTERM)
        self.assertNotIn(g.pid, [c.args[0] for c in killpg.call_args_list], 'a collected group id was signalled')
        self.assertEqual('unknown', g.custody().state)

    @requirements('A4T-2', 'A4T-3')
    def test_a_failed_custody_journal_write_blocks_new_sessions_until_a_write_succeeds(self):
        g = self.group(SLEEPER, stdin=False)
        self.addCleanup(self.rp.set_journal, None)
        writes = []

        def failing(snapshot):
            raise OSError('disk full (fixture)')
        self.rp.set_journal(failing)
        left = [c for pid, c in self.rp.outstanding() if c.state == 'unknown']
        self.assertTrue(left, 'a custody record that could not be written was not reported')
        self.assertIn('custody', left[0].reason)
        self.rp.set_journal(writes.append)
        self.assertTrue(writes)
        self.assertEqual([], [c for pid, c in self.rp.outstanding() if pid != g.pid])

    @requirements('A4T-4')
    def test_release_checks_every_descendant_and_refuses_malformed_records(self):
        live = self.started(SLEEPER)
        lborn = birth(live.pid)
        proc = subprocess.Popen([sys.executable, '-I', '-c', 'pass'], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, start_new_session=True)
        from codex_agents import process_tree
        rec = process_tree.process_record(proc.pid)
        proc.wait(10)
        gone = {'pid': proc.pid, 'birth': rec[2]}
        boot = self.rp.boot_id()
        cases = {
            'unverified leader': {'leader': {'pid': gone['pid'], 'birth': None}, 'pgid': gone['pid'],
                                  'sid': gone['pid'], 'boot': boot,
                                  'descendants': [{'pid': live.pid, 'birth': lborn}]},
            'descendants not a list': dict(self.entry(gone['pid'], gone['birth'], boot), descendants='junk'),
            'descendant without identity': dict(self.entry(gone['pid'], gone['birth'], boot),
                                                descendants=[{'pid': 'x'}]),
            'past the descendant limit': self.entry(gone['pid'], gone['birth'], boot,
                                                    [(gone['pid'], gone['birth'])] * 2 + [(live.pid, lborn)]),
        }
        with mock.patch.object(self.rp, 'CUSTODY_DESCENDANTS_MAX', 2):
            for name, entry in cases.items():
                with self.subTest(name):
                    data = {'version': 1, 'boot': boot, 'groups': [entry]}
                    released, blockers = self.rp.release_check(data)
                    self.assertTrue(blockers, 'release approved with %s' % name)
                    group = self.rp.restore(data)[0]
                    self.assertNotEqual('empty', group.custody().state, name)
        self.assertTrue(same_alive(live.pid, lborn), 'release_check signalled something')

    @requirements('A4T-2', 'A4T-4')
    def test_a_changed_boot_id_is_no_proof_while_the_recorded_process_lives(self):
        live = self.started(SLEEPER)
        lborn = birth(live.pid)
        for boot in ('darwin:1.000000', 'another-boot'):
            with self.subTest(boot=boot):
                data = {'version': 1, 'boot': boot, 'groups': [self.entry(live.pid, lborn, boot)]}
                group = self.rp.restore(data)[0]
                self.assertNotEqual('empty', group.custody().state, 'a live recorded process was taken as ended')
                released, blockers = self.rp.release_check(data)
                self.assertIn(live.pid, [p for p, _ in blockers])
        self.assertTrue(same_alive(live.pid, lborn))

    @requirements('A4T-4')
    def test_release_custody_retires_an_unreadable_record_after_a_restart(self):
        data = {'version': 1, 'boot': 'earlier-boot', 'groups': [
            {'leader': {'pid': 0, 'birth': None}, 'unverified': 'the record of earlier sessions\' processes '
             '(custody.json) could not be read', 'boot': 'earlier-boot'}]}
        released, blockers = self.rp.release_check(data)
        self.assertEqual([], blockers)
        self.assertEqual(['restarted'], [r['proof'] for r in released])
        now = self.rp.boot_id()
        same = {'version': 1, 'boot': now, 'groups': [dict(data['groups'][0], boot=now)]}
        self.assertTrue(self.rp.release_check(same)[1], 'the same boot is no proof for an unreadable record')



class FixRound2Custody(Base):
    """A4-T custody fix round 2 (confirm review a4rtc1 + verifier): uncertainty reaches the journal writer and is
    never cut silently, a reused descendant pid takes its new identity, a failed descendant-led scan never clears
    itself, malformed unidentified records stay malformed, release refuses every cut or malformed record, a failed
    journal write is retried, and unreadable custody bytes are kept. Fail closed: uncertain counts as live."""

    started = FixRound1Custody.started
    wait_for = FixRound1Custody.wait_for
    entry = FixRound1Custody.entry

    def writer(self):
        """The journal writer: what it received, as the JSON text a durable write would hold."""
        out, state = [], {'fail': False}

        def write(snapshot):
            if state['fail']:
                raise OSError('disk full (fixture)')
            out.append(json.dumps(snapshot))
        self.rp.set_journal(write)
        self.addCleanup(self.rp.clear_journal, write)
        return out, state

    def unreadable(self, pids):
        """Inspection seam: the kernel record of `pids` cannot be read (and they cannot be proven gone)."""
        real_record, real_gone = self.rp._record, self.rp._gone
        pids = set(pids)
        return (mock.patch.object(self.rp, '_record', lambda pid: None if pid in pids else real_record(pid)),
                mock.patch.object(self.rp, '_gone', lambda pid: False if pid in pids else real_gone(pid)))

    def last(self, out, leader):
        data = json.loads(out[-1])
        return data, [e for e in data['groups'] if e['leader']['pid'] == leader][0]

    @requirements('A4T-2', 'A4T-3')
    def test_uncertainty_reaches_the_journal_writer_for_a_live_group(self):
        out, _ = self.writer()
        g = self.group(SETSID_FIXTURE)
        escapee = int(read_line(g._p.stdout))
        eborn = birth(escapee)
        self.addCleanup(self.reap, escapee, eborn)
        rec_patch, gone_patch = self.unreadable([escapee])
        with rec_patch, gone_patch:
            g.custody()
        data, entry = self.last(out, g.pid)
        self.assertIn(escapee, [u['pid'] for u in entry.get('uncertain', [])] +
                      [d['pid'] for d in entry['descendants']], 'the uninspected process never reached the journal')
        g.write('go\n')
        self.assertTrue(self.wait_for(g.exited))
        os.waitpid(g.pid, 0)            # the runner crashed; only what the writer received survives
        group = [x for x in self.rp.restore(data) if x.pid == g.pid][0]
        self.assertNotEqual('empty', group.custody().state)

    @requirements('A4T-2', 'A4T-3')
    def test_uncertainty_reaches_the_journal_writer_for_a_restored_group(self):
        out, _ = self.writer()
        leader = self.started(LATE_SETSID_FIXTURE)
        self.assertEqual(b'ready\n', read_line(leader.stdout))
        lborn = birth(leader.pid)
        self.addCleanup(self.reap, leader.pid, lborn)
        boot = self.rp.boot_id()
        leader.stdin.write(b'go\n')
        leader.stdin.flush()
        child = int(read_line(leader.stdout))
        cborn = birth(child)
        self.addCleanup(self.reap, child, cborn)
        group = [g for g in self.rp.restore({'version': 1, 'boot': boot, 'groups': [
            self.entry(leader.pid, lborn, boot)]}) if g.pid == leader.pid][0]
        rec_patch, gone_patch = self.unreadable([child])
        with rec_patch, gone_patch:
            self.assertNotEqual('empty', group.custody().state)
        data, entry = self.last(out, leader.pid)
        self.assertIn(child, [u['pid'] for u in entry.get('uncertain', [])],
                      'the restored group\'s uncertainty never reached the journal')

    @requirements('A4T-2')
    def test_a_reused_descendant_pid_takes_its_new_identity_and_is_stopped(self):
        out, _ = self.writer()
        leader = self.started(LATE_SETSID_FIXTURE)
        self.assertEqual(b'ready\n', read_line(leader.stdout))
        lborn = birth(leader.pid)
        self.addCleanup(self.reap, leader.pid, lborn)
        leader.stdin.write(b'go\n')
        leader.stdin.flush()
        child = int(read_line(leader.stdout))
        cborn = birth(child)
        self.addCleanup(self.reap, child, cborn)
        boot = self.rp.boot_id()
        # The record names an earlier process under the same pid (obsolete birth): the pid was reused by this child.
        data = {'version': 1, 'boot': boot, 'groups': [self.entry(leader.pid, lborn, boot, [(child, '1.000000')])]}
        group = [g for g in self.rp.restore(data) if g.pid == leader.pid][0]
        self.assertNotEqual('empty', group.custody().state)
        _, entry = self.last(out, leader.pid)
        self.assertIn({'pid': child, 'birth': cborn}, entry['descendants'], 'the new identity was not journalled')
        with mock.patch.object(self.rp, 'KILL_BOUND_S', 0.5):
            ended = group.end(((signal.SIGTERM, 0.5), (signal.SIGKILL, 1)))
        self.assertTrue(gone_within(child, cborn), 'the child under a reused pid escaped')
        self.assertTrue(ended)

    @requirements('A4T-2', 'A4T-3')
    def test_a_failed_scan_of_a_descendant_led_session_never_clears_itself(self):
        go, out_file = self.project / 'go', self.project / 'e.pid'
        leader = self.started(DAEMON_FIXTURE, str(go), str(out_file))
        lborn = birth(leader.pid)
        daemon = int(read_line(leader.stdout))
        dborn = birth(daemon)
        self.addCleanup(self.reap, daemon, dborn)
        go.write_text('')
        self.assertTrue(self.wait_for(out_file.exists))
        late = int(out_file.read_text())
        late_born = birth(late)
        self.addCleanup(self.reap, late, late_born)
        self.assertTrue(gone_within(daemon, dborn), 'fixture: the daemon did not exit')
        leader.stdin.write(b'\n')
        leader.stdin.flush()
        leader.wait(10)
        boot = self.rp.boot_id()
        data = {'version': 1, 'boot': boot, 'groups': [self.entry(leader.pid, lborn, boot, [(daemon, dborn)])]}
        group = [g for g in self.rp.restore(data) if g.pid == leader.pid][0]
        real = self.rp._members_of

        def failing(ids, table, *a, **kw):
            return None if daemon in set(ids) else real(ids, table, *a, **kw)
        with mock.patch.object(self.rp, '_members_of', failing):
            self.assertNotEqual('empty', group.custody().state, 'a failed scan of the daemon\'s session cleared')
            self.assertNotEqual('empty', group.custody().state)
        with mock.patch.object(self.rp, 'KILL_BOUND_S', 0.5):
            ended = group.end(((signal.SIGTERM, 0.5), (signal.SIGKILL, 1)))
        self.assertTrue(gone_within(late, late_born), 'the process in the daemon\'s session survived')
        self.assertTrue(ended)

    @requirements('A4T-3', 'A4T-4', 'A4T-6')
    def test_uncertainty_past_the_cap_is_marked_and_blocks(self):
        out, _ = self.writer()
        me = os.getpid()
        real_record = self.rp._record

        def grandchild(pid):
            rec = real_record(pid)
            return rec is not None and pid != me and rec[0] != me and rec[0] > 1

        real_gone = self.rp._gone
        with mock.patch.object(self.rp, 'CUSTODY_DESCENDANTS_MAX', 1), \
                mock.patch.object(self.rp, '_record', lambda pid: None if grandchild(pid) else real_record(pid)), \
                mock.patch.object(self.rp, '_gone', lambda pid: False if grandchild(pid) else real_gone(pid)):
            g = self.group(TWO_CHILDREN_FIXTURE)
            kids = [int(p) for p in read_line(g._p.stdout).split()]
            births = [birth(p) for p in kids]
            for pid, born in zip(kids, births):
                self.addCleanup(self.reap, pid, born)
            g.custody()
            data, entry = self.last(out, g.pid)
            self.assertIn('uncertain_truncated', entry, 'uncertainty past the cap was cut silently')
            reasons = [c.reason for _, c in self.rp.outstanding() if c.state == self.rp.UNKNOWN]
            self.assertTrue(any('could not inspect' in r for r in reasons), reasons)
            self.assertTrue(self.rp.release_check(data)[1])
            restored = [x for x in self.rp.restore(data) if x.pid == g.pid][0]
            self.assertNotEqual('empty', restored.custody().state)
            self.assertIn('could not inspect', restored.why, 'the restored cut mark is not unknown for good')

    @requirements('A4T-3', 'A4T-4')
    def test_a_malformed_unidentified_record_stays_malformed_across_restarts_and_release_refuses_it(self):
        proc = subprocess.Popen([sys.executable, '-I', '-c', 'pass'], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, start_new_session=True)
        proc.wait(10)
        boot = self.rp.boot_id()
        base = {'leader': {'pid': proc.pid, 'birth': None}, 'unverified': 'recorded without its start time',
                'boot': boot}
        cases = {'descendants not a list': dict(base, descendants='junk'),
                 'oversized descendants': dict(base, descendants=[{'pid': proc.pid, 'birth': '1.0'}] * 3),
                 'oversized uncertainty': dict(base, uncertain=[{'pid': proc.pid, 'reason': 'x'}] * 3),
                 'cut descendants': dict(base, descendants=[], descendants_truncated={'limit': 1, 'descendants': 9}),
                 'cut uncertainty': dict(base, uncertain_truncated={'limit': 1, 'uncertain': 9})}
        with mock.patch.object(self.rp, 'CUSTODY_DESCENDANTS_MAX', 2):
            for name, entry in cases.items():
                with self.subTest(name):
                    data = {'version': 1, 'boot': boot, 'groups': [entry]}
                    self.assertTrue(self.rp.release_check(data)[1], 'release approved %s' % name)
                    again = {'version': 1, 'boot': boot, 'groups': [self.rp.restore(data)[0].record()]}
                    self.assertNotEqual('empty', self.rp.restore(again)[0].custody().state, name)
                    self.assertTrue(self.rp.release_check(again)[1], 'release approved %s after a restart' % name)

    @requirements('A4T-2', 'A4T-3')
    def test_a_failed_journal_write_is_retried_and_the_next_write_carries_everything(self):
        out, state = self.writer()
        g = self.group(SETSID_FIXTURE)
        state['fail'] = True
        escapee = int(read_line(g._p.stdout))
        eborn = birth(escapee)
        self.addCleanup(self.reap, escapee, eborn)
        self.assertEqual('live', g.custody().state)             # adopts the escapee; the write fails
        self.assertTrue([c for p, c in self.rp.outstanding() if p == 0], 'the failed write was not reported')
        state['fail'] = False
        left = self.rp.outstanding()                            # retried here: nothing else needs to change
        self.assertEqual([], [c for p, c in left if p == 0], 'the failed write was never retried')
        _, entry = self.last(out, g.pid)
        self.assertIn(escapee, [d['pid'] for d in entry['descendants']])

    @requirements('A4T-3', 'A4T-4')
    def test_unreadable_custody_bytes_are_kept_before_the_record_is_replaced(self):
        state = self.project / '.orch'
        state.mkdir(mode=0o700)
        original = b'{not json \xff'
        (state / 'custody.json').write_bytes(original)
        r = self.fake_runner()
        r._restore_custody()
        self.addCleanup(self.rp.set_journal, None)
        kept = sorted(state.glob('custody.unreadable*'))
        self.assertEqual(1, len(kept), 'the unreadable custody record was overwritten without a copy')
        self.assertEqual(original, kept[0].read_bytes())
        self.assertEqual(0o600, kept[0].stat().st_mode & 0o777)


def custody_troubleshooting(text):
    """P7-5: the owner's section of docs/troubleshooting.md for a runner that reports unknown custody."""
    title = '## Runner says custody unknown / custody.json unreadable'
    if title not in text:
        return None
    section = text.split(title, 1)[1].split('\n## ', 1)[0]
    return ' '.join(section.split())


class CustodyTroubleshooting(unittest.TestCase):
    __why_not_scenario__ = 'A documentation check: reads docs/troubleshooting.md only; no process is started.'

    @requirements('P7-5')
    def test_P7_5_the_owner_section_explains_unknown_custody_and_release(self):
        root = Path(__file__).resolve().parents[3]
        section = custody_troubleshooting((root / 'docs/troubleshooting.md').read_text())
        self.assertIsNotNone(section)
        for words in ('counts as *unknown*', 'unknown is treated as still running', 'No new session starts',
                      'cleanup_failed', 'orch release-custody', 'never stops or signals anything',
                      'its start time differs', 'computer has restarted', 'changes nothing',
                      'could not be read, so nothing in it can be checked', 'Do not just delete it',
                      'looks like "nothing recorded"', '`cleanup_failed` entries', 'Only then move the file aside',
                      'mv .orch/custody.json'):
            self.assertIn(words, section)
        # Moving the file comes only after checking that the listed processes are gone.
        self.assertLess(section.index('Find the processes the earlier sessions had'), section.index('mv .orch/custody.json'))
        self.assertNotIn('rm ', section)
