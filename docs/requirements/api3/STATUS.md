# API-3 peer identity: status

Requirement: API-3 "Peer identity. Check: a connection from another uid is refused before any method runs."
(PLAN-0.4.0-terminal.md section 9; PLAN-0.4.0-v2.md SW-13: proved on Linux CI with a second user made there.)
Unit: COCOLO-EXCEPTION code-writing builder, TESTS ONLY. Branch test/api3-peer-uid from batch/0887 10e556ca (0.8.87).

## State: built, committed, waiting for its first CI run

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
- Gate, checked per test at run time (never at import): Linux, `GITHUB_ACTIONS=true` or `COCOLO_TEST_CI=1`,
  `useradd`/`userdel` present, and `sudo -n true` succeeds. Otherwise each test SKIPS with its reason, and API-3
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
- Red by mutation (mutation.txt). Two separate mutations: the check disabled (`if False:`), and the credentials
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
- No existing assertion changed or removed.

## CI: nothing to change

The integration shards (`integration`, ubuntu-latest, `--stage integration --include-ci-only`) already run this
module as the `runner` user with passwordless sudo (the workflow already uses sudo there). Workers get
`COCOLO_TEST_CI=1` (parallel_tests.worker_environment). The requirement gate reads `integration-timings-*`, so
API-3 becomes `demonstrated` when the shard passes. The macOS job that also runs `--stage integration` skips these
two tests with their reason.

For the primary: on the first CI run, confirm the shard log shows the two TwoUsersTests as passed, not skipped. If
they skip, the skip reason names the missing piece (sudo, useradd, or the CI variable).
