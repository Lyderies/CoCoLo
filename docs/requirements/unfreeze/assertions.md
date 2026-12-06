# UNFREEZE: existing assertions changed or removed

Round 1 (78fcdc74): none; new tests only (packages/codex-agents/tests/test_unfreeze_restart.py,
test_unfreeze_refusals.py).

Round 2 (primary decisions UNF-1b and UNF-2b):
- test_unfreeze_refusals `test_UNF_4_a_command_from_an_agent_host_class_is_refused` (round 1: a Codex or Claude
  primary session, a bare CLAUDECODE, a child marker, or --host-client codex-host-v1 -> refused `owner_host_required`)
  -> replaced by `test_UNF_1b_a_primary_session_may_restart_the_service` (Codex, Claude, Codex with its explicit
  --host-client, owner terminal -> stopped), `test_UNF_1b_a_review_child_is_refused_with_each_child_marker` (child
  session marker, run custody marker, alone or with a primary's markers or --host-client -> `restart_child_refused`)
  and `test_UNF_1b_an_unknown_or_mismatched_host_class_is_refused` (bare CLAUDECODE, both hosts, a --host-client
  that disagrees, a --host-client with no host -> `host_client_unknown`). Reason: the primary decided that the
  primary host class may run the command (owner 1065); every child case stays refused, now with its own code.
- test_unfreeze_refusals `test_UNF_5_refusals_are_recorded...`: its first refusal `owner_host_required` (Codex
  primary) -> `restart_child_refused` (child marker): the primary is no longer refused; the recorded-refusal
  assertions are unchanged.
- codex:tests.test_b2_service_outcome `OPERATIONS` (the frozen history op set) gains `service.stop_for_restart`
  (a new op, UNF-2b; nothing removed). The pin itself (`test_operation_set_unchanged`) is unchanged.

Known existing failure caused by this unit (not edited): `codex:tests.test_runtime_release`
`test_current_runtime_is_recorded_for_the_current_version` pins the 0.8.87 runtime digest. This unit adds a runtime
file and changes runtime files, so the digest changes. 0.8.87 is installed, so its digest is NOT refreshed in place,
and UNF-6 forbids a version bump here: the primary sets the version (and its runtime-releases.json digest) at merge.
- codex:tests.test_reply_shape_live `DRIVERS['outcomes/lanes']` gains the driver module `test_unfreeze_restart`
  (the real producer of `service.stop_for_restart`'s reply), so the live reply-shape proof covers the new op;
  nothing removed.
- scripts/cocolo_standard.py `CONSUMER_NOT_IN_01` gains `learning-restart-service` (a recovery command, not a
  consumer-lifecycle step), with its row in docs/standard/COCOLO-STANDARD-0.1.md and the regenerated
  consumer-lifecycle schema (`cocolo_standard.py --write`: one added name); the drift checks are unchanged.
