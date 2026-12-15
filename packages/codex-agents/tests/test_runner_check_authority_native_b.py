"""U20 Stage E: the real protected entry and helper (part c of the runner authority tests).

Part of the split of test_runner_check_authority.py by test (decisions 490/517/528 precedent): this real-helper test starts processes
and runs about 40 s alone. The shared fixture stays in test_runner_check_authority_native.py; no test body changed.
"""

from test_framework import requirements
from tests import test_runner_check_authority_native as native
from tests.test_runner_check_authority import protected_runner_check


@requirements('U20-E1', 'U20-E2', 'U20-E3', 'U20-E4', 'GL-STORE-13',
              why_not_scenario='Real protected admission and helper with fake owner account and disabled model loop.')
class NativeEntryTests(native.NativeEntryBase):
    def test_real_helper_rereads_changed_registered_session(self):
        for action in ('unsandboxed', 'writes-copy', 'writes-state', 'writes-ancestor',
                       'writes-.codex', 'writes-.agents', 'writes-.git'):
            with self.subTest(action=action):
                owner, project, ledger = self.fixture()
                ledger.fixture.ledger.close()
                self.assertEqual('refused', protected_runner_check(
                    self, owner, project, ledger.fixture.state_root, mode='refuse:' + action))
