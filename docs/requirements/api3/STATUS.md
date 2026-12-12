# API-3 peer identity: status

Requirement: API-3 "Peer identity. Check: a connection from another uid is refused before any method runs."
(PLAN-0.4.0-terminal.md section 9; PLAN-0.4.0-v2.md SW-13: proved on Linux CI with a second user made there.)
Unit: COCOLO-EXCEPTION code-writing builder, TESTS ONLY. Branch test/api3-peer-uid from batch/0887 10e556ca (0.8.87).

## State: fix round 2 (FIX-R2.md, LAST) done and committed; waiting for its first CI run

Fix round 2 (review 040-api3-r1-confirm-run-20261206-122148, both READY WITH CORRECTIONS; evidence fix-r2-evidence.txt):
- M1 / API3-R3: the platform gate in `combine_run_records` now runs in every profile, soak included, and judges only
  the checks that profile selects (the missing-outcome gate's layer rule). A marked soak check no longer fails a ci
  gate (it is awaiting_soak), and the soak gate now fails it unless it passed in a record from the marked platform.
  API-3 is unchanged in effect (its checks are scenario-layer, judged by the ci gate).
- M2 / API3-R4: verified, no writer change needed. Real run records already carry `platform` = platform.system()
  (test_framework.measurements, persisted unchanged by parallel_tests.persist_record; the CI requirements job reads
  those files). A new test drives the real runner -> its record file -> the real --requirement-gate command;
  red by mutation (the key removed from the writer).
- LOW (recorded, not fixed): cleanup order runs remove_user last and as_user kills only the sudo process on timeout
  (a second-user python can outlive it, then userdel exits 8); performance checks are handled differently by the
  shard check and the gate; removal is attempted and verified, not guaranteed on SIGKILL (disposable runner backstop).

## Fix round 1 (FIX-R1.md): done and committed

Fix round 1 (review 040-api3-test-review-run-20261206-120535, both reviewers READY WITH CORRECTIONS):
- R1 (the proof cannot vanish into a skip): new catalogue field `ci_proof_platform` (scripts/test_framework.py,
  validated: a known platform.system() name on an active requirement with unittest checks). API-3 is marked
  `"ci_proof_platform": "Linux"` in scripts/test-requirements.json (a hand field kept by GEN-1).
  - Shard: a CI run (`--include-ci-only`) on Linux fails when a marked check that ran there did not pass
    (`CI PROOF NOT PASSED (fails this CI run): API-3 ...`), so the required `integration (n)` job itself goes red.
  - Gate: `combine_run_records` (the `requirements` job) fails a marked requirement unless every check passed in a
    run record whose platform is Linux. A skip, a missing check or a macOS-only pass fails, in every ci-profile
    gate, not only releases. Neither depends on COCOLO_TEST_CI, the flag that enables the tests.
  - Local runs and macOS still skip with the reason and report API-3 `only_skipped` (decision 126.2 unchanged for
    unmarked requirements).
  - The skip check is no longer cached (one transient `sudo -n true` failure cannot skip both tests) and reads only
    COCOLO_TEST_CI (workers never see GITHUB_ACTIONS; this read failed root:test_test_framework_integration at
    38da6e88).
  - Pinned by ProofWiringTests: the mark, the two checks, the integration stage and the Linux CI command.
- R2 (throwaway user): name checked absent first; removal registered before useradd; useradd/userdel under
  `sudo -n timeout -k 5 50`; userdel exit 6 counts as removed; the account must be gone afterwards.
  ThrowawayUserTests drive TwoUsersTests' real setUp/cleanups against a faked sudo and user database (no real user).
- New requirements API3-R1 and API3-R2 in tests/requirements/api3.json; red -> green (raw run output kept outside the repository, ~/CoCoLo-backups/2026-12-06-api3-raw-evidence, not published);
  changed assertions in assertions.md.
- Kept: the e2e lifecycle row's `deferred` flag. It means "no lifecycle check" (still true) and does not set the
  catalogue status (API-3 is `active` there); dropping it would change two pinned assertions (test_e2e_requirements,
  test_e2e_core_api DEFERRED) without changing enforcement. Its reason now names the Linux mark.
- LOW, recorded not fixed (FIX-R1): the control test's "Same user" docstring (each test makes its own user), and the
  local kernel-read test only checks the runner's own socketpair (only the Linux two-user test catches a peer_uid
  that returns geteuid()).

## Original build

No product code changed. The product already refuses another uid before any method runs:

- `codex_agents/core_api.py` `peer_uid()` (line 947) reads the kernel peer credentials: `LOCAL_PEERCRED`
  (struct xucred) on macOS, `SO_PEERCRED` on Linux; `None` when they cannot be read.
- `CoreService._serve()` (line 1315) compares them with `expected_uid` (the effective uid, line 1134) before the
  connection's read loop starts. A mismatch or `None` writes one row to `audit.jsonl`
  (`{"caller": "anonymous", "method": "connection", "outcome": "peer_uid_refused"}`) and closes the connection
  with no reply. No line is read, so no method runs.

## Tests: packages/codex-agents/tests/test_core_api_peer_uid.py (scenario / integration)

PeerCheckTests (runs everywhere, not linked to API-3 so it cannot make API-3 look green on its own):
- `test_another_uid_is_refused_before_any_method`: the kernel read is patched to report another uid. Initialize and
  state.get get no reply, there is exactly one `peer_uid_refused` row and commands.jsonl is unchanged.
- `test_unreadable_peer_credentials_are_refused`: the same with `None` (fails closed).
- `test_control_the_same_client_is_served_when_the_uid_matches`: the same client is served without the patch.
- `test_peer_uid_reads_the_kernel_credentials`: the real `peer_uid` on a socketpair returns the effective uid.

TwoUsersTests (linked to API-3; runs only on Linux CI):
- Gate, checked per test at run time (never at import): Linux, `COCOLO_TEST_CI=1`,
  `useradd`/`userdel`/`timeout` present, and `sudo -n true` succeeds. Otherwise each test SKIPS with its reason, and API-3
  reports `only_skipped`: shown, never a pass.
- Setup: `sudo -n useradd --system --no-create-home --user-group cocoloapi3<hex>` (removed again with
  `sudo -n userdel` in cleanup), a records folder plus socket under a fresh `/tmp/api3*` folder.
- `test_another_uid_is_refused_by_the_real_core_before_any_method`: starts the shipped headless core
  (`core_api.main(["--records", R, "--socket", S])`, a separate process, as the runner user). It widens the socket
  to 0666 and its parent folders to 0711, so file permissions cannot be what refuses. Then, through
  `sudo -n -u <user>`, it sends initialize and state.get as the second user. It asserts that the client really ran
  as that uid, that connect() succeeded, that no reply came back, that exactly one `peer_uid_refused` audit row was
  written with no method row, and that commands.jsonl is empty. Control: the owner, through the same widened
  socket, is served.
- `test_control_the_same_second_user_is_served_when_the_core_expects_its_uid`: same user, socket permissions and
  client, but the core's `expected_uid` is the second user's uid, and now initialize is answered. So the refusal
  comes from the peer-uid comparison, not from permissions or sudo.
- The core is stopped by its own PID; temporary folders are removed.

## Evidence (local, macOS)

- Module: 4 passed, 2 skipped ("API-3 two-user proof runs on Linux CI only (this is darwin)"), 0.84 s.
  `parallel_tests.py --module codex:tests.test_core_api_peer_uid`: rc 0, `metadata_errors: []`, API-3 `only_skipped`.
- Red by mutation (raw output kept outside the repository, not published). Two separate mutations: the check disabled (`if False:`), and the credentials
  read but the mismatch ignored (`... and False`). Each turns 2 PeerCheckTests red: "never read the peer's
  credentials" for the first, "a refused peer got a reply" for the second. core_api.py was restored with
  `git checkout` and the sha256 is byte-identical (c447d4e6...).
- Plumbing smoke, not committed: the TwoUsersTests class was run with the "second user" faked as the same user and
  no sudo. The real core process started, the socket was widened, and the client ran and reported. The refusal test
  failed exactly at "the other uid got a reply" (expected for the same uid) and the control passed.
- Related modules: root:test_generate_test_metadata, root:test_e2e_requirements, root:test_e2e_core_api and
  codex:tests.test_core_api_transport all pass (47 passed). `ruff check .` is clean. The catalogue was regenerated
  twice, byte-identical, and API-3 lists the two TwoUsersTests checks.

## Registration

- scripts/test-layers.json `scenario`, test-stages.json `integration`, test-timings.json 2.5 s (estimate:
  0.85 s locally, plus useradd and a core process on CI).
- API-3's authority row stays in tests/e2e/requirements.json as `deferred` with no lifecycle check (pinned by
  root:test_e2e_requirements and root:test_e2e_core_api DEFERRED). Only its `reason` text changed, to name the new
  CI-only unittest. The unittest link comes from the `requirements('API-3', ...)` tags, merged into
  scripts/test-requirements.json by generate_test_metadata (GEN-1).
- Not added to scripts/test-ci-only.json: it is cheap and skips itself locally, so local runs show API-3 as
  `only_skipped` rather than not run at all.
- No existing assertion changed or removed in the original build (fix round 1: assertions.md).

## CI: nothing to change (the workflow file is unchanged in fix round 1 too)

The integration shards (`integration`, ubuntu-latest, `--stage integration --include-ci-only`) already run this
module as the `runner` user with passwordless sudo (the workflow already uses sudo there). Workers get
`COCOLO_TEST_CI=1` (parallel_tests.worker_environment). The requirement gate reads `integration-timings-*`, so
API-3 becomes `demonstrated` when the shard passes. The macOS job that also runs `--stage integration` skips these
two tests with their reason.

For the primary: on the first CI run, the two TwoUsersTests must show as passed. Since fix round 1, a skip there
fails the integration shard (CI PROOF NOT PASSED) and the requirements job; the skip reason names the missing piece
(sudo, useradd/userdel/timeout, or the CI variable).
