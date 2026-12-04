# Run CoCoLo 0.1 conformance (C3 / L20.1)

From the repository root, using Python 3.14 or newer:

```sh
COCOLO_SKIP_REAL_PODMAN=1 python3 -B scripts/cocolo_conformance.py
COCOLO_SKIP_REAL_PODMAN=1 python3 -B scripts/cocolo_conformance.py --seeded-fault stop_flag
COCOLO_SKIP_REAL_PODMAN=1 python3 -B scripts/cocolo_conformance.py --verify-seeded-faults
```

The first command prints one `PASS STD-n`, `FAIL STD-n` or `ERROR STD-n` line for each of STD-1 through STD-33. It exits 0 only when every selected check passes. The second command changes one reference-target boundary and exits 1, reporting `FAIL STD-3`. `--seeded-fault` accepts every fault in [CONFORMANCE-PLAN.md](CONFORMANCE-PLAN.md), including both STD-15 faults. `--verify-seeded-faults` runs each fault's corresponding check and exits 0 only when all 35 are detected (the original 34 plus the lenient-decoder regression). This audit's successful exit means the **mutated targets failed**; it does not mean those targets conform. A `FAIL` is a labelled `require()` violation; an unexpected target/check exception is `ERROR`, with its type only. Both exit nonzero; an `ERROR` never counts as a detected seed. Use `--std STD-3` (repeatable) for a bounded subset. `--verify-seeded-faults --whole-suite --fault-half 1` and the matching half 2 run every seed against all 33 checks and require both a labelled failure of its own check and zero `ERROR` outcomes anywhere.

Checks read the published JSON schemas with the suite-owned `cocolo_standard.validate()`. [cocolo_conformance_codecs.py](../../scripts/cocolo_conformance_codecs.py) ships independent plain-data request, host-response, recovery-view and core codecs: shapes/vocabularies come from `docs/standard/schemas/`, with canonical identity/digest and section 6.6 cross-field constraints checked locally. No verdict uses a target-supplied codec. STD-17/19/25/30/32 each reject a target that accepts a malformed request, before checking their own observations. They also read the spec's consistency/lifecycle tables and the plan's scenario mapping. All 11 accepted local-routing scenario IDs appear beside their mapped checks. SC-03, SC-09 and SC-14 explicitly say **partial analogue**; the evidence limits and six deferred cases remain those in the accepted plan. No local-routing fixture or conformance claim is imported.

The reference adapter uses shipped CoCoLo code: the core's line reader/handler and authorization dispatcher, real project monitors and control handlers, validators, bridge result fencing, usage recovery, and disposable account/project ledger fixtures. It never starts a service, provider, child, container or git command. Its line-reader endpoint is an in-memory byte stream. Ledger setup substitutes synthetic observation/signature/git seams, while the stored result bytes, admission, client recording and QA writers remain real. These fixtures prove neither native identity nor provider/process cleanup. STD-24 calls the existing generator and its accepted source-mutation tests in process; STD-33 calls the accepted stored-read tests under the same process-free setup seams. Neither nested test group may skip a test.

The v1 shipped host codec accepts orchestration **status**, and attempt status/cancel. Orchestration cancel is not a valid target (section 6.6). STD-17 validates the three supported request forms and checks malformed forms without changing the accepted wire or any existing assertion. This is a wording discrepancy in the plan's “status and cancel, attempt and orchestration targets”; it is recorded for the primary in c3-STATUS.md.

## Another compatible implementation

```sh
PYTHONPATH=/path/to/your/adapter COCOLO_SKIP_REAL_PODMAN=1 \
  python3 -B scripts/cocolo_conformance.py --adapter your_adapter:factory
```

`factory()` returns a fresh context-managed implementation adapter. The runner calls check functions with it; the checks never inspect a seeded-fault name. Use [CoCoLoAdapter](../../scripts/cocolo_conformance.py) as the executable protocol definition. Implement the whole interface to claim full 0.1 conformance, or select the relevant `--std` checks while developing. Do not inherit reference operations unchanged for a contract implemented by your target: that would test the reference implementation for those operations. An adapter may translate these operations to an in-process or socket target, but it must use disposable fixtures and deterministic clocks, prohibit provider launches, and bound target exchanges below 30 seconds.

| Adapter operations | Observations required from the implementation |
|---|---|
| `monitor(capacity)` | Fresh disposable fixture: plain dictionaries `binding` and `scope`, deterministic `clock.value/broken`, authenticated-operation fixture control `allowed`, `wire(bytes)` returning a JSON reply dictionary, `call(operation, scope=, target=)` returning `(request dictionary, reply dictionary)`, `step(operation, binding dictionary, **options)` and `pending()` stop count. `step` supports register/startup/activity/cancel/observe_terminal/observe_cleanup/forget; refusal exceptions expose a fixed `reason_code`. No runtime mapping, reference dataclass or request-builder object is required. |
| `trace()`, `summary()` | Consecutive attempt replies over the deterministic/seeded operation sequences, including null liveness, plus a mixed-state orchestration summary. Generate observations from the target. |
| `assignment()`, `result(state, reason)`, `validate_result(body, assignment, stored)`, `bridge_result(outcome)` | Real fixture inputs, preflight/fenced results, validator reason or null, and results prepared by the target's bridge for unusable output/timeout. |
| `session()`, `line()`, `call()`, `framing()` | Opaque scoped/uninitialized session handles, JSON-RPC wire replies and the four replies over one malformed/valid/invalid/oversize stream. `core_replies` accumulates replies for validation. No core service object is exposed. |
| `events()`, `scope_matrix()`, `provider_names()` | All event kinds with consecutive sequence numbers; every `(scope, method)` response, owner wall and first-confirm responses; installed provider/model-family names. |
| `refusal_frames()`, `orchestration()`, `drift()`, `drift_mutations()` | Every refusal frame, served orchestration vocabulary, schema drift filenames (empty on success), and existing source-mutation checks' success with no skips. |
| `recovery_fixture(mode)`, `recovery_poll(handle, now)`, `recovery_cancel(handle, actor)` | Opaque fixture handle; poll advances the deterministic clock and returns `{reply, sends, discarded}`. `reply` is the documented `learning-run-status` recovery view; the counters observe dispatch calls and disposed partial results at fake external endpoints. Cancel drives `learning-cancel-run` as the named actor, returning whether accepted. No recovery state-machine object is exposed. |
| `seed_privacy(secret)`, `privacy_observations(secret)` | Seed disposable unit/state records through target-owned fixture setup, then observe `{error, events}` from the target's normal error/event paths. Unit list/detail/state are read by ordinary `call()`. The adapter restores seeded records after observation; no directory, error class or private method is exposed. |
| `inputs(widen)`, `commands()`, `relay()` | Input validation result (null or fixed refusal), served lifecycle commands and all relay reply variants. |
| `recording()`, `legacy_reads()` | Outcomes from real recording/QA attempts (`original`, `edited`, `missing_terminal`, `wrong_verifier`, `failed_check`, `unverified_claim` booleans), and all accepted stored-read/new-write probes. |

Fixture hooks set up observations; they are not additional production APIs. A non-Python implementation translates them into its own disposable harness while using only its documented control wire, core JSON-RPC and consumer CLI at the exchange boundary. The reference adapter alone uses CoCoLo internals to implement those hooks. Checks cannot access those objects or codecs.

Recovery fixture modes are `success`, `refused`, `failed`, `interrupted`, `cancel`, and `cutoff`. Poll 0 observes registration; 1 injects an open refusal (or mid-run exhaustion with a partial result for cutoff), with reset 1000. Poll 999 observes the pre-reset gate; 1000 observes a resend start; 1001 delivers success, another refusal with reset 2000, an invalid open, or an interrupted exchange. For `refused`, polls 2000/2001 start/deliver the second refusal with reset 3000. For `cutoff`, 2000 delivers another exhaustion. Poll 3000 checks the final gate. Each poll returns the current CLI view and cumulative endpoint counters, never expected verdicts or transitions. Owner/child cancellation is exercised while waiting. The suite independently validates all views, state transitions, timing, budgets and counters.

STD-24's source-drift probes and STD-33's legacy-read probes are CoCoLo-specific nested test groups in the reference adapter. External adapters supply their own `drift_mutations()` / `legacy_reads()` evidence as booleans; the runner cannot independently verify those self-attestations. STD-12/22/27 compare to published artifacts that the reference target's generator also produces; they are independent of another target, but are not a second source-drift test of CoCoLo. Target exception text and private record values are never printed.

## Regression tests and native handoff

```sh
PY=~/Code/temp/cocolo-tfvenv/bin/python
COCOLO_SKIP_REAL_PODMAN=1 "$PY" -B scripts/parallel_tests.py --jobs 1 \
  --module codex:tests.test_s40_conformance \
  --module root:test_e2e_requirements --module root:test_generate_test_metadata
```

`tests.test_s40_conformance` has a reference-pass/seeded-failure test per STD, plus complete CLI, plain-data boundary, independent non-CoCoLo wire-target and lenient-decoder checks. It is registered at component/integration, with the framework's 30-second aggregate module budget. The handoff uses one worker to avoid contention between conformance fragments. L20.1 links to the actual lifecycle check `l20_1_cocolo_conformance`, which runs the reference suite and all corresponding faults. The primary's complete named-module command list and both suite commands are in [c3-native-rerun.sh](../requirements/s40/c3-native-rerun.sh). Run native socket/process modules only in that handoff, with the short TMPDIR and real podman disabled.
