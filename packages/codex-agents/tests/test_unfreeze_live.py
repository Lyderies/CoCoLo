"""UNFREEZE fix round 1 (FIX-R1 M4): learning-restart-service against a real project service process.

Scenario stage: the real collector (`collector_host.py`, with its account services) and a real project host started
from the project's protected runtime copy (the E2c harness, `tests.test_project_start.StarterBase`), and the real CLI
in its own process. Nothing is faked on the restart's path: the socket peer is the real service process, the process
table answers with its real launch line (`Kernel.identity`, `takeover_process.same_project_service`), the journal
proof is real and the stop is the service's own `service.stop_for_restart`. The frozen state itself (a held slot no
service settles) needs a service with D-CAP-1 switched off, which a real process cannot be given: that part is
test_unfreeze_restart's (in-process services, the launch line faked).
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

from test_framework import requirements

from tests.support import ORCHESTRATION_ROOT, SHORT_TMP
from tests.test_project_start import StarterBase, wait_for

SCENARIO = ('Real collector and project service processes and the real CLI process; the restart path (peer, process '
            'identity, journal proof, the service\'s own stop) is the product\'s, unfaked.')
MARKERS = ('CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'CLAUDECODE', 'CLAUDE_CODE_SESSION_ID', 'COCOLO_CHILD_SESSION',
           'COCOLO_RUN_TAG')


class RealServiceRestartTests(StarterBase):
    _pinned = False

    def add(self, name, **options):
        """The project and its protected copy as the harness makes them, then the real CLI's pinned helper launches."""
        added = super().add(name, **options)
        if not self._pinned:
            from tests.helper_pins import pin_helper_processes
            pin_helper_processes(self, authority={'home': str(self.home), 'project': str(added[0])})
            self._pinned = True
        return added

    def restart(self, name, env):
        """The command in its own process, with exactly the host markers `env` gives; (exit code, reply)."""
        import json
        base = {key: value for key, value in os.environ.items() if key not in MARKERS
                and not any(secret in key.upper() for secret in ('API_KEY', 'ACCESS_TOKEN', 'SECRET'))}
        done = subprocess.run([sys.executable, *self.python_flags('-I', '-S'), str(ORCHESTRATION_ROOT / 'cli.py'),
                               'learning-restart-service', '--state-root', str(self.state.root), '--project-root',
                               str(self.root(name))], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env={**base, 'TMPDIR': SHORT_TMP, **env}, timeout=90,
                              check=False)
        return done.returncode, json.loads(done.stdout or b'{}'), done.stderr.decode(errors='replace')

    @requirements('UNF-1', 'UNF-1c', 'UNF-3', why_not_scenario=SCENARIO)
    def test_UNF_3_a_real_service_is_proven_by_its_real_identity_stopped_by_its_own_stop_and_started_fresh(self):
        self.add('alpha')
        self.launch(env={'HOME': str(self.home)})
        wait_for(self, lambda: self.serving('alpha'), 30, 'alpha never served')
        [old] = self.host_pids('alpha')

        # A child launched with no marker at all (pipes, no terminal) is refused, and the real service is untouched.
        code, reply, errors = self.restart('alpha', {})
        self.assertEqual((2, 'host_client_unknown'), (code, reply.get('reason_code')), (reply, errors))
        self.assertEqual([old], self.host_pids('alpha'))

        # The primary session: the real process identity is proven, the service stops through its own stop.
        code, reply, errors = self.restart('alpha', {'CODEX_THREAD_ID': 'unfreeze-live-primary'})
        self.assertEqual((0, 'stopped', 0), (code, reply.get('outcome'), reply.get('held_slots')), (reply, errors))
        end = time.monotonic() + 20
        while self.host_pids('alpha') == [old] and time.monotonic() < end:
            time.sleep(0.05)
        self.assertNotIn(old, self.host_pids('alpha'), 'the old service process ended by its own stop')
        self.assertFalse(self.serving('alpha') and self.host_pids('alpha') == [old])

        # UNF-3: the next request starts a fresh service (here the one that asks for it, as the starter's own words say).
        code, started = self.cli('learning-start-project-service', 'alpha')
        self.assertEqual(0, code, started)
        wait_for(self, lambda: self.serving('alpha'), 30, 'no fresh service after the restart')
        fresh = self.host_pids('alpha')
        self.assertEqual(1, len(fresh), fresh)
        self.assertNotEqual(old, fresh[0])
        code, status = self.cli('learning-status', 'alpha')
        self.assertEqual('stopped', (status.get('service_restarts') or {}).get('last', {}).get('outcome'), status)
