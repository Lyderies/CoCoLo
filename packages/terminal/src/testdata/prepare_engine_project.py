"""ONE-EXE U4: prepare the throwaway project the real-engine launch-count test needs, the way the integration builder's own engine
test does (tests/test_engine_session.py of the engine folder): a set-up project under a SHORT /tmp path, set up by the real engine
(setup.sh --engine, setup.run). Usage: prepare_engine_project.py ENGINE_FOLDER OUT_FILE. Prints nothing; OUT_FILE gets the project path."""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

engine, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
sys.path.insert(0, str(engine / "tests"))
sys.path.insert(0, str(engine / "scripts"))
import test_engine_session as t  # noqa: E402


class Prepare(t.EngineSessionTests):
    def test_prepare(self):
        short = Path(os.path.realpath(tempfile.mkdtemp(prefix="s", dir="/tmp")))  # kept: the caller owns and removes it
        project, checks = self.make_project(base=short)
        self.addCleanup(self.stop_core, project)
        client = self.start_engine(project, self.env_for_run())
        self.initialize(client)
        client.send({"jsonrpc": "2.0", "id": 10, "method": "setup.run", "params": {"project": str(project)}})
        reply, _ = self.converse(client, 10, t.Answerer(project, checks))
        self.assertEqual("done", reply["result"]["status"], reply)
        client.send({"jsonrpc": "2.0", "id": 11, "method": "shutdown"})
        self.assertEqual(0, self.finish(timeout=30))
        out.write_text(str(project))


result = unittest.TextTestRunner(stream=sys.stderr, verbosity=0).run(unittest.TestSuite([Prepare("test_prepare")]))
sys.exit(0 if result.wasSuccessful() else 1)
