"""S33G-SETUP: no wizard, provider, terminal or process is run."""
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from setup_wizard.flow import Wizard  # noqa: E402
from test_framework import requirements  # noqa: E402


class SetupClientRangeTests(unittest.TestCase):
    @requirements('S33G-SETUP')
    def test_setup_presents_catalogue_warnings_and_unknown(self):
        for status in ('outside', 'top', 'unknown', 'reviewed'):
            term = mock.Mock()
            owner_tool = mock.Mock(return_value=SimpleNamespace(returncode=0, stdout=json.dumps({
                'clients': [{'label': 'Third client', 'range': {'status': status, 'message': 'Plain range reason'}}]
            }).encode()))
            Wizard.client_range_warnings(SimpleNamespace(t=term, owner_tool=owner_tool))
            owner_tool.assert_called_once_with('client-ranges')
            if status == 'reviewed':
                term.list_add.assert_not_called()
            else:
                term.list_add.assert_called_once_with('warn', 'Third client: Plain range reason')

    @requirements('S33G-SETUP')
    def test_unreadable_range_is_unknown(self):
        term = mock.Mock()
        Wizard.client_range_warnings(SimpleNamespace(t=term, owner_tool=lambda *a: SimpleNamespace(returncode=2, stdout=b'')))
        self.assertIn('unknown', term.list_add.call_args.args[1])

    @requirements('S33G-M4')
    def test_both_wizard_harnesses_intercept_ranges_and_guard_resolution(self):
        import os
        import ast
        # Read the harness definitions without importing its machine preflight
        # (which intentionally starts trusted Python at import time).
        root = Path(__file__).parent
        harness = ast.parse((root / 'wizard_direct_driver.py').read_text())
        cls = next(n for n in harness.body if isinstance(n, ast.ClassDef) and n.name == 'DirectDriverMixin')
        wrapper = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == '_wrapper')
        namespace = {'os': os, 'Path': Path, 'TRUSTED_PY': '/fake/python'}
        exec(compile(ast.Module(body=[wrapper], type_ignores=[]), '<wizard fake wrapper>', 'exec'), namespace)
        source = (root / 'test_setup_sh.py').read_text()
        assignment = next(n for n in ast.parse(source).body if isinstance(n, ast.Assign)
                          and any(isinstance(t, ast.Name) and t.id == 'CLIENT_TOOL' for t in n.targets))
        CLIENT_TOOL = ast.literal_eval(assignment.value)
        driver = SimpleNamespace()
        driver.fakes = Path('/fake')
        driver._log_launch = mock.Mock()
        driver._process = mock.Mock(return_value=(0, b'{}', b''))
        driver._real = mock.Mock(side_effect=AssertionError('real provider diagnostic escaped fake routing'))
        with mock.patch.dict(os.environ, {'FAKE_CLIENT_DIRS': '/fake'}, clear=True):
            namespace['_wrapper'](driver, ['/scripts/attest.py', 'client-ranges'])
        self.assertIn('fake_client_tool.py', driver._process.call_args.args[0][4])
        shim = (root / 'inproc_shim.py').read_text()  # ONE-4 (U1a): the real-run stand-in's branch moved here
        self.assertIn('attest.py client-ranges', shim)
        self.assertIn('real provider executable', shim)
        self.assertIn('real provider executable', CLIENT_TOOL)
        # Execute the actual fake-tool guard with an intentionally escaped resolver.
        import types
        providers = types.SimpleNamespace(resolve_client=lambda *a, **k: ('/real/claude', 'a'*64))
        module = types.SimpleNamespace(clone_module=lambda name: providers)
        module.owner_tool = lambda args: providers.resolve_client('builtin.claude')
        spec = types.SimpleNamespace(loader=types.SimpleNamespace(exec_module=lambda obj: None))
        with mock.patch('importlib.util.spec_from_file_location', return_value=spec), \
             mock.patch('importlib.util.module_from_spec', return_value=module), \
             mock.patch.dict(os.environ, {'FAKE_CLIENT_DIRS': '/fake'}), \
             mock.patch('sys.argv', ['fake_client_tool.py', '/scripts/attest.py', 'client-ranges']):
            with self.assertRaisesRegex(AssertionError, 'real provider executable'):
                exec(CLIENT_TOOL, {})
