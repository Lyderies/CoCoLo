"""RS-E E2c, part start more (0.8.75 split of test_project_start, decision 492; decisions 423/439/489/491 precedent).

Tests moved verbatim: the limits, install-change, other-version and pre-start step tests. Shared helpers and StarterBase stay in test_project_start.py.
"""
from __future__ import annotations

from dataclasses import asdict
import os
from pathlib import Path
import shutil
import socket
import sys
import time
import unittest


from codex_agents.collector_client import CollectorClient
from codex_agents.control_api import ControlScope
from codex_agents.learning_contracts import canonical_json, keyed_digest
from codex_agents.learning_store import (
    LEARNING_ACTIVATION_PENDING_KEY, LEARNING_MOVED_KEY,
)
from codex_agents.project_host_client import SERVICE_START_REASONS

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_framework import requirements  # noqa: E402
from tests.test_project_start import (  # the shared scenario base and helpers, defined once
    SCENARIO, StarterBase, overlaps, wait_for,
)


class StartMoreTests(StarterBase):

    @requirements('E2c-2', why_not_scenario=SCENARIO)
    def test_E2c_2_limits_and_round_robin_with_two_projects_ending_at_once(self):
        for name in ('alpha', 'bravo', 'charlie'):
            self.add(name)
        self.break_store('bravo')
        self.break_store('charlie')
        self.launch(constants={'START_BACKOFF_FIRST_SECONDS': 0.4, 'START_BACKOFF_MAX_SECONDS': 0.8})
        wait_for(self, lambda: self.serving('alpha'), 30, 'alpha never served')
        wait_for(self, lambda: min(len(self.events('begin', 'bravo')), len(self.events('begin', 'charlie'))) >= 4,
                 40, 'the broken projects were not retried')
        events = self.events()
        most, per_project = overlaps([row for row in events if row['event'] in ('begin', 'end')])
        self.assertLessEqual(most, 2)
        self.assertEqual(1, per_project)
        begins = [self.name_of(row['project']) for row in events if row['event'] == 'begin']
        self.assertEqual({'alpha', 'bravo', 'charlie'}, set(begins[:3]))
        counts = {'bravo': 0, 'charlie': 0}
        for name in begins[3:]:
            if name in counts:
                counts[name] += 1
                self.assertLessEqual(abs(counts['bravo'] - counts['charlie']), 1, begins)
        self.assertEqual(1, len(self.events('begin', 'alpha')))  # served: never started again

    @requirements('E2c-6', why_not_scenario=SCENARIO)
    def test_E2c_6_a_changed_or_missing_install_starts_nothing(self):
        _root, _id, copy = self.add('copy_changed')
        target = copy / '.codex' / 'orchestration' / 'codex_agents' / '__init__.py'
        os.chmod(target, 0o600)
        target.write_bytes(target.read_bytes() + b'\n# changed\n')
        root, _id, _copy = self.add('project_changed')
        installed = root / '.codex' / 'orchestration' / 'codex_agents' / '__init__.py'
        installed.write_bytes(installed.read_bytes() + b'\n# changed\n')
        _root, _id, copy = self.add('missing')
        for folder, _dirs, _files in os.walk(copy):
            os.chmod(folder, 0o700)
        shutil.rmtree(copy)
        self.launch()
        for name in ('copy_changed', 'project_changed', 'missing'):
            wait_for(self, lambda: self.status(name) == 'recovery pending: install changed', 20,
                     f'{name}: {self.status(name)}')
        self.assertEqual([], self.events('spawned'))
        self.assertEqual([], self.host_pids())

    @requirements('E2c-7', why_not_scenario=SCENARIO)
    def test_E2c_7_another_version_s_live_host_is_not_replaced(self):
        root, project_id, _copy = self.add('alpha')
        directory = self.state.root / 'rt-other'
        directory.mkdir(mode=0o700)
        lock = os.open(directory / 'host.lock', os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, lock)
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX)
        for endpoint in ('dispatch.sock', 'result.sock'):  # the other host's live sockets
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.addCleanup(listener.close)
            listener.bind(str(directory / endpoint))
            (directory / endpoint).chmod(0o600)
            listener.listen(1)
        hint =self.state.root / 'client-runtimes' / (keyed_digest(self.paths.digest_key(), str(root)) + '.json')
        hint.parent.mkdir(mode=0o700, exist_ok=True)
        scope = ControlScope(project_id=project_id, primary_session_id='other-session', runtime_digest='f' * 64,
                             supervisor_instance_id='other-supervisor', supervisor_generation=1)
        hint.write_bytes(canonical_json({'schema_version': 2,
            'project_root_digest': keyed_digest(self.paths.digest_key(), str(root)), 'scope': asdict(scope),
            'account_endpoint': str(directory / 'account.sock'), 'dispatch_endpoint': str(directory / 'dispatch.sock'),
            'result_endpoint': str(directory / 'result.sock')}))
        hint.chmod(0o600)
        started = self.launch()['started_at_ms']
        # S5 final fix: the launch record names this project's protected copy, whose install binding
        # names its clone (this fixture's `install_copy` binds the project itself as the clone). So the
        # B4m command is the local one, not the "record unavailable" guidance (B4t D2.8 RS-5 line).
        expected = ('recovery: needs update hand-over: Another CoCoLo version (number unavailable) holds the '
                    'project service. In a plain terminal, run:\n'
                    f'cd {root} && ./setup.sh {root}\n'
                    'Then choose Configure, then "Update the install and walk through every step".')
        wait_for(self, lambda: self.status('alpha') == expected, 20, lambda: f'status: {self.status("alpha")}')
        time.sleep(0.75)  # rechecked, still not replaced
        self.assertEqual([], self.events('spawned'))
        self.assertIsNone(self.collector.poll())
        self.assertEqual(started, CollectorClient(self.state.socket, timeout=2).health()['started_at_ms'])
        self.assertTrue(hint.exists())

    @requirements('E2c-8', why_not_scenario=SCENARIO)
    def test_E2c_8_pre_start_steps(self):
        self.add('empty')
        self.add('pending')
        self.add('broken')
        with self.offline() as ledger:
            ledger._connection.execute('INSERT INTO additive_migrations VALUES(?)',
                                       (LEARNING_ACTIVATION_PENDING_KEY + self.projects['pending'][1],))
        self.break_store('broken')
        self.assertEqual(set(), self.migration_keys('empty'))
        self.launch(constants={'START_BACKOFF_FIRST_SECONDS': 60.0})
        wait_for(self, lambda: self.serving('empty'), 30, 'the empty project never served')
        self.assertIn(LEARNING_MOVED_KEY + self.projects['empty'][1], self.migration_keys('empty'))
        expected = 'recovery pending: learning migration: ' + self.command('pending')
        wait_for(self, lambda: self.status('pending') == expected, 20, f'status: {self.status("pending")}')
        self.assertEqual([], self.events('spawned', 'pending'))
        line = wait_for(self, lambda: (self.status('broken') or '').startswith('recovery: backing off ')
                        and self.status('broken'), 20, f'status: {self.status("broken")}')
        reason = self.starts('broken')['reason']
        self.assertIn(reason, SERVICE_START_REASONS)
        self.assertIn(reason, line)


if __name__ == '__main__':
    unittest.main()
