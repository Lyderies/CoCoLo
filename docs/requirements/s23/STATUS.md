# S23 BUILD round 1 — ready for primary review, uncommitted

Branch `feat/s23-patch-out`, accepted S21 base `24d6ad60`. Work is complete in
this worktree only. User forbids Git metadata writes/commits: the primary must
review and commit. No VERSION or installed digest refresh; no launch/landing.

Requirements were written and registered before runtime implementation. Initial
red: 13 tests / 13 missing-module errors / 1.095 s (`red.txt`). Two new fixture
corrections followed: case-colliding Git names were put in separate directories;
the mutation hook was scoped to the child inode rather than a host Git pipe.
No existing assertion was changed or removed (`assertions.md`). Additional
owner-config isolation regression: 1/2 tests failed / 0.502 s before its fix
(`isolation-red.txt`). A later Git-layout test also failed before moving metadata
validation ahead of the Git version probe; its expected refusal was preserved.

| ID | Red -> green evidence (`tests.test_patch_out.PatchOutTests`) |
|---|---|
| S23-1 | `test_host_git_never_uses_child_metadata`; additionally owner config include and gitfile/alternates refusal tests |
| S23-2 | `test_metadata_and_verifier_inputs_are_excluded`; base verifier exclusion also verified |
| S23-3 | `test_unsafe_file_types_refused`, `test_file_and_directory_races_refused`, `test_mutation_during_read_and_path_collisions_refused`; normalization collision exercised |
| S23-4 | `test_size_edges_and_capacity_recovery`, `test_patch_and_envelope_edges`, `test_walk_and_deadline_bounds`; path/depth exact and over edges |
| S23-5 | `test_planted_secrets_refused_without_echo`: existing runtime scanner, binary/token/key/assignment and host-secret cases |
| S23-6 | `test_agent_settings_always_denied_and_cocolo_editable`; protected deletion also refused |
| S23-7 | `test_runs_code_later_requires_owner_list`; executable/shebang/config/dependency, deletion and executable mode changes |
| S23-8 | `test_envelope_binds_base_manifest_and_patch`, `test_unstopped_or_forged_workspace_refused`; independent Git applies binary/empty/Unicode/mode-only outputs |

Named runner passed 82 tests in five modules, with `metadata_errors: []`, no
failed unit or budget failure (`green.txt`, `evidence.json`):

- `tests.test_patch_out`: 18 tests, 4.6 s.
- `tests.test_workspace`: 6.3 s.
- `tests.test_lifetime_cap_guard`: 1.0 s.
- `tests.test_hardened_git`: 4.8 s.
- `tests.test_git_plumbing`: 7.8 s.

Worker elapsed 7.85 s, plus preflight 8.70 s and discovery 2.67 s. Ruff 0.16.3
`check .` passed. Registered path/entry/file/byte/time lifetimes are per extraction,
with no cumulative counter. Final guard-only rerun after the registry's more precise test references and
explicit time-lifetime entry: 7/7 passed, 0.684 s. Ruff and diff whitespace checks
also passed after those metadata edits.

Primary must run Linux equivalents and the security review; actual sockets and
devices were not created here (stat types injected because sandbox forbids them).
Before merge, rerun the named command in `evidence.json`; after merge regenerate
the catalogue twice, run `root:test_generate_test_metadata`, then perform the
primary's affected/full checks and commit. Runtime packaging includes patch_out
in RUNTIME_FILES; release integrity checks may need the normal later release
refresh, deliberately not performed in this unit.

Decisions/integration limits: final executable policy remains owner-pending;
`patch_out.OWNER_EXECUTABLE_ALLOWLIST` is the one empty config point (d456).
Only normal owner Git directories are accepted, not gitfiles or source object
alternates. S28 must prove quiescence before stopped=True and supply trusted
verifier input subtrees. S24/S25 must bind the exact emitted base/manifest/patch
digests; later candidate consumers must accommodate this envelope's bounded
binary patch budget (48 MiB; existing hardened_git builder separately caps 4 MiB).
