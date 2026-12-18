"""C4: recovery after a restart, by name and label (PLAN-0.4.0-supervisor-slices.md, C4).

Closes RS-C-6 (reduced) and RS-C-9 for container runs, RS-3 for their processes: a run whose
service died (killed, crashed, or its machine restarted) is found again by the next service of the
project and settled, without waiting for the account's timed rule, but never while its container
may still run. Container mode only (`container_launch.SETTINGS`); v1 (process) entries keep
today's rule (`launch_journal.tree_state`) and are never asked of podman.

At service start and on each sweep (`project_driver.RunDriver._settle_lost`, on the sweep's own
helper thread), for every container entry an earlier instance of this project left unsettled, once
that instance's lock is free:

1. The OS is asked first, by label: the project's listing
   (`podman ps --all --filter label=cocolo.project=<project>`). Podman unreachable (or failing):
   nothing is settled and nothing is written to any entry; the listing is asked again after
   STOP_RETRY_SECONDS doubling to STOP_RETRY_MAX_SECONDS, and status says why the entries wait.
2. The entry is adopted (`LaunchJournal.adopt`): from then on this instance writes it.
3. Unless the entry already says `gone` and the listing shows no container for it, the container is
   stopped through the one stop action (`ContainerLauncher.stop`, reason `service_lost`, first reason
   kept): by its name, only if it carries the run's own labels (a container under that name that is
   not the run's is left alone and the run held), then removed, then "gone" asked of the OS
   (`container_runtime.stop`). A stop whose answer is not "gone" leaves the entry `stop_failed` and
   its slot held; it is tried again with the launcher's back-off (`retry_stops`) and here.
4. Once gone: an entry whose claim is recorded as admitted is settled as lost
   (`account.settle_lost_run`); an `intent` whose admission was never recorded is fenced
   (`account.fence_claim`, `FenceClaimInput`): the account closes the claim request for good, or
   answers that it admitted it after all, and the run is then settled as lost with that receipt's
   bridge run id. The workspace is removed and the entry written `settled` (outcome `settled`,
   `released` or `fenced`), keeping the stop's answer as its evidence. A refused or unreachable
   account call is asked again with the same back-off. Each run is settled once (the account's own
   receipts are idempotent, and a settled entry is never sent again).

Orphans: at start and every ORPHAN_SWEEP_SECONDS, each listed container of this project whose run
has no journal entry (the live set is read after the listing, and every intent is written before
its container is created, so a run being launched is never one) is stopped and reported; other
projects' containers are never listed, and a labelled one whose name is not its run's is reported
`skipped` and left alone (`ContainerRuntime.stop_orphans`).

A machine or VM restart needs nothing of its own: every container is then exited or gone, so each
entry is settled once by the same steps.

Standard library only.
"""
from __future__ import annotations

import time

from .container_launch import StartedContainer, stop_retry_delay
from .container_runtime import RUN_LABEL, Refusal
from .launch_journal import CONTAINER_OUTCOMES, MAX_STOP_DETAIL, JournalError
from .claim_storage import MAX_STORAGE_EVIDENCE_BYTES, lease_data
from .learning_contracts import canonical_json, parse_bounded_json
from .history_contracts import _DIGEST, matches
from .result_contracts import ResultLease, ResultLeaseBinding
from .login_store import ReconcileNoteError, ReconcilePersistenceError, identity_holds

RECOVERY_REASON = 'service_lost'
ORPHAN_SWEEP_SECONDS = 60.0
# Orphans named in status, newest kept.
MAX_REPORTED_ORPHANS = 16


def _wall_ms():
    return time.time_ns() // 1_000_000


def readable_custody(entry):
    """Structural preflight before destructive recovery; account settlement still verifies the seals."""
    try:
        if entry.get('version') != 2 or entry.get('state') is None:
            return False
        encoded = entry['storage_evidence']
        if type(encoded) is not str or not 0 < len(encoded) <= 2 * MAX_STORAGE_EVIDENCE_BYTES:
            return False
        raw = bytes.fromhex(encoded)
        body = parse_bounded_json(raw, max_bytes=MAX_STORAGE_EVIDENCE_BYTES)
        if (type(body) is not dict or set(body) != {'protocol_version', 'lease', 'seal'}
                or type(body['protocol_version']) is not int or body['protocol_version'] != 1
                or not matches(body['seal'], _DIGEST)):
            return False
        fields = dict(body['lease'])
        fields['binding'] = ResultLeaseBinding(**fields['binding'])
        proof = ResultLease(**fields)
        binding = ResultLeaseBinding(**entry['lease'])
        return (canonical_json(body) == raw and body['lease'] == lease_data(proof)
                and proof.state == 'claim_pending' and proof.binding == binding
                and binding.run_handle == entry['run_handle']
                and binding.attempt == entry['attempt'] and binding.claim_request_id == entry['claim_request_id'])
    except Exception:
        return False


class IdentityReconciliationPending(Exception):
    """Local refusal, not a project-history conflict or an account protocol reason."""


def identity_reconciliation_pending(entry, state_root):
    """A durable hold without the journal decision is uncertain, including identity-lock timeouts.

    Never infer a mismatch from an uncertain marker. Keep the run held until trusted reconciliation
    restores its decision; a recorded mismatch can use the normal outcome-preserving settlement.
    """
    if entry.get('identity_outcome') is not None:
        return False
    if entry.get('identity_pending') is not None:
        return True
    # Upgrade records without either field are also undecided; sign-in is not run evidence.
    return entry.get('version') == 2 or any(container is None or container == entry.get('container_name')
                                          for _, _, container in identity_holds(state_root))


class ContainerRecovery:
    """One project service's recovery of the container entries earlier instances left (see the module notes).

    `fence(entry)` and `settle(entry)` are the account's `fence_claim` and `settle_lost_run` for the
    entry, sent with its custody; `remove_workspace(path)` removes the settled run's workspace and says whether it is gone. All
    run on the caller's thread (the driver's sweep thread), never on its foreground account thread.
    """

    def __init__(self, launcher, journal, *, fence, settle, remove_workspace, release_capacity=None,
                 observe_after=None, note_pending=None, clock=time.monotonic):
        self.launcher, self.journal = launcher, journal
        self._fence, self._settle, self._remove_workspace = fence, settle, remove_workspace
        self._observe_after = observe_after
        self._release_capacity = release_capacity
        self._note_pending = note_pending
        self._clock = clock
        self.adopted = set()  # tokens of entries this instance took over and has not settled yet
        self._later = {}  # token -> (failures, when it is tried again)
        # S19b-2d: per machine (a CoCoLo machine name, or None: unbound): (failures, when it is listed again), and
        # the reason its last listing failed.
        self._machine_later, self._machine_problem = {}, {}
        self._orphans_at = 0.0  # the first sweep runs at start
        self._orphans = []

    def owns(self, token):
        return token in self.adopted

    def recover(self, entries, *, orphans=True):
        """One pass over these unsettled container entries (stopped instances' and adopted ones);
        {token: outcome} for each run settled now. Nothing is settled unless podman answered."""
        now = self._clock()
        project_id = self.launcher.runtime.project_id
        pending = [entry for entry in entries if entry.get('state') != 'settled'
                   and entry.get('project_id', project_id) == project_id]
        refused = [entry for entry in pending if not readable_custody(entry)]
        identity_waiting = [entry for entry in pending if entry not in refused
                            and identity_reconciliation_pending(entry, self.launcher.runtime.state_root)]
        detail = self._refusal_detail()
        due = [entry for entry in pending if entry not in refused
               and now >= self._later.get(entry['token'], (0, 0.0))[1]]
        sweep_orphans = orphans and now >= self._orphans_at
        if not due and not sweep_orphans:
            if refused:
                self._report('unavailable', detail,
                             len(pending))
            return {}
        # S19b-2c/2d: each entry is asked of the machine it was launched on (its `machine`), the orphans of the
        # machine set now. Each machine is listed, backed off and reported on its own: one that cannot be listed
        # (unreachable, or a record with no machine on a Mac, never asked of podman's default machine) holds only
        # its own entries, and every machine that listed is recovered in the same pass.
        runtime = getattr(self.launcher, 'current_runtime', lambda: self.launcher.runtime)()
        wanted = {}
        for entry in due:
            wanted.setdefault(entry.get('machine'), []).append(entry)
        if sweep_orphans and getattr(runtime, 'unavailable', None) is None:
            wanted.setdefault(runtime.machine, [])
        else:
            sweep_orphans = False
        listings, problems, tried = {}, [], False
        if refused:
            problems.append(detail)
            sweep_orphans = False  # An incomplete custody inventory cannot authorize orphan cleanup.
        for machine in wanted:
            if now < self._machine_later.get(machine, (0, 0.0))[1]:
                problems.append(self._machine_problem.get(machine, 'podman could not be asked'))
                continue
            tried = True
            try:
                each = runtime if sweep_orphans and machine == runtime.machine else self._runtime_on(machine)
                unavailable = getattr(each, 'unavailable', None)
                if unavailable is not None:
                    rows = Refusal(unavailable.reason, f'{len(wanted[machine])} run(s) recorded with no machine are '
                                   "held: on a Mac they are never asked of podman's default machine")
                else:
                    rows = each.list_project()
                    if not isinstance(rows, Refusal):
                        listed = {row['Labels'][RUN_LABEL] for row in rows if RUN_LABEL in row['Labels']}
                        if not all(type(token) is str for token in listed):
                            rows = Refusal('podman_failed', "podman's container list was not readable")
            except Exception as error:  # S19b-2e: a program error is this machine's alone, said by its type
                rows = Refusal('recovery_error', self._error_text(machine, error))
            if isinstance(rows, Refusal):
                problems.append(self._machine_failed(machine, rows.message, now))
                continue
            self._machine_later.pop(machine, None)
            self._machine_problem.pop(machine, None)
            listings[machine] = (rows, listed)
        if not tried:
            if refused:
                self._report('unavailable', '; '.join(problems), len(pending))
            return {}  # every machine is waiting for its back-off: nothing asked, nothing written
        settled = {}
        for machine, (rows, listed) in list(listings.items()):
            try:
                for entry in wanted[machine]:
                    outcome = self._recover_one(entry, entry['token'] in listed)
                    if outcome is not None:
                        settled[entry['token']] = outcome
            except Exception as error:  # S19b-2e: held and backed off; every other machine still recovers
                problems.append(self._machine_failed(machine, self._error_text(machine, error), now))
                del listings[machine]
        if sweep_orphans and runtime.machine not in listings:
            sweep_orphans = False
        if sweep_orphans:
            rows = listings[runtime.machine][0]
            try:
                live = self.journal.tokens()  # read after the listing: a run being launched is in it
                if live is not None:
                    report = runtime.stop_orphans(rows, live, grace_seconds=self.launcher.config.grace_seconds)
                    self._record_orphans(report)
                    self._orphans_at = now + ORPHAN_SWEEP_SECONDS
            except Exception as error:
                problems.append(self._machine_failed(runtime.machine, self._error_text(runtime.machine, error), now))
        identity_waiting = [entry for entry in identity_waiting if entry['token'] not in settled]
        if identity_waiting:
            problems.append(self._refusal_detail().replace('Orphan cleanup is held', 'Settlement is held')
                            + ' Reconcile using trusted run identity evidence before settlement.')
        if problems:
            self._report('unavailable', '; '.join(problems), len(pending) - len(settled))
        else:
            self._report('ok', None, len(pending) - len(settled))
        return settled

    def _refusal_detail(self):
        holds = identity_holds(self.launcher.runtime.state_root)
        if any(provider is None and name != 'busy, retry' for provider, name, _ in holds):
            return ('Orphan cleanup is held: cannot inspect login-identities; stop the project service, '
                    'restore private directory access and retry recovery; do not remove fallback .pending records.')
        if any(provider is None for provider, _, _ in holds):
            return 'Orphan cleanup is held: login identity status is busy, retry shortly.'
        if any(container is None for _, _, container in holds):
            return ('Orphan cleanup is held: login hold with unreadable record; stop the project service, '
                    'inspect the held file in login-identities and restore it from a trusted backup; '
                    're-sign-in alone does not decide an interrupted run identity')
        return ('Orphan cleanup is held; stop the project service. For unreadable custody, '
                'restore the affected journal file from a trusted backup. For uncertain identity, '
                'obtain trusted run identity evidence; run python -B -m codex_agents.container_recovery '
                'JOURNAL TOKEN admitted (admitted account used) or cocolo_login_identity_mismatch '
                'to record identity_outcome. Only then remove its matching login-identities .pending '
                'file and restart recovery. Pending mismatch is replayed automatically; re-sign-in is not reconciliation.')

    def _reconcile_identity(self, entry):
        """Replay only a trusted durable mismatch intent after cleanup; hold settlement this sweep.

        Re-sign-in never supplies a run decision. An uncertain observation remains held. Adoption
        serializes recovery against other services, and the decision is re-read after adoption.
        """
        if not readable_custody(entry) or entry.get('identity_pending') != 'mismatch':
            return
        try:
            if entry['instance'] != self.journal.instance:
                entry = self.journal.adopt(entry['token'], entry['instance'])
                self.adopted.add(entry['token'])
            else:
                entry = self.journal.entry(entry['token'])
            if readable_custody(entry) and entry.get('identity_pending') == 'mismatch':
                self.journal.identity_mismatch(entry['token'])
        except JournalError:
            pass  # A failed decision write leaves the durable pending intent for the next sweep.

    def _machine_failed(self, machine, message, now):
        """This machine's listing or recovery failed: it is backed off and its reason kept for status."""
        failures = self._machine_later.get(machine, (0, 0.0))[0] + 1
        self._machine_later[machine] = (failures, now + stop_retry_delay(failures))
        self._machine_problem[machine] = message
        return message

    @staticmethod
    def _error_text(machine, error):
        where = 'with no machine' if machine is None else f'on machine {machine}'
        return (f'recovery of the runs {where} failed with {type(error).__name__} (a program error); they are held '
                'and tried again')

    def _runtime_on(self, machine):
        runtime_on = getattr(self.launcher, 'runtime_on', None)
        return self.launcher.runtime if runtime_on is None else runtime_on(machine)

    def _recover_one(self, entry, listed):
        token = entry['token']
        if entry['instance'] != self.journal.instance:
            try:
                entry = self.journal.adopt(token, entry['instance'])
            except JournalError:
                return None  # Its instance is not provably stopped, or the entry changed: left as it is.
            self.adopted.add(token)
        if not readable_custody(entry):
            return None
        if 'helpers' in entry:
            self.journal.recover_helpers(token)
            entry = self.journal.entry(token)
        if entry['state'] != 'gone' or listed:
            started = StartedContainer(token, entry['container_name'], entry['container_id'] or '',
                                       entry['cgroup_path'] or '', machine=entry.get('machine'))
            try:
                gone = self.launcher.stop(started, RECOVERY_REASON) is True
            except Exception:
                gone = False
            if not gone:
                if self._note_pending is not None:
                    self._note_pending(entry, 'stop_failed')
                self._back_off(token)  # `stop_failed` (or not yet due): held
                return None
            entry = self.journal.entry(token) or entry
            if entry['state'] == 'settled':
                self.adopted.discard(token)
                return None
        return self._settle_gone(entry)

    def _settle_gone(self, entry):
        """The container is gone: the account settles the run (or closes its claim); then the entry."""
        token = entry['token']
        if 'helpers' in entry and not self.journal.custody_closed(token):
            return None
        self.launcher.release_runner_binding(token)
        if self._observe_after is not None:
            self._observe_after(entry)
            entry = self.journal.entry(token) or entry
        if entry['bridge_run_id'] is None:
            try:
                receipt = self._fence(entry)['receipt']
            except Exception:
                self._back_off(token)
                return None
            if receipt['state'] == 'claimed':
                # Recover the account's receipt even when identity is unresolved.
                # The same idempotent fence recovers it again after another crash.
                entry = {**entry, 'bridge_run_id': receipt['bridge_run_id']}
        if entry['bridge_run_id'] is not None and identity_reconciliation_pending(entry, self.launcher.runtime.state_root):
            if self._release_capacity is not None and entry.get('bridge_run_id') is not None:
                try:
                    self._release_capacity(entry)
                except Exception:
                    self._back_off(token)
            self._reconcile_identity(entry)
            return None
        try:
            # Ordinary skipped markers have synchronized refusal custody and may
            # settle. Unconfirmed persistence must retain this journal entry.
            self._runtime_on(entry.get('machine')).recover_login(entry['container_name'])
        except ReconcilePersistenceError:
            self._back_off(token)
            return None
        except ReconcileNoteError:
            pass  # The independent refusal record is synchronized; only its explanation failed.
        except Exception:
            self._back_off(token)
            return None
        try:
            if entry['bridge_run_id'] is None:
                outcome = 'fenced'
            else:
                outcome = self._settle(entry)['state']
            if outcome not in CONTAINER_OUTCOMES:
                raise ValueError('unexpected settlement answer')
        except Exception:
            self._back_off(token)  # The account is unreachable or refused: asked again later.
            return None
        if not self._remove_workspace(entry['workspace']):
            if self._note_pending is not None:
                self._note_pending(entry, 'workspace_not_removed')
            self._back_off(token)  # B4s r1 (MED 2): not confirmed gone; the settlement is replayed later
            return None
        try:
            self.journal.settled(token, outcome)
        except JournalError:
            if self._note_pending is not None:
                self._note_pending(entry, 'journal_not_settled')
            self._back_off(token)  # The account's answer is stored; asked again, it gives the same one.
            return None
        self.adopted.discard(token)
        self._later.pop(token, None)
        return outcome

    def _back_off(self, token):
        failures = self._later.get(token, (0, 0.0))[0] + 1
        self._later[token] = (failures, self._clock() + stop_retry_delay(failures))

    def _record_orphans(self, report):
        at = _wall_ms()
        found = [{'container': item.name or item.container_id, 'run': item.run_id, 'outcome': item.outcome,
                  'detail': item.detail[:MAX_STOP_DETAIL], 'at_ms': at} for item in report.entries]
        names = {item['container'] for item in found}
        self._orphans = ([item for item in self._orphans if item['container'] not in names] + found)[
            -MAX_REPORTED_ORPHANS:]

    def _report(self, podman, detail, waiting):
        """Status's view of the last pass (`launch_journal.container_holds`); a failed write changes nothing."""
        try:
            self.journal.write_recovery({'checked_at_ms': _wall_ms(), 'podman': podman,
                                         'detail': None if detail is None else str(detail)[:MAX_STOP_DETAIL],
                                         'waiting': max(0, waiting), 'orphans': list(self._orphans)})
        except JournalError:
            pass


def reconcile_identity(directory, token, outcome):
    """Offline owner operation: record the outcome established by trusted run identity evidence.

    This does not infer evidence from sign-in. The stopped-instance lock must be free;
    adoption and the decision are durable writes, so any interrupted operation stays held.
    Login fallback markers are retained for the owner's separate exact-file reconciliation.
    """
    from .launch_journal import LaunchJournal
    if outcome not in {'admitted', 'cocolo_login_identity_mismatch'}:
        raise ValueError('expected admitted or cocolo_login_identity_mismatch')
    journal = LaunchJournal(directory)
    try:
        entry = journal.entry(token)
        if not readable_custody(entry or {}):
            raise JournalError('restore readable custody before identity reconciliation')
        if outcome == 'admitted' and entry.get('identity_pending') == 'mismatch':
            raise JournalError('a pending mismatch cannot become admitted')
        if entry.get('identity_outcome') not in (None, outcome):
            raise JournalError('the recorded identity decision cannot be changed')
        journal.adopt(token, entry['instance'])
        if outcome == 'admitted':
            journal.identity_admitted(token)
        else:
            journal.identity_mismatch(token)
    finally:
        journal.release()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Offline reconciliation using trusted run identity evidence; stop the project service first.')
    parser.add_argument('journal')
    parser.add_argument('token')
    parser.add_argument('outcome', choices=('admitted', 'cocolo_login_identity_mismatch'))
    args = parser.parse_args()
    try:
        reconcile_identity(args.journal, args.token, args.outcome)
    except (JournalError, OSError, ValueError) as error:
        parser.exit(1, f'Identity reconciliation refused; run remains held: {error}\n')
