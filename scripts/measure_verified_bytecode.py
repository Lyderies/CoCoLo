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
    if event == 'compile' and isinstance(args[1], str) and args[1].startswith(str(root)):
        key = 'bootstrap' if phase == 'bootstrap' else ('entry' if args[1] == str(root / entry) else 'runtime_imports')
        counts[key] += 1
sys.addaudithook(audit)
if mode == 'after':
    path = root / 'bytecode_runtime.py'; namespace = {'__name__': 's13h_measure'}
    exec(compile(path.read_bytes(), str(path), 'exec'), namespace)
    # Fixture-only location injection: workspace-write cannot create a hidden-home install.
    # All owner/mode/digest/inventory and interpreter checks still execute unchanged.
    namespace['_location_problem'] = lambda root: None
    assert namespace['activate'](root) is None
sys.path.append(str(root)); sys.argv = [str(root / entry), '--help']
phase = 'runtime'
with contextlib.redirect_stdout(io.StringIO()):
    namespace = runpy.run_path(str(root / entry), run_name='s13h_measure_entry')
    try: namespace['main']()
    except SystemExit as error: assert error.code == 0
print(json.dumps(counts))
'''


def main():
    repo = Path(__file__).resolve().parents[1]
    source = repo / 'packages/codex-agents/native-package/.codex/orchestration'
    with tempfile.TemporaryDirectory(prefix='s13h-') as temporary:
        root = Path(temporary) / '.codex/orchestration'
        shutil.copytree(source, root, ignore=shutil.ignore_patterns('__pycache__', '.cocolo-bytecode', 'install-manifest.json'))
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
        before_files = {str(p.relative_to(root)): (p.stat().st_mtime_ns, bc._digest(p.read_bytes()))
                        for p in (root / bc.FOLDER).iterdir()}
        for entry in ('project_host.py', 'collector_host.py', 'cli.py'):
            report['starts'][entry] = {}
            for mode in ('before', 'after'):
                rows = []
                for _ in range(5):
                    begun = time.perf_counter()
                    done = subprocess.run([sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
                                           '-c', PROGRAM, str(root), entry, mode], env={'PATH': os.defpath},
                                          capture_output=True, text=True, timeout=20, check=True)
                    rows.append({'seconds': time.perf_counter() - begun, 'compiles': json.loads(done.stdout)})
                report['starts'][entry][mode] = {'median_seconds': statistics.median(r['seconds'] for r in rows), 'samples': rows}
        after_files = {str(p.relative_to(root)): (p.stat().st_mtime_ns, bc._digest(p.read_bytes()))
                       for p in (root / bc.FOLDER).iterdir()}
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
