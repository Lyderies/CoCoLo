"""Primary-only S13H-U acceptance (active provider child part): real wizard, archived predecessor and provider child.

Run with a short TMPDIR outside the builder sandbox, after primary refreshes release digests.
"""
import os
import unittest

from tests.bytecode_takeover_native_support import TakeoverNativeSupport
from test_framework import requirements


@unittest.skipIf(os.environ.get('COCOLO_TEST_B4T_SKIP_SOCKETS') == '1',
                 'Primary rerun: native Unix sockets, process inspection and sandbox-exec are unavailable here')
class BytecodeTakeoverNativeActiveTests(TakeoverNativeSupport, unittest.TestCase):
    __why_not_scenario__ = 'Real archived services, real provider child and complete setup update in a disposable World.'

    @unittest.skipUnless(__import__('sys').platform == 'darwin', 'macOS only: the real-launch interposer is a macOS dylib')
    @requirements('S13H-U2', 'S13H-U3', 'S13H-U4', 'S13H-U6', 'RS-B-B4t-0')
    def test_B4t_0_active_child_update_keeps_old_folder_until_stop(self):
        self.update(active=True)


if __name__ == '__main__':
    unittest.main()
