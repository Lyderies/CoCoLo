"""L11.2 control with one runtime, two package changes and actual wizard processes.

The historical handover journey remains separate. Clients are stand-ins.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
from pathlib import Path
import stat
from types import SimpleNamespace
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLAUDE = ROOT / "packages/claude-agents"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(1, str(CLAUDE / "src"))
from claude_agents import packaging  # noqa: E402
from e2e_checks_run import trusted_interpreter_checks  # noqa: E402
from e2e_checks_setup import summary_states  # noqa: E402
from e2e_checks_update_history import counts_by_kind, python_tool  # noqa: E402
from e2e_checks_update_safety import update_run  # noqa: E402
import e2e_checks_update_safety as safety  # noqa: E402
import e2e_support  # noqa: E402
import test_e2e_dupd1_upgrade_journey as journey  # noqa: E402
from test_framework import requirements  # noqa: E402

GUIDE = ".agents/skills/orchestrate-agents/references/contracts.md"
MANIFEST = ".codex/orchestration/install-manifest.json"
FIRST_AGENT = ".claude/agents/claude_agents_implementation_worker.md"
PLANNER = ".claude/agents/claude_agents_planner.md"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def previous_content(world):
    """Leave executable runtime files alone. Install prior documentation and the pinned Claude bundle."""
    project = world.project
    guide = project / GUIDE
    previous = guide.read_bytes() + b"\nEarlier project documentation.\n"
    manifest = json.loads((project / MANIFEST).read_bytes())
    assert manifest["files"][GUIDE] == digest(guide.read_bytes())
    guide.write_bytes(previous)
    manifest["files"][GUIDE] = digest(previous)
    (project / MANIFEST).write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    bundle = packaging.released_bundles(CLAUDE)[0]
    for path, data in bundle.files:
        (project / path).write_bytes(data)
    (project / packaging.MANIFEST).write_bytes(bundle.manifest)
    # The ordinary disposable repository helper commits the fixture and QA checks.
    trusted_interpreter_checks(world)


def inventory(root):
    """Include local bytecode, permission bits, empty directories and link destinations."""
    result = {}
    for folder, dirs, files in os.walk(root):
        if Path(folder) == root and ".git" in dirs:
            dirs.remove(".git")
        for name in dirs + files:
            path = Path(folder) / name
            mode = path.lstat().st_mode
            data = os.readlink(path) if stat.S_ISLNK(mode) else digest(path.read_bytes()) if stat.S_ISREG(mode) else None
            result[str(path.relative_to(root))] = mode, data
    return result


# Observe only calls to the second installer in the disposable Python stand-in.
# Nothing replaces the package loader, installer operations or their return values.
OBSERVE = r"""
if "--update" in sys.argv and any(s.endswith("setup-wizard.py") for s in sys.argv):
    from pathlib import Path as _Path
    import hashlib as _hash
    _root = _Path(HOME).parent / "project"
    def _note(label):
        with open(_Path(HOME) / ".e2e-bin" / "updates.txt", "a") as output:
            print(label, file=output)
    def _observed(path):
        return _hash.sha256((_root / path).read_bytes()).hexdigest()
    def _package_events(frame, event, data):
        if frame.f_globals.get("__name__") != "claude_agents.packaging":
            return None
        name = frame.f_code.co_name
        if name == "package_operation" and frame.f_locals["operation"] == "update" and frame.f_locals["apply"]:
            if event == "call":
                _note("apply " + _observed(_guide))
            if event == "exception" and type(data[1]).__name__ == "PackageError":
                _note("error " + str(data[1]))
        if name == "_set_file" and event == "exception" and isinstance(data[1], PermissionError):
            if frame.f_locals["relative"] == _first_agent and (_root / _pending).is_file():
                _note("denied " + _observed(_planner))
        return _package_events if name in ("package_operation", "_set_file") else None
    sys.settrace(_package_events)
"""


@contextlib.contextmanager
def observe_update(world):
    boot = world.home / ".e2e-bin/boot.py"
    original = boot.read_text()
    args = "args = sys.argv[1:]"
    assert original.count(args) == 1
    names = f"_guide, _first_agent, _planner, _pending = {(GUIDE, FIRST_AGENT, PLANNER, packaging.PENDING)!r}\n"
    boot.write_text(original.replace(args, names + OBSERVE + args))
    try:
        yield boot.with_name("updates.txt")
    finally:
        boot.write_text(original)


@contextlib.contextmanager
def failed_write(world):
    # Only the disposable Claude agent directory is read-only. Codex can
    # restore its own files, and Claude can settle its separate journal.
    folder = (world.project / FIRST_AGENT).parent
    mode = stat.S_IMODE(folder.stat().st_mode)
    try:
        folder.chmod(mode & ~0o222)
        yield
    finally:
        folder.chmod(mode)


def recorded_task(world):
    """Seed the real service and store via a completed child with disposable client frames."""
    world.claude_frames(e2e_support.claude_probe_frames())
    world.cli("provider-observe", "--provider", "codex")
    world.cli("provider-observe", "--provider", "claude")
    world.host_cli("claude", *safety.PROBE)
    probe = safety.Ctl(world, "h0")
    probe.host("provider-observe", "--provider", "claude", "--billing-probe")
    closed = probe.host("learning-close-orchestration", "--orchestration-handle", probe.handle, "--status", "completed")
    if closed[0] != 0:
        raise e2e_support.HarnessError("the disposable probe did not close")

    # The historical helper always arms Claude. Follow the actual route, using
    # the existing two-provider fixture with its wait condition already met.
    child = safety.Ctl(world, "h1")
    world.claude_frames(e2e_support.claude_probe_frames())
    run = child.child()
    if run.open_code != 0:
        raise e2e_support.HarnessError("the recovery task could not be opened")
    gate = world.base / "child_ready"
    gate.touch()
    journey.arm_held_child(child, run, gate)
    child.dispatch(run)
    journey.release_client_frames(world, run)
    safety.recovery.record(child, run)
    seed = SimpleNamespace(ctl=child, run=run, project_id=child.project_id,
                           read=safety.recovery.wait_released(world, run, seconds=40),
                           outcome=safety.recovery.persisted_outcome(world, run, child.project_id))
    closed = seed.ctl.host("learning-close-orchestration", "--orchestration-handle", seed.ctl.handle, "--status", "completed")
    if closed[0] != 0:
        raise e2e_support.HarnessError("the recorded task did not close")
    return seed


def observe_refusal_boundary():
    """Observe both private trees and real project paths after fencing, before recovery."""
    import inspect
    import textwrap
    fence = '            decide(ticket.folder, ticket.prepared, "fenced")\n'
    witness = '''            import os, stat
''' + textwrap.indent(inspect.getsource(digest) + inspect.getsource(inventory), " " * 12) + '''
            stage = ticket.prepared["stage"]
            store = Path.home() / ".codex/cocolo-setup" / ticket.prepared["project"]
            local = ticket.root / stage
            remote = store / stage
            result = dict(phase=ticket.phase(), project=inventory(ticket.root), local=inventory(local),
                          remote=inventory(remote), local_id=local.stat().st_ino, remote_id=remote.stat().st_ino)
            (Path.home() / ".e2e-bin/fence.json").write_text(json.dumps(result))
'''
    return {"module": "setup_wizard.handover", "old": fence, "new": fence + witness}


def refuse_handover(world, *, observe_persistence=False):
    # Only the disposable interpreter sees this refusal. The installer
    # must have actually compiled and verified persisted files first.
    entry = "    def run_owner_cli(self, label: str, *args: str, draw=None) -> int:\n"
    refused = '''        if args[:1] == ("learning-update-takeover",) and "run" in args:
            import hashlib, json
            from pathlib import Path
            result = self.last_reply
            writes = result.get("writes", [])
            checked = [item for item in writes if item["after"] is not None and item["path"].endswith(".pyc")
                       and hashlib.sha256((Path(self.project) / item["path"]).read_bytes()).hexdigest() == item["after"]]
            proof = dict(ready=result.get("ready"), bound=result.get("bytecode_digest"), persisted=len(checked))
            if (Path.home() / ".e2e-bin/persistence-started").is_file():
                proof.update(deletions=sum(item["after"] is None for item in writes),
                             removed_folders=len(result.get("folders_removed", [])))
            (Path.home() / ".e2e-bin" / "refused.json").write_text(json.dumps(proof))
            self.last_reply = {"ready": False, "error": "test refusal before takeover"}
            return 2
'''
    patches = [{"module": "setup_wizard.flow", "old": entry, "new": entry + refused}]
    if observe_persistence:
        record = "    def record_unproven(self, project: str) -> None:\n"
        patches.append({"module": "setup_wizard.flow", "old": record, "new": record +
                        '        (Path.home() / ".e2e-bin/persistence-started").touch()\n'})
    safety.write_patches(world, patches)


@unittest.skipUnless(sys.platform == "darwin" and os.geteuid() != 0, "needs the non-root macOS wizard fixture")
class PackageRecoveryTests(unittest.TestCase):
    @requirements("L11.2", why_not_scenario="Real terminal setup and updates on a disposable project with fake clients.")
    def test_failed_second_package_restores_first_and_retries(self):
        with e2e_support.World() as world:
            trusted_interpreter_checks(world)
            installed = world.setup(world.answers())
            self.assertEqual(0, installed.code, e2e_support.diagnostic_tail(installed.text))
            project = world.project
            expected = {name: digest((project / name).read_bytes()) for name in (GUIDE, PLANNER, FIRST_AGENT, MANIFEST, packaging.MANIFEST)}
            seed = recorded_task(world)
            self.assertEqual((0, 0, "completed"), (seed.run.open_code, seed.run.code, seed.outcome))
            self.assertEqual("released", seed.read.get("state"))
            safety.quiet(world)
            history = safety.history_dump(world, seed.project_id)
            self.assertEqual("ok", history["integrity"])
            self.assertTrue(any(key.startswith("outcome:") for key in history["rows"]))
            previous_content(world)
            for name, wanted in expected.items():
                self.assertNotEqual(wanted, digest((project / name).read_bytes()), name)

            def git(*args):
                response = world.git(*args)
                response.check_returncode()
                return response.stdout

            head = git("rev-parse", "HEAD")
            self.assertEqual("", git("status", "--porcelain", "--untracked-files=all"))
            baseline = inventory(project)
            copies = world.home / ".codex/agent-orchestration"
            protected = inventory(copies)
            self.assertTrue(protected)
            records = counts_by_kind(world)
            self.assertTrue(records["record_keys"])
            old_planner = digest((project / PLANNER).read_bytes())
            with observe_update(world) as events, failed_write(world):
                failed = update_run(world, refuses=True)
            self.assertFalse(failed.timed_out)
            self.assertTrue(events.is_file(), e2e_support.diagnostic_tail(failed.text))
            self.assertEqual(["apply " + expected[GUIDE], "denied " + old_planner, "error operation_failed"],
                             events.read_text().splitlines())
            self.assertNotEqual(0, failed.code)
            self.assertEqual("FAIL", summary_states(failed.text)[4][0])
            self.assertEqual(baseline, inventory(project))
            self.assertEqual(protected, inventory(copies))
            self.assertEqual(head, git("rev-parse", "HEAD"))
            self.assertEqual("", git("status", "--porcelain", "--untracked-files=all"))
            self.assertEqual(records, counts_by_kind(world))
            restored = safety.history_dump(world, seed.project_id)
            self.assertTrue(safety.history_kept(history, restored, exact=True))
            retry = world.update()
            self.assertFalse(retry.timed_out)
            self.assertEqual(0, retry.code, e2e_support.diagnostic_tail(retry.text))
            for name, wanted in expected.items():
                self.assertEqual(wanted, digest((project / name).read_bytes()), name)
            self.assertFalse((project / packaging.PENDING).exists())
            self.assertFalse((project / packaging.LOCK).exists())
            self.assertNotEqual(head, git("rev-parse", "HEAD"))
            self.assertEqual("", git("status", "--porcelain", "--untracked-files=all"))
            recovered = safety.history_dump(world, seed.project_id)
            self.assertTrue(safety.history_kept(history, recovered, exact=False))
            self.assertEqual("completed", safety.recovery.persisted_outcome(world, seed.run, seed.project_id))
            self.assertEqual("released", safety.recovery.capacity_read(world, seed.run).get("state"))

    @requirements("L11.2", why_not_scenario="Earlier release and real wizard in an isolated home. Refuse just before takeover.")
    def test_refusal_before_takeover_preserves_the_earlier_install(self):
        with e2e_support.World() as world:
            trusted_interpreter_checks(world)
            safety.set_up_previous(world, safety.previous_clone(world))
            prior = safety.Ctl(world, "prior")
            self.assertEqual(0, prior.host("learning-close-orchestration", "--orchestration-handle",
                                           prior.handle, "--status", "completed")[0])
            safety.quiet(world)
            root = safety.shared.state_dir(world)
            journal = root / "update-takeover.json"
            self.assertFalse(journal.exists())
            copies = world.home / ".codex/agent-orchestration"

            def git_state():
                head = world.git("rev-parse", "HEAD")
                dirty = world.git("status", "--porcelain", "--untracked-files=all")
                head.check_returncode()
                dirty.check_returncode()
                return head.stdout, dirty.stdout

            def services():
                status = safety.observe(world, ready=True)
                self.assertTrue(status.ready)
                self.assertEqual("0.8.66", status.version)
                self.assertEqual(1, len(status.pids))
                self.assertEqual(1, len(status.service_pids))
                self.assertTrue(world._service_answers(root))
                return status.pids, status.service_pids

            running = services()
            git = git_state()
            self.assertEqual("", git[1])
            baseline, protected = inventory(world.project), inventory(copies)
            history = safety.history_dump(world, prior.project_id)
            self.assertEqual("ok", history["integrity"])
            self.assertTrue(history["rows"])
            records = counts_by_kind(world)

            refuse_handover(world)
            failed = update_run(world, refuses=True)
            self.assertFalse(failed.timed_out)
            self.assertNotEqual(0, failed.code)
            self.assertEqual("FAIL", summary_states(failed.text)[4][0])
            marker = world.home / ".e2e-bin/refused.json"
            self.assertTrue(marker.is_file(), e2e_support.diagnostic_tail(failed.text))
            proof = json.loads(marker.read_bytes())
            self.assertIs(proof["ready"], True)
            self.assertRegex(proof["bound"], r"^[0-9a-f]{64}$")
            self.assertGreater(proof["persisted"], 0)
            with self.subTest(check="availability"):
                self.assertEqual(running, services())
            with self.subTest(check="journal"):
                self.assertFalse(journal.exists())
            with self.subTest(check="history"):
                self.assertTrue(safety.history_kept(history, safety.history_dump(world, prior.project_id), exact=True))
            with self.subTest(check="account"):
                self.assertEqual(records, counts_by_kind(world))
            with self.subTest(check="git"):
                self.assertEqual(git, git_state())
            for label, path, original in (("project", world.project, baseline), ("protected", copies, protected)):
                with self.subTest(check=label):
                    after = inventory(path)
                    changed = sorted(k for k in original.keys() | after.keys() if original.get(k) != after.get(k))
                    self.assertEqual(0, len(changed), f"{label} inventory differs on {len(changed)} entries")

    @requirements("L11.2", why_not_scenario="Real earlier install and native preparation isolated from service handover.")
    def test_first_preparation_accounts_for_project_and_protected_changes(self):
        with e2e_support.World() as world:
            trusted_interpreter_checks(world)
            safety.set_up_previous(world, safety.previous_clone(world))
            copies = world.home / ".codex/agent-orchestration"
            before, protected = inventory(world.project), inventory(copies)
            self.assertTrue(protected)
            result, _, published, _ = self.prepare_existing_candidate(world)
            current, after = inventory(world.project), inventory(copies)
            runtime, key = published.parent.name, published.name
            self.assertRegex(runtime, "^[0-9a-f]{64}$")
            self.assertEqual(world.project / ".codex/orchestration/.cocolo-bytecode" / runtime / key, published)
            project = digest(str(world.project.resolve()).encode())[:12]
            copy = Path(project) / runtime
            pins = Path(project) / ".pins"
            record = pins / f"{runtime}.{key}.install.json"
            lifetime = pins / (runtime + ".lifetime")
            for label, old, new in (("project", before, current), ("protected", protected, after)):
                with self.subTest(check=label):
                    self.assertTrue(old.items() <= new.items(), f"{label} lost or changed prior entries")
            folders = {item["path"] for item in result["folders_created"]}
            writes = {item["path"] for item in result["writes"]}
            self.assertFalse(result["folders_removed"])
            self.assertEqual(writes | folders, current.keys() - before.keys())
            for item in result["writes"]:
                self.assertIsNone(item["before"])
                self.assertEqual(published, (world.project / item["path"]).parent)
                self.assertEqual((stat.S_IFREG | item["mode"], item["after"]), current[item["path"]])
            for item in result["folders_created"]:
                info = (world.project / item["path"]).lstat()
                self.assertEqual((item["device"], item["inode"]), (info.st_dev, info.st_ino))
            gained = after.keys() - protected.keys()
            files = {Path(name) for name in gained if stat.S_ISREG(after[name][0])}
            outside = {name for name in files if copy not in name.parents}
            self.assertEqual({record, lifetime}, outside)
            binding = copy / ".codex/orchestration/runtime-binding.json"
            manifest = copy / MANIFEST
            bucket = copy / ".codex/orchestration/.cocolo-bytecode" / runtime / key
            compiled = bucket / "manifest.json"
            launch = json.loads((copies / binding).read_bytes())
            installed = json.loads((copies / manifest).read_bytes())
            cache = json.loads((copies / compiled).read_bytes())
            self.assertEqual(runtime, launch["runtime_digest"])
            self.assertEqual(str(world.project.resolve()), launch["project_root"])
            self.assertEqual(runtime, cache["runtime_digest"])
            bound = after[str(compiled)][1]
            self.assertEqual(bound, installed["bytecode_digest"])
            self.assertEqual(dict(launch, bytecode_digest=bound), json.loads((copies / record).read_bytes()))
            self.assertEqual(b"", (copies / lifetime).read_bytes())
            expected = {copy / path: value for path, value in installed["files"].items()}
            expected.update({bucket / (digest(name.encode()) + ".pyc"): entry["bytecode"]
                             for name, entry in cache["entries"].items()})
            for path, value in expected.items():
                self.assertEqual(value, after[str(path)][1])
            self.assertEqual(set(expected) | {binding, manifest, compiled, record, lifetime}, files)
            parents = {str(parent) for path in files for parent in path.parents if parent != Path(".")}
            self.assertEqual({str(name) for name in files} | (parents - protected.keys()), gained)

    @requirements("L11.2", why_not_scenario="Observe first creation and verify on-disk artifacts at wizard dispatch.")
    def test_cold_preparation_stays_private_before_handover(self):
        with e2e_support.World() as world:
            trusted_interpreter_checks(world)
            safety.set_up_previous(world, safety.previous_clone(world))
            safety.quiet(world)
            marker = world.home / ".e2e-bin"
            prepare = "    def prepare_bytecode_update(self) -> bool:\n"
            watch = '''        import hashlib
        project = hashlib.sha256(str(Path(self.project).resolve()).encode()).hexdigest()
        history = Path.home() / ".codex/cocolo-setup" / project
        first = Path.home() / ".e2e-bin/first-stage.json"
        def observe(event, args):
            if event != "os.mkdir" or first.exists():
                return
            name = os.path.basename(os.fsdecode(args[0]))
            if name.startswith((".cocolo-stage-", ".building-")) or name.endswith(".tmp"):
                first.write_text(json.dumps([json.loads(p.read_bytes()) for p in history.glob("*.json")]))
        sys.addaudithook(observe)
'''
            entry = "    def run_owner_cli(self, label: str, *args: str, draw=None) -> int:\n"
            refused = '''        if args[:1] == ("learning-update-takeover",) and "run" in args:
            import hashlib
            root = Path(self.project).resolve()
            project = hashlib.sha256(str(root).encode()).hexdigest()
            store = Path.home() / ".codex/cocolo-setup" / project
            decision, = (json.loads(p.read_bytes()) for p in store.glob("*.json"))
            runtime, key = decision["runtime"], decision["interpreter"]
            bucket = Path.home() / ".codex/agent-orchestration" / project[:12]
            pins = bucket / ".pins"
            destinations = {"project": root / ".codex/orchestration/.cocolo-bytecode" / runtime / key,
                            "protected": bucket / runtime, "lifetime": pins / (runtime + ".lifetime"),
                            "record": pins / f"{runtime}.{key}.install.json", "registration": pins / (runtime + ".registered")}
            visible = [name for name, path in destinations.items() if os.path.lexists(path)]
            native = inproc._NESTED[str(CLONE / "packages/codex-agents/scripts/install.py")]
            inputs, _, expected, bound = native._prepare_bytecode(root, native._bundle_files())
            writes = self.last_reply["writes"]
            folders = {(root / w["path"]).parent for w in writes if w["path"].endswith(".pyc") and w["after"]}
            folder, = folders
            data = {p.name: p.read_bytes() for p in folder.iterdir()}
            native.bytecode_runtime.verify_bytes(data, inputs, expected, bound)
            proof = dict(visible=visible, decision=decision, expected=expected, bound=bound,
                         checked={str((folder / name).relative_to(root)): hashlib.sha256(content).hexdigest()
                                  for name, content in data.items()}, writes=writes)
            (Path.home() / ".e2e-bin/cold-stage.json").write_text(json.dumps(proof))
            self.last_reply = {}
            return 2
'''
            safety.write_patches(world, [
                observe_refusal_boundary(),
                {"module": "setup_wizard.flow", "old": prepare, "new": prepare + watch},
                {"module": "setup_wizard.flow", "old": entry, "new": entry + refused},
            ])
            failed = update_run(world, refuses=True)
            self.assertFalse(failed.timed_out)
            self.assertNotEqual(0, failed.code)
            witness = marker / "cold-stage.json"
            self.assertTrue(witness.is_file(), e2e_support.diagnostic_tail(failed.text))
            proof = json.loads(witness.read_bytes())
            initial, = json.loads((marker / "first-stage.json").read_bytes())
            decision = proof["decision"]
            self.assertEqual("preparing", initial["phase"])
            self.assertEqual("prepared", decision["phase"])
            self.assertEqual(initial["run"], decision["run"])
            self.assertEqual(initial["before"], decision["before"])
            self.assertEqual(proof["expected"], decision["runtime"])
            self.assertEqual(proof["bound"], decision["bound"])
            self.assertGreater(decision["persisted"], 0)
            self.assertEqual(proof["checked"], {item["path"]: item["after"] for item in proof["writes"]})
            fence = json.loads((marker / "fence.json").read_bytes())
            self.assertEqual("fenced", fence["phase"])
            store = world.home / ".codex/cocolo-setup" / decision["project"]
            isolated = store / ("isolated-" + decision["run"])
            self.assertFalse(os.path.lexists(world.project / decision["stage"]))
            for name, value in proof["checked"].items():
                self.assertEqual(value, fence["project"][name][1])
                relative = Path(name).relative_to(decision["stage"])
                self.assertEqual(value, digest((isolated / relative).read_bytes()))
            self.assertFalse((safety.shared.state_dir(world) / "update-takeover.json").exists())
            self.assertTrue(safety.observe(world, ready=True).ready)
            self.assertEqual([], proof["visible"])

    @requirements("L11.2", why_not_scenario="Separate native installer process while the wizard holds its private pair.")
    def test_another_process_cannot_adopt_the_private_wizard_pair(self):
        from unittest.mock import patch

        with e2e_support.World() as world:
            trusted_interpreter_checks(world)
            safety.set_up_previous(world, safety.previous_clone(world))
            safety.quiet(world)
            marker = world.home / ".e2e-bin"
            entry = "    def run_owner_cli(self, label: str, *args: str, draw=None) -> int:\n"
            pause = '''        if args[:1] == ("learning-update-takeover",) and "run" in args:
            gate = Path.home() / ".e2e-bin"
            (gate / "before-run").touch()
            until = time.monotonic() + 30
            while not (gate / "other-finished").exists():
                if time.monotonic() > until:
                    raise ValueError("competing process did not finish")
                time.sleep(.05)
            (gate / "after-other").touch()
            self.last_reply = {}
            return 2
'''
            safety.write_patches(world, [{"module": "setup_wizard.flow", "old": entry, "new": entry + pause}])
            copies = world.home / ".codex/agent-orchestration"
            # Let the parent run the contender while the wizard waits. Forking
            # a pseudo-terminal from a worker thread can deadlock on macOS.
            wait = e2e_support.select.select

            def poll_terminal(*args):
                if not (marker / "before-run").exists() or (marker / "other-finished").exists():
                    return wait(*args)
                try:
                    project, protected = inventory(world.project), inventory(copies)
                    contender = python_tool(world, ROOT / "packages/codex-agents", "install.py",
                                            "prepare-bytecode", "--target", str(world.project), "--apply")
                    self.assertEqual(2, contender.returncode)
                    reply = json.loads(contender.stdout)
                    self.assertIs(reply["ready"], False)
                    self.assertIn("installation is in progress", reply["error"])
                    for key in ("writes", "folders_created", "folders_removed"):
                        self.assertEqual([], reply[key])
                    self.assertEqual(project, inventory(world.project))
                    self.assertEqual(protected, inventory(copies))
                finally:
                    (marker / "other-finished").touch()
                return wait(*args)

            with patch.object(e2e_support, "select", SimpleNamespace(select=poll_terminal)):
                failed = update_run(world, refuses=True)
            self.assertTrue((marker / "before-run").exists(), e2e_support.diagnostic_tail(failed.text))
            self.assertTrue((marker / "other-finished").exists())
            self.assertFalse(failed.timed_out)
            self.assertNotEqual(0, failed.code)
            self.assertTrue((marker / "after-other").exists())
            self.assertFalse((safety.shared.state_dir(world) / "update-takeover.json").exists())
            self.assertTrue(safety.observe(world, ready=True).ready)

    @requirements("L11.2", why_not_scenario="Kill a real earlier wizard at the durable refusal, before any recovery.")
    def test_fenced_cold_refusal_accounts_for_the_entire_project_delta(self):
        with e2e_support.World() as world:
            trusted_interpreter_checks(world)
            safety.set_up_previous(world, safety.previous_clone(world))
            prior = safety.Ctl(world, "prior")
            self.assertEqual(0, prior.host("learning-close-orchestration", "--orchestration-handle",
                                           prior.handle, "--status", "completed")[0])
            safety.quiet(world)
            marker = world.home / ".e2e-bin"
            root = world.project
            project = digest(str(root.resolve()).encode())
            copies = world.home / ".codex/agent-orchestration"
            store = world.home / ".codex/cocolo-setup" / project

            def git(*args):
                result = world.git(*args)
                result.check_returncode()
                return result.stdout

            head = git("rev-parse", "HEAD")
            self.assertEqual("", git("status", "--porcelain", "--untracked-files=all"))
            baseline, protected = inventory(root), inventory(copies)
            entry = "    def run_owner_cli(self, label: str, *args: str, draw=None) -> int:\n"
            refuse = '''        if args[:1] == ("learning-update-takeover",) and "run" in args:
            (Path.home() / ".e2e-bin/report.json").write_text(json.dumps(self.last_reply))
            self.last_reply = {}
            return 2
'''
            decision = "    _save(folder, dict(prepared, phase=phase))\n"
            stop = '''    if phase == "fenced":
        (Path.home() / ".e2e-bin/fence").touch()
        os._exit(43)
'''
            safety.write_patches(world, [
                {"module": "setup_wizard.flow", "old": entry, "new": entry + refuse},
                {"module": "setup_wizard.handover", "old": decision, "new": decision + stop},
            ])
            failed = update_run(world, refuses=True)
            self.assertFalse(failed.timed_out)
            self.assertNotEqual(0, failed.code)
            self.assertTrue((marker / "fence").exists(), e2e_support.diagnostic_tail(failed.text))
            report = json.loads((marker / "report.json").read_bytes())
            record, = store.glob("*.json")
            saved = json.loads(record.read_bytes())
            self.assertEqual("fenced", saved["phase"])
            self.assertEqual(project, saved["project"])
            self.assertEqual(saved["report"], digest((json.dumps(report, sort_keys=True, separators=(",", ":"))
                                                     + "\n").encode()))
            folder, = report["folders_created"]
            name = folder["path"]
            self.assertEqual(".cocolo-stage-" + saved["run"], name)
            self.assertEqual(name, saved["stage"])
            self.assertNotIn(name, baseline)
            info = (root / name).lstat()
            self.assertEqual((info.st_dev, info.st_ino), (folder["device"], folder["inode"]))
            files = {}
            self.assertFalse(report["folders_removed"])
            for write in report["writes"]:
                path = write["path"]
                self.assertEqual(Path(name), Path(path).parent)
                self.assertNotIn(path, files)
                self.assertIsNone(write["before"])
                self.assertEqual(0o400, write["mode"])
                self.assertRegex(write["after"], "^[a-f0-9]{64}$")
                files[path] = stat.S_IFREG | write["mode"], write["after"]
            self.assertGreater(saved["persisted"], 0)
            self.assertEqual(saved["persisted"], sum(p.endswith(".pyc") for p in files))
            self.assertEqual(baseline | {name: (stat.S_IFDIR | 0o700, None)} | files, inventory(root))
            self.assertEqual(head, git("rev-parse", "HEAD"))
            self.assertEqual("?? " + name + "/\n", git("status", "--porcelain", "--untracked-files=normal"))
            self.assertEqual(sorted("?? " + p for p in files),
                             sorted(git("status", "--porcelain", "--untracked-files=all").splitlines()))
            after = inventory(copies)
            self.assertIsNotNone(after.pop(f"{project[:12]}/.pins/bytecode-unproven.json"))
            self.assertEqual(protected, after)
            self.assertFalse((safety.shared.state_dir(world) / "update-takeover.json").exists())
            self.assertTrue(safety.observe(world, ready=True).ready)

    @requirements("L11.2", why_not_scenario="Real refusal with independent pre-dispatch, fence and isolation snapshots.")
    def test_cold_refusal_isolates_only_the_proven_project_stage(self):
        import inspect
        import textwrap
        with e2e_support.World() as world:
            trusted_interpreter_checks(world)
            safety.set_up_previous(world, safety.previous_clone(world))
            safety.quiet(world)
            marker = world.home / ".e2e-bin"
            store = world.home / ".codex/cocolo-setup" / digest(str(world.project.resolve()).encode())
            baseline = inventory(world.project)
            copies = world.home / ".codex/agent-orchestration"
            protected = inventory(copies)
            entry = "    def run_owner_cli(self, label: str, *args: str, draw=None) -> int:\n"
            refusal = '''        if args[:1] == ("learning-update-takeover",) and "run" in args:
            import hashlib, stat
''' + textwrap.indent(inspect.getsource(digest) + inspect.getsource(inventory), " " * 12) + '''
            root = Path(self.project)
            store = Path.home() / ".codex/cocolo-setup" / digest(str(root.resolve()).encode())
            saved, = (json.loads(p.read_bytes()) for p in store.glob("*.json"))
            stage = saved["stage"]
            local, remote = root / stage, store / stage
            result = dict(project=inventory(root), local=inventory(local), remote=inventory(remote),
                          local_id=local.stat().st_ino, remote_id=remote.stat().st_ino)
            (Path.home() / ".e2e-bin/pair.json").write_text(json.dumps(result))
            self.last_reply = {}
            return 2
'''
            safety.write_patches(world, [{"module": "setup_wizard.flow", "old": entry, "new": entry + refusal},
                                         observe_refusal_boundary()])
            failed = update_run(world, refuses=True)
            self.assertFalse(failed.timed_out)
            self.assertNotEqual(0, failed.code)
            self.assertTrue((marker / "fence.json").exists(), e2e_support.diagnostic_tail(failed.text))
            before = json.loads((marker / "pair.json").read_bytes())
            self.assertEqual(dict(before, phase="fenced"), json.loads((marker / "fence.json").read_bytes()))
            path, = store.glob("*.json")
            saved = json.loads(path.read_bytes())
            self.assertEqual("fenced", saved["phase"])
            self.assertGreater(saved["persisted"], 0)
            source = world.project / saved["stage"]
            isolated = store / ("isolated-" + saved["run"])
            remote = store / saved["stage"]
            self.assertFalse(os.path.lexists(source), "the cold project stage remained after confirmed refusal")
            self.assertEqual(baseline, inventory(world.project))
            self.assertEqual(protected, inventory(copies))
            for side, folder in (("local", isolated), ("remote", remote)):
                self.assertEqual(before[side + "_id"], folder.lstat().st_ino)
                self.assertEqual(before[side], {k: list(v) for k, v in inventory(folder).items()})
            self.assertTrue((store / (saved["run"] + ".isolating")).is_file())
            self.assertTrue((store / (saved["run"] + ".isolated")).is_file())
            self.assertFalse((safety.shared.state_dir(world) / "update-takeover.json").exists())
            self.assertTrue(safety.observe(world, ready=True).ready)
            # Demonstrate reversibility only in this disposable fixture after the wizard exits.
            isolated.rename(source)
            self.assertEqual(before["project"], {k: list(v) for k, v in inventory(world.project).items()})

    def rejected_isolation(self, fault):
        """Faults run only in the disposable wizard after its durable refusal."""
        with e2e_support.World() as world:
            trusted_interpreter_checks(world)
            safety.set_up_previous(world, safety.previous_clone(world))
            safety.quiet(world)
            project = digest(str(world.project.resolve()).encode())
            store = world.home / ".codex/cocolo-setup" / project
            marker = world.home / ".e2e-bin"
            refuse_handover(world)
            patches = json.loads((marker / "patches.json").read_bytes())
            move = "                    _move_once(project, self.name, self.store, destination)\n"
            if fault in ("before", "after", "collision"):
                event = '                    (Path.home() / ".e2e-bin/reached-move").touch()\n'
                stop = event + '                    os._exit(43)\n'
                replacement = stop + move if fault == "before" else move + stop
                if fault == "collision":
                    replacement = event + "                    os.mkdir(destination, 0o700, dir_fd=self.store)\n" + move
                patches.append({"module": "setup_wizard.staging", "old": move, "new": replacement})
            else:
                fence = '            decide(ticket.folder, ticket.prepared, "fenced")\n'
                action = '''            record = ticket.prepared
            store = Path.home() / ".codex/cocolo-setup" / record["project"]
            source = ticket.root / record["stage"]
            remote = store / record["stage"]
            mode = ''' + repr(fault) + '''
            if mode == "foreign":
                (source / "unknown").write_bytes(b"preserve")
            elif mode == "adopted":
                pins = Path.home() / ".codex/agent-orchestration" / record["project"][:12] / ".pins"
                (pins / (record["runtime"] + ".lock")).touch()
            elif mode == "replaced":
                source.rename(source.with_name("earlier"))
                source.mkdir(mode=0o700)
            else:
                item = next(source.glob("*.pyc")) if mode == "local" else next(remote.rglob("*.py"))
                info = item.stat()
                data = item.read_bytes()
                item.chmod(0o600)
                item.write_bytes(bytes([data[0] ^ 1]) + data[1:])
                item.chmod(info.st_mode & 0o777)
                os.utime(item, ns=(info.st_atime_ns, info.st_mtime_ns))
            (Path.home() / ".e2e-bin/fault").touch()
'''
                patches.append({"module": "setup_wizard.handover", "old": fence, "new": fence + action})
            safety.write_patches(world, patches)
            failed = update_run(world, refuses=True)
            self.assertFalse(failed.timed_out)
            self.assertNotEqual(0, failed.code)
            marker_name = "reached-move" if fault in ("before", "after", "collision") else "fault"
            self.assertTrue((marker / marker_name).is_file(), e2e_support.diagnostic_tail(failed.text))
            receipt, = store.glob("*.json")
            record = json.loads(receipt.read_bytes())
            self.assertEqual("fenced", record["phase"])
            source = world.project / record["stage"]
            target = store / ("isolated-" + record["run"])
            self.assertEqual(fault != "after", source.is_dir())
            self.assertEqual(fault in ("after", "collision"), target.is_dir())
            self.assertTrue((store / record["stage"]).is_dir())
            self.assertFalse((store / (record["run"] + ".isolated")).exists())
            if fault == "collision":
                self.assertEqual([], list(target.iterdir()))
            if fault == "foreign":
                self.assertEqual(b"preserve", (source / "unknown").read_bytes())
            if fault == "replaced":
                self.assertTrue(any((world.project / "earlier").glob("*.pyc")))
            if fault in ("before", "after"):
                self.assertTrue((store / (record["run"] + ".isolating")).is_file())
                before = inventory(world.project), inventory(store)
                safety.write_patches(world, [])
                again = update_run(world, refuses=True)
                self.assertFalse(again.timed_out)
                self.assertNotEqual(0, again.code)
                self.assertIn("could not confirm the hand-over record", " ".join(again.text.split()))
                self.assertEqual(before, (inventory(world.project), inventory(store)))
            else:
                self.assertIn("could not confirm the hand-over record", " ".join(failed.text.split()))
            self.assertFalse((safety.shared.state_dir(world) / "update-takeover.json").exists())
            self.assertTrue(safety.observe(world, ready=True).ready)

    @requirements("L11.2", why_not_scenario="Abrupt process exit on either side of an exclusive directory rename.")
    def test_interrupted_isolation_preserves_both_sides_on_restart(self):
        for fault in ("before", "after"):
            with self.subTest(fault=fault):
                self.rejected_isolation(fault)

    @requirements("L11.2", why_not_scenario="A competing empty destination or an unexpected external pin.")
    def test_isolation_never_replaces_a_destination_or_moves_a_claimed_stage(self):
        for fault in ("collision", "adopted"):
            with self.subTest(fault=fault):
                self.rejected_isolation(fault)

    @requirements("L11.2", why_not_scenario="Changed project and protected bytes with the original size and mtime.")
    def test_changed_private_contents_prevent_isolation(self):
        for fault in ("local", "remote"):
            with self.subTest(fault=fault):
                self.rejected_isolation(fault)

    @requirements("L11.2", why_not_scenario="Intervening membership or identity change after non-entry.")
    def test_changed_private_membership_prevents_isolation(self):
        for fault in ("foreign", "replaced"):
            with self.subTest(fault=fault):
                self.rejected_isolation(fault)

    @requirements("L11.2", why_not_scenario="A repeat wizard keeps the completed isolation and starts a new attempt.")
    def test_repeat_cold_refusal_preserves_the_earlier_isolated_pair(self):
        with e2e_support.World() as world:
            trusted_interpreter_checks(world)
            safety.set_up_previous(world, safety.previous_clone(world))
            safety.quiet(world)
            project = digest(str(world.project.resolve()).encode())
            store = world.home / ".codex/cocolo-setup" / project
            baseline = inventory(world.project)
            copies = world.home / ".codex/agent-orchestration"
            protected = inventory(copies)
            refuse_handover(world)
            previous, records = {}, set()
            for attempt in range(2):
                with self.subTest(attempt=attempt):
                    failed = update_run(world, refuses=True)
                    self.assertFalse(failed.timed_out)
                    self.assertNotEqual(0, failed.code)
                    current = set(store.glob("*.json"))
                    self.assertEqual(1, len(current - records), e2e_support.diagnostic_tail(failed.text))
                    path, = current - records
                    record = json.loads(path.read_bytes())
                    self.assertEqual("fenced", record["phase"])
                    self.assertGreater(record["persisted"], 0)
                    self.assertEqual(".cocolo-stage-" + record["run"], record["stage"])
                    self.assertEqual(baseline, inventory(world.project))
                    self.assertEqual(protected, inventory(copies))
                    self.assertTrue((store / record["stage"]).is_dir())
                    self.assertTrue((store / ("isolated-" + record["run"])).is_dir())
                    self.assertTrue((store / (record["run"] + ".isolated")).is_file())
                    state = inventory(store)
                    state.pop("active")
                    self.assertTrue(previous.items() <= state.items())
                    previous, records = state, current
            self.assertFalse((safety.shared.state_dir(world) / "update-takeover.json").exists())
            self.assertTrue(safety.observe(world, ready=True).ready)

    def interrupted_publication(self, point, *, contend=False):
        with e2e_support.World() as world:
            trusted_interpreter_checks(world)
            safety.set_up_previous(world, safety.previous_clone(world))
            safety.quiet(world)
            prior = safety.observe(world, ready=True)
            project = digest(str(world.project.resolve()).encode())
            store = world.home / ".codex/cocolo-setup" / project
            copies = world.home / ".codex/agent-orchestration"
            bucket = copies / project[:12]
            marker = world.home / ".e2e-bin"
            journal = safety.shared.state_dir(world) / "update-takeover.json"
            self.assertFalse(journal.exists())
            next_step = {
                "project": "                os.rename(self.name, runtime, src_dir_fd=self.store, dst_dir_fd=container)\n",
                "protected": "                host._record_bytecode_install(container, copy, binding)\n",
                "record": '                host._write_new_file(pins, runtime + ".lifetime", b"")\n',
            }[point]
            interrupt = '''                (Path.home() / ".e2e-bin/partial-publication").touch()
                os._exit(45)
'''
            safety.write_patches(world, [{"module": "setup_wizard.staging", "old": next_step,
                                          "new": interrupt + next_step}])
            first = update_run(world, refuses=True)
            self.assertFalse(first.timed_out)
            self.assertNotEqual(0, first.code)
            self.assertTrue((marker / "partial-publication").is_file(), e2e_support.diagnostic_tail(first.text))
            path, = store.glob("*.json")
            record = json.loads(path.read_bytes())
            self.assertEqual("entered", record["phase"])
            runtime, key, stage = record["runtime"], record["interpreter"], record["stage"]
            cache = world.project / ".codex/orchestration/.cocolo-bytecode" / runtime / key
            self.assertFalse(os.path.lexists(world.project / stage))
            self.assertEqual(point == "project", (store / stage).is_dir())
            self.assertEqual(point != "project", (bucket / runtime).is_dir())
            for label, directory in (("project_stage", cache), ("protected_stage", store / stage if point == "project"
                                                                 else bucket / runtime)):
                info = directory.lstat()
                self.assertEqual(record["after"][label][-1][:2], [info.st_dev, info.st_ino])
            pins = bucket / ".pins"
            installation = pins / f"{runtime}.{key}.install.json"
            self.assertEqual(point == "record", installation.is_file())
            self.assertFalse(os.path.lexists(pins / (runtime + ".lifetime")))
            self.assertFalse(os.path.lexists(pins / (runtime + ".registered")))
            self.assertFalse(journal.exists())
            managed, protected, private = inventory(world.project), inventory(copies), inventory(store)
            started = store / (record["run"] + ".promoting")
            self.assertEqual(project + ":" + record["run"] + ":" + digest(path.read_bytes()), started.read_text())
            self.assertFalse((store / (record["run"] + ".published")).exists())
            if contend:
                other = python_tool(world, ROOT / "packages/codex-agents", "install.py",
                                    "prepare-bytecode", "--target", str(world.project), "--apply")
                reply = json.loads(other.stdout)
                with self.subTest(check="blocked"):
                    self.assertEqual(2, other.returncode)
                    self.assertIs(reply["ready"], False)
                    self.assertIn("handover", reply["error"].lower())
                for key in ("writes", "folders_created", "folders_removed"):
                    with self.subTest(check=key):
                        self.assertEqual([], reply[key])
                for label, folder, expected in (("project", world.project, managed),
                                                ("protected", copies, protected), ("private", store, private)):
                    with self.subTest(check=label):
                        actual = inventory(folder)
                        changes = sum(expected.get(k) != actual.get(k) for k in expected.keys() | actual.keys())
                        self.assertEqual(0, changes, f"{label} changed on {changes} entries after native preparation")
                self.assertFalse(journal.exists())
                self.assertTrue(safety.observe(world, ready=True).ready)
            self.assertIsNotNone(protected.pop(f"{project[:12]}/.pins/bytecode-unproven.json"))
            # A new process has no authority to classify this as a never-entered refusal.
            safety.write_patches(world, [])
            second = update_run(world, refuses=True)
            self.assertFalse(second.timed_out)
            self.assertNotEqual(0, second.code)
            self.assertIn("could not confirm the hand-over record", " ".join(second.text.split()))
            self.assertEqual(managed, inventory(world.project))
            self.assertEqual(protected, inventory(copies))
            self.assertEqual(private, inventory(store))
            self.assertFalse(journal.exists())
            self.assertTrue(world._service_answers(safety.shared.state_dir(world)))
            self.assertIn("publication", " ".join(second.text.lower().split()))
            current = safety.observe(world, ready=True)
            self.assertTrue(current.ready)
            self.assertEqual((prior.pids, prior.service_pids), (current.pids, current.service_pids))

    @requirements("L11.2", why_not_scenario="Separate native writer after the wizard dies between publications.")
    def test_native_prepare_cannot_adopt_an_interrupted_wizard_publication(self):
        self.interrupted_publication("project", contend=True)

    @requirements("L11.2", why_not_scenario="Wizard exits after publishing only the project candidate.")
    def test_interrupted_project_publication_is_not_a_cold_refusal(self):
        self.interrupted_publication("project")

    @requirements("L11.2", why_not_scenario="Wizard exits after publishing the protected copy without its record.")
    def test_interrupted_protected_publication_is_not_a_cold_refusal(self):
        self.interrupted_publication("protected", contend=True)

    @requirements("L11.2", why_not_scenario="Wizard exits after recording the copy but before the lifetime file.")
    def test_interrupted_record_publication_is_not_a_cold_refusal(self):
        self.interrupted_publication("record", contend=True)

    @requirements("L11.2", why_not_scenario="All final files exist, but the receiver stopped before recording completion.")
    def test_last_publication_write_needs_its_completion_proof(self):
        with e2e_support.World() as world:
            trusted_interpreter_checks(world)
            safety.set_up_previous(world, safety.previous_clone(world))
            safety.quiet(world)
            prior = safety.observe(world, ready=True)
            marker = world.home / ".e2e-bin"
            project = digest(str(world.project.resolve()).encode())
            store = world.home / ".codex/cocolo-setup" / project
            copies = world.home / ".codex/agent-orchestration"
            bucket = copies / project[:12]
            journal = safety.shared.state_dir(world) / "update-takeover.json"
            boundary = "                ticket.publication(complete=True)\n"
            crash = '''                (Path.home() / ".e2e-bin/verified-pair").touch()
                os._exit(46)
'''
            safety.write_patches(world, [{"module": "setup_wizard.staging", "old": boundary,
                                          "new": crash + boundary}])
            failed = update_run(world, refuses=True)
            self.assertFalse(failed.timed_out)
            self.assertNotEqual(0, failed.code)
            self.assertTrue((marker / "verified-pair").exists(), e2e_support.diagnostic_tail(failed.text))
            path, = store.glob("*.json")
            record = json.loads(path.read_bytes())
            self.assertEqual("entered", record["phase"])
            runtime, key = record["runtime"], record["interpreter"]
            local = world.project / ".codex/orchestration/.cocolo-bytecode" / runtime / key
            for label, folder in (("project_stage", local), ("protected_stage", bucket / runtime)):
                info = folder.lstat()
                self.assertEqual(record["after"][label][-1][:2], [info.st_dev, info.st_ino])
            pins = bucket / ".pins"
            self.assertTrue((pins / (runtime + ".lifetime")).is_file())
            self.assertTrue((pins / f"{runtime}.{key}.install.json").is_file())
            self.assertFalse((pins / (runtime + ".registered")).exists())
            self.assertFalse(journal.exists())
            start = store / (record["run"] + ".promoting")
            done = store / (record["run"] + ".published")
            self.assertFalse(done.exists())
            self.assertEqual(project + ":" + record["run"] + ":" + digest(path.read_bytes()), start.read_text())
            baseline, protected = inventory(world.project), inventory(copies)

            def blocked(command):
                private = inventory(store)
                other = python_tool(world, ROOT / "packages/codex-agents", "install.py",
                                    command, "--target", str(world.project), "--apply")
                reply = json.loads(other.stdout)
                self.assertEqual(2, other.returncode)
                self.assertIs(reply["ready"], False)
                self.assertIn("handover", reply["error"].lower())
                for field in ("writes", "folders_created", "folders_removed"):
                    self.assertEqual([], reply[field])
                self.assertEqual(baseline, inventory(world.project))
                self.assertEqual(protected, inventory(copies))
                self.assertEqual(private, inventory(store))

            for command in ("prepare-bytecode", "install", "update"):
                with self.subTest(command=command, fault="no completion"):
                    blocked(command)
            # Loss of both receipts must not let another package writer adopt
            # the entered run. Retain the actual start file to restore it.
            saved = marker / "earlier-start"
            start.rename(saved)
            try:
                with self.subTest(fault="missing start"):
                    blocked("prepare-bytecode")
            finally:
                saved.rename(start)
            done.write_bytes(b"incomplete")
            done.chmod(0o600)
            for command in ("prepare-bytecode", "install", "update"):
                with self.subTest(command=command, fault="torn completion"):
                    blocked(command)
            private = inventory(store)
            self.assertIsNotNone(protected.pop(f"{project[:12]}/.pins/bytecode-unproven.json"))
            safety.write_patches(world, [])
            retry = update_run(world, refuses=True)
            self.assertFalse(retry.timed_out)
            self.assertNotEqual(0, retry.code)
            self.assertIn("publication", " ".join(retry.text.lower().split()))
            self.assertEqual(baseline, inventory(world.project))
            self.assertEqual(protected, inventory(copies))
            self.assertEqual(private, inventory(store))
            self.assertFalse(journal.exists())
            current = safety.observe(world, ready=True)
            self.assertTrue(current.ready)
            self.assertTrue(world._service_answers(safety.shared.state_dir(world)))
            self.assertEqual((prior.pids, prior.service_pids), (current.pids, current.service_pids))

    @requirements("L11.2", why_not_scenario="Competing native writer at dispatch and verified publication at owner entry.")
    def test_wizard_excludes_native_writer_until_both_copies_are_published(self):
        with e2e_support.World() as world:
            trusted_interpreter_checks(world)
            safety.set_up_previous(world, safety.previous_clone(world))
            safety.quiet(world)
            marker = world.home / ".e2e-bin"
            entry = "    def run_owner_cli(self, label: str, *args: str, draw=None) -> int:\n"
            compete = '''        if args[:1] == ("learning-update-takeover",) and "run" in args:
            native = inproc._NESTED[str(CLONE / "packages/codex-agents/scripts/install.py")]
            other = native._target_root(Path(self.project))
            try:
                other.claim_write()
            except native._WriterUnavailable:
                result = "busy"
            else:
                result = "acquired"
            finally:
                other.close()
            (Path.home() / ".e2e-bin/competing-writer").write_text(result)
'''
            call = "        return step(*a, **k)\n"
            observe = '''        if step.__name__ == "_run_update_takeover" and a[0].action == "run":
            import hashlib, json
            from codex_agents import host_commands as host
            root = Path(a[0].project_root).resolve()
            project = hashlib.sha256(str(root).encode()).hexdigest()
            store = Path.home() / ".codex/cocolo-setup" / project
            decision, = (json.loads(p.read_bytes()) for p in store.glob("*.json"))
            native = _NESTED[str(CLONE / "packages/codex-agents/scripts/install.py")]
            files = native._bundle_files()
            inputs, _, runtime, bound = native._prepare_bytecode(root, files)
            key = decision["interpreter"]
            live = root / ".codex/orchestration/.cocolo-bytecode" / runtime / key
            native.bytecode_runtime.verify_artifacts(live, inputs, runtime, bound)
            copy = Path.home() / ".codex/agent-orchestration" / project[:12] / runtime
            version = (native.BUNDLE_ROOT / "VERSION").read_text().strip()
            content = {name: files[host.ORCHESTRATION_PREFIX + name].read_bytes() for name in host.RUNTIME_FILES}
            problem = host.runtime_copy_problem(copy, root, _candidate=(version, content))
            proof = [decision["phase"], problem, (copy.parent / ".pins" / (runtime + ".lifetime")).is_file()]
            (Path.home() / ".e2e-bin/owner-entry.json").write_text(json.dumps(proof))
            raise SystemExit(2)
'''
            safety.write_patches(world, [
                {"module": "setup_wizard.flow", "old": entry, "new": entry + compete},
                {"module": "setup_wizard.inproc", "old": call, "new": observe + call},
            ])
            failed = update_run(world, refuses=True)
            self.assertFalse(failed.timed_out)
            self.assertNotEqual(0, failed.code)
            witness = marker / "owner-entry.json"
            self.assertTrue(witness.is_file(), e2e_support.diagnostic_tail(failed.text))
            self.assertEqual(["entered", None, True], json.loads(witness.read_bytes()))
            self.assertFalse((safety.shared.state_dir(world) / "update-takeover.json").exists())
            self.assertTrue(safety.observe(world, ready=True).ready)
            self.assertEqual("busy", (marker / "competing-writer").read_text())
            store = world.home / ".codex/cocolo-setup" / digest(str(world.project.resolve()).encode())
            path, = store.glob("*.json")
            started = store / (path.stem + ".promoting")
            done = store / (path.stem + ".published")
            self.assertEqual(digest(started.read_bytes()), done.read_text())
            other = python_tool(world, ROOT / "packages/codex-agents", "install.py",
                                "prepare-bytecode", "--target", str(world.project), "--apply")
            self.assertEqual(0, other.returncode, e2e_support.diagnostic_tail(other.stdout))
            self.assertEqual([], json.loads(other.stdout)["writes"])

    @requirements("L11.2", why_not_scenario="Disposable 0.8.66 wizard stops before dispatch or loses the receiver reply.")
    def test_takeover_entry_distinguishes_refusal_from_a_lost_reply(self):
        import inspect
        import textwrap
        for entered in (False, True):
            with self.subTest(entered=entered), e2e_support.World() as world:
                trusted_interpreter_checks(world)
                safety.set_up_previous(world, safety.previous_clone(world))
                safety.quiet(world)
                project = digest(str(world.project.resolve()).encode())
                store = world.home / ".codex/cocolo-setup" / project
                copies = world.home / ".codex/agent-orchestration"
                marker = world.home / ".e2e-bin"
                baseline = inventory(world.project)
                receiver = marker / "at-receiver.json"
                transient = f"{project[:12]}/.pins/bytecode-unproven.json"
                self.assertNotIn(transient, inventory(copies))
                entry = "    def run_owner_cli(self, label: str, *args: str, draw=None) -> int:\n"
                observe = '''        if args[:1] == ("learning-update-takeover",) and "run" in args:
            import hashlib, json, os, stat
            from pathlib import Path
''' + textwrap.indent(inspect.getsource(digest) + inspect.getsource(inventory), " " * 12) + '''
            result = self.last_reply
            root = Path(self.project)
            copies = Path.home() / ".codex/agent-orchestration"
            current = inventory(copies)
            key = digest(str(root.resolve()).encode())
            current.pop(f"{key[:12]}/.pins/bytecode-unproven.json", None)
            checked = [w for w in result["writes"] if w["after"] and w["path"].endswith(".pyc")
                       and digest((root / w["path"]).read_bytes()) == w["after"]]
            folder = Path.home() / ".codex/cocolo-setup" / key
            snapshot = dict(project=inventory(root), protected=current,
                            ready=result["ready"], bound=result["bytecode_digest"],
                            persisted=len(checked), decisions=[json.loads(p.read_bytes()) for p in folder.glob("*.json")])
            (Path.home() / ".e2e-bin" / "pre-dispatch.json").write_text(json.dumps(snapshot))
'''
                if not entered:
                    observe += '''            self.last_reply = {}
            return 2
'''
                # Let the real in-process receiver and CLI dispatch run. Stop at
                # the owner handler before service effects, without a JSON reply.
                call = "        return _CLI[0].main()\n"
                lost = '''        if args[:1] == ["learning-update-takeover"] and "run" in args:
            def interrupt(parsed):
                import hashlib, json
                key = hashlib.sha256(str(Path(parsed.project_root).resolve()).encode()).hexdigest()
                folder = Path.home() / ".codex/cocolo-setup" / key
                seen = [json.loads(p.read_bytes()) for p in folder.glob("*.json")]
                (Path.home() / ".e2e-bin/at-receiver.json").write_text(json.dumps(seen))
                raise SystemExit(2)
            _CLI[0]._run_update_takeover = interrupt
'''
                safety.write_patches(world, [
                    {"module": "setup_wizard.flow", "old": entry, "new": entry + observe},
                    {"module": "setup_wizard.inproc", "old": call, "new": lost + call},
                    observe_refusal_boundary(),
                ])
                failed = update_run(world, refuses=True)
                self.assertFalse(failed.timed_out)
                self.assertNotEqual(0, failed.code)
                witness = marker / "pre-dispatch.json"
                self.assertTrue(witness.is_file(), e2e_support.diagnostic_tail(failed.text))
                state = json.loads(witness.read_bytes())
                self.assertIs(state["ready"], True)
                self.assertRegex(state["bound"], "^[a-f0-9]{64}$")
                self.assertGreater(state["persisted"], 0)
                self.assertEqual(entered, receiver.is_file(), e2e_support.diagnostic_tail(failed.text))
                if entered:
                    self.assertEqual(state["project"], {k: list(v) for k, v in inventory(world.project).items()})
                else:
                    fence = json.loads((marker / "fence.json").read_bytes())
                    self.assertEqual("fenced", fence["phase"])
                    self.assertEqual(state["project"], fence["project"])
                    self.assertEqual(baseline, inventory(world.project))
                    isolated = store / ("isolated-" + state["decisions"][0]["run"])
                    self.assertEqual(fence["local"], {k: list(v) for k, v in inventory(isolated).items()})
                self.assertEqual(state["protected"], {k: list(v) for k, v in inventory(copies).items()})
                self.assertFalse((safety.shared.state_dir(world) / "update-takeover.json").exists())
                self.assertTrue(safety.observe(world, ready=True).ready)
                self.assertEqual(1, len(state["decisions"]))
                intent, = state["decisions"]
                self.assertEqual("prepared", intent["phase"])
                self.assertEqual(state["bound"], intent["bound"])
                self.assertEqual(state["persisted"], intent["persisted"])
                self.assertEqual(project, intent["project"])
                self.assertRegex(intent["run"], "^[0-9a-f]{32}$")
                self.assertNotEqual(intent["before"], intent["after"])
                answer = dict(intent, phase="entered" if entered else "fenced")
                self.assertEqual(answer, json.loads((store / (intent["run"] + ".json")).read_bytes()))
                if entered:
                    self.assertEqual([answer], json.loads(receiver.read_bytes()))

    @requirements("L11.2", why_not_scenario="Real wizard process exits during private preparation before verification.")
    def test_early_preparation_restart_keeps_unverified_work_intact(self):
        mark = ("        self.note_persisting(self.python_argv(str(native), 'prepare-bytecode', "
                "'--target', self.project, '--apply'))\n")
        verify = "                ticket = prepared(self.last_reply) if prepared else None\n"
        for point in ("before marking", "after marking", "after staging"):
            with self.subTest(point=point), e2e_support.World() as world:
                trusted_interpreter_checks(world)
                safety.set_up_previous(world, safety.previous_clone(world))
                safety.quiet(world)
                key = digest(str(world.project.resolve()).encode())
                copies = world.home / ".codex/agent-orchestration"
                pending = copies / key[:12] / ".pins/bytecode-unproven.json"
                store = world.home / ".codex/cocolo-setup" / key
                journal = safety.shared.state_dir(world) / "update-takeover.json"
                marker = world.home / ".e2e-bin"
                self.assertFalse(pending.exists())
                self.assertFalse(journal.exists())
                earlier = safety.observe(world, ready=True)
                self.assertTrue(earlier.ready)
                refuse_handover(world)
                patches = json.loads((marker / "patches.json").read_bytes())
                old = verify if point == "after staging" else mark
                indent = old[:len(old) - len(old.lstrip())]
                stop = (indent + '(Path.home() / ".e2e-bin/early-stop").touch()\n' + indent + 'os._exit(42)\n')
                new = old + stop if point == "after marking" else stop + old
                safety.write_patches(world, patches + [{"module": "setup_wizard.flow", "old": old, "new": new}])
                first = update_run(world, refuses=True)
                self.assertFalse(first.timed_out)
                self.assertNotEqual(0, first.code)
                self.assertTrue((marker / "early-stop").is_file(), e2e_support.diagnostic_tail(first.text))
                self.assertFalse(journal.exists())
                path, = store.glob("*.json")
                intent = json.loads(path.read_bytes())
                self.assertEqual("preparing", intent["phase"])
                self.assertNotIn("after", intent)
                self.assertEqual(key, intent["project"])
                self.assertEqual(point != "before marking", pending.is_file())
                for folder in (store, world.project):
                    self.assertEqual(point == "after staging", (folder / intent["stage"]).exists())

                def state():
                    return [(data, {k: (root / k).lstat().st_ino for k in data})
                            for root in (world.project, copies, store) for data in (inventory(root),)]

                original = state()
                refuse_handover(world)
                proof = '        if status == 0:\n            self.bytecode_unproven.discard(project)\n'
                patches = json.loads((marker / "patches.json").read_bytes())
                observed = proof + '            (Path.home() / ".e2e-bin/installed-verified").touch()\n'
                safety.write_patches(world, patches + [{"module": "setup_wizard.flow", "old": proof, "new": observed}])
                second = update_run(world, refuses=True)
                self.assertEqual(point != "before marking", (marker / "installed-verified").is_file())
                self.assertFalse(second.timed_out)
                self.assertNotEqual(0, second.code)
                self.assertFalse((marker / "refused.json").exists())
                self.assertFalse(journal.exists())
                current = safety.observe(world, ready=True)
                self.assertTrue(current.ready)
                self.assertEqual(earlier.pids, current.pids)
                self.assertEqual(earlier.service_pids, current.service_pids)
                self.assertTrue(world._service_answers(safety.shared.state_dir(world)))
                self.assertEqual(point != "before marking", pending.is_file())
                self.assertTrue(original == state(), "retry changed an inventory or inode")
                self.assertIn("interrupted before verification", second.text)

    @requirements("L11.2", why_not_scenario="Restart a real earlier update after abrupt wizard process exit.")
    def test_restarted_wizard_distinguishes_interruption_before_and_after_entry(self):
        for entered in (False, True):
            with self.subTest(entered=entered), e2e_support.World() as world:
                trusted_interpreter_checks(world)
                safety.set_up_previous(world, safety.previous_clone(world))
                safety.quiet(world)
                project = digest(str(world.project.resolve()).encode())
                store = world.home / ".codex/cocolo-setup" / project
                copies = world.home / ".codex/agent-orchestration"
                journal = safety.shared.state_dir(world) / "update-takeover.json"
                transient = f"{project[:12]}/.pins/bytecode-unproven.json"
                self.assertFalse(journal.exists())
                old = "        return _CLI[0].main()\n" if entered else (
                    "    def run_owner_cli(self, label: str, *args: str, draw=None) -> int:\n")
                crash = '''        if tuple(args[:1]) == ("learning-update-takeover",) and "run" in args:
            (Path.home() / ".e2e-bin/crash-site").touch()
            os._exit(42)
'''
                safety.write_patches(world, [{
                    "module": "setup_wizard.inproc" if entered else "setup_wizard.flow",
                    "old": old, "new": crash + old if entered else old + crash,
                }])
                first = update_run(world, refuses=True)
                self.assertFalse(first.timed_out)
                self.assertNotEqual(0, first.code)
                self.assertTrue((world.home / ".e2e-bin/crash-site").exists(), e2e_support.diagnostic_tail(first.text))
                path, = store.glob("*.json")
                prior = json.loads(path.read_bytes())
                self.assertEqual("entered" if entered else "prepared", prior["phase"])
                self.assertGreater(prior["persisted"], 0)
                self.assertFalse(journal.exists())
                managed, protected = inventory(world.project), inventory(copies)
                self.assertIsNotNone(protected.pop(transient))
                # A new wizard cannot use the previous Python process's in-memory ticket.
                # Stop the second attempt before owner effects, after verifying reuse.
                refuse_handover(world)
                second = update_run(world, refuses=True)
                self.assertFalse(second.timed_out)
                self.assertNotEqual(0, second.code)
                marker = world.home / ".e2e-bin/refused.json"
                self.assertTrue(marker.is_file(), e2e_support.diagnostic_tail(second.text))
                self.assertEqual({"ready": True, "bound": prior["bound"], "persisted": 0},
                                 json.loads(marker.read_bytes()))
                self.assertFalse(journal.exists())
                self.assertTrue(safety.observe(world, ready=True).ready)
                self.assertEqual(managed, inventory(world.project))
                self.assertEqual(protected, inventory(copies))
                next_path, = set(store.glob("*.json")) - {path}
                second_record = json.loads(next_path.read_bytes())
                self.assertEqual("fenced", second_record["phase"])
                self.assertNotEqual(prior["run"], second_record["run"])
                self.assertEqual(dict(prior, phase="entered" if entered else "fenced"), json.loads(path.read_bytes()))

    def prepare_existing_candidate(self, world):
        prepared = python_tool(world, ROOT / "packages/codex-agents", "install.py",
                               "prepare-bytecode", "--target", str(world.project), "--apply")
        self.assertEqual(0, prepared.returncode, e2e_support.diagnostic_tail(prepared.stderr))
        receipt = json.loads(prepared.stdout)
        self.assertTrue(receipt["ready"])
        path = next(world.project / w["path"] for w in receipt["writes"] if w["path"].endswith(".pyc"))
        published = path.parent
        identity = published.stat().st_ino, path.stat().st_ino
        return receipt, path, published, identity

    @requirements("L11.2", why_not_scenario="Real earlier project with a fully verified candidate already present.")
    def test_refusal_reuses_a_completed_candidate_without_replacing_it(self):
        with e2e_support.World() as world:
            trusted_interpreter_checks(world)
            safety.set_up_previous(world, safety.previous_clone(world))
            receipt, path, published, identity = self.prepare_existing_candidate(world)
            project = inventory(world.project)
            copies = world.home / ".codex/agent-orchestration"
            protected = inventory(copies)
            self.assertTrue(protected)
            refuse_handover(world)
            failed = update_run(world, refuses=True)
            self.assertFalse(failed.timed_out)
            self.assertNotEqual(0, failed.code)
            marker = world.home / ".e2e-bin/refused.json"
            self.assertTrue(marker.is_file(), e2e_support.diagnostic_tail(failed.text))
            proof = json.loads(marker.read_bytes())
            self.assertEqual({"ready": True, "bound": receipt["bytecode_digest"], "persisted": 0}, proof)
            self.assertEqual(identity, (published.stat().st_ino, path.stat().st_ino))
            self.assertEqual(project, inventory(world.project))
            self.assertEqual(protected, inventory(copies))

    @requirements("L11.2", why_not_scenario="Real candidate reuse and interrupted cache in a disposable older install.")
    def test_refusal_retains_existing_candidate_and_interrupted_preparation(self):
        with e2e_support.World() as world:
            trusted_interpreter_checks(world)
            safety.set_up_previous(world, safety.previous_clone(world))
            _, path, published, identity = self.prepare_existing_candidate(world)
            interrupted = published.parent / ".building-1234567890abcdef"
            interrupted.mkdir(mode=0o700)
            fragment = interrupted / path.name
            fragment.write_bytes(path.read_bytes())
            fragment.chmod(0o400)
            copies = world.home / ".codex/agent-orchestration"
            baseline, protected = inventory(world.project), inventory(copies)
            self.assertTrue(protected)
            status = world.git("status", "--porcelain", "--untracked-files=all")
            status.check_returncode()
            # No previous operation owns this extra fragment. Never allow
            # the disposable upgrade to cross the takeover boundary.
            head = world.git("rev-parse", "HEAD")
            head.check_returncode()
            refuse_handover(world, observe_persistence=True)
            failed = update_run(world, refuses=True)
            self.assertFalse(failed.timed_out)
            self.assertNotEqual(0, failed.code)
            marker = world.home / ".e2e-bin/refused.json"
            with self.subTest(check="no takeover"):
                self.assertFalse(marker.exists(), marker.read_text() if marker.is_file() else "")
            with self.subTest(check="no persistence"):
                self.assertFalse((world.home / ".e2e-bin/persistence-started").exists())
            with self.subTest(check="refusal"):
                self.assertIn("unfinished setup files", " ".join(failed.text.lower().split()),
                              e2e_support.diagnostic_tail(failed.text))
            self.assertFalse((safety.shared.state_dir(world) / "update-takeover.json").exists())
            self.assertEqual(identity, (published.stat().st_ino, path.stat().st_ino))
            self.assertEqual(protected, inventory(copies))
            with self.subTest(check="interrupted"):
                self.assertTrue(fragment.is_file())
            with self.subTest(check="project"):
                self.assertEqual(baseline, inventory(world.project))
            with self.subTest(check="git"):
                after = world.git("status", "--porcelain", "--untracked-files=all")
                after.check_returncode()
                self.assertEqual(status.stdout, after.stdout)
                current = world.git("rev-parse", "HEAD")
                current.check_returncode()
                self.assertEqual(head.stdout, current.stdout)
