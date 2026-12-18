"""S26 go-live U4 (GL-CUS-3): one orphan state table for run AND runner containers; HM-1 lists the runner kind.

The table (D-U0 "orphans", verifier text wins), three outcomes for a container that carries this project's CoCoLo
labels:
- a live intent: leave it running. U4 fix round 1 (M1): for HM-1 an intent is live only when the runner that recorded
  it is verified alive (pid + start time + boot identity), its admitted deadline has not passed and no stop is pending;
  a dead, reused-pid or other-boot runner, a passed deadline or a pending stop is no live intent (stop), and evidence
  that cannot be read or checked is held and alerted (C4 passes its own plain token set);
- an incomplete or unreadable inventory (the listing or the live set), or an ambiguous identity (a kind the table does
  not know or none, a name that is not its run's container, not exactly one name, a malformed id or run label): hold
  and alert, nothing is stopped;
- a complete inventory and a positively matched container with no live intent: the common labelled stop, whatever
  the engine state (created, exited, paused, stopping, unknown are never "gone"), with custody kept until the OS
  proves it gone.
A container of another project (or with no project label) is outside the table: never touched. The runner label never
creates a cleanup exemption: every row gives the same outcome for both kinds.

Nothing here switches anything on: SETTINGS stays None outside the HM-1 fixture's injected settings, engines are fakes.
"""
from datetime import datetime, timezone
import os
import secrets
import subprocess
import sys
import time
import unittest
from unittest import mock

import tests.support  # noqa: F401  (puts the installed orchestration package on the path)
from test_framework import requirements
from tests.test_container_runtime import FakeClock, FakeHostFiles, FakePodman
from tests.test_health_containers import ContainerCheckCase, context
from tests.test_container_launch_journal import write_intent
from tests.test_container_recovery import RecoveryCase
from codex_agents import container_launch, container_runtime as cr, health_containers, launch_journal as lj
from codex_agents.account_restart import boot_identity
from codex_agents.process_tree import process_record

PROJECT = 'prj_' + 'a' * 32
OTHER = 'prj_' + 'b' * 32
ENGINE_STATES = ('created', 'configured', 'initialized', 'running', 'paused', 'stopping', 'removing', 'restarting',
                 'stopped', 'exited', 'unknown')


def row_for(identity, *, state='running', labels=None, names=None, container_id=None):
    return {'Id': container_id if container_id is not None else secrets.token_hex(32),
            'Names': [identity.name] if names is None else names,
            'Labels': dict(identity.labels if labels is None else labels), 'State': state}


class OrphanTableTests(unittest.TestCase):
    __why_not_scenario__ = 'The table is a pure classifier; the common sweep runs on an injected engine.'

    def setUp(self):
        self.host = FakeHostFiles()
        self.podman = FakePodman(self.host)
        self.clock = FakeClock()
        self.runtime = cr.ContainerRuntime(PROJECT, runner=self.podman, host_files=self.host,
                                           monotonic=self.clock.monotonic, sleep=self.clock.sleep)

    def outcome(self, row, live, *, complete=True):
        return cr.orphan_outcome(row, live, project_id=PROJECT, expected_name=self.runtime.expected_name,
                                 inventory_complete=complete)

    @requirements('GL-CUS-3')
    def test_three_outcome_orphan_table(self):
        self.assertEqual(('run', 'runner'), cr.CONTAINER_KINDS)
        self.assertEqual({'leave_running', 'hold', 'stop'},
                         {cr.ORPHAN_LEAVE_RUNNING, cr.ORPHAN_HOLD, cr.ORPHAN_STOP})
        for kind in cr.CONTAINER_KINDS:
            token = 'lnc_' + secrets.token_hex(16)
            identity = self.runtime.identity(token, kind=kind)
            self.assertEqual(kind, identity.labels[cr.KIND_LABEL])
            self.assertEqual(self.runtime.identity(token).name, identity.name)  # one name rule for both kinds
            for state in ENGINE_STATES:
                row = row_for(identity, state=state)
                with self.subTest(kind=kind, state=state):
                    # a live intent: leave it running
                    self.assertEqual(cr.ORPHAN_LEAVE_RUNNING, self.outcome(row, {token}).outcome)
                    # complete inventory, positively matched, no live intent: the common labelled stop
                    decision = self.outcome(row, {'lnc_' + 'f' * 32})
                    self.assertEqual(cr.ORPHAN_STOP, decision.outcome)
                    self.assertEqual((token, identity.name, kind), (decision.run_id, decision.name, decision.kind))
                    # an incomplete listing or an unreadable live set: hold, even with a live intent
                    self.assertEqual(cr.ORPHAN_HOLD, self.outcome(row, set(), complete=False).outcome)
                    self.assertEqual(cr.ORPHAN_HOLD, self.outcome(row, {token}, complete=False).outcome)
                    self.assertEqual(cr.ORPHAN_HOLD, self.outcome(row, None).outcome)
            # an ambiguous identity: hold and alert, never a stop (with or without a live intent)
            other = self.runtime.identity('lnc_' + secrets.token_hex(16), kind=kind)
            ambiguous = {
                'another run\'s name': row_for(identity, names=[other.name]),
                'two names': row_for(identity, names=[identity.name, identity.name + '-x']),
                'no name': row_for(identity, names=[]),
                'malformed id': row_for(identity, container_id='not-an-id'),
                'unknown kind': row_for(identity, labels={**identity.labels, cr.KIND_LABEL: 'build'}),
                'no kind': row_for(identity, labels={cr.PROJECT_LABEL: PROJECT, cr.RUN_LABEL: token}),
                'no run label': row_for(identity, labels={cr.PROJECT_LABEL: PROJECT, cr.KIND_LABEL: kind}),
                'malformed run label': row_for(identity, labels={**identity.labels, cr.RUN_LABEL: 'bad run/'}),
            }
            for label, row in ambiguous.items():
                for live in (set(), {token}):
                    with self.subTest(kind=kind, ambiguous=label, live=bool(live)):
                        decision = self.outcome(row, live)
                        self.assertEqual(cr.ORPHAN_HOLD, decision.outcome)
                        self.assertTrue(decision.detail)
            # outside the table: another project's container, or none at all, is never touched
            foreign = cr.ContainerRuntime(OTHER, runner=self.podman).identity(token, kind=kind)
            self.assertIsNone(self.outcome(row_for(foreign), set()))
            self.assertIsNone(self.outcome(row_for(identity, labels={}), set()))
            self.assertIsNone(self.outcome('not a row', set()))
        # the runner label never creates a cleanup exemption: every row gives the same outcome for both kinds
        token = 'lnc_' + secrets.token_hex(16)
        run, runner = (self.runtime.identity(token, kind=kind) for kind in cr.CONTAINER_KINDS)
        for state in ENGINE_STATES:
            for live in (set(), {token}, None):
                for complete in (True, False):
                    self.assertEqual(self.outcome(row_for(run, state=state), live, complete=complete).outcome,
                                     self.outcome(row_for(runner, state=state), live, complete=complete).outcome)
        with self.assertRaises(ValueError):
            self.runtime.identity(token, kind='build')

    @requirements('GL-CUS-3')
    def test_common_sweep_stops_runner_orphans_and_keeps_custody_until_death_proof(self):
        live = self.runtime.identity('lnc_' + 'a' * 32, kind=cr.RUNNER_KIND)
        orphan = self.runtime.identity('lnc_' + 'b' * 32, kind=cr.RUNNER_KIND)
        created = self.runtime.identity('lnc_' + 'c' * 32, kind=cr.RUNNER_KIND)
        for identity, status in ((live, 'running'), (orphan, 'running'), (created, 'created')):
            self.podman.add_container(identity.name, identity.labels, status=status)
        report = self.runtime.sweep_orphans({live.run_id})
        self.assertIsNone(report.refusal)
        self.assertEqual({orphan.run_id: 'removed', created.run_id: 'removed'},
                         {entry.run_id: entry.outcome for entry in report.entries})
        self.assertEqual(1, report.kept)
        self.assertEqual({live.name}, set(self.podman.containers))
        # a runner orphan the OS does not prove gone stays held (stop_failed), never released
        stubborn = self.runtime.identity('lnc_' + 'd' * 32, kind=cr.RUNNER_KIND)
        self.podman.add_container(stubborn.name, stubborn.labels)
        self.podman.cgroup_stays_populated = True
        # the stop is the common labelled one, and it asks for the row's own kind too
        with mock.patch.object(self.runtime, 'stop', wraps=self.runtime.stop) as stop:
            report = self.runtime.sweep_orphans({live.run_id}, gone_timeout=2)
        self.assertEqual([(stubborn.run_id, 'stop_failed')], [(e.run_id, e.outcome) for e in report.entries])
        stop.assert_called_once()
        self.assertEqual({cr.PROJECT_LABEL: PROJECT, cr.RUN_LABEL: stubborn.run_id, cr.KIND_LABEL: cr.RUNNER_KIND},
                         stop.call_args.kwargs['labels'])

    @requirements('GL-CUS-3')
    def test_ambiguous_identities_are_held_and_reported_never_stopped(self):
        token = 'lnc_' + 'e' * 32
        identity = self.runtime.identity(token, kind=cr.RUNNER_KIND)
        self.podman.add_container(identity.name, {**identity.labels, cr.KIND_LABEL: 'build'})
        self.podman.add_container('odd-runner', identity.labels | {cr.RUN_LABEL: 'lnc_' + '1' * 32})
        report = self.runtime.sweep_orphans(set())
        self.assertEqual({'skipped'}, {entry.outcome for entry in report.entries})
        self.assertEqual(2, len(report.entries))
        self.assertEqual({identity.name, 'odd-runner'}, set(self.podman.containers))
        self.assertEqual([], self.podman.commands('stop') + self.podman.commands('rm'))


class Hm1RunnerKindTests(ContainerCheckCase):
    __why_not_scenario__ = 'HM-1 runs over a real state root and journals with an injected engine.'

    def intent(self, journal):
        """A run's intent written in the journal (no container): its token."""
        launcher = container_launch.ContainerLauncher(self.runtime(), journal, self.config, clock=self.clock.monotonic)
        return write_intent(launcher)

    def runner_container(self, token, status='running'):
        identity = self.runtime().identity(token, kind=cr.RUNNER_KIND)
        self.podman.add_container(identity.name, identity.labels, status=status)
        return identity

    @requirements('GL-CUS-3')
    def test_hm1_lists_runner_kind_containers(self):
        journal = self.journal()
        live_run = self.live_run(journal)
        live_runner = self.runner_container(self.intent(journal))  # its own token, written in the journal
        orphan_runner = self.runner_container('lnc_' + secrets.token_hex(16))
        created_runner = self.runner_container('lnc_' + secrets.token_hex(16), status='created')
        orphan_run = self.orphan()
        # the machine listing names every kind; the run kind stays first
        rows = cr.list_containers(self.podman)
        self.assertEqual({live_run.name, orphan_run.name, live_runner.name, orphan_runner.name, created_runner.name},
                         {row['Names'][0] for row in rows})
        listings = self.podman.commands('ps')
        self.assertEqual([('ps', '--all', f'--filter=label={cr.KIND_LABEL}={kind}', '--format=json')
                          for kind in cr.CONTAINER_KINDS], listings[-2:])
        findings = self.check().run(context())
        removed = {item.subject for item in self.by_reason(findings).get('orphan_removed', [])}
        self.assertEqual({orphan_runner.name, created_runner.name, orphan_run.name}, removed)
        self.assertIn(live_runner.name, self.podman.containers)
        self.assertIn(live_run.name, self.podman.containers)
        self.assertFalse(self.container_ref(live_runner) & self.touched())

    @requirements('GL-CUS-3')
    def test_hm1_holds_everything_when_the_runner_listing_fails(self):
        self.journal()
        orphan_run = self.orphan()
        orphan_runner = self.runner_container('lnc_' + secrets.token_hex(16))
        original = type(self.podman).__call__

        def call(runner, args, timeout):
            if list(args[:1]) == ['ps'] and f'--filter=label={cr.KIND_LABEL}={cr.RUNNER_KIND}' in args:
                return cr.PodmanResult(125, '', 'Error: cannot connect to Podman')
            return original(runner, args, timeout)
        with mock.patch.object(type(self.podman), '__call__', call):
            self.assertIsInstance(cr.list_containers(self.podman), cr.Refusal)
            findings = self.check().run(context())
        self.assertEqual(['podman_unavailable'], [item.reason_code for item in findings])
        self.assertIn(orphan_run.name, self.podman.containers)
        self.assertIn(orphan_runner.name, self.podman.containers)
        self.assertEqual([], self.podman.commands('stop') + self.podman.commands('rm'))

    @requirements('GL-CUS-3')
    def test_hm1_keeps_runner_custody_until_death_proof_and_retries(self):
        self.journal()
        orphan_runner = self.runner_container('lnc_' + secrets.token_hex(16))
        self.podman.stop_does_nothing = True
        self.podman.rm_fails = True
        check = self.check()
        failed = self.by_reason(check.run(context()))['orphan_stop_failed']
        self.assertEqual([orphan_runner.name], [item.subject for item in failed])
        self.assertIn(orphan_runner.name, self.podman.containers)
        self.podman.stop_does_nothing = False
        self.podman.rm_fails = False
        self.assertEqual(['orphan_removed'], [item.reason_code for item in check.run(context())])
        self.assertNotIn(orphan_runner.name, self.podman.containers)



# --------------------------------------------------------------------------------------------
# U4 fix round 1 M1 (D-U0 orphans, verifier correction (a)): what proves an intent live. A live intent = the recording
# runner's identity verified alive (pid + start time + boot identity) AND an unexpired admitted deadline AND no stop
# pending. A dead, reused-pid or other-boot runner, a passed deadline or a pending stop: a positively matched orphan,
# the common labelled stop. Unreadable or uncertain identity or deadline evidence: hold and alert (never "leave
# running", never a stop).
# --------------------------------------------------------------------------------------------

NOW_MS = 1_800_000_000_000
BOOT = '0f0e0d0c-0b0a-0908-0706-050403020100'
OTHER_BOOT = 'ffffffff-ffff-ffff-ffff-ffffffffffff'


def own_runner():
    """This process as the recording runner: what a journal written here records."""
    record = process_record(os.getpid())
    return {'pid': os.getpid(), 'birth': record[2], 'boot': boot_identity()}


def dead_runner():
    """A runner that has exited and been reaped: its pid has no process now."""
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
    try:
        record = process_record(child.pid)
    finally:
        child.kill()
        child.wait()
    return {'pid': child.pid, 'birth': record[2], 'boot': boot_identity()}


class IntentVerdictTests(unittest.TestCase):
    __why_not_scenario__ = 'The verdict is a pure function of one entry and injected kernel answers.'

    RUNNER = {'pid': 4242, 'birth': '1700000000:123456', 'boot': BOOT}

    def entry(self, **changes):
        value = {'version': 2, 'kind': 'container', 'state': 'started', 'deadline_at_ms': NOW_MS + 60_000, 'runner': dict(self.RUNNER)}
        value.update(changes)
        return {key: item for key, item in value.items() if item is not ...}

    def verdict(self, entry, *, record=None, gone=False, boot=BOOT):
        return lj.intent_verdict(entry, now_ms=NOW_MS, boot=boot, record=lambda pid: record,
                                 gone=lambda pid: gone)

    @requirements('GL-CUS-3')
    def test_a_live_intent_needs_a_verified_runner_an_unexpired_deadline_and_no_stop_pending(self):
        self.assertEqual(('live', 'ended', 'uncertain'), (cr.INTENT_LIVE, cr.INTENT_ENDED, cr.INTENT_UNCERTAIN))
        alive = (1, 1, self.RUNNER['birth'], False)  # parent, group, birth, exited
        rows = {
            'valid live entry': (self.entry(), dict(record=alive), cr.INTENT_LIVE),
            'admitted intent, not yet started': (self.entry(state='intent'), dict(record=alive), cr.INTENT_LIVE),
            # positively ended: a matched container with no live intent
            'dead runner pid': (self.entry(), dict(record=None, gone=True), cr.INTENT_ENDED),
            'reused pid, another start time': (self.entry(), dict(record=(1, 1, '1700000999:1', False)),
                                               cr.INTENT_ENDED),
            'runner exited, not reaped': (self.entry(), dict(record=(1, 1, self.RUNNER['birth'], True)),
                                          cr.INTENT_ENDED),
            'other boot': (self.entry(runner={**self.RUNNER, 'boot': OTHER_BOOT}), dict(record=alive),
                           cr.INTENT_ENDED),
            'deadline passed': (self.entry(deadline_at_ms=NOW_MS), dict(record=alive), cr.INTENT_ENDED),
            # uncertain: hold and alert
            'unreadable entry': (None, dict(record=alive), cr.INTENT_UNCERTAIN),
            'not a container entry': ({'version': 1, 'state': 'watched'}, dict(record=alive), cr.INTENT_UNCERTAIN),
            'runner not recorded': (self.entry(runner=...), dict(record=alive), cr.INTENT_UNCERTAIN),
            'runner pid cannot be checked': (self.entry(), dict(record=None, gone=False), cr.INTENT_UNCERTAIN),
            "this boot's identity unreadable": (self.entry(), dict(record=alive, boot=None), cr.INTENT_UNCERTAIN),
            'admission (deadline) not recorded': (self.entry(state='intent', deadline_at_ms=None),
                                                  dict(record=alive), cr.INTENT_UNCERTAIN),
        }
        for state in ('stopping', 'stop_failed', 'gone', 'settled'):
            rows[f'stop pending ({state})'] = (self.entry(state=state), dict(record=alive), cr.INTENT_ENDED)
        for label, (entry, options, expected) in rows.items():
            with self.subTest(label):
                verdict, reason = self.verdict(entry, **options)
                self.assertEqual(expected, verdict)
                self.assertTrue(reason)
        # a passed deadline or a pending stop is decisive whatever the runner evidence says
        for runner_evidence in (dict(record=None, gone=False), dict(record=alive, boot=None)):
            self.assertEqual(cr.INTENT_ENDED, self.verdict(self.entry(deadline_at_ms=NOW_MS - 1),
                                                           **runner_evidence)[0])
            self.assertEqual(cr.INTENT_ENDED, self.verdict(self.entry(state='stopping'), **runner_evidence)[0])


class GradedOrphanTableTests(unittest.TestCase):
    """The orphan table with a graded live set (HM-1's): {run id: (verdict, reason)}."""

    __why_not_scenario__ = OrphanTableTests.__why_not_scenario__
    setUp = OrphanTableTests.setUp
    outcome = OrphanTableTests.outcome

    @requirements('GL-CUS-3')
    def test_graded_intents_map_to_the_three_outcomes_for_both_kinds(self):
        token = 'lnc_' + secrets.token_hex(16)
        for kind in cr.CONTAINER_KINDS:
            row = row_for(self.runtime.identity(token, kind=kind))
            for verdict, expected in ((cr.INTENT_LIVE, cr.ORPHAN_LEAVE_RUNNING), (cr.INTENT_ENDED, cr.ORPHAN_STOP),
                                      (cr.INTENT_UNCERTAIN, cr.ORPHAN_HOLD), ('nonsense', cr.ORPHAN_HOLD)):
                with self.subTest(kind=kind, verdict=verdict):
                    decision = self.outcome(row, {token: (verdict, 'its runner is gone')})
                    self.assertEqual(expected, decision.outcome)
                    if verdict != cr.INTENT_LIVE:
                        self.assertIn('its runner is gone', decision.detail)
            # no entry at all: a positively matched orphan
            self.assertEqual(cr.ORPHAN_STOP, self.outcome(row, {}).outcome)
            # identity and inventory still come first: an uncertain hold never turns into a stop or a keep
            self.assertEqual(cr.ORPHAN_HOLD, self.outcome(row, {token: (cr.INTENT_LIVE, 'x')}, complete=False).outcome)

    @requirements('GL-CUS-3')
    def test_an_uncertain_intent_is_held_with_its_own_outcome(self):
        held = self.runtime.identity('lnc_' + 'a' * 32, kind=cr.RUNNER_KIND)
        ended = self.runtime.identity('lnc_' + 'b' * 32)
        for identity in (held, ended):
            self.podman.add_container(identity.name, identity.labels)
        report = self.runtime.sweep_orphans({held.run_id: (cr.INTENT_UNCERTAIN, 'its entry could not be read'),
                                             ended.run_id: (cr.INTENT_ENDED, 'its runner is gone')})
        self.assertEqual({held.run_id: 'held', ended.run_id: 'removed'},
                         {entry.run_id: entry.outcome for entry in report.entries})
        self.assertEqual({held.name}, set(self.podman.containers))


class Hm1LiveIntentTests(ContainerCheckCase):
    __why_not_scenario__ = 'HM-1 runs over a real state root and journals with an injected engine.'

    def admitted(self, journal, *, kind=cr.RUN_KIND, deadline_s=600, **changes):
        """A run the launcher admitted (its deadline recorded) and its container; `changes` rewrite its entry."""
        launcher = container_launch.ContainerLauncher(self.runtime(), journal, self.config, clock=self.clock.monotonic)
        token = write_intent(launcher)
        journal.admitted(token, 'brg_' + secrets.token_hex(16), int(time.time() * 1000)
                         + deadline_s * 1000)
        if changes:
            journal._write(token, {key: item for key, item in {**journal.entry(token), **changes}.items()
                                   if item is not ...})
        identity = self.runtime().identity(token, kind=kind)
        self.podman.add_container(identity.name, identity.labels)
        return identity

    def assert_stopped(self, findings, *identities):
        removed = {item.subject for item in self.by_reason(findings).get('orphan_removed', [])}
        self.assertEqual({identity.name for identity in identities}, removed)
        for identity in identities:
            self.assertNotIn(identity.name, self.podman.containers)

    def assert_held(self, findings, *identities):
        held = self.by_reason(findings).get('live_intent_unverified', [])
        self.assertEqual({identity.name for identity in identities}, {item.subject for item in held})
        self.assertTrue(all(item.outcome == 'reported' and item.project_id == PROJECT for item in held))
        for identity in identities:
            self.assertIn(identity.name, self.podman.containers)
            self.assertFalse(self.container_ref(identity) & self.touched(), self.podman.calls)

    @requirements('GL-CUS-3')
    def test_hm1_classifies_live_ended_and_uncertain_intents_with_injected_boot_evidence(self):
        """Exercise the real journal and sweep with deterministic boot evidence; the separate native tests above
        and below still require the OS boot identity. Process birth, death and reuse checks remain real here."""
        with mock.patch.object(lj, 'boot_identity', return_value=BOOT), \
                mock.patch(__name__ + '.boot_identity', return_value=BOOT):
            journal = self.journal()
            live = [self.admitted(journal, kind=kind) for kind in cr.CONTAINER_KINDS]
            ended = []
            held = []
            for kind in cr.CONTAINER_KINDS:
                ended.extend((self.admitted(journal, kind=kind, runner=dead_runner()),
                              self.admitted(journal, kind=kind, runner={**own_runner(), 'birth': '1:0'}),
                              self.admitted(journal, kind=kind, runner={**own_runner(), 'boot': OTHER_BOOT}),
                              self.admitted(journal, kind=kind, deadline_s=-1)))
                stopping = self.admitted(journal, kind=kind)
                journal.stopping(stopping.run_id, 'run_ended')
                ended.append(stopping)
                held.append(self.admitted(journal, kind=kind, runner=...))
                unreadable = self.admitted(journal, kind=kind)
                (self.launches(PROJECT) / (unreadable.run_id + '.json')).write_bytes(b'{not json')
                held.append(unreadable)
                held.append(self.admitted(journal, kind=kind, state='intent', bridge_run_id=None,
                                          deadline_at_ms=None))
            with mock.patch.object(health_containers, 'MAX_STOPS_PER_PASS', len(ended)):
                findings = self.check().run(context())
            with self.subTest('ended intents use the common stop'):
                self.assert_stopped(findings, *ended)
            with self.subTest('uncertain intents are held and alerted'):
                self.assert_held(findings, *held)
            with self.subTest('only ended and uncertain intents produce findings'):
                self.assertEqual(len(ended) + len(held), len(findings))
            for identity in live:
                self.assertIn(identity.name, self.podman.containers)
                self.assertFalse(self.container_ref(identity) & self.touched(), self.podman.calls)

    @requirements('GL-CUS-3')
    def test_hm1_holds_ambiguous_container_identity_even_with_a_verified_live_intent(self):
        """A live journal verdict cannot bypass the orphan table's container-identity checks."""
        with mock.patch.object(lj, 'boot_identity', return_value=BOOT):
            journal = self.journal()
            ambiguous = self.admitted(journal, kind=cr.RUNNER_KIND)
            self.podman.containers[ambiguous.name].name = 'ambiguous-container-name'
            findings = self.check().run(context())
            self.assertEqual([('container_not_a_run', 'reported')],
                             [(item.reason_code, item.outcome) for item in findings])
            self.assertIn(ambiguous.name, self.podman.containers)
            self.assertFalse(self.container_ref(ambiguous) & self.touched(), self.podman.calls)

    @requirements('GL-CUS-3')
    def test_new_intents_record_the_runner_that_wrote_them(self):
        journal = self.journal()
        identity = self.admitted(journal)
        self.assertEqual(own_runner(), journal.entry(identity.run_id)['runner'])
        self.assertIsNotNone(own_runner()['boot'])
        # an adopted entry names its adopter from then on
        journal._write(identity.run_id, {**journal.entry(identity.run_id),
                                         'runner': {**own_runner(), 'boot': OTHER_BOOT}})
        journal.release()
        adopter = self.journal()
        self.assertEqual(own_runner(), adopter.adopt(identity.run_id, journal.instance)['runner'])

    @requirements('GL-CUS-3')
    def test_two_recovering_instances_never_both_adopt_one_entry(self):
        # U11 acceptance (D1227): adopt holds the stopped instance's lock across its read-check-write, so a second
        # recovering instance that tries to adopt the same entry while the first writes is refused, and afterwards
        # the entry is the first adopter's.
        journal = self.journal()
        identity = self.admitted(journal)
        journal.release()
        first, second = self.journal(), self.journal()
        competing = []
        write = first._write

        def write_after_a_competitor(token, value):
            try:
                second.adopt(token, journal.instance)
                competing.append('adopted')
            except lj.JournalError:
                competing.append('refused')
            return write(token, value)

        with mock.patch.object(first, '_write', side_effect=write_after_a_competitor):
            first.adopt(identity.run_id, journal.instance)
        self.assertEqual(['refused'], competing)
        self.assertEqual(first.instance, first.entry(identity.run_id)['instance'])
        with self.assertRaises(lj.JournalError):
            second.adopt(identity.run_id, journal.instance)

    @requirements('GL-CUS-3')
    def test_hm1_leaves_a_valid_live_intent_running(self):
        journal = self.journal()
        run = self.admitted(journal)
        runner = self.admitted(journal, kind=cr.RUNNER_KIND)
        findings = self.check().run(context())
        self.assertEqual([], list(findings))
        for identity in (run, runner):
            self.assertIn(identity.name, self.podman.containers)
            self.assertFalse(self.container_ref(identity) & self.touched(), self.podman.calls)

    @requirements('GL-CUS-3')
    def test_hm1_stops_the_container_of_a_dead_runner(self):
        journal = self.journal()
        run = self.admitted(journal, runner=dead_runner())
        runner = self.admitted(journal, kind=cr.RUNNER_KIND, runner=dead_runner())
        self.assert_stopped(self.check().run(context()), run, runner)

    @requirements('GL-CUS-3')
    def test_hm1_stops_when_the_runner_pid_now_belongs_to_another_process(self):
        journal = self.journal()
        run = self.admitted(journal, runner={**own_runner(), 'birth': '1:0'})
        self.assert_stopped(self.check().run(context()), run)

    @requirements('GL-CUS-3')
    def test_hm1_stops_a_container_recorded_in_another_boot(self):
        journal = self.journal()
        run = self.admitted(journal, runner={**own_runner(), 'boot': OTHER_BOOT})
        self.assert_stopped(self.check().run(context()), run)

    @requirements('GL-CUS-3')
    def test_hm1_stops_a_container_whose_deadline_has_passed_or_whose_stop_is_pending(self):
        journal = self.journal()
        expired = self.admitted(journal, deadline_s=-1)
        stopping = self.admitted(journal)
        journal.stopping(stopping.run_id, 'run_ended')
        self.assert_stopped(self.check().run(context()), expired, stopping)

    @requirements('GL-CUS-3')
    def test_hm1_holds_and_alerts_on_an_unreadable_entry_or_an_uncertain_runner(self):
        journal = self.journal()
        unreadable = self.orphan()
        path = self.launches(PROJECT) / (unreadable.run_id + '.json')
        path.write_bytes(b'{not json')
        os.chmod(path, 0o600)
        unnamed = self.admitted(journal, runner=...)  # an entry that names no runner (written before U4 fix 1)
        launcher = container_launch.ContainerLauncher(self.runtime(), journal, self.config, clock=self.clock.monotonic)
        token = write_intent(launcher)  # its admission never recorded, yet a container carries its token
        unadmitted = self.runtime().identity(token)
        self.podman.add_container(unadmitted.name, unadmitted.labels)
        findings = self.check().run(context())
        self.assert_held(findings, unreadable, unnamed, unadmitted)
        self.assertNotIn('orphan_removed', self.by_reason(findings))
        # this boot's identity unreadable: every runner check is uncertain, so the valid one is held too
        valid = self.admitted(journal)
        with mock.patch.object(lj, 'boot_identity', return_value=None):
            self.assert_held(self.check().run(context()), unreadable, unnamed, unadmitted, valid)

    @requirements('GL-CUS-3')
    def test_hm1_behaviour_red_on_base_a_runner_orphan_labelled_by_hand_is_stopped(self):
        """L1: built only from labels (no U4 API), so it runs on the base code too: there HM-1 listed only
        cocolo.kind=run, never saw this runner-kind orphan and left it running."""
        self.journal()
        identity = self.runtime().identity('lnc_' + secrets.token_hex(16))
        labels = {**identity.labels, cr.KIND_LABEL: 'runner'}
        self.podman.add_container(identity.name, labels)
        findings = self.check().run(context())
        self.assertEqual([identity.name], [item.subject for item in self.by_reason(findings).get('orphan_removed', [])])
        self.assertNotIn(identity.name, self.podman.containers)


class IndependentDeadlineCleanupTests(ContainerCheckCase):
    __why_not_scenario__ = 'Real HM-1, journal and common stop over a fake engine with unavailable watchdog.'

    @requirements('GL-CUS-3', 'GL-CUS-4')
    def test_live_instances_keep_running_and_exited_containers_until_stop_pending(self):
        # Synthetic boot evidence isolates B1 from native boot-query permissions.
        with mock.patch.object(lj, 'boot_identity', return_value=BOOT):
            first, second = self.journal(), self.journal()
            kept = []
            owners = []
            for journal in (first, second):
                for kind in cr.CONTAINER_KINDS:
                    running = Hm1LiveIntentTests.admitted(self, journal, kind=kind)
                    exited = Hm1LiveIntentTests.admitted(self, journal, kind=kind)
                    self.podman.containers[exited.name].status = 'exited'
                    kept.extend((running, exited))
                    owners.extend(((journal, running), (journal, exited)))
            check = self.check(settings=lambda: None)
            findings = check.run(context())
            self.assertEqual({identity.name for identity in kept}, set(self.podman.containers))
            self.assertEqual(set(), self.touched())
            self.assertEqual([], list(findings))
            # Leaving an exited container alone is not death proof or permanent exemption.
            for journal, identity in owners:
                journal.stopping(identity.run_id, 'run_ended')
            self.assertEqual(['orphan_removed'] * 4 + ['orphans_waiting'],
                             [f.reason_code for f in check.run(context())])
            self.assertEqual(4, len(self.podman.containers))
            self.assertEqual(['orphan_removed'] * 4,
                             [f.reason_code for f in check.run(context())])
            self.assertEqual({}, self.podman.containers)

    @requirements('GL-CUS-3', 'GL-CUS-4')
    def test_container_exiting_after_listing_is_left_to_its_live_owner(self):
        with mock.patch.object(lj, 'boot_identity', return_value=BOOT):
            journal = self.journal()
            kept = [Hm1LiveIntentTests.admitted(self, journal, kind=kind) for kind in cr.CONTAINER_KINDS]
            inspect = self.podman.inspect_json
            def exit_before_inspection(container):
                container.status = 'exited'
                return inspect(container)
            with mock.patch.object(self.podman, 'inspect_json', side_effect=exit_before_inspection):
                findings = self.check(settings=lambda: None).run(context())
            self.assertEqual({identity.name for identity in kept}, set(self.podman.containers))
            self.assertEqual(set(), self.touched())
            self.assertEqual([], list(findings))

    @requirements('GL-CUS-4')
    def test_lost_runner_without_watchdog_is_cleaned_up_after_recovery(self):
        with mock.patch.object(lj, 'boot_identity', return_value=BOOT):
            journal = self.journal()
            identity = Hm1LiveIntentTests.admitted(self, journal, kind=cr.RUNNER_KIND)
            workload = self.podman.containers[identity.name]
            self.host.files.pop(f'/proc/{workload.conmon_pid}/cmdline')
            check = self.check(settings=lambda: None)
            # An enforcement failure must trigger cleanup even before host death is detected.
            self.podman.unreachable = True
            self.assertEqual(['podman_unavailable'], [f.reason_code for f in check.run(context())])
            self.assertIn(identity.name, self.podman.containers)
            self.podman.unreachable = False
            self.podman.stop_does_nothing = self.podman.rm_fails = True
            findings = check.run(context())
            self.assertEqual(['orphan_stop_failed'], [f.reason_code for f in findings])
            self.assertIn(identity.name, self.podman.containers)
            # Host runner then dies. No watchdog is started; HM-1 alone must end the workload.
            journal._write(identity.run_id, {**journal.entry(identity.run_id),
                                            'runner': {**own_runner(), 'boot': OTHER_BOOT}})
            self.podman.stop_does_nothing = self.podman.rm_fails = False
            self.assertEqual(['orphan_removed'], [f.reason_code for f in check.run(context())])
            self.assertNotIn(identity.name, self.podman.containers)
            self.assertEqual('exited', workload.status)
            self.assertNotIn('/sys/fs/cgroup' + workload.cgroup_path + '/cgroup.events', self.host.files)
            stops = list(self.podman.commands('stop'))
            self.assertEqual([], list(check.run(context())))
            self.assertEqual(stops, self.podman.commands('stop'))


    @requirements('GL-CUS-3', 'GL-CUS-4')
    def test_live_owners_keep_every_transitional_state_including_create_before_start(self):
        with mock.patch.object(lj, 'boot_identity', return_value=BOOT):
            journals = (self.journal(), self.journal())
            kept = []
            for journal in journals:
                for kind in cr.CONTAINER_KINDS:
                    for state in ENGINE_STATES:
                        if state == 'running':
                            continue
                        identity = Hm1LiveIntentTests.admitted(self, journal, kind=kind)
                        del self.podman.containers[identity.name]
                        self.podman.add_container(identity.name, identity.labels, status=state)
                        kept.append(identity)
            findings = self.check(settings=lambda: None).run(context())
            self.assertEqual({i.name for i in kept}, set(self.podman.containers))
            self.assertEqual(set(), self.touched())
            self.assertEqual([], list(findings))

    @requirements('GL-CUS-3', 'GL-CUS-4')
    def test_unreadable_monitor_or_malformed_start_evidence_holds_then_recovers(self):
        with mock.patch.object(lj, 'boot_identity', return_value=BOOT):
            journal = self.journal()
            kept = [Hm1LiveIntentTests.admitted(self, journal, kind=k) for k in cr.CONTAINER_KINDS]
            read = self.host.read
            def transient(paths):
                if any(path.endswith('/cmdline') for path in paths):
                    raise cr.HostUnreadable('transient /proc failure')
                return read(paths)
            for damage in ('proc', 'timestamp'):
                inspect = self.podman.inspect_json
                def malformed(container):
                    value = inspect(container)
                    value['State']['StartedAt'] = 'unparseable'
                    return value
                patch = mock.patch.object(self.host, 'read', side_effect=transient) if damage == 'proc' else \
                    mock.patch.object(self.podman, 'inspect_json', side_effect=malformed)
                with self.subTest(damage=damage), patch:
                    findings = self.check(settings=lambda: None).run(context())
                    self.assertEqual(['live_intent_unverified'] * 2, [f.reason_code for f in findings])
                    self.assertEqual({i.name for i in kept}, set(self.podman.containers))
                    self.assertEqual(set(), self.touched())
            self.assertEqual([], self.check(settings=lambda: None).run(context()))

    @requirements('GL-CUS-4')
    def test_hm1_uses_expired_engine_timeout_before_the_journal_deadline(self):
        with mock.patch.object(lj, 'boot_identity', return_value=BOOT):
            journal = self.journal()
            for kind in cr.CONTAINER_KINDS:
                identity = Hm1LiveIntentTests.admitted(self, journal, kind=kind)
                self.podman.containers[identity.name].started_at = datetime.fromtimestamp(
                    time.time() - 120, timezone.utc).isoformat()
            findings = self.check(settings=lambda: None).run(context())
            self.assertEqual(['orphan_removed'] * 2, [f.reason_code for f in findings])
            self.assertEqual({}, self.podman.containers)


    @requirements('GL-CUS-3', 'GL-CUS-4')
    def test_malformed_monitor_state_and_unverifiable_clock_hold_without_stop(self):
        with mock.patch.object(lj, 'boot_identity', return_value=BOOT):
            journal = self.journal()
            identity = Hm1LiveIntentTests.admitted(self, journal)
            container = self.podman.containers[identity.name]
            status_path = f'/proc/{container.conmon_pid}/status'
            original = self.host.files[status_path]
            for state in ('?', ''):
                with self.subTest(state=state):
                    self.host.files[status_path] = f'Name:\tconmon\nState:\t{state}\n'
                    findings = self.check(settings=lambda: None).run(context())
                    self.assertEqual(['live_intent_unverified'], [f.reason_code for f in findings])
                    self.assertEqual(set(), self.touched())
            self.host.files[status_path] = original
            for skew in (30, -30):
                with self.subTest(skew=skew), mock.patch.object(
                        self.host, 'time_ms', side_effect=lambda: (time.time() + skew) * 1000):
                    findings = self.check(settings=lambda: None).run(context())
                    self.assertEqual(['live_intent_unverified'], [f.reason_code for f in findings])
                    self.assertEqual(set(), self.touched())
            self.assertEqual({identity.name}, set(self.podman.containers))


class CleanupCrashTests(RecoveryCase):
    __why_not_scenario__ = 'Real launcher, journal and restarted recovery with fake engine and account replies.'

    def crash_and_recover(self, boundary):
        class Crash(BaseException):
            pass
        token = self.started()
        name = self.name(token)
        container = self.podman.containers[name]
        group = container.cgroup_path
        # A still-live instance, a foreign project and an unowned object are controls.
        live_journal = lj.LaunchJournal(self.directory)
        self.addCleanup(live_journal.release)
        live_launcher = self.launcher(live_journal)
        live_token = write_intent(live_launcher)
        live_journal.admitted(live_token, 'brg_' + '8' * 32, int(time.time() * 1000) + 600_000)
        live_id = self.runtime().identity(live_token)
        live = self.podman.add_container(live_id.name, live_id.labels)
        foreign = self.podman.add_container('foreign-control', {cr.PROJECT_LABEL: OTHER})
        unowned = self.podman.add_container('unowned-control', {})
        command = cr.ContainerRuntime._podman
        def interrupted(runtime, args, *values, **options):
            result = command(runtime, args, *values, **options)
            if args[0] == boundary:
                raise Crash()
            return result
        patch = mock.patch.object(cr.ContainerRuntime, '_gone_state', side_effect=Crash()) \
            if boundary == 'proof' else mock.patch.object(cr.ContainerRuntime, '_podman', interrupted)
        with patch, self.assertRaises(Crash):
            self.earlier.stop(self.started_container(token), 'service_lost')
        self.assertEqual('stopping', self.entry(token)['state'])
        self.assertIsNone(self.entry(token)['outcome'])
        stops = list(self.podman.commands('stop'))
        self.assertEqual(1, len(stops))
        self.crash_earlier()
        self.later()
        self.sweep()
        self.assertNotIn(name, self.podman.containers)
        self.assertEqual('settled', self.entry(token)['state'])
        self.assertEqual([token], self.settled_tokens())
        self.assertNotIn('/sys/fs/cgroup' + group + '/cgroup.events', self.host.files)
        self.assertEqual(stops, self.podman.commands('stop'))
        self.sweep()
        self.assertEqual([token], self.settled_tokens())
        self.assertEqual(stops, self.podman.commands('stop'))
        self.assertEqual({live.name, foreign.name, unowned.name}, set(self.podman.containers))
        touched = {call[-1] for call in self.podman.calls if call[0] in ('stop', 'rm', 'kill')}
        self.assertFalse(touched & {c.name for c in (live, foreign, unowned)})
        self.assertFalse(touched & {c.id for c in (live, foreign, unowned)})

    @requirements('GL-CUS-4')
    def test_restart_after_stop_finishes_cleanup_without_repeat_stop(self):
        self.crash_and_recover('stop')

    @requirements('GL-CUS-4')
    def test_restart_after_removal_finishes_cleanup_without_repeat_stop(self):
        self.crash_and_recover('rm')

    @requirements('GL-CUS-4')
    def test_restart_before_death_proof_finishes_cleanup_without_repeat_stop(self):
        self.crash_and_recover('proof')


if __name__ == '__main__':
    unittest.main()
