#!/usr/bin/env python3
"""Run every test suite of this repository in parallel and report one combined result.

Each suite (the repository root, packages/codex-agents, packages/claude-agents) is split
into units: a test module, or for a module that takes long, small groups of its test
classes. Units run in separate Python processes, at most --jobs at a time, longest first,
each with its own temporary folder, so no two units share files, sockets or state.

Usage: parallel_tests.py [--jobs N] [--suite root|codex|claude ...] [--stage unit|integration|e2e ...]
                         [--module SUITE:MODULE ...] [--save-timings FILE]
                         [--record-coverage | --affected BASE] [--enforce-budgets]

Every test module has a stage in scripts/test-stages.json ({"suite:module": stage}):
unit (no process, socket or sleep; enforced: such a test fails), integration (real
services, children, sockets, git, sandboxes) or e2e (the setup wizard and the installer
run as programs). --stage runs only those stages; by default every stage runs. --module
runs only the named modules, whatever their stage, and is not combined with --suite or --stage.

The schedule comes from scripts/test-timings.json ({"suite:unit": seconds} from an earlier
run). --save-timings writes this run's measurements to FILE (pass that path again to
refresh the committed schedule). A failed unit's log tail is printed. Exit status is 0 only
when every unit passed.

Time budgets (owner 2026-12-03, PROCESS-0.4.0-builds.md): a local run REPORTS every module over
its layer budget (OVER BUDGET (report-only) lines and the run record) and never fails on it.
CI enforces them: --enforce-budgets (or COCOLO_ENFORCE_BUDGETS=1) makes an over-budget module fail
the run, as every parallel_tests invocation in .github/workflows/ci.yml passes.

CI-only modules (scripts/test-ci-only.json, each with its reason): long real-install/e2e modules and
the large exclusive crash campaigns that CI already runs. A local full, stage or --affected run lists
and skips them; --include-ci-only (CI) runs them; --module runs a named one anyway. Exclusive crash
campaigns that do run start first, as one block, so the pool drains once instead of once per campaign.

Builders: `parallel_tests.py --affected <base>` runs only the modules whose recorded dependencies
changed since <base> (coverage map, see scripts/test_affected.py and TESTING-framework.md).

Raw evidence belongs outside the repo: use --save-timings with a path under $RUNNER_TEMP or
~/.local/state/cocolo-evidence, and keep logs and red/green/run transcripts there too.
Commit only short scrubbed summaries; scripts/publish-policy.json blocks new raw evidence files.
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import os
import platform
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

import test_framework as framework
import e2e_processes
import runner_resources

ROOT = Path(__file__).resolve().parents[1]
SUITES = {"root": ROOT, "codex": ROOT / "packages" / "codex-agents", "claude": ROOT / "packages" / "claude-agents"}
EXTRA_ENV = {"claude": {"PYTHONPATH": "src"}}
FRAMEWORK_SCRIPTS = Path(__file__).resolve().parent
REVIEW_BASE = None
_CURRENT_DISCOVERY = None
# A module expected to take longer than this is split into groups of its classes.
SPLIT_SECONDS = 20.0
UNKNOWN_SECONDS = 5.0  # Assumed for a unit with no earlier measurement.
# TFAST3-A2: no multi-test unit is planned longer than this; a bigger group is split again, so one unit never bounds the wall.
UNIT_CAP_SECONDS = 45.0
_RAN = re.compile(r"^Ran (\d+) tests? in", re.M)
_RESULT = re.compile(r"^(OK|FAILED)(?: \((.*)\))?$", re.M)


# Loads and runs the named tests the way ci_unittest.py discovers them: with the suite's own
# folder and its tests folder importable, so module names match a discovery run.
# A unit that runs this long is stuck: it prints every thread's stack and exits, so the
# run names it and shows where it waits instead of hanging silently (the slowest takes ~1 min).
UNIT_SECONDS = 600
PROGRESS_SECONDS = 60
DISCOVERY_TIMEOUT_SECONDS = 60
# With COCOLO_TEST_STAGE=unit, starting a process, opening a socket or sleeping raises, so
# a unit test that does any of them fails and names what it did.
_RUNNER = (
    "import sys\n"
    f"sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
    "from test_worker import main\n"
    "raise SystemExit(main())\n"
)


WORKER_ENVIRONMENT = frozenset({
    'PATH', 'HOME', 'TMPDIR', 'TMP', 'TEMP', 'LANG', 'LANGUAGE', 'TZ',
    'LC_ALL', 'LC_CTYPE', 'LC_COLLATE', 'LC_MESSAGES', 'LC_MONETARY', 'LC_NUMERIC', 'LC_TIME',
    'PYTHONIOENCODING', 'PYTHONUTF8', 'PYTHONHASHSEED', 'PYTHONDONTWRITEBYTECODE',
    # A login session sets this; the product refuses to work without it on Linux (private folder).
    'XDG_RUNTIME_DIR',
    'COCOLO_SKIP_REAL_PODMAN',  # fake-only hard limit must survive discovery and worker cleanup
    'COCOLO_WORKER_TIMEOUT', 'HYPOTHESIS_STORAGE_DIRECTORY', 'COCOLO_E2E_REGISTRY',
    # Keep coverage.py's subprocess patch active through nested test runners.
    'COVERAGE_PROCESS_CONFIG',
    # Explicit opt-in test controls predating the COCOLO_TEST_ prefix.
    'COCOLO_JUMP_FROM', 'COCOLO_ML_REAL_IMAGES', 'COCOLO_S14G_DUMP_PLANS', 'COCOLO_SIGTERM_STRESS_SECONDS',
})


# TFAST3-A1: a test that handles bytecode itself (PYTHONDONTWRITEBYTECODE, pycache_prefix, __pycache__, .pyc, the bytecode
# takeover) must see the unmodified interpreter environment, so only the other modules get the shared prefix.
_BYTECODE_WORDS = re.compile(r"pycache|bytecode|\.pyc\b|PYTHONPYCACHEPREFIX|dont_write|py_compile|compileall",
                             re.I)
_BYTECODE_MEMO: dict[str, bool] = {}


def _module_file(suite: str, module: str) -> Path | None:
    tests = SUITES[suite] / 'tests'
    for candidate in (tests / (module.split('.')[-1] + '.py'), SUITES[suite] / (module.replace('.', '/') + '.py')):
        if candidate.is_file():
            return candidate
    return None


def bytecode_sensitive(suite: str, module: str) -> bool:
    """True when the module, or a helper module it imports from its own tests folder, mentions bytecode handling;
    an unreadable or unknown module counts as sensitive (no shared prefix)."""
    key = f'{suite}:{module}'
    if key not in _BYTECODE_MEMO:
        path = _module_file(suite, module)
        try:
            text = path.read_text(errors='replace') if path else None
        except OSError:
            text = None
        found = text is None or bool(_BYTECODE_WORDS.search(text))
        if not found:
            for helper in set(re.findall(r'^\s*(?:from|import)\s+(?:tests\.)?([A-Za-z_][A-Za-z0-9_]*)', text, re.M)):
                other = path.parent / (helper + '.py')
                if other.is_file() and other != path:
                    try:
                        if _BYTECODE_WORDS.search(other.read_text(errors='replace')):
                            found = True
                            break
                    except OSError:
                        found = True
                        break
        _BYTECODE_MEMO[key] = found
    return _BYTECODE_MEMO[key]


def shared_pycache_environment(prefix: Path, suite: str, module: str) -> dict[str, str]:
    """TFAST3-A1: the shared bytecode prefix (inside the run's private folder, removed with it) for one module's workers."""
    return {} if bytecode_sensitive(suite, module) else {'PYTHONPYCACHEPREFIX': str(prefix)}


def worker_environment():
    """Decision 100: shared local/CI discovery and worker allowlist."""
    environment = {key: value for key, value in os.environ.items()
                   if key in WORKER_ENVIRONMENT or key.startswith('COCOLO_TEST_')}
    # The CI platform variable is parent-only; nested runners inherit the explicit test control.
    environment['COCOLO_TEST_CI'] = ('1' if os.environ.get('GITHUB_ACTIONS') == 'true' else
                                     os.environ.get('COCOLO_TEST_CI', '0'))
    return environment


def run_record_path(save=None):
    if save is not None:
        return Path(str(save) + '.run.json')
    explicit = os.environ.get('COCOLO_TEST_RUN_RECORD')
    if explicit:
        return Path(explicit)
    return Path(tempfile.mkdtemp(prefix='cocolo-test-record-')) / 'run.json'


def persist_record(detail, save=None):
    path = run_record_path(save)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(detail, indent=1, sort_keys=True) + '\n')
    print('RUN RECORD: ' + str(path), flush=True)
    return path


def discover(suite: str) -> dict[str, list[str]]:
    """Module name -> its test ids, named as a discovery of the suite's tests folder names them."""
    if _CURRENT_DISCOVERY is not None and suite in _CURRENT_DISCOVERY:
        return _CURRENT_DISCOVERY[suite]
    cwd = SUITES[suite]
    code = (
        "import json, os, sys, unittest\n"
        f"sys.path.insert(0, {str(FRAMEWORK_SCRIPTS)!r})\n"
        "sys.path.insert(0, '.')\n"
        "top = '.' if os.path.exists('tests/__init__.py') else 'tests'\n"
        "found = {}\n"
        "def walk(s):\n"
        "    for t in s:\n"
        "        if isinstance(t, unittest.TestSuite):\n"
        "            walk(t)\n"
        "        elif type(t).__name__ == '_FailedTest':\n"
        "            found.setdefault(t._testMethodName, [])\n"
        "        else:\n"
        "            found.setdefault(type(t).__module__, []).append(t.id())\n"
        "walk(unittest.defaultTestLoader.discover('tests', top_level_dir=top))\n"
        "print(json.dumps(found))\n"
    )
    environment = {**worker_environment(), **EXTRA_ENV.get(suite, {})}
    output = discovery_process(suite, code, cwd, environment).stdout
    return json.loads(output)


def discovery_process(suite, code, cwd, environment):
    try:
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=cwd, env=environment,
                                capture_output=True, text=True, timeout=DISCOVERY_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        raise ValueError(f'{suite}: test discovery timed out after {DISCOVERY_TIMEOUT_SECONDS:g}s') from None
    if result.returncode:
        raise ValueError(f'{suite}: test discovery failed: {result.stderr[-1500:]}')
    return result


# Real persistence campaigns are I/O intensive. Preserve their entire module in one
# worker and give it an empty pool; default job capacity remains available elsewhere.
def exclusive(module):
    return module.split('#')[0].startswith('codex:tests.test_merge_library_')


def campaigns_first(queue: list) -> list:
    """T-FAST: the exclusive crash campaigns as one block at the head of the queue, longest first, then the
    rest longest first. can_launch is unchanged (a campaign still runs alone); a campaign met mid-queue
    stopped every launch while the pool drained, once per campaign (17 drains in a full run)."""
    return ([unit for unit in queue if exclusive(unit[1] + ':' + unit[2])] +
            [unit for unit in queue if not exclusive(unit[1] + ':' + unit[2])])


def ci_only_modules(path: Path | None = None) -> dict[str, str]:
    """{suite:module: reason} for modules a local run leaves to CI (owner process 2026-12-03, T-FAST)."""
    path = ROOT / 'scripts' / 'test-ci-only.json' if path is None else path
    if not path.is_file():
        return {}
    data = framework.decode_json(path.read_text())
    modules = data.get('modules') if isinstance(data, dict) else None
    if not isinstance(modules, dict) or not all(isinstance(k, str) and isinstance(v, str) and v.strip()
                                                for k, v in modules.items()):
        raise ValueError(f'{path.name}: wants {{"modules": {{"suite:module": "reason"}}}}')
    return modules


def budget_policy(path: Path | None = None) -> dict:
    """CI budget policy (scripts/test-budget-policy.json): ci_factor, fail_once_over, suite_job_seconds_target."""
    path = ROOT / 'scripts' / 'test-budget-policy.json' if path is None else path
    data = framework.decode_json(path.read_text())
    if not all(isinstance(data.get(key), (int, float)) and data[key] > 0
               for key in ('ci_factor', 'fail_once_over', 'suite_job_seconds_target')):
        raise ValueError('test-budget-policy.json wants positive ci_factor, fail_once_over and suite_job_seconds_target')
    return {key: data[key] for key in ('ci_factor', 'fail_once_over')}


def can_launch(module, running, jobs):
    return len(running) < jobs and (not running or
        not exclusive(module) and not any(exclusive(name) for name in running))


def units(suite: str, timings: dict[str, float],
          only: set[str] | None = None, *, exact_names=()) -> list[tuple[float, str, list[str]]]:
    """(expected seconds, unit name, unittest names) for one suite; with `only`, just those modules."""
    planned = []
    for module, tests in sorted(discover(suite).items()):
        if only is not None and module not in only:
            continue
        expected = timings.get(f"{suite}:{module}")
        if not exclusive(suite + ":" + module) and expected is not None and expected > SPLIT_SECONDS and len(tests) > 1:
            # Split into groups of whole tests near SPLIT_SECONDS each, slowest packed first.
            per_test = expected / len(tests)
            sized = sorted(((timings.get(f"{suite}:{test}", per_test), test) for test in tests), reverse=True)
            count = max(2, round(expected / SPLIT_SECONDS))
            groups = [[0.0, []] for _ in range(count)]
            for guess, test in sized:
                smallest = min(groups, key=lambda group: group[0])
                smallest[0] += guess
                smallest[1].append(test)
            capped = []
            for size, names in (g for g in groups if g[1]):
                if size > UNIT_CAP_SECONDS and len(names) > 1:
                    parts = [[0.0, []] for _ in range(min(len(names), math.ceil(size / UNIT_CAP_SECONDS)))]
                    for guess, test in sorted(((timings.get(f"{suite}:{t}", size / len(names)), t) for t in names), reverse=True):
                        smallest = min(parts, key=lambda part: part[0])
                        smallest[0] += guess
                        smallest[1].append(test)
                    capped.extend(part for part in parts if part[1])
                else:
                    capped.append([size, names])
            for index, (size, names) in enumerate(capped):
                planned.append((size, f"{module}#{index}", sorted(names)))
        else:
            planned.append((expected if expected is not None else UNKNOWN_SECONDS,
                            module + '#selected' if suite + ':' + module in exact_names else module,
                            tests if suite + ':' + module in exact_names else [module]))
    return planned


TIMINGS = ROOT / "scripts" / "test-timings.json"
STAGES = ROOT / "scripts" / "test-stages.json"
STAGE_NAMES = ("unit", "integration", "e2e", "performance")
ORDINARY_STAGES = set(STAGE_NAMES) - {'performance'}


def select_test_stages(inventory, stages, wanted):
    """Select marked timing checks individually, retaining all ordinary test identities."""
    return {module: selected for module, cases in inventory.items()
            if (selected := {name: record for name, record in cases.items()
                             if record.get('stage', stages.get(module)) in wanted})}


def inventory():
    found = {}
    layers = framework.decode_json((ROOT / 'scripts/test-layers.json').read_text())
    for suite, cwd in SUITES.items():
        code = (f"import sys,json; sys.path.insert(0,{str(FRAMEWORK_SCRIPTS)!r}); sys.path.insert(0,'.'); "
                f"from test_framework import inventory_suite; print(json.dumps(inventory_suite({suite!r}, {layers!r})))")
        result = discovery_process(suite, code, cwd, {**worker_environment(), **EXTRA_ENV.get(suite, {})})
        found.update(framework.decode_json(result.stdout))
    return found


DISCOVERY_SECONDS = 0.

def lifecycle_checks():
    """{check name: requirement IDs} from the @check(...) tags of scripts/e2e_lifecycle.py and its
    scripts/e2e_checks_<group>.py modules, read without running anything."""
    found = {}
    for lifecycle in (ROOT / 'scripts/e2e_lifecycle.py', *sorted((ROOT / 'scripts').glob('e2e_checks_*.py'))):
        if lifecycle.exists():
            for node in ast.walk(ast.parse(lifecycle.read_text())):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for tag in node.decorator_list:
                        if isinstance(tag, ast.Call) and isinstance(tag.func, ast.Name) and tag.func.id == 'check':
                            if node.name in found:
                                found[node.name] = found[node.name] + ['<duplicate check name>']
                            else:
                                found[node.name] = [arg.value for arg in tag.args if isinstance(arg, ast.Constant)]
    return found


def lifecycle_link_errors(declared=None, rows=None):
    """Reciprocal links between the lifecycle checks and tests/e2e/requirements.json, the lifecycle authority."""
    declared = lifecycle_checks() if declared is None else declared
    if rows is None:
        # A tree without the lifecycle authority (a fixture, like one without scripts/e2e_lifecycle.py) has no lifecycle rows.
        authority = ROOT / 'tests/e2e/requirements.json'
        rows = framework.decode_json(authority.read_text())['requirements'] if authority.exists() else []
    by_id = {row['id']: row for row in rows}
    errors = []
    for name, ids in sorted(declared.items()):
        if not ids:
            errors.append(f'lifecycle:{name}: names no requirement')
        for requirement in ids:
            if requirement not in by_id:
                errors.append(f'lifecycle:{name}: unknown lifecycle requirement {requirement!r}')
            elif name not in by_id[requirement]['checks']:
                errors.append(f'lifecycle:{name}: {requirement} does not list its check')
    for row in rows:
        if len(row['checks']) != len(set(row['checks'])):
            errors.append(f"{row['id']}: duplicate lifecycle check")
        for name in row['checks']:
            if row['id'] not in declared.get(name, []):
                errors.append(f"{row['id']}: missing or unlinked lifecycle check {name}")
    return errors


def metadata():
    global DISCOVERY_SECONDS
    DISCOVERY_SECONDS = 0.
    def read(name):
        return framework.decode_json((ROOT / 'scripts' / name).read_text())
    stages, layers = read('test-stages.json'), read('test-layers.json')
    catalogue = read('test-requirements.json')
    errors = []
    discovery_started = time.monotonic()
    try:
        discovered = inventory()
    finally:
        DISCOVERY_SECONDS = time.monotonic() - discovery_started
    # Validate lifecycle declarations against their authority; only supplied execution outcomes
    # can make lifecycle-only requirements demonstrated (owner 977).
    checked_inventory = dict(discovered)
    checked_stages, checked_layers = dict(stages), dict(layers)
    errors += lifecycle_link_errors()
    registry_path = ROOT / 'scripts/test-checks.json'
    if registry_path.exists():
        registry = framework.decode_json(registry_path.read_text())
        checked_inventory['registered:checks'] = {
            name: {'requirements': check['requirements'], 'rationale': 'Registered executable or review evidence'}
            for name, check in registry.items()}
        checked_stages['registered:checks'], checked_layers['registered:checks'] = 'e2e', 'scenario'
        for name, check in registry.items():
            if check.get('kind') not in ('executable', 'review'):
                errors.append(name + ': unknown registered check kind')
    errors += framework.validate_sources(ROOT, catalogue)
    errors += framework.validate_metadata(inventory=checked_inventory, stages=checked_stages, layers=checked_layers,
                                         catalogue=catalogue)
    for module, cases in discovered.items():
        if not cases:
            continue
        suite, name = module.split(':', 1)
        source = SUITES[suite] / (('tests/' if suite == 'root' else '') + name.replace('.', '/') + '.py')
        if source.exists():
            # A lint finding for review, printed every run, not a run failure (decision 126.4).
            for error in framework.golden_bypasses(source.read_text(), filename=source):
                print('GOLDEN WARNING: ' + module + ': ' + error, flush=True)
    entrypoints = ROOT / 'scripts/test-entrypoints.json'
    entries = framework.decode_json(entrypoints.read_text()) if entrypoints.exists() else {}
    check_layers = {name: layers.get(module) for module, cases in discovered.items() for name in cases}
    errors += framework.validate_entrypoints(ROOT, entries, check_layers)
    return discovered, stages, layers, catalogue, errors


def stage_of(suite: str, unit: str, stages: dict[str, str]) -> str:
    """An undeclared module is rejected; selection never grants an implicit resource layer."""
    return stages[f"{suite}:{unit.split('#')[0]}"]


def select(planned: list[tuple[float, str, list[str]]], suite: str, wanted: set[str],
           stages: dict[str, str] | None = None) -> list[tuple[float, str, list[str]]]:
    """Only the units whose module is in one of the wanted stages."""
    stages = json.loads(STAGES.read_text()) if stages is None else stages
    return [unit for unit in planned if stage_of(suite, unit[1], stages) in wanted]


def shard(queue: list, index: int, count: int) -> list:
    """The units of shard `index` of `count` (PLAN T4a): longest first into the shard with the least
    recorded time, ties by name, so every runner computes the same split. Order is kept within a shard."""
    totals, members = [0.0] * count, [[] for _ in range(count)]
    for unit in sorted(queue, key=lambda unit: (-unit[0], unit[1], unit[2])):
        lightest = min(range(count), key=lambda position: (totals[position], position))
        totals[lightest] += unit[0]
        members[lightest].append(unit)
    return sorted(members[index - 1], reverse=True)


def parse_shard(text: str) -> tuple[int, int]:
    index, _, count = text.partition("/")
    if not (index.isdigit() and count.isdigit()) or not 1 <= int(index) <= int(count) <= 16:
        raise argparse.ArgumentTypeError(f"--shard wants K/N with 1 <= K <= N <= 16, got {text!r}")
    return int(index), int(count)




def _group_gone(process, sig):
    """Signal the worker's group; True when no member is left to signal.

    macOS answers EPERM (not ESRCH) for a group whose members have all exited but are not
    yet reaped, or are still exiting. Every member is ours, so EPERM means the group is going:
    wait briefly for the leader; one still alive after that is a real error and is raised
    (decision 224; full run 4 caught a leader still exiting)."""
    try:
        os.killpg(process.pid, sig)
    except ProcessLookupError:
        return True
    except PermissionError:
        if process.poll() is None:
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                raise PermissionError(1, 'killpg refused for a live worker group') from None
        return True
    return False


def reap_worker_group(process, registry=None):
    """Stop the owned worker group and its recorded Worlds, even across sessions/cache roots."""
    try:
        if _group_gone(process, signal.SIGTERM):
            return
        deadline = time.monotonic() + .5
        while time.monotonic() < deadline:
            process.poll()
            if _group_gone(process, 0):
                return
            time.sleep(.01)
        _group_gone(process, signal.SIGKILL)
    finally:
        if registry is not None:
            e2e_processes.reap_worlds(registry)


def _runner_terminate(signum, frame):
    raise SystemExit(128 + signum)


def preflight_failure(message, jobs, save, started):
    elapsed = time.monotonic() - started
    detail = framework.measurements([], {}, {}, jobs=jobs, elapsed=elapsed, selection=[],
                                    discovery_seconds=DISCOVERY_SECONDS,
                                    preflight_seconds=max(0., elapsed - DISCOVERY_SECONDS))
    detail.update(metadata_errors=[message], failed_units=[], tests={}, requirements={}, units=0)
    persist_record(detail, save)
    print(json.dumps(detail, indent=1), flush=True)
    return 1

@runner_resources.with_process_custody
def run(jobs: int, suites: list[str], save: Path | None, keep: bool,
        wanted: set[str] = frozenset(STAGE_NAMES), modules: dict[str, set[str]] | None = None,
        part: tuple[int, int] = (1, 1), profile: str = 'ci', *,
        record_coverage: bool = False, affected_base: str | None = None, enforce_budgets: bool = False,
        include_ci_only: bool = False) -> int:
    """Run the suites' units in the wanted stages; with `modules` ({suite: module names}), only those."""
    global _CURRENT_DISCOVERY
    explicit_modules = modules is not None
    recording_started = time.monotonic() if record_coverage else None
    _CURRENT_DISCOVERY = None
    timings = json.loads(TIMINGS.read_text()) if TIMINGS.is_file() else {}
    preflight_started = time.monotonic()
    try:
        discovered, stages, layers, catalogue, metadata_errors = metadata()
        debt_path = ROOT/'scripts/test-budget-debt-0850.json'
        budget_debt = framework.decode_json(debt_path.read_text())
        ci_only = ci_only_modules()
        policy = budget_policy() if enforce_budgets else None
    except (ValueError, OSError, KeyError, TypeError) as error:
        return preflight_failure(str(error), jobs, save, preflight_started)
    preflight_seconds = time.monotonic() - preflight_started - DISCOVERY_SECONDS
    stage_inventory = select_test_stages(discovered, stages, wanted)
    exact_names = {module for module, cases in discovered.items()
                   if any(record.get('stage') == 'performance' for record in cases.values())}
    _CURRENT_DISCOVERY = {suite: {module.split(':', 1)[1]: [key.split(':', 1)[1] for key in cases]
                                 for module, cases in stage_inventory.items() if module.startswith(suite + ':')}
                          for suite in SUITES}
    eligible = framework.select_layers(layers, profile)
    metadata_errors = list(metadata_errors) + [f'test-ci-only.json: no such test module: {name}'
                                               for name in sorted(set(ci_only) - set(layers))]
    for error in metadata_errors:
        print('METADATA: ' + error, flush=True)
    if modules is not None:
        unknown = sorted(f"{suite}:{module}" for suite in suites for module in modules[suite] - set(discover(suite)))
        if unknown:
            return preflight_failure('no such test module: ' + ', '.join(unknown), jobs, save, preflight_started)
        contradictory = sorted(f'{suite}:{module}' for suite in suites for module in modules[suite]
                               if layers.get(f'{suite}:{module}') == 'soak' and profile != 'soak')
        if contradictory:
            return preflight_failure('explicit soak module requires --profile soak: ' + ', '.join(contradictory),
                                     jobs, save, preflight_started)
    # Invalid layer/stage declarations fail preflight and never execute a body.
    runnable = {key for key in eligible if layers[key] in framework.STAGES and stages.get(key) in framework.STAGES[layers[key]]}
    for suite in _CURRENT_DISCOVERY:
        _CURRENT_DISCOVERY[suite] = {m: names for m, names in _CURRENT_DISCOVERY[suite].items() if suite + ':' + m in runnable}
    if affected_base is not None:
        from test_affected import affected
        sources = {key: (SUITES[suite] / (('tests/' if suite == 'root' else '') +
                                        name.replace('.', '/') + '.py')).relative_to(ROOT).as_posix()
                   for key in runnable & discovered.keys() for suite, name in [key.split(':', 1)]}
        selected, full_reasons = affected(ROOT, affected_base, sources)
        for reason in full_reasons:
            print('AFFECTED FULL RUN: ' + reason, flush=True)
        for module, reasons in sorted(selected.items()):
            print('AFFECTED ' + module + ': ' + '; '.join(reasons), flush=True)
        if not selected:
            print('AFFECTED: no test modules selected (no recorded dependencies changed)', flush=True)
        modules = {suite: {key.split(':', 1)[1] for key in selected if key.startswith(suite + ':')}
                   for suite in suites}
    # T-FAST: a full, stage or affected run leaves the CI-only modules to CI (named --module runs keep them;
    # CI passes --include-ci-only). Coverage reports their checks as not selected, never as passing.
    if not include_ci_only and not explicit_modules and not record_coverage:
        if modules is None:
            modules = {suite: set(discover(suite)) for suite in suites}
        left = sorted(f'{suite}:{module}' for suite in suites for module in modules[suite]
                      if f'{suite}:{module}' in ci_only and stages.get(f'{suite}:{module}') in wanted)
        for name in left:
            suite, module = name.split(':', 1)
            modules[suite].discard(module)
            print(f'CI-ONLY (not run locally; CI runs it, or name it with --module): {name}: {ci_only[name]}', flush=True)
    queue = sorted(((seconds, suite, name, names) for suite in suites
                    for seconds, name, names in units(suite, timings, None if modules is None else modules[suite],
                                                     exact_names=exact_names)),
                   reverse=True)
    expected_fragments = {}
    for _, suite, name, names in queue:
        expected_fragments.setdefault(suite + ':' + name.split('#')[0], []).append(name)
    if part != (1, 1):
        queue = shard(queue, *part)
    queue = campaigns_first(queue)
    selection = sorted(f'{suite}:{module}' for suite in suites for module in
                       (modules[suite] if modules is not None else discover(suite))
                       if f'{suite}:{module}' in runnable and f'{suite}:{module}' in stage_inventory)
    base = Path(tempfile.mkdtemp(prefix="pt", dir="/private/tmp" if sys.platform == "darwin" else None))
    recorder = None
    if record_coverage:
        from test_affected import CoverageRecorder, git
        try:
            recording_commit = git(ROOT, 'rev-parse', 'HEAD').strip()
            recorder = CoverageRecorder(ROOT, base, selection)
        except (ImportError, OSError, subprocess.CalledProcessError) as error:
            return preflight_failure('cannot record coverage: ' + str(error), jobs, save, preflight_started)
    running, results, started = {}, [], time.monotonic()
    environment = worker_environment()
    custody_marker = environment['COCOLO_TEST_CUSTODY']
    process_leaks = []
    # A soak module may use its whole layer budget (decision 175: release-gate replays run under --profile soak).
    default_timeout = max(UNIT_SECONDS, framework.BUDGETS['soak']) if profile == 'soak' else UNIT_SECONDS
    worker_timeout = float(os.environ.get('COCOLO_WORKER_TIMEOUT', default_timeout))
    timed_out_workers = set()
    counter, total, reported = 0, len(queue), time.monotonic()
    previous_term = signal.signal(signal.SIGTERM, _runner_terminate)
    try:
        while queue or running:
            while queue and can_launch(queue[0][1] + ':' + queue[0][2],
                                      [entry[0] + ':' + entry[1] for entry in running.values()], jobs):
                expected, suite, name, names = queue.pop(0)
                counter += 1
                # Short: Unix socket paths built under it must stay under the platform limit.
                folder = base / str(counter)
                folder.mkdir()
                log = folder.with_suffix(".log")
                handle = log.open("wb")
                command = (recorder.command(folder, names) if recorder is not None else
                           [sys.executable, "-B", "-c", _RUNNER, *names])
                process = subprocess.Popen(
                    command, cwd=SUITES[suite],
                    env={**environment, **EXTRA_ENV.get(suite, {}), "TMPDIR": str(folder),
                         **shared_pycache_environment(base / 'pyc', suite, name.split('#')[0]),
                         "COCOLO_TEST_STAGE": stage_of(suite, name, stages),
                         "COCOLO_TEST_LAYER": layers[f'{suite}:{name.split("#")[0]}'],
                         "COCOLO_TEST_MODULE": f'{suite}:{name.split("#")[0]}',
                         "COCOLO_TEST_UNIT_TOKEN": str(counter),
                         "COCOLO_WORKER_TIMEOUT": str(worker_timeout),
                         "COCOLO_TEST_RUN_FOLDER": str(base), "COCOLO_TEST_PROFILE": profile, "HYPOTHESIS_STORAGE_DIRECTORY": str(folder / 'hypothesis'),
                         "COCOLO_TEST_RESULTS": str(folder.with_suffix('.results.json')),
                         "COCOLO_E2E_REGISTRY": str(folder / 'e2e-worlds')},
                    stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)
                running[process] = (suite, name, names, log, handle, time.monotonic(), folder)
            time.sleep(0.05)
            if time.monotonic() - reported >= PROGRESS_SECONDS:
                # A passing run otherwise prints nothing until the end, which looks like a hang.
                reported = time.monotonic()
                now = ", ".join(f"{entry[0]}:{entry[1]} {reported - entry[5]:.0f}s"
                                for entry in sorted(running.values(), key=lambda e: e[5]))
                print(f"[{reported - started:.0f}s] {len(results)}/{total} units done, "
                      f"{sum(1 for r in results if r['returncode'] != 0)} failed; running: {now}", flush=True)
            for process, entry in running.items():
                if process.poll() is None and time.monotonic() - entry[5] > worker_timeout + .1:
                    timed_out_workers.add(process.pid)
                    reap_worker_group(process, entry[6] / 'e2e-worlds')  # Includes detached World hosts.
                    entry[4].write(f"\nTIMED OUT {entry[0]}:{entry[1]} after {worker_timeout:g}s; owned process group reaped\n".encode())
                    entry[4].flush()
            for process in [p for p in running if p.poll() is not None]:
                suite, name, names, log, handle, began, folder = running.pop(process)
                reap_worker_group(process, folder / 'e2e-worlds')
                process_leaks.extend(runner_resources.reap_marked_processes(custody_marker, folder.name))
                handle.close()
                output = log.read_text(errors="replace")
                result_file = folder.with_suffix('.results.json')
                try:
                    record = framework.decode_json(result_file.read_text())
                    if not isinstance(record['tests'], int) or not isinstance(record['outcomes'], dict) or not isinstance(record['violations'], list):
                        raise ValueError('invalid worker result')
                    returncode = process.returncode
                except (OSError, ValueError, KeyError, TypeError):
                    record = {'tests': 0, 'outcomes': {}, 'violations': []}
                    returncode = process.returncode or 1
                ran = record['tests']
                outcome = _RESULT.findall(output)
                results.append({"suite": suite, "unit": name, "names": names, "seconds": time.monotonic() - began,
                                "returncode": returncode, "tests": ran,
                                "summary": outcome[-1][1] if outcome else "", "log": str(log),
                                "timed_out": process.pid in timed_out_workers or (time.monotonic() - began >= worker_timeout and not result_file.exists()),
                                "log_tail": "\n".join(output.splitlines()[-80:]),
                                "outcomes": {suite + ':' + key: value for key, value in record['outcomes'].items()},
                                "peak_rss_bytes": record.get('peak_rss_bytes'),
                                "violations": record['violations']})
                if returncode != 0:
                    timed_out = results[-1]['timed_out']
                    tail = "\n".join(output.strip().splitlines()[-(80 if timed_out else 25):])
                    print(f"FAILED {suite}:{name} (exit {returncode}) -> {log}\n{tail}\n", flush=True)
                if recorder is not None:
                    if returncode != 0:
                        # A module failing under coverage (e.g. it checks that a child loads no sqlite) may
                        # record too few files: it is selected on every Python change (review MED-2).
                        recorder.opaque.add(suite + ':' + name.split('#')[0])
                    try:
                        recorder.collect(folder, suite + ':' + name.split('#')[0])
                    except (OSError, ValueError, recorder.coverage.exceptions.CoverageException) as error:
                        metadata_errors.append(f'coverage collection failed for {suite}:{name}: {error}')
                if not keep:
                    shutil.rmtree(folder, ignore_errors=True)
    except BaseException as error:
        detail = framework.measurements(results, layers, stages, jobs=jobs, elapsed=time.monotonic() - started,
                                        selection=selection, expected_fragments=expected_fragments)
        detail['metadata_errors'] = ['runner interrupted: ' + type(error).__name__]
        detail['pending_workers'] = [{'suite': e[0], 'unit': e[1], 'log': str(e[3])} for e in running.values()]
        persist_record(detail, save)
        raise
    finally:
        try:
            for process, entry in running.items():
                reap_worker_group(process, entry[6] / 'e2e-worlds')
                process.wait(timeout=2)
                entry[4].close()
        finally:
            try:
                process_leaks.extend(runner_resources.reap_marked_processes(custody_marker))
            finally:
                signal.signal(signal.SIGTERM, previous_term)
    elapsed = time.monotonic() - started
    recording_seconds = None
    if recorder is not None:
        recording_seconds = time.monotonic() - recording_started
        if not metadata_errors:
            try:
                destination = recorder.write(recording_commit, recording_seconds)
                print('COVERAGE MAP: ' + str(destination), flush=True)
            except (OSError, ValueError) as error:
                metadata_errors.append('cannot write coverage map: ' + str(error))
        print(f'COVERAGE RECORDING: {recording_seconds:.3f} seconds (including preflight)', flush=True)
    detail = framework.measurements(results, layers, stages, jobs=jobs, elapsed=elapsed, selection=selection, part=part,
                                    profile=profile, catalogue=catalogue,
                                    budget_debt=budget_debt, discovery_seconds=DISCOVERY_SECONDS, preflight_seconds=preflight_seconds,
                                    budget_policy=policy,
                                    expected_fragments=expected_fragments,
                                    origin='ci' if os.environ.get('GITHUB_ACTIONS') == 'true' else 'local')
    detail['profile'], detail['metadata_errors'] = profile, metadata_errors
    detail['process_leaks'] = process_leaks
    if recording_seconds is not None:
        detail['recording_seconds'] = recording_seconds
    outcomes = {key: value for row in results for key, value in row['outcomes'].items()}
    detail['requirements'] = framework.coverage(catalogue, outcomes)
    detail.update(framework.evidence_summary(catalogue, detail['requirements']))
    requirement_failures = [key for key, value in detail['requirements'].items() if value == 'failed' and
                            any(name in outcomes for name in catalogue[key]['checks'])]
    if include_ci_only:  # a CI run (API3-R1): a marked proof that skipped here fails this run on its platform
        for key, bad in sorted(framework.ci_proof_failures(catalogue, outcomes, platform.system()).items()):
            print(f'CI PROOF NOT PASSED (fails this CI run): {key} must pass on {platform.system()}: {bad}', flush=True)
            requirement_failures.append(key)
    for entry in detail['budget_warnings']:
        print(f'BUDGET DEBT: {entry["module"]} ceiling={entry["ceiling"]:.3f}s '
              f'{entry["status"]} seconds={entry["seconds"]}', flush=True)
    for name in detail['debt_retirable_local']:
        print(f'LOOKS RETIRABLE (local run, not evidence; retire only from a CI run): {name} is within its layer budget here', flush=True)
    for name in detail['debt_retirement_required']:
        print(f'RETIRE BUDGET DEBT: {name} is now within its layer budget', flush=True)
    detail['budgets_enforced'] = enforce_budgets
    # Owner 2026-12-03: local budgets are report-only; only an enforcing (CI) run fails on them.
    blocking_budgets = detail['budget_failures'] if enforce_budgets else []
    label = 'OVER BUDGET' if enforce_budgets else 'OVER BUDGET (report-only)'
    for entry in detail['budget_failures']:
        print(f'{label}: {entry["module"]} {entry["stage"]}/{entry["layer"]} '
              f'{entry["seconds"]:.3f}s > {entry.get("limit", entry["budget"]):.3f}s ({entry["fragments"]} fragments)', flush=True)
    for entry in detail['budget_over_limit']:
        if entry not in detail['budget_failures']:
            print(f'OVER CI LIMIT (reported; fails if over again next CI run): {entry["module"]} '
                  f'{entry["seconds"]:.3f}s > {entry["limit"]:.3f}s', flush=True)
    measured = dict(timings)
    for item in results:
        if "#" not in item["unit"]:
            measured[f"{item['suite']}:{item['unit']}"] = round(item["seconds"], 2)
        else:  # Spread a group's time over its tests, for the next split.
            for test in item["names"]:
                measured[f"{item['suite']}:{test}"] = round(item["seconds"] / len(item["names"]), 2)
            module = item["unit"].split("#")[0]
            measured[f"{item['suite']}:{module}"] = round(sum(
                r["seconds"] for r in results if r["unit"].split("#")[0] == module and r["suite"] == item["suite"]), 2)
    if save is not None:
        save.write_text(json.dumps(measured, indent=1, sort_keys=True) + "\n")
    persist_record(detail, save)
    failed = [r for r in results if r["returncode"] != 0]
    totals = {suite: sum(r["tests"] for r in results if r["suite"] == suite) for suite in suites}
    print(json.dumps({"elapsed_seconds": round(elapsed, 1), "jobs": jobs, "stages": sorted(wanted),
                      "job_seconds": round(detail['job_seconds'], 3), "over_budget": detail['over_budget'],
                      "budget_failures": detail['budget_failures'], "budget_warnings": detail['budget_warnings'],
                      "budgets_enforced": enforce_budgets,
                      "debt_retirement_required": detail['debt_retirement_required'],
                      "debt_retirable_local": detail['debt_retirable_local'],
                      "discovery_seconds": DISCOVERY_SECONDS, "preflight_seconds": preflight_seconds,
                      "metadata_errors": metadata_errors, "partial": detail['partial'], "profile": profile,
                      "requirement_failures": requirement_failures,
                      **framework.evidence_summary(catalogue, detail['requirements']),
                      "units": len(results),
                      "tests": totals, "failed_units": [f"{r['suite']}:{r['unit']}" for r in failed],
                      "slowest_units": [(f"{r['suite']}:{r['unit']}", round(r["seconds"], 1))
                                        for r in sorted(results, key=lambda r: -r["seconds"])[:8]],
                      "logs": str(base)}, indent=1))
    if not failed and not keep and not metadata_errors and not blocking_budgets and not requirement_failures:
        shutil.rmtree(base, ignore_errors=True)
    for state in ('no_evidence', 'only_skipped', 'partly_skipped'):
        ids = detail[state + '_requirement_ids']
        if state == 'partly_skipped' and not ids:
            continue
        print(f'{state} requirements ({len(ids)}): ' + ', '.join(ids), flush=True)
    # A module now under its budget is a note to shrink the debt file, not a failed run (decision 126.3).
    return 1 if failed or metadata_errors or blocking_budgets or requirement_failures else 0


def main(argv: list[str] | None = None) -> int:
    global REVIEW_BASE
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--jobs', type=int, help='workers; default min(cpu-2, available RAM / worker RSS)')
    parser.add_argument('--worker-rss-mib', type=int, default=runner_resources.DEFAULT_WORKER_RSS_MIB,
                        help='measured per-worker memory reservation in MiB (default: %(default)s)')
    parser.add_argument('--ignore-memory-check', '--ignore-swap', action='store_true',
                        help='CI override for memory admission (--ignore-swap is a compatibility alias)')
    parser.add_argument("--suite", action="append", choices=sorted(SUITES))
    parser.add_argument("--stage", action="append", choices=STAGE_NAMES, help="run only these stages")
    parser.add_argument("--save-timings", type=Path, help="write this run's measurements here")
    parser.add_argument("--keep", action="store_true", help="keep every unit's folder and log")
    parser.add_argument('--profile', choices=('dev', 'ci', 'soak'), action='append')
    parser.add_argument('--invocation-id', help='shared identity for every shard/stage in one run')
    parser.add_argument('--base', help='accepted for CI compatibility; unused')
    dependency_mode = parser.add_mutually_exclusive_group()
    dependency_mode.add_argument('--record-coverage', action='store_true', help='record executed-file dependencies in a full run')
    dependency_mode.add_argument('--affected', metavar='BASE', help='run tests affected by changes since BASE, or all when uncertain')
    parser.add_argument('--requirement-gate', nargs='+', type=Path, help='combine all stages and enforce every requirement')
    parser.add_argument('--lifecycle-evidence', nargs='+', type=Path,
                        help='with --requirement-gate: lifecycle reports from the same COCOLO_TEST_RUN_ID')
    parser.add_argument('--release', action='store_true', help='with --requirement-gate: require evidence for every active requirement; planned also blocks')
    parser.add_argument('--budget-history', type=Path, help='with --requirement-gate: the previous CI run\'s over-limit list '
                        '(scripts/budget_history.py; a missing file fails)')
    parser.add_argument('--budget-records', nargs='+', type=Path,
                        help='with --requirement-gate: every enforced run record (all platforms and profiles) for the '
                             'budget history; default: the requirement-gate records')
    parser.add_argument('--budget-history-out', type=Path, help='with --requirement-gate: write this run\'s over-limit list here')
    parser.add_argument('--suite-target', action='store_true',
                        help='with --requirement-gate: fail when total job seconds exceed suite_job_seconds_target (weekly CI check)')
    parser.add_argument('--budgets-only', action='store_true', help='only check complete shard budgets; final requirement gate remains mandatory')
    parser.add_argument('--combine-timings', nargs='+', type=Path, help='combine complete disjoint shard .run.json files')
    parser.add_argument('--include-ci-only', action='store_true',
                        help='also run the modules in scripts/test-ci-only.json (CI); local runs leave them to CI')
    parser.add_argument('--enforce-budgets', action='store_true',
                        help='fail the run on an over-budget module (CI); local runs only report them '
                             '(also COCOLO_ENFORCE_BUDGETS=1)')
    parser.add_argument("--shard", type=parse_shard, default=(1, 1), metavar="K/N",
                        help="run only shard K of N, balanced by recorded time (CI)")
    parser.add_argument("--module", action="append", metavar="SUITE:MODULE",
                        help="run only this test module (repeatable), for example codex:tests.test_bridge")
    args = parser.parse_args(argv)
    REVIEW_BASE = args.base
    enforce_budgets = args.enforce_budgets or os.environ.get('COCOLO_ENFORCE_BUDGETS') == '1'
    if args.invocation_id:
        os.environ['COCOLO_TEST_RUN_ID'] = args.invocation_id
    if args.profile and len(args.profile) != 1:
        parser.error('conflicting profile selectors; choose one explicit profile')
    args.profile = args.profile[0] if args.profile else 'ci'
    if args.record_coverage or args.affected is not None:
        if (args.module or args.suite or args.stage or args.shard != (1, 1) or args.profile != 'ci'
                or args.requirement_gate or args.combine_timings):
            parser.error('--record-coverage/--affected require an unfiltered, unsharded ci-profile run')
    if args.requirement_gate:
        try:
            records = [framework.decode_json(path.read_text()) for path in args.requirement_gate]
        except (OSError, ValueError) as error:
            print(str(error), file=sys.stderr)
            return 1
        # A failed-jobs rerun downloads a mixture of invocation attempts. Refuse before any budget/gate work.
        invocations = {record.get('invocation_id') for record in records}
        if len(invocations) != 1 or None in invocations or '' in invocations:
            print('mixed or missing invocation identity: rerun the whole workflow (Re-run all jobs).', file=sys.stderr)
            return 1
        # T-FAST: two-strike budget rule across consecutive CI runs, and the weekly total-suite check.
        try:
            budget_records = ([framework.decode_json(path.read_text()) for path in args.budget_records]
                              if args.budget_records else records)
            previous = []
            if args.budget_history is not None:  # review r1 finding 1: never an empty history by accident
                history = framework.decode_json(args.budget_history.read_text())
                previous = history['over_limit']
                print(f'BUDGET HISTORY: {history.get("source", "unknown source")}', flush=True)
            current, strikes = framework.budget_strikes(budget_records, previous)
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f'budget history: {error}', file=sys.stderr)
            return 1
        if args.budget_history_out is not None:
            args.budget_history_out.write_text(json.dumps({'over_limit': current}, indent=1) + '\n')
        for name in current:
            print(('OVER CI LIMIT TWICE (fails): ' if name in strikes else
                   'OVER CI LIMIT (reported; fails if over again next CI run): ') + name, flush=True)
        total = sum(record.get('job_seconds', 0.) for record in records)
        target = framework.decode_json((ROOT / 'scripts' / 'test-budget-policy.json').read_text())['suite_job_seconds_target']
        print(f'SUITE JOB SECONDS: {total:.0f} (target {target:.0f}{", checked" if args.suite_target else ", reported"})', flush=True)
        suite_over = args.suite_target and total > target
        try:
            options = {'lifecycle_reports': [framework.decode_json(path.read_text()) for path in args.lifecycle_evidence]} if args.lifecycle_evidence else {}
            report = framework.combine_run_records(records, release=args.release, **options)
        except (ValueError, OSError, KeyError, TypeError) as error:
            print(str(error), file=sys.stderr)
            return 1
        print(json.dumps(report, indent=1))
        if strikes or suite_over:
            return 1
        # Owner 977: neither absent evidence nor a skip is described as proof.
        for state in ('no_evidence', 'only_skipped', 'partly_skipped'):
            ids = sorted(key for key, value in report.get('requirements', {}).items() if value == state)
            if state == 'partly_skipped' and not ids:
                continue
            print(f'{state} requirements ({len(ids)}): ' + ', '.join(ids), flush=True)
        for key in ('awaiting_soak', 'planned'):
            if report.get(key):
                print(f'Requirements {key.replace("_", " ")} ({len(report[key])}): ' + ', '.join(report[key]), flush=True)
        return int(not report.get('requirements') or any(
            value not in ('demonstrated', 'no_evidence', 'only_skipped', 'partly_skipped', 'awaiting_soak', 'planned', 'retired', 'superseded', 'deferred')
            or args.release and value in ('no_evidence', 'only_skipped', 'partly_skipped', 'planned')
            for value in report['requirements'].values()))
    if args.combine_timings:
        report = framework.combine_measurements([framework.decode_json(path.read_text()) for path in args.combine_timings])
        print(json.dumps(report, indent=1))
        for entry in report['budget_failures']:
            print(f'{"OVER BUDGET" if enforce_budgets else "OVER BUDGET (report-only)"}: {entry["module"]} '
                  f'{entry["seconds"]:.3f}s > {entry["budget"]:.3f}s', flush=True)
        return 1 if (enforce_budgets and report['budget_failures']) or report['metadata_errors'] or any(row['returncode'] for row in report['workers']) or (not args.budgets_only and any(value not in ('demonstrated', 'no_evidence', 'only_skipped', 'partly_skipped', 'planned', 'retired', 'superseded', 'deferred') for value in report['requirements'].values())) else 0
    if args.worker_rss_mib < 1:
        parser.error('--worker-rss-mib must be positive')
    if args.jobs is None:
        try:
            available = runner_resources.available_memory()
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            available = args.worker_rss_mib * runner_resources.MIB
            print('Cannot inspect available memory; defaulting to one worker.', file=sys.stderr)
        args.jobs = runner_resources.default_jobs(os.cpu_count(), available, args.worker_rss_mib * runner_resources.MIB)
    if args.jobs < 1:
        parser.error('--jobs must be positive')
    try:
        runner_resources.check_heavy_run(not args.module, args.ignore_memory_check or os.environ.get('GITHUB_ACTIONS') == 'true')
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    suites = args.suite or sorted(SUITES)
    modules = None
    if args.module:
        if args.suite or args.stage:
            parser.error("--module names its own suite and runs whatever its stage; do not combine it with --suite or --stage")
        modules = {suite: set() for suite in SUITES}
        for item in args.module:
            suite, _, module = item.partition(":")
            if suite not in SUITES or not module:
                parser.error(f"--module wants SUITE:MODULE, got {item!r}")
            modules[suite].add(module)
        suites = [suite for suite in suites if modules[suite]]
    options = {'record_coverage': True} if args.record_coverage else {}
    if enforce_budgets:
        options['enforce_budgets'] = True
    if args.include_ci_only:
        options['include_ci_only'] = True
    if args.affected is not None:
        options['affected_base'] = args.affected
    return run(args.jobs, suites, args.save_timings, args.keep, set(args.stage or ORDINARY_STAGES), modules, args.shard, args.profile,
               **options)


if __name__ == "__main__":
    sys.exit(main())
