"""GL-STORE-11: adversarial imports exercise the existing production record reader."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from codex_agents import runner_records as records
from test_framework import requirements


@requirements('GL-STORE-11', why_not_scenario='Real temporary files and injected read races exercise the host import boundary directly.')
class ImmutableImportsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.tmp).resolve()
        self.parent = self.root / 'child'
        self.parent.mkdir()
        self.path = self.parent / 'record.json'
        self.path.write_text('{"value": 1}')

    def test_symlink_or_parent_swap_is_refused(self):
        original = self.path.read_bytes()
        moved = self.root / 'moved'
        self.parent.rename(moved)
        self.parent.symlink_to(moved, target_is_directory=True)
        with self.assertRaises(OSError):
            records.read_bounded(self.path)
        self.parent.unlink()
        moved.rename(self.parent)
        real_read = os.read
        swapped = False

        def swap(fd, size):
            nonlocal swapped
            if not swapped:
                swapped = True
                self.parent.rename(moved)
                self.parent.mkdir()
                self.path.write_bytes(original)
            return real_read(fd, size)

        with mock.patch.object(os, 'read', side_effect=swap), self.assertRaises(OSError):
            records.read_bounded(self.path)

    def test_component_oserrors_are_named_import_refusals(self):
        from codex_agents import immutable_import
        for failure in (NotADirectoryError('component'), PermissionError('component'),
                        OSError('component')):
            with self.subTest(failure=type(failure).__name__):
                with mock.patch.object(immutable_import.os, 'open', side_effect=failure):
                    try:
                        immutable_import.snapshot(self.path, 128)
                    except OSError as caught:
                        self.assertIsInstance(caught, immutable_import.UnsafeImport)
                    else:
                        self.fail('unsafe component was accepted')
        self.assertEqual(b'{"value": 1}', immutable_import.snapshot(self.path, 128))

    def test_missing_import_remains_absent_and_symlink_component_is_named(self):
        from codex_agents import immutable_import
        with self.assertRaises(FileNotFoundError):
            immutable_import.snapshot(self.root / 'absent', 128)
        alias = self.root / 'alias'
        alias.symlink_to(self.path)
        for path in (alias, alias / 'leaf'):
            with self.subTest(path=str(path)):
                try:
                    immutable_import.snapshot(path, 128)
                except OSError as caught:
                    self.assertIsInstance(caught, immutable_import.UnsafeImport)
                    self.assertIn('must not be a symlink', str(caught))
                else:
                    self.fail('symlink was accepted')

    def test_hardlink_and_fifo_are_refused(self):
        os.link(self.path, self.root / 'alias')
        with self.assertRaises(OSError):
            records.read_bounded(self.path)
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaises(OSError):
            records.read_bounded(self.path)

    def test_growing_file_is_refused(self):
        real_read = os.read
        for payload in (b'{"value": 22}', b'{"value": 2}'):
            with self.subTest(payload=payload):
                self.path.write_text('{"value": 1}')
                changed = False

                def mutate(fd, size):
                    nonlocal changed
                    data = real_read(fd, size)
                    if not changed:
                        changed = True
                        self.path.write_bytes(payload)
                    return data

                with mock.patch.object(os, 'read', side_effect=mutate), self.assertRaises(OSError):
                    records.read_bounded(self.path, 1000)

    def test_malformed_or_deep_json_is_refused(self):
        for value in ('{"value":' , '{"value":' + '[' * 80 + '0' + ']' * 80 + '}'):
            self.path.write_text(value)
            self.assertIsNone(records._read_json(self.path))
        self.path.write_text(json.dumps({'value': [1, 2]}))
        self.assertEqual({'value': [1, 2]}, records._read_json(self.path))

    def test_snapshot_bounds_release_after_refusal(self):
        self.path.write_bytes(b'x' * 129)
        with self.assertRaises(OSError):
            records.read_bounded(self.path, 128)
        self.path.write_bytes(b'ok')
        self.assertEqual(b'ok', records.read_bounded(self.path, 128))

    def test_handoff_uses_the_immutable_import(self):
        from codex_agents.runner_handoff import read_handoff
        os.link(self.path, self.root / 'alias')
        text, error = read_handoff(self.path, {})
        self.assertIsNone(text)
        self.assertIsNotNone(error)

    def test_archive_and_goal_readers_refuse_hardlinks(self):
        from codex_agents import runner_archive, orch_goal
        os.link(self.path, self.root / 'alias')
        for reader in (lambda: runner_archive._files(self.parent),
                       lambda: orch_goal._read(self.path, {})):
            with self.subTest(reader=reader), self.assertRaises((OSError, ValueError)):
                reader()

    def test_runtime_attachment_reader_refuses_hardlinks(self):
        from codex_agents import host_commands
        os.link(self.path, self.root / 'alias')
        with self.assertRaises(host_commands.HostCommandError):
            host_commands._read_nofollow(self.parent, self.path.name, 4096)

    def test_out_of_scope_git_snapshot_is_removed(self):
        import inspect
        self.assertNotIn('git_snapshot', inspect.getsource(records.Records.snapshot_git))
        self.assertFalse(Path(records.__file__).with_name('git_snapshot.py').exists())

    def test_core_record_reader_refuses_hardlinks_and_deep_json(self):
        from codex_agents import core_api
        os.link(self.path, self.root / 'alias')
        self.assertIsNone(core_api._read_json(self.path))
        self.path.unlink()
        self.path.write_text('{"value":' + '[' * 80 + '0' + ']' * 80 + '}')
        self.assertIsNone(core_api._read_json(self.path))

    def test_goal_attachment_refuses_hardlinks(self):
        from codex_agents import orch_goal
        os.link(self.path, self.root / 'alias')
        goal = object.__new__(orch_goal.GoalStore)
        with mock.patch.object(goal, 'import_markdown') as consume:
            with self.assertRaises(orch_goal.GoalRefused):
                goal.import_file(self.path)
            consume.assert_not_called()

    def test_command_stream_refuses_hardlinks_before_handler(self):
        from codex_agents.runner_intake import CommandLedger
        self.path.write_bytes(b'{"id":"C-1"}\n')
        os.link(self.path, self.root / 'alias')
        ledger = CommandLedger(self.path)
        seen = []
        ledger.read(seen.append)
        self.assertEqual([], seen)
        self.assertEqual(0, ledger.offset)

    def test_jsonl_tail_refuses_hardlinks_and_deep_json(self):
        from codex_agents import core_api
        self.path.write_bytes(b'{"id":"C-1"}\n')
        os.link(self.path, self.root / 'alias')
        self.assertEqual((None, -1, False), core_api._read_jsonl_file(self.path))
        self.path.unlink()
        self.path.write_text('{"x":' + '[' * 80 + '0' + ']' * 80 + '}\n')
        self.assertEqual(([], 1, False), core_api._read_jsonl_file(self.path))

    def test_changes_refuses_hardlinks(self):
        from codex_agents import core_api
        core = object.__new__(core_api.CoreService)
        core.records = self.parent
        core.clock = lambda: 0
        path = self.parent / 'changes.json'
        path.write_text(json.dumps({'v': 2, 'agents': [], 'dropped_agents': dict.fromkeys(
            ('count', 'files', 'commands', 'outside', 'unreadable'), 0)}))
        os.link(path, self.root / 'alias')
        self.assertEqual('unknown', core._changes_view()['agents'])

    def test_whole_history_refuses_over_bound_and_recovers(self):
        from codex_agents import core_api
        core = object.__new__(core_api.CoreService)
        core.records = self.parent
        core.clock = lambda: 0
        name, key = core_api.ID_SOURCES['C']
        path = self.parent / name
        path.write_text(json.dumps({key: 'C-99'}) + '\n' + ' ' * 128)
        with mock.patch.object(core_api, 'READ_MAX_BYTES', 64):
            with self.assertRaisesRegex(core_api.ApiError, 'cannot be read'):
                core._scan_max_id('C')
            path.write_text(json.dumps({key: 'C-99'}) + '\n')
            self.assertEqual(99, core._scan_max_id('C'))

    def scan_core(self):
        from codex_agents import core_api
        core = object.__new__(core_api.CoreService)
        core.records = self.parent
        core.clock = lambda: 0
        return core_api, core, core_api.ID_SOURCES['C']

    def test_one_line_longer_than_the_read_limit_is_refused_not_carried_without_bound(self):
        core_api, core, (name, key) = self.scan_core()
        path = self.parent / name
        path.write_text(json.dumps({key: 'C-9'}) + '\n' + 'x' * 4096)  # a line with no newline, far past the limit
        with mock.patch.object(core_api, 'READ_MAX_BYTES', 64):
            with self.assertRaisesRegex(core_api.ApiError, 'cannot be read'):
                core._scan_max_id('C')
            # A line AT the limit is still read: the carry is bounded by the read limit, not shorter.
            path.write_text(json.dumps({key: 'C-7'}) + '\n' + 'y' * 20)
            self.assertEqual(7, core._scan_max_id('C'))

    def test_a_line_is_read_at_exactly_the_limit_and_refused_one_byte_over_completed_or_not(self):
        core_api, core, (name, key) = self.scan_core()
        path = self.parent / name
        limit = 64

        def line(length, number):
            base = len(json.dumps({key: 'C-%d' % number, 'p': ''}))
            row = json.dumps({key: 'C-%d' % number, 'p': 'x' * (length - base)})
            self.assertEqual(length, len(row))
            return row
        with mock.patch.object(core_api, 'READ_MAX_BYTES', limit):
            for ending, label in (('\n', 'completed'), ('', 'unfinished')):
                with self.subTest(label=label):
                    path.write_text(line(limit, 7) + ending)
                    self.assertEqual(7, core._scan_max_id('C'))
                    path.write_text(line(limit + 1, 7) + ending)
                    with self.assertRaisesRegex(core_api.ApiError, 'cannot be read'):
                        core._scan_max_id('C')
            # A long completed line in the middle of a record is refused too, whatever follows it.
            path.write_text(line(limit, 3) + '\n' + line(limit + 1, 9) + '\n' + line(limit, 4) + '\n')
            with self.assertRaisesRegex(core_api.ApiError, 'cannot be read'):
                core._scan_max_id('C')

    def test_a_record_that_disappears_after_the_first_window_is_refused_not_absent(self):
        core_api, core, (name, key) = self.scan_core()
        path = self.parent / name
        path.write_text((json.dumps({key: 'C-3'}) + '\n') * 20)
        immutable = core_api._immutable()
        real, calls = immutable.snapshot_region, []

        def vanishing(target, offset, size):
            calls.append(offset)
            if len(calls) == 2:
                path.unlink()
            return real(target, offset, size)
        with mock.patch.object(core_api, 'READ_MAX_BYTES', 64), mock.patch.object(immutable, 'snapshot_region', vanishing):
            with self.assertRaisesRegex(core_api.ApiError, 'cannot be read'):
                core._scan_max_id('C')
        self.assertGreaterEqual(len(calls), 2)
        # A record that was never there is still simply absent (no id used yet).
        with mock.patch.object(core_api, 'READ_MAX_BYTES', 64):
            self.assertEqual(0, core._scan_max_id('C'))

    def test_health_priority_refuses_hardlinks(self):
        from codex_agents import health_spiral_drift as drift
        self.path.write_text('{"v":1,"steps":[]}')
        os.link(self.path, self.root / 'alias')
        with self.assertRaises(drift.InputInvalid):
            drift.read_priority(self.path)

    def test_tombstone_refuses_hardlinks(self):
        from codex_agents import runner
        runner.write_legacy_tombstone(self.parent)
        os.link(self.parent / '.orch/README', self.root / 'alias')
        with self.assertRaises((OSError, ValueError)):
            runner.write_legacy_tombstone(self.parent)

    def test_message_file_refuses_hardlinks_and_overflow(self):
        from codex_agents import runner
        reader = getattr(runner, '_message_file', None)
        self.assertTrue(callable(reader), 'message attachment needs the bounded immutable reader')
        os.link(self.path, self.root / 'alias')
        with self.assertRaises(OSError):
            reader(self.path)
        self.path.unlink()
        self.path.write_bytes(b'x' * 10001)
        with self.assertRaises(OSError):
            reader(self.path)
        self.path.write_text('safe')
        self.assertEqual('safe', reader(self.path))

    def test_last_message_refuses_hardlinks(self):
        from codex_agents.adapters import codex
        reader = getattr(codex, '_last_message', None)
        self.assertTrue(callable(reader), 'last-message needs the immutable reader')
        os.link(self.path, self.root / 'alias')
        with self.assertRaises(OSError):
            reader(self.path, 1024)

    def test_result_and_stream_refuse_deep_json(self):
        from codex_agents import bridge
        raw = '{"x":' + '[' * 80 + '0' + ']' * 80 + '}'
        with self.subTest(reader='result'):
            self.assertIsNone(bridge._result_object(raw))
        with self.assertRaises(bridge._Abort):
            bridge._deliver(raw.encode(), lambda frame: self.fail('deep frame delivered'))

    def test_catalogue_agent_and_markdown_refuse_hardlinks(self):
        from codex_agents import catalog
        from codex_agents.adapters.codex import _agent_candidate
        self.path.write_text('name="safe"\ndescription="safe"\ndeveloper_instructions="safe"\n')
        os.link(self.path, self.root / 'alias')
        with self.subTest(reader='toml'):
            self.assertTrue(_agent_candidate(self.path, 'project', self.parent)['errors'])
        with self.assertRaises(OSError):
            catalog._markdown_candidate(self.path, 'project', self.parent, 'agent', 'markdown', set())

    def test_discovery_policy_refuses_hardlinks(self):
        from codex_agents import catalog
        self.path.write_text(json.dumps({'duplicate_policy': 'error', 'sources': [
            {'id': 'project', 'kind': 'project', 'root': '.'}], 'allowed_mcp_servers': {}}))
        os.link(self.path, self.root / 'alias')
        with self.assertRaises(catalog.CatalogError):
            catalog.load_discovery_policy(self.path)

    def test_provider_configuration_refuses_hardlinks(self):
        from codex_agents import provider_registry
        self.path.write_text('{"schema_version":1,"revision":"r1"}')
        os.link(self.path, self.root / 'alias')
        with self.assertRaises(provider_registry.ConfigurationError):
            provider_registry.read_configuration(self.path, {'schema_version', 'revision'})

    def test_schema_reader_refuses_hardlinks(self):
        from codex_agents import model_catalogue
        os.link(self.path, self.root / 'alias')
        with mock.patch.object(model_catalogue, 'catalogue_schema', return_value={}):
            with self.assertRaises(OSError):
                model_catalogue.load_catalogue_schema(self.path, registry=None, catalogue=None)

    def test_command_windows_replay_and_mutation_are_safe(self):
        from codex_agents import runner_intake
        self.path.write_bytes(b'x\n' * 700000)
        ledger = runner_intake.CommandLedger(self.path)
        seen = []
        ledger.read(seen.append)
        first = ledger.offset
        self.assertGreater(first, runner_intake.HEAD_MAX)
        ledger.read(seen.append)
        self.assertEqual(700000, len(seen))
        ledger.read(seen.append)
        self.assertEqual(700000, len(seen))
        before = ledger.to_dict()
        real_read = os.read
        changed = False
        def mutate(fd, size):
            nonlocal changed
            data = real_read(fd, size)
            if not changed:
                changed = True
                with self.path.open('ab') as stream:
                    stream.write(b'new\n')
            return data
        with mock.patch.object(os, 'read', side_effect=mutate):
            ledger.read(lambda line: self.fail('mutating snapshot reached handler'))
        self.assertEqual(before, ledger.to_dict())
        ledger.read(seen.append)
        self.assertEqual(b'new', seen[-1])

    def test_health_parent_replacement_is_refused(self):
        from codex_agents import health_spiral_drift as drift
        self.path.write_text('{"v":1,"steps":[]}')
        descriptor = drift.open_records_dir(self.parent)
        try:
            self.parent.rename(self.root / 'old')
            self.parent.mkdir()
            self.path.write_text('{"v":1,"steps":[]}')
            with self.assertRaises(drift.InputInvalid):
                drift.read_priority(self.path, dir_fd=descriptor)
        finally:
            os.close(descriptor)

    def test_nonfinite_json_constants_are_refused_by_default(self):
        from codex_agents.immutable_import import parse_json
        for token in ('NaN', 'Infinity', '-Infinity'):
            with self.subTest(token=token), self.assertRaises(ValueError):
                parse_json('{"value":' + token + '}')
        self.assertEqual({'value': 2}, parse_json('{"value":2}', parse_int=int))
        self.assertEqual('custom', parse_json('NaN', parse_constant=lambda _: 'custom'))

    def test_moved_away_records_directory_is_refused(self):
        from codex_agents import health_spiral_drift as drift
        self.path.write_text('{"v":1,"steps":[]}')
        fd = drift.open_records_dir(self.parent)
        try:
            self.assertEqual([], drift.read_priority(self.path, dir_fd=fd))
            self.assertIsNone(drift.read_priority(self.parent / 'missing', dir_fd=fd))
            self.parent.rename(self.root / 'moved')
            with self.assertRaises(drift.InputInvalid):
                drift.read_priority(self.path, dir_fd=fd)
        finally:
            os.close(fd)

    def test_installed_policy_is_bounded_and_refuses_hardlinks(self):
        from codex_agents import installed_catalogue
        config = self.root / 'config'
        config.mkdir()
        policy = config / 'routing-policy.json'
        fake_module = self.root / 'codex_agents' / 'installed_catalogue.py'
        self.addCleanup(installed_catalogue.installed_policy.cache_clear)
        with mock.patch.object(installed_catalogue, '__file__', str(fake_module)):
            for payload, linked in ((b'{}', True), (b' ' * 1_048_577, False)):
                installed_catalogue.installed_policy.cache_clear()
                policy.write_bytes(payload)
                alias = self.root / 'alias'
                if linked:
                    os.link(policy, alias)
                try:
                    error = None
                    try:
                        installed_catalogue.installed_policy()
                    except (OSError, ValueError) as exc:
                        error = exc
                    with self.subTest(linked=linked):
                        self.assertIsInstance(error, OSError, 'unsafe policy must refuse before parsing')
                finally:
                    if linked:
                        alias.unlink()
            installed_catalogue.installed_policy.cache_clear()
            policy.write_text('{"safe":true}')
            self.assertEqual({'safe': True}, installed_catalogue.installed_policy())

    def test_main_handles_store_refusal_after_store_open(self):
        import contextlib
        import io
        from codex_agents import runner, runner_store
        store = mock.Mock(root=self.parent)
        store.locked.return_value = contextlib.nullcontext()
        store.read.return_value = None
        store.records.side_effect = runner_store.StoreRefused('unsafe_store', 'store changed')
        output = io.StringIO()
        with mock.patch.object(runner_store, 'open_owner_store', return_value=store), contextlib.redirect_stderr(output):
            try:
                result = runner.main(['record', 'step S26', '--project', str(self.root)])
            except runner_store.StoreRefused:
                self.fail('main leaked StoreRefused instead of returning a plain refusal')
        self.assertEqual(2, result)
        self.assertEqual('store changed\n', output.getvalue())

    def test_codex_emit_requires_initialized_closed_state(self):
        import queue
        from codex_agents.adapters.codex_runner import CodexTransport
        adapter = CodexTransport.__new__(CodexTransport)
        adapter.events = queue.Queue()
        with self.assertRaises(AttributeError):
            adapter._emit({'type': 'test'})
        self.assertTrue(adapter.events.empty())
        adapter._closed = False
        self.assertTrue(adapter._emit({'type': 'test'}))
        self.assertEqual({'type': 'test'}, adapter.events.get_nowait())
        adapter._closed = True
        self.assertFalse(adapter._emit({'type': 'closed'}))
        self.assertTrue(adapter.events.empty())

    def test_oversized_tombstone_keeps_valueerror_contract(self):
        from codex_agents import runner
        runner.write_legacy_tombstone(self.parent)
        readme = self.parent / '.orch/README'
        original = readme.read_bytes()
        readme.write_bytes(original + b'extra')
        error = None
        try:
            runner.write_legacy_tombstone(self.parent)
        except (OSError, ValueError) as exc:
            error = exc
        self.assertIsInstance(error, ValueError)
        self.assertEqual(original + b'extra', readme.read_bytes())

    def test_usage_rollout_refuses_hardlinks_and_changes_before_consuming(self):
        from codex_agents.adapters.runner_usage import TurnMeter
        self.path.write_text('{"type":"event_msg","payload":{"type":"token_count"}}\n')
        meter = TurnMeter(lambda: self.path, 0, lambda: 0)
        os.link(self.path, self.root / 'alias')
        meter.read()
        with self.subTest(case='hardlink'):
            self.assertEqual(0, meter.calls)
            self.assertEqual(0, meter._pos)
        (self.root / 'alias').unlink()
        meter = TurnMeter(lambda: self.path, 0, lambda: 0)
        real_read = os.read
        def mutate(fd, size):
            data = real_read(fd, size)
            self.path.write_bytes(b'changed\n')
            return data
        with mock.patch.object(os, 'read', side_effect=mutate):
            meter.read()
        with self.subTest(case='mutation'):
            self.assertEqual(0, meter.calls)
            self.assertEqual(0, meter._pos)
        meter = TurnMeter(lambda: self.path, 0, lambda: 0)
        self.path.write_text('{"type":"event_msg","payload":{"type":"token_count"}}\n')
        meter.read()
        self.assertEqual(1, meter.calls)

    def test_claude_stream_accepts_real_procgroup_lines_and_list_fixtures(self):
        import queue
        import threading
        from types import SimpleNamespace
        from codex_agents import runner_proc
        from codex_agents.adapters.claude_runner import ClaudeTransport

        lines = ['\n', 'malformed\n', '{"value":NaN}\n',
                 '{"value":' + '[' * 80 + '0' + ']' * 80 + '}\n',
                 '{"value":1}\n', '{"value":2}']
        for source in ('procgroup', 'list'):
            with self.subTest(source=source):
                group = SimpleNamespace(_abandon=threading.Event(), _reader=False, exited=lambda: True)
                if source == 'procgroup':
                    read_fd, write_fd = os.pipe()
                    pipe = self.enterContext(os.fdopen(read_fd, 'rb', buffering=0))
                    with os.fdopen(write_fd, 'wb', buffering=0) as writer:
                        writer.write(''.join(lines).encode())
                    group._p = SimpleNamespace(stdout=pipe)
                    group.stdout = runner_proc._Lines(group, linger=0)
                else:
                    group.stdout = lines
                q = queue.Queue(maxsize=8)
                try:
                    ClaudeTransport._read(group, q)
                except AttributeError as exc:
                    self.fail(f'Claude reader must support the stdout iterator: {exc}')
                self.assertEqual({'value': 1}, q.get_nowait())
                self.assertEqual({'value': 2}, q.get_nowait())
                self.assertEqual({'type': '_eof'}, q.get_nowait())
                self.assertTrue(q.empty())
                if source == 'procgroup':
                    self.assertFalse(group._reader)
                    self.assertTrue(pipe.closed)

    def test_claude_stream_refuses_nonfinite_deep_and_oversized_lines(self):
        import io
        import queue
        from types import SimpleNamespace
        from codex_agents.adapters.claude_runner import ClaudeTransport
        from codex_agents.runner_proc import LINE_MAX
        for raw in ('{"value":NaN}', '{"value":' + '[' * 80 + '0' + ']' * 80 + '}',
                    '{"value":"' + 'x' * LINE_MAX + '"}'):
            with self.subTest(raw=raw[:30]):
                q = queue.Queue()
                ClaudeTransport._read(SimpleNamespace(stdout=io.StringIO(raw + '\n')), q)
                self.assertEqual({'type': '_eof'}, q.get_nowait())
                self.assertTrue(q.empty())
        q = queue.Queue()
        ClaudeTransport._read(SimpleNamespace(stdout=io.StringIO('{"value":1}\n')), q)
        self.assertEqual({'value': 1}, q.get_nowait())
        self.assertEqual({'type': '_eof'}, q.get_nowait())

    def test_app_server_stream_refuses_nonfinite_and_deep_json(self):
        import time
        from types import SimpleNamespace
        from codex_agents.adapters.app_server import ReadOnlyAppServerSession
        class Refused(Exception):
            pass
        runtime = SimpleNamespace(MAX_OBSERVATION_BYTES=1 << 20, time=time, json=json,
                                  selectors=mock.MagicMock(), ContractError=Refused)
        for value in ('NaN', '[' * 80 + '0' + ']' * 80):
            session = ReadOnlyAppServerSession.__new__(ReadOnlyAppServerSession)
            session._runtime, session._timeout = runtime, 1
            session._process = mock.Mock()
            session._buffer = ('{"id":1,"result":{"value":' + value + '}}\n').encode()
            with self.subTest(value=value[:10]), self.assertRaises(Refused):
                session._response(1)
