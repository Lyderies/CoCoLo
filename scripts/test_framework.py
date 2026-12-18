"""Test-only metadata, coverage and timing policy (TF-1..9, TF-16, TF-18)."""
from __future__ import annotations

import ast
import hashlib
import json
import math
from pathlib import Path
import platform
import re
import unittest
import uuid

BUDGETS = {'unit': 5., 'component': 30., 'crash': 60., 'scenario': 60., 'soak': 900.}
STAGES = {'unit': {'unit'}, 'component': {'integration'}, 'crash': {'integration'},
          'scenario': {'integration', 'e2e'}, 'soak': {'integration', 'e2e'}}
REQUIREMENT_STATES = {'active', 'planned', 'retired', 'superseded', 'deferred'}
CI_PROOF_PLATFORMS = {'Linux', 'Darwin'}  # platform.system() names; see ci_proof_failures (API3-R1)
META_PREFIXES = ('TF-', 'TESTSPEED', 'S13C-', 'E2EREAL-', 'GEN-', 'TFAST')


def performance(function):
    """Keep elapsed-time proof out of ordinary correctness runs (owner 977)."""
    function.__test_stage__ = 'performance'
    return function


def source_status(statement):
    match = re.search(r'<!-- requirement-status: ([a-z_]+) -->', statement)
    return match[1] if match else 'active'


def requirements(*ids, why_not_scenario=''):
    def declare(function):
        function.__requirements__ = tuple(ids)
        function.__why_not_scenario__ = why_not_scenario
        return function
    return declare


def decode_json(text):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'duplicate JSON key: {key}')
            result[key] = value
        return result
    return json.loads(text, object_pairs_hook=unique)




def describe_test(test):
    method = getattr(type(test), test._testMethodName)
    ids = getattr(method, '__requirements__', getattr(type(test), '__requirements__', ()))
    rationale = getattr(method, '__why_not_scenario__', None) or getattr(type(test), '__why_not_scenario__', '') or ''
    record = {'requirements': list(ids), 'rationale': rationale}
    if getattr(method, '__test_stage__', None):
        record['stage'] = method.__test_stage__
    return record


def inventory_suite(suite, layers=None):
    """Called only inside a suite's discovery child, honoring its load_tests hooks."""
    found = {}
    def walk(tests):
        for test in tests:
            if isinstance(test, unittest.TestSuite):
                walk(test)
            elif type(test).__name__ == '_FailedTest':
                name = test._testMethodName
                found.setdefault(f'{suite}:{name}', {})[f'{suite}:{test.id()}'] = {'import_error': True}
            else:
                name = type(test).__module__
                key = f'{suite}:{test.id()}'
                module = found.setdefault(f'{suite}:{name}', {})
                if key in module:
                    raise ValueError(f'duplicate discovered test: {key}')
                module[key] = describe_test(test)
    from test_profiles import activate
    from test_worker import Guard
    activate()
    guard = Guard('unit', 'discovery')
    guard.install()
    guard.layer = 'scenario'
    class Loader(unittest.TestLoader):
        def _get_module_from_name(self, name):
            guard.module = suite + ':' + name
            guard.layer = (layers or {}).get(guard.module, 'component')
            return super()._get_module_from_name(name)

        def loadTestsFromModule(self, module, *args, **kwargs):
            guard.module = suite + ':' + module.__name__
            guard.layer = (layers or {}).get(guard.module, 'component')
            return super().loadTestsFromModule(module, *args, **kwargs)
    top = '.' if Path('tests/__init__.py').exists() else 'tests'
    walk(Loader().discover('tests', top_level_dir=top))
    for violation in guard.violations:
        name = violation['module']
        found.setdefault(name, {})[name + '.__import_guard__'] = {'import_error': True}
    return found




def validate_metadata(*, inventory, stages, layers, catalogue):
    errors = []
    tests = {key: value for module in inventory.values() for key, value in module.items()}
    for title, mapping in [('stage', stages), ('layer', layers)]:
        for key in sorted(set(inventory) - set(mapping)):
            errors.append(f'{key}: missing {title}')
        for key in sorted(set(mapping) - set(inventory)):
            errors.append(f'{key}: stale {title}')
    for module, cases in inventory.items():
        layer = layers.get(module)
        if layer not in STAGES:
            errors.append(f'{module}: unknown layer {layer!r}')
        elif stages.get(module) not in STAGES[layer]:
            errors.append(f'{module}: incompatible stage/layer {stages.get(module)}/{layer}')
        for name, record in cases.items():
            if record.get('import_error'):
                errors.append(f'{name}: test import failed')
                continue
            if record.get('stage') not in (None, 'performance'):
                errors.append(f'{name}: unknown test stage {record["stage"]!r}')
            ids = record['requirements']
            for requirement in ids:
                if not isinstance(requirement, str) or not re.fullmatch(r'[A-Z][A-Za-z0-9_.-]*', requirement) or requirement not in catalogue:
                    errors.append(f'{name}: unknown requirement {requirement!r}')
                elif name not in catalogue[requirement]['checks']:
                    errors.append(f'{name}: {requirement} does not list its check')
            if layer != 'unit' and not (record.get('rationale') or '').strip() and ids:
                errors.append(f'{name}: why_not_scenario missing')
    for requirement, row in catalogue.items():
        if row.get('active') is False:
            errors.append(requirement + ': requirement cannot be marked inactive')
        if not row.get('statement', '').strip() or not row.get('source', '').strip():
            errors.append(f'{requirement}: requirement has no statement or source')
        if row.get('status', 'active') not in REQUIREMENT_STATES:
            errors.append(f'{requirement}: unknown requirement status {row["status"]!r}')
        elif row.get('status') in ('planned', 'retired') and (row.get('checks') or row.get('lifecycle_checks')):
            errors.append(f'{requirement}: {row["status"]} requirement lists checks; checks must belong to an active requirement')
        if len(row.get('checks', [])) != len(set(row.get('checks', []))):
            errors.append(f'{requirement}: duplicate check')
        if 'ci_proof_platform' in row and (row['ci_proof_platform'] not in CI_PROOF_PLATFORMS or not row.get('checks')
                                           or row.get('status', 'active') != 'active'):
            errors.append(f'{requirement}: ci_proof_platform must be one of {sorted(CI_PROOF_PLATFORMS)} on an active '
                          'requirement with unittest checks')
        for name in row.get('performance_checks', []):
            if name not in row['checks'] or tests.get(name, {}).get('stage') != 'performance':
                errors.append(f'{requirement}: unmarked performance check {name}')
        for name in row.get('checks', []):
            if name not in tests or requirement not in tests[name].get('requirements', []):
                errors.append(f'{requirement}: missing or unlinked check {name}')
    return errors


def coverage(catalogue, outcomes):
    result = {}
    for requirement, row in catalogue.items():
        if row.get('status', 'active') != 'active':
            result[requirement] = row['status']
            continue
        # Lifecycle links are alternate proofs for requirements with no unittest proof.
        # Merely declaring one is never execution evidence.
        checks = (row['checks'] + [name for name in row.get('lifecycle_checks', []) if name in outcomes]
                  if row['checks'] else row.get('lifecycle_checks', []))
        states = [outcomes.get(name, 'not_run') for name in checks]
        result[requirement] = ('no_evidence' if not states else
                               'failed' if any(s not in ('passed', 'not_run', 'skipped') for s in states) else
                               'no_evidence' if 'not_run' in states else
                               ('partly_skipped' if 'passed' in states else 'only_skipped') if 'skipped' in states else 'demonstrated')
    return result


def ci_proof_failures(catalogue, outcomes, system):
    """API3-R1: a requirement marked `ci_proof_platform` must PASS, not skip, in a CI run on that platform.

    For one CI run on `system` (platform.system()), returns {requirement: {check: outcome}} for every marked active
    requirement with a check that ran here and did not pass. Checks that did not run here (another shard) are left to
    the requirement gate (combine_run_records). Other platforms and local runs keep reporting skips (decision 126.2)."""
    result = {}
    for requirement, row in catalogue.items():
        if row.get('status', 'active') != 'active' or row.get('ci_proof_platform') != system:
            continue
        bad = {name: outcomes[name] for name in row['checks'] if outcomes.get(name, 'passed') != 'passed'}
        if bad:
            result[requirement] = bad
    return result


def evidence_summary(catalogue, result):
    summary = {}
    for state in ('no_evidence', 'only_skipped', 'partly_skipped'):
        ids = sorted(name for name, value in result.items() if value == state)
        summary[state + '_requirement_ids'] = ids
        summary[state + '_requirement_count'] = len(ids)
    for group, meta in (('product', False), ('meta', True)):
        values = {name: state for name, state in result.items()
                  if name.startswith(META_PREFIXES) == meta}
        summary[group + '_requirements'] = values
        summary[group + '_requirement_counts'] = {state: sum(v == state for v in values.values())
                                                  for state in sorted(set(values.values()))}
    return summary


def check_layer(name, layers):
    """Layer of the module a check belongs to (longest 'suite:module' prefix), or None for a registry-only name."""
    best = max((key for key in layers if name == key or name.startswith(key + '.')), key=len, default=None)
    return layers.get(best)


def profile_coverage(catalogue, outcomes, layers, profile):
    """Decision 420: judge each check only in the run profile that selects its layer.

    ci/dev profile: soak-layer checks are not judged; a requirement whose judged checks all passed but which still has
    soak checks is 'awaiting_soak' (visible, never a pass). soak profile: only soak-linked checks are judged and
    requirements with no soak link are left out. A requirement marked planned is 'planned' in every profile."""
    result = {}
    for requirement, row in catalogue.items():
        if row.get('status', 'active') != 'active':
            result[requirement] = row['status']
            continue
        soak = [n for n in row['checks'] if check_layer(n, layers) == 'soak']
        ordinary = [n for n in row['checks'] if n not in soak]
        if profile == 'soak':
            if soak:
                result[requirement] = coverage({requirement: {'checks': soak}}, outcomes)[requirement]
            continue
        status = coverage({requirement: {**row, 'checks': ordinary}}, outcomes)[requirement]
        result[requirement] = 'awaiting_soak' if soak and (status == 'demonstrated' or status == 'no_evidence' and not ordinary) else status
    return result


def select_layers(layers, profile):
    if profile not in ('dev', 'ci', 'soak'):
        raise ValueError(f'unknown test profile: {profile}')
    return {key for key, layer in layers.items() if layer != 'soak' or profile == 'soak'}




def measurements(rows, layers, stages, *, jobs, elapsed, selection, part=(1, 1), profile='ci', catalogue=None,
                 budget_debt=None, discovery_seconds=0., preflight_seconds=0., invocation_id=None, expected_fragments=None, origin='ci',
                 budget_policy=None):
    modules = {}
    fragments = {}
    for row in rows:
        if not isinstance(row['seconds'], (int, float)) or not math.isfinite(row['seconds']) or row['seconds'] < 0:
            raise ValueError('worker elapsed time must be finite and nonnegative')
        module = row['suite'] + ':' + row['unit'].split('#')[0]
        modules[module] = modules.get(module, 0.) + row['seconds']
        fragments[module] = fragments.get(module, 0) + 1
    over = [{'module': name, 'seconds': seconds, 'budget': BUDGETS[layers[name]],
             'layer': layers[name], 'stage': stages[name], 'fragments': fragments[name]}
            for name, seconds in sorted(modules.items()) if seconds > BUDGETS[layers[name]]]
    debt = (budget_debt or {}).get('modules', {})
    failures = [row for row in over if row['seconds'] > debt.get(row['module'], row['budget'])]
    over_limit = []
    if budget_policy is not None:
        # T-FAST (CI): the same ceilings times the measured CI factor. One run fails only a module more than
        # fail_once_over x that limit; over the limit in two consecutive CI runs is judged by budget_strikes.
        factor, once = float(budget_policy['ci_factor']), float(budget_policy['fail_once_over'])
        over_limit = [{**row, 'limit': debt.get(row['module'], row['budget']) * factor}
                      for row in over if row['seconds'] > debt.get(row['module'], row['budget']) * factor]
        failures = [row for row in over_limit if row['seconds'] > row['limit'] * once]
    warnings = [{'module': name, 'ceiling': value, 'seconds': modules.get(name),
                 'status': 'measured' if name in modules else 'not_measured'}
                for name, value in sorted(debt.items())]
    supplied_fragments = expected_fragments
    expected_fragments = expected_fragments or {}
    complete = {name for name, units in expected_fragments.items() if units and
                set(units) == {row['unit'] for row in rows if row['suite'] + ':' + row['unit'].split('#')[0] == name and row.get('returncode') == 0 and not row.get('timed_out')} }
    looks_retirable = sorted(name for name in debt if name in complete and name in modules and modules[name] <= BUDGETS[layers[name]]) if part == (1, 1) else []
    # Decision 425: a debt is retired only on CI-runner evidence; a local run may only report that a module looks retirable.
    retirement = looks_retirable if origin == 'ci' else []
    plan = {'expected_fragments': supplied_fragments or {}, 'budget_debt': budget_debt or {}, 'layers': layers, 'stages': stages, 'selection': sorted(selection), 'profile': profile,
            'catalogue': catalogue or {}}
    if budget_policy is not None:
        plan['budget_policy'] = budget_policy
    return {'schema': 1, 'run_id': uuid.uuid4().hex, 'invocation_id': invocation_id or __import__('os').environ.get('COCOLO_TEST_RUN_ID') or uuid.uuid4().hex, 'python': platform.python_version(),
            'platform': platform.system(), 'jobs': jobs, 'elapsed_seconds': elapsed,
            **evidence_summary(catalogue or {}, coverage(catalogue or {}, {
                key: value for row in rows for key, value in row.get('outcomes', {}).items()})),
            'job_seconds': sum(row['seconds'] for row in rows), 'workers': rows, 'modules': modules,
            'budget_failures': failures, 'budget_warnings': warnings, 'debt_retirement_required': retirement,
            'budget_over_limit': over_limit,
            'debt_retirable_local': [] if origin == 'ci' else looks_retirable, 'origin': origin,
            'discovery_seconds': discovery_seconds, 'preflight_seconds': preflight_seconds,
            'over_budget': over, 'partial': part != (1, 1), 'shard': list(part), 'plan': plan,
            'plan_digest': hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()}


def combine_measurements(reports):
    if not reports:
        raise ValueError('no shard reports')
    first = reports[0]
    if not first.get('invocation_id') or any(r.get('invocation_id') != first['invocation_id'] for r in reports):
        raise ValueError('mixed or missing invocation identity: rerun the whole workflow (Re-run all jobs)')
    count = first['shard'][1]
    if len(reports) != count or {r['shard'][0] for r in reports} != set(range(1, count + 1)):
        raise ValueError('missing or repeated shards')
    if any(r['shard'][1] != count or r['plan_digest'] != first['plan_digest'] for r in reports):
        raise ValueError('incompatible shard plans')
    rows = [row for report in reports for row in report['workers']]
    keys = [(row['suite'], row['unit']) for row in rows]
    if len(keys) != len(set(keys)):
        raise ValueError('overlapping shard workers')
    expected = {(name.split(':', 1)[0], unit) for name, units in first['plan'].get('expected_fragments', {}).items() for unit in units}
    if expected and set(keys) != expected:
        raise ValueError('incomplete expected worker fragments')
    test_keys = [(row['suite'], name) for row in rows for name in row['names']]
    if len(test_keys) != len(set(test_keys)):
        raise ValueError('overlapping shard tests')
    result = measurements(rows, first['plan']['layers'], first['plan']['stages'],
                          selection=first['plan']['selection'], jobs=sum(r['jobs'] for r in reports),
                          elapsed=max(r['elapsed_seconds'] for r in reports), profile=first['plan']['profile'],
                          catalogue=first['plan']['catalogue'],
                          budget_debt=first['plan']['budget_debt'], budget_policy=first['plan'].get('budget_policy'),
                          discovery_seconds=sum(r['discovery_seconds'] for r in reports),
                          preflight_seconds=sum(r['preflight_seconds'] for r in reports), invocation_id=first['invocation_id'],
                          expected_fragments=first['plan'].get('expected_fragments'),
                          origin='ci' if all(r.get('origin') == 'ci' for r in reports) else 'local')
    result['metadata_errors'] = sorted({error for report in reports for error in report.get('metadata_errors', [])})
    outcomes = {key: value for row in rows for key, value in row.get('outcomes', {}).items()}
    result['requirements'] = coverage(first['plan']['catalogue'], outcomes)
    result.update(evidence_summary(first['plan']['catalogue'], result['requirements']))
    return result


def budget_strikes(reports, previous):
    """(keys over the CI limit in these records, keys also over it in the previous CI run: they fail).

    Review r1 (findings 2, 3): shard records are first combined per (platform, profile, plan) so a module split
    over shards is judged on its whole total; each key keeps its platform and profile ("Linux/ci:root:m"), so a
    macOS or soak overrun is tracked apart from Linux. An incomplete shard group raises ValueError."""
    groups = {}
    for report in reports:
        key = (report.get('platform'), report['plan']['profile'], report['plan_digest'])
        groups.setdefault(key, []).append(report)
    current = set()
    for (system, profile, _), group in groups.items():
        combined = combine_measurements(group)
        current.update(f'{system}/{profile}:{row["module"]}' for row in combined.get('budget_over_limit', []))
    current = sorted(current)
    return current, sorted(set(current) & set(previous))


def combine_run_records(reports, release=False, *, lifecycle_reports=()):
    """Complete stage evidence for one invocation; not_run is never green."""
    if not reports:
        raise ValueError('missing run records')
    first = reports[0]
    groups = {}
    for report in reports:
        if report.get('invocation_id') != first.get('invocation_id'):
            raise ValueError('mixed invocation identity: rerun the whole workflow (Re-run all jobs)')
        if any(report['plan'][key] != first['plan'][key] for key in ('catalogue', 'profile', 'layers', 'stages', 'budget_debt')):
            raise ValueError('incompatible requirement/source/layer plan')
        groups.setdefault(report['plan_digest'], []).append(report)
    complete = [combine_measurements(group) for group in groups.values()]
    selected = {name for report in complete for name in report['plan']['selection']}
    profile = first['plan']['profile']
    # The soak gate requires every soak module's run; the ci gate every non-soak module's (decision 420).
    required = {name for name, layer in first['plan']['layers'].items() if (layer == 'soak') == (profile == 'soak')}
    if not required.issubset(selected):
        raise ValueError('missing/incomplete stage evidence: ' + repr(sorted(required - selected)))
    outcomes = {}
    systems = {name: report.get('platform') for report in reports for worker in report['workers']
               for name in worker.get('outcomes', {})}
    for report in complete:
        if report.get('metadata_errors') or report['budget_failures'] or any(w['returncode'] or w.get('timed_out') for w in report['workers']):
            raise ValueError('failed worker, metadata or budget evidence')
        for worker in report['workers']:
            for name, status in worker.get('outcomes', {}).items():
                if name in outcomes:
                    raise ValueError('duplicate stage check: ' + name)
                outcomes[name] = status
    allowed_lifecycle = {name for row in first['plan']['catalogue'].values()
                         for name in row.get('lifecycle_checks', [])}
    for evidence in lifecycle_reports:
        if evidence.get('invocation_id') != first.get('invocation_id'):
            raise ValueError('mixed or missing lifecycle invocation identity')
        for entry in evidence['checks']:
            name = 'lifecycle:' + entry['check']
            if name not in allowed_lifecycle or name in outcomes:
                raise ValueError('unknown or duplicate lifecycle check: ' + name)
            outcomes[name] = 'passed' if entry['passed'] is True and entry.get('failure') is None else 'failed'
    result = profile_coverage(first['plan']['catalogue'], outcomes, first['plan']['layers'], profile)
    # Same rule as a local run (decision 126.2): skipped-only requirements are reported, not failures.
    failures = {name: status for name, status in result.items()
                if status not in ('demonstrated', 'no_evidence', 'only_skipped', 'partly_skipped', 'awaiting_soak',
                                  'planned', 'retired', 'superseded', 'deferred')}
    # Missing ordinary outcomes in a complete stage record are structurally incomplete evidence.
    # Keep that rejection independent of reporting a requirement honestly as no_evidence.
    failures.update({requirement: result[requirement] for requirement, row in first['plan']['catalogue'].items()
                     if row.get('status', 'active') == 'active' and any(
                         outcomes.get(name, 'not_run') == 'not_run'
                         for name in row['checks'] if name not in row.get('performance_checks', [])
                         and (check_layer(name, first['plan']['layers']) == 'soak') == (profile == 'soak'))})
    # API3-R1: a proof marked for one platform is demonstrated only by every one of its checks passing in a run
    # record from that platform; a skip, a missing check or another platform's pass fails the gate (not only releases).
    # API3-R3: judged in every profile (soak too), on the checks that profile selects (the missing-outcome rule above).
    failures.update({name: f"not passed on {row['ci_proof_platform']}: {result.get(name, 'not_run')}"
                     for name, row in first['plan']['catalogue'].items()
                     if row.get('status', 'active') == 'active' and row.get('ci_proof_platform') and any(
                         outcomes.get(check) != 'passed' or systems.get(check) != row['ci_proof_platform']
                         for check in row['checks'] if check not in row.get('performance_checks', [])
                         and (check_layer(check, first['plan']['layers']) == 'soak') == (profile == 'soak'))})
    if release:  # A planned requirement never ships: the release gate fails on it (decision 420).
        failures.update({name: status for name, status in result.items()
                         if status == 'planned' or (first['plan']['catalogue'][name].get('status', 'active') == 'active'
                                                   and status in ('no_evidence', 'only_skipped', 'partly_skipped'))})
    if failures:
        raise ValueError('requirements failed/not_run: ' + repr(failures) + '; ' + '; '.join(
            f'{state} ({sum(v == state for v in result.values())}): ' + ', '.join(sorted(k for k, v in result.items() if v == state))
            for state in ('no_evidence', 'only_skipped', 'partly_skipped')))
    return {'invocation_id': first['invocation_id'], 'requirements': result, 'profile': profile,
            'awaiting_soak': sorted(k for k, v in result.items() if v == 'awaiting_soak'),
            'planned': sorted(k for k, v in result.items() if v == 'planned'),
            **evidence_summary(first['plan']['catalogue'], result),
            'job_seconds': sum(r['job_seconds'] for r in reports)}


def validate_dependencies(root):
    errors = []
    text = (root / 'requirements-test.txt').read_text().replace('\\\n', ' ')
    names = set()
    for line in text.splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        match = re.fullmatch(r'([a-z]+)==([0-9.]+)(?:\s+--hash=sha256:[a-f0-9]{64})+\s*', line)
        if not match:
            errors.append('test dependency is not exactly pinned and hashed')
        else:
            names.add(match[1])
    if not {'hypothesis', 'sortedcontainers'} <= names <= {'hypothesis', 'sortedcontainers', 'coverage'}:
        errors.append('unexpected test dependency set')
    shipped = ('packages/codex-agents/native-package', 'packages/claude-agents/src',
               'setup.sh', 'scripts/install.py', 'scripts/setup-wizard.py', 'packages/codex-agents/scripts/install.py')
    files = set()
    for name in shipped:
        path = root / name
        if not path.exists():
            errors.append(name + ': missing shipped root')
        elif path.is_dir():
            files.update(path.rglob('*.py'))
            files.update(path.rglob('*requirements*.txt'))
            files.update(path.rglob('pyproject.toml'))
        else:
            files.add(path)
    for folder in (root, root / 'packages/claude-agents', root / 'packages/codex-agents'):
        for pattern in ('pyproject.toml', 'setup.py', 'setup.cfg', '*requirements*.txt'):
            files.update(path for path in folder.glob(pattern) if path.name != 'requirements-test.txt')
    for file in sorted(files):
        text = file.read_text()
        if file.suffix == '.py':
            tree = ast.parse(text)
            for node in ast.walk(tree):
                modules = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ''] if isinstance(node, ast.ImportFrom) else []
                if any(m.split('.')[0] in {'hypothesis', 'sortedcontainers', 'coverage'} for m in modules):
                    errors.append(f'{file.relative_to(root)}: shipped test dependency import')
        elif re.search(r'\b(hypothesis|sortedcontainers|coverage)\b', text, re.I):
            errors.append(f'{file.relative_to(root)}: shipped test dependency manifest/install reference')
    return errors








# Exported golden names per dependency file, parsed once per process (TF-28 preflight time).
_GOLDEN_EXPORTS = {}


def golden_bypasses(source, *, filename=None):
    """Follow local imported path declarations without executing fixture modules."""
    def analyze(source, filename, seen):
        tree = ast.parse(source)
        golden_names = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names if 'golden' in a.name.lower()}
        if filename is not None:
            filename = Path(filename).resolve()
            seen = seen | {filename}
            for node in ast.walk(tree):
                if not isinstance(node, (ast.Import, ast.ImportFrom)):
                    continue
                for alias in node.names:
                    is_from = isinstance(node, ast.ImportFrom)
                    module_name = (node.module or '') if is_from else alias.name
                    bases = ([filename.parents[node.level - 1]] if is_from and node.level
                             else [filename.parent, *filename.parents])
                    def exports(name):
                        parts = name.split('.') if name else []
                        candidates = [path for base in bases for path in
                                      (base.joinpath(*parts) / '__init__.py', base.joinpath(*parts).with_suffix('.py'))]
                        dependency = next((path for path in candidates if path.is_file()), None)
                        if dependency is None or dependency in seen:
                            return set()
                        if dependency not in _GOLDEN_EXPORTS:
                            _GOLDEN_EXPORTS[dependency] = analyze(dependency.read_text(), dependency, seen)[0]
                        return _GOLDEN_EXPORTS[dependency]
                    exported = exports(module_name)
                    local_name = alias.asname or alias.name
                    if is_from:
                        if alias.name in exported:
                            golden_names.add(local_name)
                        golden_names.update(local_name + name[len(alias.name):] for name in exported if name.startswith(alias.name + '.'))
                        submodule = '.'.join(part for part in (module_name, alias.name) if part)
                        golden_names.update(local_name + '.' + name for name in exports(submodule))
                    else:
                        golden_names.update(local_name + '.' + name for name in exported)
        temporary_names = set()
        def references(node, names):
            return any(isinstance(n, (ast.Name, ast.Attribute)) and ast.unparse(n) in names for n in ast.walk(node))
        def temporary(node):
            return references(node, temporary_names) or any(isinstance(n, ast.Call) and
                isinstance(n.func, ast.Attribute) and n.func.attr in ('TemporaryDirectory', 'mkdtemp') for n in ast.walk(node))
        def golden(node):
            if temporary(node):
                return False
            return references(node, golden_names) or any(
                isinstance(n, ast.Constant) and isinstance(n.value, str) and 'golden' in n.value.lower()
                for n in ast.walk(node))
        assignments = [n for n in ast.walk(tree) if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value]
        for _ in range(len(assignments) + 1):
            previous = (set(golden_names), set(temporary_names))
            for node in assignments:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names = {ast.unparse(target) for target in targets if isinstance(target, (ast.Name, ast.Attribute))}
                if temporary(node.value):
                    temporary_names.update(names)
                    golden_names.difference_update(names)
                elif golden(node.value):
                    golden_names.update(names)
            if previous == (golden_names, temporary_names):
                break
        errors = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Attribute) and node.func.attr in ('read_text', 'read_bytes', 'open') and golden(node.func.value):
                errors.append(f'line {node.lineno}: direct golden read bypasses shared helper')
            elif isinstance(node.func, ast.Name) and node.func.id == 'open' and any(golden(arg) for arg in node.args):
                errors.append(f'line {node.lineno}: direct golden open bypasses shared helper')
        return golden_names, errors
    return analyze(source, filename, set())[1]




def requirement_statements(text):
    """One exact, EOF-safe requirement splitter for generation and validation."""
    pattern = r'^\*\*([A-Z][A-Za-z0-9_.-]*) —.*?(?=\n\*\*[A-Z][A-Za-z0-9_.-]* —|\n## |\Z)'
    result = {}
    for match in re.finditer(pattern, text, re.M | re.S):
        if match[1] in result:
            raise ValueError('duplicate requirement: ' + match[1])
        result[match[1]] = match[0].strip()
    return result


def validate_sources(root, catalogue):
    """Compare exact text to checked-in authority, including the original 80 lifecycle statements."""
    errors = []
    lifecycle = root / 'tests/e2e/requirements.json'
    lifecycle_rows = {r['id']: r for r in decode_json(lifecycle.read_text())['requirements']} if lifecycle.exists() else {}
    authority = set(lifecycle_rows)
    for path in root.glob('REQUIREMENTS*.md'):
        authority.update(requirement_statements(path.read_text()))
    if not catalogue:
        errors.append('empty requirement catalogue')
    errors.extend(name + ': missing authoritative requirement' for name in sorted(authority - set(catalogue)))
    for name, record in catalogue.items():
        try:
            if name in lifecycle_rows:
                expected = lifecycle_rows[name]
                if (record['statement'], record['source']) != (expected['statement'], expected['source']):
                    raise ValueError('lifecycle source mismatch')
                if record.get('status', 'active') != expected.get('status', 'active'):
                    raise ValueError('lifecycle status mismatch')
                if record.get('lifecycle_checks', []) != ['lifecycle:' + check for check in expected['checks']]:
                    raise ValueError('lifecycle check mismatch')
                continue
            file, separator, anchor = record['source'].partition('#')
            path = root / file
            if not separator or anchor != name or not path.resolve().is_relative_to(root.resolve()):
                raise ValueError('source must identify a local requirement anchor')
            text = path.read_text()
            if path.suffix == '.json':
                source_row = next(r for r in decode_json(text)['requirements'] if r['id'] == name)
                expected = source_row['statement']
                status = source_row.get('status', 'active')
            else:
                expected = requirement_statements(text).get(name)
                status = source_status(expected or '')
            if record['statement'] != expected or record.get('status', 'active') != status:
                raise ValueError('statement/status differs from cited source')
        except (OSError, ValueError, KeyError, StopIteration):
            errors.append(name + ': statement/source evidence mismatch')
    return errors


def discover_entrypoints(root):
    paths = set()
    for folder in ('packages/codex-agents/native-package', 'packages/claude-agents/src'):
        for path in (root / folder).rglob('*.py'):
            parsed = ast.parse(path.read_text())
            if any(isinstance(node, ast.If) and '__name__' in ast.unparse(node.test)
                   and '__main__' in ast.unparse(node.test) for node in parsed.body):
                paths.add(path.relative_to(root).as_posix())
    for name in ('setup.sh', 'scripts/install.py', 'scripts/setup-wizard.py', 'packages/codex-agents/scripts/install.py'):
        if (root / name).is_file():
            paths.add(name)
    return paths


def validate_entrypoints(root, inventory, check_layers):
    errors = []
    actual = discover_entrypoints(root)
    for name in sorted(actual ^ set(inventory)):
        errors.append(name + ': missing or stale entry-point inventory')
    for name, record in inventory.items():
        if not record.get('checks'):
            errors.append(name + ': entry point has no real check')
        for check in record.get('checks', []):
            if check_layers.get(check) not in ('crash', 'scenario', 'soak'):
                errors.append(name + ': missing real check ' + check)
    return errors


