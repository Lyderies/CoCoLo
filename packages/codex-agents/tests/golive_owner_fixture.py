"""Owner-only setup, then child-written ordinary files; never enables a runner."""
import json
import shlex

from tests.support import ORCHESTRATION_ROOT
from tests.merge_library_support import Fixture, git, put
from tests.test_git_plumbing import write_checks
from codex_agents import git_admission, git_plumbing, login_store, routing


class OwnerFixture:
    def __init__(self, test):
        self.merge = Fixture()
        test.addCleanup(self.merge.close)
        self.base = self.merge.root.resolve()
        self.root = self.merge.project.resolve()
        self.state = self.base / 'admission'
        self.state.mkdir(mode=0o700)
        config = self.root / '.codex/orchestration'
        config.mkdir(parents=True)
        agents = self.root / '.codex/agents'
        agents.mkdir()
        for name in ('owner_worker', 'owner_reviewer'):
            (agents / (name + '.toml')).write_text(
                f'name = "{name}"\ndescription = "Owner role"\nsandbox_mode = "workspace-write"\n'
                'developer_instructions = "Complete the bounded assignment."\nmcp_servers = []\nskills = []\n')
        (config / 'project-agent-routing.json').write_text(json.dumps({
            'version': 1, 'roles': {'coding': 'owner_worker'}, 'verifiers': {'coding': 'owner_reviewer'}}))
        write_checks(self.root)
        self.checks = json.loads((config / 'operational-checks.json').read_text())
        self.checks.pop('version')
        git(self.root, 'add', '.codex', 'qa-check')
        git(self.root, 'commit', '-qm', 'owner configuration')
        self.head = git(self.root, 'rev-parse', 'HEAD').decode().strip()
        self.branch = git(self.root, 'branch', '--show-current').decode().strip()
        self.commit_ms = int(git(self.root, 'show', '-s', '--format=%ct', 'HEAD')) * 1000
        test.assertGreater(self.commit_ms, 0)
        self.merge.base = self.head
        self.batches = {active: self.merge.batch({'a.txt': b'ONE\ntwo\nthree\n'}, child=str(active))
                        for active in (True, False)}
        self.patch = b'diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1,3 +1,3 @@\n-one\n+ONE\n two\n three\n'
        self.executable = git_plumbing.git_executable()
        test.assertIsNotNone(self.executable)
        self.policy = routing.load_policy(ORCHESTRATION_ROOT / 'config/routing-policy.json')
        # The owner defines executable helpers before metadata is admitted read-only.
        self.sentinels = {name: self.base / ('ran-' + name)
                          for name in ('filter', 'textconv', 'merge', 'fsmonitor', 'hook')}
        for name, sentinel in self.sentinels.items():
            put(self.root / ('helper-' + name),
                ('#!/bin/sh\ntouch ' + shlex.quote(str(sentinel)) + '\nexit 0\n').encode(), 0o755)
        hooks = self.root / '.git/hooks'
        for name in ('post-index-change', 'reference-transaction', 'post-checkout'):
            put(hooks / name, ('#!/bin/sh\ntouch ' + shlex.quote(str(self.sentinels['hook'])) + '\n').encode(), 0o755)
        with (self.root / '.git/config').open('a') as out:
            out.write('[core]\nfsmonitor = ./helper-fsmonitor\n'
                      '[filter "planted"]\nclean = ./helper-filter\nsmudge = ./helper-filter\n'
                      '[diff "planted"]\ntextconv = ./helper-textconv\n'
                      '[merge "planted"]\ndriver = ./helper-merge %O %A %B\n')
        # Workspace planning excludes provider-home names. Restore these ordinary
        # committed fixture files after first admission, before the test session.
        saved = self.base / 'saved-project-config'
        (self.root / '.codex').rename(saved)
        git_admission.record_workspace(self.state, login_store.workspace_plan(
            self.root, workspace_base=self.base, state_root=self.state))
        saved.rename(self.root / '.codex')
        # Distinct valid dirty values cannot pass as committed output or defaults.
        (config / 'project-agent-routing.json').write_text(json.dumps({
            'version': 1, 'roles': {'coding': 'owner_reviewer'}, 'verifiers': {'coding': 'owner_worker'}}))
        dirty_checks = {'version': 1, **{group: [{**check, 'timeout_seconds': 9, 'check_id': 'dirty-' + check['check_id']}
                                               for check in checks] for group, checks in self.checks.items()}}
        (config / 'operational-checks.json').write_text(json.dumps(dirty_checks))
        # Merge targets must be conversion-free by their existing contract. The child
        # selects helpers on an unrelated file and dirties ordinary workspace content.
        put(self.root / '.gitattributes', b'decoy.txt filter=planted diff=planted merge=planted\n')
        put(self.root / 'decoy.txt', b'child-selected helpers\n')
        put(self.root / 'child-note.txt', b'child touched this workspace\n')
        self.assert_no_helpers(test)

    def reset_target(self, data=b'one\ntwo\nthree\n'):
        put(self.root / 'a.txt', data)

    def assert_no_helpers(self, test):
        for name, sentinel in self.sentinels.items():
            test.assertFalse(sentinel.exists(), name + ' helper executed')
