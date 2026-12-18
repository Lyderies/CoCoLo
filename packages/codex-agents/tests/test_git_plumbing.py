from __future__ import annotations

# ruff: noqa: I001 -- tests.support bootstraps the native package import path.

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.support import BUNDLE_ROOT, TEMP_ROOT
from tests.learning_support import assignment, routing_fields
from test_framework import requirements

from codex_agents import git_plumbing, host_paths
from codex_agents.bridge import BridgeRefused, export_committed_paths
from codex_agents.contracts import ContractError
from codex_agents.host_commands import PYTHON_FLAGS
from codex_agents.learning_engine import (
    _committed_and_clean,
    load_operational_check_configuration,
)
from codex_agents.learning_store import PACKAGE_VERSION

GIT_SETUP = {
    **os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
}


def git(root: Path, *arguments: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(root), *arguments], env=GIT_SETUP, capture_output=True,
        stdin=subprocess.DEVNULL, check=check, timeout=60,
    )


def write_checks(root: Path) -> None:
    script = root / "qa-check"
    script.write_text(f"#!{sys.executable}\nraise SystemExit(0)\n")
    script.chmod(0o700)
    check = {
        "check_id": "tests", "driver": "python-wrapper", "argv": ["./qa-check"],
        "executable_sha256": hashlib.sha256(script.read_bytes()).hexdigest(),
        "interpreter_sha256": hashlib.sha256(
            Path(sys.executable).resolve().read_bytes()
        ).hexdigest(),
        "runtime_tree": None, "timeout_seconds": 5,
    }
    (root / ".codex" / "orchestration" / "operational-checks.json").write_text(json.dumps({
        "version": 1, "deterministic_checks": [check],
        "security_checks": [{**check, "check_id": "security"}],
    }))


class HostileOwnRepositoryTests(unittest.TestCase):
    """The installed project's own git configuration names programs; none may run.

    Trust checks reached from the allowlisted commands use plumbing only, so an
    fsmonitor, clean and smudge filters, textconv, an external diff, a pager and
    hooks configured in the repository never execute, while a modified file is
    still detected.
    """

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.project = self.base / "project"
        shutil.copytree(
            BUNDLE_ROOT, self.project,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
        )
        orchestration = self.project / ".codex" / "orchestration"
        (orchestration / "install-manifest.json").write_text(
            json.dumps({"format": 1, "version": PACKAGE_VERSION, "files": {}})
        )
        (orchestration / "project-agent-routing.json").write_text(
            json.dumps({"version": 1, "roles": {}, "verifiers": {}})
        )
        write_checks(self.project)
        (self.project / "docs").mkdir()
        (self.project / "docs" / "readme.txt").write_text("hello\n")
        (self.project / ".gitattributes").write_text("* filter=hostile diff=hostile\n")
        git(self.project, "init", "-q")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-qm", "install")
        # Arm the repository's own configuration after the commit.
        self.marker = self.base / "hostile-ran"
        hostile = self.base / "hostile.sh"
        hostile.write_text(f'#!/bin/sh\necho "$0 $*" >> "{self.marker}"\ncat\nexit 0\n')
        hostile.chmod(0o755)
        for key, value in (
            ("core.fsmonitor", str(hostile)),
            ("filter.hostile.clean", str(hostile)),
            ("filter.hostile.smudge", str(hostile)),
            ("diff.external", str(hostile)),
            ("diff.hostile.textconv", str(hostile)),
            ("core.pager", str(hostile)),
        ):
            git(self.project, "config", key, value)
        hooks = self.project / ".git" / "hooks"
        for name in ("post-index-change", "reference-transaction", "post-checkout"):
            (hooks / name).write_text(f'#!/bin/sh\necho hook >> "{self.marker}"\n')
            (hooks / name).chmod(0o755)
        # The traps are live for ordinary git use.
        (self.project / "docs" / "readme.txt").write_text("changed\n")
        git(self.project, "status", "--porcelain", check=False)
        git(self.project, "diff", check=False)
        (self.project / "docs" / "readme.txt").write_text("hello\n")
        self.assertTrue(self.marker.exists(), "the hostile repository is not armed")
        self.marker.unlink()
        self.executable = git_plumbing.git_executable()
        self.home = self.base / "home"
        # A1: an owner route needs an existing trusted authority, even with no admissions.
        (self.home / ".local/state/codex-agents").mkdir(mode=0o700, parents=True)
        self.env = {
            **os.environ, "HOME": str(self.home),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"),
        }

    def assert_never_ran(self) -> None:
        self.assertFalse(
            self.marker.exists(),
            self.marker.read_text() if self.marker.exists() else "",
        )

    def run_prefix(self, *arguments: str) -> subprocess.CompletedProcess:
        """Run the installed CLI the way the rule does (this Python, its isolation flags)."""

        cli = self.project / ".codex" / "orchestration" / "cli.py"
        return subprocess.run(
            [sys.executable, *PYTHON_FLAGS, cli, *arguments], capture_output=True, text=True,
            env=self.env, stdin=subprocess.DEVNULL, check=False,
        )

    def test_trust_paths_never_run_repository_helpers(self) -> None:
        task = self.base / "task.json"
        task.write_text(json.dumps({
            "id": "task-1", "objective": "Read one fixture", "family": "research",
            "complexity": "low", "risk": "low", **routing_fields(),
            "meaningful": True, "deterministic_validation": True,
            "independent_parts": 1, "parallel_safe": False, "failed_attempts": 0,
            "failure_events": [],
        }))
        assigned = self.base / "assignment.json"
        assigned.write_text(json.dumps(assignment()))
        grant = self.base / "grant.json"
        grant.write_text(json.dumps({"version": 1}))
        result = self.base / "result.json"
        result.write_text("{}")
        context = ("--task", str(task), "--assignment", str(assigned),
                   "--parent-grant", str(grant), "--project-root", str(self.project))
        for arguments in (
            ("validate",),
            ("inventory",),
            ("route", "--task", str(task)),
            ("learning-route", "--task", str(task), "--project-root", str(self.project)),
            ("validate-assignment", *context),
            ("result-preflight", *context),
            ("validate-result", *context, "--result", str(result)),
        ):
            with self.subTest(command=arguments[0]):
                completed = self.run_prefix(*arguments)
                self.assertTrue(completed.stdout.startswith("{"), completed.stderr)
                self.assertIsInstance(json.loads(completed.stdout), dict)
                self.assert_never_ran()
        subcommands: list[str] = []
        real_run = subprocess.run
        real_popen = subprocess.Popen

        def recording(argv, **options):
            if argv[0] == self.executable:
                subcommands.append(argv[3 + len(git_plumbing.GIT_OPTIONS) + 2])
            return real_run(argv, **options)

        def recording_popen(argv, **options):
            if argv[0] == self.executable:
                subcommands.append(argv[3 + len(git_plumbing.GIT_OPTIONS) + 2])
            return real_popen(argv, **options)

        with mock.patch.object(git_plumbing.subprocess, "run", recording), \
                mock.patch.object(git_plumbing.subprocess, "Popen", recording_popen):
            load_operational_check_configuration(self.project)
            export = self.base / "export"
            export.mkdir()
            self.assertEqual(1, export_committed_paths(self.project, ["docs"], export))
        self.assertEqual("hello\n", (export / "docs" / "readme.txt").read_text())
        self.assertLessEqual(set(subcommands), {"rev-parse", "ls-tree", "cat-file", "config"})
        self.assertLessEqual({"ls-tree", "cat-file"}, set(subcommands))
        self.assert_never_ran()

    def installed_lifecycle(self, phase):
        """Persist state via installed owner APIs; each CLI gets a fresh interpreter."""
        orchestration = self.project / '.codex/orchestration'
        state = self.home / '.local/state/codex-agents'
        session = 'u16-installed-lifecycle'
        # The workspace planner excludes provider-home names. Preserve the installed
        # owner files around its walk, as in the existing owner lifecycle fixture.
        setup = r"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from codex_agents import child_launch, git_admission, host_paths, login_store
project, base = Path(sys.argv[2]), Path(sys.argv[3])
state = host_paths.default_state_root()
saved = base / 'saved-install'
saved.mkdir()
for item in project.iterdir():
    if item.name in login_store._SECRET_DESCENDANTS:
        item.rename(saved / item.name)
try:
    git_admission.record_workspace(state, login_store.workspace_plan(
        project, workspace_base=base, state_root=state))
finally:
    for item in saved.iterdir():
        item.rename(project / item.name)
child_launch.register_runner_session('u16-installed-lifecycle', 'fixture-project')
if sys.argv[4] == 'ended':
    child_launch.end_runner_session('u16-installed-lifecycle')
print(json.dumps({'state': str(state), 'active': child_launch.runner_session_active(), 'pid': os.getpid()}))
"""
        prepared = subprocess.run(
            [sys.executable, *PYTHON_FLAGS, '-c', setup, str(orchestration),
             str(self.project), str(self.base), phase],
            env=self.env, capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(0, prepared.returncode, prepared.stderr)
        observed = json.loads(prepared.stdout)
        self.assertEqual(str(state), observed['state'])
        self.assertNotEqual(os.getpid(), observed['pid'])
        if phase == 'ended':
            self.assertIsNone(observed['active'])
        else:
            self.assertEqual('session ' + session, observed['active'].split(',', 1)[0])
            self.assertIn('project fixture-project, record ', observed['active'])
            self.assertIn('use orch release-custody', observed['active'])
        record = state / 'runner-sessions' / (session + '.json')
        self.assertEqual(phase != 'ended', record.exists())
        if record.exists():
            self.assertEqual(session, json.loads(record.read_text())['session'])
            self.assertEqual(0o600, record.stat().st_mode & 0o777)
        admission = state / 'git-admissions.json'
        history = admission.read_bytes()
        self.assertIn(str(self.project), history.decode())
        self.assertIn(str(self.project / '.git'), history.decode())
        task = self.base / 'lifecycle-task.json'
        task.write_text(json.dumps({
            'id': 'task-1', 'objective': 'Read one fixture', 'family': 'research',
            'complexity': 'low', 'risk': 'low', **routing_fields(),
            'meaningful': True, 'deterministic_validation': True,
            'independent_parts': 1, 'parallel_safe': False, 'failed_attempts': 0,
            'failure_events': [],
        }))
        assigned, grant, result = (self.base / name for name in ('assignment.json', 'grant.json', 'result.json'))
        assigned.write_text(json.dumps(assignment()))
        grant.write_text(json.dumps({'version': 1}))
        result.write_text('{}')
        context = ('--task', str(task), '--assignment', str(assigned),
                   '--parent-grant', str(grant), '--project-root', str(self.project))
        commands = (
            ('validate',), ('route', '--task', str(task)),
            ('learning-route', '--task', str(task), '--project-root', str(self.project)),
            ('validate-assignment', *context), ('result-preflight', *context),
            ('validate-result', *context, '--result', str(result)),
        )
        if phase == 'unresolved':
            # Real owner-root resolution must fail; no patched lookup or fallback HOME.
            self.env['XDG_STATE_HOME'] = str(self.base / 'unresolved-owner-root')
        for arguments in commands:
            with self.subTest(phase=phase, command=arguments[0]):
                completed = self.run_prefix(*arguments)
                if phase == 'unresolved':
                    self.assertNotEqual(0, completed.returncode)
                    self.assertFalse(json.loads(completed.stdout)['ready'])
                    self.assertRegex(completed.stdout + completed.stderr,
                                     'git admission authority.*unresolved|XDG_STATE_HOME')
                    self.assertNotIn('Traceback', completed.stderr)
                else:
                    self.assertTrue(completed.stdout.startswith('{'), completed.stderr)
                    payload = json.loads(completed.stdout)
                    self.assertIsInstance(payload, dict)
                    self.assertNotIn('git admission', completed.stdout + completed.stderr)
                    self.assertNotIn('Traceback', completed.stderr)
                self.assert_never_ran()
                self.assertEqual(history, admission.read_bytes())
                self.assertEqual(phase != 'ended', record.exists())
        self.assertEqual([], list(self.project.rglob('__pycache__')))

    @requirements('GL-STORE-9', why_not_scenario='Installed CLI process and real persisted-state integration; no scenario harness.')
    def test_C2_installed_cli_active_persisted_session(self):
        self.assertTrue(callable(getattr(self, 'installed_lifecycle', None)),
                        'installed CLI persisted lifecycle driver is missing')
        self.installed_lifecycle('active')

    @requirements('GL-STORE-9', why_not_scenario='Installed CLI process and real persisted-state integration; no scenario harness.')
    def test_C2_installed_cli_after_persisted_teardown(self):
        self.assertTrue(callable(getattr(self, 'installed_lifecycle', None)),
                        'installed CLI persisted lifecycle driver is missing')
        self.installed_lifecycle('ended')

    @requirements('GL-STORE-9', why_not_scenario='Installed CLI process and real persisted-state integration; no scenario harness.')
    def test_C2_installed_cli_unresolved_owner_root_refuses(self):
        self.assertTrue(callable(getattr(self, 'installed_lifecycle', None)),
                        'installed CLI persisted lifecycle driver is missing')
        self.installed_lifecycle('unresolved')

    def test_modified_files_are_still_detected(self) -> None:
        config = self.project / ".codex" / "orchestration" / "operational-checks.json"
        script = self.project / "qa-check"
        original_config, original_script = config.read_bytes(), script.read_bytes()
        config.write_bytes(original_config + b" ")
        with self.assertRaisesRegex(ContractError, "not committed and clean"):
            load_operational_check_configuration(self.project)
        config.write_bytes(original_config)
        load_operational_check_configuration(self.project)
        script.write_bytes(original_script + b"# changed\n")
        with self.assertRaises(ContractError):
            load_operational_check_configuration(self.project)
        script.write_bytes(original_script)
        load_operational_check_configuration(self.project)
        # The executable comparison itself: bytes, mode and presence in the commit.
        commit = git(self.project, "rev-parse", "HEAD").stdout.decode().strip()

        def clean(relative: str = "qa-check") -> bool:
            return _committed_and_clean(self.executable, self.project, commit, relative)

        self.assertTrue(clean())
        script.write_bytes(original_script + b"# changed\n")
        self.assertFalse(clean())
        script.write_bytes(original_script)
        script.chmod(0o600)
        self.assertFalse(clean())
        script.chmod(0o700)
        self.assertTrue(clean())
        (self.project / "untracked").write_text("x\n")
        self.assertFalse(clean("untracked"))
        self.assertFalse(clean("docs"))
        link = self.project / "linked-check"
        link.symlink_to(script)
        self.assertFalse(clean("linked-check"))
        self.assert_never_ran()


class RepositoryLayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.executable = git_plumbing.git_executable()

    def commit(self, root: Path) -> None:
        (root / "file").write_text("x\n")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "init")

    def test_a_plain_repository_is_trusted(self) -> None:
        root = self.base / "plain"
        git(self.base, "init", "-q", str(root))
        self.assertIsNone(git_plumbing.repository_layout_problem(self.executable, root))

    def test_a_git_directory_inside_the_working_tree_is_refused(self) -> None:
        root = self.base / "separated"
        root.mkdir()
        git(root, "init", "-q", "--separate-git-dir", str(root / "inner-git"))
        self.assertEqual(
            "the project repository lies inside its working tree",
            git_plumbing.repository_layout_problem(self.executable, root),
        )
        write_dir = root / ".codex" / "orchestration"
        write_dir.mkdir(parents=True)
        write_checks(root)
        self.commit(root)
        with self.assertRaisesRegex(ContractError, "not committed and clean"):
            load_operational_check_configuration(root)
        with self.assertRaisesRegex(BridgeRefused, "cannot be trusted"):
            export_committed_paths(root, ["file"], self.base / "out")

    def test_a_worktree_whose_shared_repository_is_temporary_is_refused(self) -> None:
        main = self.base / "writable" / "main"
        main.mkdir(parents=True)
        git(main, "init", "-q")
        (main / ".codex" / "orchestration").mkdir(parents=True)
        write_checks(main)
        self.commit(main)
        worktree = self.base / "owner" / "worktree"
        worktree.parent.mkdir()
        git(main, "worktree", "add", "-q", str(worktree))
        marker = self.base / "fsmonitor-ran"
        hook = self.base / "fsmonitor.sh"
        hook.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 1\n')
        hook.chmod(0o755)
        git(main, "config", "core.fsmonitor", str(hook))
        # Only the shared repository's directory counts as temporary here.
        temporary = {Path(os.path.realpath(self.base / "writable"))}
        with mock.patch.object(git_plumbing, "temp_roots", return_value=temporary):
            self.assertEqual(
                "the project repository lies in a temporary directory",
                git_plumbing.repository_layout_problem(self.executable, worktree),
            )
            with self.assertRaisesRegex(ContractError, "not committed and clean"):
                load_operational_check_configuration(worktree)
            # A project inside the same temporary directory is wholly writable
            # anyway, so its own layout is not refused for that reason.
            self.assertIsNone(git_plumbing.repository_layout_problem(self.executable, main))
        self.assertFalse(marker.exists())

    def test_a_partial_clone_never_fetches_through_a_planted_transport(self) -> None:
        source = self.base / "source"
        git(self.base, "init", "-q", str(source))
        (source / "big.txt").write_text("needed later\n")
        self.commit(source)
        git(source, "config", "uploadpack.allowFilter", "true")
        clone = self.base / "partial"
        git(self.base, "clone", "-q", "--filter=blob:none", "--no-checkout",
            f"file://{source}", str(clone))
        blob = git(source, "rev-parse", "HEAD:big.txt").stdout.decode().strip()
        # The origin goes away, and a file the protected configuration includes,
        # which a sandboxed session could write, names a promisor remote whose
        # ext:: transport runs a payload.
        source.rename(self.base / "source-gone")
        marker = self.base / "payload-ran"
        payload = self.base / "payload.sh"
        payload.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 1\n')
        payload.chmod(0o755)
        writable = self.base / "writable.inc"
        writable.write_text(
            f'[remote "planted"]\n\turl = ext::{payload} %G\n\tpromisor = true\n'
            '[protocol "ext"]\n\tallow = always\n'
        )
        git(clone, "config", "include.path", str(writable))
        git(clone, "cat-file", "blob", blob, check=False)
        if not marker.exists():
            self.skipTest("this git does not lazily fetch from the planted remote")
        marker.unlink()
        self.assertEqual(
            "the project repository is a partial clone or names a promisor remote",
            git_plumbing.repository_layout_problem(self.executable, clone),
        )
        # Even reading the missing object directly, no transport may run, and the
        # empty protocol list alone suffices on a git without GIT_NO_LAZY_FETCH.
        git_plumbing.run_git(self.executable, clone, "cat-file", "blob", blob)
        without_lazy_switch = {
            key: value for key, value in git_plumbing.GIT_ENVIRONMENT.items()
            if key != "GIT_NO_LAZY_FETCH"
        }
        with mock.patch.object(git_plumbing, "GIT_ENVIRONMENT", without_lazy_switch):
            git_plumbing.run_git(self.executable, clone, "cat-file", "blob", blob)
        with self.assertRaisesRegex(BridgeRefused, "cannot be trusted"):
            export_committed_paths(clone, ["big.txt"], self.base / "out")
        self.assertFalse(marker.exists())

    def test_every_call_disables_repository_helpers(self) -> None:
        options = " ".join(git_plumbing.GIT_OPTIONS)
        for setting in ("core.fsmonitor=false", "core.hooksPath=/dev/null"):
            self.assertIn(setting, options)
        for flag in ("--no-pager", "--no-optional-locks"):
            self.assertIn(flag, git_plumbing.GIT_OPTIONS)
        self.assertEqual("1", git_plumbing.GIT_ENVIRONMENT["GIT_CONFIG_NOSYSTEM"])
        self.assertEqual("/dev/null", git_plumbing.GIT_ENVIRONMENT["GIT_CONFIG_GLOBAL"])
        self.assertEqual("0", git_plumbing.GIT_ENVIRONMENT["GIT_TERMINAL_PROMPT"])
        self.assertEqual("", git_plumbing.GIT_ENVIRONMENT["GIT_ALLOW_PROTOCOL"])
        self.assertEqual("1", git_plumbing.GIT_ENVIRONMENT["GIT_NO_LAZY_FETCH"])
        modules = sorted((BUNDLE_ROOT / ".codex" / "orchestration" / "codex_agents").glob("*.py"))
        pattern = r"(?:run_git\(|_git\(|\brun\(\[)[^)]*?\"([a-z-]+)\""
        # Every git call in the runtime is plumbing that reads refs and objects, except
        # hardened_git (M3-16, M3-17), whose writing plumbing its own allow-list confines to
        # COCOLO's private object store (tests.test_hardened_git proves it), and write_merge
        # (M3-21), whose calls all go through hardened_git and only read: a raw tree comparison,
        # attributes from a tree, and the index's skip-worktree flags (tests.test_write_merge).
        special = ("hardened_git.py", "write_merge.py")
        source = "".join(path.read_text() for path in modules if path.name not in special)
        calls = re.findall(pattern, source)
        self.assertTrue(calls)
        self.assertLessEqual(set(calls), {"rev-parse", "ls-tree", "cat-file", "config"})
        merge = (modules[0].parent / "write_merge.py").read_text()
        self.assertNotIn("run_git(", merge)
        self.assertNotIn("subprocess.run(", merge)
        merge_calls = re.findall(pattern, merge)
        self.assertTrue(merge_calls)
        self.assertLessEqual(set(merge_calls), {"rev-parse", "config", "cat-file", "diff-tree", "check-attr", "ls-files"})
        hardened = re.findall(pattern, (modules[0].parent / "hardened_git.py").read_text())
        self.assertTrue(hardened)
        self.assertLessEqual(set(hardened), {
            "version", "rev-parse", "ls-tree", "cat-file", "config", "read-tree", "apply", "write-tree",
        })
        self.assertNotIn('"git", "-C"', source)


class GitExecutableTests(unittest.TestCase):
    """The git that trust checks run is a real binary at a fixed, trusted location."""

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        # The stand-in binaries' folder counts as an installation folder here.
        roots = mock.patch.object(
            host_paths, "TRUSTED_INSTALL_ROOTS",
            (*host_paths.TRUSTED_INSTALL_ROOTS, os.path.realpath(self.base)),
        )
        roots.start()
        self.addCleanup(roots.stop)

    def resolve_git(self, **options):
        # These cases change installation trust/candidates within one process.
        # Each represents a fresh process; the production pin is intentionally stable.
        git_plumbing._trusted_git_candidates.cache_clear()
        self.addCleanup(git_plumbing._trusted_git_candidates.cache_clear)
        return git_plumbing.git_executable(**options)

    def fake_git(self, name: str) -> str:
        path = self.base / name / "git"
        path.parent.mkdir()
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(0o755)
        return str(path)

    def test_the_resolved_git_is_real_and_trusted(self) -> None:
        executable = self.resolve_git()
        if executable is None:
            self.skipTest("no trusted git binary on this machine")
        self.assertEqual(os.path.realpath(executable), executable)
        self.assertIsNone(host_paths.executable_location_problem(
            Path(executable), list(git_plumbing.temp_roots())
        ))
        if sys.platform == "darwin":
            # /usr/bin/git is an xcrun shim whose lookup cache sits in $TMPDIR.
            self.assertNotEqual("/usr/bin", os.path.dirname(executable))
            self.assertNotIn("/usr/bin/git", git_plumbing.git_candidates())
        else:
            self.assertEqual(("/usr/bin/git",), git_plumbing.git_candidates())

    def test_candidates_in_temporary_or_shim_locations_are_refused(self) -> None:
        temporary = self.fake_git("temporary")
        with mock.patch.object(git_plumbing, "git_candidates", lambda: (temporary,)):
            self.assertIsNone(self.resolve_git())
        trusted = self.fake_git("trusted")
        with mock.patch.object(git_plumbing, "git_candidates", lambda: (temporary, trusted)), \
                mock.patch.object(
                    git_plumbing, "temp_roots", lambda: {Path(temporary).parent}
                ):
            self.assertEqual(trusted, self.resolve_git())
        # A symlink to a trusted binary is pinned as the binary itself.
        link = self.base / "link-git"
        link.symlink_to(trusted)
        with mock.patch.object(git_plumbing, "git_candidates", lambda: (str(link),)), \
                mock.patch.object(git_plumbing, "temp_roots", lambda: set()):
            self.assertEqual(trusted, self.resolve_git())
        if sys.platform == "darwin":
            with mock.patch.object(git_plumbing, "git_candidates", lambda: ("/usr/bin/git",)):
                self.assertIsNone(self.resolve_git())
        # Outside every trusted installation folder (a sibling of a workspace), never.
        with mock.patch.object(git_plumbing, "git_candidates", lambda: (trusted,)), \
                mock.patch.object(git_plumbing, "temp_roots", lambda: set()), \
                mock.patch.object(host_paths, "TRUSTED_INSTALL_ROOTS", ("/usr/bin",)):
            self.assertIsNone(self.resolve_git())
        # A git inside the repository it would inspect is never run.
        with mock.patch.object(git_plumbing, "git_candidates", lambda: (trusted,)), \
                mock.patch.object(git_plumbing, "temp_roots", lambda: set()):
            self.assertEqual(trusted, self.resolve_git())
            self.assertIsNone(
                self.resolve_git(untrusted=[Path(trusted).parent.parent])
            )

    def test_the_developer_directory_comes_from_the_root_owned_link(self) -> None:
        with mock.patch.object(git_plumbing, "sys") as fake_sys, \
                mock.patch.object(git_plumbing, "_developer_directory", lambda: "/opt/dev"):
            fake_sys.platform = "darwin"
            candidates = git_plumbing.git_candidates()
        self.assertEqual("/Library/Developer/CommandLineTools/usr/bin/git", candidates[0])
        self.assertEqual("/opt/dev/usr/bin/git", candidates[1])
        with mock.patch.object(git_plumbing, "sys") as fake_sys, \
                mock.patch.object(git_plumbing, "_developer_directory", lambda: None):
            fake_sys.platform = "darwin"
            self.assertFalse(
                any("{" in item for item in git_plumbing.git_candidates())
            )
        link = self.base / "xcode_select_link"
        link.symlink_to("/opt/dev")
        # A link this user owns is not xcode-select's.
        with mock.patch.object(git_plumbing, "XCODE_SELECT_LINK", str(link)):
            self.assertIsNone(git_plumbing._developer_directory())

    def test_xcrun_shims_skip_their_cache(self) -> None:
        self.assertEqual("1", git_plumbing.GIT_ENVIRONMENT["xcrun_nocache"])


if __name__ == "__main__":
    unittest.main()
