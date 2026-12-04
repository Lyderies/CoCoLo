# Existing assertions changed in fix round 1

`DispatchTests.test_primary_probe_cleans_effects_when_start_reply_is_lost`:

- Old: `assertRaisesRegex(RuntimeError, 'lost start reply')`.
- New: `assertRaisesRegex(RuntimeError, 'cleanup still needs OS death proof')`, plus
  `assertEqual(1, len(created))` after recording the successfully created handle in the injected lost-reply wrapper.
- Reason: MED-3 now takes the real owned-spawn / `start_dispatch` route. That custody boundary converts a lost
  reply to a conservative container refusal rather than exposing the injected transport exception. The new
  check proves the effect occurred before the reply was lost. All original empty-container, empty-proxy and
  default-network-only cleanup assertions are retained exactly.

No other assertion present at `da330645` was changed or removed. The additional assertions are new regression coverage.
