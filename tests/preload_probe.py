"""ONE-6 probe (run as `python -I -B -c <this file> SCRIPTS ROOT` by test_setup_w13_starts): after `inproc.preload()` every
application module is loaded from source by the source-only loader (never the activated cache loader), Claude packaging is
among them, and the persisting operations then import no new application module."""
import importlib.machinery
import sys

sys.path.append(sys.argv[1])
loaded_by_cache = []
original = importlib.machinery.SourceFileLoader.get_code


def cache_get_code(loader, fullname):  # stands for the loader bytecode_runtime.activate installs for ordinary imports
    loaded_by_cache.append(fullname)
    return original(loader, fullname)


importlib.machinery.SourceFileLoader.get_code = cache_get_code
from setup_wizard import inproc  # noqa: E402

inproc.preload()
APP = ("codex_agents", "claude_agents", "cocolo_clone_cli", "cocolo_nested_", "agent_orchestration_", "bytecode_runtime")


def mine():
    return {n: m for n, m in sys.modules.items() if n.startswith(APP) and getattr(m, "__file__", None)}


found = mine()
assert "claude_agents.packaging" in found, sorted(found)
assert "codex_agents.core_api" in found
from setup_wizard import effects  # noqa: E402

held = [effects.installer(), effects.attest(), *inproc._NESTED.values()]  # loaded by path, not entered in sys.modules
assert len(held) == 4 and all(type(m.__loader__).__name__ == "SourceOnly" for m in held), held
bad = {n: type(m.__loader__).__name__ for n, m in found.items() if type(m.__loader__).__name__ != "SourceOnly"}
assert not bad, bad
cached = [n for n in loaded_by_cache if n.startswith(APP)]
assert not cached, cached
before = set(found)
root = sys.argv[2]
inproc.real("nested", [root + "/packages/claude-agents/scripts/package.py", "verify", "--target", root + "/nonexistent-project"])
inproc.real("nested", [root + "/packages/codex-agents/scripts/install.py", "verify", "--target", root + "/nonexistent-project"])
inproc.real("tool", ["client-ranges"])
inproc.real("cli", ["codex-session-scan", "--clone-root", root])
assert set(mine()) - before == set(), sorted(set(mine()) - before)
print("ok")
