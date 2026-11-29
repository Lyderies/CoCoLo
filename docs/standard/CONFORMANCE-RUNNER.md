# Run CoCoLo 0.1 conformance (C3 / L20.1)

From the repository root, using Python 3.11 or newer:

```sh
COCOLO_SKIP_REAL_PODMAN=1 python3 -B scripts/cocolo_conformance.py
COCOLO_SKIP_REAL_PODMAN=1 python3 -B scripts/cocolo_conformance.py --seeded-fault stop_flag
COCOLO_SKIP_REAL_PODMAN=1 python3 -B scripts/cocolo_conformance.py --verify-seeded-faults
```

The first command prints one `PASS STD-n` or `FAIL STD-n` line for each of STD-1 through STD-33. It exits 0 only when every selected check passes. The second command changes one reference-target boundary and exits 1, reporting `FAIL STD-3`. `--seeded-fault` accepts every fault in [CONFORMANCE-PLAN.md](CONFORMANCE-PLAN.md), including both STD-15 faults. `--verify-seeded-faults` runs each fault's corresponding check and exits 0 only when all 34 are detected. This audit's successful exit means the **mutated targets failed**; it does not mean those targets conform. Use `--std STD-3` (repeatable) for a bounded subset.

Checks read the published JSON schemas with `cocolo_standard.validate()`. They also read the spec's consistency/lifecycle tables and the plan's scenario mapping. All 11 accepted local-routing scenario IDs appear beside their mapped checks. SC-03, SC-09 and SC-14 explicitly say **partial analogue**; the evidence limits and six deferred cases remain those in the accepted plan. No local-routing fixture or conformance claim is imported.

The reference adapter uses shipped CoCoLo code: the core's line reader/handler and authorization dispatcher, real project monitors and control handlers, validators, bridge result fencing, usage recovery, and disposable account/project ledger fixtures. It never starts a service, provider, child, container or git command. Its line-reader endpoint is an in-memory byte stream. Ledger setup substitutes synthetic observation/signature/git seams, while the stored result bytes, admission, client recording and QA writers remain real. These fixtures prove neither native identity nor provider/process cleanup. STD-24 calls the existing generator and its accepted source-mutation tests in process; STD-33 calls the accepted stored-read tests under the same process-free setup seams. Neither nested test group may skip a test.

The v1 shipped host codec accepts orchestration **status**, and attempt status/cancel. Orchestration cancel is not a valid target (`service_protocol._validate_fields`). STD-17 validates the three supported request forms and checks malformed forms without changing the accepted wire or any existing assertion. This is a wording discrepancy in the plan's “status and cancel, attempt and orchestration targets”; it is recorded for the primary in c3-STATUS.md.

## Another compatible implementation

```sh
PYTHONPATH=/path/to/your/adapter COCOLO_SKIP_REAL_PODMAN=1 \
  python3 -B scripts/cocolo_conformance.py --adapter your_adapter:factory
```

`factory()` returns a fresh context-managed implementation adapter. The runner calls check functions with it; the checks never inspect a seeded-fault name. Use [CoCoLoAdapter](../../scripts/cocolo_conformance.py) as the executable protocol definition. Implement the whole interface to claim full 0.1 conformance, or select the relevant `--std` checks while developing. Do not inherit reference operations unchanged for a contract implemented by your target: that would test the reference implementation for those operations. An adapter may translate these operations to an in-process or socket target, but it must use disposable fixtures and deterministic clocks, prohibit provider launches, and bound target exchanges below 30 seconds.

| Adapter operations | Observations required from the implementation |
|---|---|
| `monitor(capacity)` | Fresh monitor fixture with `binding`, `scope`, `clock.value/broken`, `allowed`, `request`, `wire`, `call`, `step`, `pending`, and a `rt` mapping for the published reference codecs. `step` supports register/startup/activity/cancel/terminal/cleanup/forget; call returns `(request, decoded wire reply)`. Errors expose `reason_code`. Scope/binding values are the reference dataclasses used as portable test labels. |
| `trace()`, `summary()` | Consecutive attempt replies over the deterministic/seeded operation sequences, including null liveness, plus a mixed-state orchestration summary. Generate observations from the target. |
| `assignment()`, `result(state, reason)`, `validate_result(body, assignment, stored)`, `bridge_result(outcome)` | Real fixture inputs, preflight/fenced results, validator reason or null, and results prepared by the target's bridge for unusable output/timeout. |
| `core()`, `session()`, `line()`, `call()`, `framing()` | Core service facade, fresh scoped/uninitialized sessions, JSON-RPC replies and the four replies over one malformed/valid/invalid/oversize stream. `core_replies` accumulates replies for validation. |
| `events()`, `scope_matrix()`, `provider_names()` | All event kinds with consecutive sequence numbers; every `(scope, method)` response, owner wall and first-confirm responses; installed provider/model-family names. |
| `refusal_frames()`, `orchestration()`, `drift()`, `drift_mutations()` | Every refusal frame, served orchestration vocabulary, schema drift filenames (empty on success), and existing source-mutation checks' success with no skips. |
| `recovery()`, `begin_resend(recovery, now)`, `recovery_view(recovery)` | Fresh recovery state machine, due-time gate and host view with `ready`. Recovery exposes refused/exhausted/cancel/resent/interrupted operations and reset counters. |
| `inputs(widen)`, `commands()`, `relay()` | Input validation result (null or fixed refusal), served lifecycle commands and all relay reply variants. |
| `recording()`, `legacy_reads()` | Outcomes from real recording/QA attempts (`original`, `edited`, `missing_terminal`, `wrong_verifier`, `failed_check`, `unverified_claim` booleans), and all accepted stored-read/new-write probes. |

For STD-32 the reference core facade exposes its disposable `records` directory, `emit`, `_error_reply` and `refuse`; `rt['core_api']` supplies the error codec. A target with different persistence can implement an equivalent seeding/facade layer. All target errors fail closed, with their exception type only; target exception text and private record values are not printed.

## Regression tests and native handoff

```sh
PY=~/Code/temp/cocolo-tfvenv/bin/python
COCOLO_SKIP_REAL_PODMAN=1 "$PY" -B scripts/parallel_tests.py \
  --module codex:tests.test_s40_conformance \
  --module root:test_e2e_requirements --module root:test_generate_test_metadata
```

`tests.test_s40_conformance` has a reference-pass/seeded-failure test per STD, plus complete CLI and external-adapter checks. It is registered at component/integration, with a 30-second module budget. L20.1 links to the actual lifecycle check `l20_1_cocolo_conformance`, which runs the reference suite and all corresponding faults. The primary's complete named-module command list and both suite commands are in [c3-native-rerun.sh](../requirements/s40/c3-native-rerun.sh). Run native socket/process modules only in that handoff, with the short TMPDIR and real podman disabled.
