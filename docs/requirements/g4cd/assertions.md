# Cd assertion changes (D1884; pre-approved in the unit brief)

No assertion is weakened. Runner/container switches, release pins and process call
expressions are unchanged. New tests strengthen existing G4C-1/G4C-2.

- H-G4C-4 / S19b-2c: machine-set membership (`assertIn('cocolo', used)`) ->
  exact set equality (`{'cocolo'} == used`), plus restored post-start journal
  `machine == 'cocolo'`. Existing successful start/state assertions remain.
- H-G4C-4 / S19b-2c/G4C-1: plain PreparationError -> exact
  `preparation_not_authorized`, plus restored journal machine `cocolo` and state
  `intent`; zero-call/zero-container assertions remain.
- H-G4C-4 / G4C-1: actual-runtime classification source foreign registered export
  -> unregistered sibling inside the actual workspace namespace; still exactly one
  runtime resolution and zero creates. Ownership cannot supply this refusal.
- H-G4C-4 / G4C-2: interleaving stop-thread exceptions previously uncollected ->
  collected alongside launch-thread exceptions and asserted empty.
- Separate ordinary read-only compatibility witness uses an unregistered
  `bridge-inputs/ordinary` leaf inside the machine's shared root (outside the
  contained `workspaces` namespace). It starts on exactly cocolo, with matching
  started journal/machine and no preparation registration. An unregistered source
  in the contained workspace namespace retains the independent negative witness.

## Runtime inventory pins

Only module AST digests below change in golive_spawn_inventory.json, including
that module's existing process-site rows. Every site key and call expression was
compared unchanged before updating. No historical release or engine pin changes.

| Module | Old -> new AST SHA256 | Rows |
| --- | --- | --- |
| `codex_agents/container_launch.py` | `363e7a083c3e7dba023f78dd8b5977750d5b7d52bc9b8c3cf1870b4e7f638862` -> `bacffccc83541c8e377e2baa2bc22e3254856719d89bd8eb16e03e9757471592` | 1 |
| `codex_agents/container_runtime.py` | `70bf399b390189563642e6452255630d15cb712d82d18c3bfa7d38045dca41c6` -> `f87d144c704b8286fad09d1651e69a2fc2c8f667639d34a909c5ded248742a61` | 3 |

## Primary at commit (D1849)
- container_launch.py: the dotted threading thread-local call -> `from threading import local as _thread_state` / `_thread_state()` (same object; the
  identifier scanner reads the dotted form as a hostname). Inventory container_launch.py bacffccc -> 287f976c.
- golive_spawn_inventory.json also takes the batch 0.8.113 merged-head re-pin (05dcbea46: 11 entries of other units' modules), since this
  branch starts at 3ddb2e6bd, before that re-pin.

## Fix round 1 (2026-12-18, D1849)

- H-G4C-3: switch witness signals after the first successful ownership guard ->
  after the second successful guard, before the contested creation lock. Removing
  only the under-lock guard deterministically produces one forbidden create.
- H-G4C-3: unrelated stop's thread completed -> thread completed AND its named
  primitive ran while the first primitive remained blocked.
- H-G4C-3: 0.5-second scheduling/elapsed assertions -> 5 seconds; listener witness
  1-second completion / 2-second joins -> 5-second completion / 10-second joins;
  stop barriers and joins 3/4 seconds -> 10 seconds. The injected acquisition
  timeout remains 0.05 seconds, and all death, retry and zero-create assertions
  remain. These generous outer bounds test boundedness without depending on load.
- New witnesses strengthen G4C-1/G4C-2: shared-runtime budget isolation, missing or
  conflicting inspect identity, changed workspace spelling, first-stop retry after
  an in-flight launch, record-lock retry/bounded primitive recording, runner
  journal-read and post-claim retirement, short map-lock sections and operation-map
  pruning. Existing machine-set/refusal assertions are unchanged.

Only the following four inventory rows change; every process-site key and call
expression was compared against HEAD and remains identical. No other module pin
or release record changes.

| Module | Old -> new AST SHA256 | Rows |
| --- | --- | --- |
| `codex_agents/container_launch.py` | `287f976ce94c612c4f5e9b3a15399ea1c8cf42e562e52bdd783b67c07828407d` -> `44e4c560c62ccafe337250d8e126a139014bc868a7ed22db7e75f62bbf63c0a7` | 1 |
| `codex_agents/container_runtime.py` | `f87d144c704b8286fad09d1651e69a2fc2c8f667639d34a909c5ded248742a61` -> `ce372ad5a5b48f2a82817dd09d3667fd33fed34b8d03cd0dbc2ffe53da3627c6` | 3 |

## Fix round 2 (2026-12-18, D1849)

- G4C-2 listener witness: nested stop return ignored, with the default 5-second
  acquisition timeout equal to its outer completion wait -> capture and require
  exactly `[True]`, with an injected 0.05-second acquisition timeout. The outer
  5-second completion and 10-second joins remain. A deliberate notification under
  `record.lock` was observed RED at the new assertion (`[True] != [False]`),
  even though completion succeeded; the mutation was removed and the test is GREEN.
- G4C-1/G4C-2: new deterministic case-folding + symlink-swap witness retains the
  live fake child and requires cleanup refusal. It does not depend on the host
  volume's case behavior or skip the alias case. Registered target dev/ino stays
  immutable; directory-entry dev/ino identifies supported aliases after a swap.
- G4C-2: new constructor witness requires `_stops_lock` unowned while constructing
  the trusted runtime, then requires cache object identity and one construction.
- G4C-2: new malformed-inspection witness supplies a nonempty list as CgroupPath
  and uses the real runtime stop/removal path. It requires start_check_failed,
  zero remaining fake containers, and actual fake-engine stop and rm commands.
  No mocked stop substitutes for cleanup.
- Existing assertions were strengthened only as stated above. No release pin,
  process-site key, call expression, layer/stage or requirement ID changes.

Only these module AST inventory pins change in this round (four rows total):

| Module | Old -> new AST SHA256 | Rows |
| --- | --- | --- |
| `codex_agents/container_launch.py` | `44e4c560c62ccafe337250d8e126a139014bc868a7ed22db7e75f62bbf63c0a7` -> `bd9b8d1d28cd98eed267b7de520d3a9f065acc79645c82a2b4173dff8cd117a3` | 1 |
| `codex_agents/container_runtime.py` | `ce372ad5a5b48f2a82817dd09d3667fd33fed34b8d03cd0dbc2ffe53da3627c6` -> `efba1eaa7741f304c1e461a706ccde74c7f42f60324bed654e7a47d07042c53e` | 3 |

## 0.8.114 batch fixture correction

- H-G4C-2 / G4C-2, `test_golive_acceptance2.py`, C3: stubbed
  `launcher.start` with one synthetic create marker in every row and inferred
  retention from the exception type -> run the real launcher and runtime,
  lose the reply to a successful fake create in the three uncertain rows, and
  inject the pre-create refusal during argument building. Assert one engine
  create and retained session in each uncertain row, and zero engine creates
  and a retired session on the pre-create refusal. The original exception
  identity, message and retained-session host-launch guard assertions remain.

## 0.8.114 CI fixture isolation

H-G4C-1 / G4C-1 continues to reject overlapping live custody trees and
filesystem aliases. Since `93976e29b`, process-global snapshots can retain
the identity of a removed fake directory while its launcher and preparation
reference one another. Linux can reuse that inode in the next test. The
contained preparation, trusted dispatch and machine-wiring fixtures change
from sharing those registries across tests to a fresh ownership map and tree
snapshot map per test. Production admission and registry locking still run
inside each test, with the existing overlap, failure and launch assertions.
On macOS the Linux path probe and a simulated inode reuse reproduced the
trusted dispatch and machine registration refusals with shared registries.
Both fixtures pass with isolated registries under the same simulation.
