# U21 Stage A assertion ledger — 2026-12-08

No existing assertion changed or removed.
A2 historical fixture: (executable, "--fixture-turn") -> (executable, "fixture-turn") in baa829141, already in HEAD. Reason: literal prompt data is accepted; an unknown provider option is refused. Production grammar and both named assertion bodies remain unchanged in this round.

New assertions: U21-A2 accepted-grammar witness reports parser rejection as assertion FAILURE; U21-A3 checks all 40 note IDs, explicit receiver/proof/status/source, all 13 still-open gates, required pending-native/identity and deferred statuses, every named live step and carried boundaries. They prove inventory only, not live execution.
Historical fixture mutation reproduced two existing ERROR outcomes plus the new grammar assertion FAILURE; HEAD fixture restored byte-identically, existing named tests green. No production grammar mutation.
A1 remains unimplemented; no production-entry assertion was invented or weakened to report success without a trusted selected-login observer.

# U21 Stage B assertion ledger — 2026-12-08 (D1325)

Existing assertion bodies: none weakened or removed. No new skips.
- Direct fixture binding without writer -> binding with the exact reserved/admitted/run `Login` in `test_golive_identity.py`, `test_golive_logins.py`, `login_identity_support.py` and the disposable probe. Reason: enforce B1 without bypassing its API. Existing expected identities, holds, lock refusals, launch/settlement and confidentiality assertions remain unchanged.
- `test_after_observation_mismatch_settles_as_identity_mismatch` fixture description: owner re-sign-in while a container still owns the writer -> explicit synthetic mutation by that same active trusted writer. This preserves the identity/hold/custody assertions; a real owner re-sign-in must wait for the writer. The fixture now passes the runtime's exact lease.
- `start_provider(login=True)`: legacy forwarded container launch -> `ContainerLaunchRefused` with "CoCoLo sign-in happens in the VM controller" before reservation/launch. New B2 assertion, no pre-existing assertion expected this entry to launch. Legacy low-level LoginStore.start adapter tests are retained unchanged.
- New B1 assertions cover no writer, stale lease, other login/store, transplanted lease, replaced marker and successful current writer. New B2 controller-entry assertions cover both providers, default/unobservable/error/malformed sources, failed commit, re-sign-in, hold retention, crash ordering, stale completion and container refusal. B2 tests never call bind_identity directly.
- Runtime AST review pins regenerated with the owner tool (read-only external script): container_launch.py `396562d2e115c59a8b68` -> `d8150783f83045002cbc`; login_store.py `0bdcdb7b801439e8a291` -> `3d3de99514000851c455` (prefixes, full hashes in inventory). Reason: the reviewed B1/B2 runtime changes; no spawn boundary added/removed.

Final review-pin old -> new (full hashes, no spawn site change):
- `codex_agents/container_launch.py`: `396562d2e115c59a8b6834d1e18ae85ba14745cdf27c561c4e87e2572163fb62` -> `d8150783f83045002cbc201adaaa645dee595f2f6218058eb21bc8d2a223fe84`.
- `codex_agents/login_store.py`: `0bdcdb7b801439e8a291a34f7eabec5dd65c1d387baa2509099976a8d1331fdb` -> `9007226b2cb4c07914cfd4fb44cf4378a8bb6eb1b9cab3d8b9ee890126ce0d9f`.

Additional B2 reporting assertion: failed pre-commit invalidation must say sign-in could not start, never falsely say the old identity is unbound; commit/source remain untouched. Red assertion FAILURE -> green. Both post-settlement fixtures (`test_after_mismatch_then_admitted_is_refused` and `test_after_observation_mismatch_settles_as_identity_mismatch`) now pass the runtime-held exact writer; all original assertion-call ASTs are unchanged.


## Stage B decision 1 corrections (primary, D1329)
- ADDED test_failure_after_binding_is_written_never_reports_unbound_while_bound (red: bound while reported unbound -> green); no
  existing assertion changed. sign_in now forgets a possibly written binding while still holding the writer, and says the state
  is uncertain if even that fails; a refusal of writer authority (nothing written) still reports unbound.
- login_store.py review pin: the FINAL value after these corrections is `ac7638e11055264ac52e010c47f3fdbd841f440b5101bf259cdba074f0f1152a` (this supersedes both earlier
  login_store values above, which were intermediate builder values).
- LoginStore.start(login=True) (the low-level container sign-in launch) is retained as legacy: it has no production caller
  (container_launch.start_provider(login=True) refuses before reaching it); recorded here rather than removed, so tests that use
  the low-level store are unchanged. It must not gain a production caller: CoCoLo sign-in is the VM controller's.

## Stage B confirm-review correction (primary, D1332)
reviews/040-s26-u21-stageB-confirm-run-20261208-180740 (worker and verifier REJECT, verifier rates it LOW): a sign-in that lost its
writer still said "unbound" when the later sign-in that took over had already bound the login. Every "unbound" answer of
VMLoginController.sign_in after its start (credentials not completed, identity unobservable, writer refused at bind, any later
failure) now goes through _unbound_unless_superseded: "unbound" only when the login has no binding; otherwise it says a later
sign-in holds the binding; if the binding cannot be read, it says to check the status. No existing assertion changed ('unbound'
stays for test_stale_completion_cannot_bind_or_release_successor, where it is true).
Added: test_stale_completion_never_reports_unbound_over_a_bound_successor (subtests bind and commit, plus an unreadable binding).
Red first on the pre-fix code: subtest bind FAIL ('unbound' reported over binding B); subtest commit and the unreadable case then
ERROR because the failed subtest left the successor's writer held (cascade of the same defect). Green after the fix.
Pin: login_store module_ast_sha256 ac7638e11055264ac52e -> a3114f99b88dff58f4ff (supersedes the D1329 value).

## Disabled U21/U20 merge round 1 — 2026-12-12

| Regression | Old setup | New setup and reason |
| --- | --- | --- |
| `test_close_releases_all_pending_writers_after_io_errors`, both dispatch subcases | Direct `bind_identity` without a selected writer before dispatch admission | `fixture_bind_identity` reserves the selected `codex/reader` writer, binds the same fingerprint, and releases it before real dispatch admission. The admitted dispatch and pending Claude runner still provide the two writers for the injected cleanup errors. |
| `test_live_same_provider_handoff_keeps_writer_across_dispatch_window` | Direct `bind_identity` without a selected writer after predecessor custody closed | `fixture_bind_identity` binds the same `codex/reader` fingerprint before the predecessor starts. The real successor inherits the writer, and real dispatch compares the matching identity before trying to reserve that busy writer. |

All original routing assertions are retained. The S1 test code and its missing-profile check are unchanged.

The only S1 pin change is `runner.py:Runner.gather_children:run` → `runner.py:Runner._gather_children:run`. U21 parent `f4a91455d` has the old caller and a matching pin. U20 parent `43b71a499` already has the new caller and carries the stale pin. U20 Stage E moved the existing bounded `orch_proc.run` call under the mutex wrapper in `e6687c0f2`, carried by `e677cd903` (D1349, independent decisions 083949 and 085827). The call uses the protected helper working directory from U14 `5d7571c21`. Both merged runner methods have identical ASTs to the U20 parent.

The full parent-source scan found only the following other differences between parents, already recorded in the merge pin. The U20 parent carries the collector sink move from `collector_runtime.py:_start_collector_locked:Popen` to `collector_runtime.py:_start_verified_collector:Popen` and the removal of `review_runner.py:project_cli.call:run` after delegation to the bounded runner process helper (U14 `7271f01ad`, `STATUS-u14.md`). The U21 parent carries `login_proxy.py:ProxyTransport._openssl:run` (pinned in `60231ab76` and accepted in Stage C D1339). The merged owning functions match their respective parents. The scan found no builder, detector, or missing-profile changes.

## U21-A3 native evidence follow-up — 2026-12-12

Added `test_feature_branch_native_evidence_leaves_release_head_proof_pending` to the U21-A3 catalogue. It requires both completed native runs on the disabled feature branch, their module-level evidence, and an explicit pending final release-head native result. The original checklist lacks the required evidence section.

The regression checks the evidence links in H-N06, H-N08, H-N12, H-N18, H-N20, and H-U21C-1. The five original open statuses are retained. H-U21C-1 records the Stage C native reconciliation. Live and owner-live proof remain outstanding, and all activation gates retain their open checklist status. All original assertions and obligations are preserved.
