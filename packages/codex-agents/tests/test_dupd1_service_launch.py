"""D-UPD-1 U1 and U4 (owner decision 1026).

U1: setup's `learning-start-project-service` runs in the CLONE's CLI (ONE-4), and it started the project service from the
clone's own `project_host.py`. A service started from a source clone cannot be proven by a later update. The service
starts only from the project's verified protected runtime copy. The spawn itself is replaced here by a
recorder (nothing starts); `root:test_e2e_dupd1_upgrade_journey` sees a real start.
U4: docs/troubleshooting.md 'Update hand-over' says what the update does now.
"""
import contextlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests.support import ORCHESTRATION_ROOT, REPOSITORY_ROOT, TEMP_ROOT
from tests.test_host_commands import install_package
from test_framework import requirements

WHY = 'The start decision on disposable state with the spawn replaced by a recorder; the real start is the e2e journey.'


class ServiceLaunchTests(unittest.TestCase):
    def setUp(self):
        from codex_agents.learning_store import LearningState
        folder = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(folder.cleanup)
        self.base = Path(os.path.realpath(folder.name))
        self.home = self.base / 'home'
        self.home.mkdir()
        self.state = LearningState(self.base / 'state')

    @contextlib.contextmanager
    def located(self):
        from codex_agents import host_commands
        with mock.patch.object(host_commands, 'account_home', lambda: self.home), \
                mock.patch.object(host_commands, 'temp_roots', lambda: set()), \
                mock.patch.dict(os.environ, {'HOME': str(self.home)}):
            os.environ.pop('CODEX_HOME', None)
            yield

    def installed(self, name='P'):
        project = install_package(self.base / name).resolve()
        (project / '.git').mkdir()
        return project

    def start(self, orchestration, project):
        """ensure_project_host as the CLI calls it; returns (result, the entries it would have spawned)."""
        from codex_agents import project_host_client
        spawned = []

        def recorder(state, entry, root, serving, timeout, *, report=None):
            spawned.append(Path(entry))
            return True
        with self.located(), mock.patch.object(project_host_client, '_start', recorder):
            result = project_host_client.ensure_project_host(self.state.root, orchestration, project)
        return result, spawned

    @requirements('DUPD1-U1', 'GL-STORE-12', why_not_scenario=WHY)
    def test_a_clone_start_of_an_installed_project_runs_the_installed_copy_not_the_clone(self):
        project = self.installed()
        copy = self.protected(project)
        result, spawned = self.start(ORCHESTRATION_ROOT, project)
        self.assertTrue(result)
        self.assertEqual([copy / '.codex/orchestration/project_host.py'], spawned)
        self.assertFalse(any(ORCHESTRATION_ROOT in entry.parents for entry in spawned))

    @requirements('DUPD1-U1', 'GL-STORE-12', why_not_scenario=WHY)
    def test_a_clone_start_prefers_the_verified_protected_runtime_copy(self):
        from codex_agents import host_commands
        project = self.installed()
        with self.located():
            copy, _ = host_commands.install_runtime_copy(project, {'HOME': str(self.home)})
        result, spawned = self.start(ORCHESTRATION_ROOT, project)
        self.assertTrue(result)
        self.assertEqual([copy / '.codex/orchestration/project_host.py'], spawned)

    @requirements('DUPD1-U1', 'GL-STORE-12', 'HS-WAIT-3', why_not_scenario=WHY)
    def test_a_clone_start_whose_installed_runtime_differs_starts_nothing(self):
        project = self.installed()
        changed = project / '.codex/orchestration/project_host.py'
        changed.write_text(changed.read_text() + '\n# another build\n')
        result, spawned = self.start(ORCHESTRATION_ROOT, project)
        self.assertFalse(result)
        self.assertEqual([], spawned)

    @requirements('DUPD1-U1', 'GL-STORE-12', why_not_scenario=WHY)
    def test_the_projects_own_cli_starts_its_own_installed_entry(self):
        project = self.installed()
        copy = self.protected(project)
        result, spawned = self.start(project / '.codex/orchestration', project)
        self.assertTrue(result)
        self.assertEqual([copy / '.codex/orchestration/project_host.py'], spawned)

    @requirements('DUPD1-U1', 'GL-STORE-12', why_not_scenario=WHY)
    def test_a_tree_with_no_install_keeps_the_given_runtime(self):
        project = self.base / 'bare'
        (project / '.git').mkdir(parents=True)
        result, spawned = self.start(ORCHESTRATION_ROOT, project)
        self.assertFalse(result)
        self.assertEqual([], spawned)


    def protected(self, project):
        from codex_agents import host_commands
        with self.located():
            return host_commands.install_runtime_copy(project, {'HOME': str(self.home)})[0]

    @requirements('GL-STORE-12', why_not_scenario=WHY)
    def test_missing_protected_copy_refuses_even_an_installed_project(self):
        result, spawned = self.start(ORCHESTRATION_ROOT, self.installed())
        self.assertFalse(result)
        self.assertEqual([], spawned)

    @requirements('GL-STORE-12', 'HS-WAIT-3', why_not_scenario=WHY)
    def test_copy_is_pinned_before_verification_and_until_start_returns(self):
        from codex_agents import host_commands, project_host_client
        project = self.installed()
        copy = self.protected(project)
        real = host_commands.launch_target_problem
        observations = []

        def assert_pinned():
            container = host_commands._copy_container(copy)
            try:
                held = host_commands._lock_copy(container, copy.name, exclusive=True)
                if held is not None:
                    os.close(held)
                self.assertIsNone(held, 'verification and launch must hold the shared copy pin')
            finally:
                os.close(container)

        def verify(*args, **kwargs):
            assert_pinned()
            observations.append('verified')
            return real(*args, **kwargs)

        def start(*args, **kwargs):
            assert_pinned()
            observations.append('started')
            # Setup would replace this unregistered copy to change its clone binding.
            # It must fail between the digest check and the actual use of the path.
            helper = copy / '.codex/orchestration/project_host.py'
            before = helper.stat()
            with self.assertRaisesRegex(host_commands.HostCommandError, 'in use'):
                host_commands.install_runtime_copy(project, clone_root=self.base / 'other-clone')
            self.assertEqual(before.st_ino, helper.stat().st_ino)
            return True

        with self.located(), mock.patch.object(host_commands, 'launch_target_problem', verify), \
                mock.patch.object(project_host_client, '_start', start):
            self.assertTrue(project_host_client.ensure_project_host(self.state.root, ORCHESTRATION_ROOT, project))
        self.assertEqual(['verified', 'started'], observations)
        container = host_commands._copy_container(copy)
        try:
            held = host_commands._lock_copy(container, copy.name, exclusive=True)
            self.assertIsNotNone(held, 'launch pin must be released after start returns')
            os.close(held)
        finally:
            os.close(container)

    @requirements('GL-STORE-12', why_not_scenario=WHY)
    def test_service_digest_comes_from_protected_manifest_not_helper_table(self):
        from codex_agents import installed_helpers
        project = self.installed()
        copy = self.protected(project)
        with mock.patch.object(installed_helpers, 'HELPER_DIGESTS', {}):
            result, spawned = self.start(ORCHESTRATION_ROOT, project)
        self.assertTrue(result)
        self.assertEqual([copy / '.codex/orchestration/project_host.py'], spawned)

    @requirements('GL-STORE-12', why_not_scenario=WHY)
    def test_editing_helper_and_its_local_digest_is_refused(self):
        import hashlib
        import json
        from codex_agents import installed_helpers
        project = self.installed()
        copy = self.protected(project)
        helper = copy / '.codex/orchestration/project_host.py'
        helper.write_text(helper.read_text() + '\n# changed together with local digest\n')
        digest = hashlib.sha256(helper.read_bytes()).hexdigest()
        manifest = copy / '.codex/orchestration/install-manifest.json'
        record = json.loads(manifest.read_text())
        record['files']['.codex/orchestration/project_host.py'] = digest
        manifest.write_text(json.dumps(record))
        with mock.patch.object(installed_helpers, 'RUNTIME_ROOT', helper.parent), \
                mock.patch.object(installed_helpers, 'HELPER_DIGESTS', {'project_host.py': digest}):
            result, spawned = self.start(ORCHESTRATION_ROOT, project)
        self.assertFalse(result)
        self.assertEqual([], spawned)

    @requirements('GL-STORE-12', why_not_scenario=WHY)
    def test_group_writable_protected_helper_is_refused(self):
        project = self.installed()
        copy = self.protected(project)
        (copy / '.codex/orchestration/project_host.py').chmod(0o660)
        result, spawned = self.start(ORCHESTRATION_ROOT, project)
        self.assertFalse(result)
        self.assertEqual([], spawned)

class TroubleshootingTests(unittest.TestCase):
    __why_not_scenario__ = 'Documentation text check.'

    def section(self):
        text = (REPOSITORY_ROOT.parents[1] / 'docs/troubleshooting.md').read_text()
        start = text.index('## Update hand-over')
        end = text.find('\n## ', start + 1)
        return ' '.join(text[start:end if end != -1 else len(text)].split())

    @requirements('DUPD1-U4', why_not_scenario='Documentation text check.')
    def test_update_hand_over_says_an_idle_service_is_stopped_through_its_own_endpoint_from_any_clone(self):
        section = self.section()
        self.assertIn('An idle old service is stopped through its own private endpoint', section)
        self.assertIn('from any CoCoLo clone', section)
        self.assertIn('`predecessor_unproven` means a busy old service', section)
        self.assertIn('never from a CoCoLo source clone', section)
        self.assertNotIn('An idle service needs no signal proof: withdrawal of its hint lets it stop.', section)


if __name__ == '__main__':
    unittest.main()
