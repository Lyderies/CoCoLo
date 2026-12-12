"""U1 offline diagnostic; no model turn, sign-in, credential access, or production-launch proof.

Usage: python -B -I diagnose_user.py VERSION OUT_JSON
Uses the recorded private executable's `debug prompt-input`, with a disposable HOME/CODEX_HOME.
Runs a clean negative control and both AGENTS layouts with each candidate from live_checks.py.
Writes only canary names and identity, then asserts isolation (currently an expected FAILURE).
The exact exec launch still requires `live_checks.py VERSION mock-user ...` on the native host.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time


def main():
    here = Path(__file__).resolve().parent
    spec = importlib.util.spec_from_file_location('s47e_probe', here / 'live_checks.py')
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    version, output = sys.argv[1], Path(sys.argv[2])
    executable = probe.W / probe.EXECUTABLE.format(v=version)
    digest = hashlib.sha256(executable.read_bytes()).hexdigest()
    if executable.resolve() != executable or digest != probe.EXPECTED.get(version):
        raise SystemExit('refused: executable identity differs')
    sys.path.insert(0, str(probe.PKG))
    from tests import s47c_launch
    launch = s47c_launch.launch('codex')
    # Diagnostic accepts config/feature controls, but not exec-only flags. Do not call this the production argv.
    controls = []
    for index, part in enumerate(launch['argv'][:-1]):
        if part in ('-c', '--disable'):
            controls.extend((part, launch['argv'][index + 1]))
    cases = [('empty_home', (), [])] + [
        (f'{layout}+{name}', names, extra)
        for layout, names in (('both', tuple(probe.USER_SOURCES)), ('agents_only', ('AGENTS.md',)))
        for name, extra in probe.USER_CANDIDATES.items()]
    report = {'version': version, 'executable_sha256': digest,
              'executable_path': str(executable.relative_to(probe.W)),
              'launch_digest': launch['launch_digest'], 'mode': 'debug-prompt-input',
              'production_launch_proven': False, 'model_calls': 0, 'cases': {}}
    started = time.monotonic()
    for name, names, extra in cases:
        with tempfile.TemporaryDirectory(prefix='s47e-diagnostic-') as folder:
            root = Path(folder).resolve()
            home, codex_home, export = (root / sub for sub in ('home', 'codex-home', 'export'))
            for path in (home, codex_home, export):
                path.mkdir(mode=0o700)
            tag = secrets.token_hex(4)
            probe.plant_user(codex_home, tag, names, exclusive=True)
            argv = [str(executable), 'debug', 'prompt-input', *controls, *extra, 'Report no files.']
            process = subprocess.run(argv, cwd=export, env={
                'HOME': str(home), 'CODEX_HOME': str(codex_home), 'PATH': '/usr/bin:/bin',
                'TMPDIR': os.environ['TMPDIR'], 'LANG': 'C.UTF-8'}, capture_output=True, timeout=30)
            try:
                parsed = isinstance(json.loads(process.stdout), list)
            except ValueError:
                parsed = False
            canaries = probe.found(process.stdout.decode('utf-8', 'replace'), tag)
            report['cases'][name] = {'exit_code': process.returncode, 'parsed': parsed, 'canaries': canaries,
                                     'passed': process.returncode == 0 and parsed and not canaries}
        report['cases'][name]['workspace_removed'] = not root.exists()
    report['seconds'] = round(time.monotonic() - started, 3)
    report['passed'] = all(row['passed'] and row['workspace_removed'] for row in report['cases'].values())
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(json.dumps(report, indent=2, sort_keys=True))
    assert report['passed'], 'S47E-U1 isolation FAILURE: user instructions reached debug prompt input'


if __name__ == '__main__':
    main()
