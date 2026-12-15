# Container probe verification

## Fix round 2

The probe tests are registered in `scripts/test-layers.json`, `scripts/test-stages.json`, `scripts/test-timings.json`, `scripts/test-requirements.json` and `tests/requirements/s26-golive-u19.json`.

## Acceptance Stage A

For the U5 watchdog route, lost-runner-cleanup cannot pass live until the runner records a watchdog identity. The later engine-timeout route uses the engine deadline without requiring a watchdog. Injected engine checks leave live verification pending.
