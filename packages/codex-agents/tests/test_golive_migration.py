"""GL-STORE-4: real disposable registry/store, independent synthetic custody inspector."""
import contextlib
import importlib
import importlib.util
import io
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests.support import TEMP_ROOT
from test_framework import requirements
from codex_agents import runner, runner_store, container_launch
from codex_agents.learning_store import LearningLedger, LearningState


@requirements('GL-STORE-4', why_not_scenario='Real temporary registry, filesystem and owner CLI with a synthetic independent inventory; no engine or provider is started.')
class MigrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.project = self.base / 'project'
        self.legacy = self.project / '.orch'
        self.legacy.mkdir(parents=True)
        self.state = self.base / 'state'
        ledger = LearningLedger(LearningState(self.state))
        ledger.register_project(self.project, now_ms=1)
        ledger.close()
        self.store = runner_store.open_store(self.project, self.state)
        self.original = {'.orch/state.json': b'{"runner_schema_version":0,"held":["answer"]}',
                         '.orch/lifetime.json': b'{"request_id":"old","state":"active"}',
                         '.orch/inbox.jsonl': b'{"text":"answer yes"}\n',
                         '.orch/unknown.bin': b'\x00\xff\xfe\r\n',
                         '.orch/records/commands.jsonl': b'{"answer":"yes"}\n',
                         '.orch-before-s32.json': b'old archive\x00',
                         '.orch/STOP': b'owner stop', '.orch/PAUSE': b'owner pause'}
        for name, raw in self.original.items():
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        patch = mock.patch('codex_agents.collector_paths.default_state_root', return_value=self.state)
        patch.start()
        self.addCleanup(patch.stop)

    def module(self):
        self.assertIsNotNone(importlib.util.find_spec('codex_agents.runner_migration'),
                             'GL-STORE-4 requires a fenced migration implementation')
        return importlib.import_module('codex_agents.runner_migration')

    def inspect(self, project_id, fence):
        self.assertTrue((self.legacy / 'MIGRATION_FENCE').exists())
        return self.module().CustodyProof(project_id, fence, True, True, True)

    def migrate(self, **kwargs):
        opts = dict(inspect_custody=self.inspect, reconcile=lambda manifest: True)
        opts.update(kwargs)
        return self.module().migrate(self.project, self.state, **opts)

    def assert_archive(self, result):
        archive = Path(result['archive'])
        self.assertFalse(archive.is_relative_to(self.project))
        for name, raw in self.original.items():
            self.assertEqual(raw, (archive / name).read_bytes(), name)

    def test_interrupted_migration_keeps_one_authority_and_bytes(self):
        mod = self.module()
        for phase in mod.STEPS:
            with self.subTest(phase=phase):
                # Each interruption gets its own independent real registry and source tree.
                other = MigrationTests()
                other.setUp()
                try:
                    def crash(step):
                        if step == phase:
                            raise InterruptedError(step)
                    with self.assertRaises(InterruptedError):
                        other.migrate(checkpoint=crash)
                    record = mod.registry(other.store)
                    self.assertIn(record['authority'], ('legacy', 'protected'))
                    self.assertEqual(1 if record['authority'] == 'legacy' else 2, record['version'])
                    for name, raw in other.original.items():
                        source = other.project / name
                        if source.exists():
                            self.assertEqual(raw, source.read_bytes())
                        else:
                            self.assertEqual(raw, (Path(record['archive']) / name).read_bytes())
                    result = other.migrate()
                    self.assertEqual('protected', result['authority'])
                    other.assert_archive(result)
                    self.assertEqual(result, other.migrate())
                finally:
                    other.doCleanups()

    def test_migrated_lifetime_request_is_never_replayed(self):
        result = self.migrate()
        self.assert_archive(result)
        for name in ('lifetime.json', 'inbox.jsonl', 'state.json', 'records/commands.jsonl'):
            self.assertIsNone(self.store.read(name), name)
        with mock.patch('codex_agents.runner_lifetime.Lifetime') as lifetime:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(0, runner.main(['status', '--project', str(self.project)]))
            lifetime.assert_not_called()
        self.assertIn('Use orch', (self.legacy / 'README').read_text())

    def test_insufficient_custody_evidence_holds_migration(self):
        mod = self.module()
        for proof in (None, {'host_helpers_gone': True, 'containers_gone': True},
                      mod.CustodyProof('wrong', 'old', True, True, True)):
            with self.subTest(proof=proof):
                result = self.migrate(inspect_custody=lambda *_: proof)
                self.assertEqual('held', result['status'])
                self.assertIn('independent custody', result['message'])
                self.assertEqual('legacy', mod.registry(self.store)['authority'])
                self.assertIsNone(self.store.read('lifetime.json'))
                for name, raw in self.original.items():
                    self.assertEqual(raw, (self.project / name).read_bytes())
        for index in range(3):
            def incomplete(project_id, fence):
                fields = [True, True, True]
                fields[index] = False
                return mod.CustodyProof(project_id, fence, *fields)
            self.assertEqual('held', self.migrate(inspect_custody=incomplete)['status'])
        self.assertEqual('held', mod.migrate(self.project, self.state)['status'])
        self.assertIsNone(container_launch.SETTINGS)

    def test_stop_and_pause_survive_migration_and_startup(self):
        result = self.migrate()
        self.assert_archive(result)
        self.assertEqual(b'owner stop', self.store.read('STOP'))
        self.assertEqual(b'owner pause', self.store.read('PAUSE'))
        self.check_startup(self.legacy)
        self.check_startup(self.store.root)

    def check_startup(self, state_dir):
        obj = runner.Runner(self.project, runner.load_policy(), state_dir=state_dir,
                            display=mock.Mock())
        with mock.patch.object(obj, 'begin_session', side_effect=AssertionError('provider started')), \
                mock.patch.object(obj, '_lifetime_call', side_effect=AssertionError('lifetime replayed')):
            self.assertEqual(2, obj.run(first_message='do not start'))
        self.assertTrue((state_dir / 'STOP').exists() or (state_dir / 'MIGRATION_FENCE').exists())

    def test_startup_never_clears_existing_stop(self):
        self.check_startup(self.legacy)
        self.assertEqual(b'owner stop', (self.legacy / 'STOP').read_bytes())

    def test_coordination_locks_stay_in_project(self):
        before = {}
        for name in runner_store.STAYS_IN_PROJECT:
            path = self.project / name
            path.write_bytes(b'coordination')
            self.original[name] = b'coordination'
            before[name] = path.stat().st_ino
        result = self.migrate()
        self.assert_archive(result)
        for name, inode in before.items():
            self.assertEqual(inode, (self.project / name).stat().st_ino)
            self.assertEqual(b'coordination', (self.project / name).read_bytes())
            self.assertFalse((self.store.root / Path(name).name).exists())

    def test_reconciliation_refusal_and_archive_failure_do_not_switch(self):
        mod = self.module()
        self.assertEqual('held', self.migrate(reconcile=lambda _: False)['status'])
        self.assertEqual('legacy', mod.registry(self.store)['authority'])
        original_write = runner_store.RunnerStore.write
        def fail_archive(store, name, data, **kwargs):
            if name.startswith('archives/'):
                raise OSError('copy failed')
            return original_write(store, name, data, **kwargs)
        with mock.patch.object(runner_store.RunnerStore, 'write', fail_archive):
            self.assertEqual('held', self.migrate()['status'])
        self.assertEqual('legacy', mod.registry(self.store)['authority'])
        self.assert_archive(self.migrate())

    def test_links_special_files_and_changed_sources_hold(self):
        mod = self.module()
        path = self.legacy / 'hostile'
        outside = self.base / 'outside'
        outside.write_bytes(b'private')
        for make in (lambda: path.symlink_to(outside), lambda: os.link(outside, path), lambda: os.mkfifo(path)):
            make()
            try:
                self.assertEqual('held', self.migrate()['status'])
                self.assertEqual('legacy', mod.registry(self.store)['authority'])
            finally:
                path.unlink()
        def mutate(step):
            if step == 'archived':
                (self.legacy / 'unknown.bin').write_bytes(b'changed')
        self.assertEqual('held', self.migrate(checkpoint=mutate)['status'])
        self.assertEqual('legacy', mod.registry(self.store)['authority'])

    def test_archive_bounds_hold_then_smaller_input_recovers(self):
        mod = self.module()
        for key, bound in (('MAX_ENTRIES', 1), ('MAX_FILE_BYTES', 1), ('MAX_TOTAL_BYTES', 1), ('MAX_DEPTH', 1)):
            with self.subTest(key=key), mock.patch.object(mod, key, bound):
                self.assertEqual('held', self.migrate()['status'])
                self.assertEqual('legacy', mod.registry(self.store)['authority'])
        self.assertEqual('protected', self.migrate()['authority'])

    def test_fence_blocks_owner_mutation_but_stop_and_status_work(self):
        self.migrate(inspect_custody=lambda *_: None)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(2, runner.main(['say', 'do not replay', '--project', str(self.project)]))
            self.assertEqual(0, runner.main(['stop', '--project', str(self.project)]))
            self.assertEqual(0, runner.main(['status', '--project', str(self.project)]))
        self.assertIsNone(self.store.read('inbox.jsonl'))
        self.assertTrue(self.store.exists('STOP'))

    def test_protected_startup_obeys_persistent_fence_without_stop(self):
        (self.legacy / 'STOP').unlink()
        self.migrate(inspect_custody=lambda *_: None)
        obj = runner.Runner(self.project, runner.load_policy(), state_dir=self.store.root, display=mock.Mock())
        with mock.patch.object(runner.orch_records, 'secure_dir') as directories, \
                mock.patch.object(obj, 'begin_session', side_effect=AssertionError('provider started')):
            self.assertEqual(2, obj.run(first_message='blocked'))
            directories.assert_not_called()

    def test_explicit_resume_clears_preserved_stop_only_after_switch(self):
        self.migrate()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, runner.main(['resume', '--project', str(self.project)]))
        self.assertFalse(self.store.exists('STOP'))
        self.assertFalse(self.store.exists('PAUSE'))
        self.assertTrue((self.legacy / 'MIGRATION_FENCE').exists())

    def test_inspector_failure_holds_plainly_and_never_reconciles(self):
        def failed(*_):
            raise RuntimeError('unavailable independent inventory')
        reconcile = mock.Mock(return_value=True)
        try:
            result = self.migrate(inspect_custody=failed, reconcile=reconcile)
        except RuntimeError as error:
            self.fail('Inspector failure must hold plainly: ' + str(error))
        self.assertEqual('held', result['status'])
        self.assertIn('independent custody', result['message'])
        reconcile.assert_not_called()

    def test_owner_authority_check_and_write_share_one_lock(self):
        mod = self.module()
        real_pending = mod.pending
        def check(store):
            self.assertIsNotNone(store._holder, 'owner command must hold shared lock across authority check and effect')
            return real_pending(store)
        with mock.patch.object(mod, 'pending', side_effect=check), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, runner.main(['say', 'owner message', '--project', str(self.project)]))

    @requirements('GL-STORE-4-F1')
    def test_f1_tombstone_crash_with_original_readme_recovers(self):
        self.original['.orch/README'] = b'original legacy instructions'
        (self.legacy / 'README').write_bytes(self.original['.orch/README'])
        write = runner.write_legacy_tombstone
        def crash(project, **kwargs):
            write(project, **kwargs)
            raise InterruptedError('after tombstone, before completion save')
        with mock.patch.object(runner, 'write_legacy_tombstone', side_effect=crash):
            with self.assertRaises(InterruptedError):
                self.migrate()
        self.assertEqual('cleanup', self.module().registry(self.store)['status'])
        result = self.migrate()
        self.assertEqual('complete', result['status'])
        self.assert_archive(result)

    @requirements('GL-STORE-4-F1')
    def test_f1_different_legacy_edit_after_switch_still_holds(self):
        def edit(step):
            if step == 'switched':
                (self.legacy / 'unknown.bin').write_bytes(b'new legacy edit')
        result = self.migrate(checkpoint=edit)
        self.assertEqual('held', result['status'])
        self.assertEqual('protected', result['authority'])
        self.assertEqual(b'new legacy edit', (self.legacy / 'unknown.bin').read_bytes())

    @requirements('GL-STORE-4-F2')
    def test_f2_owner_abort_before_switch_preserves_every_legacy_file(self):
        mod = self.module()
        self.migrate(inspect_custody=None)
        before = {p.relative_to(self.project): (p.read_bytes(), p.stat().st_ino)
                  for p in self.project.rglob('*') if p.is_file() and p.name != mod.FENCE}
        self.assertTrue(callable(getattr(mod, 'abort', None)), 'owner abort API is required')
        with mock.patch.dict(os.environ, {'COCOLO_CHILD_SESSION': 'child'}):
            with self.assertRaisesRegex(ValueError, 'owner-only'):
                mod.abort(self.project, self.state)
        self.assertTrue(mod.pending(self.store))
        self.assertEqual('aborted', mod.abort(self.project, self.state)['status'])
        self.assertIsNone(mod.registry(self.store))
        self.assertFalse((self.legacy / mod.FENCE).exists())
        after = {p.relative_to(self.project): (p.read_bytes(), p.stat().st_ino)
                 for p in self.project.rglob('*') if p.is_file()}
        self.assertEqual(before, after)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, runner.main(['say', 'owner message', '--project', str(self.project)]))
        self.assertEqual('complete', self.migrate()['status'])

    @requirements('GL-STORE-4-F2')
    def test_f2_abort_after_switch_is_refused(self):
        self.migrate()
        mod = self.module()
        self.assertTrue(callable(getattr(mod, 'abort', None)), 'owner abort API is required')
        before = self.store.read(mod.REGISTRY)
        with self.assertRaisesRegex(mod.MigrationHeld, 'after.*switch'):
            mod.abort(self.project, self.state)
        self.assertEqual(before, self.store.read(mod.REGISTRY))
        self.assertTrue((self.legacy / mod.FENCE).exists())

    @requirements('GL-STORE-4-F3')
    def test_f3_reconcile_exception_holds_plainly(self):
        def fail(_):
            raise RuntimeError('private callback detail')
        try:
            result = self.migrate(reconcile=fail)
        except Exception as error:
            self.fail('Reconciliation must hold, not raise: ' + type(error).__name__)
        self.assertEqual('held', result['status'])
        self.assertEqual('legacy', result['authority'])
        self.assertIn('reconciliation', result['message'])
        self.assertNotIn('private callback detail', result['message'])
        self.assert_archive(result)

    @requirements('GL-STORE-4-F3')
    def test_f3_invalid_registry_holds_plainly(self):
        self.store.write('migration.json', b'{invalid')
        try:
            result = self.migrate()
        except Exception as error:
            self.fail('Invalid registry must hold, not raise: ' + type(error).__name__)
        self.assertEqual('held', result['status'])
        self.assertIn('registry', result['message'])
        self.assertEqual(b'{invalid', self.store.read('migration.json'))
        for name, raw in self.original.items():
            self.assertEqual(raw, (self.project / name).read_bytes())

    @requirements('GL-STORE-4-F4')
    def test_f4_stop_during_migration_explains_lock_refusal(self):
        def reconcile(_):
            err = io.StringIO()
            with mock.patch.object(runner_store, 'LOCK_WAIT_SECONDS', 0), contextlib.redirect_stderr(err):
                self.assertEqual(2, runner.main(['stop', '--project', str(self.project)]))
            message = err.getvalue()
            self.assertIn('STOP', message)
            self.assertIn('migration', message)
            self.assertIn('lock', message)
            self.assertIn('retry', message.lower())
            self.assertFalse((self.store.root / 'STOP').exists())
            return True
        result = self.migrate(reconcile=reconcile)
        self.assertEqual('complete', result['status'])
        self.assert_archive(result)
        self.assertIsNone(self.store.read('lifetime.json'))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, runner.main(['stop', '--project', str(self.project)]))

    @requirements('GL-STORE-4-F3')
    def test_f3_registry_corruption_during_hold_returns_plain_result(self):
        def corrupt(_):
            (self.store.root / 'migration.json').write_bytes(b'{invalid')
            return False
        try:
            result = self.migrate(reconcile=corrupt)
        except Exception as error:
            self.fail('Registry corruption during hold must not raise: ' + type(error).__name__)
        self.assertEqual('held', result['status'])
        self.assertNotIn('authority', result)
        for name, raw in self.original.items():
            self.assertEqual(raw, (self.project / name).read_bytes())

    def record_syncs(self, events):
        real_sync = os.fsync
        def sync(fd):
            info = os.fstat(fd)
            events.append(('sync', info.st_dev, info.st_ino))
            return real_sync(fd)
        return mock.patch.object(os, 'fsync', side_effect=sync)

    def sync_event(self, path):
        info = path.stat()
        return ('sync', info.st_dev, info.st_ino)

    @contextlib.contextmanager
    def record_tombstone_publications(self, events, *, interrupt=False):
        replace = os.replace
        def publish(source, destination, *args, **kwargs):
            result = replace(source, destination, *args, **kwargs)
            parent = kwargs.get('dst_dir_fd')
            if (destination == 'README' and parent is not None
                    and (os.fstat(parent).st_dev, os.fstat(parent).st_ino)
                    == (self.legacy.stat().st_dev, self.legacy.stat().st_ino)):
                events.append(('publish', self.sync_event(self.legacy / 'README')))
                if interrupt:
                    raise InterruptedError('inside publication: renamed, directory not yet synced')
            return result
        with mock.patch.object(os, 'replace', side_effect=publish):
            yield

    def assert_cleanup_durable(self, events, row):
        for name in row['manifest']:
            self.assertIn(self.sync_event((self.project / name).parent), events, name)
        readme = self.legacy / 'README'
        self.assertEqual(runner.LEGACY_TOMBSTONE, readme.read_bytes())
        self.assertIn(self.sync_event(readme), events, 'tombstone bytes must be synced before completion')
        publication = ('publish', self.sync_event(readme))
        self.assertIn(publication, events, 'recovery must republish the verified tombstone')
        published_at = events.index(publication)
        self.assertIn(self.sync_event(readme), events[:published_at],
                      'tombstone bytes must be synced before publication')
        self.assertIn(self.sync_event(self.legacy), events[published_at + 1:],
                      'tombstone directory must be synced AFTER publication and BEFORE completion save')

    @requirements('GL-STORE-4-R2-F1', 'GL-STORE-4-A1')
    def test_r2_f1_unlink_before_fsync_recovery_syncs_all_parents(self):
        mod = self.module()
        unlink = os.unlink
        def crash(name, *args, **kwargs):
            result = unlink(name, *args, **kwargs)
            if name == 'commands.jsonl':
                raise InterruptedError('after nested unlink, before directory fsync')
            return result
        with mock.patch.object(os, 'unlink', side_effect=crash):
            with self.assertRaises(InterruptedError):
                self.migrate()
        self.assertFalse((self.legacy / 'records/commands.jsonl').exists())
        self.assertEqual('cleanup', mod.registry(self.store)['status'])
        events = []
        save = mod._save
        def checked_save(store, row):
            if row['status'] == 'complete':
                self.assert_cleanup_durable(events, row)
                events.append('complete')
            return save(store, row)
        with self.record_syncs(events), self.record_tombstone_publications(events), \
                mock.patch.object(mod, '_save', side_effect=checked_save):
            self.assertEqual('complete', self.migrate()['status'])
        self.assertIn('complete', events)

    @requirements('GL-STORE-4-R2-F1', 'GL-STORE-4-A1')
    def test_r2_f1_tombstone_before_save_recovery_syncs_all_parents(self):
        mod = self.module()
        (self.legacy / 'README').write_bytes(b'original instructions')
        save = mod._save
        def crash(store, row):
            if row['status'] == 'complete':
                raise InterruptedError('after tombstone, before completion save')
            return save(store, row)
        with mock.patch.object(mod, '_save', side_effect=crash):
            with self.assertRaises(InterruptedError):
                self.migrate()
        self.assertEqual(runner.LEGACY_TOMBSTONE, (self.legacy / 'README').read_bytes())
        self.assertEqual('cleanup', mod.registry(self.store)['status'])
        events = []
        def checked_save(store, row):
            if row['status'] == 'complete':
                self.assert_cleanup_durable(events, row)
                events.append('complete')
            return save(store, row)
        with self.record_syncs(events), self.record_tombstone_publications(events), \
                mock.patch.object(mod, '_save', side_effect=checked_save):
            self.assertEqual('complete', self.migrate()['status'])
        self.assertIn('complete', events)

    @requirements('GL-STORE-4-A1')
    def test_a1_interrupted_tombstone_publication_republishes_and_syncs(self):
        mod = self.module()
        self.original['.orch/README'] = b'original instructions'
        (self.legacy / 'README').write_bytes(self.original['.orch/README'])
        interrupted = []
        with self.record_syncs(interrupted), self.record_tombstone_publications(interrupted, interrupt=True):
            with self.assertRaisesRegex(InterruptedError, 'inside publication'):
                self.migrate()
        publication = ('publish', self.sync_event(self.legacy / 'README'))
        self.assertEqual(publication, interrupted[-1])
        self.assertEqual(runner.LEGACY_TOMBSTONE, (self.legacy / 'README').read_bytes())
        row = mod.registry(self.store)
        self.assertEqual(('protected', 'cleanup'), (row['authority'], row['status']))
        self.assert_archive(row)
        events = []
        save = mod._save
        def checked_save(store, row):
            if row['status'] == 'complete':
                self.assert_cleanup_durable(events, row)
                events.append('complete')
            return save(store, row)
        with self.record_syncs(events), self.record_tombstone_publications(events), \
                mock.patch.object(mod, '_save', side_effect=checked_save):
            result = self.migrate()
        self.assertEqual('complete', result['status'])
        self.assertIn('complete', events)
        self.assert_archive(result)

    @requirements('GL-STORE-4-A2')
    def test_a2_durable_atomic_write_reports_file_and_directory_sync_errors(self):
        records = self.module().runner_records
        real_sync = os.fsync
        path = self.legacy / 'durable-record'
        for anchor in (None, self.project):
            for directory in (False, True):
                with self.subTest(anchor=anchor, directory=directory):
                    def fail_sync(fd):
                        if stat.S_ISDIR(os.fstat(fd).st_mode) == directory:
                            raise OSError('injected durability failure')
                        return real_sync(fd)
                    with mock.patch.object(os, 'fsync', side_effect=fail_sync):
                        with self.assertRaisesRegex(OSError, 'injected durability failure'):
                            records.atomic_write(path, b'preserved', durable=True, anchor=anchor, confirm=True)
                    records.atomic_write(path, b'retried', durable=True, anchor=anchor, confirm=True)
                    self.assertEqual(b'retried', path.read_bytes())
                    # D1257: without confirm a file-sync error still propagates, but a directory-sync error is tolerated
                    # (file systems that refuse directory syncs keep ordinary state saves working).
                    with mock.patch.object(os, 'fsync', side_effect=fail_sync):
                        if directory:
                            records.atomic_write(path, b'tolerated', durable=True, anchor=anchor)
                            self.assertEqual(b'tolerated', path.read_bytes())
                        else:
                            with self.assertRaisesRegex(OSError, 'injected durability failure'):
                                records.atomic_write(path, b'refused', durable=True, anchor=anchor)

    @requirements('GL-STORE-4-A2')
    def test_a2_registry_save_reports_directory_sync_failure(self):
        mod = self.module()
        self.migrate(inspect_custody=None)
        row = mod.registry(self.store)
        real_sync = os.fsync
        parent_sync = self.sync_event(self.store.root)
        def fail_sync(fd):
            info = os.fstat(fd)
            if ('sync', info.st_dev, info.st_ino) == parent_sync:
                raise OSError('injected registry directory sync failure')
            return real_sync(fd)
        with mock.patch.object(os, 'fsync', side_effect=fail_sync):
            with self.assertRaisesRegex(OSError, 'injected registry directory sync failure'):
                mod._save(self.store, row)
        events = []
        with self.record_syncs(events):
            mod._save(self.store, row)
        file_sync = self.sync_event(self.store.root / mod.REGISTRY)
        self.assertEqual([file_sync, parent_sync], events)
        self.assertEqual(row, mod.registry(self.store))

    @requirements('GL-STORE-4-R2-F2')
    def test_r2_f2_invalid_status_manifest_refuses_before_cleanup(self):
        mod = self.module()
        def crash(step):
            if step == 'switched':
                raise InterruptedError(step)
        with self.assertRaises(InterruptedError):
            self.migrate(checkpoint=crash)
        valid = mod.registry(self.store)
        malformed = [None, [], {'../outside': 'a' * 64}, {'.orch/state.json': 'bad'},
                     {'.orch/MIGRATION_FENCE': 'a' * 64}, {'.orch//state.json': 'a' * 64}]
        rows = [{k: v for k, v in valid.items() if k != 'manifest'}]
        rows += [{**valid, 'manifest': manifest} for manifest in malformed]
        rows += [{**valid, 'status': status} for status in (None, 'fenced', 'unknown')]
        rows += [{**valid, 'status': 'complete', 'manifest': None}]
        for row in rows:
            with self.subTest(row=row):
                mod._save(self.store, row)
                with self.assertRaises(mod.MigrationHeld):
                    mod.registry(self.store)
                with mock.patch.object(mod, '_cleanup') as cleanup:
                    result = self.migrate()
                self.assertEqual('held', result['status'])
                self.assertIn('registry', result['message'])
                cleanup.assert_not_called()
        for name, raw in self.original.items():
            self.assertEqual(raw, (self.project / name).read_bytes())

    @requirements('GL-STORE-4-R2-F3')
    def test_r2_f3_new_readme_after_switch_holds_plainly(self):
        def edit(step):
            if step == 'switched':
                (self.legacy / 'README').write_bytes(b'new owner instructions')
        for options in ({'checkpoint': edit}, {}):
            try:
                result = self.migrate(**options)
            except ValueError as error:
                self.fail('Tombstone refusal must return a held result: ' + str(error))
            self.assertEqual('held', result['status'])
            self.assertEqual('protected', result['authority'])
            self.assertIn('README', result['message'])
            self.assertEqual(b'new owner instructions', (self.legacy / 'README').read_bytes())
            self.assertEqual('cleanup', self.module().registry(self.store)['status'])

    @requirements('GL-STORE-4-R2-F4')
    def test_r2_f4_busy_legacy_lock_refuses_with_retry(self):
        mod = self.module()
        self.migrate(inspect_custody=None)
        before = self.store.read(mod.REGISTRY)
        fd = mod.runner_records.open_lock(self.legacy / 'runner.lock', self.project)
        try:
            mod.fcntl.flock(fd, mod.fcntl.LOCK_EX | mod.fcntl.LOCK_NB)
            try:
                with self.assertRaisesRegex(mod.MigrationHeld, 'busy.*retry'):
                    mod.abort(self.project, self.state)
            except BlockingIOError:
                self.fail('Busy legacy lock must be a plain MigrationHeld with retry advice')
        finally:
            os.close(fd)
        self.assertEqual(before, self.store.read(mod.REGISTRY))
        self.assertTrue((self.legacy / mod.FENCE).exists())

    @requirements('GL-STORE-4-R2-F4')
    def test_r2_f4_abort_removals_are_durable_in_order(self):
        mod = self.module()
        self.migrate(inspect_custody=None)
        events = []
        unlink = os.unlink
        def record_unlink(name, *args, **kwargs):
            result = unlink(name, *args, **kwargs)
            events.append(('unlink', name))
            return result
        with self.record_syncs(events), mock.patch.object(os, 'unlink', side_effect=record_unlink):
            self.assertEqual('aborted', mod.abort(self.project, self.state)['status'])
        expected = [('unlink', mod.FENCE), self.sync_event(self.legacy),
                    ('unlink', mod.REGISTRY), self.sync_event(self.store.root)]
        self.assertEqual(expected, [event for event in events if event in expected])

    @requirements('GL-STORE-4-R2-F4')
    def test_r2_f4_abort_retry_syncs_already_absent_marker(self):
        mod = self.module()
        self.migrate(inspect_custody=None)
        unlink = os.unlink
        def crash(name, *args, **kwargs):
            result = unlink(name, *args, **kwargs)
            if name == mod.FENCE:
                raise InterruptedError('after marker unlink')
            return result
        with mock.patch.object(os, 'unlink', side_effect=crash):
            with self.assertRaises(InterruptedError):
                mod.abort(self.project, self.state)
        self.assertTrue(mod.pending(self.store))
        self.assertFalse((self.legacy / mod.FENCE).exists())
        events = []
        def checked_unlink(name, *args, **kwargs):
            if name == mod.REGISTRY:
                self.assertIn(self.sync_event(self.legacy), events)
            return unlink(name, *args, **kwargs)
        with self.record_syncs(events), mock.patch.object(os, 'unlink', side_effect=checked_unlink):
            self.assertEqual('aborted', mod.abort(self.project, self.state)['status'])
        self.assertIn(self.sync_event(self.store.root), events)

    @requirements('GL-STORE-4-R2-F5')
    def test_r2_f5_mutating_owner_commands_explain_busy_retry(self):
        commands = [('pause',), ('say', 'message'), ('resume',), ('phase-done',),
                    ('handoff-now',), ('record',), ('handoff-get',), ('release-custody',),
                    ('policy', '{}')]
        with self.store.locked(), mock.patch.object(runner_store, 'LOCK_WAIT_SECONDS', 0):
            before = {p: p.read_bytes() for p in self.store.root.rglob('*') if p.is_file()}
            for command in commands:
                with self.subTest(command=command):
                    err = io.StringIO()
                    with contextlib.redirect_stderr(err):
                        try:
                            result = runner.main([*command, '--project', str(self.project)])
                        except runner_store.StoreBusy:
                            self.fail('Owner command must refuse plainly on store lock contention')
                    self.assertEqual(2, result)
                    self.assertIn(command[0].upper(), err.getvalue())
                    self.assertIn('busy', err.getvalue().lower())
                    self.assertIn('retry', err.getvalue().lower())
                    self.assertIn('migration', err.getvalue())
            self.assertEqual(before, {p: p.read_bytes() for p in self.store.root.rglob('*') if p.is_file()})
