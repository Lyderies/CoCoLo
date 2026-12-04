# S53g fix round 2: status and red-first evidence

Branch fix/s53g-r2, base batch/0886 1263498a (round 1 merged). Builder: Claude Opus (code-writing exception, owner
decision 1019). Brief: control project reviews/040-s53g-fix-r2/brief.md, plus the coordinator's additions (verifier
vresult.json of the confirm review; the whole-batch verifier's EN-10 widening; the other builder's EN-10 cases).
Requirements: R2-REQUIREMENTS.md. Assertions changed: assertions.md, section "Fix round 2".

## Red-first evidence (scrubbed summary; raw logs are not committed, decision 1017)
New module tests/test_s53g_enforce_r2.py (30 tests) run against 1263498a's code (an exported copy of the base with only
the new test file added): FAILED (failures=91, errors=3), 28 of 30 tests red. The two green on base are positive guards
that pin normal work (R2PathResolutionTests.test_ordinary_links_and_writes_pass,
R2AncestorTests.test_folders_beside_the_settings_stay_usable). Green after: 30 OK (~30 s).

| Requirement | Tests (tests/test_s53g_enforce_r2.py unless named) | Red on 1263498a | Green |
|---|---|---|---|
| R2-H1 paths | R2PathResolutionTests: symlink-before-dotdot (Write, Edit, shell, real hook), unresolvable target (loop, `..` after a new folder), same-call link to the state | allowed / error (no `sha256` in hook_command) | refused, exit 2 |
| R2-H2 ancestors | R2AncestorTests: `rm -rf .claude`, `mv .claude`, `rmdir .claude`, recorded projects from anywhere, real hook | allowed | refused |
| R2-H3 grants | R2ScriptGrantTests (real hook): `./literal.sh <grant>` (literal launch in a loop), `bash literal.sh # <grant>`, scripts by path/shell/source/stdin, an unreadable script | exit 0, 2 uses spent | exit 2, 0 uses; the direct launch spends 1 |
| R2-H4 git | R2GitConfigurationTests: commented hooksPath, global-only gate + config files + includes (file tools, shell, real hook), relative global hooksPath, unparseable config, every `git config` form (incl. `--global edit`, `rename-section color.x core`, `--fixed-value`), option grammar (`-S --no-verify`, `-S -n`, `-uno -n` ...), configured aliases, real-hook reproducers | allowed (`commit -S --no-verify`, `-S -n`, `--global edit`, `rename-section ... core`, `~/.gitconfig` writes, aliases); `--fixed-value user.name x y` falsely refused | as listed |
| R2-H5 integrity | R2GuardIntegrityTests (real hook): changed and missing guard copy, explicit digest | changed guard ran (exit 0) | exit 2 naming enforce-rollback.sh and setup |
| R2-H6 readiness | R2InstalledTests.test_codex_probe_evidence_is_bound_to_the_installed_host, test_install_repairs_a_wrong_event_async_or_disabled_guard_handler | promoted with null version/time and other path/version; install left the wrong-event/async/disabled/other-matcher handler | managed only with the matching host; upgrade demotes; install repairs |
| R2-H7 | R2AncestorTests (above) + test_a_committed_settings_file_is_refused_with_an_accurate_reason | reason "enforcement state" | reason names the Claude settings |
| R2-H8 forwarding scripts | R2ForwardingScriptTests (in-process and real hook) | `./run.sh codex exec x`, `bash run.sh ...`, `./wrap.sh --no-verify`, `./pick.sh co dex` allowed | refused; `./run.sh ls -la` still passes |
| R2-M1 write_stdin | R2WriteStdinTests (in-process and real hook) | `cod`, `ex exec x\n`, `ls\n` allowed | refused; polls, control keys and answers pass |
| R2-M3 | R2InstalledTests.test_managed_rendering_merges_an_existing_managed_file, test_verify_reads_the_codex_project_level_from_the_project_hooks | error (no `existing`), Codex level constant | merged; level from .codex/hooks.json |
| R2-F | R2NormalWorkTests: find -delete with predicates, `rm -rf *`, `git rm -r --cached .`, owner tool source work, `enforce.py status/--help`; large native executable | refused | pass (unmodelled/unsafe forms still refused) |
| R2-F backups, R2-I rollback | R2InstalledTests.test_owner_recovery_with_the_guard_missing_and_a_managed_policy_present | hook stderr had no way out; backup staged by `git add .` | exit 2 with the rollback instruction; backup git-excluded; admin step printed |
| R2-I interpreter | R2InterpreterTests: pyenv/uv/asdf/mise/rye refused; unreadable parents give the way out | accepted; no way out | refused; message names a new Terminal window |
| R2-M2 health | codex tests.test_s53g_health_enforce EnforcementHealthRound2Tests (5 new) + the round-2 fixture | red on 1263498a at the API level only: 18 errors (the fixture and new tests use the round-2 record API `write_seq`/`empty_seq`/`chain_of` and `register_always`, which base lacks); not a behavioural red per case | 20 OK |

## Green runs (tools/run-tests.sh, native, COCOLO_SKIP_REAL_PODMAN=1)
- root test_s53g_enforce test_s53g_enforce_install test_s53g_enforce_lifecycle test_s53g_enforce_r2: 86 OK (109 s).
- root test_install test_install_b test_install_c test_install_d test_install_journal test_install_report_validation
  test_entrypoint_inventory: 67 OK (189 s).
- codex tests.test_lifetime_cap_guard test_health_ledger_fix test_health_containers test_container_machine_wiring
  test_s53g_health_enforce test_hook_config: 111 OK, 1 skipped (6 s).
- root test_generate_test_metadata test_s1_launch_metadata: 9 OK. Catalogue regenerated twice, byte-identical.
  `parallel_tests.py --module root:test_s53g_enforce_r2 --module codex:tests.test_s53g_health_enforce`:
  metadata_errors [], budget_failures [], failed_units []. `ruff check .` clean.
- Not run: `parallel_tests.py --affected` (primary). Runtime digest NOT refreshed (brief): the runtime-digest modules
  (test_runtime_release, test_verified_bytecode) need the batch refresh.

## Decisions taken here (state which and why)
- write_stdin (R2-M1): refused unless a poll, control keys or y/n/yes/no/q. The guard keeps no trusted per-session
  buffer (each chunk is its own hook call; ordering and concurrency are the host's), so binding chunks to a session
  could not be done with certainty; answers cannot spell a client name.
- Health "always registered": the collector registers the check always, quiet only on a machine where setup never
  installed the guard (no `enforce.installed` marker, which setup writes and the guard protects).
- Aliases: every alias write stays refused (stricter than "aliases with `!` or a hook-skipping flag").
- Codex project level: computed from `.codex/hooks.json`; setup still installs no Codex project guard (round-1
  proposal 2 not adopted), so it reads `not_enforced` unless the owner adds one.

## Residuals (also in docs/security-model.md)
Effects inside allowed programs (non-shell scripts, binaries, external `git-<name>` programs); a determined same-user
process outside an agent session (it can rewrite the state, the log and its hash chain together: no secret key); the
Codex host timeout (fail-open); Codex strict-requirements and child-hooks behaviour unprobed until the owner's live probe
(no probe writer yet); the admin managed install itself; `find -exec rm {} +` still counts the whole start folder.
