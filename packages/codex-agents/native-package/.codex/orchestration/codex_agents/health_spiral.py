"""HM-SPIRAL S1–S3, S5, S7–S8; S4 is automatic rollover (SW-4). Decision 641 (round 2).

One deterministic check per project plus S34's drift check, installed together. The signals read CoCoLo's own
durable records, not only what the watched primary publishes (HIGH-3):
- S7/S8 children: the account ledger's run bindings and orchestrations, through the ledger owner (bounded,
  read-only, the pass's own deadline); S7 primary: the runner's records (its live launch and the time of the
  primary's last recorded step).
- S3: the release branch's history in git (hardened, read-only) when the project names its release branch.
- S1: the review rounds the CoCoLo review command recorded, per declared step.
- S5: plan usage per provider (HIGH-1); unknown never reads as 0% (HIGH-2).
The primary's own snapshot (project.json) is a further input. Limits are the user's, in the shared
user-settings.json (HIGH-4), reloaded at each pass and shown in status. Findings contain validated identifiers
and counts, never review text or result content.
"""
from collections import defaultdict
from dataclasses import fields, replace
import os
import re
from pathlib import Path
import time

from . import health_spiral_drift as drift
from . import spiral_records as records
from . import user_settings
from .health_monitor import SUBJECT, Check, Finding, PROJECT_ID

SETTINGS_NOTE = 'in user-settings.json'
MAX_LEDGER_ROWS = 16
MAX_DETAIL_FINDINGS = 10  # details per pass; the monitor keeps 16 per check, the rest is a rotating window
MAX_KEPT_FINDINGS = 64  # findings of earlier ledger pages kept (and rechecked by id) while they still qualify
SQL_PROGRESS_OPS = 1000
SPIRAL_KEYS = ('no_merge_warning_ms', 'run_stall_ms', 'review_round_limit', 'usage_warning_percent',
               'usage_stop_percent', 'usage_check_max_age_ms', 'scope_growth_percent', 'drift_window_ms',
               'drift_share_percent', 'drift_min_total_ms')


def _minutes(ms):
    return ms // 60_000


def _subject(value, fallback):
    return value if type(value) is str and SUBJECT.fullmatch(value) else fallback


ORCHESTRATION_ID = re.compile(r'orc:[0-9a-f]{64}')
SAFE_BAD_ID = re.compile(r'orc:[A-Za-z0-9]{1,64}')  # letters and digits only: never an orc_ handle


def _short(value):
    return value if len(value) <= 24 else value[:24] + '...'


class SpiralCheck(Check):
    def __init__(self, records_dir, project_id, *, settings=None, ledger=None, merges=None, project_state=None):
        if type(project_id) is not str or not PROJECT_ID.fullmatch(project_id):
            raise ValueError('spiral project id')
        self.dir, self.project_id = Path(records_dir), project_id
        self.root = self.dir.parent.parent  # <project>/.orch/records
        self.name = 'spiral_' + project_id[4:]
        self.settings = settings or user_settings.UserSettings
        self.ledger = ledger
        self.project_state = project_state  # HG-6: project_id -> set of the project's open orchestration ids, or None
        self.merges = merges or records.git_merge_ms

    def finding(self, subject, reason, text):
        return Finding(self.name, 'project', subject, 'reported', reason, text[:240], self.project_id)

    def limits(self):
        return records.limits(self.settings())

    def run(self, context):
        limits = self.limits()
        now = context.now_ms
        fd = None
        try:
            fd = drift.open_records_dir(self.dir)
            if fd is None:  # no runner records yet: empty local evidence; the ledger is still checked (S35-R2-H3)
                project, launches, usage, reviews, primary = None, [], {}, [], None
            else:
                project = records.read_project(self.dir, dir_fd=fd)
                launches = records.read_launches(self.dir, dir_fd=fd)
                usage = records.read_usage(self.dir, dir_fd=fd)
                reviews = records.read_reviews(self.dir, dir_fd=fd)
                primary = records.read_runner_state(self.dir, dir_fd=fd)
        except (OSError, ValueError, drift.InputInvalid):
            # Invalid local evidence is reported, and the independent ledger evidence is still checked.
            found = [self.finding('records', 'spiral_input_invalid',
                                  'The spiral evidence could not be read safely; check the project records.')]
            if not context.expired():
                found.extend(self._ledger_runs(context, limits))
            return found
        finally:
            if fd is not None:
                os.close(fd)
        if project is None:
            project = dict(steps=[], reviews=[], runs=[], last_merge_ms=None, usage=None)
        found = self._reviews(project['reviews'], limits)
        last_merge, merge_found = self._last_merge(project, context)
        found.extend(merge_found)
        found.extend(self._review_rounds(reviews, project['steps'], last_merge, limits))
        # MED-2: an open interval whose runner process is gone is a crash leftover, not a running agent.
        live = [row for row in launches if row['ended_ms'] is None and row['started_ms'] <= now
                and records.runner_alive(row['runner_pid'])]
        if live:
            since = max(last_merge or 0, min(row['started_ms'] for row in live))
            age = now - since
            if age >= limits['no_merge_ms']:
                found.append(self.finding('release', 'no_merge',
                             f'Agents have run for {_minutes(age)} min with nothing merged into the release branch '
                             f'(alarm at {_minutes(limits["no_merge_ms"])} min: no_merge_warning_ms {SETTINGS_NOTE}).'))
            if primary is not None:
                last = max(primary[0], max(row['started_ms'] for row in live))
                age = now - last
                if age >= limits['stall_ms']:
                    found.append(self.finding('primary', 'run_stalled',
                                 f'The primary (step {primary[1] or "without a step ID"}) has recorded nothing for '
                                 f'{_minutes(age)} min (alarm at {_minutes(limits["stall_ms"])} min: run_stall_ms '
                                 f'{SETTINGS_NOTE}).'))
        found.extend(self._usage(usage, limits, now))
        recent = [row for row in launches if row['started_ms'] <= now
                  and (row in live or now - row['started_ms'] <= limits['usage_max_age_ms'])]
        unchecked = sum(not row['usage_checked'] for row in recent)
        if unchecked:
            found.append(self.finding('launches', 'launch_usage_unchecked',
                         f'{unchecked} launch(es) started with no plan usage check.'))
        for row in project['runs']:
            if context.expired():
                break
            if row['closed']:
                continue
            age = now - row['last_step_ms']
            if age >= limits['stall_ms']:
                queue = f'; queue {row["waiting_queue"]} waits' if row['waiting_queue'] else ''
                found.append(self.finding(row['id'], 'run_stalled',
                             f'Run {row["id"]}: {row["last_step"]}, {_minutes(age)} min old (alarm at '
                             f'{_minutes(limits["stall_ms"])} min: run_stall_ms {SETTINGS_NOTE}){queue}.'))
            if row['worker_result'] and row['verifier_result']:
                refusal = row['refusal'] or 'no_close_record'
                found.append(self.finding(row['id'], 'run_unclosed',
                             f'Run {row["id"]} has worker and verifier results but is unclosed ({refusal}); offer to close it.'))
        if not context.expired():
            found.extend(self._ledger_runs(context, limits))
        return found

    def _last_merge(self, project, context):
        """The release branch's last merge from git when the project names the branch; the published time only
        when it does not. A named branch git cannot read is said, and the alarm then counts from the launch."""
        branch = project.get('release_branch')
        if branch is None:
            return project['last_merge_ms'], []
        try:
            got = self.merges(self.root, branch, context.deadline)
        except Exception:
            got = None
        if got is None:
            return None, [self.finding('release', 'merge_history_unreadable',
                                       f'The release branch {branch} could not be read from git; merges are not known.')]
        return got, []

    def _usage(self, usage, limits, now):
        found = []
        for provider, entry in sorted(usage.items()):
            state = records.usage_state(entry, limits, now)
            if state == 'stop':
                found.append(self.finding(provider, 'usage_limit',
                             f'{provider} plan usage is {entry["used_pct"]:g}%: USAGE LIMIT stops new {provider} launches '
                             f'(at {limits["usage_stop_pct"]}%: usage_stop_percent {SETTINGS_NOTE}); '
                             'other providers continue.'))
            elif (state == 'known' and entry['used_pct'] >= limits['usage_warn_pct']
                  and not entry['handoff_planned']):
                found.append(self.finding(provider, 'usage_warning',
                             f'{provider} plan usage is {entry["used_pct"]:g}% with no automatic hand-off planned '
                             f'(warning at {limits["usage_warn_pct"]}%: usage_warning_percent {SETTINGS_NOTE}).'))
        return found

    def _reviews(self, reviews, limits):
        branches = defaultdict(list)
        merged_rounds = {}
        for row in reviews:
            if row['merged']:
                branches.pop(row['branch'], None)
                merged_rounds[row['branch']] = row['round']
            else:
                branches[row['branch']].append(row)
        found = []
        for branch, rows in branches.items():
            current = rows[-1]
            prior = rows[-2] if len(rows) > 1 else None
            if (current['round'] - merged_rounds.get(branch, 0) >= limits['review_rounds']
                    or prior and current['severity'] > 0 and current['severity'] >= prior['severity']):
                found.append(self.finding(branch, 'review_spiral',
                             f'Branch {branch}, review round {current["round"]}: accept and merge, or continue? '
                             f'(alarm at round {limits["review_rounds"]}: review_round_limit {SETTINGS_NOTE})'))
            if prior and current['fix_round'] and any(current[k] > prior[k] * limits['scope_growth_ratio']
                                                      for k in ('requirements', 'diff_lines')):
                found.append(self.finding(branch, 'scope_growth',
                             f'Branch {branch}: requirements or diff grew during the fix round.'))
        return found

    def _review_rounds(self, reviews, steps, last_merge, limits):
        """S1 from the review command's own records: rounds per declared step since the last merge."""
        merged = {step['id'] for step in steps if step['merged']}
        by_step = defaultdict(list)
        for row in sorted(reviews, key=lambda r: r['ended_ms']):
            if row['step_id'] and row['step_id'] not in merged and (last_merge is None or row['ended_ms'] > last_merge):
                by_step[row['step_id']].append(row)
        found = []
        for step, rows in sorted(by_step.items()):
            current, prior = rows[-1], rows[-2] if len(rows) > 1 else None
            if (len(rows) >= limits['review_rounds']
                    or prior and current['severity'] > 0 and current['severity'] >= prior['severity']):
                found.append(self.finding(step, 'review_spiral',
                             f'Step {step}, review round {len(rows)} since the last merge: accept and merge, or continue? '
                             f'(alarm at round {limits["review_rounds"]}: review_round_limit {SETTINGS_NOTE})'))
        return found

    def _ledger_runs(self, context, limits):
        """S7/S8 for CoCoLo runs from the account ledger (no published run needed).

        Eligibility is applied before the page limit, each pass reads the next page after a stable cursor (and wraps
        around), and the findings of earlier pages are kept while they still qualify (rechecked by id), so no
        qualifying run or orchestration is hidden behind others."""
        if self.ledger is None:
            return []
        project = self.project_id
        state = self.__dict__.setdefault('_ledger_state', {'stalled': {}, 'unclosed': {}, 'cs': None, 'cu': None})
        cutoff = context.now_ms - limits['stall_ms']
        eligible_unclosed = (
            "FROM orchestrations o WHERE o.project_id=? AND o.status='active' "
            "AND (SELECT COUNT(*) FROM host_run_bindings b WHERE b.project_id=o.project_id "
            "AND b.orchestration_id=o.orchestration_id AND b.binding_state='terminal')>=2 "
            "AND (SELECT COUNT(*) FROM host_run_bindings b WHERE b.project_id=o.project_id "
            "AND b.orchestration_id=o.orchestration_id AND b.binding_state='pending')=0 ")

        def read(connection):
            def stalled_page(cursor):
                where = "project_id=? AND binding_state='pending' AND last_progress_at_ms<=? "
                args = [project, cutoff]
                if cursor is not None:
                    where += "AND (last_progress_at_ms>? OR (last_progress_at_ms=? AND run_id>?)) "
                    args += [cursor[0], cursor[0], cursor[1]]
                return connection.execute(
                    "SELECT run_id,orchestration_id,last_progress_at_ms FROM host_run_bindings WHERE " + where
                    + "ORDER BY last_progress_at_ms,run_id LIMIT ?", (*args, MAX_LEDGER_ROWS)).fetchall()

            def unclosed_page(cursor):
                where, args = eligible_unclosed, [project]
                if cursor is not None:
                    where += "AND (o.started_at_ms>? OR (o.started_at_ms=? AND o.orchestration_id>?)) "
                    args += [cursor[0], cursor[0], cursor[1]]
                return connection.execute(
                    "SELECT o.orchestration_id,o.started_at_ms " + where + "ORDER BY o.started_at_ms,o.orchestration_id LIMIT ?",
                    (*args, MAX_LEDGER_ROWS)).fetchall()

            rows = stalled_page(state['cs'])
            wrapped_s = not rows and state['cs'] is not None
            if wrapped_s:
                rows = stalled_page(None)
            orchs = unclosed_page(state['cu'])
            wrapped_u = not orchs and state['cu'] is not None
            if wrapped_u:
                orchs = unclosed_page(None)
            # Findings of earlier pages: kept while they still qualify.
            keep_s = [k for k in state['stalled'] if k not in {r[0] for r in rows}][:MAX_KEPT_FINDINGS - MAX_LEDGER_ROWS]
            kept_s = []
            if keep_s:
                kept_s = connection.execute(
                    "SELECT run_id,orchestration_id,last_progress_at_ms FROM host_run_bindings WHERE project_id=? "
                    "AND binding_state='pending' AND last_progress_at_ms<=? AND run_id IN (%s)" % ','.join('?' * len(keep_s)),
                    (project, cutoff, *keep_s)).fetchall()
            keep_u = [k for k in state['unclosed'] if k not in {r[0] for r in orchs}][:MAX_KEPT_FINDINGS - MAX_LEDGER_ROWS]
            kept_u = []
            if keep_u:
                kept_u = connection.execute(
                    "SELECT o.orchestration_id,o.started_at_ms " + eligible_unclosed
                    + "AND o.orchestration_id IN (%s)" % ','.join('?' * len(keep_u)), (project, *keep_u)).fetchall()
            # The outstanding totals, so what the bounded pages cannot hold is stated, never dropped silently.
            total_s = connection.execute("SELECT COUNT(*) FROM host_run_bindings WHERE project_id=? AND "
                                         "binding_state='pending' AND last_progress_at_ms<=?", (project, cutoff)).fetchone()[0]
            total_u = connection.execute("SELECT COUNT(*) " + eligible_unclosed, (project,)).fetchone()[0]
            return ([tuple(r) for r in rows], [tuple(r) for r in kept_s], [tuple(r) for r in orchs],
                    [tuple(r) for r in kept_u], int(total_s), int(total_u))
        try:
            page_s, kept_s, page_u, kept_u, total_s, total_u = self.ledger(context, read)
        except Exception:
            return [self.finding('runs', 'run_records_unreadable',
                                 'The CoCoLo run records could not be read this pass; the check will try again.')]
        # Move the cursors on (wrap when a page was short) and replace the kept findings with what qualifies now.
        state['cs'] = (page_s[-1][2], page_s[-1][0]) if len(page_s) == MAX_LEDGER_ROWS else None
        state['cu'] = (page_u[-1][1], page_u[-1][0]) if len(page_u) == MAX_LEDGER_ROWS else None
        state['stalled'] = {row[0]: row for row in (*kept_s, *page_s) if type(row[0]) is str}
        state['unclosed'] = {row[0]: row for row in (*kept_u, *page_u) if type(row[0]) is str}
        stalled = sorted(state['stalled'].values(), key=lambda row: (row[2], row[0]))
        unclosed = [(row[0], 2, 0) for row in sorted(state['unclosed'].values(), key=lambda row: (row[1], row[0]))]
        opened = None
        if self.project_state is not None and any(
                type(row[0]) is str and ORCHESTRATION_ID.fullmatch(row[0]) for row in unclosed):
            try:
                opened = self.project_state(self.project_id)
            except Exception:
                opened = None  # unknown: fail closed to attention
        legacy = 0
        groups = []  # one group per affected run or orchestration: a read/close pair is never split across passes
        for run_id, orchestration, progress in stalled:
            if type(run_id) is not str or type(progress) is not int:
                continue
            waits = f'; orchestration {_short(orchestration)} waits on it' if type(orchestration) is str else ''
            groups.append([self.finding(_subject(run_id, 'run'), 'run_stalled',
                           f'Run {_short(run_id)}: no recorded progress for {_minutes(context.now_ms - progress)} min '
                           f'(alarm at {_minutes(limits["stall_ms"])} min: run_stall_ms {SETTINGS_NOTE}){waits}.')])
        for orchestration, terminal, pending in unclosed:
            if type(orchestration) is not str or terminal < 2 or pending != 0:
                continue
            if ORCHESTRATION_ID.fullmatch(orchestration) is None:
                # HG-4: a ledger string that is not a real id is never printed (text) and is named by its subject only
                # when it cannot be a handle or carry anything but letters and digits; no command can name it.
                subject = orchestration if SAFE_BAD_ID.fullmatch(orchestration) else 'orchestration'
                groups.append([self.finding(subject, 'run_unclosed',
                               'An orchestration has results but is not closed, and its stored id is not valid, so no '
                               "command can name it. The account's record of it needs inspection.")])
                continue
            if opened is not None and orchestration not in opened:
                legacy += 1  # HG-6: its own project reports it closed or does not know it open: old bookkeeping
                continue
            subject = _subject(orchestration, 'orchestration')
            # HG-4: complete commands (each parses), bounded to the 240-character finding, so it is two findings.
            groups.append([
                self.finding(subject, 'run_unclosed',
                             f'Orchestration {orchestration} is done, not closed. Read it: learning-orchestration-report '
                             '--project-root <project> --orchestration-id <id> (<id> is the id shown here).'),
                self.finding(subject, 'run_unclosed_close',
                             f'Close {orchestration}: learning-close-orchestration --project-root <project> '
                             '--orchestration-handle <handle> --status completed; <handle> is its secret orc_ handle, '
                             'not the id.')])
        if legacy:
            groups.append([self.finding(
                'orchestration', 'run_unclosed_legacy',
                f'{legacy} old orchestration record(s) from an earlier version are still listed open in the account; '
                'their project has closed them or does not know them. Nothing to do.')])
        found = [item for group in groups for item in group]
        # The monitor keeps MAX_FINDINGS_PER_CHECK per check: show a rotating window of whole groups (within the row
        # budget) and say how many entities need attention in all, so none is permanently behind the others.
        if len(found) > MAX_DETAIL_FINDINGS or total_s + total_u - legacy + (1 if legacy else 0) > len(groups):
            start = state.get('rotate', 0) % max(1, len(groups))
            window, shown = [], 0
            for offset in range(len(groups)):
                group = groups[(start + offset) % len(groups)]
                if window and len(window) + len(group) > MAX_DETAIL_FINDINGS:
                    break
                window.extend(group)
                shown += 1
            state['rotate'] = start + shown
            found = window + [self.finding(
                'runs', 'run_findings_more',
                f'{total_s + total_u} need attention in all (stalled runs and unclosed orchestrations); '
                f'{shown} are shown this pass and the others in turn.')]
        return found


class ProjectDriftCheck(drift.PriorityDriftCheck):
    """S34 arithmetic with the user's limits and a crash-repairable priority projection."""

    def __init__(self, records_dir, project_id=None, *, limits=None):
        super().__init__(records_dir, project_id)
        self.limits = limits or records.DEFAULTS

    def run(self, context):
        try:
            # Missing directories stay missing until a writer has evidence to publish.
            if not self.dir.exists():
                return []
            # MED-1: a busy lock skips this pass's repair (bounded by the share), never a false finding.
            records.sync_priority(self.dir, wait_s=max(0.0, min(0.25, context.deadline - time.monotonic() - 0.2)))
            self.window_ms = self.limits['drift_window_ms']
            self.share_limit = self.limits['drift_share_limit']
            self.min_total_ms = self.limits['drift_min_total_ms']
        except (OSError, ValueError, drift.InputInvalid):
            return [self._finding('records', 'drift_input_invalid',
                                  'The priority source could not be read safely.')]
        return super().run(context)


class ProjectSpiralCheck(SpiralCheck):
    def run(self, context):
        found = super().run(context)
        if not context.expired():
            found.extend(replace(finding, check=self.name)
                         for finding in ProjectDriftCheck(self.dir, self.project_id, limits=self.limits()).run(context))
        return found


class SpiralLimitsCheck(Check):
    """HIGH-4: the spiral limits in force, for the status summary (the collector shows it through its first
    project check; a monitor without projects can register this check instead)."""

    name = 'spiral_limits'

    def __init__(self, settings):
        self.settings = settings

    def run(self, context):
        return []

    def status_summary(self):
        settings = self.settings()
        defaults = user_settings.UserSettings()
        changed = [f.name for f in fields(user_settings.UserSettings)
                   if f.name in SPIRAL_KEYS and getattr(settings, f.name) != getattr(defaults, f.name)]
        # Compact: the whole status summary is at most 200 characters (client_runtime checks it).
        text = (f'Spiral: no merge {_minutes(settings.no_merge_warning_ms)} min, stall {_minutes(settings.run_stall_ms)} '
                f'min, round {settings.review_round_limit}, usage {settings.usage_warning_percent}/'
                f'{settings.usage_stop_percent}%')
        if changed:
            text += f', {len(changed)} changed'
        return text + '.'


def register_limits(monitor, state_root):
    """Registered once per collector; registering reads nothing."""
    known = next((check for check in monitor._checks if check.name == SpiralLimitsCheck.name), None)
    if known is not None:
        return known
    check = SpiralLimitsCheck(lambda: user_settings.load(state_root))
    monitor.register(check)
    return check


def open_orchestration_ids(database, key):
    """HG-6: the ledger-style ids of the orchestrations a project's own store holds open, read-only through the same
    reader the holds check uses; a project with no store has none. None when it cannot be read or is too many to list."""
    from contextlib import closing
    from .health_holds import open_reader
    from .learning_contracts import external_id
    try:
        if not Path(database).exists():
            return set()
        with closing(open_reader(database)) as connection:
            rows = connection.execute("SELECT orchestration_handle FROM project_orchestrations WHERE state='open' "
                                      "LIMIT 4097").fetchall()
        if len(rows) > 4096:
            return None
        return {external_id(key, 'orc', row[0]) for row in rows}
    except Exception:
        return None


def ledger_reader(owner):
    """A bounded read of the account ledger through its owner, or None without one (E1b-1)."""
    if owner is None:
        return None

    def read(context, operation):
        from . import ledger_waits

        def run():
            connection = owner.ledger._connection
            connection.set_progress_handler(lambda: int(context.expired()), SQL_PROGRESS_OPS)
            try:
                connection.execute('BEGIN')
                return operation(connection)
            finally:
                connection.rollback()
                connection.set_progress_handler(None, 0)
        deadline = min(context.deadline, time.monotonic() + ledger_waits.LEDGER_REQUEST_WAIT_MS / 1000)
        with ledger_waits.request_until(int(deadline * 1_000_000_000)):
            return owner.call(run, caller='health_spiral', contain_errors=True)
    return read


def register_project(monitor, records_dir, project_id, **options):
    """The sole shared registration site: no reads, duplicate project calls are idempotent."""
    check = ProjectSpiralCheck(records_dir, project_id, **options)
    known = {item.name: item for item in monitor._checks}
    if check.name in known:
        if known[check.name].dir != check.dir:
            raise ValueError('spiral project already registered at another directory')
        return known[check.name]
    monitor.register(check)
    return check


def reconcile_projects(monitor, projects, registered, **options):
    """Collector sweep input is its active project registry, never a plan path."""
    current = {project: Path(root) / '.orch/records' for project, root in projects}
    for project, path in list(registered.items()):
        if current.get(project) != path:
            names = {'spiral_' + project[4:], drift.CHECK_NAME + '_' + project[4:]}
            monitor._checks[:] = [check for check in monitor._checks if check.name not in names]
            registered.pop(project)
    for project, path in current.items():
        if project not in registered:
            register_project(monitor, path, project, **options)
            registered[project] = path
    # HIGH-4: the limits in force are shown once in the status summary, by the first project's check (no
    # separate check is registered, and many projects do not repeat it).
    first = True
    for check in monitor._checks:
        if isinstance(check, ProjectSpiralCheck):
            if first:
                check.status_summary = SpiralLimitsCheck(check.settings).status_summary
            else:
                check.__dict__.pop('status_summary', None)
            first = False
