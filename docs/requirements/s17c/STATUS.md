# S17c round 1 handoff — 2026-11-27

Round-one implementation; S17c as a whole remains in progress. Authority is
`docs/requirements/s17c.md`, decisions 406/408/409, and the owner's BUILD-round-one
instruction. No install, service change, push, merge, VERSION change, or recorded
digest change was performed.

## What moved

- `provider_registry.py`: structural adapter interface, strict versioned registry,
  trusted object lookup only, provider/host ownership, write-gate capability check,
  immutable JSON metadata, and retained installed adapter versions for active pins.
- `model_catalogue.py`: strict explicit ownership, aliases, efforts, modes,
  helper/probe references, named routes/roles/fallbacks, provider policy and client
  ranges. Configuration is in `config/provider-registry.json` and
  `config/model-catalogue.json`. The catalogue retains all 11 previously accepted
  model identities; old Terra/Luna evidence is not silently reclassified.
- `adapters/claude.py` and `adapters/codex.py`: existing definition parsers,
  discovery behavior, usage-field metadata, policy access, bridge eligibility,
  agent/verifier selection and delegation to the original read-only runners.
  Both adapters advertise only read-only mode. Launch argv, environment custody,
  process ownership, fences, raw-answer custody and admission rules stay with the
  existing implementations for round two.
- Production routing now validates every selected model/effort through the
  registry/catalogue, uses adapter agent/verifier policy, and derives default
  provider settings from installed configuration. A third adapter is tested
  through the existing `route_task`, in addition to `route_registered`.
- Discovery/setup options, model/role/provider/host enums, provider resolution,
  project open/QA verifier roles, review provider selection, baseline counters,
  result usage shapes and launch egress policy now consult configuration/adapter
  metadata. All 15 original AST findings are gone without changing the AST test.
- All 10 audited JSON-schema enum sites are marked and expanded from a validated
  catalogue by `load_catalogue_schema`; field sets and additional-property
  constraints are preserved. Shipped enums remain default snapshots for
  standalone JSON-schema tools. Runtime expansion accepts an opaque configured
  provider/model and drops removed choices without editing schema code.
- Runtime packaging includes the registry, catalogue and declarative adapter file
  inventory. The package/runtime file-set equality check passes. V1 signature
  wire numeric tags remain historical protocol data: reordering them would
  reinterpret signed input, so they are deliberately unchanged.
- Scoped configuration uses `ContextVar`, not shared monkeypatches. Cold metadata
  and signature-codec imports/calculations retain their existing I/O isolation.

## PP evidence and limits

The original module was run before implementation: **25 tests, 24 intended
failures**, with only the AST-matcher fixture passing. The final original module
has **25 passing tests** and no edits. The new installed-integration module has
**7 passing tests**, including exact runner argument/return parity, immutable
metadata, all 10 schema enum sites, cross-provider alias rejection, existing
record-validator injection, and the existing production task selector choosing
`stubprov`/`stub-model-1` from configuration alone.

| Checks | Round-one result |
| --- | --- |
| PP-1.1..1.3 | Registry/configuration/add-drop checks green; production discovery, selection and packaging boundary wired. |
| PP-6.1..6.2 | Opaque models, configured selectors/fallbacks/policy and AST guard green. |
| PP-7.1..7.3 | Strict loaders, named refusals, closed schema/result shapes and history-reader checks green. |
| PP-8.1..8.3 | Third stub, production selector, removal, retained historical envelope and pinned capture/stop checks green. |
| PP-2, PP-3.1, PP-4, PP-5 | Fast injected boundary checks pass; this does not complete the real-provider migrations deferred to round two. |
| PP-3.2 | Unchecked here; live Codex app-server/GA-16 and write-effect acceptance remain S18. No write mode was enabled. |

Round two still needs the real-provider launch/stop/health interfaces, hooks,
observation and billing normalization, usage/result ingestion, admission/SQL
interpretations and the remaining audit groups (including wizard/status). The new
generic admission/usage/gate/health/result entry points establish the shared
contract; existing real-provider custody and billing code has not been replaced
by those small injected boundary consumers. SQL record/table shapes were not
changed in this round. Full restart/custody and macOS/Linux proof remain open.

## Validation

Test Python used:
`<trusted python3.11+ with the test extras>`.
From `packages/codex-agents`, set `PYTHONPATH=../../scripts` and
`TMPDIR=/private/tmp/s17c` (created first).

The final affected pass passed **484 tests in 32.614 seconds**. It covers `test_s17c_provider_adapters`,
`test_s17c_installed_catalogue`, `test_catalog`, `test_routing`,
`test_routing_risk`, `test_routing_judgment`, `test_validation`,
`test_learning_contracts`, `test_contracts`, `test_providers`, `test_hosts`,
`test_project_history`, `test_signature_job_intake`, `test_review_runner`,
`test_review_runner_provenance`, `test_lifetime_cap_guard`,
`test_signature_input_wire`, `test_admission_metadata`, and runtime file-set /
release-list structure checks. A separate routing/recovery pass includes
`test_route_exhausted_open`: 140 tests passed in 9.912 seconds.

Registered runner proof (from repository root):

```sh
TMPDIR=/private/tmp/s17c "$PY" -B scripts/parallel_tests.py --jobs 2 \
  --module codex:tests.test_s17c_provider_adapters \
  --module codex:tests.test_s17c_installed_catalogue \
  --module codex:tests.test_lifetime_cap_guard \
  --module codex:tests.test_signature_input_wire \
  --module codex:tests.test_admission_metadata \
  --module root:test_generate_test_metadata
```

Metadata is registered in layer/stage/timing maps and the requirement catalogue.
The final runner passed **67 checks** (63 codex, 4 root) in its reported **5.3 seconds**,
with `failed_units: []` and `metadata_errors: []`; generation is byte-identical twice.
`ruff check .` and `git diff --check` pass. Assertion/guard metadata changes are
fully recorded in `assertions.md`.

## Primary reruns: sockets, native processes and release bookkeeping

This workspace sandbox refuses local `bind()` with `PermissionError: Operation
not permitted`. The attempted socket/network pass cannot prove those cases.
Affected socket modules for the primary include:
`tests.test_project_open_scope`, `tests.test_project_operational_qa`,
`tests.test_run_network`, `tests.test_account_api`, `tests.test_history_api`,
`tests.test_health_monitor`, `tests.test_learning_store`, and service cases in
`tests.test_bridge` / `tests.test_learning_engine`.

The affected `test_result_persistence` run had six native-path failures; an
isolated real fixture decoded its input successfully but returned
`process_tracking_unavailable` before producing its normal worker result. This
sandbox cannot supply that native process-table proof. Primary should rerun
`tests.test_codex_worker`, `tests.test_result_persistence`, and
`tests.test_bridge` with native process access, and include `test_learning_engine`
for sandbox execution parity. Other affected modules passed in that run.

Run these serially, on the quiet primary machine, one named module per invocation
so each stays within the builder's five-minute budget (never overlap a full run):

```sh
# From packages/codex-agents; use the test venv as PY.
mkdir -p /private/tmp/s17c-primary
export TMPDIR=/private/tmp/s17c-primary PYTHONPATH=../../scripts
# Repeat this exact invocation for each named module above:
"$PY" -B -m unittest tests.test_result_persistence
```

`tests.test_runtime_release.RuntimeReleaseTests.test_current_runtime_is_recorded_for_the_current_version`
is still red because this build changes runtime bytes while VERSION and recorded
digests were explicitly frozen. Its assertion is unchanged. Primary release
bookkeeping and the required quiet full run remain necessary before landing.
No full-suite run was started or left in flight.

## Commit handoff

No commit could be created in this workspace. `git add` failed before staging:

```text
fatal: Unable to create '~/Code/temp/orchestrator-child-liveness/.git/worktrees/cocolo-s17c/index.lock': Operation not permitted
```

The worktree's Git metadata lies outside the permitted writable roots. No bypass
or write to the live worktree was attempted. All changes remain unstaged in this
named worktree. Primary can stage them here and use this commit message:

```text
S17c PP-1 PP-6 PP-7 PP-8: add provider registry, catalogue and read-only adapters

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
```
