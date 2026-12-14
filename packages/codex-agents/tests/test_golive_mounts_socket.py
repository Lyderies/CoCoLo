"""U6C-FIX2-F2: a project inside the home plans with a real bound socket.

Moved unchanged from test_golive_mounts.MountPlanTests (D1690): these tests start a process or open a socket, so they run in the
integration layer (the unit/component layer guard refuses both). The fixtures are inherited from the original class;
every other inherited test is masked here and keeps running in test_golive_mounts.
"""
import unittest
from tests import test_golive_mounts as base
import socket

from test_framework import requirements


class MountPlanSocketTests(base.MountPlanTests):
    @requirements('U6C-FIX2-F2')
    def test_project_inside_home_with_real_socket_plans(self):
        self._project_below_home()
        with socket.socket(socket.AF_UNIX) as endpoint:
            endpoint.bind(str(self.owner_home / 'service.sock'))
            self.assertIsNotNone(self.plan())


for _name in unittest.TestLoader().getTestCaseNames(base.MountPlanTests):
    if _name not in vars(MountPlanSocketTests):
        setattr(MountPlanSocketTests, _name, None)
