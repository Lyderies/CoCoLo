"""D-UPD-1 U2 (owner decision 1026): an idle predecessor service started from a source clone is handed over.

The 0.8.84 service ran from `<clone>/packages/codex-agents/native-package/.codex/orchestration/project_host.py`, so the
update's launch proof (installed entry or protected copy) could not name it, and an idle service that supports
`service.stop_for_update` was refused `predecessor_unproven` from every clone. Here the planning pass and the stop run on
disposable state with the process table, peer and capacity census faked; the real-process journey is
`root:test_e2e_dupd1_upgrade_journey`.
"""
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests.test_b4t_takeover import A

WHY = 'Planning and stop decisions on disposable state with a faked process table, peer and census; the journey is the e2e module.'
FLAGS = ['-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null']


class IdleHandoverTests(unittest.TestCase):
    @contextmanager
    def case(self, *, busy=False, argv=None, uid=None, mode=0o700):
        from codex_agents import takeover_preflight as preflight
        from codex_agents.collector_contracts import CollectorError
        from codex_agents.control_api import ControlScope
        from codex_agents.learning_store import LearningState
        from codex_agents.takeover_process import Kernel
        with tempfile.TemporaryDirectory(dir='/tmp') as folder, ExitStack() as stack:
            root = Path(folder).resolve()
            project = root / 'project'
            # The installed tree supports the stop operation (every build since 0.8.68 does).
            api = project / '.codex/orchestration/codex_agents/history_api.py'
            api.parent.mkdir(parents=True)
            api.write_text("OPERATIONS = ('service.stop_for_update',)\n")
            state = LearningState(root / 'state')
            directory = root / 'runtime'
            directory.mkdir(mode=0o700)
            directory.chmod(mode)
            stack.callback(directory.chmod, 0o700)
            clone_entry = root / 'clone-a/packages/codex-agents/native-package/.codex/orchestration/project_host.py'
            tail = ['--state-root', str(state.root), '--project-root', str(project)]
            line = [sys.executable, *FLAGS, str(clone_entry), *tail] if argv is None else argv(root, tail)
            scope = ControlScope(project_id='prj_' + '1' * 32, primary_session_id='session', runtime_digest=A,
                                 supervisor_instance_id='instance', supervisor_generation=3)
            row = dict(project_id=scope.project_id, canonical_root=str(project))
            stack.enter_context(mock.patch.object(preflight, '_registry', return_value=(
                row, 17, {scope.project_id: 1} if busy else {})))
            stack.enter_context(mock.patch.object(preflight, '_project_owner', return_value=A))
            stack.enter_context(mock.patch.object(preflight, 'trusted_package',
                                                  return_value=dict(version='0.8.84', digest=A)))
            stack.enter_context(mock.patch.object(preflight, 'release_versions', return_value={A: '0.8.84'}))
            stack.enter_context(mock.patch('codex_agents.project_host_client._hinted_host', return_value=(
                scope, (directory / 'dispatch.sock', directory / 'p.sock'), True)))
            stack.enter_context(mock.patch.object(preflight, '_peer', return_value=4242))
            stack.enter_context(mock.patch.object(preflight, '_lock_held', return_value=False))
            stack.enter_context(mock.patch('codex_agents.takeover_process.foreign_lock_holder', return_value=False))
            stack.enter_context(mock.patch.object(preflight.CollectorClient, '_request',
                                                  side_effect=CollectorError('unavailable')))
            stack.enter_context(mock.patch.object(Kernel, 'identity', lambda kernel, pid: dict(
                uid=os.getuid() if uid is None else uid, argv=list(line), birth='1700000000.000001')))
            stack.enter_context(mock.patch('codex_agents.takeover_process.pin_predecessor',
                                           side_effect=AssertionError('an unproven service is never pinned')))
            stack.enter_context(mock.patch('codex_agents.client_runtime.runtime_directory', return_value=directory))
            yield preflight, state, project, directory

    def refused(self, **options):
        from codex_agents.update_takeover import TakeoverError
        with self.case(**options) as (preflight, state, project, _):
            before = sorted((str(p.relative_to(state.root)), p.read_bytes()) for p in state.root.rglob('*') if p.is_file())
            with self.assertRaises(TakeoverError) as caught:
                preflight.read_plan(state, project)
            after = sorted((str(p.relative_to(state.root)), p.read_bytes()) for p in state.root.rglob('*') if p.is_file())
            self.assertEqual(before, after, 'a refusal writes nothing')
            return caught.exception

    @requirements('DUPD1-U2', why_not_scenario=WHY)
    def test_idle_service_started_from_a_source_clone_is_planned_for_its_own_stop_operation(self):
        with self.case() as (preflight, state, project, directory):
            plan = preflight.read_plan(state, project)
            self.assertTrue(plan['needed'])
            self.assertEqual('idle', plan['report']['service'])
            self.assertEqual('stop_op', plan['report']['service_stop'])
            old = plan['intent']['predecessor_service']
            self.assertEqual((True, 'stop_op', 4242), (old['stop_op'], old['service_stop'], old['pid']))
            self.assertEqual('1700000000.000001', old['birth'])
            self.assertEqual(str(directory / 'p.sock'), old['project_endpoint'])
            self.assertEqual(3, old['service_generation'])

    @requirements('DUPD1-U2', why_not_scenario=WHY)
    def test_the_planned_idle_stop_is_journaled_in_the_existing_vocabulary(self):
        from codex_agents.takeover_journal import TakeoverJournal, validate
        with self.case() as (preflight, state, project, _):
            plan = preflight.read_plan(state, project)
            document = TakeoverJournal(state.root).create(plan['intent'], [])
            validate(document)
            service = TakeoverJournal(state.root).read()['predecessor_service']
            self.assertEqual('stop_op', service['service_stop'])
            self.assertEqual(4242, service['pid'])

    @requirements('DUPD1-U2', why_not_scenario=WHY)
    def test_idle_service_from_a_source_clone_is_stopped_through_its_endpoint_with_no_signal(self):
        from codex_agents.takeover_owner import OwnerOperations
        with self.case() as (preflight, state, project, directory):
            plan = preflight.read_plan(state, project)
            ops = OwnerOperations(state, Path('/cli'), project, lambda: plan['intent'])
            journal = dict(plan['intent'], project_id='prj_' + '1' * 32)
            with mock.patch('codex_agents.client_runtime.enroll_clients') as enrolled, \
                    mock.patch('codex_agents.history_api.HistoryClient._call', return_value={'stopping': True}) as call, \
                    mock.patch('codex_agents.takeover_owner.require_free_locks'), \
                    mock.patch('codex_agents.takeover_owner.pin_predecessor',
                               side_effect=AssertionError('idle service pinned for a signal')), \
                    mock.patch('os.kill', side_effect=AssertionError('idle service signalled')), \
                    mock.patch('os.killpg', side_effect=AssertionError('idle group signalled')):
                ops.stop_service(journal)
            call.assert_called_once_with('service.stop_for_update', 'update-stop', {})
            self.assertEqual((directory / 'p.sock',), enrolled.call_args.args[3])

    @requirements('DUPD1-U2', why_not_scenario=WHY)
    def test_busy_service_from_a_source_clone_keeps_the_strict_refusal(self):
        error = self.refused(busy=True)
        self.assertEqual('predecessor_unproven', error.code)
        self.assertIn('When that run ends', str(error))

    @requirements('DUPD1-U2', why_not_scenario=WHY)
    def test_a_launch_line_for_another_project_still_refuses(self):
        def other_project(root, tail):
            entry = str(root / 'clone-a/.codex/orchestration/project_host.py')
            return [sys.executable, *FLAGS, entry, *tail[:3], str(root / 'other-project')]

        def other_state(root, tail):
            entry = str(root / 'clone-a/.codex/orchestration/project_host.py')
            return [sys.executable, *FLAGS, entry, tail[0], str(root / 'other-state'), *tail[2:]]
        for line in (other_project, other_state):
            with self.subTest(line=line.__name__):
                self.assertEqual('predecessor_unproven', self.refused(argv=line).code)

    @requirements('DUPD1-U2', why_not_scenario=WHY)
    def test_a_launch_line_that_is_not_a_service_entry_still_refuses(self):
        for program in (['-c', 'import os'], ['/tmp/.e2e-bin/boot.py'], ['/tmp/elsewhere/project_host.py'],
                        ['-m', 'project_host']):
            with self.subTest(program=program):
                # The tail names this state and project; the program is not a .codex/orchestration service entry.
                error = self.refused(argv=lambda root, tail, program=program: [sys.executable, *FLAGS, *program, *tail])
                self.assertEqual('predecessor_unproven', error.code)

    @requirements('DUPD1-U2', why_not_scenario=WHY)
    def test_another_users_process_still_refuses(self):
        self.assertEqual('predecessor_unproven', self.refused(uid=os.getuid() + 1).code)

    @requirements('DUPD1-U2', why_not_scenario=WHY)
    def test_an_endpoint_directory_others_can_read_still_refuses(self):
        self.assertEqual('predecessor_unproven', self.refused(mode=0o755).code)


if __name__ == '__main__':
    unittest.main()
