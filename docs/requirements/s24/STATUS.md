# S24 offline test container and receipt: committed, fakes only

Branch `feat/s24-test-receipt` from accepted S20 `f97d829b`. Requirements `docs/requirements/s24.md` (S24-1..9),
registered in `tests/requirements/s24.json`; red run `red.txt` (17 tests: 21 errors + 1 failure on the unchanged
base), green run `green.txt`. Code: `codex_agents/test_receipt.py` (new, in RUNTIME_FILES, sorted position).
Tests: `packages/codex-agents/tests/test_test_receipt.py` (17 tests, 8.9 s). Lifetime caps listed in
`tests/lifetime_caps.json` (five `test_receipt.py::` sites). No existing assertion changed (see assertions.md).

HARD LIMITS kept: no podman or docker command, no image build or pull, no network, no sign-in; every container is a
fake podman; `container_launch.SETTINGS` stays None; no VERSION bump and no release digest refresh.

## What exists
- `verify_envelope` (S24-3): re-derives every digest from the S23 envelope's canonical bytes; nothing else runs first.
- `load_base_snapshot` / `BaseSnapshot` and `rebuild_candidate` (S24-2): the tested tree is rebuilt from the owner's
  committed base plus the decoded patch and must match the sealed manifest entry by entry.
- `ContainerTestRunner` (S24-1): S20 start builder through `ContainerRuntime.launch` with `network=None`
  (`--network=none`), read-only /workspace, no dependency mounts; `offline_readback_problems` re-reads network mode,
  attached networks, init and read-only root; a mismatch issues no receipt.
- `Receipt` / `ReceiptStore` (S24-4, S24-7): HMAC-sealed (per-store 0600 key), canonical JSON, atomic fsync writes,
  owner-only 0700 folder, MAX_RECEIPTS=256 (oldest evicted, new always accepted), output tail <= 4 KiB, <= 64 KiB each.
- `weakness_flags` (S24-5): test_file_deleted, test_file_changed, test_skipped, assertions_removed, test_count_lower,
  total_test_count_lower, test_count_unknown, no_tests_run. `weakened` = any flag (a modified test file is flagged by
  design; a purely added test file is not).
- `ensure_receipt` (S24-6): same inputs reuse a passing sealed receipt; a changed base is refused (`base_changed`),
  never tested on the old candidate; a new envelope on the new base retests.
- `POLICY` (S24-8): the single interim configuration point (choice 14 committed tools only, choice 18 retest).

## Interim readings and open points (owner/primary)
- Choice 14 is OPEN: implemented fail-closed as committed tools only (no dependency mounts, no network setup).
  Approved read-only dependency folders would need a new `POLICY.dependencies` value and mounts; today it refuses
  `policy_unsupported`.
- Choice 18: refuse-and-retest on a changed base; no rebase or three-way merge happens here (S28 re-extracts).
- Interim, to confirm: the test command is chosen by the trusted caller (S28), never by the child.
- Weakening checks are tripwires on text patterns (decoded-in-comment asserts, renamed or moved tests, tests
  generated at run time can evade); S25's independent review remains the real gate.
- `ContainerTestRunner` calls `ContainerRuntime._inspect/_podman` (same package, no public wait/logs API) and passes a
  no-op journal record: S28/S26 must supply the intent/journal wiring and the signed-in-free reviewed image.
- The candidate is mounted read-only; suites that write into their tree need a decision (writable disposable copy
  would be safe, since it is a host-made copy deleted afterwards).

## Owner steps (real container run) - none done here
1. Review and record the image output digest in `child-image-recipe.json` (still `output_image: null`).
2. On the owner's CoCoLo machine run one real offline test container (podman machine) against a sample envelope and
   confirm `--network=none`, init, read-only root and that `unshare`/network calls fail inside; confirm the receipt
   file appears under the receipts folder with mode 0600 and verifies.
3. Decide choices 14 and 18 finally (and whether the candidate mount should be writable).

## Primary follow-ups
- `tests.test_runtime_release` fails only on the recorded runtime digest (expected: new runtime file, digest refresh
  and VERSION are the primary's release bookkeeping).
- After merge: regenerate `scripts/test-requirements.json` twice and run `root:test_generate_test_metadata`.
- Modules run here (named, COCOLO_SKIP_REAL_PODMAN=1): test_test_receipt, test_lifetime_cap_guard,
  test_runtime_release, test_s17c_installed_catalogue, test_provider_restrictions, root test_generate_test_metadata,
  root test_test_framework_guards: all green except the expected digest mismatch; ruff check . clean.
