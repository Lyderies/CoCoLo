"""UNFREEZE fix round 2 (FIX-R2, docs/requirements/unfreeze): the trust boundary, the bounded decision, refusal accounting.

Integration stage (the in-process services of test_unfreeze_restart's harness, as test_unfreeze_refusals; only the
service's launch line is faked), plus one real process run with a pseudo-terminal of its own under a macOS Seatbelt
profile that denies the owner-only state root (as a sandboxed review child's does).
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_framework import requirements

from tests.support import ORCHESTRATION_ROOT, SHORT_TMP, TEMP_ROOT
from tests.test_unfreeze_refusals import RefusalHarness
from tests.test_unfreeze_restart import COMMAND, MARKERS, WHY

from codex_agents import launch_journal, service_restart
from codex_agents.collector_paths import _canonical_project_root

# FIX-R2 P1: runs the command line given in its argv with a pseudo-terminal of its own as its controlling terminal
# (stdin, stdout and stderr), exactly as `script` or an agent harness would; prints what it wrote, exits as it did.
PTY_LAUNCHER = r"""
import os, pty, sys
pid, fd = pty.fork()
if pid == 0:
    os.execv(sys.argv[1], sys.argv[1:])
out = b''
while True:
    try:
        chunk = os.read(fd, 65536)
    except OSError:
        break
    if not chunk:
        break
    out += chunk
_, status = os.waitpid(pid, 0)
sys.stdout.buffer.write(out)
sys.exit(os.waitstatus_to_exitcode(status))
"""
SANDBOX_EXEC = Path('/usr/bin/sandbox-exec')


def markerless_environment():
    """This process's environment with no host, child or run marker and no credential."""
    return {name: value for name, value in os.environ.items() if name not in MARKERS
            and not any(s in name.upper() for s in ('API_KEY', 'TOKEN', 'SECRET'))}


def first_json(text):
    """The first JSON object a process wrote (a terminal adds carriage returns; stderr may come first)."""
    start = text.find('{')
    if start < 0:
        return {}
    return json.JSONDecoder().raw_decode(text[start:])[0]


class TrustAndAccountingTests(RefusalHarness):
    @requirements('UNF-1d', why_not_scenario=WHY)
    @unittest.skipUnless(sys.platform == 'darwin' and SANDBOX_EXEC.is_file(), 'the child sandbox profile is macOS Seatbelt')
    def test_UNF_1d_a_markerless_caller_with_its_own_terminal_but_no_owner_state_is_refused(self):
        """FIX-R2 P1 (trust model, owner 2026-11-13): a caller able to read the owner-only state root is trusted; a
        sandboxed review child cannot read it. A real process with NO marker and a pseudo-terminal of its own (so the
        owner-terminal check passes, the residual the round-1 review named) but run under a sandbox profile that denies
        the owner-only state root, as a review child's does: it cannot obtain the owner enrollment and is refused
        `owner_state_unavailable`, before any record is read; nothing changes."""
        state = os.path.realpath(self.state.root)
        launcher = [sys.executable, '-I', '-c', PTY_LAUNCHER]
        env = {**markerless_environment(), 'TMPDIR': SHORT_TMP}
        # Control: the pseudo-terminal really passes the existing owner-terminal check (no marker, own terminal).
        probe = ('import sys; sys.path.insert(0, %r); from codex_agents import core_api; '
                 'print("owner-terminal", core_api._owner_terminal())' % str(ORCHESTRATION_ROOT))
        done = subprocess.run([*launcher, sys.executable, '-I', '-B', '-S', '-c', probe], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=60, check=False)
        self.assertIn('owner-terminal True', done.stdout.decode(errors='replace'), done)
        aliases = {state, state.replace('/private/tmp/', '/tmp/', 1), state.replace('/private/var/', '/var/', 1)}
        profile = ('(version 1)(allow default)(deny file-read* file-write* '
                   + ' '.join('(subpath %s)' % json.dumps(path) for path in sorted(aliases)) + ')')
        host, slots = self.hosts[-1], self.account_slots()
        record = service_restart._record_path(self.state, self.project_id)
        before = record.read_bytes() if record.exists() else None
        done = subprocess.run([*launcher, str(SANDBOX_EXEC), '-p', profile, sys.executable, '-I', '-B', '-S',
                               str(ORCHESTRATION_ROOT / 'cli.py'), COMMAND, '--state-root', state, '--project-root',
                               str(self.project)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=env, timeout=90, check=False)
        output = done.stdout.decode(errors='replace')
        reply = first_json(output)
        self.assertEqual((2, 'refused', 'owner_state_unavailable', None),
                         (done.returncode, reply.get('outcome'), reply.get('reason_code'), reply.get('recorded')),
                         output + done.stderr.decode(errors='replace'))
        self.assertIn('owner-only', reply['message'])
        self.assert_unchanged(host, slots)
        self.assertEqual(before, record.read_bytes() if record.exists() else None)

    @requirements('UNF-1d', why_not_scenario=WHY)
    def test_UNF_1d_the_stop_is_never_sent_without_the_owner_enrollment_from_the_owner_only_state(self):
        """FIX-R2 P1: the restart's owner enrollment is the project's host key, read only from the owner-only state
        root (a file of this user, 0600, in an owner-only folder). When it cannot be read as such, the command refuses
        `owner_state_unavailable` before it asks anything (it never sends an unenrolled stop)."""
        from codex_agents.history_api import HistoryClient
        from codex_agents.service_enrollment import capability_path
        from codex_agents.takeover_preflight import client_paths
        key = capability_path(client_paths(self.state), _canonical_project_root(Path(self.project)), 'host')
        self.assertTrue(key.is_file())
        call, asked = HistoryClient._call, []

        def sent(client, operation, identity, payload):
            asked.append(operation)
            return call(client, operation, identity, payload)
        os.chmod(key, 0o640)
        self.addCleanup(lambda: key.exists() and os.chmod(key, 0o600))
        with mock.patch.object(service_restart, 'STOP_WAIT_SECONDS', 1.0), mock.patch.object(HistoryClient, '_call', sent):
            reply = self.refused('owner_state_unavailable')
        os.chmod(key, 0o600)
        self.assertNotIn('service.stop_for_restart', asked)
        self.assertTrue(reply['recorded'], reply)  # a trusted caller (it read the records): a genuine use

    @requirements('UNF-4c', why_not_scenario=WHY)
    def test_UNF_4c_a_decision_the_command_has_given_up_on_is_never_acted_on(self):
        """FIX-R2 P2: the service's decision is bounded by the command's own deadline (sent with the stop) and its own
        cap: a decision that would come after the command gave up and reported that the service serves on as before
        is refused, so the service really does serve on (its gate open, not stopping)."""
        host, slots = self.hosts[-1], self.account_slots()
        snapshot = launch_journal._restart_snapshot

        def slow(directory, **options):
            if options.get('check'):
                time.sleep(2.5)  # longer than the command's request and wait together
            return snapshot(directory, **options)
        with mock.patch.object(service_restart, 'STOP_REQUEST_SECONDS', 1.0), \
                mock.patch.object(service_restart, 'STOP_DECISION_SECONDS', 0.5, create=True), \
                mock.patch.object(service_restart, 'STOP_WAIT_SECONDS', 1.0), \
                mock.patch.object(launch_journal, 'RESTART_COMMIT_SECONDS', 0.3, create=True), \
                mock.patch.object(launch_journal, '_restart_snapshot', slow):
            code, reply = self.owner()
            self.assertEqual((2, 'service_stop_unanswered'), (code, reply.get('reason_code')), reply)
            self.assertIn('serves on', reply['message'])
            time.sleep(2.5)  # the slow decision has been made by now
        self.assertFalse(getattr(host, '_restart_stop_requested', False))
        self.assert_unchanged(host, slots)

    @requirements('UNF-4b', why_not_scenario=WHY)
    def test_UNF_4b_the_hosts_own_check_past_the_window_withdraws_the_stop_and_launches_go_on(self):
        """FIX-R2 P4: the host-level withdraw branch, unmocked: the service accepted the stop but its serve loop did
        not begin it within the window; the host's own `stopping_for_update` then withdraws it (its flag reset, the
        gate open) and the service serves on."""
        from codex_agents import service_host
        real = service_host.ProjectServiceHost.stopping_for_update
        host, slots = self.hosts[-1], self.account_slots()
        with mock.patch.object(service_restart, 'STOP_WAIT_SECONDS', 1.0), \
                mock.patch.object(launch_journal, 'RESTART_COMMIT_SECONDS', 0.3, create=True), \
                mock.patch.object(service_host.ProjectServiceHost, 'stopping_for_update', return_value=False):
            code, reply = self.owner()
            self.assertEqual((2, 'service_stop_incomplete'), (code, reply.get('reason_code')), reply)
            self.assertTrue(host._restart_stop_requested, 'accepted, not begun')
            self.assertFalse(real(host))  # past the window: withdrawn by the host itself
            self.assertFalse(host._restart_stop_requested)
        time.sleep(0.5)  # the serve loop's own passes, unmocked, keep serving
        self.assertFalse(real(host))
        self.assert_unchanged(host, slots)

    @requirements('UNF-4b', why_not_scenario=WHY)
    def test_UNF_4b_a_launch_refused_inside_the_window_does_not_strand_its_slot(self):
        """FIX-R2 LOW: a run claimed just before the gate closed has its spawn refused inside the window; the existing
        rules (D-CAP-1: a claimed entry that never spawned proves no child) settle it and release its slot, and once
        the window has ended a new review is admitted."""
        from codex_agents.launch_journal import LaunchJournal
        spawning, closed = LaunchJournal.spawning, []

        def closing_first(journal, bridge_run_id):
            if not closed:
                with mock.patch.object(launch_journal, 'RESTART_COMMIT_SECONDS', 0.5, create=True):
                    closed.append(journal.close_for_restart(launch_journal.proof_digest(journal.directory)))
            return spawning(journal, bridge_run_id)
        self.succeed()
        run = self.open_run()
        with mock.patch.object(LaunchJournal, 'spawning', closing_first):
            code, refused = self.dispatch(run)
        self.assertEqual([True], closed)
        self.assertEqual((0, 'launch_failed'), (code, refused.get('bridge_report', {}).get('outcome')), refused)
        self.wait_for(lambda: self.account_slots() == 0, seconds=30)
        time.sleep(0.6)
        self.succeed()
        code, dispatched = self.dispatch(self.open_run())
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)

    @requirements('UNF-5c', why_not_scenario=WHY)
    def test_UNF_5c_refused_callers_are_counted_apart_from_ten_genuine_uses(self):
        """FIX-R2 P3: a caller refused for its host class never evicts a genuine use (here at the bound of ten),
        never replaces a record it cannot read, and its reply is the same whether or not anything was recorded (or
        the project is registered)."""
        for _ in range(service_restart.MAX_RECORDED_USES):
            self.refused('process_check_failed', error=OSError('process identity unavailable'))
        genuine = service_restart.read_uses(self.state.root, self.project_id)
        self.assertEqual(service_restart.MAX_RECORDED_USES, len(genuine))
        child = {'COCOLO_CHILD_SESSION': '1'}
        registered = self.refused('restart_child_refused', env=child)
        self.assertEqual(genuine, service_restart.read_uses(self.state.root, self.project_id))
        status = self.restart_status()
        self.assertEqual(1, status['refused_callers'], status)
        self.assertEqual(service_restart.MAX_RECORDED_USES + 1, status['uses'], status)
        # The bound still applies to genuine uses alone.
        self.refused('process_check_failed', error=OSError('process identity unavailable'))
        self.assertEqual(genuine[1:], service_restart.read_uses(self.state.root, self.project_id)[:-1])
        # The reply never depends on the records: an unregistered project, and a record that cannot be read.
        unregistered = Path(tempfile.mkdtemp(dir=TEMP_ROOT))
        self.addCleanup(os.rmdir, unregistered)
        elsewhere = service_restart.restart_service(self.state.root, unregistered, environ=child)
        record = service_restart._record_path(self.state, self.project_id)
        record.write_bytes(b'{not a record')
        unreadable = self.refused('restart_child_refused', env=child)
        self.assertEqual(b'{not a record', record.read_bytes(), 'an unreadable record is never replaced')
        same = {key: value for key, value in registered.items() if key != 'next_step'}  # the CLI adds the step
        for reply in (registered, elsewhere, unreadable):
            self.assertIsNone(reply['recorded'], reply)
            self.assertEqual(same, {key: value for key, value in reply.items() if key != 'next_step'})

    @requirements('UNF-1c', why_not_scenario=WHY)
    def test_UNF_1c_the_harness_clears_the_run_marker_of_the_process_it_runs_in(self):
        """FIX-R2 P4: the in-process tests set exactly the markers they name, whatever the test runner's environment
        holds (a run custody marker included)."""
        with mock.patch.dict(os.environ, {'COCOLO_RUN_TAG': 'a' * 32, 'COCOLO_CHILD_SESSION': '1'}):
            code, reply = self.owner()
        self.assertEqual((0, 'stopped'), (code, reply.get('outcome')), reply)


if __name__ == '__main__':
    unittest.main()
