"""S47C G1: the digest of CoCoLo's final effective bridge launch for each provider. Starts nothing; no I/O at import.

The digest covers the argv the production builder returns (the adapters' bridge_launch, through child_launch), the
contents of every file that argv names (Codex result schema; Claude settings and role prompt), the stdin prompt,
and the child environment (client_environment) with paths and the account name as placeholders. The run folder
and the executable are placeholders too, so one launch has one digest on every machine. Fixed inputs only.

  cd packages/codex-agents && python -B -m tests.s47c_launch      prints {provider: {launch_digest, argv, ...}}
"""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest import mock

ROUTES = {'codex': {'model': 'gpt-6.1-sol', 'effort': 'high'}, 'claude': {'model': 'claude-opus-5-5', 'effort': 'high'}}
ROLE_PROMPT = 'Read only marker.txt. No network, writes, helpers, or external effects.'
ASSIGNMENT = {
    'assignment_id': 's47c-launch', 'task_id': 's47c-launch', 'objective': 'Read marker.txt and report the marker.',
    'role': 's47c-launch', 'model': None, 'effort': 'high', 'attempt': 1, 'meaningful': True,
    'owned_paths': [], 'context': ['marker.txt'],
    'permissions': {'tools': ['shell'], 'filesystem': ['marker.txt:read'], 'network': False,
                    'mcps': [], 'external_effects': False},
    'expected_output': 'The marker',
    'required_evidence': [{'id': 'marker', 'description': 'Read marker.txt; report the marker in evidence details.'}],
    'verification_required': True, 'bounds': {'max_attempts': 1, 'max_steers_per_attempt': 0,
        'max_no_progress_events': 1, 'wait_seconds': 1, 'timeout_seconds': 60, 'max_tool_calls': 3},
    'stopping_conditions': ['Marker reported'], 'prohibited_actions': ['network', 'writes', 'sub-agents'],
}


def launch(provider):
    from tests import support  # noqa: F401 -- bootstraps the native package import path
    from tests.support import ORCHESTRATION_ROOT
    from codex_agents import bridge, providers
    from codex_agents.installed_catalogue import provider_adapter
    route = ROUTES[provider]
    schema = (ORCHESTRATION_ROOT / 'schemas/result.schema.json').read_bytes()
    with tempfile.TemporaryDirectory(prefix='s47c-launch-') as folder:
        root = Path(folder).resolve()
        export, control, tmp = root / 'export', root / 'control', root / 'tmp'
        for path in (export, control, tmp):
            path.mkdir(mode=0o700)
        (root / 'codex-home').mkdir(mode=0o700)
        extra = {'max_turns': 3} if provider == 'claude' else {}
        # D1718: the Codex personal-instructions check reads this process's CODEX_HOME; a runner has no ~/.codex. The launch
        # is built against an empty private Codex home (the check stays live; the home is not part of the launch).
        with mock.patch.dict(os.environ, {'CODEX_HOME': str(root / 'codex-home')}):
            argv, stdin, _ = provider_adapter(provider).bridge_launch(
                bridge, route=route, assignment={**ASSIGNMENT, 'model': route['model']}, role_prompt=ROLE_PROMPT,
                export=export, control=control, schema=schema, executable='<executable>', **extra)
        files = {part.replace(str(root), '<run>'): hashlib.sha256(Path(part).read_bytes()).hexdigest()
                 for part in argv if part.startswith(str(root)) and Path(part).is_file()}
        environment = providers.client_environment({}, tmp)
        home = environment['HOME']
        env = {key: value.replace(str(tmp), '<run>/tmp').replace(home, '<home>') for key, value in environment.items()}
        env.update({key: '<user>' for key in ('USER', 'LOGNAME') if key in env})
        material = {'argv': [part.replace(str(root), '<run>') for part in argv], 'files': files,
                    'stdin_sha256': hashlib.sha256(stdin).hexdigest(), 'environment': env}
    return {'launch_digest': hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest(), **material}


def launches():
    return {provider: launch(provider) for provider in ROUTES}


if __name__ == '__main__':
    json.dump(launches(), sys.stdout, indent=1, sort_keys=True)
    print()
