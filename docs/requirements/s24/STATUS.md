# S24 offline test container and receipt: round 2 committed, fakes only

Round 2 (fix of the Codex review NOT-READY, `reviews/040-s24/RESULT-codex-review.md` in the control project):
requirement sub-IDs S24-1a, 1b, 2a, 2b, 4a, 4b, 5a, 6a, 7a in `docs/requirements/s24.md` and
`tests/requirements/s24.json`; 21 new tests (38 in the module, ~18 s). Red run `red-r2.txt` (new tests on the
d511f9ef code; pre-existing tests also error there only because the round-2 fixtures use the stricter
interfaces), green run `green-r2.txt`. Assertions: none changed (see assertions.md, round 2).

- S24-2a: `_rebuild` applies the patch to the COMPLETE base (less the host's verifier inputs, which
  `ensure_receipt(verifier_inputs=...)` must give exactly as S23 got them: digest = envelope
  `verifier_inputs_digest`, else `verifier_inputs_mismatch`), then compares with the manifest both ways.
- S24-2b: `representable()` refuses NFKC-casefold collisions (`candidate_unrepresentable`) in the rebuild and in
  the runner; `staged_tree_problems()` re-reads the stage before launch (`stage_mismatch`). DECISION: empty
  directories are NOT represented (a candidate is a set of files, like a Git tree); an empty folder in the
  stage refuses.
- S24-1a: `RunRequest.image`; the runner refuses another image before podman, reads `ImageName` back from inspect;
  `ensure_receipt` refuses an outcome image that is not the requested one; the receipt records the image run.
- S24-1b: `ContainerTestRunner(runtime, config, journal=...)`: no default journal (refuses `journal_missing`
  before any file/podman work); the journal is the `launch` record callback (identity before create). New
  public `ContainerRuntime.inspect_container / wait_container / container_logs(limit=)`; no private calls left.
- S24-4a/4b: both streams captured whole (`MAX_CAPTURE_BYTES` 16 MiB per stream, more = no receipt), digests
  over complete streams (`output_sha256`, `stderr_sha256`, sizes) in the result digest; display tail bounded and
  includes stderr; `count_tests(stdout, stderr)` (disagreeing = unknown); `passed` needs exit 0 and >= 1 counted
  test; `test_count_unknown` flagged whenever the count is unknown.
- S24-5a: `test_control_changed` (gate_policy runs-code-later files incl. conftest/pytest.ini/tox.ini/
  sitecustomize/.pth/jest..., plus nose2.cfg/unittest.cfg/pytest.toml, `__init__.py` in test folders, files the
  command names, test sections of setup.cfg/pyproject.toml/package.json, collection/runner hooks in tests or
  helpers, added stdlib-shadowing modules), `test_support_added` (unknown added file under a test path), command
  scope (named folders, unittest `-s`/`-p`), helpers imported by tests (ast, never imported) get the skip/assert/
  definition checks.
- S24-6a: `base_test_count` in `binding_key` and `verify(..., base_test_count=)`.
- S24-7a: `receipt.lock` (0600, flock) around prune+write; `load` refuses a receipt not mode 0600.

Open for the owner's real-container step (not doable with fakes): confirm podman reports `ImageName` as the exact
pinned reference and that `podman logs` keeps stdout and stderr apart for the test container.

## Round 1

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
- (Round 1, fixed in round 2 by S24-1b) `ContainerTestRunner` called `ContainerRuntime._inspect/_podman` and passed a
  no-op journal record. S28/S26 must still supply the durable journal itself and the signed-in-free reviewed image.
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
