# S23 round 2 — code/tests corrected; memory and Linux evidence pending primary

Base `4de7c129`, decision 463. Changes intentionally uncommitted, as requested.
Read the full builder rules and RESULT-security.md before work. Accepted and
registered requirement sub-IDs preceded new regression tests; runtime was unchanged
when `round2-red.txt` ran: 57 tests, 47 failing subcases, 3 errors, 11.191 seconds.
The 82 pre-existing tests were unchanged and passed; all errors/failures concern
new regressions. New tests also confirm LOW-3 was already protected on baseline.

| Finding | Sub-ID | Test (red on baseline -> green after fix) |
|---|---|---|
| MED-1 | S23-4a | `test_builder_patch_ceiling_and_forward_only_literals` |
| LOW-2 | S23-4b | `test_shared_extraction_file_cap_refuses_before_blob_read` |
| MED-2 | S23-7a | `test_review_code_running_paths_share_policy_table` |
| MED-3 | S23-6a | `test_agents_and_other_client_paths_cannot_be_allowlisted` |
| MED-4 | S23-5a | `test_only_new_secret_match_counts_refuse` |
| MED-4 | S23-5b | `test_ordinary_code_and_prose_are_not_credentials` |
| MED-4 | S23-5c | `test_long_base64_and_hex_literal_secrets_refuse` |
| LOW-1 | S23-8a | `test_envelope_binds_child_workspace_verifier_and_policy` |
| LOW-4 | S23-4c | `test_excluded_names_have_separate_bounded_count` |
| LOW-5 | S23-6b | `test_env_gitmodules_and_merge_temp_specific_refusals` |

LOW-3 -> S23-3a -> `test_swapped_fifo_opens_nonblocking_and_fstats_before_read`
is baseline green -> green, with a real FIFO and an assertion that no read occurs.
No fabricated red result. Device-open side effects remain documented for S28.
LOW-6 Linux/real socket evidence must be supplied by primary before merge.

Latest five-module evidence (93 tests, all green):

- `tests.test_lifetime_cap_guard`: 7 tests, 0.795 seconds.
- `tests.test_hardened_git`: 18 tests, 5.856 seconds.
- `tests.test_workspace`: 29 tests, 8.561 seconds.
- `tests.test_git_plumbing`: 11 tests, 9.703 seconds.
- `tests.test_patch_out`: 28 tests, 10.828 seconds.

The five-module run took 10.832 worker seconds, plus
12.147 preflight and 3.607 discovery.
It caught a missing cap metadata entry for the scanner's eight-character host-value
selection threshold. The metadata entry was added without assertion edits; the
necessary guard-only runner rerun passed in 0.800 worker seconds
(8.623 preflight, 3.148 discovery).
Both runners show `metadata_errors: []` and `budget_failures: []`.
The requirement catalogue was regenerated twice byte-identically. Ruff 0.16.3
`check .` and `git diff --check` passed. All existing class methods in the five
modules compare AST-identical to 4de7c129; assertions changed: none.

Memory verification (MED-1, decision 463) measured via scripts/run_measurement.py
(budgets 180 s wall, 192 MiB data, 384 MiB RSS; exit 0, 4.0 s, runner peak 130 MiB).
Extraction of a 4,188,956-byte patch (3.25 MB modified over a 16 MiB base): 1.29 s,
process peak RSS 113.89 MiB; 1.7 MB patch 91.33 MiB; over-limit 3.26 MB refused
patch_too_large, peak 129.84 MiB. All within budget. `measure_peak.py` builds its
roots with os.path.realpath (S21 root checks refused the macOS /var symlink path).

Primary must record the measured peak, run Linux equivalents/real FIFO and socket
checks, and run shared gate-policy/import/integrity affected/full coverage. After
merge, regenerate metadata twice and run `root:test_generate_test_metadata` before
full checks. No VERSION or installed digest refresh was performed here.
S24/S25 must rederive custody digests and candidate bytes; S28 owner review must
cover build-file references and residual encoded/split secrets, as recorded in
`s23.md`. This unit enables no launch or landing.

Durable evidence: `round2-evidence.json`, raw red/runner logs and `.run.json` files.

## Raw evidence removed (decision 1017)

10 raw evidence file(s) were kept in this folder (2026-11-28 to 2026-12-04): green.txt, isolation-red.txt, red.txt, round2-first-green.txt, round2-green.txt, round2-guard-green.txt, round2-guard-timings.json, round2-guard-timings.json.run.json, round2-red.txt, round2-timings.json. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
