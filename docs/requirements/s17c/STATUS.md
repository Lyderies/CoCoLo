# S17c round 6 (decision 520) - 0.8.76 merge-review corrections, status

DONE (Claude Opus builder, batch23 merge/batch-0876). Review `reviews/040-0876-merge/RESULT-codex.md`.
- PP-8.15 (MED): `scripts/backup_installed_project.py` selects the extra-table inventory by the ledger file's own `user_version`
  (`_other_table_columns`: <19 `claude_pass`, 19 `bootstrap_pass`) in the parent and child checks; pinned equal to new
  `learning_store.other_table_columns` at 5..19. Same latent defect found in the runtime's own `project_backup.check_inventory`
  (a released 14/15 ledger with `claude_pass` was refused before its upgrade backup): it now accepts the released layout of the
  version and, below 19 only, the current one (as `admission_evidence_schema._layout` reads it); 19 accepts only the current.
- PP-8.16 (LOW): `_schema_behind(edited=True)` reports every 5..18 start (16 and 17 now copied whole before the chain that reaches
  18 -> 19). One assertion change, listed in `assertions.md` round 6.
- Tests: `OwnerBackupHelperSchemaTests` (5) and `OlderStartWholeLedgerCopyTests` (2) in `test_s17c_stored_records.py`, red on
  33bf6f07 (4 helper/copy tests + the native-backup test), green after. 0.8.76 digest refreshed; 0.8.75 untouched.

---

# S17c round 5 (decision 457) - review corrections, status

Requirements PP-8.8..PP-8.12 (`s17c.md`); tests added to `test_s17c_stored_records.py` (now 34), each shown red on 589322ff
before its code. HIGH-1: `project_backup._file_schema` uses the schema-18 provider check text below ledger version 19; committed
fixtures `tests/fixtures/learning/project-backup-schema{12,17,18}-0.8.74.sqlite3` were written by the 0730ff2a (0.8.74-shaped)
code and verify. MED-1: `ledger_schema_edited` (18 -> copy, 16/17 not) drives the whole-ledger copy in `learning-register
--upgrade-ledger` and takeover adoption; `ledger_schema_behind` still excludes 18 (no per-project backups). MED-2:
`bootstrap_providers()` ignores `enabled` and always includes Claude. LOW-1: exact post-check, `PRAGMA quick_check`, SQLite
errors -> `LedgerError`. LOW-2: `instr(provider,char(0))=0` in the provider check (no schema-19 ledger was released, so the
schema-19 text is still free to change). LOW-3: v2 frames naming codex/claude refused. LOW-4: bridge maps the sandbox mode with
`_registered_launch_mode`. Regressions: see `assertions.md` round 5 (low2 stub authority, 18 relocated cap sites, `evaluate_admission`
rename, AppServer test setup); `mapped_coding_write` test unchanged and green (the mode refusal moved to adapter dispatch).
Long modules each run alone with jobs 2: test_lost_run_settlement 35 s, test_project_start 59 s, test_bridge 104 s,
test_project_driver 146 s: all green. Version-pin/upgrade/backup/ledger group (47 modules, 177 s) green after one call-shape fix.
Not touched: `test_account_observation_jobs` (primary's native rerun). Note: `PRAGMA quick_check` runs inside the upgrade
transaction, so its cost grows with ledger size (not measured on the 259 MB local-routing ledger).

---

# S17c round 4 (decision 441): third provider in stored records - status

Builder: Claude (Opus 5.5 brief). Requirements: `s17c.md` PP-8.4..PP-8.7 (new). Tests: new module
`packages/codex-agents/tests/test_s17c_stored_records.py` (21 tests, registered in `scripts/test-layers.json`,
`test-stages.json`, `test-timings.json`, `tests/requirements/s17c.json`; `scripts/test-requirements.json`
regenerated twice, byte-identical; runner shows `metadata_errors: []`). Helper data
`tests/ledger_0874_shape.py` = the four released-0.8.74 CREATE texts (from a fresh ledger built with commit 1173a919;
the fresh ledger at 0730ff2a was byte-identical).

**LEDGER SCHEMA VERSION 18 -> 19** (`collector_contracts.LEDGER_SCHEMA_VERSION`; also `learning_source_image.SCHEMA_VERSION`,
backup/restore/source version sets). No VERSION bump, no recorded runtime digest refreshed (primary, at batch time). Two new
runtime files are listed in `runtime_files.py`: `stored_providers.py`, `provider_schema_step.py`.

What changed
- PP-8.4: provider id syntax `[a-z][a-z0-9_-]{0,31}` (registry refuses others, `field_unknown`). `launch_inputs`,
  `active_run_capacity`, `account_observation_requests` check only that syntax; writers (`stored_providers.insert_launch_inputs`,
  `account_observation_schema.insert_observation_request`, `_reserve_active_capacity_locked`) check a NEW row's provider against
  the installed catalogue (`StoredProviderError` / `ClaimError claim_unavailable`), old rows are never rechecked.
- PP-8.5: admission evidence keeps `bootstrap_pass` (any provider's passing decision with an account; index
  `admission_evidence_bootstrap_pass(provider,account_fingerprint,...)`). `adapters/admission_sql.py` builds the capture scope,
  candidates and join for `installed_catalogue.bootstrap_providers()` (adapters declaring `billing_bootstrap`); the frozen
  constants stay the Claude-only set (existing tests patch/read them). `run_retention._protected_ids` uses the same set.
- PP-8.6: `signature_input_wire` v2 (`SIGJOB\0\2`, length-prefixed provider text, frame = retained_bytes + 34); v1 frames stay
  byte-identical for codex/claude and readable; helper imports nothing new (syntax regex duplicated, a test pins equality).
- PP-8.7: `provider_schema_step.upgrade_18_to_19` runs in the consented account transaction after the 17 -> 18 step: loosens
  the three CHECKs in place with `PRAGMA writable_schema` (documented SQLite procedure for dropping constraints; rows untouched),
  rebuilds the derived evidence index and proves every old `claude_pass` row is a `bootstrap_pass`/`claude` row. Validators
  below schema 19 accept the schema-18 text/layout (generated, and a test proves it equals the released 0.8.74 text), so
  every older ledger (5..18) still walks its existing steps and ends at 19. An older runtime refuses 19 as newer.

Decision for the primary: `_schema_behind` (the "needs project-record upgrade consent" report) now excludes 18, like
16/17 (the existing B4t test pins that 18 asks for none; step 18 -> 19 changes no project record). The open itself still
requires `allow_schema_upgrade` for an 18 ledger (`ledger schema upgrade requires explicit drained-owner authorization`),
and a 0.8.74 runtime refuses a 19 store as newer. If the owner wants project backups before 18 -> 19, that is one
`_require_project_migration_backups(18, 19)` call plus changing that B4t assertion.

Evidence (all from packages/codex-agents, `~/Code/temp/cocolo-tfvenv/bin/python`, TMPDIR short)
- New module red first (ImportErrors / schema text / missing column), then green: 21 tests, ~3 s; runner 7.6 s.
- Existing modules: upgrade/backup/source group (20 modules, 41.8 s) green; ledger/owner/capacity group (24 modules, 121 s)
  green after the version-literal updates in `assertions.md`; admission/account group (30 modules, 129 s) green except `test_account_observation_jobs` (4 native/sandbox failures that also fail at the base commit) after one literal-18 fix; version-pin group (rsf_s2/e2a/b4t owner/active capacity/cleanup release/rsf_s7, 14 modules, 57 s) green; provider/routing/rsf_s3/s15/run_holds group (16 modules, 76 s) green except `test_contracts...mapped_coding_write` (also fails at base).
- Four failures exist at the base commit 0730ff2a too (checked in a clean `git archive` of HEAD) and are NOT from this round:
  `test_s17c_installed_catalogue...test_low2_forged_allow_never_reaches_transport` (reply has no `reason_code`),
  `test_health_holds...test_unrelated_lifetime_caps_bytes_are_preserved` (`bridge.py::_check_claude_init`),
  `test_s15_contract_caps...test_pipe_response_proc_reader...` (`AppServerSession._runtime`),
  `test_lifetime_cap_guard...test_every_count_based_limit...` (admission_metadata evaluate_admission x2).

---

# S17c round 2 handoff — 2026-11-27

Round 1 is committed as `dd49e946`. Round 2 changes are in this named worktree.
Authority: `s17c.md`, the owner's round-two BUILD instruction and
`BUILDER-RULES-0.4.0.md`. S17c still needs primary native/socket acceptance,
review and the later live/custody promises; this is not phase completion.
No install, running service change, push, merge, VERSION or recorded digest edit.

## What moved

- Claude/Codex argv, settings, model/usage event decoding, client/version checks,
  managed configuration and role interpretation now run in adapter methods.
  Legacy entry-point signatures forward through the registry. Their shared
  runtime dependencies remain explicit so existing instrumentation observes the
  same objects. Fixed-worker launch/report selection and preparation now use
  adapter policy instead of binary provider dispatch.
- Claude/Codex activity, Claude host interpretation and the Codex session guard
  moved under `codex_agents/adapters/`; their old module names alias the same
  implementation objects. Codex's read-only account app-server transport moved
  there too, retaining its read allowlist, bounded reader and stop/reap behavior.
- Real adapters expose bounded client diagnostics, original-owner supervisor
  cancellation, observation/usage normalization and result capture. Cancellation
  returns `stop_requested`; it cannot assert terminal death or release capacity.
  Shared lifecycle/custody still owns those proofs. Health reports reviewed
  client compatibility and explicitly leaves an unobserved login unknown.
- Both adapters declare disabled future pre-effect transports. Codex declares
  app-server with `approvalPolicy=untrusted`. Neither advertises contained-write
  or a callable gate. Shared selection refuses write mode before preparation;
  the existing fail-closed gate contract remains tested with a write-capable stub.
- Hook rendering and Codex telemetry normalizers moved behind the adapter.
  Existing asynchronous observation hooks remain observational.
- Host markers, observation dispatch, billing/subscription/spend interpretation,
  probe preparation, worker usage shapes, persisted usage interpretation,
  provider coverage and TEMP attestation membership use adapter/registry policy.
  The probe model is the catalogue's named `billing_probe` route; its allowed
  models are explicit. Catalogue revision is `s17c-2`; registry stays `s17c-1`.
- Indexed admission SQL resides in the adapter package and its production
  capture callers use the adapter interface. Historical indexed query strings
  and override hooks are preserved. The pure cold-admission API uses immutable
  compatibility metadata without importing adapters or doing calculation I/O;
  installed/scoped contexts supply their actual adapter policies.
- Runtime packaging declares all added adapter files. Persistent schema/table,
  column, operation and record layouts are unchanged. In particular schema-18's
  historical provider CHECKs and `claude_pass` projection were not rewritten.
  Fast third-provider envelopes do not establish arbitrary third-provider
  execution through those frozen relational layouts, restart, or native custody.

## PP status

| Checks | Round-two evidence |
| --- | --- |
| PP-1, PP-6, PP-7, PP-8 | Original installed/configuration/add-drop/pinning checks stay green. AST guard: **0** shared provider-from-model findings, unchanged matcher/exclusion boundary. Full third-provider relational/restart proof remains open. |
| PP-2.1 | Explicit modes/version/capability refusal plus real argv/environment/control/report parity green. Native execution acceptance needs the primary. |
| PP-2.2 | Deadline diagnostics, original-owner cancellation and pinned stop checks green. No fabricated process-death receipt; S20/S26 still own death proof. |
| PP-3.1 | Real transport declarations/write refusal plus all bound-decision/transport failure checks green. |
| PP-3.2 | Live GA-16/app-server/bypass matrix remains **S18**, unchecked here. No writes enabled. |
| PP-4 | Existing provider/admission tests and independent identity, billing, spend, headroom and capacity denials green; unknown limits/resets retained. |
| PP-5 | Closed capture/read envelopes, raw/final identity/usage preservation and named diagnostic failures green; original native custody acceptance remains required. |

## Passing validation

Original `test_s17c_provider_adapters.py` is byte-identical to round one; its
25 checks pass. The original installed module is an unchanged byte prefix;
9 execution/observation/transcript tests were appended (16 tests total).
No existing Python test or assertion was edited. The 16 lifetime-cap inventory
relocations retain every count, kind, end description and past-limit test;
see `assertions.md` for the exact old/new names.

Golden fixtures were generated by executing the committed `dd49e946` bridge and
billing normalizer implementations with non-launching transport and fixed clock/
probe identity. They compare exact argv, environment, control bytes, returned
cancellation reports and normalized billing record bytes. Ten shared process,
export and environment primitive function ASTs are identical to `dd49e946`.

Using `/private/tmp/cocolo-s13h-r4-venv/bin/python` with `PYTHONPATH=../../scripts`
and `TMPDIR=/private/tmp/s17c`, from `packages/codex-agents`:

- Core affected pass: **256 tests, 33.502 s**, green. Includes all provider tests,
  S17c modules, pure admission, lifetime guard, hooks, host/session/event/activity
  parsers, strict schema/deadline/input checks, project result usage and runtime
  file-set/release-list structure checks.
- Final conformance/provider pass: **181 tests, 24.990 s**, green after the final
  probe/preparation changes. Covers both S17c modules, admission, lifetime guard,
  hook/telemetry normalizers, all provider tests and frozen receipt-layout tests.
- Final catalogue-pin pass after advancing its revision is recorded below.
- `ruff check .` and `git diff --check` pass.

The registered runner passed **52 checks** (48 codex, 4 root), reported elapsed
**7.8 s**, `failed_units: []`, `requirement_failures: []`, and
`metadata_errors: []`. Requirement metadata generation is byte-identical twice.
Exact runner command, from repository root:

```sh
TMPDIR=/private/tmp/s17c "$PY" -B scripts/parallel_tests.py --jobs 1 \
  --module codex:tests.test_s17c_provider_adapters \
  --module codex:tests.test_s17c_installed_catalogue \
  --module codex:tests.test_lifetime_cap_guard \
  --module root:test_generate_test_metadata
```

## Incomplete sandbox passes and primary reruns

This sandbox refuses socket `bind()` and native process-table access. A 107-test
protocol pass had four collector socket errors in `test_learning_hook`; a 117-test
pass had seven native activity failures. An installed-usage fail-fast run passed
10 query cases before the first child-backed case failed its expected terminal
state after a native run could not execute normally. Probe protocol fixture cases
likewise reported `process_tracking_unavailable`, before their expected frames.
These are not passing native/socket acceptance evidence.

The broad billing/usage attempt stopped at its **240-second cap** while waiting
for an original signature-worker return. A SQL/history attempt was interrupted
in the same native signature/open wait. An earlier bridge attempt was interrupted
at its detached native fixture wait. None was a full-suite run, and none is left
running. Their incomplete module results must be rerun by the primary.

Run serially on the quiet primary, one named module per invocation, with a short
TMPDIR and clean environment; do not overlap a full run. Native-heavy modules may
need named classes to respect the builder's five-minute per-invocation budget.

Socket/service modules:
`tests.test_learning_hook`, `tests.test_usage_report`, `tests.test_run_network`,
`tests.test_account_api`, `tests.test_history_api`, `tests.test_health_monitor`,
`tests.test_learning_store`, `tests.test_project_open_scope`,
`tests.test_project_operational_qa`, and service cases in
`tests.test_bridge` / `tests.test_learning_engine`.

Native/signature/custody modules:
`tests.test_bridge`, `tests.test_codex_worker`, `tests.test_codex_preparation`,
`tests.test_codex_activity_execution`, `tests.test_claude_activity`,
`tests.test_result_persistence`, `tests.test_project_driver`,
`tests.test_billing_probe_worker`, `tests.test_account_billing_admission`,
`tests.test_account_billing_execution`, `tests.test_account_billing_jobs`,
`tests.test_account_observation`, `tests.test_s44a_usage_install`,
`tests.test_admission_history_growth`, `tests.test_admission_inputs`,
`tests.test_admission_capture_bytes`, `tests.test_p9b_attestation_followups`,
`tests.test_u3_review_fixes`, `tests.test_type_lookups`, `tests.test_run_retention`,
and `tests.test_project_history`.

```sh
# From packages/codex-agents; repeat for each named module/class above.
mkdir -p /private/tmp/s17c-primary
TMPDIR=/private/tmp/s17c-primary PYTHONPATH=../../scripts \
  "$PY" -B -m unittest tests.test_result_persistence
```

`test_runtime_release.RuntimeReleaseTests.test_current_runtime_is_recorded_for_the_current_version`
retains its assertion and still requires primary release bookkeeping: runtime
bytes changed while VERSION/recorded digests were explicitly frozen. No quiet
full-suite or macOS/Linux restart/custody acceptance is claimed here.

## Final pin check and commit handoff

After advancing the catalogue revision to `s17c-2`, the final pin/contract pass
passed **61 tests in 1.670 s**: both S17c modules, pure admission and lifetime
guard. This pass also confirms **0** shared AST findings at the final revision.
The final lint and whitespace checks pass.

`git add` failed before staging because the linked worktree's index is outside
this sandbox's writable roots:

```text
fatal: Unable to create '~/Code/temp/orchestrator-child-liveness/.git/worktrees/cocolo-s17c/index.lock': Operation not permitted
```

No bypass or write to the live checkout was attempted. All round-two changes
remain unstaged here. Primary can stage this worktree and commit with:

```text
S17c PP-2 PP-3 PP-4 PP-5: migrate read-only execution and provider evidence to adapters

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
```

## Round 5b (decision 464): account observation jobs

`tests.test_account_observation_jobs` (4 tests, `entered.wait(5)`) failed since round 2: the codex adapter's `observe_snapshot`
called `observe_codex(project_root=..., ...)` with the root as a keyword, while the fixture's wrapper of `providers.observe_codex`
takes the root positionally (`held(root, **kwargs)`), as the worker did before adapters. The TypeError was swallowed inside the
worker thread as `observation_unavailable`. Fix (product): the root is positional again (PP-8.13, test
`ObservationEntryShapeTests`). The four tests and their assertions are unchanged and pass. Native-capable here too.

## Round 5c (decision 466)

LOW-1: `learning-migrate-project` takes the whole-ledger copy before 18 -> 19 (`_migrate_learning`). LOW-6: `learning-register`
reports `ledger_upgraded_from` 18 after a successful 18 -> 19 and a failed one says where the copy is
(`registration_incomplete_after_upgrade`, `ledger_copy`, `ledger_schema_version` 18). LOW-3: gate field-check proof restored (see
assertions.md). LOW-4: relocation pin reads `moved_to`/`moved_entry`. LOW-5 (PP-8.14): `run_observation_probe` re-raises
TypeError/AttributeError/NameError/Lookup/AssertionError so the lane's worker fault path publishes them (cause
`observation_worker_failed`, type shown); expected failures stay `observation_unavailable`. LOW-2: residual recorded under PP-8.10 in
`s17c.md` (generalized with plan step S29b). 23 affected modules incl. `test_account_observation_jobs` natively: 80 s green.
