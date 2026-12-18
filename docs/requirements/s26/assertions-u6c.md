# S26 U6c assertions — u6c-build

No existing assertion changed or removed. New tests are additive in
`packages/codex-agents/tests/test_golive_mounts.py`. Existing U6a descriptor and
VM-incomplete refusal assertions remain unchanged. No version pins will change.

## u6c-build round details

- `tests.test_golive_store.RecordInventoryTests.test_the_store_switches_nothing_on`:
  old `users == []` -> unchanged `users == []`. The implementation moved into
  `runner_store.py` to preserve the no-product-importer boundary; the test did not
  gain an exception or a weaker allowlist.
- No existing requirement statement, layer, stage, timing, test body, or assertion
  was changed. The new module's layer/stage/timing and two requirement IDs are
  additive. Existing catalogue rows are unchanged.
- New-test-only development corrections: nonexistent fixture `write_json` ->
  supported `write`; membership in blocker tuple -> membership in
  `dict(ACTIVATION_BLOCKERS)`; missing-module assertion -> callable `build_plan`
  assertion after moving implementation into the existing store module. These
  do not alter any committed assertion or expected security outcome.
- Two additional directory replacement tests were added and produced assertion
  failures before identity rechecks were added. No failing behavior was deleted.

## u6c-fix1 — round 1 of 2, 2026-12-06

One committed assertion changes, strictly additively:

- `MountPlanTests.test_share_plan_covers_scratch_logins_egress_and_never_state_or_store`:
  old exact private-role set `{state, runner_store, bridge_scratch, egress_records,
  logins, writer_markers, proxy_admin, ca_private_key, upstream_trust, proxy_policy}`
  -> the same exact set **plus `owner_home`**. M1 requires home to be explicitly
  private; every previous member remains required. A new equality also requires
  `private['owner_home'].path == self.owner_home`.

No other committed assertion is changed, removed, relaxed or skipped. In
particular the callable-planner assertion, U6a's no-product-importer assertion,
closed gates, SETTINGS None and effective VM refusal are unchanged.

Fixture changes (not weakened assertions): input leaf `run-one` -> the admitted
journal token `lnc_` + 32 hex characters; add a real private launch-journal record
using the existing journal API; pass that token to planning; provide a small
password-database home fixture outside state and scratch. HOME is deliberately
wrong in the alias test. The initial red used a temporary signature compatibility
branch solely to keep the old planner callable; the final fixture always passes
`run_token` and has no compatibility fallback.

Eight additive tests cover H1/M1/M2/L1, record revalidation, M3 containment and
public sibling bound-handle identity. The containment test isolates lexical
protection with explicit registry/layout/inventory seams: `open_store` already
forbids a project under state, so that case cannot be constructed through normal
admission. Workload directories stay real, canonical, disjoint and under the
share; state/store/scratch are exercised both inside and containing that share.
Each of its six subcases fails with `PlanRefused not raised` when the private
root overlap guards are removed. The unchanged scanner is independently tested
without these seams in the rest of the module and all U6a tests.

M3 mutation checks never weakened saved tests: only temporary runtime check
removals, restored in `finally`, with raw output under TMPDIR. Thirteen final
mutants each produced assertion FAILUREs and zero ERRORs. A first bound-handle
mutant survived because private-inventory rejection masked the removed identity
check; the new public-sibling-handle test killed it before the final green.
No U6a scanner internals, persisted record schema, SQL query, refusal code,
version pin or gate is changed.

## u6c-fix2 — round 2 of 2 (LAST), 2026-12-07

No committed assertion was removed, weakened, or given a skip. Existing home,
state, store and scratch alias refusals, VM effective refusal, no-product-importer
checks, SETTINGS None and closed-gate assertions remain unchanged.

- Existing fixture branch: `if hasattr(self.api, '_run_layout'): patch(...)` ->
  unconditional `patch(...)`. F4 requires the authority seam to exist; there is
  no compatibility fallback. The six existing refusal assertions are unchanged.
- Runtime API: optional `run_token=None` -> required keyword `run_token`; the new
  signature assertion requires this explicitly. No old assertion was changed.
- The additions are eleven test methods plus one helper, registering U6C-FIX2-F1 through F5 in the existing component /
  integration module. The existing home alias tests now also exercise rejection
  of multi-linked shared files without inventorying unrelated home contents.
- New-test development corrections: integer deadline `1` was removed from the
  malformed-type matrix because it is a valid journal field type; no expiry rule
  is introduced. The byte-limit spy changed from wrapping `os.read` to raising an
  assertion on any attempted read, so removal produces FAILURE rather than a
  truncated-JSON ERROR. The home containment test isolates `_check_sources` to
  avoid the independent inode inventory masking removal of the lexical guard.
  None of these corrections changes a committed assertion.
- Thirteen temporary runtime-check removals each produced a targeted assertion
  FAILURE before restoring the checks. All mutations were restored in `finally`;
  none is delivered. See STATUS for checks, test names and timings.

The new real-socket test is deliberately unmodified after sandbox EPERM; it is
**needs native run**, not a skip or an accepted green. Historical STATUS command
examples were amended to include both mandatory guard modules for future reruns;
prior measured results are preserved and do not claim those guards ran earlier.
The requirement source and lifetime-cap registry additions do not alter an old
requirement, count bound, record format, version pin or published digest.

## u6c-acc — acceptance corrections D1–D3, 2026-12-07

No committed assertion was changed, removed, weakened or skipped. Five additive
methods register U6C-ACC-D1 through D3 in the existing component/integration
module. Existing limits, closed gates, SETTINGS None, no-product-importer and
native/socket assertions remain unchanged.

- D1: a differently cased ancestor of home with real workspace registration and
  admitted input authority produced `PlanRefused not raised`. The fixture uses
  real case-insensitive lookup on this Mac; on case-sensitive hosts only the home
  directory opener emulates that lookup. A second assertion requires the pinned
  home identity in every shared/effective tree scan, without inventorying home.
  New-test strengthening: refusal alone -> refusal plus a scandir spy forbidding
  traversal of home contents. This additionally failed before ordering the
  home-protected scan ahead of U6a's independent store scan. No refusal assertion
  was removed; the change enforces D1's explicit no-home-scan condition.
- D2: list/string/null JSON already refused through the shared parser before this
  round. The new direct cases preserve that behavior. A separate injected parser
  AttributeError produced an assertion FAILURE before the planner catch expanded;
  this is exception-boundary evidence, not a claim that the real parser leaked
  AttributeError for those three JSON values.
- D3 documentation only: `Twelve additive tests` / `all twelve new tests` ->
  `eleven test methods plus one helper`. The helper is `_project_below_home`.
  STATUS now explicitly discloses refusal of hard links wholly inside a project,
  including local-clone objects and hard-linked package stores, at layout approval.
  These are factual corrections, not changes to an existing test assertion.

No new schema, record shape, refusal code, SQL query, count limit, version pin or
published digest. The owner rules, review repository and brief/task files remain
untouched. Raw failure and validation output stays outside the repository.
