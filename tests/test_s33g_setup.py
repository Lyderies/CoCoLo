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
