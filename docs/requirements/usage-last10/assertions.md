# Existing assertion and fixture changes

All changes serve owner decision1356 and the already reviewed minimal design. No refusal assertion is removed; new positives distinguish below100 from actual exhaustion.

- `packages/codex-agents/tests/test_route_exhausted.py`: `used=95` -> `used=100` (1 occurrence(s)). Default exhausted fixture now means actual exhaustion.
- `packages/codex-agents/tests/test_route_exhausted.py`: `'exhausted': 95` -> `'exhausted': 100` (1 occurrence(s)). Snapshot exhausted fixture; no assertion removed.
- `packages/codex-agents/tests/test_route_exhausted.py`: `(90, 'exhausted')` -> `(90, 'constrained'),
                 (92, 'constrained'), (99.99, 'constrained'), (100, 'exhausted')` (1 occurrence(s)). Changed intended boundary and added explicit remaining-allowance cases.
- `packages/codex-agents/tests/test_route_exhausted.py`: `head(provider, 95` -> `head(provider, 100` (3 occurrence(s)). Chronology/reset fixture retains actual exhaustion.
- `packages/codex-agents/tests/test_route_exhausted_open.py`: `used=95` -> `used=100` (1 occurrence(s)). Actual exhaustion fixture default.
- `packages/codex-agents/tests/test_route_exhausted_open.py`: `self.store_head('codex', 95)` -> `self.store_head('codex', 100)` (1 occurrence(s)). Actual exhausted-provider routing scenario; refusal assertions retained.
- `packages/codex-agents/tests/test_route_exhausted_live.py`: `'used_percent': 95` -> `'used_percent': 100` (1 occurrence(s)). Recorded live service fixture represents actual exhaustion; no provider command issued.
- `packages/codex-agents/tests/test_admission_metadata.py`: `95 if provider == 'codex'` -> `100 if provider == 'codex'` (1 occurrence(s)). Rollback/exhaustion fixture still refuses.
- `packages/codex-agents/tests/test_providers.py`: `(90, "exhausted")` -> `(90, "constrained"), (92, "constrained"), (99.99, "constrained")` (1 occurrence(s)). Intended boundary updated;100 exhausted case kept.
- `packages/codex-agents/tests/test_providers.py`: `"rateLimits.secondary.usedPercent": 90` -> `"rateLimits.secondary.usedPercent": 100` (1 occurrence(s)). Restrictive observation remains actually exhausted; denial assertions retained.
- `packages/codex-agents/tests/test_providers.py`: `"used_percent": 95` -> `"used_percent": 100` (3 occurrence(s)). Actual exhaustion/reset fixtures; no refusal assertion changes.
- `packages/codex-agents/tests/test_providers.py`: `95 if provider == 'codex'` -> `100 if provider == 'codex'` (1 occurrence(s)). Rollback actual exhaustion fixture.
- `packages/codex-agents/tests/test_s35_health_spiral.py`: `{'usage_stop_percent': 100}` -> `{'usage_stop_percent': 101}` (1 occurrence(s)). Upper-bound rejection stays covered beyond newly valid100; explicit100 positive added.
- `packages/codex-agents/tests/fixtures/learning/admission-metadata-vectors.json`: `"used_percent": 95` -> `"used_percent": 100` (2 occurrence(s)). Existing exhausted vectors preserve their expected refusal; case count unchanged.
- `packages/codex-agents/tests/test_s17c_installed_catalogue.py`: `'used_percent': 95` -> `'used_percent': 100`. Exhaustion fixture moved to actual full allowance; all refusal/no-spawn assertions retained.
- `packages/codex-agents/tests/test_route_live_root.py`: `'used_percent': 95` -> `'used_percent': 100`. Exhaustion fixture moved to actual full allowance; all refusal/no-spawn assertions retained.
- `packages/codex-agents/tests/test_bridge.py`: `"usedPercent": 95` -> `"usedPercent": 100`. Exhaustion fixture moved to actual full allowance; all refusal/no-spawn assertions retained.
- `packages/codex-agents/tests/test_launch_signature_preparation.py`: `"rateLimits.primary.usedPercent": 95` -> `"rateLimits.primary.usedPercent": 100`. Exhaustion fixture moved to actual full allowance; all refusal/no-spawn assertions retained.

Post-affected-run fixture corrections (production unchanged):
- `test_bridge.ClaudeHostReviewTests`: exhaustion probe utilization0.9 ->1.0; test renamed from `test_exhausted_window_blocks_probes_at_ninety_percent` to `test_exhausted_window_blocks_probes_at_full_allowance`. Expected `provider_exhausted` refusal retained. New companion proves fresh fake-client probes at90/92/99.99 with exact launch counts.
- `test_usage_recheck`: resetless and far-reset Codex fixtures `window(None,95,...)` ->100 (two sites); unknown-identity `unnamed(95,far)` ->100. All exhaustion, identity and recheck assertions retained. Non-exhausted no-recheck loop `(10,80)` -> `(10,80,90,92,99.99)`.
- `test_usage_recheck_live.exhaust_codex`: used95 ->100 plus matching fixture docstring. Existing route, cooldown, bounded recheck and failed-observation assertions unchanged.

## Review round 1 (2026-12-12, control reviews/040-usage-last10-build-run-20261212-011505; worker and verifier ready-with-corrections)
- Requirement statements (traceability only, no test or code change): tests/requirements/route-exhausted.json RT-RX-2
  "at or above 90% exhausts ... 74.99/75/89.99/90 -> ample/constrained/constrained/exhausted" ->
  "at 100% exhausts ... 74.99/75/89.99/90/99.99/100 -> ample/constrained/constrained/constrained/constrained/exhausted";
  RT-RX-8 "below 90% / At 90% skipped / At 89.99% not" -> "below 100% / At 100% skipped / At 99.99% not" (decision 1356).
  The RT-RX-2-tagged boundary test already asserted 90 -> constrained; the statement now matches. Catalogue regenerated
  (twice, identical); tests.test_generate_test_metadata OK; route_exhausted/open, providers, admission_metadata 134 OK.
