"""S26 go-live U9 (GL-SCOPE-2-G2): release custody check with a real finished process.

Moved unchanged from test_golive_scope.BillingScopeTests (D1690): these tests start a process or open a socket, so they run in the
integration layer (the unit/component layer guard refuses both). The fixtures are inherited from the original class;
every other inherited test is masked here and keeps running in test_golive_scope.
"""
import unittest
from tests import test_golive_scope as base
from unittest import mock

from test_framework import requirements


class BillingScopeProcessTests(base.BillingScopeTests):
    @requirements('GL-SCOPE-2-G2')
    def test_g2_release_never_reads_unknown_custody_as_absence(self):
        # U17g decision 2 (D1250): a null custody.json, or a legacy state.json that cannot be read or has the wrong shape
        # while no current custody supersedes it, is unknown custody: the release refuses and keeps the record.
        from codex_agents import runner, runner_store
        state, store, record = self.release_fixture()
        folder = store.root.parent / runner_store.STORE_FOLDER
        cases = {'null custody': ('custody.json', 'null', 0o600),
                 'corrupt legacy': ('state.json', '{not json', 0o600),
                 'legacy wrong shape': ('state.json', '{"unfinished_groups": "123"}', 0o600),
                 'legacy not an object': ('state.json', '[1, 2]', 0o600),
                 'legacy unreadable': ('state.json', '{"unfinished_groups": []}', 0o000),
                 # U17g decision 3 (D1252): a pid no runner could own, or a missing or null list, is unknown too.
                 'legacy pid 0': ('state.json', '{"unfinished_groups": [0]}', 0o600),
                 'legacy negative pid': ('state.json', '{"unfinished_groups": [-7]}', 0o600),
                 'legacy pid 1': ('state.json', '{"unfinished_groups": [1]}', 0o600),
                 'legacy list missing': ('state.json', '{}', 0o600),
                 'legacy list null': ('state.json', '{"unfinished_groups": null}', 0o600)}
        for label, (name, text, mode) in cases.items():
            with self.subTest(label):
                record.write_text('unreadable JSON')   # each case starts with the record present
                path = folder / name
                path.write_text(text)
                path.chmod(mode)
                try:
                    with mock.patch('codex_agents.collector_paths.default_state_root', return_value=state):
                        code, message = runner.release_billing_record(store, record.name)
                finally:
                    path.chmod(0o600)
                    path.unlink()
                self.assertEqual(1, code, message)
                self.assertTrue(record.exists(), 'released with unknown custody: ' + label)
        # Control: a readable legacy state with no unfinished groups is proven-empty custody and releases.
        record.write_text('unreadable JSON')
        (folder / 'state.json').write_text('{"unfinished_groups": []}')
        with mock.patch('codex_agents.collector_paths.default_state_root', return_value=state):
            code, message = runner.release_billing_record(store, record.name)
        self.assertEqual(0, code, message)
        self.assertFalse(record.exists())
        # Control (D1252): a runner-written list naming a real pid (a finished process, proven gone) still releases.
        import subprocess
        import sys
        ended = subprocess.Popen([sys.executable, '-c', 'pass'])
        ended.wait()
        record.write_text('unreadable JSON')
        (folder / 'state.json').write_text('{"unfinished_groups": [%d]}' % ended.pid)
        with mock.patch('codex_agents.collector_paths.default_state_root', return_value=state):
            code, message = runner.release_billing_record(store, record.name)
        self.assertEqual(0, code, message)
        self.assertFalse(record.exists())


for _name in unittest.TestLoader().getTestCaseNames(base.BillingScopeTests):
    if _name not in vars(BillingScopeProcessTests):
        setattr(BillingScopeProcessTests, _name, None)
