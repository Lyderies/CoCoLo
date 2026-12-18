# Review dispatch refusals (D1901)

## RU-F3-1

A review step refusal accepts the four RU-1 fields (`ready: false`, a known string `reason_code`, and string `error` and `next_step`) with optional `cause` and `detail`. The saved step reply and the review command reply report the step, its reason code and runner-owned guidance. If present, the cause must be a string in `dispatch_api.DISPATCH_CAUSES`. The optional detail can be a string or null. The runner discards it, along with the child's error and guidance. The login-busy retry still requires the original four-field reply, the open-host-run step and exit status 2.

Well-formed bare dispatch refusals keep their `reason_code` and receive the runner's fixed guidance. The runner omits `cause` when the envelope omits it.

The dispatch command calls `dispatch_codex_client` at `cli.py:3816`. These producers feed the dispatch step at `0f477f81c`. Source filenames are relative to `packages/codex-agents/native-package/.codex/orchestration/`.

| Producer | Refusal output |
| --- | --- |
| `cli.py:5206–5219` and `cli.py:334–338` | The `DispatchError` handler prints `reason_code` and `error`. For `dispatch_unavailable` it adds the validated cause or `unclassified` and nullable `detail`. For other dispatch reasons it emits a bare refusal. `_print` supplies `next_step`. |
| `cli.py:5175–5204` | Shared service-version and host-client handlers also emit bare refusals with a `reason_code`. `_print` supplies `next_step`. |
| `codex_agents/dispatch_api.py:101–109,177–196,256–258` | `dispatch_reply` writes the reason-only service refusal frame. The decoder validates its reason and raises `DispatchError`. The exception retains only allow-listed causes and normalizes unrecognized reasons to `dispatch_unavailable`. |
| `codex_agents/dispatch_api.py:276–286,309–343` | The transport, polling and result-read paths supply `submit_unreachable`, `status_unreachable`, `service_refused`, `dispatch_stopped`, `wait_timed_out` and `result_unreadable`. A service frame with `dispatch_unavailable` and no cause becomes `service_refused`. |
| `codex_agents/client_runtime.py:2255,2274,2326–2340,2356,2378` | Connection, preparation and interruption paths supply `service_unreachable`, `prepare_unreachable`, `prepare_refused`, `prepare_timed_out` and `interrupted`. The store-writer fault path can supply `service_refused`, and the job-stop path can re-emit `dispatch_stopped`. |

Every cause emitted by these paths, including `unclassified`, belongs to `DISPATCH_CAUSES` (`codex_agents/dispatch_api.py:53–65`). Any otherwise well-formed captured envelope carrying a cause outside that set remains `review_step_unreadable` with `unknown_cause` (`codex_agents/review_runner.py:144–146,293–295`). Generic filesystem and command errors, unsupported bridge routes and input-validation replies lack required fields or carry unexpected fields and stay unreadable (`cli.py:5170–5174,5247–5259,5282–5293,5314–5315`).

## RU-F3-2

Unknown reason codes and causes, duplicate fields, malformed JSON, timeouts, cut output, missing required fields, unexpected fields and invalid field types remain `review_step_unreadable`. An exit-zero reply classified as a refusal (`ready: false`) uses the same envelope validation and runner-owned guidance. Preserve the existing exit-zero reply classification outside the refusal branch. RU-F1 and RU-F2 are deferred to 0.5.0.

## RU-F3-3

When the review runner rejects captured step output under RU-1, the saved step reply and the review command reply include a fixed `rejection_rule`. The rules identify the failure as `step_timeout`, `output_cut`, `unconfirmed_exit`, `invalid_json`, `duplicate_key`, `invalid_envelope`, `unknown_reason_code`, `unknown_cause`, `unexpected_login_retry` or `refusal_guidance_unavailable`. The value is assigned by the runner and contains no child text.
