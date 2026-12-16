"""HM-5 (S19): CoCoLo's podman machine is running, mounts only the workspace root and has its memory size.

The check reads CoCoLo's own machine (`container_runtime.inspect_machine`) and fixes one thing only: a stopped
machine is started, and only when no run is live (a container entry in any project's launch journal: a stopped machine
holds no running container). A live set that cannot be told (an unreadable journal, an unlistable projects folder, any
answer but True or False) never starts it: the stopped machine is reported as unknown (S19-7a). Everything else is
reported, plainly and
without the owner's paths: a missing machine (setup asks the owner; nothing here ever creates one), podman not
answering, a machine that is not CoCoLo's own, one below the minimum size, memory not as set, shares that are not
exactly the workspace root (runs are refused, see `container_runtime.machine_refusal`), and (H-N09) a shared root that
reaches CoCoLo's private state or scratch, through the same production guest adapter every launch uses
(`container_runtime.guest_layout_refusal`).

The machine commands issued are `inspect`, a read-only read inside the machine, and `start`; never `init`, `rm`, `stop`,
`reset` or `set`. No machine setting (`spec()` gives None: containers are off, as shipped) means no podman call.
A start can take far longer than the check's share of the pass, so it runs on a worker of its own: `run` waits only
while its share lasts, a worker still running at the next pass is left to finish (never doubled), and its finding
comes at a later pass. Standard library only; nothing at import.
"""
from __future__ import annotations

import os
from pathlib import Path
import threading
import time

from .container_runtime import (MachineSpec, Refusal, SubprocessPodman, guest_layout_refusal, inspect_machine,
                                machine_spec_refusal, machine_start, protected_roots)
from .health_monitor import MAX_TEXT, PROJECT_ID, Check, Finding
from .launch_journal import container_tokens

CHECK_NAME = 'vm'
SUBJECT_NAME = 'machine'
RESULT_MARGIN_SECONDS = 0.1

_REPORTS = {
    'machine_not_cocolo': ('vm_not_cocolo', 'The machine set for CoCoLo is not its own machine, so it was not used or '
                           'touched; your own podman machine is never started or changed by CoCoLo.'),
    'machine_spec': ('vm_setting_invalid', 'The machine setting is not usable (its workspace folder), so no check was '
                     'made; new runs are refused until it is fixed.'),
    'machine_below_minimum': ('vm_below_minimum', "CoCoLo's machine is below the minimum size; new runs are refused "
                              'until it is made larger or created again.'),
    'machine_missing': ('vm_missing', "CoCoLo's machine does not exist yet. Run setup; it asks before creating it."),
    'machine_unreadable': ('vm_unreadable', "CoCoLo's machine could not be read, so new runs are refused until it can "
                           'be.'),
    'machine_memory': ('vm_memory', "CoCoLo's machine does not have the memory size it was set to; new runs are "
                       'refused until it does.'),
    'machine_mounts': ('vm_mounts', "CoCoLo's machine mounts something besides the workspace folder; new runs are "
                       'refused until it is created again with only that folder.'),
    # H-N09: the production guest adapter's own refusals (container_runtime.guest_layout_refusal).
    'machine_share_protected': ('vm_share_protected', "CoCoLo's machine shares a folder that is, holds or lies inside "
                                "CoCoLo's private state, its private scratch or your home folder; new runs are refused "
                                'until it is created again with its own shared folder.'),
    'guest_mounts_incomplete': ('vm_unreadable', "CoCoLo's machine could not be inspected completely, so new runs are "
                                'refused until it can be.'),
    'podman_unavailable': ('vm_unreachable', 'podman did not answer, so the state of its machine is unknown.'),
    'podman_missing': ('vm_unreachable', 'podman is not installed, so its machine cannot be checked.'),
    'podman_timeout': ('vm_unreachable', 'podman did not answer in time, so the state of its machine is unknown.'),
}


def _text(text):
    return ''.join(c if c.isprintable() else ' ' for c in text)[:MAX_TEXT]


def _finding(outcome, code, text):
    return Finding(CHECK_NAME, 'machine', SUBJECT_NAME, outcome, code, _text(text))


def _report(refusal: Refusal):
    code, text = _REPORTS.get(refusal.reason, ('vm_check_failed', 'The check of its machine could not be made '
                                                              f'({refusal.reason}).'))
    return _finding('reported', code, text)


class _Job:
    def __init__(self):
        self.done = threading.Event()
        self.findings = []


class VmCheck(Check):
    """`spec()` gives the machine setting (None: no machine wanted, no podman call), `runner` is podman (default: the
    client at its fixed path), `runs_live()` whether any run is live (default: the launch journals of this state root)."""

    name = CHECK_NAME

    def __init__(self, state_root, *, spec=None, runner=None, host_files=None, runs_live=None):
        self.projects = Path(state_root) / 'projects'
        self._spec = spec or (lambda: None)
        self._runner, self._host_files = runner, host_files
        self._runs_live = runs_live or self._journals_hold_runs
        self._job = None
        self._reported = []

    def run(self, context):
        earlier = self._job
        harvested = []
        if earlier is not None:
            if not earlier.done.is_set():
                return list(self._reported)  # still working: never a second worker
            self._job, harvested = None, list(earlier.findings)
            self._reported = [item for item in harvested if item.outcome == 'reported']
        spec = self._spec()
        if spec is None:
            self._reported = []
            return harvested
        job = _Job()
        worker = threading.Thread(target=self._work, args=(job, spec), name='health-vm', daemon=True)
        worker.start()
        if job.done.wait(max(0.0, context.deadline - time.monotonic() - RESULT_MARGIN_SECONDS)):
            self._reported = [item for item in job.findings if item.outcome == 'reported']
            return [item for item in harvested if item.outcome == 'fixed'] + list(job.findings)
        self._job = job
        return harvested or list(self._reported)

    def _journals_hold_runs(self):
        """True when any project's launch journal holds a container entry, False when none does, None when it cannot
        be told (read only; S19-7a): the projects folder cannot be listed, or a journal folder is there but
        `container_tokens` cannot read it (it answers None). A project with no launches folder holds no run."""
        try:
            names = os.listdir(self.projects)
        except FileNotFoundError:
            return False
        except OSError:
            return None
        unknown = False
        for name in names:
            if not PROJECT_ID.fullmatch(name):
                continue
            folder = self.projects / name / 'launches'
            try:
                os.lstat(folder)
            except FileNotFoundError:
                continue
            except OSError:
                unknown = True
                continue
            tokens = container_tokens(folder)
            if tokens is None:
                unknown = True
            elif tokens:
                return True
        return None if unknown else False

    def _liveness(self):
        """'live', 'none' or 'unknown': only an answer of exactly False lets the machine be started (S19-7a)."""
        try:
            answer = self._runs_live()
        except Exception:
            return 'unknown'
        if answer is True:
            return 'live'
        return 'none' if answer is False else 'unknown'

    def _work(self, job, spec):
        try:
            job.findings = self._check(spec)
        except Exception as error:
            kind = type(error).__name__
            job.findings = [_finding('reported', 'vm_check_failed',
                                     f'The check of the podman machine failed with {kind}; it runs again at the next '
                                     'pass.')]
        finally:
            job.done.set()

    def _check(self, spec: MachineSpec):
        runner = self._runner if self._runner is not None else SubprocessPodman()
        refusal = machine_spec_refusal(spec)
        if refusal is not None:
            return [_report(refusal)]
        state = inspect_machine(runner, spec, self._host_files)
        if isinstance(state, Refusal):
            return [_report(state)]
        if not state.running:
            live = self._liveness()
            if live == 'live':
                return [_finding('reported', 'vm_stopped_runs_live',
                                 "CoCoLo's machine is stopped while a run is recorded as live; it is not started under "
                                 'it, and the run is left to its recovery.')]
            if live != 'none':
                return [_finding('reported', 'vm_stopped_live_unknown',
                                 "CoCoLo's machine is stopped and whether a run is live could not be told (a launch "
                                 'journal could not be read); it is not started until that can be told.')]
            failed = machine_start(runner, spec)
            if failed is not None:
                return [_finding('reported', 'vm_start_failed', "CoCoLo's machine is stopped and could not be started "
                                 '(another machine may be running: only one runs at a time on a Mac). It is tried '
                                 'again at the next pass.')]
            return [_finding('fixed', 'vm_started', "CoCoLo's machine was stopped with no run live; it was started.")]
        try:
            protected = protected_roots(self.projects.parent)
        except ValueError:
            protected = None
        verdict = guest_layout_refusal(spec, state, protected)  # H-N09: the same adapter as every launch
        return [] if verdict is None else [_report(verdict)]


def register(monitor, state, **options):
    """Wiring (CollectorServer.__init__, deferred to the primary): health_vm.register(monitor, state, spec=...)."""
    check = VmCheck(Path(state.root), **options)
    monitor.register(check)
    return check
