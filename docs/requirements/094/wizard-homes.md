# Wizard driver home assumptions

This correction changes fixture state only. `WizardTerminalTests.setUp` creates
an empty `.local/state/codex-agents` chain for explicitly named established-home
scenarios, after the existing real state-location probe and before any test body
or preservation baseline. Each of the three new directories is created with
mode 0700. The probe must name exactly that root inside the disposable HOME.
Creation uses neither `exist_ok` nor chmod: unexpected existing entries fail
fixture setup instead of being reused or having their permissions changed.

The fixture creates no ledger, keys, authorization, admission history, installer
records, client configuration or service state. An initialized home here means
the private empty directory chain exists; it does not claim an authorized
collector or an installed project. The actual owner CLI, version, login,
interpreter, client resolution, Git and runtime checks still run through the
existing drivers and their existing stand-ins. No new reply substitution,
monkeypatch, bypass, skip or automatic menu answer is added.

## Explicit selection

The `established_home_tests` sets are the exact scenario inventory:

- `tests/test_setup_sh.py`: 56 named terminal bodies, also inherited unchanged
  by the direct driver. They cover checks, session warnings, project selection,
  install/update, commit, summaries, retries, collector status, mocked ledger
  upgrades, commands rules and owner-key menus. Fifteen of the 17 existing kept
  terminal runs are selected; the empty-home quit and legacy move/upgrade runs
  are excluded. `wizard_direct_driver.py` inherits this same setup before its
  driver initialization; starting or restarting a wizard does not seed state.
- `tests/setup_update_support.py`: 32 additional named update/answers bodies.
  They require an initialized machine even when the selected project is fresh
  or lacks an install. Setup occurs before `installed()` builds or restores a
  snapshot, and before tests take manifest, commit-count or remembered-project
  baselines. Snapshot machinery itself is unchanged.
- `tests/setup_straight_support.py`: 22 additional named straight/billing
  bodies. A fresh *project* in these contracts means no project install; it does
  not require missing machine state. In particular, quitting at the project
  choice still checks that no project orchestration was installed, and quitting
  an installed project still preserves its manifest and clean Git status.

These are explicit names, not a default for every subclass, helper, `start`,
`make_project`, `--answers` invocation or `--update` invocation. New test names
remain uninitialized until their home contract is reviewed. Repeated `setUp`
in the path-expansion test creates the same fixture in each newly allocated
disposable home. Existing no-writes assertions, inputs, approvals and menu
choices are unchanged. In particular, backing out of owner-key menus still
runs no key operation, refusing a commands rule still writes no rule, and
unsupported synthetic HOME still fails the real account-home check.

## Assumptions that do not apply

An empty machine home is not an interchangeable fixture for tests whose first
expected screen is the existing-home checks screen. Ordinary missing-root entry
now asks Set up / Configure / Quit before those checks; version and login probes
may also refuse missing private state. Seeding the selected established-home
fixtures removes that accidental precondition mismatch without answering the
new first-use question or changing any probe result.

The initialized-home assumption deliberately does **not** apply to these six
existing bodies:

| Body | Preserved home contract |
| --- | --- |
| `test_quit_on_the_first_screen_changes_nothing` | HOME stays completely empty before startup, and its existing assertion still requires it to remain empty after cancellation. |
| `test_old_records_are_shown_and_moved_only_when_approved` | Only the legacy root is planted; no competing default root is created. |
| `test_declining_the_move_registers_nothing` | Only legacy state exists, and declining still must register nothing. |
| `test_old_records_that_also_need_the_upgrade_get_both_questions_before_anything_moves` | Legacy-only move and separate ledger-upgrade approvals retain their original inputs and assertions. |
| `test_S4_2_set_up_asks_before_moving_earlier_records` | Legacy-only straight setup retains its move refusal and registration-log assertion. |
| `test_U3_a_missing_unknown_or_invalid_answer_is_refused_naming_it_before_anything_changes` | Invalid answers still refuse before entering the wizard with missing private state. |

The move-report formatting test
`test_the_one_time_move_of_the_records_is_explained` is different: it plants no
legacy root and supplies a historical `state_moved` registration reply. It is
selected as an established-home reporting case. Likewise the existing mocked
ledger-upgrade replies describe records in the current location, not a real
legacy-only migration fixture.

New missing-root entry coverage, installer fresh-home coverage and early legacy
owner-state coverage are outside these fixture sets and remain unchanged.
This correction does not turn cancellation or first-use coverage into an
established-home success path.

## Remaining conflicts and evidence limits

Source inspection identifies conflicts that empty private fixture directories
cannot fix and that this assignment does not authorize changing:

1. `test_quit_on_the_first_screen_changes_nothing` still expects the old Step 1
   client/sign-in text before cancelling, while real empty-home entry now shows
   the installation-intent choice first. Its empty-HOME assertion and original
   cancellation input are retained; initializing it would defeat its purpose.
2. The four legacy-only bodies above expect the move question at collector
   registration (after project checks/install/commit). Production now reviews
   and settles legacy state before `step_checks`. Their planted signer-only
   records and registration stubs also do not establish a real early migration
   or valid ledger upgrade. Creating a default root would introduce competing
   roots and hide neither conflict correctly. Their fixtures and assertions
   remain untouched.
3. Established-home straight Set up reaches `step_install` without entry-time
   install consent. Production therefore asks `Install now` with `preview=True`;
   `ask` does not imply that answer from straight mode. `to_fresh_choice`,
   `straight_set_up` and `set_up_to_commit` keep their original key sequences.
   The declining-commit, profile/rule-refusal, straight retry, straight install,
   missing-signature and current-signature straight tests still expect Commit
   without answering this Install question. The straight install test also
   asserts that `Install now` never appears. Those expectations cannot be
   satisfied by changing home setup; no consent is inferred or auto-sent here.
4. Empty state cannot repair any later actual CLI, client, authorization,
   account-home, Git admission, service, ledger or runtime refusal. Existing
   mocked replies do not prove those production lifecycles. Answers-file,
   update, engine and reviewed-install routes do not gain ordinary fresh-entry
   consent from this fixture correction. New failures beyond home setup remain
   for the primary's execution and review; this document claims no exhaustive
   runtime failure list or broader compatibility.

The supplied wider-selection baseline is 15 terminal, eight straight and three
update failures. It was not rerun here, and these source findings are not new
pass/fail counts. Only the five assigned files were edited. No tests, lint,
registry work, staging, commits, installations, activation or agents were run.
No owner state, account permissions, other checkout, running service or
credentials were changed. Primary owns rerunning the original drivers, lint,
registry and commit, including reporting the remaining conflicts separately
from fixture-state failures.
