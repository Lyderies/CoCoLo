"""HM-SPIRAL S1–S3, S5, S7–S8; S4 is automatic rollover (SW-4).

One deterministic check per project plus S34's drift check, installed together.
Findings contain validated identifiers and aggregate counts, never arbitrary
review text or result content. Settings are reloaded at each pass.
"""
from collections import defaultdict
from dataclasses import replace
import os
from pathlib import Path

from . import health_spiral_drift as drift
from . import spiral_records as records
from .health_monitor import Check, Finding, PROJECT_ID


class SpiralCheck(Check):
    def __init__(self, records_dir, project_id):
        if type(project_id) is not str or not PROJECT_ID.fullmatch(project_id):
            raise ValueError('spiral project id')
        self.dir, self.project_id = Path(records_dir), project_id
        self.name = 'spiral_' + project_id[4:]

    def finding(self, subject, reason, text):
        return Finding(self.name, 'project', subject, 'reported', reason, text[:240], self.project_id)

    def run(self, context):
        fd = None
        try:
            fd = drift.open_records_dir(self.dir)
            if fd is None:
                return []
            limits = records.read_settings(self.dir, dir_fd=fd)
            project = records.read_project(self.dir, dir_fd=fd)
            launches = records.read_launches(self.dir, dir_fd=fd)
        except (OSError, ValueError, drift.InputInvalid):
            return [self.finding('records', 'spiral_input_invalid',
                                 'The spiral evidence or settings could not be read safely; check the project records.')]
        finally:
            if fd is not None:
                os.close(fd)
        if project is None:
            project = dict(reviews=[], runs=[], last_merge_ms=None, usage=None)
        found = self._reviews(project['reviews'], limits)
        live = [row for row in launches if row['ended_ms'] is None and row['started_ms'] <= context.now_ms]
        if live:
            since = max(project['last_merge_ms'] or 0, min(row['started_ms'] for row in live))
            age = context.now_ms - since
            if age > limits['no_merge_ms']:
                found.append(self.finding('release', 'no_merge',
                             f'Agents have run for {age // 60_000} min with nothing merged into the release branch.'))
        usage = project['usage']
        if usage and usage['used_pct'] >= limits['usage_stop_pct']:
            found.append(self.finding('usage', 'usage_limit',
                         f'Plan usage is {usage["used_pct"]:g}%; USAGE LIMIT stops new launches.'))
        elif usage and usage['used_pct'] >= limits['usage_warn_pct'] and not usage['handoff_planned']:
            found.append(self.finding('usage', 'usage_warning',
                         f'Plan usage is {usage["used_pct"]:g}% with no automatic hand-off planned.'))
        unchecked = sum(not row['usage_checked'] for row in launches if row['started_ms'] <= context.now_ms
                        and context.now_ms - row['started_ms'] <= limits['drift_window_ms'])
        if unchecked:
            found.append(self.finding('launches', 'launch_usage_unchecked',
                         f'{unchecked} launch(es) started without a current plan usage check.'))
        for row in project['runs']:
            if context.expired():
                break
            if row['closed']:
                continue
            age = context.now_ms - row['last_step_ms']
            if age > limits['stall_ms']:
                queue = f'; queue {row["waiting_queue"]} waits' if row['waiting_queue'] else ''
                found.append(self.finding(row['id'], 'run_stalled',
                             f'Run {row["id"]}: {row["last_step"]}, {age // 60_000} min old{queue}.'))
            if row['worker_result'] and row['verifier_result']:
                refusal = row['refusal'] or 'no_close_record'
                found.append(self.finding(row['id'], 'run_unclosed',
                             f'Run {row["id"]} has worker and verifier results but is unclosed ({refusal}); offer to close it.'))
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
                             f'Branch {branch}, review round {current["round"]}: accept and merge, or continue?'))
            if prior and current['fix_round'] and any(current[k] > prior[k] * limits['scope_growth_ratio']
                                                      for k in ('requirements', 'diff_lines')):
                found.append(self.finding(branch, 'scope_growth',
                             f'Branch {branch}: requirements or diff grew during the fix round.'))
        return found


class ProjectDriftCheck(drift.PriorityDriftCheck):
    """S34 arithmetic with owner settings and a crash-repairable priority projection."""
    def run(self, context):
        try:
            # Missing directories stay missing until a writer has evidence to publish.
            if not self.dir.exists():
                return []
            limits = records.read_settings(self.dir)
            records.sync_priority(self.dir)
            self.window_ms = limits['drift_window_ms']
            self.share_limit = limits['drift_share_limit']
            self.min_total_ms = limits['drift_min_total_ms']
        except (OSError, ValueError, drift.InputInvalid):
            return [self._finding('records', 'drift_input_invalid',
                                  'The priority source or settings could not be read safely.')]
        return super().run(context)


class ProjectSpiralCheck(SpiralCheck):
    def run(self, context):
        found = super().run(context)
        if not context.expired():
            found.extend(replace(finding, check=self.name)
                         for finding in ProjectDriftCheck(self.dir, self.project_id).run(context))
        return found


def register_project(monitor, records_dir, project_id):
    """The sole shared registration site: no reads, duplicate project calls are idempotent."""
    check = ProjectSpiralCheck(records_dir, project_id)
    known = {item.name: item for item in monitor._checks}
    if check.name in known:
        if known[check.name].dir != check.dir:
            raise ValueError('spiral project already registered at another directory')
        return known[check.name]
    monitor.register(check)
    return check


def reconcile_projects(monitor, projects, registered):
    """Collector sweep input is its active project registry, never a plan path."""
    current = {project: Path(root) / '.orch/records' for project, root in projects}
    for project, path in list(registered.items()):
        if current.get(project) != path:
            names = {'spiral_' + project[4:], drift.CHECK_NAME + '_' + project[4:]}
            monitor._checks[:] = [check for check in monitor._checks if check.name not in names]
            registered.pop(project)
    for project, path in current.items():
        if project not in registered:
            register_project(monitor, path, project)
            registered[project] = path
