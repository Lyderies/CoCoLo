# Audit A4-R: S32 runner fixes that need no design (decision 1043)

Code-writing builder exception (logged by the primary in NATIVE-LAUNCHES.md). Worktree cocolo-a4r, branch
fix/audit-a4-runner, base bab8d074 (batch 0.8.86). Lifecycle path C (security / launch path). Source findings:
AUDIT-0.4.0-since-1124.md "Audit A4a result"; CoCoLo run reviews/040-audit-a4a-runner-run-20261204-232457
(result.json, vresult.json). Merge bar (written before round 1): no HIGH open; MEDs below fixed; LOWs go to the
follow-up list. NOT in this unit: A4-T (runner state out of the child-writable project, custody across crashes).

## Accepted requirements (copied from reviews/040-audit-a4-fix/REQUIREMENTS.md, unit A4-R only)
- A4R-1 (C1, HIGH). Runner children get an allowlisted environment per provider (only the auth/home variables that provider needs,
  named in one place); extra_env passes the same rule; the per-adapter scrubs are live (no dead SCRUBBED_ENV); the runner path drops
  CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS and sets the same DISABLE_* as the restricted path. Test: synthetic canary variables
  (COCOLO_TOKEN, SSH_AUTH_SOCK, a fake secret) never reach either provider's environment.
- A4R-2 (C2, MED-HIGH). children_check runs only a fixed installed helper with validated arguments and an explicit minimal
  environment; policy files naming any other argv are refused. Its output and the child-written hand-off text reach the next session
  only as quoted untrusted data.
- A4R-3 (P1, HIGH). One close-before-replace step: no session is replaced, retried or restarted until the old adapter's end()
  returns True; all four paths (responses==0 EOF, start timeout, session_died with responses>0, codex_blocked, failed begin_session)
  use it; the launch record closes only after confirmed cleanup, so the live count never drops a living child.
- A4R-4 (P2, MED-HIGH). Writes to a child's stdin are bounded and cancellable with a deadline; a child that stops reading cannot
  block STOP, timeouts or signal handling; a write failure ends the session through A4R-3.
- A4R-5 (T3, HIGH). Every read of child-controlled data is bounded before allocation: line buffer, event queue, retained agent
  texts, rollout tail, lifetime.json and every .orch record (size checked before read; FIFOs and non-regular files refused).
- A4R-6 (T4, HIGH). Every runner write under the project (HANDOFF_NOW, records, locks) refuses symlinks and non-regular files
  (O_NOFOLLOW, owner and link-count checks); nothing outside the project is ever truncated or written through a link.
- A4R-7 (T2 part, MED). The daily cost cap is checked by the shared gate, deliver_safe_point and send_first; each result is
  accounted before queued work is released. (The missing-window fail-open is owner decision RT-19j and is NOT changed here.)
- A4R-8 (T5, MED). A failed or is_error provider result is never reported as an answer.
- A4R-9 (tests, MED). E1: compaction test reaches the real full condition and asserts compact returned True. E2: the retry test
  arranges a real exceeded cap and asserts the launch is refused. The git race test injects at a function that exists. Process
  control tests use the existing FAKE_HOLDER / FAKE_NOREAD / FAKE_CHILD / FAKE_DIE fixtures with real disposable children
  (blocked stdin, early EOF, failed cleanup, no replacement on cleanup failure).

## Observable criteria this unit builds and tests (tests/test_audit_a4r_runner.py unless named)
| ID | Observable criterion |
|---|---|
| A4R-1 | `runner_transport.child_environment(provider, environ, extra)` is the one allowlist (CHILD_ENV_COMMON + CHILD_ENV_PROVIDER[provider]); both transports build their child environment only through it (synthetic COCOLO_TOKEN, SSH_AUTH_SOCK, GITHUB_TOKEN, ANTHROPIC_API_KEY canaries never reach either fake provider; CODEX_HOME never reaches Claude, CLAUDE_CONFIG_DIR never Codex); an extra_env name outside the allowlist is refused (ValueError); each transport's SCRUBBED_ENV is applied; the runner path drops CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS and sets DISABLE_AUTOUPDATER, DISABLE_NON_ESSENTIAL_MODEL_CALLS, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC for Claude. |
| A4R-2 | validate_policy accepts children_check only as `["{runtime}/cli.py", "learning-update-check", "--project-root", "{project}"]` (optionally `"--state-root", "{state_root}"`); any other argv is refused by load_policy. The runner runs it as `sys.executable -I -B -S -X pycache_prefix=/dev/null <installed cli.py> ...` with an explicit minimal environment (no COCOLO_*, SSH_AUTH_SOCK or other caller variables) and turns its bounded JSON answer into one of fixed strings. The hand-off text and that status reach the next session only inside the quoted untrusted-data block (preamble_text), never as bare lines. |
| A4R-3 | `Runner._retire_session` is the one close step: the launch record is closed only when the adapter's close() returned True; otherwise the adapter is kept (`_unretired`) with its launch record open, and `begin_session` (every replacement, retry and restart path) waits for that cleanup (bounded by cleanup_replace_wait_s, STOP-interruptible) and stops the runner (`cleanup_failed`) instead of starting another session. Real children: a Claude child whose stdout closed early while a descendant lives is emptied before the replacement starts. |
| A4R-4 | `ProcGroup.write(text, timeout, cancel)` writes non-blocking with a deadline: a real child that never reads (FAKE_NOREAD) makes it raise within the deadline, and a cancel (STOP) ends it sooner; the Claude transport turns any write failure into a session end (`_eof`, so the runner retires it through A4R-3); Codex's prompt feed has the same deadline. |
| A4R-5 | `_Lines` drops a line longer than LINE_MAX (no unbounded buffer); adapter event queues are bounded (EVENTS_MAX, reader backpressure, dropped once the group is abandoned); Codex keeps at most TEXTS_MAX bytes of agent text per turn; TurnMeter reads at most ROLLOUT_READ_MAX per call; lifetime.json, state.json, records JSON, record rows, inbox, commands, decisions, proposals and events.jsonl are opened O_NOFOLLOW|O_NONBLOCK, refused unless regular, and size-checked before reading (FIFO never blocks). |
| A4R-6 | Runner writes under the project go through runner_records' safe helpers: appends open O_NOFOLLOW and refuse a non-regular, foreign-owner or hard-linked (nlink != 1) target before writing; marker files (PAUSE, HANDOFF_NOW, STOP, PHASE_DONE, runner.pid) are replaced atomically (never written through a link, never truncating a linked inode); lock files open O_NOFOLLOW and must be regular; directories below the project are walked with O_NOFOLLOW (a symlinked .orch or .orch/records is refused); the state folder is chmod-ed through a no-follow descriptor. |
| A4R-7 | `_gate()` answers `daily_cap` once today's spend reaches daily_budget_usd, so `_send`, `deliver_safe_point`, `send_first` and adapters' queued work all hold; the Claude and Codex transports no longer dispatch queued work on their own when a result arrives: the runner accounts the result (feed) first and then releases queued work through the gate (pump). |
| A4R-8 | A result with is_error true or a subtype other than success, or one whose turn produced no fresh text, answers nothing: API queries get no reply (replayable), owner questions stay pending (re-held at most once) and are not resolved. |
| A4R-9 | test_s32_round2 compaction test reaches IDS_MAX through real intake and asserts compact() is True and the generation advanced; a new pending-hand-off retry test arranges a real exceeded hourly cap and asserts no launch; the git race test injects at runner_proc.run (exists; asserted fired); process-control tests use FAKE_NOREAD, FAKE_HOLDER, FAKE_EXIT, FAKE_CHILD, FAKE_DIE with real disposable children reaped by the test. |

## Follow-ups not in this unit (for the primary)
- A4-T (T1, P3, P4): authoritative records still live in the child-writable project; HANDOFF_NOW/PAUSE/STOP/state.json can
  still be forged or deleted by a child (A4R-6 only stops writes escaping through links).
- core_api's own writes to .orch/records (CoreService, called in-process by the runner) are core-service code, not changed here.
- T6 (redaction of tool operands in activity/messages) is not in A4-R.
