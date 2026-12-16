# H-U21C-2 / U21C2 status — 2026-12-17

COCOLO-EXCEPTION routed builder b-u21c2; provider codex, model gpt-6.1-sol,
effort medium. Worktree q19, branch fix/112-u21c2, base 3faad3e10.
Uncommitted red-test packet only. Containers remain OFF; no runtime edits,
git writes, real Podman, provider calls, bridge.py or codex_preparation.py edits.

## Current boundary

**STOP pending primary approval of the exact old -> new assertion changes in
[assertions.md](assertions.md).** The brief expressly requires this stop. R4's
hook-before-upstream rule conflicts with the existing invalid-upstream test's
`credential.assert_not_called()`. R2 requires changing existing successful
empty-root starts/plans to supply complete checked roots. None has been changed.
The older U21-C4 requirement wording also needs primary clarification before mutation.

Read control BUILDER-RULES-0.4.0.md, CLAUDE.md, LIFECYCLE-0.4.0.md, HANDOFF-0.4.0.md,
plan summary/2a and owner inbox; design DECISION.md, README.md, LIVE-PROBE-linux.md,
both result.json and vresult.json (verifier wins), reconciliation outgoing H-U21C-2,
and this worktree's docs/requirements/s26/U21-BRIEF.md. The control project's
docs/requirements/s26/U21-BRIEF.md is absent; design packet and worktree contain it.
Existing REQUIREMENTS.md / tests/requirements/u21c2.json were unreviewed drafts;
their R1..R5 text agrees with this brief. They are not acceptance evidence.

## Test-first evidence

Production entry: inherited ContainedCase fixture calls launcher_for with fake
Podman, writes/adopts admitted journal intent, reserves/binds the real login writer,
then new tests call start_dispatch. No direct ProxyTransport, release_run or
validate_effective calls. The fixture supplies host_scratch_base as a trusted platform
path; protected_roots, engine_mount_refusal and effective read-back stay enabled.

Named wrapper, unmodified runtime at 3faad3e10:
`~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/q19 fix/112-u21c2 codex tests.test_container_launch tests.test_lifetime_cap_guard tests.test_golive_activation`

Final red run: 30 tests, 8.860 s longest lane; **five new assertion failures**, one
known sandbox activation failure (`OrchSubcommandTests.test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing`,
host boot identity None); zero errors. Lifetime guard 7 pass.

| Requirement | New production-entry red | Observed failure |
|---|---|---|
| U21C2-R1 | test_launch_creates_run_network_with_explicit_subnet_and_gateway | no explicit --subnet (gateway assertion follows) |
| U21C2-R2 | test_launch_stages_a_read_only_public_ca_row | zero public CA plan rows |
| U21C2-R3 | test_login_launch_sets_only_https_proxy_in_both_cases | four additional proxy variables emitted |
| U21C2-R5 | test_spec_failure_removes_the_partial_project_proxy | run network removed, last-user proxy orphaned |
| U21C2-R5 | test_release_timeout_retains_recoverable_custody | complete_custody incorrectly returns True on policy-lock timeout |

Initial fixture calibration: 30 tests / 9.591 s, four new-test mount-inspection errors,
one genuine proxy-orphan assertion failure, same sandbox activation failure. Not
claimed as red evidence for R1/R2/R3/timeout; fixed only the NEW fixture's platform
path input before the final red run. Logs retained under wrapper temporary folders;
only summaries are recorded here.

## Work still required after approval

No implementation or green result is claimed. The five reds are an initial subset,
not the verifier's full acceptance test plan. Remaining exact verifier test names:
test_launch_inspects_distinct_workload_and_listener_peers;
test_launch_stages_public_ca_only_and_refuses_empty_roots;
test_launch_refusing_hook_opens_no_upstream;
test_launch_rejects_cross_run_header_and_retired_peer;
test_partial_prepare_and_spec_failure_leave_no_orphans;
test_last_run_removes_proxy_without_interrupting_other_runs;
test_restart_recovery_is_ordered_and_idempotent. Extend the timeout test through
retry/restart and one-deadline effects. R4 has no new test yet and remains open.
Existing red-stage CA assertions do not yet implement the full credential/key/TLS
sentinel matrix, plan tamper coverage or incomplete-root cases.

Implementation must provide actual trusted PROCESS placement (the existing
ProxyTransport uses a thread), independent inspected workload/gateway binding,
public-only exact read-only plan row, request records, durable per-run owner/phases,
project last-user ownership, remaining-deadline cleanup and restart process absence
proof. Preserve failed/refused/unknown custody and never delete a refused foreign
network. The launch journal currently rejects unregistered extra fields; decide a
reviewable owner journal design within owned files rather than silently extending it.
VM effective-object refusal remains mandatory until independent trusted evidence.

## Outgoing hand-offs

| ID | Source | Obligation | Proof class | Receiver/stage | Status |
|---|---|---|---|---|---|
| H-U21C2-ASSERT | assertions.md:1; builder brief | Approve or correct the listed existing assertion/setup changes and U21-C4 wording before implementation continues | primary decision | primary / U21C2 build | OPEN; no changes approved |
| H-U21C2-WS | control design DECISION.md:7; container_launch.py:878 | Wire explicit contained preparation/shared_workspace only after b-n094 bridge.py/codex_preparation.py change lands; prove production preparation exports only shared export while control remains private | unit + native | b-n094 then U21C2 integration | TODO H-U21C2-WS; no stub or forbidden-file edit |
| H-U21C2-NATIVE | builder brief; test_container_launch.py:1 | Primary reruns test_container_launch, test_container_launch_journal, test_run_network, test_golive_proxy_transport, test_golive_network, test_golive_logins, test_s14g_hold_queries, test_golive_activation, test_lifetime_cap_guard plus affected inventories; socket/process tests cannot be established in sandbox | native | primary / U21C2 acceptance | OPEN; no native pass claimed |
| H-U21C2-LIVE | control design LIVE-PROBE-linux.md:1; vresult.json | Mac/Linux prove process gateway bind, exact workload socket peer, cross-run refusal, public trust, private-key/credential isolation, cleanup incl processes, provider compatibility and layout probes (vm-shares, state-scratch-store-reads-refused, runner-records-unreachable); keep H-N09-2 VM refusal until trusted guest object evidence | live + owner-live | primary / G3 then U21 pre-activation | OPEN; existing Linux explicit-gateway feasibility is prior evidence only; Mac pending |

## Checks

- Registered new scenario/integration module in test-layers.json/test-stages.json
  and a 10 s reporting estimate in test-timings.json. Generated catalogue contains
  U21C2-R1..R5; R4 honestly has checks=[] pending its red and approval, not a borrowed
  transport-unit test. No existing registrations or requirement text changed.
- Catalogue generated twice; second output compared byte-identical (`cmp` exit 0).
- Registered runner: new module + root:test_generate_test_metadata, elapsed 11.381 s;
  metadata_errors=[], process_leaks=[]; new module 5 expected assertion failures
  (3.124 s unittest / 4.119 s worker), metadata 8 pass (10.924 s unittest).
- Root named wrapper: test_generate_test_metadata + tests.test_s1_launch_metadata,
  9 pass / 17.582 s; metadata_errors=[].
- Supplemental codex wrapper: guards + test_golive_network, test_golive_logins,
  test_s14g_hold_queries, test_review_verdict_required, and test_run_network's
  PerRunNetworkTests, ProxyContainerTests, LaunchTests, FailClosedTests,
  DecisionTests, PolicyCommandTests: 86 tests / 24.099 s, four failure reports,
  zero errors. Existing activation boot-identity failure; existing
  LoginConfidentialityTests.test_child_tool_environment_has_no_login_material_path_or_variable
  fails for both providers and
  test_start_check_accepts_the_expected_mounts_in_any_order_and_refuses_every_other_set
  fails at initial successful-launch expectation because protected scratch is unknown
  in the wrapper environment. Runtime is unchanged. No existing fixture/assertion
  was patched to suppress these; primary must reconcile natively.
- Proxy transport named wrapper selection: all 28 non-native TransportTests methods
  plus guards, 53 tests / 9.199 s; 28 proxy methods pass, only the existing activation
  boot-identity failure. Two real-socket methods deliberately not invoked here.
- Ruff check .: All checks passed. git diff --check: clean. Only four registration
  files plus the new test module and requirement documents/source are changed;
  there is no runtime diff, version bump or commit. No test process remains in flight.

### Socket tests deferred to primary native wrapper run

`tests.test_golive_proxy_transport.TransportTests`:
test_native_listener_connect_tls_request_and_stop;
test_native_stop_interrupts_partial_tls_upstream_response.

`tests.test_run_network.ProxyAllowlistTests` (all methods create a real local origin):
test_an_allowed_host_is_tunnelled_byte_for_byte;
test_a_host_not_on_the_runs_list_is_denied_with_403;
test_direct_ip_addresses_are_denied;
test_an_allowed_name_that_resolves_to_a_private_address_is_denied;
test_only_the_allowed_ports;
test_plain_http_requests_are_denied;
test_a_client_from_no_known_run_is_denied;
test_a_missing_or_unreadable_policy_denies_everything;
test_a_changed_policy_takes_effect_on_the_next_connection;
test_an_oversized_or_garbled_request_is_denied.

`tests.test_run_network.RecordTests` (setUp creates a real origin even for file-only tests):
test_every_attempt_is_recorded;
test_the_record_is_bounded_by_rotation;
test_the_proxys_own_health_check_is_not_an_attempt;
test_unreadable_lines_are_skipped_not_fatal;
test_hostile_targets_are_recorded_safely.

RealNetworkTests must stay excluded with COCOLO_SKIP_REAL_PODMAN=1; live-engine
probes belong to the separately authorized primary G3 work, not this native rerun.
