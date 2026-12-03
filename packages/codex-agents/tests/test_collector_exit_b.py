"""Part b of the collector-exit process tests (the same class as test_collector_exit, the tests listed there as PART_B)."""
from tests.support import ORCHESTRATION_ROOT, TEMP_ROOT  # noqa: F401  (bootstraps the import path)
import unittest

import tests.collector_exit_support as support
import tests.test_collector_exit as part_a


class CollectorExitProcessTests(support.CollectorExitProcessBase):
    """Part b: the self-restart, stuck-account and signal tests."""


for _name in dir(CollectorExitProcessTests):
    if _name.startswith("test_") and _name not in part_a.PART_B:
        setattr(CollectorExitProcessTests, _name, None)


if __name__ == "__main__":
    unittest.main()
