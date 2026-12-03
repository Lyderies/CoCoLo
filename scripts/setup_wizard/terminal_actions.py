"""Terminal handoff into the wizard. Authority never comes from terminal/API-supplied gates.

The reviewed installer is control-project tooling, absent from a normal package. Its trusted
adapter must provide inspect/install together; absent that adapter, reviewed installation is
closed. No CLI flag, answers file, environment variable or gate report can grant that authority.
"""
from dataclasses import dataclass
import os
import re
from pathlib import Path
import sys

GATES = ('clean_clone', 'digest', 'verdict', 'suite', 'no_child', 'owner_allowed', 'newer_version')


@dataclass(frozen=True)
class ReviewedStatus:
    control_project: str
    reviewed_build: str
    owner_allowed: bool
    gates: dict
    installed_version: str = ''
    reviewed_version: str = ''


def newer_version(reviewed, installed):
    """Accept only canonical numeric package versions; other formats close install."""
    pattern = r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)'
    if not all(isinstance(v, str) and re.fullmatch(pattern, v) for v in (reviewed, installed)):
        return False
    r, i = (tuple(int(part) for part in v.split('.')) for v in (reviewed, installed))
    if any(part > 2**64 - 1 for part in (*r, *i)):
        return False
    return r > i


def control_answer(project, inspect):
    """Whether `project` is the control project, by the same authoritative read the reviewed install makes (TERM-10/14): the
    trusted adapter's own report, never a value a client supplied. True or False when known; no adapter (a normal package,
    which has no control-project tooling) is False; an adapter whose report cannot be read or names no control project is
    None (unknown), which callers treat as a refusal (F4-ONE)."""
    if inspect is None:
        return False
    try:
        report = inspect()
        if not isinstance(report, ReviewedStatus) or not isinstance(report.control_project, str) or not report.control_project:
            return None
        return Path(project).resolve() == Path(report.control_project).resolve()
    except (OSError, ValueError, TypeError):
        return None


def is_control(project, inspect) -> bool:
    """The session.open flag: True only when the authoritative read names `project` as the control project."""
    return control_answer(project, inspect) is True


def reviewed_install(project, *, inspect, install):
    """Recheck at the owner boundary; adapters preserve the installer's real prompt/stdio.

    `inspect` must read authoritative reviewed-build/script approval evidence itself; neither
    a boolean supplied by the terminal nor a JSON file chosen by it is an authority.
    """
    ready = False
    try:
        report = inspect()
        if (not isinstance(report, ReviewedStatus) or not report.control_project
                or Path(project).resolve() != Path(report.control_project).resolve()):
            reason = 'Reviewed install is available for the control project only.'
        elif not report.reviewed_build:
            reason = 'No reviewed build is available.'
        elif not newer_version(report.reviewed_version, report.installed_version):
            reason = 'The reviewed version must be newer than the installed version. Equal, older or unknown versions cannot be installed.'
        elif report.owner_allowed is not True:
            reason = 'The owner must review and allow the install script first.'
        elif not isinstance(report.gates, dict) or any(report.gates.get(name) is not True for name in GATES):
            reason = 'The reviewed install checks have not all passed; open the reviewed installer for the reasons.'
        else:
            ready = True
    except (OSError, ValueError, TypeError):
        reason = 'The reviewed install checks could not be read. Nothing was installed.'
    if ready:
        try:
            return install(report.control_project, report.reviewed_build)
        except (OSError, ValueError, TypeError):
            reason = 'The reviewed installer stopped. See its reason on the real terminal; check the installed state before retrying.'
    print(reason, file=sys.stderr)
    return 2


def dispatch(argv, *, wizard, reviewed=None):
    """Update/setup stay in the existing wizard; reviewed never falls back to a normal install."""
    if argv[:1] != ['--reviewed-install']:
        return wizard(argv)
    if len(argv) != 2:
        print('Usage: setup.sh --reviewed-install CONTROL_PROJECT', file=sys.stderr)
        return 2
    if not (os.isatty(0) and os.isatty(1)):
        print('Reviewed install needs your real terminal and the trusted reviewed installer. Nothing was installed.', file=sys.stderr)
        return 2
    if reviewed is not None:
        return reviewed_install(argv[1], inspect=reviewed.inspect, install=reviewed.install)
    print('The trusted reviewed installer is not connected to this wizard. Open it in the control project; '
          'the owner must review and allow its script before installing a reviewed build. Nothing was installed.', file=sys.stderr)
    return 2
