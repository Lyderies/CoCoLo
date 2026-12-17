# Review step refusals

## RU-1

A non-zero review step surfaces its reason code and command name when stdout contains one JSON object with exactly four unique keys. The fields must be `ready: false`, a known string `reason_code` from the refusal vocabulary, and string fields `error` and `next_step`. The runner supplies the fixed guidance for that reason from the refusal table and discards both strings from the child. Timeouts, cut output, malformed objects and unknown codes remain `review_step_unreadable`. The existing `cocolo_login_busy` retry remains exclusive to `learning-open-host-run` exiting 2.

## RU-2

The review command emits the reason code, fixed next step and failing command name. The saved step reply and the wrapper's saved stage reply show the reason code, and the wrapper prints it in the stage summary.
