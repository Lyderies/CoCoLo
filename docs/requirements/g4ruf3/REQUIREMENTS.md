# Review dispatch refusals (D1901)

## RU-F3-1

A review step refusal accepts the four RU-1 fields (`ready: false`, a known string `reason_code`, and string `error` and `next_step`) with optional `cause` and `detail`. The saved step reply and the review command reply report the step, its reason code and runner-owned guidance. If present, the cause must be a string in `dispatch_api.DISPATCH_CAUSES`. The optional detail can be a string or null. The runner discards it, along with the child's error and guidance. The login-busy retry still requires the original four-field reply, the open-host-run step and exit status 2.

The dispatch command's `DispatchError` handler in `cli.py` emits `dispatch_unavailable` with the cause and nullable detail. Its `_print` adds the fixed `next_step`. The closed cause vocabulary and its producers are:

| Producer | Causes |
| --- | --- |
| `client_runtime.dispatch_codex_client` and `_dispatch_enrolled` | `service_unreachable`, `prepare_unreachable`, `prepare_refused`, `prepare_timed_out`, `interrupted` |
| `dispatch_api.DispatchClient.call` and its wait/read path | `submit_unreachable`, `status_unreachable`, `service_refused`, `dispatch_stopped`, `wait_timed_out`, `result_unreadable` |
| `client_runtime` and the CLI fallback | `client_runtime` can also supply `service_refused` for an unexplained dispatch failure. The CLI supplies `unclassified` when the exception has no cause. |

`control_service` can send a bare `dispatch_unavailable` service refusal. `prepared_dispatch` and early `client_runtime` paths can also raise it without a cause. `DispatchError` normalizes unrecognized dispatch codes and `client_runtime` can wrap failed preparation or dispatch exchanges in that reason. These paths use the same CLI envelope when they reach the command handler.

## RU-F3-2

Unknown reason codes and causes, duplicate fields, malformed JSON, timeouts, cut output, missing required fields, unexpected fields and invalid field types remain `review_step_unreadable`. Preserve the existing exit-zero reply classification outside the refusal branch. RU-F1 and RU-F2 are deferred to 0.5.0.

## RU-F3-3

When the review runner rejects captured step output under RU-1, the saved step reply and the review command reply include a fixed `rejection_rule`. The rules identify the failure as `step_timeout`, `output_cut`, `unconfirmed_exit`, `invalid_json`, `duplicate_key`, `invalid_envelope`, `unknown_reason_code`, `unknown_cause`, `unexpected_login_retry` or `refusal_guidance_unavailable`. The value is assigned by the runner and contains no child text.
