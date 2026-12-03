#!/usr/bin/env python3
"""Fetch the previous CI run's budget over-limit list for the two-strike budget rule (T-FAST review r1 finding 1).

Usage: budget_history.py --repo OWNER/NAME --branch BRANCH --workflow ci.yml --current-run ID --out FILE [--artifact NAME]

It looks at the last LOOKBACK completed runs of the workflow on the branch, newest first, and downloads the
`budget-history` artifact of the newest one that kept it. Every gh failure stops it with a non-zero status (fail
closed). An empty history is written only for a verified bootstrap: no earlier completed run at all, or none of
the last LOOKBACK runs kept the artifact; the file then says which, and the gate prints it.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

LOOKBACK = 20
ARTIFACT = 'budget-history'


def gh(*arguments: str) -> str:
    return subprocess.run(['gh', *arguments], check=True, capture_output=True, text=True).stdout


def fetch(repo: str, branch: str, workflow: str, current: str, out: Path, run=gh, artifact: str = ARTIFACT) -> str:
    runs = json.loads(run('run', 'list', '-R', repo, '--workflow', workflow, '--branch', branch, '--status', 'completed',
                          '--limit', str(LOOKBACK), '--json', 'databaseId'))
    runs = [str(row['databaseId']) for row in runs if str(row['databaseId']) != str(current)]
    if not runs:
        source = f'bootstrap: no earlier completed {workflow} run on {branch}'
        out.write_text(json.dumps({'over_limit': [], 'source': source}) + '\n')
        return source
    for run_id in runs:
        names = run('api', f'repos/{repo}/actions/runs/{run_id}/artifacts', '--paginate',
                    '--jq', f'.artifacts[] | select(.name == "{artifact}" and (.expired | not)) | .name').split()
        if artifact not in names:
            print(f'run {run_id} kept no {artifact} artifact; looking further back', file=sys.stderr)
            continue
        with tempfile.TemporaryDirectory() as folder:
            run('run', 'download', run_id, '-R', repo, '--name', artifact, '--dir', folder)
            history = json.loads((Path(folder) / 'budget-history.json').read_text())
        if not isinstance(history.get('over_limit'), list):
            raise ValueError(f'run {run_id}: malformed {artifact}')
        source = f'run {run_id}'
        out.write_text(json.dumps({'over_limit': history['over_limit'], 'source': source}) + '\n')
        return source
    source = f'bootstrap: none of the last {len(runs)} completed runs on {branch} kept {artifact} (WARNING: strikes restart)'
    print(source, file=sys.stderr)
    out.write_text(json.dumps({'over_limit': [], 'source': source}) + '\n')
    return source


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ('--repo', '--branch', '--workflow', '--current-run'):
        parser.add_argument(name, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--artifact', default=ARTIFACT, help='budget-history (requirements job) or budget-history-soak')
    args = parser.parse_args(argv)
    print('budget history from ' + fetch(args.repo, args.branch, args.workflow, args.current_run, args.out,
                                         artifact=args.artifact))
    return 0


if __name__ == '__main__':
    sys.exit(main())
