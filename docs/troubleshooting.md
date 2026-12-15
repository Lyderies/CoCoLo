# Troubleshooting

Your only command for COCOLO is `./setup.sh`, run from the root of this repository. Nearly every fix
below is "run it again". See the [setup wizard](setup-wizard.md) for what each step does.

## `status_collector_unavailable` or `runtime_newer` after another project was updated

Another CoCoLo version holds the shared learning state. An already-installed 0.3.x client
cannot show the new repair message, so it may show `status_collector_unavailable` or
`runtime_newer` instead. New clients name the version holding the state and print the command
using the clone and project paths from the local install record.

In a plain terminal, use your actual CoCoLo clone and project paths in this command:

```sh
cd /path/to/CoCoLo && ./setup.sh /path/to/project
```

Choose Configure, then "Update the install and walk through every step". If a child run is
still active or unsettled, let it finish and try again. If the local install record is missing,
locate the clone you used to install CoCoLo; the message cannot supply its exact path.

## "That passphrase did not unlock the key."

`attest.py` asks `Try again or Exit? [T/e]`; press Enter to try again. The line before the prompt names
the key it is unlocking, such as `~/.ssh/codex-agents-owner`. ssh-keygen's own prompt names a private
copy of that file in a temporary folder; that is expected.

## "That did not work: that private key file does not exist"

The key location question hides what you type, in case a passphrase is typed there by mistake, so a typo
is easy to miss. It asks again twice; paste the location to be sure. You rarely need to type it: a key
whose `.pub` file beside it matches the owner key on record is found by itself, whatever its name in
`~/.ssh`.

## "Collector status: not ready" or "provider observation unavailable" with `account_invalid_response`

Seen only with the first 0.3.0 test build: commands run from your own terminal (setup, status and the
billing attestation) were refused by the orchestrator's account service. This release lets your terminal
read status and observe providers. Update this repository (`git pull`), then run `./setup.sh` and choose Configure, then
"Update the install and walk through every step".

## "the owner key must be a file in your own ~/.ssh folder"

Move the key into `~/.ssh` (mode 0600, no symbolic link, the folder writable only by you) and run again.
If it then says the key file has another link elsewhere, make a fresh copy in `~/.ssh` with `cp` (not
`mv`) and remove the old file.

## I lost my owner key passphrase

Run `./setup.sh`, pick the project and choose Configure, then "Replace a lost owner key". It creates a new key with a new
passphrase, then signs for that project. If the wizard says the project's orchestrator differs from this
setup, choose Configure, then "Update the install and walk through every step" first and skip the attestation step.

Replacing the key cancels every billing statement the old key signed, in every project, so each project's
children are refused with `billing_attestation_missing` until you choose "Re-run the billing attestation
only" there. A child whose run was opened before the replacement is refused at launch too. The old key
file stays in
`~/.ssh`; the new one is `codex-agents-owner-2` (or the next free number).

Only billing statements and grants not yet used are cancelled. QA, calibrations and promotions the old key
approved stay in force, so if the key may have been stolen rather than lost, review those too. A signed
learning release registry stops routing with `learning release registry signature is invalid`, because its
signature is the old key's: release those candidates again, or empty the registry, which is unsigned.

## "owner allowed-signers is not the owner key on record"

The owner key file in your records no longer matches the key the ledger recorded, so nothing can be signed
and billing statements stop counting. If you did not change it, a program may have, so find out what ran
before going further. To go on, choose Configure, then "Replace a lost owner key" in `./setup.sh`.

## Codex reports the collector unreachable or "filesystem operation failed"

The command ran inside Codex's sandbox. Run `./setup.sh`, choose Configure, then "Update the install and walk through every
step", and allow the rule in step 8 (Commands): the default there is "No, not now", so press Down once to
"Yes, allow these commands" before Enter. Then start a new Codex session in the project's folder.

## "input validation failed"

With a `field` beside it, a task, assignment, parent grant or route was refused. The `field` names where to
look, such as `task.family`; the value is never printed. A `field` naming a whole object (`task`,
`assignment`) means it is not an object or has a key the contract does not allow. The worked example in the
orchestrate-agents skill's `references/contracts.md` shows valid forms.

With a `reason` and a `next_step` beside it, the refusal says in plain words what was wrong (for example "the
retention time is in the future") and what to do next. Without a `field` or a `reason`, the cause is something else:
an invalid input file, or a check that depends on this machine or project.

## The Codex rule is "stale" after a Python or package upgrade

The rule names the exact Python build and runtime copy. Run `./setup.sh`, choose Configure, then "Update the install and
walk through every step", and choose "Replace it" in step 8. The learning hooks name that Python too: the
update renders them again, so trust them again in Codex's `/hooks` afterwards.

## "This Codex session can write to ..."

The session guard refused the command. Quit that session and start Codex in the project's own folder:
never on a folder that contains a set-up project, the orchestrator clone, your home folder, a folder above
it or `/`. "Run Codex without --ephemeral" means the session left no record to check.

## "This Codex session runs without its sandbox (danger-full-access)"

Open a normal sandboxed Codex session on the project itself. A disabled permission profile cannot
launch managed children through the protected command rule. Do not disable the guard or grant more
filesystem access to resolve this refusal.

Codex 0.164 omits filesystem-policy entries when its sandbox is disabled. Older orchestrator builds
reported that case as an unrecognized session-record format. The updated diagnostic identifies the
sandbox-disabled mode directly; it continues to refuse it. An unknown format in a sandboxed session
still needs investigation before managed commands can run.

## Codex refuses with `host_client_unknown`

The orchestrator tells Codex and Claude Code apart by the environment markers each client sets. A Codex
session started from inside a Claude Code session (for example from Claude Code's terminal tool) inherits
Claude's markers as well as its own, so the host check refuses. Quit it and start Codex from your own
terminal, in the project's folder.

## The Codex rule is "unsupported"

It works only in your account's real `~/.codex`: set `HOME` to your own home folder, unset `CODEX_HOME`
(or point it at `~/.codex`), replace a symlinked `~/.codex` with a real folder, and run `./setup.sh` again.

## "the learning state is still in its old macOS folder"

Your records are still in `~/Library/Application Support/codex-agents`. Run `./setup.sh`, choose Configure, then "Update
the install and walk through every step", and approve the move in step 5 (Collector) after checking the
creation date and owner key it shows. Until then every orchestrator command refuses. If it says the state
exists in both folders, keep the one in use, move the other out of both places, and run it again.

## "XDG_STATE_HOME must be inside a hidden folder in your home"

Unset `XDG_STATE_HOME`, or point it at a hidden folder in your home such as `~/.local/state`, and run
again. The default records folder is `~/.local/state/codex-agents`.

## "a child run is active; nothing was changed, try again when none is running"

The command needs the shared ledger to itself, and a child is running (or its service stopped and has
not yet settled it) in some project. Nothing was stopped. Wait for the child to finish, or ask the
primary to cancel it, and run the command again.

This message can still come from an already-installed older update command, or
from a different command that requires drained maintenance. Run the update from
the CoCoLo clone named in the local install record to use Update hand-over below.
The current update proceeds with a running child. An unreadable existing ledger
still refuses before any write, with `update_check_unavailable`; check that the
state folder is readable by this account and run the update again. The pre-check
is repeated immediately before hand-over and installation.

## Interrupted package update

`codex_install_pending` means `.codex/orchestration/install-pending.json` records
an unfinished Codex package update. The refusal names its version and the original
Python. From a download of that **same version**, put that Python's `bin` directory
first on `PATH` and run `./setup.sh --update` again, choosing the same project.
For example, with the original Python installed under `/opt/python/3.14/bin`, run
`PATH="/opt/python/3.14/bin:$PATH" ./setup.sh --update`. Setup checks the Python
before using it. An invalid marker is refused before any package write.

The marker binds both the rendered hooks and compiled manifest to the original
Python. A different trusted Python cannot prove those same bytes, so retrying
unchanged with that Python will keep refusing. If the download is gone, obtain a
fresh official copy of the version named in the refusal and use it as above.
If the original Python is gone, or the marker is damaged, recover as follows:

1. Close project agent sessions and stop any setup currently running. Save a full
   copy of the project's `.codex`, `.agents`, and
   `.claude/skills/agent-orchestration` folders outside the project, including
   ignored and untracked files. Keep this copy until recovery finishes.
2. In the project, use `git log -- .codex/orchestration/install-manifest.json`
   to find the last successful, complete install commit. Usually it is `HEAD`.
   Substitute that commit for `GOOD_COMMIT` below:
   ```sh
   git restore --source=GOOD_COMMIT --staged --worktree -- .codex .agents .claude/skills/agent-orchestration
   git clean -ndx -- .codex .agents .claude/skills/agent-orchestration
   ```
   The second command only previews untracked/ignored files left by the update,
   including its marker, local hooks and bytecode. Move any of your own files
   in that preview outside these folders. Once the remaining preview contains
   only saved package output, remove it with:
   ```sh
   git clean -fdx -- .codex .agents .claude/skills/agent-orchestration
   ```
3. Restore your own work from the saved copy and commit your own files. Keep
   installed package files at the bytes of the successful install. From the
   same unfinished version's fresh download, run `./setup.sh --update` with your
   current trusted Python; it now creates fresh hooks and bytecode for that Python.
   Configuration files remain project-owned: save and commit their intended
   contents before retrying.

These steps recover the project files. Keep the account's takeover journal and
authorization records: the same version's setup resumes that hand-over. If the
unfinished version itself can no longer be obtained, retain the saved folders
and ask for recovery help with the version and refusal text; using another
version cannot resume its account takeover authority.

## An interrupted update publication

Setup or the installer may stop with "could not confirm the hand-over record" or
"An earlier handover could not be confirmed". This means an earlier update was
interrupted while its files were being published (a `.promoting` marker has no
matching `.published` marker). CoCoLo stops on purpose to protect your project, and
it changes nothing further until the earlier update is checked.

If the installer instead says "An earlier handover could not be checked", its hand-over
records could not be read safely (for example a folder with the wrong owner or
permissions, or a missing or unreadable record). That is not proof of an interrupted
update, but CoCoLo stops for the same reason and the same steps below apply.

What to do: keep both copies of the files exactly as they are, do not delete any
markers or folders, and contact support with the refusal text, or follow the manual
steps under "Interrupted package update" above. Automatic recovery of an interrupted
publication arrives in 0.5.0; until then this recovery is manual.

## Update hand-over

An update can proceed while a child runs. Setup then warns that the project's
service is running that many child runs and that the update may end up to that
many as `lost`, including runs that replace those currently running; finished
results remain available for recording by the currently
enrolled host. Other projects keep running, and their slots remain held until
their own update or the ordinary account recovery rule. Status lists their
locally verified update commands.

Only as many child runs as setup's warning showed may be ended. Setup passes
that number to the hand-over (`learning-update-takeover --lose-children N`) and
the hand-over records it. The consent is a number of runs, not particular runs:
a run that started after setup showed its plan (for example in place of one
that finished meanwhile) can be ended within that number. Without it (or when
more runs are counted than it names) the update never ends a running child: it
sends no stop that ends runs and no signal. When more child runs are counted
than setup showed (it showed none, or fewer), the update stops with
`child_run_started` once the collector has stopped and before the old service
is touched: nothing was stopped and the update was undone. The collector starts
again on next use (any CoCoLo command starts it); those runs can then finish
normally, and until it has started, each of their calls to it is retried for
up to 10 minutes, after which that run fails. When they have finished, run
`./setup.sh --update` again. If the update could not be put back, the collector
stays paused and those runs wait for it (each call up to 10 minutes, then the
run fails). Run `./setup.sh --update` again now to retry restoring the previous
state.

An orchestration opened before an update can be closed by the same host class
with `learning-close-orchestration --orchestration-handle HANDLE --status completed`
(and the usual project/state options). When this project's update handed it over,
the command reports: "Closed. It was opened before CoCoLo was updated."
Unfinished work still prevents the close. Status, checkpoint, pause and resume
commands keep the earlier-scope refusal; close performs the verified hand-over lookup.

Portable project backups and learning-source images carry no takeover authority
or sealed project lifecycle history, so their old handles are unavailable after
restore. Separately retained history without this machine's verified hand-over
cannot be closed through the update lookup. Its ordinary 24-hour idle close still
applies once no unfinished work or holds prevent it. Open a new orchestration
under the restoring runtime for new work.

`predecessor_unverified` means the installed runtime's lineage could not be
verified. Nothing was changed. Use the project's recorded CoCoLo clone and keep
the installed files intact while investigating.

An idle old service is stopped through its own private endpoint, from any CoCoLo
clone, with no signal. That covers a service an earlier setup started from a
CoCoLo source clone (0.8.85 and earlier did): the update checks that no child
run is counted for the project, that the service answers on the project's
owner-only runtime folder as your own account, and that its command line names
this project and state folder. You never need to stop an idle service by hand.
Setup and update now start the project service only from its protected runtime
copy under `~/.codex/agent-orchestration/` or the project's installed copy,
never from a CoCoLo source clone.

A hand-over that resumes past that point (its journal was kept) checks again
when it stops the old service: a counted child the owner did not accept as lost
is not ended. A 0.8.88 or later service is sent only its idle-only stop, which
it refuses while it holds work; an earlier service is sent no stop and is not
signalled. The update then stops with `service_still_finishing`. A 0.8.88 or
later service also keeps any work a client starts while its idle-only stop
waits: the stop is cancelled, never acted on, and the service stops by itself
once idle. If the old service refused the update's stop request, the update's
message names the reason it gave.

`predecessor_unproven` means a busy old service (one with a child run in
progress) could not be confirmed as this project's own service. Nothing was
changed and its child keeps running. When that run ends, run
`./setup.sh --update` again from any clone: the idle service is then stopped
through its own endpoint. If an idle service is still refused, its command line
does not name this project and state folder, or it does not answer as your
account on the project's private runtime folder; the message says it has no
child run in progress and names its process number. Nothing was changed.
Collect `ps -o pid,lstart,command -p <pid>` and the setup output and ask for
help.

`project_store_busy` means another program, such as a backup or records command,
is using this project's records. Nothing was changed. Let it finish, then run
`./setup.sh --update`. To inspect the holder yourself, run `lsof` on
`<state-root>/projects/<project-id>/history.lock` and the project's
`<state-root>/rt/<runtime-directory>/host.lock`. Keep lock files intact.

`update_busy` means another setup or records command holds
`<state-root>/collector-runtime.lock`. Nothing was changed. Let it finish, then
run `./setup.sh --update`.

`collector_unresponsive` means the collector holds its records lock but does
not answer. Nothing was changed. Wait a minute and retry `./setup.sh --update`.
If it still does not answer, inspect `lsof <state-root>/collector.lock` and the
collector's exit/status report. Verify its command and state root before ending
that one process with the operating system's process viewer. Never stop a
process by a guessed PID or a process-name pattern; the updater never signals
the collector.

An already-installed older client can still show its original compatibility
refusal; run the update from the clone named in its local install record.

After hand-over starts, `learning-status` names the unfinished phase. Run
`./setup.sh --update` for that project again to resume. If another project's
update is unfinished, finish the command named in the refusal first.
Do not remove the takeover journal, authorization marker, local store copies
or lock files to bypass recovery.

`collector_stop_failed` says whether the update was undone. When undone, the
collector starts again on next use. Otherwise collectors remain paused until
the update resumes. An unresponsive collector is never signalled by the update.
`service_stop_failed` leaves the hand-over resumable. A pre-B4t service receives
one identity-checked SIGTERM, with bounded escalation against that same process;
a newer service uses its authenticated stop operation. If escalation was needed,
the old child may still run and its slot stays held until it is proven gone.
`service_still_finishing` means the old service no longer takes new work (its
hint was withdrawn) but still holds work the update may not end, so nothing was
stopped. The update keeps the collector paused until it finishes, so that work
cannot reach the collector and may wait (each call up to 10 minutes) and then
fail; the old service stops by itself once its work has ended. Then run
`./setup.sh --update` to finish. This is a resumable failure, so it never says nothing was changed.

`predecessor_lock_inherited` means this project's old service stopped, but
another program still holds its records lock. Nothing was taken over yet.
Inspect the lock with `lsof` as above, let that program finish, then run
`./setup.sh --update` again. Do not signal a guessed PID.

A run the update ended can sometimes not be re-checked by the new version (its
records were written by an older one and cannot be proven unchanged). Health then
says: "A run ended by the last update is still counted because its records could
not be checked. It is harmless, takes no run slot, and will not clear by itself."
This is `hold_unverified_takeover`. Nothing needs doing: the update never frees
such a record by guessing, the service tries its settlement once and then leaves it
unchanged, and it does not delay later runs or updates. It is not the
`hold_overdue` warning, which still means a held resource is genuinely late.
Do not edit the project's history file to remove it.

The service remembers up to 64 such runs at a time. If more than 64 keep coming
back, the oldest are forgotten, and each forgotten one is tried again locally on
every sweep. That is a local check only: it makes no account calls, changes
nothing, and learns the run is unverified again from the saved record.

An installer failure after hand-over rolls managed files back where possible;
the records already belong to the successor, and its journal names the next
step. Run the update again to finish. A record reported as "could not be
verified" stays in custody: the update never frees it by guessing. Missing
memory-lock evidence also keeps the hold. A recorded pending preparation-folder
removal continues to be retried by the successor.

Before any signal, the updater rechecks only the candidate's uid, birth time
and exact project launch line. macOS also checks pending exit/exec events; its
numeric-PID reuse interval remains (decision 323). Linux uses a pidfd where
supported; older kernels use the same birth recheck rule. No process descriptor
table or user-wide process list is read. Adoption requires the successor to
acquire the lifetime flocks; a held lock is never explained away.

The owner-only state root has the existing trust level: a same-user program
that presents the exact service arguments can receive a signal itself. The
entry hash attests the file on disk, not the running code. Exec after the last
check can replace the program in the same process before the signal arrives.
These are the accepted A1.7/TL residuals, separate from macOS PID reuse. A real
predecessor service starts children as separate processes rather than execing
itself. Later services use the stop operation without signals.

State roots on network file systems without real cross-process flocks are not
supported. Use a local file system for the protected state root.

## `ledger_upgrade_required`, or "these records were written by an earlier version"

Your orchestrator records come from an earlier version. Nothing was stopped or changed. Run `./setup.sh`
for the project, choose Configure, then "Update the install and walk through every step", and answer "Yes, upgrade them"
in step 5 (Collector). It keeps a checked copy first and says where. Then run setup for every other
project on this machine: they share the records and need this version too.

## `ledger_upgrade_failed`

The records could not be upgraded and are as the earlier version left them; the message names a copy of
them too, and setup says what stopped it when that is a plain fixed message. Install the earlier version
in this project again to keep working, keep the copy, and report the problem with that message.

## `ledger_upgrade_capacity`

The upgrade stopped before it wrote anything: every project's records are backed up before the upgrade,
and those backups do not fit. Either there is not enough free disk space (setup says how much is needed
and how much is free: free some and run setup again), or one project's backup would be over the 16 GiB
limit (setup says which project, by its position, and its size: keep using the earlier version and
report it). Release 0.3.0 refused any project over 128 MiB here; 0.3.1 streams the backups, so size
alone no longer stops an upgrade.

## `registration_incomplete_after_upgrade` or `ledger_upgrade_unknown`

The first means the records were upgraded but registering the project did not finish: run `./setup.sh`
again and repeat step 5 (Collector). The second means the upgrade stopped and the records could not be
read afterwards: delete nothing, keep the copy the message names, and report the problem.

## "collector did not stop for maintenance", or "collector stopped too late for this command"

A command asked the shared collector to pause and it was slow to do so. Nothing was changed. If the
message says "it is still running" or "was started again", run the command again. If it says "is not
answering", the next command starts the collector again; run `learning-status` (or `./setup.sh`, verify)
and then repeat.

## `collector_not_started_after_registration`

The project was registered (and, if you approved it, the records upgraded), but the collector did not
start afterwards. Run `./setup.sh` again and repeat step 5 (Collector).

## Another project stopped working after this one was updated

Every project on the machine shares one set of records and one collector. Once one project is updated,
the others are refused (the collector "differs from the owner-authorized runtime", or a newer ledger)
until you run `./setup.sh` for each of them and choose Configure, then "Update the install and walk through every step".

## "collector did not become healthy"

The shared collector was started and did not answer within 20 seconds, which happens only on a very
busy machine or when it cannot start at all. It keeps starting by itself: run the command again. If it
keeps failing, run `./setup.sh` and choose Configure, then "Update the install and walk through every step"; step 5
(Collector) says what is wrong.

## A dispatch refused with `preparation_...` or `run_client_changed`

The project's service prepares a child before launching it, and says which step stopped it:

- `preparation_managed_configuration`: managed (enterprise or MDM) settings for the provider's client
  are present on this machine, which COCOLO does not run children under;
- `preparation_client_missing` or `preparation_client_unsupported`: the provider's client was not found,
  or lacks an option a child needs; update or reinstall the client;
- `preparation_client_changed` or `run_client_changed`: the client changed while the child was being
  prepared (an update, say); dispatch a fresh run;
- `preparation_export_failed`: the committed files the child reads could not be exported; check that
  every path the assignment reads is committed;
- `preparation_backend_refused`: the client is set to a metered (API) backend;
- `preparation_invalid_input` or `preparation_not_authorized`: the run's inputs were refused; open a
  fresh run;
- `preparation_full` or `preparation_busy`: the project's service had no free preparation slot; wait for
  a run to finish, or run `./setup.sh` to restart the service, then open a fresh run;
- `preparation_failed_at_<step>` or `preparation_unavailable`: an unexpected error at that step of
  preparing (for example `preparation_failed_at_workspace`); report it with the reason;
- `preparation_worker_busy` or `preparation_worker_failed`: the prepared run could not be handed to its
  worker; run `./setup.sh` to restart the project's service, then open a fresh run;
- `run_account_call_failed`: a call to the account service failed; run `learning-status`, then open a
  fresh run.

Release 0.3.1 and earlier said only `run_unavailable` for all of these.

## `account_closed_without_reply`

The account service closed the connection without answering, usually because the collector stopped
while the call was in flight; the next command starts it again. Try the command again. Run
`learning-status`: `collector_previous_exit` says how the last collector stopped (`signal`, `requested`,
`state_removed`, `thread_ended`, `stop_forced`, or `error` with the error's type and code locations). Report an
`error` with those fields. `stop_forced` means a stop took longer than 15 s and was ended; its
`stalled_in` names the step it was stuck in. Report that too. Releases before 0.3.3 said `account_invalid_response` for this.

On 0.8.28, an `error` of `SQLReadError` passing through `bind_session` was an account read colliding
with a hook's session bind. Codex package 0.8.29 fixes it: update.

## A billing probe refused with `observation_unavailable` or `probe_..._failed`

The probe names the step that stopped it before launching anything:
- `observation_unavailable` (after one automatic retry): the Claude client could not be read; check it
  is installed and signed in, then try again;
- `probe_preparation_failed` or `probe_preparation_unknown`: preparing the probe failed (unknown when
  its cleanup could not be confirmed, which keeps its slot);
- `probe_worker_failed` or `probe_step_failed`: the probe's worker or another step failed. Report it
  with the reason. A probe that failed this way before its model started frees its worker, so the next
  probe can run (0.3.3);
- `probe_worker_unavailable`: the machine's probe worker is held by a probe whose cleanup could not be
  confirmed, or has stopped, and only a restart frees it. Restart the collector (`setup.sh` repairs it),
  then probe again.

## "the account is stuck … and waits to restart itself until it can prove the processes it started have ended"

An account lane (signature checks, billing probes or provider observations) holds work whose end it could not
confirm, so it restarts its own services, but only once it has proved that no process it started can still be
running. The line names each process it is waiting for and the command that checks it (`ps -p <pid>`,
`pgrep -g <pid>` for a process group, `pgrep -s <pid>` for a session). It checks again every minute and
restarts by itself once they are gone. If one stays listed, look at it: a leftover COCOLO helper can be stopped
(`kill <pid>`). Once nothing is listed, restart the collector (`./setup.sh` repairs it). A lane that "may have
started a process whose id it does not have" cannot name one: check `ps -ax` for a leftover COCOLO helper
before restarting the collector.

## `probe_busy`

The Claude billing probe needs one of its account's six run slots, and none was free, or another probe
for the account was running. Nothing was admitted. Try again when a run has finished. Right after an
upgrade from 0.2.x, runs that version recorded count as running for a day after they started (it
never recorded when one finished), so they can hold slots until then; see `claim_busy`. Release 0.3.1
and earlier reported this as `probe_unavailable`.

## `admission_capture_limit` or `admission_capture_work_limit`

Before admitting a child or a billing probe, the account service reads the provider readings and earlier
decisions that can still change the decision: about the last day of them, plus older ones still in force.
These reasons mean even that did not fit in one bounded check (4,096 records and 2 MiB), so nothing was
admitted. It happens only under very heavy use: about ten times the readings of a busy day. Readings stop
counting after a day, and usage windows when they reset (up to a week), so try again later; if it keeps
happening, report it with the reason. A dispatch refused this way never launched and holds no slot; it
closes by itself, and `learning-classify-host-run-abandoned` then answers `already_closed`. On 0.3.2 such
a run could stay open on a project with long history (the command answered `history_conflict`); after
updating to 0.3.3 the project's next service closes it by itself.

Release 0.3.2 held a quarter of a megabyte, about one busy day of readings, so a dispatch on a busy
account could be refused with this reason even though its open was admitted. Release 0.3.1 and earlier
read the whole history, so a project with long use refused every run and reported `account_unavailable`
instead. Update to 0.3.3 or later.

## `claim_busy`

Usually six children are already running on this machine, or on the same provider account, which is this
release's limit (a project may run three of them; a fourth from one project is `preparation_full`). Wait for one to finish (or ask the primary to stop one), then ask
again. A place held by a run whose project service stopped or crashed is freed by that project's next
service, which starts with the project's next command, as soon as nothing of the run is still running;
`learning-run-status` then reports that run as `run_lost` (abandoned, outcome unknown); in the first moments of
the new service it may answer `run_settling` (`ready: false`, no outcome yet): ask again shortly. If it keeps saying so for minutes, `learning-status` shows `project_service.warm_up`: `failing` names the check
(`listing` or `sweep`) and a fixed failure code; the service retries by itself, and stopping it so the next command starts a fresh one is safe. Only when the
service cannot tell (its records of the run are missing or damaged) is the place freed one hour after
that run's deadline. After an upgrade from 0.2.x, runs that version left can hold slots for a day; see
`earlier_version_runs` under `learning_migration` stays `pending`, below.

`learning-status` shows what this project holds on the account in `account_holds`: run slots, run
bindings (runs opened but not yet started) and billing probes, each with how many are held, how many are
past due (freed at the next check), and when the next can be freed. `account_holds.summary` says it in one
line, for example `Account holds: 1 run slot held (next can be freed at 2027-01-15 08:05 UTC; deadline
2027-01-15 08:00 UTC), 0 bindings, 0 probes.` An earlier collector does not report them
(`not reported by this collector version`).

## `project_service_other_version`

This project's earlier service still owns its records. Follow the update command
from its local install record, using that CoCoLo clone. The update verifies and
stops the predecessor automatically before adoption; see Update hand-over above.
An unverifiable or unresponsive service remains held with a plain refusal. An
ordinary project use does not itself perform an owner-authorized hand-over.

## `learning_migration` stays `pending`

The project's learning history moves to its own store the first time the project is used after an
update, but only while no child is running anywhere. Use the project again when things are quiet, or
run `cli.py learning-migrate-project --project-root <root>`; it says what is in the way.

After an upgrade from 0.2.x, the runs that version recorded count as running for a day after they
started. 0.2.x never recorded when one finished, and it enforced no deadline on a native Claude child,
so a day is a cautious rule. They do not hold back an update of COCOLO itself: they never ran under its
collector. `learning-status` and
`learning-migrate-project --status` show them as `earlier_version_runs`: `holding` is how many still
count, and `finished_by_ms` is when the last stops counting (milliseconds since 1970). From then on, the
move can start and their slots are free. Nothing has to be done.

## A verifier is refused for a result recorded earlier

The project's service keeps what it needs to verify a recorded result only while it runs. It stops
after twelve idle hours, and when the project is updated or migrated. Verify and run operational QA in
the same working session as the work; otherwise run the work again.

## Hook ingestion is idle or has never received an event

`learning-status` separates a running collector from event delivery. `freshness.state: idle` means
hooks have delivered events before and there is no recent activity; it does not prove a hook failure.
`awaiting_hook_review_or_first_event` means no hook events have been recorded: on the main checkout,
open `/hooks` and review the hooks after installation. Linked worktrees load their main checkout's hooks;
the checkout guard ignores their events rather than attributing them to the main checkout.

`client_failures.hook_ingest_rejected.last_reason_code` holds only a fixed collector code. For example,
`record_conflict` means an event identifier had different contents; `capability_mismatch` or
`provenance_mismatch` means the existing ingest contract rejected the event. `transport_unavailable`
means delivery was not confirmed; it does not prove the collector refused the event. Counts are historical
and are not reset by an idle session. Lifecycle hooks fire only at their lifecycle boundaries, and
bridged children have hooks disabled: their run lifecycle comes from the managed host records instead.

`provider_attestations` shows `present`, `missing` or `identity_missing` for each provider, using the
latest observed account and admission's owner-verified project lookup. `unavailable` means the collector
could not report it. This is attestation status, not admission: fresh identity, billing, headroom and the
other gates still apply. For `billing_attestation_missing`, choose Configure, then "Re-run the billing attestation only"
for that project in `./setup.sh`.

## Operational QA fails without test output

QA keeps stdout and stderr private. `learning-run-operational-checks` returns separate `diagnostics`
with a fixed reason code and exit code for each returned check; the receipt's check report is unchanged.
These are the checks' exit codes: a successful CLI call can still report a failing check. A cleanup
failure aborts the command before it returns per-check diagnostics; the command fails closed.
`nonzero_exit` means the wrapper failed, `deadline_elapsed` means it timed out, and
`temporary_storage_limit`, `temporary_storage_invalid` or `temporary_storage_unstable` names a storage
guard. `snapshot_rejected`, `launch_rejected`, `execution_rejected` and `snapshot_changed` identify the
stage without revealing paths or exception values. `runner_unavailable` is the fixed fallback when no
more specific reason applies. A terminated process may have a negative exit code;
large-file fixtures can exceed QA's resource limit. Inspect the wrapper locally, retaining the guard.
See the [in-process wrapper recipe and bytecode warning](manual-setup.md#operational-checks).

## A dispatch refused with `result_capacity_full`

The project's store has no free place for another result. Each project keeps up to 64 live
results: those of open orchestrations, and those still inside their seven-day retention.

- Close orchestrations you have finished with (`learning-close-orchestration`). Their results retire
  within seconds, and a new dispatch then fits.
- `learning-status` shows `project_capacity.results`: how many results are live, and the limit.
- Before 0.3.4, every result a project had ever stored counted, so a project could record only 64 in
  its whole life and then failed every child with `run_failed`. Updating fixes that; a full store
  recovers by itself at the project service's first cleanup.

## A dispatch refused with `result_capacity_busy`

The space for results is used up, not the store's count: children still running in this project reserve the
room their results may need (about two at once), and finished results you have not closed are kept, each at
its written size. This is also the case right after you cancel a run: its small recorded result stays until you
close its orchestration. Wait for a running child to finish, or close the orchestrations you have finished with that are still open
(`learning-close-orchestration`; their results retire within seconds, including a cancelled run's), then
dispatch again. An orchestration that was already closed as unattended (the service closed it after a long
silence) keeps its results readable until their retention ends, and cannot be closed again; only waiting
frees that space. `learning-status` shows `project_capacity.results_in_flight` against how many fit.

## Every review refused and nothing frees the space: restarting a frozen project service

A run whose child ended without a usable result can keep its result slot held in the project's service; once
enough are held, every new review is refused (`result_capacity_busy`) and its orchestration will not close
(`history_orchestration_pending`). From 0.8.87 the service settles such a run itself. If one is still held, the
primary session (Claude Code or Codex) or you, from your own terminal, can run this in the project folder:

```sh
python3 -I -B -S -X pycache_prefix=/dev/null .codex/orchestration/cli.py learning-restart-service --project-root .
```

From your own terminal means a real terminal: a process with no Claude Code or Codex markers and no terminal of its
own (for example something a review started) is refused `host_client_unknown`, and a review child is refused
`restart_child_refused`, before anything is read. The stop is sent only with the owner's enrollment, whose key lives
only in CoCoLo's owner-only state folder: a session that cannot read that folder as its owner (a sandboxed review
child cannot) is refused `owner_state_unavailable`, also before anything is read. Known limit, by design (the trust
model decided on 2026-11-13): any process of your own user that is not sandboxed can read that folder, so one that
carries no markers and opens a terminal of its own is a trusted caller like you; the markers and the terminal check
are a consistency check, not a proof of who is typing. The service still refuses while any child of its own may be
starting or running.

It first proves, from the launch journal and the process table, that no child of any run the project holds is
still alive, and that the running service is your own service for this project. A run in a container counts as
ended only once its container was recorded gone (`container_unproven` otherwise). Only then does it ask the service
to stop through the service's own stop (no signal, no install, the collector is untouched). The service makes the
final decision itself: it refuses (`proof_changed`) if anything was claimed or started since the proof, or if any
child of its own may still be starting or running, whatever it was told. The next CoCoLo request starts a fresh
service, which releases what the old one held. If any proof is missing it refuses with a reason (for example
`child_alive`: a child is still running and keeps running; `child_unproven`, `journal_unreadable`,
`service_unreadable`, `service_not_this_project`) and changes nothing; "not running" is said only when no service
holds the project's lock.
`service_stop_incomplete` means the service accepted the stop but had not stopped in time. A service that had not
begun stopping within its short window (10 seconds) took the stop back by itself and serves and launches exactly as
before; one that had begun finishes by itself. `learning-status` shows which; running the command again is safe.
`service_stop_unanswered` means the stop request got no answer (the same applies): the command gives the service a
deadline for its decision (15 seconds, shorter than it waits for the answer), and a service that could not decide by
then refuses, so it never stops after the command has said it serves on. `service_stopped_for_update` means a CoCoLo
update hand-over's stop was due at the same moment and went first: the service recorded that it stopped for the
update, not through this command's own stop, and was then seen to leave, so the command did not stop it itself; the
next request starts the updated service, and running the command again is safe if the project still holds stuck runs.
`service_update_stop_unconfirmed` means the same, except that the old service was not yet seen to leave when the
command stopped waiting (its lock was still held, perhaps already by the updated service, or could not be checked);
`learning-status` shows whether a service runs. `service_stop_cause_unknown` means the service left but CoCoLo could
not confirm which stop it acted on (the service's record of it was missing or unreadable); the command reports
`stopped` only when the service recorded that it began this command's own stop. `restart_check_failed` means an unexpected
error before anything was asked (nothing changed). `learning-status` shows each use under `service_restarts`; uses by
a session that may not restart the service (a review child, an unknown host) are only counted there
(`refused_callers`), apart from the last ten uses, and a refused session's reply never says what was recorded.

## A run's open refused with `open_capacity_full` (or `open_busy` before 0.4.0)

This project already has as many runs being opened, or opened and not yet claimed, as the account allows:
up to four opens in progress at once, and up to 4,096 runs opened and not yet started.

- `learning-status` shows `account_capacity.open_requests` (opens in progress) and
  `account_capacity.pending_bindings` (runs opened and not yet claimed), each with its limit.
- Wait for those runs to start or finish, then open the run again. An open that never finishes stops
  counting at its own deadline, and an opened run that is never claimed at its expiry (a day).
- Before 0.4.0, every open request a project had ever made counted, so a project could open only 256 runs
  in its whole life and then every open failed with `open_busy`. Updating fixes that: finished requests
  no longer count, and finished opens are removed a week after their run's expiry.

## A replayed open refused with `open_expired`

The open was finished more than a week ago and the account has removed its record. A run handle is never
reopened: open a new run for the task.

## An orchestration will not close: `history_orchestration_pending`

A run of the orchestration has not finished, or its result was never recorded.

- If `dispatch` lost or refused its reply after the child finished, dispatch the same handle once
  more while the project's service still runs; it returns the same result, which you then record.
- From 0.3.4, once the account has released the run, close works even if its result was never
  recorded, and the run is counted abandoned. A run still running blocks close until it ends.

## Every agent call is refused by "CoCoLo guard refused the call" (the guard's Python or file is gone)

Agent-side enforcement (S53g) is not active in 0.8.86: setup installs no guard. This applies only to a project where an
earlier test build installed the orchestration guard; setup reports that install and prints the rollback command below.
The guard fails closed: when the Python its hooks name or the guard file is gone or changed (for example after a Python
upgrade), every call in a guarded Claude session is refused, even reading a file. To recover:

1. Quit the agent session.

2. Roll the guard back without Python, from a plain terminal (not inside Claude or Codex):

   ```sh
   sh /path/to/CoCoLo/scripts/enforce-rollback.sh /path/to/project
   ```

   It moves the project's `.claude/settings.local.json` (which holds the guard hooks) aside to
   `.claude/settings.local.json.cocolo-off-<time>`, deleting nothing (and first keeps that copy out of commits through
   the repository's `.git/info/exclude`, since it names this machine's paths), and tells you when an installed managed policy
   names the guard; that one needs admin rights: `sudo mv` it aside as printed. Copy any other local settings back
   from the moved file if you need them. Setup in 0.8.86 does not put the guard back.

The guard refuses an agent that runs the rollback script or `scripts/enforce.py exception-revoke`: only you, outside any
agent session, can switch it off.

## Runner says custody unknown / custody.json unreadable

> **0.8.87:** the orchestrator runner is not offered until the S26 container go-live (owner decision 1048).
> `cli.py orch run` refuses with "Runner sessions need S26 containers (owner decision 1048); not offered in 0.8.87."
> and starts nothing. This section applies to records an earlier version left behind; `orch release-custody` and
> `orch status` still work.

**What it means.** The orchestrator runner (`cli.py orch run`) writes down every process its sessions start, with
each process's start time, in `<project>/.orch/custody.json`. Before it starts a session it checks that every
process an earlier session left behind has ended. When it cannot prove that, the process counts as *unknown*, and
unknown is treated as still running. That happens when a recorded process is still alive, when it cannot be
inspected, when the record was cut short ("was cut at N process groups"), or when `custody.json` itself cannot be
read.

**Why no new session starts.** Two orchestrator sessions working in the same project at the same time could both edit
files, commit or start agents. The runner would rather stop than risk that, so it stops with `cleanup_failed` and a
message such as "Processes of an earlier session may still be running (pid 4321: ...). No new session starts until
they have ended." The same message, with the list of pids, is kept in `<project>/.orch/events.jsonl` (an entry whose
`kind` is `cleanup_failed`).

All commands below run from a plain terminal (not inside Claude or Codex), in the project folder.

### The usual case: some processes were listed

1. Check each listed pid: `ps -p <pid> -o pid,lstart,command` shows whether it still runs and what it is;
   `pgrep -g <pid>` and `pgrep -s <pid>` show anything left in its process group or session.
2. If a listed process is a leftover of the earlier session (a `claude` or `codex` process, or something it
   started), stop it: `kill <pid>`, and `kill -9 <pid>` only if it is still there a few seconds later. Leave
   anything you do not recognise alone and look at it first.
3. Let CoCoLo prove they are gone and clear its record:

   ```sh
   python3 -I -B -S -X pycache_prefix=/dev/null .codex/orchestration/cli.py orch release-custody --project "$PWD"
   ```

   `release-custody` never stops or signals anything. It checks every recorded process and releases the record only
   when each one is proven gone: its pid no longer exists and nothing is left in its process group or session, or
   the pid now belongs to a different process (its start time differs), or the computer has restarted since it was
   recorded. It then prints each pid with the proof and notes the release in `events.jsonl` (`custody_released`).
   If any process may still be running it changes nothing and lists each one with the reason; stop those and run it
   again. It also refuses while a runner is running for this project (that runner looks after its own processes):
   stop it first with `cli.py orch stop`.
4. Start the runner again.

### When custody.json itself cannot be read (or was cut short)

`release-custody` refuses ("the record of earlier sessions' processes (custody.json) could not be read, so nothing in
it can be checked"), because CoCoLo cannot know which processes the file named. Do not just delete it: a missing
file looks like "nothing recorded" to the runner, so a new session would start next to anything still running. The
file lives in the project folder, where an agent session can write, so it can also be damaged by one.

1. Make sure no runner is running for this project: `cli.py orch status` shows its last `pid`; `ps -p <that pid>`
   should show nothing.
2. Find the processes the earlier sessions had. The runner's earlier messages and the `cleanup_failed` entries in
   `.orch/events.jsonl` list their pids; check each as in step 1 above. Then look for any other leftover runner
   session: `ps -ax -o pid,pgid,sess,lstart,command | grep -E 'claude|codex'`. A runner session is a `claude -p
   --input-format stream-json ...` or `codex exec --json ...` process; `lsof -a -d cwd -p <pid>` shows whether it
   works in this project. Your own open Claude or Codex windows show up too: leave those alone.
3. Stop each leftover runner process (`kill <pid>`) and check again until none is left.
4. Only then move the file aside, keeping it, rather than deleting it:

   ```sh
   mv .orch/custody.json ".orch/custody.json.unreadable-$(date +%Y%m%d-%H%M%S)"
   ```

   Keep the moved copy: it may show what happened to it.
5. Start the runner again. It starts with an empty record and writes a new one from its first session on.

## The health monitor reports `spiral_input_invalid` and review rounds stop being recorded

Since 0.8.86 the project's review history (`.orch/records/reviews.jsonl`) is read strictly: one malformed row, or a
row of an unknown version, refuses the whole history (audit A3). The health check reports `spiral_input_invalid`,
and new review rounds are not added (the reviews themselves still run). CoCoLo itself never writes such a row: every
version that keeps this file rewrites it whole, from checked rows only, with an atomic
replace. So a bad row means the file was edited outside CoCoLo or damaged on disk; look at it before you repair it.

To repair, in a plain terminal (not inside Claude or Codex), move the file aside; nothing is deleted:

```sh
mv /path/to/project/.orch/records/reviews.jsonl "/path/to/project/.orch/records/reviews.jsonl.bad-$(date +%Y%m%d-%H%M%S)"
```

The next review round starts a new history. The moved file stays for you to inspect; copy good rows back by hand
only if you need them counted (one JSON object per line, as the other rows show).
