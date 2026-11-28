"""T8h: test_setup_sh's wizard terminal tests, each body unchanged, driven in-process (part i).

Part i of the 0.8.76 split (decision 528: half of the tests of part c) of the 0.8.75 split of test_setup_wizard_direct.py by test (decision 490; decisions 423/439 precedent): the tests listed under "i" in wizard_direct_parts.py.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_setup_sh import WizardTerminalTests  # noqa: E402
from wizard_direct_driver import DirectDriverMixin  # noqa: E402
from wizard_direct_parts import restrict  # noqa: E402


class WizardDirectTests(DirectDriverMixin, WizardTerminalTests):
    pass


restrict(WizardDirectTests, "i")
del WizardTerminalTests  # Collected once, in its own module.

if __name__ == "__main__":
    unittest.main()
