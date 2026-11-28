"""G0 handoff fixture adapted from orch-rt19 5c3678d tests/helpers.py to S32.

Only the packaged runner and the existing S32 Python fake transport can be launched.
Nothing is started or read at import. Test threads stop before files are removed.
"""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from tests.support import TEMP_ROOT


def base_policy(**over):
    from codex_agents.runner import load_policy
    policy = load_policy()
    fake = Path(__file__).parent / 'fixtures/s32/fake_agent.py'
    policy.update(command=[sys.executable, '-I', '-B', str(fake)],
                  min_session_responses=1, min_session_seconds=0, close_wait_s=3,
                  owner_quiet_s=0, handoff_timeout_s=15, children_check=None,
                  first_context_max=10_000_000, start_timeout_s=10)
    policy.update(over)
    return policy


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir=TEMP_ROOT, prefix='goalrunner-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.proj = self.tmp / 'proj'
        self.proj.mkdir()
        self.log = self.tmp / 'fake.jsonl'
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in list(os.environ):
            if key.startswith('FAKE_'):
                os.environ.pop(key)
        os.environ['FAKE_LOG'] = str(self.log)
        # Decision 604 (fixture only): a session started by a hand-off begins with a fresh, small context, as a real
        # new session does, so a hand-off settles after one request instead of racing a second one.
        os.environ['FAKE_FRESH_BASE'] = '20000'
        os.environ['FAKE_NEXT_MODEL'] = 'claude-sonnet-5-5'
        os.environ['CLAUDE_CODE_EFFORT_LEVEL'] = 'max'

    def fake(self, **kw):
        for key, value in kw.items():
            os.environ['FAKE_' + key.upper()] = str(value)

    def fake_log(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def starts(self):
        return [event for event in self.fake_log() if event.get('start')]

    def users(self):
        return [event['user'] for event in self.fake_log() if 'user' in event]

    def run_bg(self, runner, first='hello', timeout=40):
        result = {}
        thread = threading.Thread(target=lambda: result.setdefault('rc', runner.run(first_message=first)), daemon=True)

        def stop():
            runner.request_stop('fixture_cleanup')
            thread.join(timeout)
            self.assertFalse(thread.is_alive(), 'packaged fake runner did not stop')

        thread.start()
        self.addCleanup(stop)
        return thread, result

    def wait_for(self, cond, timeout=30):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.05)
        return False
