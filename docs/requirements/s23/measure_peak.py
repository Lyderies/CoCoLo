"""Decision 463: bounded S23 extraction profiles; run only via run_measurement.py."""
import json
import os
from pathlib import Path
import resource
import sys
import tempfile
import time

MEASUREMENT_BUDGET = {'wall_seconds': 180, 'data_mib': 192, 'rss_mib': 384}


def main():
    root = Path(__file__).resolve().parents[3]
    sys.path[:0] = [str(root / 'scripts'), str(root / 'packages/codex-agents'),
                    str(root / 'packages/codex-agents/native-package/.codex/orchestration')]
    from tests.test_hardened_git import REAL_GIT, fixture_git
    from codex_agents import patch_out, workspace

    with tempfile.TemporaryDirectory(dir=os.environ['MEASUREMENT_OUTPUT_DIR']) as folder:
        project = Path(os.path.realpath(folder)) / 'owner'
        project.mkdir()
        fixture_git(project, 'init', '-q')
        for index in range(4):
            (project / f'file{index}').write_bytes(b'x' * workspace.MAX_FILE_BYTES)
        fixture_git(project, 'add', '.')
        fixture_git(project, 'commit', '-qm', '16 MiB base')
        base = fixture_git(project, 'rev-parse', 'HEAD').stdout.decode().strip()
        prepared = workspace.prepare_workspace(project_root=project, base_commit=base, child_id='measure',
                         state_root=Path(os.path.realpath(folder)) / 'state', project_id='prj_' + 'a' * 32,
                         instance='b' * 32, executable=REAL_GIT)
        assert prepared.ok, repr(prepared)
        for size in (1_700_000, 3_250_000, 3_260_000):
            (prepared.repo / 'file0').write_bytes(os.urandom(size))
            started = time.monotonic()
            result = patch_out.extract_patch(prepared, project_root=project, base_commit=base,
                                              stopped=True, executable=REAL_GIT)
            assert result.ok == (size < 3_260_000), repr(result)[:200]
            print(json.dumps({'candidate_modified_bytes': size, 'base_total_bytes': 16 * 1048576,
                              'patch_bytes': len(result.patch) if result.ok else None,
                              'envelope_bytes': len(result.envelope) if result.ok else None,
                              'refusal': None if result.ok else result.reason,
                              'seconds': round(time.monotonic() - started, 3),
                              'process_peak_rss_mib': round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss /
                                                    (1048576 if sys.platform == 'darwin' else 1024), 2)}), flush=True)
            del result


if __name__ == '__main__':
    main()
