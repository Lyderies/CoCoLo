"""Core API record formats the runner must write.

SOURCE: cocolo-tm0 branch tm0-api-reqs, commit 55eb3d40, packages/codex-agents/tests/test_core_api_terminal.py
(module docstring plus the Activity/Changes/Messages/UnitMessage/StopRecord tests). Field lists copied exactly.
The command acknowledgement format is defined by the runner (the core has no ack reader yet): ACK below.
"""
import json

# name -> (required keys, optional keys, extra check)
CONTRACT = {
    "activity": ({"unit_id", "ts", "kind", "text"}, {"name"}),
    "diffs": ({"path", "diff", "ts"}, set()),
    "messages": ({"id", "ts", "role", "text"}, {"unit_id"}),
    "stop": ({"type", "id", "code", "reason", "by", "ts", "next", "v"}, {"unit_id"}),
    "command": ({"type", "command_id", "action", "unit_id", "caller", "ts", "v", "state"}, {"text"}),
    "ack": ({"type", "command_id", "action", "state", "reason", "ts", "v"}, {"unit_id"}),
}
CHANGES_WORKTREE = ({"name", "branch", "files", "commits"}, set())
CHANGES_FILE = ({"path", "status"}, set())
CHANGES_COMMIT = ({"id", "summary"}, set())
ACTIONS = {"pause", "resume", "handoff", "stop", "cancel", "message"}
STOP_BY = {"owner", "cocolo", "limit"}
ACTIVITY_KINDS = {"tool", "output"}


def _keys(test, rec, spec, what):
    req, opt = spec
    test.assertIsInstance(rec, dict, what)
    test.assertTrue(req <= set(rec), "%s missing %s" % (what, req - set(rec)))
    test.assertFalse(set(rec) - req - opt, "%s extra %s" % (what, set(rec) - req - opt))


def check(test, name, rec):
    _keys(test, rec, CONTRACT[name], name)
    if name in ("activity", "diffs", "messages", "stop", "command", "ack"):
        test.assertIsInstance(rec["ts"], (int, float))
    if name == "activity":
        test.assertIn(rec["kind"], ACTIVITY_KINDS)
        test.assertIsInstance(rec["text"], str)
        test.assertLessEqual(len(rec["text"]), 500)
    if name == "stop":
        test.assertEqual("stop", rec["type"])
        test.assertIn(rec["by"], STOP_BY)
        test.assertEqual(1, rec["v"])
        test.assertTrue(rec["code"] and rec["reason"] and rec["id"])
        test.assertTrue(rec["next"] is None or isinstance(rec["next"], str))
    if name == "ack":
        test.assertEqual("ack", rec["type"])
        test.assertIn(rec["state"], ("done", "refused"))
        test.assertTrue(rec["reason"])
        test.assertIsInstance(rec["action"], str)       # an unknown action is echoed back in a refusal
    if name == "diffs":
        test.assertLessEqual(len(rec["diff"].encode()), 65536)


def check_changes(test, doc):
    test.assertEqual({"worktrees"}, set(doc))
    for wt in doc["worktrees"]:
        _keys(test, wt, CHANGES_WORKTREE, "worktree")
        for f in wt["files"]:
            _keys(test, f, CHANGES_FILE, "file")
        for c in wt["commits"]:
            _keys(test, c, CHANGES_COMMIT, "commit")


def read_jsonl(path):
    try:
        with open(path) as stream:
            return [json.loads(row) for row in stream.read().splitlines() if row.strip()]
    except OSError:
        return []
