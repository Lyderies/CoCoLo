#!/usr/bin/env python3
# ruff: noqa: E402 -- source-only bootstrap/import-path setup precedes application imports.
"""S13h: fresh host/collector/CLI --help starts; no live services or installs."""
from __future__ import annotations
MEASUREMENT_BUDGET = {'wall_seconds': 120, 'data_mib': 256, 'rss_mib': 1024}
import importlib.util
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

PROGRAM = r'''
import contextlib, io, json, pathlib, runpy, sys, time
root = pathlib.Path(sys.argv[1]); entry = sys.argv[2]; mode = sys.argv[3]
counts = {'bootstrap': 0, 'entry': 0, 'runtime_imports': 0}
phase = 'bootstrap'
def audit(event, args):
    if (event == 'compile' and isinstance(args[1], str) and pathlib.Path(args[1]).is_absolute()
            and (root.resolve() in pathlib.Path(args[1]).resolve().parents
                 or pathlib.Path(args[1]).resolve() == (root / entry).resolve())):
        key = 'bootstrap' if phase == 'bootstrap' else ('entry' if pathlib.Path(args[1]).resolve() == (root / entry).resolve() else 'runtime_imports')
        counts[key] += 1
sys.addaudithook(audit)
if mode == 'after':
    path = root / 'bytecode_runtime.py'; namespace = {'__name__': 's13h_measure'}
    exec(compile(path.read_bytes(), str(path), 'exec'), namespace)
    # Fixture-only location injection: workspace-write cannot create a hidden-home install.
    # All owner/mode/digest/inventory and interpreter checks still execute unchanged.
    namespace['_location_problem'] = lambda root: None
    assert namespace['activate'](root) is None
sys.path.append(str(root)); path = root / entry
sys.argv = [str(path), '--help']
phase = 'runtime'
with contextlib.redirect_stdout(io.StringIO()):
    if entry.startswith('codex_agents/'):
        namespace = runpy.run_module(entry[:-3].replace('/', '.'), run_name='s13h_measure_entry', alter_sys=True)
    else:
        namespace = runpy.run_path(str(path), run_name='s13h_measure_entry')
    if entry not in ('codex_agents/process_tree.py', 'codex_agents/signature_process.py'):
        try:
            if entry.endswith('setup-wizard.py'): namespace['main'](['--help'])
            else: namespace.get('main', namespace.get('_main'))()
        except SystemExit as error: assert error.code == 0
print(json.dumps(counts))
'''


def cache_snapshot(root, bc):
    cache = root / bc.FOLDER
    return {str(path.relative_to(root)): (path.stat().st_mtime_ns, path.stat().st_mode,
                                          bc._digest(path.read_bytes()) if path.is_file() else None)
            for path in (cache, *cache.rglob('*'))}


def main():
    repo = Path(__file__).resolve().parents[1]
    source = repo / 'packages/codex-agents/native-package/.codex/orchestration'
    with tempfile.TemporaryDirectory(prefix='s13h-') as temporary:
        fixture = Path(temporary) / 'clone'
        root = fixture / 'packages/codex-agents/native-package/.codex/orchestration'
        shutil.copytree(source, root, ignore=shutil.ignore_patterns('__pycache__', '.cocolo-bytecode', 'install-manifest.json'))
        shutil.copytree(repo / 'scripts', fixture / 'scripts', ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(repo / 'packages/codex-agents/scripts', fixture / 'packages/codex-agents/scripts',
                        ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copyfile(source.parent.parent / 'VERSION', root.parent.parent / 'VERSION')
        spec = importlib.util.spec_from_file_location('bc', root / 'bytecode_runtime.py')
        bc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bc)
        begun = time.perf_counter()
        digest = bc.build(root)
        build_seconds = time.perf_counter() - begun
        (root / 'install-manifest.json').write_text(json.dumps({'format': 1, 'version': '0.0.0', 'files': {}, 'bytecode_digest': digest}))
        report = {'platform': sys.platform, 'python': sys.version, 'build_seconds': build_seconds,
                  'scope': 'fresh isolated --help starts; imports and argument parser, not socket readiness',
                  'fixture': 'temporary copy; only location policy injected to permit sandbox-owned fixture', 'starts': {}}
        before_files = cache_snapshot(root, bc)
        entries = ('project_host.py', 'collector_host.py', 'cli.py', 'learning_hook.py',
                   'codex_agents/core_api.py', 'codex_agents/egress_proxy.py',
                   'codex_agents/process_tree.py', 'codex_agents/signature_process.py',
                   '../../../scripts/install.py', '../../../scripts/backup_installed_project.py',
                   '../../../../../scripts/install.py', '../../../../../scripts/attest.py',
                   '../../../../../scripts/setup-wizard.py')
        report['helper_scope'] = 'process_tree and signature_process import only; no watchdog or signature operation'
        for entry in entries:
            report['starts'][entry] = {}
            for mode in ('before', 'after'):
                rows = []
                for _ in range(5):
                    begun = time.perf_counter()
                    done = subprocess.run([sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
                                           '-c', PROGRAM, str(root), entry, mode], env={'PATH': os.defpath},
                                          capture_output=True, text=True, timeout=20)
                    if done.returncode:
                        raise RuntimeError(entry + ' ' + mode + ': ' + done.stderr)
                    rows.append({'seconds': time.perf_counter() - begun, 'compiles': json.loads(done.stdout)})
                report['starts'][entry][mode] = {'median_seconds': statistics.median(r['seconds'] for r in rows), 'samples': rows}
        after_files = cache_snapshot(root, bc)
        assert before_files == after_files
        report['cache_unchanged'] = True
        for entry in report['starts'].values():
            assert all(row['compiles']['runtime_imports'] == 0 for row in entry['after']['samples'])
        destination = repo / 'docs/requirements/s13h/measurement.json'
        destination.write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps({'build_seconds': build_seconds, 'cache_unchanged': True,
                          'starts': {entry: {mode: values['median_seconds'] for mode, values in modes.items()}
                                     for entry, modes in report['starts'].items()}}, indent=2))


if __name__ == '__main__':
    main()
