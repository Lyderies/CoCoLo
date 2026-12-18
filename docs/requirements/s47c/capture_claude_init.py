"""S47C-4 observation only: run one Phase B case through Phase B's native driver (loopback mock, sandbox, dummy OAuth)
with frames of subtype `ui_invalidate` recorded and withheld from the product fence, so the init frame that follows
can be captured. Prints a summary with home paths scrubbed. No model call.

  python -B capture_claude_init.py PHASE_B_EXPORT CLAUDE_EXECUTABLE claude.INIT-FRAME
"""
import json
from pathlib import Path
import re
import sys
import tempfile


def main():
    root, executable, case_id = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    sys.path.insert(0, str(root / 'packages/codex-agents'))
    from tests import cli_contract_native as native
    from tests.cli_contract_cases import CASES
    case = next(c for c in CASES if c.id == case_id)
    skipped, frames = [], []
    real = native.bridge.run_child

    def run_child(argv, **kw):
        callback = kw['on_frame']

        def on_frame(frame):
            frames.append(frame)
            if isinstance(frame, dict) and frame.get('type') == 'system' and frame.get('subtype') == 'ui_invalidate':
                skipped.append(sorted(frame))
                return
            callback(frame)
        kw['on_frame'] = on_frame
        return real(argv, **kw)
    native.bridge.run_child = run_child
    driver = native.NativeDriver({case.provider: executable})
    with tempfile.TemporaryDirectory(prefix='s47c-d-') as folder:
        observation = driver.run(case, Path(folder))
    transcript = observation.transcript
    init = next((f for f in frames if isinstance(f, dict) and f.get('subtype') == 'init'), None)
    request = transcript['requests'][0]['body'] if transcript['requests'] else {}
    out = {'exit_code': transcript['exit_code'], 'outcome_status': transcript['outcome'].get('status'),
           'error_code': transcript['outcome'].get('error_code'),
           'frame_sequence': [(f.get('type'), f.get('subtype')) for f in frames if isinstance(f, dict)][:40],
           'ui_invalidate_frames': len(skipped), 'ui_invalidate_keys': skipped[:1],
           'init': init, 'request_tools': sorted(x.get('name') for x in request.get('tools', []) if isinstance(x, dict)),
           'requests': len(transcript['requests']), 'outside_attempts': len(transcript['outside_attempts']),
           'unexpected_paths': transcript['unexpected_paths']}
    print(re.sub(r'/(?:Users|home)/[^/\s"]+', '~', json.dumps(out, indent=1, sort_keys=True)))


if __name__ == '__main__':
    main()
