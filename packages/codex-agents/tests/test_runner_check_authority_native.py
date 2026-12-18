"""U20 Stage E: the real protected entry and helper (part b of the runner authority tests; parts c and d are the _b and _c modules).

Part of the split of test_runner_check_authority.py (decisions 490/517/528 precedent): eight real-helper tests start processes and took
most of the module's time; six are here, one each in _native_b and _native_c. Shared helpers stay in test_runner_check_authority.py.
Test bodies are unchanged except that `import subprocess` in released_host_package moved to module scope; the base class is NativeEntryBase.
"""
import fcntl
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests.support import SHORT_TMP
from test_framework import requirements
from tests.test_runner_check_authority import protected_runner_check


class NativeEntryBase(unittest.TestCase):
    def fixture(self):
        from tests.test_dupd1_service_launch import ServiceLaunchTests
        from tests.test_updfix import UpdateCheckTests
        from tests.test_s1_child_launch import isolated_owner_state
        # D1718: the fixtures below start processes, and the spawn guard judges every start by the owner state, which a CI
        # runner lacks: this test holds its own private one (as the S-1 tests do; the guard itself is untouched).
        owner_home = self.enterContext(tempfile.TemporaryDirectory(dir=SHORT_TMP))
        self.enterContext(isolated_owner_state(owner_home))
        owner = ServiceLaunchTests()
        owner.setUp()
        self.addCleanup(owner.doCleanups)
        project = owner.installed()
        ledger = UpdateCheckTests()
        ledger.setUp(pin_runtime=False)
        self.addCleanup(ledger.doCleanups)
        return owner, project, ledger



@requirements('U20-E1', 'U20-E2', 'U20-E3', 'U20-E4', 'GL-STORE-13',
              why_not_scenario='Real protected admission and helper with fake owner account and disabled model loop.')
class NativeEntryTests(NativeEntryBase):
    def test_real_protected_entry_drained_helper_baseline(self):
        owner, project, ledger = self.fixture()
        ledger.fixture.ledger.close()
        self.assertEqual('none open', protected_runner_check(self, owner, project, ledger.fixture.state_root, callsite='handoff'))

    def test_real_protected_entry_populated_window_handoff(self):
        owner, project, ledger = self.fixture()
        ledger.claim()
        ledger.fixture.ledger.close()
        self.assertEqual('open children may be running', protected_runner_check(
            self, owner, project, ledger.fixture.state_root, callsite='window'))
    def test_real_helper_refuses_other_bindings_and_unrelated_caller(self):
        for action in ('state', 'project', 'child', 'unrelated'):
            with self.subTest(action=action):
                owner, project, ledger = self.fixture()
                ledger.fixture.ledger.close()
                self.assertEqual('refused', protected_runner_check(
                    self, owner, project, ledger.fixture.state_root, mode='refuse:' + action))

    def test_unit_read_plan_refuses_unregistered_root_with_live_hint(self):
        from codex_agents.learning_store import LearningState
        from codex_agents.takeover_preflight import read_plan
        from codex_agents.update_takeover import TakeoverError
        owner, project, ledger = self.fixture()
        ledger.fixture.ledger.close()
        with mock.patch('codex_agents.project_host_client._hinted_host', return_value=(object(), (), True)):
            with self.assertRaises(TakeoverError) as caught:
                read_plan(LearningState(ledger.fixture.state_root, create=False), project)
        self.assertEqual('predecessor_unverified', caught.exception.code)

    def released_host_package(self, owner, project, ledger):
        import ast
        import hashlib
        import io
        import tarfile
        from tests.support import REPOSITORY_ROOT
        # Use the shipped catalogue and actual released bytes; never bypass _accepted.
        packed = subprocess.run(['git', '-C', str(REPOSITORY_ROOT.parents[1]), 'archive', '4e18a350',
                                 'packages/codex-agents/native-package'], capture_output=True, timeout=30)
        self.assertEqual(0, packed.returncode, packed.stderr)
        predecessor = owner.base / 'predecessor'
        predecessor.mkdir()
        prefix = 'packages/codex-agents/native-package/'
        files = {}
        with tarfile.open(fileobj=io.BytesIO(packed.stdout)) as archive:
            for member in archive.getmembers():
                if not member.isfile() or not member.name.startswith(prefix):
                    continue
                relative = member.name.removeprefix(prefix)
                if relative in {'VERSION', '.codex/orchestration/install-manifest.json'}:
                    continue
                target = predecessor / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                raw = archive.extractfile(member).read()
                target.write_bytes(raw)
                files[relative] = hashlib.sha256(raw).hexdigest()
        orchestration = predecessor / '.codex/orchestration'
        tree = ast.parse((orchestration / 'codex_agents/runtime_files.py').read_text())
        names = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                     and any(isinstance(target, ast.Name) and target.id == 'RUNTIME_FILES' for target in node.targets))
        hasher = hashlib.sha256()
        for name in names:
            raw, encoded = (orchestration / name).read_bytes(), name.encode()
            hasher.update(len(encoded).to_bytes(4, 'big') + encoded)
            hasher.update(len(raw).to_bytes(8, 'big') + raw)
        digest = hasher.hexdigest()
        catalogue = Path(__file__).parents[1] / 'runtime-releases.json'
        releases = json.loads(catalogue.read_text())
        self.assertEqual(releases['0.8.59'], digest)
        (orchestration / 'install-manifest.json').write_text(json.dumps(
            dict(format=1, version='0.8.59', files=files)))
        local_catalogue = project / 'packages/codex-agents/runtime-releases.json'
        local_catalogue.parent.mkdir(parents=True)
        local_catalogue.write_bytes(catalogue.read_bytes())
        project_id = ledger.fixture.ledger.register_project(project)
        # Disposable registry fixture records the matching predecessor tree and digest.
        ledger.connection.execute('UPDATE projects SET launch_copy=?,launch_digest=? WHERE project_id=?',
                                  (str(predecessor), digest, project_id))
        return project_id, digest

    def live_host_hint_fixture(self, *, registered=False):
        import socket
        from dataclasses import asdict
        from codex_agents.collector_paths import CollectorPaths
        from codex_agents.client_runtime import runtime_hint_path, runtime_directory
        from codex_agents.control_api import ControlScope
        from codex_agents.learning_contracts import keyed_digest
        owner, project, ledger = self.fixture()
        root = ledger.fixture.state_root
        project_id, digest = (self.released_host_package(owner, project, ledger) if registered
                              else (ledger.project, 'f' * 64))
        ledger.fixture.ledger.close()
        state = CollectorPaths(root)
        directory = runtime_directory(state, project)
        directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        endpoints = []
        for name in ('dispatch.sock', 'result.sock'):
            endpoint = directory / name
            sock = self.enterContext(socket.socket(socket.AF_UNIX))
            sock.bind(str(endpoint))
            endpoint.chmod(0o600)
            endpoints.append(str(endpoint))
        lock = self.enterContext((directory / 'host.lock').open('w'))
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        hint = runtime_hint_path(state, project)
        hint.parent.mkdir(mode=0o700, exist_ok=True)
        scope = ControlScope(project_id, 'primary', 'supervisor', 1, digest)
        hint.write_text(json.dumps(dict(schema_version=1,
            project_root_digest=keyed_digest(state.digest_key(), str(project)), scope=asdict(scope),
            dispatch_endpoint=endpoints[0], result_endpoint=endpoints[1])))
        hint.chmod(0o600)
        return owner, project, root

    def test_real_protected_entry_reads_other_version_host_hint(self):
        owner, project, root = self.live_host_hint_fixture(registered=True)
        report = json.loads(protected_runner_check(self, owner, project, root, mode='json'))
        self.assertIs(report['unreadable'], False)
        self.assertIs(report['refused'], False, report)
        self.assertIs(report['would_replace'], True)
        self.assertEqual('0.8.59', report['takeover']['service_version'])

    def test_real_protected_entry_refuses_live_hint_without_registry_row(self):
        for mode in ('unregistered-plan', 'json'):
            with self.subTest(mode=mode):
                owner, project, root = self.live_host_hint_fixture()
                result = protected_runner_check(self, owner, project, root, mode=mode)
                if mode == 'unregistered-plan':
                    self.assertEqual('predecessor_unverified', result)
                else:
                    report = json.loads(result)
                    self.assertIs(report['unreadable'], False)
                    self.assertIs(report['refused'], True, report)
                    self.assertEqual('predecessor_unverified', report['reason'])
                    self.assertIs(report['would_replace'], True)
