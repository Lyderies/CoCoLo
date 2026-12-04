"""Dependency selection witnesses using synthetic maps, Git replies and coverage data."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import parallel_tests as runner  # noqa: E402
import test_affected as dependencies  # noqa: E402


class AffectedTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.commit, self.base = 'a' * 40, 'b' * 40
        self.helper = 'packages/codex-agents/native-package/.codex/orchestration/codex_agents/result_persistence.py'
        self.holds = 'codex:tests.test_project_holds_schema'
        self.context = 'codex:tests.test_record_context'
        self.other = 'root:test_other'
        self.sources = {self.holds: 'packages/codex-agents/tests/test_project_holds_schema.py',
                        self.context: 'packages/codex-agents/tests/test_record_context.py',
                        self.other: 'tests/test_other.py'}
        self.modules = {module: [source] for module, source in self.sources.items()}
        self.modules[self.holds] += [self.helper, 'packages/codex-agents/tests/project_supervisor_fixture.py']
        self.modules[self.context] += [self.helper, 'packages/codex-agents/tests/project_supervisor_fixture.py']
        self.modules[self.other] += ['scripts/unrelated.py']
        self.write_map()
        self.changed, self.since_map, self.untracked = [], [], []
        self.merge_base, self.base_tip_only = self.base, []
        self.base_files = {}
        self.ancestor = True
        self.git_calls = []
        self.git_patch = mock.patch.object(dependencies.subprocess, 'run', side_effect=self.git_fixture)
        self.git_patch.start()
        self.addCleanup(self.git_patch.stop)

    def write_map(self):
        path = self.root / dependencies.CACHE
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({'commit': self.commit, 'modules': self.modules}))

    def git_fixture(self, command, **options):
        """Exact Git command/reply fixtures: component tests start no processes."""
        self.assertEqual(self.root, options['cwd'])
        self.assertTrue(options['check'])
        self.git_calls.append(command)
        if command == ['git', 'merge-base', '--is-ancestor', self.commit, 'HEAD']:
            if not self.ancestor:
                raise subprocess.CalledProcessError(1, command)
            output = ''
        elif command == ['git', 'merge-base', self.base, 'HEAD']:
            output = self.merge_base + '\n'
        elif command == ['git', 'diff', '--name-only', '--no-renames', '-z', self.merge_base, '--']:
            output = '\0'.join(self.changed)
        elif command == ['git', 'diff', '--name-only', '--no-renames', '-z', self.base, '--']:
            output = '\0'.join(self.changed + self.base_tip_only)
        elif command == ['git', 'diff', '--name-only', '--no-renames', '-z', self.commit, '--']:
            output = '\0'.join(self.since_map)
        elif command[:2] == ['git', 'show'] and command[2].startswith(self.merge_base + ':'):
            path = command[2].split(':', 1)[1]
            if path not in self.base_files:
                raise subprocess.CalledProcessError(128, command)
            output = self.base_files[path]
        elif command == ['git', 'ls-files', '--others', '--exclude-standard', '-z']:
            output = '\0'.join(self.untracked)
        else:
            self.fail('unexpected Git command: ' + repr(command))
        return subprocess.CompletedProcess(command, 0, output, '')

    def select(self):
        return dependencies.affected(self.root, self.base, self.sources)

    def assert_full(self, reason):
        selected, reasons = self.select()
        self.assertEqual(set(self.sources), set(selected))
        self.assertIn(reason, '\n'.join(reasons))
        for module in self.sources:
            self.assertIn(reason, '; '.join(selected[module]))

    def test_D4_fixture_only_dependency_selects_both_users(self):
        self.changed = [self.helper]
        selected, reasons = self.select()
        self.assertEqual({self.holds, self.context}, set(selected))
        self.assertEqual([], reasons)
        for module in selected:
            self.assertEqual(['executed changed file: ' + self.helper], selected[module])

    def test_unrelated_change_selects_only_its_own_module(self):
        self.changed = ['scripts/unrelated.py']
        selected, reasons = self.select()
        self.assertEqual({self.other: ['executed changed file: scripts/unrelated.py']}, selected)
        self.assertEqual([], reasons)

    def test_changed_test_selected_even_without_its_own_dependency_entry(self):
        # The file was seen by another worker, but its own map omitted it.
        source = self.sources[self.other]
        self.modules[self.holds].append(source)
        self.modules[self.other] = ['scripts/unrelated.py']
        self.write_map()
        self.changed = [source]
        selected, reasons = self.select()
        self.assertEqual({self.holds, self.other}, set(selected))
        self.assertIn('changed or new test module: ' + source, selected[self.other])
        self.assertEqual([], reasons)

    def test_new_test_is_run_and_unseen_python_forces_full_run(self):
        # T-FAST 1(b) (coordinator, owner process 2026-12-03): a new test module runs itself (plus any module
        # importing it), not the whole suite. Was: assert_full('changed Python file was never recorded: ...').
        self.sources['root:test_new'] = 'tests/test_new.py'
        self.untracked = ['tests/test_new.py']
        selected, reasons = self.select()
        self.assertEqual([], reasons)
        self.assertEqual({'root:test_new': ['changed or new test module: tests/test_new.py']}, selected)

    def test_no_map_forces_full_run(self):
        (self.root / dependencies.CACHE).unlink()
        self.assert_full('no usable coverage map')
        self.assertEqual([], self.git_calls)

    def test_non_ancestor_map_forces_full_run(self):
        self.ancestor = False
        self.assert_full('coverage map commit is not an ancestor of HEAD')

    def test_unseen_python_forces_full_run_including_deleted_files(self):
        for name in ['scripts/never_executed.py', 'packages/codex-agents/deleted.py', 'new.py']:
            with self.subTest(path=name):
                self.changed = [name]
                self.assert_full('changed Python file was never recorded: ' + name)

    def test_non_python_files_force_full_run(self):
        for name in ['scripts/config.json', 'scripts/setup.sh', 'packages/a/template.j2', 'setup.sh',
                     'requirements-test.txt', 'tests/merge-persistence-samples.json', 'tests/e2e/requirements.json',
                     'tests/notes.md']:  # T-FAST 1(b): '.github/workflows/ci.yml' now selects its readers
            with self.subTest(path=name):
                self.changed = [name]
                self.assert_full('changed non-Python file: ' + name)

    def test_opaque_module_is_selected_on_any_python_change(self):
        (self.root / dependencies.CACHE).write_text(json.dumps(
            {'commit': self.commit, 'opaque': [self.other], 'modules': self.modules}))
        self.changed = [self.helper]
        selected, reasons = self.select()
        self.assertEqual({self.holds, self.context, self.other}, set(selected))
        self.assertIn('opaque in the coverage map (failed under coverage): any Python change', selected[self.other])
        self.changed = ['README.md']
        self.assertEqual(({}, []), self.select())

    def test_module_starting_reduced_env_children_is_selected_on_any_python_change(self):
        source = self.root / self.sources[self.other]
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("subprocess.run(['x'], env={'PATH': '/usr/bin'})\n")
        self.changed = [self.helper]
        selected, _ = self.select()
        self.assertIn('starts children with a reduced environment (unmeasured): any Python change',
                      selected[self.other])
        source.write_text("subprocess.run(['x'], env={**os.environ, 'A': '1'})\n")
        selected, _ = self.select()
        self.assertNotIn(self.other, selected)

    def test_T_FAST_a_test_only_change_does_not_select_reduced_env_child_modules(self):
        source = self.root / self.sources[self.other]
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("subprocess.run(['x'], env={'PATH': '/usr/bin'})\n")
        self.changed = [self.sources[self.context]]
        selected, reasons = self.select()
        self.assertEqual([], reasons)
        self.assertNotIn(self.other, selected)
        self.assertIn(self.context, selected)

    def test_no_dependencies_changed_selects_nothing(self):
        self.changed = ['README.md']
        self.assertEqual(({}, []), self.select())

    def test_changes_since_recording_and_untracked_files_are_included(self):
        self.since_map = [self.helper]
        self.untracked = ['scripts/unrelated.py']
        selected, reasons = self.select()
        self.assertEqual(set(self.sources), set(selected))
        self.assertEqual([], reasons)

    def test_bad_or_incomplete_map_forces_full_run(self):
        path = self.root / dependencies.CACHE
        for contents in ['{', '[]', json.dumps({'commit': self.commit, 'modules': {self.other: ['../outside.py']}})]:
            with self.subTest(contents=contents):
                path.write_text(contents)
                self.assert_full('no usable coverage map')
        self.modules.pop(self.other)
        self.write_map()
        # T-FAST 1(b): a module added after the map runs itself, not the whole suite.
        # Was: assert_full('module missing from coverage map: ' + self.other).
        self.changed = [self.helper]
        selected, reasons = self.select()
        self.assertEqual([], reasons)
        self.assertEqual({self.holds, self.context, self.other}, set(selected))
        self.assertEqual(['module missing from coverage map (runs itself): ' + self.other], selected[self.other])

    def test_T_FAST_test_metadata_change_selects_only_modules_that_read_it(self):
        """Every run's preflight validates the run-control metadata; a metadata edit (new tests regenerate
        scripts/test-requirements.json) selects its readers, not the whole suite (owner 2026-12-03 process)."""
        source = self.root / self.sources[self.other]
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("CATALOGUE = 'scripts/test-requirements.json'; SOURCES = 'tests/requirements'\n")
        for name in ['scripts/test-requirements.json', 'scripts/test-timings.json', 'tests/requirements/s21.json']:
            with self.subTest(path=name):
                self.changed = [name]
                selected, reasons = self.select()
                self.assertEqual([], reasons)
                expected = {} if name == 'scripts/test-timings.json' else {
                    self.other: ['reads changed test metadata: ' + name]}
                self.assertEqual(expected, selected)
        # T-FAST follow-up: a layers/stages change selects the modules whose entries changed (no longer a full
        # run; test_T_FAST_layer_and_stage_changes_select_the_modules_whose_entries_changed). Was:
        # self.changed = ['scripts/test-layers.json']; assert_full('changed non-Python file: scripts/test-layers.json')

    def test_T_FAST_worktree_without_a_map_uses_the_shared_repository_map(self):
        """A new builder worktree has no .cocolo-test-cache; the map recorded in the common Git directory serves it."""
        (self.root / dependencies.CACHE).unlink()
        common = self.root / 'repo.git'
        gitdir = common / 'worktrees' / 'builder'
        gitdir.mkdir(parents=True)
        (gitdir / 'commondir').write_text('../..\n')
        (self.root / '.git').write_text('gitdir: ' + str(gitdir) + '\n')
        shared = common / 'cocolo-test-cache' / 'coverage-map.json'
        shared.parent.mkdir()
        shared.write_text(json.dumps({'commit': self.commit, 'modules': self.modules}))
        self.assertEqual(shared.resolve(), dependencies.map_path(self.root).resolve())
        self.changed = [self.helper]
        selected, reasons = self.select()
        self.assertEqual({self.holds, self.context}, set(selected))
        self.assertEqual([], reasons)
        shared.unlink()
        self.assert_full('no usable coverage map')

    def write_source(self, module, text):
        source = self.root / self.sources[module]
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(text)

    def test_T_FAST_diff_is_taken_from_the_merge_base_not_the_moved_base_tip(self):
        self.merge_base = 'c' * 40
        self.changed = [self.helper]
        self.base_tip_only = ['scripts/config.json', 'packages/codex-agents/other_builder.py']
        selected, reasons = self.select()
        self.assertEqual([], reasons)
        self.assertEqual({self.holds, self.context}, set(selected))
        self.assertIn(['git', 'merge-base', self.base, 'HEAD'], self.git_calls)
        self.assertNotIn(['git', 'diff', '--name-only', '--no-renames', '-z', self.base, '--'], self.git_calls)

    def test_T_FAST_non_python_changes_from_before_the_base_never_count(self):
        """cocolo-one-u2 (12-03): `--affected b37fa137` listed workflow and docs files that only the map-to-HEAD
        diff contained. Only this branch's own diff (merge-base..worktree) classifies non-Python files."""
        self.since_map = ['.github/workflows/ci.yml', 'docs/batch-0868-full-run.txt', 'scripts/config.json', self.helper]
        self.changed = ['scripts/unrelated.py']
        selected, reasons = self.select()
        self.assertEqual([], reasons)
        self.assertEqual({self.holds, self.context, self.other}, set(selected))
        self.assertNotIn('workflow', repr(selected))

    def test_T_FAST_docs_evidence_and_notes_select_only_modules_naming_them(self):
        self.write_source(self.other, "GUIDE = ROOT / 'docs/service-api-development.md'\n")
        for name in ['docs/batch-0879-full-run-timings.json', 'docs/ci5-full-run.txt', 'REVIEW-LOWS.md',
                     'measurements/run.json', 'reviews/x/RESULT-verifier.txt', 'NOTES.txt']:
            with self.subTest(path=name):
                self.changed = [name]
                self.assertEqual(({}, []), self.select())
        self.changed = ['docs/service-api-development.md']
        self.assertEqual(({self.other: ['names changed document: docs/service-api-development.md']}, []), self.select())

    def test_T_FAST_workflow_change_selects_only_the_workflow_and_framework_tests(self):
        self.write_source(self.other, "WORKFLOW = ROOT / '.github' / 'workflows' / 'ci.yml'\n")
        self.changed = ['.github/workflows/ci.yml']
        self.assertEqual(({self.other: ['names changed workflow: .github/workflows/ci.yml']}, []), self.select())

    def test_T_FAST_unrecorded_files_force_the_full_set_except_an_unimported_new_test_module(self):
        """Review r2 (correct over narrow): a never-recorded file anywhere, even in a tests folder, forces the full
        set; test_holds_report reaches files through a helper (guard.test_names() scans test sources), which no
        import of the new file shows. Only a brand-new test module that nothing imports runs alone."""
        helper = 'packages/codex-agents/tests/guard.py'
        (self.root / helper).parent.mkdir(parents=True, exist_ok=True)
        (self.root / helper).write_text("def test_names():\n    return sorted(TESTS.glob('test_*.py'))\n")
        self.write_source(self.holds, 'from tests import guard\nNAMES = guard.test_names()\n')
        new_test = 'packages/codex-agents/tests/test_new_rule.py'
        (self.root / new_test).write_text('import unittest\n')
        for untracked in ([helper], ['packages/codex-agents/tests/new_support.py']):
            with self.subTest(untracked=untracked):
                self.untracked = untracked
                self.assert_full('changed Python file was never recorded: ' + untracked[0])
        self.sources['codex:tests.test_new_rule'] = new_test
        self.untracked = [new_test]
        selected, reasons = self.select()
        self.assertEqual([], reasons)
        self.assertEqual({'codex:tests.test_new_rule': ['changed or new test module: ' + new_test]}, selected)
        self.write_source(self.context, 'from tests.test_new_rule import unittest\n')
        self.assert_full('changed Python file was never recorded: ' + new_test + ' (imported by '
                         + self.sources[self.context])

    def test_T_FAST_layer_and_stage_changes_select_the_modules_whose_entries_changed(self):
        layers = {self.holds: 'scenario', self.context: 'component', self.other: 'unit'}
        self.base_files['scripts/test-layers.json'] = json.dumps(layers)
        (self.root / 'scripts').mkdir(exist_ok=True)
        (self.root / 'scripts/test-layers.json').write_text(json.dumps({**layers, self.context: 'scenario',
                                                                         'codex:tests.test_added': 'unit'}))
        self.sources['codex:tests.test_added'] = 'packages/codex-agents/tests/test_added.py'
        self.modules['codex:tests.test_added'] = ['packages/codex-agents/tests/test_added.py']
        self.write_map()
        self.changed = ['scripts/test-layers.json']
        selected, reasons = self.select()
        self.assertEqual([], reasons)
        self.assertEqual({self.context: ['its entry changed in scripts/test-layers.json'],
                          'codex:tests.test_added': ['its entry changed in scripts/test-layers.json']}, selected)
        (self.root / 'scripts/test-stages.json').write_text(json.dumps({self.other: 'unit'}))  # new on this branch
        self.changed = ['scripts/test-stages.json']
        self.assertEqual(({self.other: ['its entry changed in scripts/test-stages.json']}, []), self.select())
        (self.root / 'scripts/test-stages.json').write_text('[]')
        self.assert_full('cannot compare scripts/test-stages.json')

    def test_git_failure_forces_full_run(self):
        with mock.patch.object(dependencies, 'changed_files', side_effect=subprocess.CalledProcessError(128, ['git'])):
            self.assert_full('cannot determine changed files')


class RecordingTests(unittest.TestCase):
    def test_synthetic_worker_and_child_data_union_across_split_module(self):
        import coverage
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            work = root / 'work'
            work.mkdir()
            recorder = dependencies.CoverageRecorder(root, work, ['root:test_sample'])
            for index in ['1', '2']:
                folder = work / index
                command = recorder.command(folder, ['test_sample.Case.test_' + index])
                self.assertEqual([sys.executable, '-B', '-m', 'coverage', 'run', '--rcfile'], command[:6])
                self.assertEqual(str(recorder.bootstrap), command[7])
                config = Path(command[6]).read_text()
                self.assertIn('patch = subprocess', config)
                self.assertIn('parallel = true', config)
                for suffix, source in [('worker', 'tests/test_sample.py'), ('child', 'scripts/child_' + index + '.py')]:
                    data = coverage.CoverageData(basename=str(recorder.directory / index / ('.coverage.' + suffix)))
                    data.add_lines({str(root / source): {1}, str(root.parent / 'external.py'): {1},
                                    str(root / 'unexecuted.py'): set()})
                    data.write()
                recorder.collect(folder, 'root:test_sample')
            destination = recorder.write('c' * 40, 12.5)
            result = json.loads(destination.read_text())
            self.assertEqual('c' * 40, result['commit'])
            self.assertEqual(12.5, result['recording_seconds'])
            self.assertEqual({'root:test_sample': ['scripts/child_1.py', 'scripts/child_2.py', 'tests/test_sample.py']},
                             result['modules'])

    def test_T_FAST_recording_also_refreshes_the_shared_repository_map(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            (root / '.git').mkdir()
            work = root / 'work'
            work.mkdir()
            recorder = dependencies.CoverageRecorder(root, work, ['root:test_sample'])
            recorder.opaque.add('root:test_sample')
            destination = recorder.write('d' * 40, 1.0)
            shared = root / '.git' / 'cocolo-test-cache' / 'coverage-map.json'
            self.assertEqual(destination.read_text(), shared.read_text())
            self.assertEqual('d' * 40, json.loads(shared.read_text())['commit'])

    def test_cli_routes_dependency_modes_and_ordinary_runs_without_coverage(self):
        for args, options in [([], {}), (['--record-coverage'], {'record_coverage': True}),
                              (['--affected', 'BASE'], {'affected_base': 'BASE'})]:
            with self.subTest(args=args), mock.patch.object(runner, 'run', return_value=0) as run, \
                    mock.patch.object(runner.runner_resources, 'free_memory_percent', return_value=84), \
                    mock.patch.object(runner.runner_resources, 'available_memory', return_value=2**60):
                self.assertEqual(0, runner.main(args))
                self.assertEqual(options, run.call_args.kwargs)
        for args in [['--record-coverage', '--module', 'root:test_sample'], ['--affected', 'BASE', '--stage', 'unit'],
                     ['--record-coverage', '--shard', '1/2'], ['--affected', 'BASE', '--profile', 'dev'],
                     ['--affected', 'BASE', '--record-coverage']]:
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), mock.patch.object(runner, 'run') as run:
                with self.assertRaises(SystemExit):
                    runner.main(args)
                run.assert_not_called()
