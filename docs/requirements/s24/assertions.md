# S24 existing assertions changed

None. Every existing test file is byte-identical; only registries gained rows (layers, stages, timings, requirement
catalogue, lifetime_caps.json) and `RUNTIME_FILES` gained `codex_agents/test_receipt.py`.

## Round 2 (Codex review NOT-READY fixes)

No existing assertion was changed or removed (`git diff -U0` of `tests/test_test_receipt.py` removes no
`assert*` line). Fixture-only changes, each needed because the round-2 interfaces are stricter:

- `FakeRunner` gains `stderr=b''` and `image=None` and returns `RunOutcome(exit, output, inspect, stderr, image)`
  (by default it reports the image it was asked to run): `RunOutcome` now requires both streams and the
  read-back image (S24-1a, S24-4b).
- The `OfflineContainerTests.setUp` body and its local `Podman` class moved verbatim into `RunnerCase` and
  module-level `ReceiptPodman` (shared by the new runner tests). `ReceiptPodman` additionally reports
  `ImageName` in inspect and has scripted `logs_result`/`wait_result`; the default answers are the round-1 ones.
  The adapter is built with `journal=self.journal` (S24-1b) and `request()` passes `image=IMAGE` (S24-1a).
- Meaning note, no assertion change: in `test_unreviewed_image_refuses_before_podman` the second runner
  (configured with image `b...`, asked for `IMAGE`) now refuses as `image_mismatch` before podman instead of
  through the unreviewed-image check; its assertions (not ok, no podman call) hold unchanged. The
  unreviewed-configured-image path is pinned separately by
  `ImageRunnerTests.test_runner_refuses_other_image_before_podman`.
- `result_digest` keeps its four-argument round-1 form (defaults: stdout within its window, empty stderr), so
  `test_receipt_not_valid_for_other_candidate_or_command`'s digest assertion holds; `output_sha256` now hashes
  the complete stdout (equal to round 1 for outputs under 1 MiB) and `output_bytes` stays the window size, so
  the round-1 `output_bytes == MAX_OUTPUT_BYTES` assertion holds; full sizes are in `output_size`/`stderr_size`.
