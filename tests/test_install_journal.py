"""B4t-0/10: a process dying during Codex publication can resume through update."""

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest
from types import SimpleNamespace
from unittest import mock

from test_framework import requirements
from test_install import git, installed_base, installer, make_target
from test_setup_wizard_refusals import make_wizard
from setup_wizard import effects, steps
from setup_wizard.terminal import Stop


PENDING = Path('.codex/orchestration/install-pending.json')
CRASH = """
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location('crash_installer', sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
real = module._atomic_write_managed
point = sys.argv[3]
remaining = int(point) if point.isdigit() else -1
def write(*args, **kwargs):
    global remaining
    real(*args, **kwargs)
    remaining -= 1
    if remaining == 0:
        os._exit(73)
module._atomic_write_managed = write
real_unlink, real_rmdir = module._unlink_managed, module._rmdir_managed
def unlink(target, relative, *args, **kwargs):
    real_unlink(target, relative, *args, **kwargs)
    if ((point == 'obsolete-unlink' and relative == '.agents/retired.txt') or
            (point == 'obsolete-cache-unlink' and '/.cocolo-bytecode/' in relative)):
        os._exit(73)
def rmdir(target, relative, *args, **kwargs):
    real_rmdir(target, relative, *args, **kwargs)
    if point == 'obsolete-rmdir' and '/.cocolo-bytecode/' in relative:
        os._exit(73)
module._unlink_managed, module._rmdir_managed = unlink, rmdir
command = sys.argv[4] if len(sys.argv) > 4 else 'update'
sys.argv = [sys.argv[1], command, '--target', sys.argv[2], '--apply']
sys.exit(module.main())
"""


class HandoverDecisionTests(unittest.TestCase):
    @requirements("L11.2", why_not_scenario="Two independent wizard attempts on the same project and recovery phase.")
    def test_wizard_excludes_a_second_attempt_until_registration_then_allows_retry(self):
        import fcntl
        import tempfile
        from setup_wizard import inproc

        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        project = base / "project"
        project.mkdir()
        other = base / "other"
        other.mkdir()
        self.enterContext(mock.patch.object(inproc, "sink", None))
        install = effects.installer()
        events = []

        def wizard(root, label):
            candidate = make_wizard()

            def selected(path):
                candidate.project = path
                candidate.install_exists = True
                candidate.takeover_plan = {"takeover": "resume", "phase": "authorized"}

            candidate.step_project = selected
            candidate.step_providers = lambda: True
            for name in ("settle_legacy_state", "step_checks", "init_logdir", "prove_left_unproven",
                         "step_billing", "step_profile", "step_commands", "step_bytecode_proof", "step_done"):
                setattr(candidate, name, lambda: None)
            candidate.step_install = lambda: events.append((label, "install")) or True
            candidate.step_collector = lambda: events.append((label, "register"))
            return lambda: candidate.run_steps(str(root)), candidate

        def probe(when):
            fd = os.open(project, os.O_RDONLY | os.O_DIRECTORY)
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    events.append((when, "busy"))
                else:
                    events.append((when, "available"))
            finally:
                os.close(fd)

        def compete(when):
            probe(when)
            run, _ = wizard(project, "competing")
            try:
                run()
            except Stop as exc:
                self.assertEqual(1, exc.code)
                self.assertIn("in progress", exc.message)
                events.append((when, "refused"))

        def publish():
            compete("before")
            run, _ = wizard(other, "unrelated")
            run()
            with mock.patch.object(install, "_operate", side_effect=lambda *a, **kw: probe("apply")):
                install.operate("install", project, apply=True)
            compete("after")
            return True

        run, first = wizard(project, "original")
        first.step_install = publish
        first.step_collector = lambda: compete("registration")
        run()
        probe("closed")
        retry, _ = wizard(project, "retry")
        retry()
        self.assertEqual([
            ("before", "busy"), ("before", "refused"), ("unrelated", "install"), ("unrelated", "register"),
            ("apply", "busy"), ("after", "busy"), ("after", "refused"),
            ("registration", "busy"), ("registration", "refused"), ("closed", "available"),
            ("retry", "install"), ("retry", "register"),
        ], events)

        for step in ("step_install", "step_collector"):
            run, interrupted = wizard(project, "interrupted")
            setattr(interrupted, step, mock.Mock(side_effect=Stop(1, "interruption")))
            with self.assertRaisesRegex(Stop, "interruption"):
                run()
            probe(step)
            self.assertEqual((step, "available"), events[-1])

    @requirements("L11.2", why_not_scenario="Same-length file changes after preparation, with the same containing folder.")
    def test_in_place_file_changes_prevent_entry_and_restart_fencing(self):
        from setup_wizard import handover
        import tempfile
        for target in ("project", "protected", "record", "lifetime"):
            for restart in (False, True):
                with self.subTest(target=target, restart=restart), tempfile.TemporaryDirectory() as temp:
                    home = Path(temp).resolve()
                    root = home / "project"
                    root.mkdir()
                    project = hashlib.sha256(str(root).encode()).hexdigest()
                    runtime, interpreter = "a" * 64, "b" * 64
                    cache = Path(".codex/orchestration/.cocolo-bytecode") / runtime / interpreter
                    copies = home / ".codex/agent-orchestration" / project[:12]
                    paths = {
                        "project": root / cache / "sample.pyc",
                        "protected": copies / runtime / ".codex/orchestration/part/example.py",
                        "record": copies / ".pins" / f"{runtime}.{interpreter}.install.json",
                        "lifetime": copies / ".pins" / (runtime + ".lifetime"),
                    }
                    path = paths[target]
                    args = ["learning-update-takeover", "--project-root", str(root), "--action", "run"]
                    with handover.preparation(home, root, runtime, interpreter) as verified:
                        for item in paths.values():
                            item.parent.mkdir(parents=True, exist_ok=True)
                            item.write_bytes(b"first")
                        ticket = verified({"ready": True, "bytecode_digest": "c" * 64, "writes": []})
                        info = path.stat()
                        path.write_bytes(b"later")
                        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
                        self.assertEqual(info.st_ino, path.stat().st_ino)
                        if not restart:
                            with handover.dispatch(ticket, args), self.assertRaises(ValueError):
                                handover.receive(args)
                    if restart:
                        with self.assertRaises(ValueError), handover.preparation(home, root, runtime, interpreter):
                            self.fail("an older preparation changed")
                    store = home / ".codex/cocolo-setup" / project
                    receipt, = store.glob("*.json")
                    self.assertEqual("prepared" if restart else "fenced", json.loads(receipt.read_bytes())["phase"])
                    self.assertEqual(b"later", path.read_bytes())

    @requirements("L11.2", why_not_scenario="Crash between the two durable writes of the wizard decision.")
    def test_interrupted_decision_publication_never_reopens_the_older_request(self):
        from setup_wizard import handover
        import sys
        import tempfile

        child = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from setup_wizard import handover
home = Path(sys.argv[2])
root = home / "project"
with handover.preparation(home, root, "a" * 64, "b" * 64) as verified:
    ticket = verified({"ready": True, "bytecode_digest": "c" * 64, "writes": []})
    publish = handover._publish
    def interrupted(folder, name, content, **kwargs):
        publish(folder, name, content, **kwargs)
        if name == "active":
            os._exit(42)
    handover._publish = interrupted
    args = ["learning-update-takeover", "--project-root", str(root), "--action", "run"]
    with handover.dispatch(ticket, args):
        if sys.argv[3] == "entered":
            handover.receive(args)
"""
        for phase in ("entered", "fenced"):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as directory:
                home = Path(directory).resolve()
                root = home / "project"
                root.mkdir()
                result = subprocess.run([sys.executable, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null",
                                         "-c", child, str(Path(handover.__file__).resolve().parents[1]), str(home),
                                         phase], capture_output=True, timeout=15)
                self.assertEqual(42, result.returncode, result.stderr)
                key = hashlib.sha256(str(root).encode()).hexdigest()
                store = home / ".codex/cocolo-setup" / key
                path, = store.glob("*.json")
                record = json.loads(path.read_bytes())
                self.assertEqual("prepared", record["phase"])
                updated = json.dumps(dict(record, phase=phase), sort_keys=True, separators=(",", ":")) + "\n"
                self.assertEqual(record["run"] + ":" + hashlib.sha256(updated.encode()).hexdigest(),
                                 (store / "active").read_text())
                before = {p.name: p.read_bytes() for p in store.iterdir()}
                with handover.locked(home, key) as folder:
                    for late in ("entered", "fenced"):
                        with self.assertRaises(ValueError):
                            handover.decide(folder, record, late)
                with self.assertRaises(ValueError), handover.preparation(home, root, "a" * 64, "b" * 64):
                    self.fail("overwrote a torn decision")
                self.assertEqual(before, {p.name: p.read_bytes() for p in store.iterdir()})
                self.assertEqual([], list(root.iterdir()))

    @requirements("L11.2", why_not_scenario="Reopen private handover records with incomplete or changed evidence.")
    def test_restart_refuses_missing_partial_changed_or_busy_decisions(self):
        from setup_wizard import handover
        import tempfile
        for problem in ("missing", "truncated", "changed", "other project", "folder replaced", "concurrent"):
            with self.subTest(problem=problem), tempfile.TemporaryDirectory() as temp:
                home = Path(temp).resolve()
                root = home / "project"
                root.mkdir()
                runtime, interpreter = "a" * 64, "b" * 64
                key = hashlib.sha256(str(root).encode()).hexdigest()
                store = home / ".codex/cocolo-setup" / key
                candidate = root / ".codex/orchestration/.cocolo-bytecode" / runtime / interpreter
                with handover.preparation(home, root, runtime, interpreter) as verified:
                    candidate.mkdir(parents=True)
                    verified({"ready": True, "bytecode_digest": "c" * 64, "writes": []})
                receipt, = store.glob("*.json")
                original = json.loads(receipt.read_bytes())
                if problem == "missing":
                    receipt.rename(home / "saved")
                if problem == "truncated":
                    receipt.write_bytes(b"{")
                if problem in ("changed", "other project"):
                    field = "bound" if problem == "changed" else "project"
                    original[field] = "d" * 64
                    receipt.write_bytes((json.dumps(original, sort_keys=True, separators=(",", ":")) + "\n").encode())
                if problem == "folder replaced":
                    candidate.rename(candidate.with_name("previous"))
                    candidate.mkdir()
                before = {p.name: p.read_bytes() for p in store.iterdir()}
                lock = handover.locked(home, key) if problem == "concurrent" else contextlib.nullcontext()
                with lock, self.assertRaises((OSError, ValueError)):
                    with handover.preparation(home, root, runtime, interpreter):
                        self.fail("a new preparation started from uncertain prior evidence")
                self.assertEqual(before, {p.name: p.read_bytes() for p in store.iterdir()})
                self.assertTrue(candidate.is_dir())

    @requirements("L11.2", why_not_scenario="Observe intent before preparation and change a disposable directory before entry.")
    def test_receiver_refuses_a_replaced_prepared_directory(self):
        from setup_wizard import handover
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            root = home / "project"
            root.mkdir()
            runtime, interpreter = "a" * 64, "b" * 64
            bucket = root / ".codex/orchestration/.cocolo-bytecode" / runtime / interpreter
            key = hashlib.sha256(str(root).encode()).hexdigest()
            store = home / ".codex/cocolo-setup" / key
            args = ["learning-update-takeover", "--project-root", str(root), "--action", "run"]
            with handover.preparation(home, root, runtime, interpreter) as verified:
                receipt, = store.glob("*.json")
                intent = json.loads(receipt.read_bytes())
                self.assertEqual("preparing", intent["phase"])
                self.assertIsNone(intent["before"]["project"][-1])
                self.assertFalse(bucket.exists())
                bucket.mkdir(parents=True)
                ticket = verified({"ready": True, "bytecode_digest": "c" * 64, "writes": []})
                prepared = json.loads(receipt.read_bytes())
                self.assertEqual("prepared", prepared["phase"])
                self.assertEqual(intent["before"], prepared["before"])
                self.assertEqual(bucket.stat().st_ino, prepared["after"]["project"][-1][1])
                earlier = bucket.with_name("previous")
                bucket.rename(earlier)
                bucket.mkdir()
                self.assertNotEqual(earlier.stat().st_ino, bucket.stat().st_ino)
                with handover.dispatch(ticket, args):
                    with self.assertRaises(ValueError):
                        handover.receive(args)
                self.assertEqual(dict(prepared, phase="fenced"), json.loads(receipt.read_bytes()))
                self.assertTrue(earlier.is_dir())
                self.assertTrue(bucket.is_dir())

    @requirements("L11.2", why_not_scenario="Real process exit while holding a disposable setup decision lock.")
    def test_receiver_and_refusal_exclude_each_other_after_process_exit(self):
        from setup_wizard import handover
        import sys
        import tempfile

        child = """
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from setup_wizard import handover
prepared = json.loads(sys.argv[3])
with handover.locked(Path(sys.argv[2]), prepared["project"]) as folder:
    if sys.argv[4] != "prepared":
        handover.decide(folder, prepared, sys.argv[4])
    os._exit(42)
"""
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            project = hashlib.sha256(b"project").hexdigest()
            for phase in ("prepared", "entered", "fenced"):
                with self.subTest(phase=phase):
                    intent = dict(run=os.urandom(16).hex(), project=project, phase="preparing", before={})
                    prepared = dict(intent, phase="prepared", after={}, bound="a" * 64, persisted=1)
                    with handover.locked(home, project) as folder:
                        handover.begin(folder, intent)
                        handover.ready(folder, intent, prepared)
                        with self.assertRaises(BlockingIOError), handover.locked(home, project):
                            self.fail("a second writer entered")
                    result = subprocess.run([sys.executable, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null",
                                             "-c", child, str(Path(handover.__file__).resolve().parents[1]),
                                             str(home), json.dumps(prepared), phase], capture_output=True, timeout=15)
                    self.assertEqual(42, result.returncode, result.stderr)
                    with handover.locked(home, project) as folder:
                        path = home / ".codex/cocolo-setup" / project / (intent["run"] + ".json")
                        prior = path.stat().st_ino, path.read_bytes()
                        self.assertEqual(phase, handover.observe(folder, prepared))
                        self.assertEqual(prior, (path.stat().st_ino, path.read_bytes()))
                        if phase == "prepared":
                            handover.decide(folder, prepared, "fenced")
                        expected = "entered" if phase == "entered" else "fenced"
                        for late in ("entered", "fenced"):
                            with self.assertRaises(ValueError):
                                handover.decide(folder, prepared, late)
                        self.assertEqual(expected, handover.observe(folder, prepared))
                        path.write_bytes(b"incomplete")
                        with self.assertRaises(ValueError):
                            handover.observe(folder, prepared)
                        with self.assertRaises(ValueError):
                            handover.decide(folder, prepared, "fenced")
                        self.assertEqual(b"incomplete", path.read_bytes())

    def staged_handover(self, home, root, runtime, interpreter, *, finish=True):
        """One private (staged) hand-over for one release on real disposable folders, published the way a successful
        install leaves it: both stages moved into place, the install record and lifetime pin written and both
        publication markers present (finish=False stops before the final marker)."""
        from setup_wizard import handover
        project = hashlib.sha256(str(root).encode()).hexdigest()
        store = home / ".codex/cocolo-setup" / project
        bucket = home / ".codex/agent-orchestration" / project[:12]
        args = ["learning-update-takeover", "--project-root", str(root), "--action", "run"]
        with handover.preparation(home, root, runtime, interpreter, private=True) as verified:
            pair = handover.preparing()
            self.assertIsNotNone(pair)
            (root / pair.name).mkdir(mode=0o700)
            (root / pair.name / "module.pyc").write_bytes(b"bytecode")
            (store / pair.name).mkdir(mode=0o700)
            (store / pair.name / "module.py").write_bytes(b"source")
            pair.after = pair.snapshot()

            def publish(ticket):
                ticket.publication(complete=False)
                cache = root / ".codex/orchestration/.cocolo-bytecode" / runtime
                cache.mkdir(parents=True)
                (root / pair.name).rename(cache / interpreter)
                bucket.mkdir(parents=True, exist_ok=True)
                (store / pair.name).rename(bucket / runtime)
                pins = bucket / ".pins"
                pins.mkdir(exist_ok=True)
                (pins / f"{runtime}.{interpreter}.install.json").write_bytes(b"{}")
                (pins / (runtime + ".lifetime")).write_bytes(b"")
                if finish:
                    ticket.publication(complete=True)
            pair.publish = publish
            ticket = verified({"ready": True, "bytecode_digest": "c" * 64, "writes": []})
            with handover.dispatch(ticket, args):
                handover.receive(args)
                handover.publish()
        self.assertFalse((root / pair.name).exists())
        self.assertFalse((store / pair.name).exists())
        return store

    @requirements("L11.2", why_not_scenario="Two successive staged hand-overs of different releases on disposable folders.")
    def test_a_completed_staged_handover_of_an_earlier_release_lets_the_next_release_prepare(self):
        """110H (D1813): the owner's update after a successful staged hand-over stopped at "update hand-over not
        finished". 110H-1: an earlier record whose publication is complete is judged against the runtime and
        interpreter recorded in it, not the incoming release's, so a completed, moved hand-over of a different
        release lets the next preparation begin a new record (ordinary native verification still follows)."""
        from setup_wizard import handover
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            root = home / "project"
            root.mkdir()
            older, newer, interpreter = "a" * 64, "d" * 64, "b" * 64
            store = self.staged_handover(home, root, older, interpreter)
            first, = store.glob("*.json")
            self.assertEqual("entered", json.loads(first.read_bytes())["phase"])
            with handover.preparation(home, root, newer, interpreter, private=True):
                run = (store / "active").read_text().split(":")[0]
                record = json.loads((store / (run + ".json")).read_bytes())
                self.assertEqual(("preparing", newer, interpreter), (record["phase"], record["runtime"],
                                                                     record["interpreter"]))
                self.assertNotEqual(first.name, run + ".json")
                self.assertEqual(".cocolo-stage-" + run, record["stage"])
            self.assertEqual(2, len(list(store.glob("*.json"))))

    @requirements("L11.2", why_not_scenario="A rolled-back staged hand-over, then a fix release, on disposable folders.")
    def test_a_discarded_candidate_of_an_earlier_release_lets_a_fix_release_prepare(self):
        """110H-4: an earlier release's complete publication whose project candidate bytecode a failed update's
        rollback discarded (protected copy, record and lifetime pin kept, both stages gone) is accepted like the
        same-release 'discarded' case, so a fix release can follow a rolled-back update."""
        from setup_wizard import handover
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            root = home / "project"
            root.mkdir()
            older, newer, interpreter = "a" * 64, "d" * 64, "b" * 64
            store = self.staged_handover(home, root, older, interpreter)
            first, = store.glob("*.json")
            candidate = root / ".codex/orchestration/.cocolo-bytecode" / older / interpreter
            candidate.rename(home / "discarded")  # the rollback discards only the project's candidate bytecode
            with handover.preparation(home, root, newer, interpreter, private=True):
                run = (store / "active").read_text().split(":")[0]
                record = json.loads((store / (run + ".json")).read_bytes())
                self.assertEqual(("preparing", newer), (record["phase"], record["runtime"]))
                self.assertNotEqual(first.name, run + ".json")
            self.assertEqual(2, len(list(store.glob("*.json"))))

    @requirements("L11.2", why_not_scenario="Incomplete staged hand-overs of an earlier release on disposable folders.")
    def test_an_incomplete_staged_handover_of_an_earlier_release_still_blocks_the_next_release(self):
        """110H-2: an earlier release's publication that is incomplete or ambiguous on disk stays unconfirmed for the
        next release, and the same release after a complete hand-over still prepares without a new stage."""
        from setup_wizard import handover
        import tempfile
        older, newer, interpreter = "a" * 64, "d" * 64, "b" * 64
        for problem in ("final marker missing", "lifetime pin missing", "record missing", "protected copy missing"):
            with self.subTest(problem=problem), tempfile.TemporaryDirectory() as temp:
                home = Path(temp).resolve()
                root = home / "project"
                root.mkdir()
                store = self.staged_handover(home, root, older, interpreter, finish=problem != "final marker missing")
                bucket = home / ".codex/agent-orchestration" / store.name[:12]
                moved = {
                    "lifetime pin missing": bucket / ".pins" / (older + ".lifetime"),
                    "record missing": bucket / ".pins" / f"{older}.{interpreter}.install.json",
                    "protected copy missing": bucket / older,
                }.get(problem)
                if moved is not None:
                    moved.rename(home / "set-aside")
                before = {p.name: p.read_bytes() for p in store.iterdir() if p.is_file()}
                with self.assertRaises(handover.PublicationUnconfirmed):
                    with handover.preparation(home, root, newer, interpreter, private=True):
                        self.fail("an unconfirmed earlier publication was accepted")
                self.assertEqual(before, {p.name: p.read_bytes() for p in store.iterdir() if p.is_file()})
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            root = home / "project"
            root.mkdir()
            store = self.staged_handover(home, root, older, interpreter)
            with handover.preparation(home, root, older, interpreter, private=True):
                run = (store / "active").read_text().split(":")[0]
                record = json.loads((store / (run + ".json")).read_bytes())
                self.assertEqual(("preparing", older), (record["phase"], record["runtime"]))
                self.assertNotIn("stage", record)

    def interrupted_handover(self, home, root, runtime, interpreter, upto):
        """A private hand-over of one release that stopped part-way, as a killed update leaves it: upto is
        "preparing" (stage built, never verified), "prepared" (verified, never entered) or "fenced"."""
        from setup_wizard import handover
        store = home / ".codex/cocolo-setup" / hashlib.sha256(str(root).encode()).hexdigest()
        with contextlib.suppress(RuntimeError):
            with handover.preparation(home, root, runtime, interpreter, private=True) as verified:
                pair = handover.preparing()
                (root / pair.name).mkdir(mode=0o700)
                (root / pair.name / "module.pyc").write_bytes(b"bytecode")
                (store / pair.name).mkdir(mode=0o700)
                (store / pair.name / "module.py").write_bytes(b"source")
                pair.after = pair.snapshot()
                pair.publish = lambda ticket: None
                if upto == "preparing":
                    raise RuntimeError("killed")
                ticket = verified({"ready": True, "bytecode_digest": "c" * 64, "writes": []})
        if upto == "fenced":
            with handover.locked(home, store.name) as folder:
                handover.decide(folder, ticket.prepared, "fenced")
        return store

    @requirements("L11.2", "R110S-1", "R110S-2", why_not_scenario="An update killed after its hand-over was prepared, then a different release, on disposable folders.")
    def test_an_interrupted_prepared_handover_of_an_earlier_release_lets_a_different_release_prepare(self):
        """110S-1/110S-2: a prepared (never entered) request of another release is judged against its own runtime and
        interpreter, fenced, and superseded; the next release starts a new record with a new stage."""
        from setup_wizard import handover
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            root = home / "project"
            root.mkdir()
            older, newer, interpreter = "a" * 64, "d" * 64, "b" * 64
            store = self.interrupted_handover(home, root, older, interpreter, "prepared")
            first, = store.glob("*.json")
            self.assertEqual("prepared", json.loads(first.read_bytes())["phase"])
            with handover.preparation(home, root, newer, interpreter, private=True):
                run = (store / "active").read_text().split(":")[0]
                record = json.loads((store / (run + ".json")).read_bytes())
                self.assertEqual(("preparing", newer), (record["phase"], record["runtime"]))
                self.assertEqual(".cocolo-stage-" + run, record["stage"])
            self.assertEqual("fenced", json.loads(first.read_bytes())["phase"])
            self.assertEqual(2, len(list(store.glob("*.json"))))

    @requirements("L11.2", "R110S-2", why_not_scenario="An update killed while preparing or fenced with a stage, then a different release.")
    def test_a_preparing_or_fenced_handover_with_a_stage_of_an_earlier_release_is_superseded(self):
        """110S-2: a preparing or fenced record with a stage from another release is superseded on its own evidence."""
        from setup_wizard import handover
        import tempfile
        for upto in ("preparing", "fenced"):
            with self.subTest(upto=upto), tempfile.TemporaryDirectory() as temp:
                home = Path(temp).resolve()
                root = home / "project"
                root.mkdir()
                older, newer, interpreter = "a" * 64, "d" * 64, "b" * 64
                store = self.interrupted_handover(home, root, older, interpreter, upto)
                first, = store.glob("*.json")
                self.assertEqual(upto, json.loads(first.read_bytes())["phase"])
                with handover.preparation(home, root, newer, interpreter, private=True):
                    run = (store / "active").read_text().split(":")[0]
                    record = json.loads((store / (run + ".json")).read_bytes())
                    self.assertEqual(("preparing", newer), (record["phase"], record["runtime"]))
                    self.assertNotEqual(first.name, run + ".json")
                self.assertEqual(2, len(list(store.glob("*.json"))))

    @requirements("L11.2", "R110S-1", "R110S-2", why_not_scenario="Changed or partly published earlier hand-overs stay refused, on disposable folders.")
    def test_a_changed_or_partly_published_earlier_handover_still_blocks_a_different_release(self):
        """110S-1/2: only an earlier request proved unchanged against its own evidence is fenced or superseded."""
        from setup_wizard import handover
        import tempfile
        older, newer, interpreter = "a" * 64, "d" * 64, "b" * 64
        for upto, change in (("prepared", "stage"), ("prepared", "published"), ("fenced", "published"),
                             ("preparing", "published"), ("preparing", "registered pin"), ("fenced", "registered pin")):
            with self.subTest(upto=upto, change=change), tempfile.TemporaryDirectory() as temp:
                home = Path(temp).resolve()
                root = home / "project"
                root.mkdir()
                store = self.interrupted_handover(home, root, older, interpreter, upto)
                if change == "stage":
                    stage = next(p for p in root.iterdir() if p.name.startswith(".cocolo-stage-"))
                    (stage / "module.pyc").write_bytes(b"changed bytecode")
                elif change == "registered pin":
                    pins = home / ".codex/agent-orchestration" / store.name[:12] / ".pins"
                    pins.mkdir(parents=True)
                    (pins / (older + ".registered")).write_bytes(b"registered")
                else:
                    bucket = home / ".codex/agent-orchestration" / store.name[:12]
                    (bucket / older).mkdir(parents=True)
                before = {p.name: p.read_bytes() for p in store.iterdir() if p.is_file()}
                with self.assertRaises(ValueError):
                    with handover.preparation(home, root, newer, interpreter, private=True):
                        self.fail("a changed earlier hand-over was accepted")
                self.assertEqual(before, {p.name: p.read_bytes() for p in store.iterdir() if p.is_file()})

    @requirements("L11.2", "R110S-2", why_not_scenario="The start proof of an update that finds another release's hand-over, on disposable folders.")
    def test_the_start_proof_lets_the_destructive_proof_run_only_when_the_other_release_published_nothing(self):
        """110S fix 1/2: startup_proof may let the destructive proof run for another release's preparing prior only
        when that prior published nothing (no copy, record, pin or registration); the same release stays refused."""
        from setup_wizard import handover
        import tempfile
        older, newer, interpreter = "a" * 64, "d" * 64, "b" * 64
        for change in ("nothing published", "published", "registered pin", "same release"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temp:
                home = Path(temp).resolve()
                root = home / "project"
                root.mkdir()
                store = self.interrupted_handover(home, root, older, interpreter, "preparing")
                bucket = home / ".codex/agent-orchestration" / store.name[:12]
                if change == "published":
                    (bucket / older).mkdir(parents=True)
                elif change == "registered pin":
                    (bucket / ".pins").mkdir(parents=True)
                    (bucket / ".pins" / (older + ".registered")).write_bytes(b"registered")
                runtime = older if change == "same release" else newer
                with handover.startup_proof(home, root, runtime, interpreter) as allowed:
                    self.assertEqual(change == "nothing published", allowed)


@requirements('RS-B-B4t-0', 'RS-B-B4t-10', why_not_scenario=(
    'Real disposable installs and wizard step 2 exercise file publication and recovery; '
    'takeover service decisions are injected, with no live provider or account service.'))
class InstallJournalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.python_contexts = {}

    def setUp(self):
        self.base, _ = installed_base(self, 'codex-install-journal', self.build)
        self.target = self.base / 'target'
        self.native = effects.load_from_source('journal_installer', installer.CODEX_INSTALLER)
        # In Linux CI the runner uses toolcache Python while package subprocesses
        # use its trusted /usr/local copy. In-process fault injection must model
        # that same interpreter, including the cache key and rendered hooks.
        python = installer._python()
        if python not in self.python_contexts:
            self.python_contexts[python] = json.loads(subprocess.run(
                [python, '-I', '-B', '-S', '-c',
                 'import json, sys; sys.path.insert(0, sys.argv[1]); '
                 'import bytecode_runtime; print(json.dumps(dict(identity=bytecode_runtime._identity(), '
                 'prefix=sys.base_prefix)))',
                 str(installer.ORCHESTRATION)], capture_output=True, text=True, check=True, timeout=10).stdout)
        context = self.python_contexts[python]
        identity = context['identity']
        runner = self.native.bytecode_runtime._identity()
        self.assertEqual({k: v for k, v in runner.items() if k != 'python'},
                         {k: v for k, v in identity.items() if k != 'python'},
                         'in-process bytecode injection requires the same Python build as the installer')
        from codex_agents import host_commands
        python_context = SimpleNamespace(**vars(self.native.sys))
        python_context.executable = python
        python_context.prefix = python_context.base_prefix = context['prefix']
        for patcher in (mock.patch.object(host_commands, 'sys', python_context),
                        mock.patch.object(self.native.bytecode_runtime, '_identity', side_effect=lambda: dict(identity))):
            patcher.start()
            self.addCleanup(patcher.stop)
        # Only the two multi-cut crash tests make a second predecessor copy.
        # installed_base already restores the shared real install for each test.
        self.saved = self.base / 'saved-target'

    def build(self, base):
        target, options = make_target(base)
        report = installer.operate('install', target, apply=True, codex_options=options)
        self.assertTrue(report['ok'], report)
        # A predecessor owns different bytes; one successor path is new to it.
        manifest_path = target / installer.CODEX_MANIFEST
        manifest = json.loads(manifest_path.read_bytes())
        paths = sorted(name for name in manifest['files'] if name.startswith('.agents/') and '/references/' in name)
        self.assertGreaterEqual(len(paths), 2)
        for name in paths[:2]:
            content = (target / name).read_bytes() + b'\nPrevious release.\n'
            (target / name).write_bytes(content)
            manifest['files'][name] = hashlib.sha256(content).hexdigest()
        new_path = '.codex/orchestration/schemas/parent-grant.schema.json'
        del manifest['files'][new_path]
        (target / new_path).unlink()
        obsolete = '.agents/retired.txt'
        (target / obsolete).parent.mkdir(parents=True, exist_ok=True)
        (target / obsolete).write_bytes(b'retired\n')
        manifest['files'][obsolete] = hashlib.sha256(b'retired\n').hexdigest()
        manifest['version'] = '0.8.81'
        manifest_path.write_text(json.dumps(manifest))
        # The predecessor's valid local record owns different hooks. A crash after
        # writing new hooks must resume even before their local record is replaced.
        from codex_agents import hook_config
        local_path = target / hook_config.LOCAL_MANIFEST_RELATIVE
        interpreter, _ = hook_config.parse_local_manifest(local_path.read_bytes())
        hooks = (target / hook_config.HOOKS_RELATIVE).read_bytes() + b'\n'
        (target / hook_config.HOOKS_RELATIVE).write_bytes(hooks)
        local_path.write_bytes(hook_config.render_local_manifest(interpreter, hooks))
        git(target, 'add', '.')
        git(target, 'commit', '-qm', 'previous install')

    def wizard(self, *, owner_reply=None):
        wizard = make_wizard()
        wizard.py = installer._python()
        wizard.g = lambda project, *args: git(Path(project), *args, check=False)

        def preview(_label, operation, *args, **kwargs):
            wizard.last_reply = installer.operate(operation, self.target)
            return 0 if wizard.last_reply['ok'] else 2

        with mock.patch.object(wizard, 'owner_key_notice'), \
                mock.patch.object(wizard, 'owner_cli_reply', side_effect=owner_reply or (
                    lambda *args: SimpleNamespace(returncode=0, stdout='{"refused": false}'))), \
                mock.patch.object(wizard, 'prepare_project_inputs'), \
                mock.patch.object(wizard, 'run_installer', side_effect=preview):
            wizard.step_project(str(self.target))
        self.assertEqual(str(self.target), wizard.project)
        return wizard

    def test_killed_nth_write_resumes_via_wizard_step_two_and_real_install(self):
        shutil.copytree(self.target, self.saved)
        files = self.native._bundle_files()
        compiled_count = 1 + sum(name.startswith('.codex/orchestration/') and name.endswith('.py')
                                 for name in files)
        # Marker, unpublished bytecode, mixed sources, hooks before local record,
        # and the published manifest before marker removal.
        for nth in (1, 3, 1 + compiled_count + 3,
                    1 + compiled_count + len(files) + 1,
                    1 + compiled_count + len(files) + 3):
            with self.subTest(nth=nth):
                shutil.rmtree(self.target)
                shutil.copytree(self.saved, self.target)
                shutil.rmtree(self.target / '.codex/orchestration/.cocolo-bytecode')
                crashed = subprocess.run(
                    [installer._python(), '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
                     '-c', CRASH, str(installer.CODEX_INSTALLER), str(self.target), str(nth)],
                    capture_output=True, timeout=60, check=False)
                self.assertEqual(73, crashed.returncode, crashed.stderr + crashed.stdout[-1200:])
                marker = self.target / PENDING
                self.assertTrue(marker.is_file(), 'a killed apply must leave durable recovery intent')
                intent = json.loads(marker.read_bytes())
                self.assertEqual((self.native.BUNDLE_ROOT / 'VERSION').read_text().strip(), intent['version'])
                for name, source in files.items():
                    self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), intent['files'][name])
                self.wizard()
                done = installer.operate('install', self.target, apply=True)
                self.assertTrue(done['ok'], done)
                manifest = json.loads((self.target / installer.CODEX_MANIFEST).read_bytes())
                self.assertEqual(intent['version'], manifest['version'])
                for name, digest in manifest['files'].items():
                    self.assertEqual(digest, hashlib.sha256((self.target / name).read_bytes()).hexdigest(), name)
                for name, digest in intent['files'].items():
                    path = self.target / name
                    if digest is None:
                        self.assertFalse(path.exists(), name)
                    else:
                        self.assertEqual(digest, hashlib.sha256(path.read_bytes()).hexdigest(), name)
                self.assertFalse(marker.exists())
                self.assertFalse((self.target / '.agents/retired.txt').exists())
                self.assertEqual([], list(self.target.rglob('.building-*')))
                target = self.native._target_root(self.target)
                try:
                    self.assertIsNone(self.native._bytecode_problem(target, manifest))
                finally:
                    target.close()

    def test_new_or_foreign_bytes_without_pending_are_still_refused(self):
        name = '.agents/skills/orchestrate-agents/references/contracts.md'
        for content in (self.native._bundle_files()[name].read_bytes(), b'foreign edit\n'):
            with self.subTest(content=content[:20]):
                (self.target / name).write_bytes(content)
                self.assertFalse((self.target / PENDING).exists())
                with self.assertRaises(Stop) as stopped:
                    self.wizard()
                self.assertIn('managed_files_uncommitted', stopped.exception.message)
                with self.assertRaisesRegex(self.native.InstallError, 'modified installed file'):
                    self.native.install(self.target, apply=False, update=True)
                # Committing a modification does not make it installer-owned.
                git(self.target, 'add', name)
                git(self.target, 'commit', '-qm', 'project edit')
                report = installer.operate('install', self.target, apply=True)
                self.assertFalse(report['ok'], report)
                self.assertIn('modified installed file', report['codex']['error'])

    def test_uncommitted_hint_does_not_offer_committing_modified_package_bytes(self):
        text, known = steps.installer_refusal('managed paths have uncommitted changes', 'manual')
        self.assertTrue(known)
        self.assertNotIn('Commit or discard', text)
        self.assertIn('restore', text.lower())

    def test_uncommitted_hints_keep_the_remedy_for_the_owners_new_files(self):
        wizard = make_wizard()
        with mock.patch.object(effects, 'git_helpers', return_value=[]), \
                mock.patch.object(effects, 'git_changes', return_value=['.claude/project-notes.md']):
            text = wizard.managed_problem(str(self.target))
        hint, known = steps.installer_refusal('managed paths have uncommitted changes', 'manual')
        self.assertTrue(known)
        for message in (text, hint):
            self.assertIn('commit your own files', message.lower())
            self.assertIn('restore installed package files', message.lower())

    def leave_pending(self):
        with mock.patch.object(self.native, '_write_bytecode', side_effect=RuntimeError('power loss')), \
                mock.patch.object(self.native.os, 'fsync', wraps=os.fsync) as sync, \
                self.assertRaisesRegex(RuntimeError, 'power loss'):
            self.native.install(self.target, apply=True, update=True)
        self.assertGreaterEqual(sync.call_count, 2, 'intent file and containing directory must be fsynced')
        return json.loads((self.target / PENDING).read_bytes())

    def test_native_fixture_uses_the_installer_python_when_the_runner_differs(self):
        python = installer._python()
        # Linux CI runs tests in toolcache Python, but installs with its trusted
        # /usr/local copy. Exercise distinct executable identities on every OS.
        with mock.patch.object(self.native.sys, 'executable', str(self.base / 'toolcache-python')), \
                mock.patch.object(installer, '_python', return_value=python):
            target = self.native._target_root(self.target)
            try:
                manifest = self.native._load_manifest(target)
                self.assertEqual([], self.native.orchestration_extras(target, manifest, self.native._bundle_files()))
            finally:
                target.close()
            pending = self.leave_pending()
            self.assertEqual(python, pending['python'])
            self.wizard()
            done = installer.operate('install', self.target, apply=True)
            self.assertTrue(done['ok'], done)
            self.assertFalse((self.target / PENDING).exists())

    def test_forged_marker_and_uncommitted_manifest_cannot_claim_an_owner_edit(self):
        pending = self.leave_pending()
        name = '.agents/skills/orchestrate-agents/references/contracts.md'
        owner_bytes = b'Owner work, committed without changing the install manifest.\n'
        (self.target / name).write_bytes(owner_bytes)
        git(self.target, 'add', name)
        git(self.target, 'commit', '-qm', 'owner edit')
        manifest_path = self.target / installer.CODEX_MANIFEST
        manifest = json.loads(manifest_path.read_bytes())
        manifest['files'][name] = hashlib.sha256(owner_bytes).hexdigest()
        forged = json.dumps(manifest).encode()
        manifest_path.write_bytes(forged)
        pending['files'][installer.CODEX_MANIFEST.as_posix()] = hashlib.sha256(forged).hexdigest()
        (self.target / PENDING).write_text(json.dumps(pending))
        try:
            report = installer.operate('install', self.target, apply=True)
        except installer.InstallRefused as refused:
            report = {'ok': False, 'reason': str(refused)}
        self.assertFalse(report['ok'], report)
        self.assertEqual(owner_bytes, (self.target / name).read_bytes())
        with self.assertRaises(Stop):
            self.wizard()

    def test_null_digest_cannot_exempt_an_owner_deleted_nonobsolete_path(self):
        name = '.agents/owner-notes.md'
        (self.target / name).write_text('owner work\n')
        git(self.target, 'add', name)
        git(self.target, 'commit', '-qm', 'owner file')
        pending = self.leave_pending()
        (self.target / name).unlink()
        pending['files'][name] = None
        (self.target / PENDING).write_text(json.dumps(pending))
        with self.assertRaisesRegex(self.native.InstallError, 'invalid pending install'):
            self.native.pending_install_paths(self.target)
        try:
            report = installer.operate('install', self.target, apply=True)
        except installer.InstallRefused as refused:
            report = {'ok': False, 'reason': str(refused)}
        self.assertFalse(report['ok'], report)
        self.assertFalse((self.target / name).exists())

    def test_marker_cannot_exempt_project_configuration(self):
        pending = self.leave_pending()
        for name in ('.codex/orchestration/project-agent-routing.json',
                     '.codex/orchestration/operational-checks.json'):
            with self.subTest(name=name):
                content = (self.target / name).read_bytes() + b'\n'
                (self.target / name).write_bytes(content)
                pending['files'][name] = hashlib.sha256(content).hexdigest()
                (self.target / PENDING).write_text(json.dumps(pending))
                self.assertIn(name, installer.install_changes(self.target, installer.MANAGED_PATHS))

    def test_wrong_version_refusal_names_the_unfinished_version_and_recovery(self):
        pending = self.leave_pending()
        pending['version'] = '0.0.0'
        (self.target / PENDING).write_text(json.dumps(pending))
        with self.assertRaises(Stop) as stopped:
            self.wizard()
        text = stopped.exception.message
        self.assertIn('(codex_install_pending)', text)
        self.assertIn('update to v0.0.0 did not finish', text)
        self.assertIn('./setup.sh --update', text)
        self.assertIn('download or Python is no longer available', text)
        self.assertIn('Interrupted package update', text)
        self.assertNotIn('Git could not read', text)
        recovery = (installer.ROOT / 'docs/troubleshooting.md').read_text().split(
            '## Interrupted package update', 1)[1].split('## Update hand-over', 1)[0]
        for instruction in ('fresh official copy', 'original Python is gone', 'git restore --source=GOOD_COMMIT',
                            'git clean -ndx', 'git clean -fdx', "Keep the account's takeover journal"):
            self.assertIn(instruction, recovery)

    def test_changed_trusted_python_refusal_names_the_exact_original_python(self):
        self.leave_pending()
        target = self.native._target_root(self.target)
        try:
            original = self.native.hook_interpreter(target)
        finally:
            target.close()
        other = Path('/Library/Frameworks/Python.framework/Versions/3.15/bin/python3')
        with mock.patch.object(self.native, 'hook_interpreter', return_value=other), \
                self.assertRaises(self.native.InstallError) as refused:
            self.native.install(self.target, apply=True, update=True)
        text = str(refused.exception)
        self.assertEqual('codex_install_pending', refused.exception.code)
        self.assertIn(str(original), text)
        self.assertIn('first on PATH', text)
        self.assertIn('download or Python is no longer available', text)
        self.assertIn('Interrupted package update', text)
        self.assertTrue((self.target / PENDING).exists())

    def test_pending_refusal_codes_are_in_the_validated_vocabulary(self):
        self.assertEqual(installer.INSTALL_REFUSAL_CODES, self.native.INSTALL_REFUSAL_CODES)
        self.assertIn(self.native.PendingInstallError.code, installer.INSTALL_REFUSAL_CODES)
        for code in installer.INSTALL_REFUSAL_CODES:
            self.assertTrue(steps.installer_refusal(code, 'manual')[1], code)

    def test_pending_cli_refusals_publish_their_own_code(self):
        pending = self.leave_pending()
        pending['version'] = '0.0.0'
        (self.target / PENDING).write_text(json.dumps(pending))
        for module, command in ((self.native, 'update'), (installer, 'install')):
            with self.subTest(module=module.__name__):
                output = io.StringIO()
                with contextlib.redirect_stdout(output), mock.patch.object(
                        module.sys, 'argv', [module.__file__, command, '--target', str(self.target), '--apply']):
                    code = module.main()
                self.assertEqual(2, code)
                reply = json.loads(output.getvalue())
                self.assertEqual('codex_install_pending', reply.get('reason_code'))

    def test_obsolete_unlink_and_rmdir_crashes_resume_through_the_takeover_journal(self):
        from codex_agents import takeover_preflight as preflight
        from codex_agents.takeover_journal import TakeoverJournal
        from codex_agents.update_takeover import UpdateTakeover

        # A real predecessor runtime/cache, so cleanup crosses both unlink and rmdir.
        name = '.codex/orchestration/codex_agents/cli_reports.py'
        source = self.target / name
        source.write_bytes(source.read_bytes() + b'\n# Previous runtime.\n')
        files = self.native._bundle_files()
        files[name] = source
        schema = '.codex/orchestration/schemas/parent-grant.schema.json'
        (self.target / schema).write_bytes(files[schema].read_bytes())
        shutil.rmtree(self.target / '.codex/orchestration/.cocolo-bytecode')
        target = self.native._target_root(self.target)
        try:
            old_bound = self.native._write_bytecode(target, files)
        finally:
            target.close()
        manifest_path = self.target / installer.CODEX_MANIFEST
        manifest = json.loads(manifest_path.read_bytes())
        manifest['files'][name] = hashlib.sha256(source.read_bytes()).hexdigest()
        manifest['files'][schema] = hashlib.sha256((self.target / schema).read_bytes()).hexdigest()
        manifest['bytecode_digest'] = old_bound
        manifest_path.write_text(json.dumps(manifest))
        target = self.native._target_root(self.target)
        try:
            self.assertIsNone(self.native._bytecode_problem(target, manifest))
        finally:
            target.close()
        git(self.target, 'add', name, schema, installer.CODEX_MANIFEST.as_posix())
        git(self.target, 'commit', '-qm', 'previous runtime cache')
        shutil.copytree(self.target, self.saved)
        state_root = self.base / 'takeover-state'
        state_root.mkdir(mode=0o700)
        state = SimpleNamespace(root=state_root, runtime_lock=state_root / 'collector-runtime.lock',
                                digest_key=lambda: b'j' * 32)
        project_id = 'prj_' + '1' * 32
        root_digest = preflight.keyed_digest(state.digest_key(), str(self.target.resolve()))
        intent = dict(project_id=project_id, root_digest=root_digest, predecessor_collector=None,
                      predecessor_service=None, successor=dict(version=preflight.PACKAGE_VERSION,
                          digest=preflight.COLLECTOR_RUNTIME_DIGEST), prior_authorization=b'')
        journal = TakeoverJournal(state_root)

        def reply(*args):
            self.assertEqual('learning-update-check', args[0])
            plan = preflight.read_plan(state, self.target)
            return SimpleNamespace(returncode=0, stdout=json.dumps(dict(refused=False, takeover=plan['report'])))

        for point in ('obsolete-unlink', 'obsolete-cache-unlink', 'obsolete-rmdir'):
            with self.subTest(point=point):
                shutil.rmtree(self.target)
                shutil.copytree(self.saved, self.target)
                document = journal.create(intent, [])
                journal.phase(document, 'account_done')  # J12, before package publication.
                crashed = subprocess.run(
                    [installer._python(), '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
                     '-c', CRASH, str(installer.CODEX_INSTALLER), str(self.target), point],
                    capture_output=True, timeout=60, check=False)
                self.assertEqual(73, crashed.returncode, crashed.stderr + crashed.stdout[-1200:])
                self.assertTrue((self.target / PENDING).is_file())
                if point == 'obsolete-unlink':
                    marker = (self.target / PENDING).read_bytes()
                    pending = json.loads(marker)
                    foreign = next(iter(pending['obsolete_bytecode']))
                    old_bytes = (self.target / foreign).read_bytes()
                    (self.target / foreign).chmod(0o600)
                    (self.target / foreign).write_bytes(b'foreign cache edit')
                    with self.assertRaisesRegex(self.native.InstallError, 'modified obsolete bytecode'):
                        self.native.pending_install_paths(self.target)
                    (self.target / foreign).write_bytes(old_bytes)
                    (self.target / foreign).chmod(0o400)
                    pending['obsolete_bytecode'][name] = hashlib.sha256(source.read_bytes()).hexdigest()
                    (self.target / PENDING).write_text(json.dumps(pending))
                    with self.assertRaisesRegex(self.native.InstallError, 'unexpected obsolete bytecode path'):
                        self.native.pending_install_paths(self.target)
                    (self.target / PENDING).write_bytes(marker)
                with mock.patch.object(preflight, '_registry', return_value=(dict(project_id=project_id), 1, {})):
                    wizard = self.wizard(owner_reply=reply)
                    self.assertEqual('resume', wizard.takeover_plan['takeover'])
                    self.assertEqual('account_done', wizard.takeover_plan['phase'])
                    done = installer.operate('install', self.target, apply=True)
                    self.assertTrue(done['ok'], done)
                    verify = mock.Mock(return_value=None)
                    takeover = UpdateTakeover(state_root, SimpleNamespace(
                        preflight=lambda: preflight.read_plan(state, self.target)['intent'],
                        finish=lambda doc: None, verify_collector=verify))
                    takeover.installed()  # J13 is durable only after package completion.
                    verify.assert_called_once()  # from account_done: the one retry-safe writer recheck
                    self.assertEqual('installed', preflight.read_plan(state, self.target)['report']['phase'])
                    takeover.complete()
                self.assertIsNone(journal.read())
                self.assertFalse((self.target / PENDING).exists())
                self.assertFalse((self.target / '.agents/retired.txt').exists())
                cache = self.target / '.codex/orchestration/.cocolo-bytecode'
                self.assertEqual(1, len(list(cache.iterdir())))
                final = json.loads(manifest_path.read_bytes())
                for relative, digest in final['files'].items():
                    self.assertEqual(digest, hashlib.sha256((self.target / relative).read_bytes()).hexdigest())

    def test_pending_skips_only_listed_paths_at_the_new_digest(self):
        self.leave_pending()
        name = '.agents/skills/orchestrate-agents/references/contracts.md'
        (self.target / name).write_bytes(self.native._bundle_files()[name].read_bytes())
        self.assertIn(name, self.native.pending_install_paths(self.target))
        self.wizard()
        (self.target / name).write_bytes(b'foreign edit after crash\n')
        self.assertNotIn(name, self.native.pending_install_paths(self.target))
        with self.assertRaises(Stop) as stopped:
            self.wizard()
        self.assertIn('managed_files_uncommitted', stopped.exception.message)
        with self.assertRaisesRegex(self.native.InstallError, 'modified installed file'):
            self.native.install(self.target, apply=False, update=True)
        (self.target / name).write_bytes(self.native._bundle_files()[name].read_bytes())
        (self.target / '.claude/project-notes.md').write_text('project work\n')
        with self.assertRaises(Stop):
            self.wizard()

    def test_corrupt_or_different_bundle_marker_fails_closed_without_writes(self):
        pending = self.leave_pending()
        different_version = {**pending, 'version': '0.0.0'}
        different_digest = {**pending, 'files': {**pending['files']}}
        different_digest['files'][next(iter(self.native._bundle_files()))] = '0' * 64
        for content in (b'{', json.dumps(different_version).encode(), json.dumps(different_digest).encode()):
            with self.subTest(marker=content[:50]):
                (self.target / PENDING).write_bytes(content)
                with self.assertRaisesRegex(self.native.InstallError, 'invalid pending install'), \
                        mock.patch.object(self.native, '_atomic_write_managed') as write:
                    self.native.install(self.target, apply=True, update=True)
                write.assert_not_called()
                with self.assertRaises(Stop):
                    self.wizard()

    def test_resume_after_replacing_a_legacy_static_hook(self):
        from codex_agents import hook_config
        path = self.target / installer.CODEX_MANIFEST
        manifest = json.loads(path.read_bytes())
        manifest['files'][hook_config.HOOKS_RELATIVE] = hashlib.sha256(
            (self.target / hook_config.HOOKS_RELATIVE).read_bytes()).hexdigest()
        path.write_text(json.dumps(manifest))
        (self.target / hook_config.LOCAL_MANIFEST_RELATIVE).unlink()
        git(self.target, 'add', '.')
        git(self.target, 'commit', '-qm', 'legacy static hooks')
        real = self.native._atomic_write_managed

        def crash_after_hook(target, relative, *args, **kwargs):
            real(target, relative, *args, **kwargs)
            if relative == hook_config.HOOKS_RELATIVE:
                raise SystemExit('power loss after hook')

        with mock.patch.object(self.native, '_atomic_write_managed', side_effect=crash_after_hook), \
                self.assertRaisesRegex(SystemExit, 'power loss'):
            self.native.install(self.target, apply=True, update=True)
        self.assertTrue((self.target / PENDING).exists())
        self.wizard()
        done = installer.operate('install', self.target, apply=True)
        self.assertTrue(done['ok'], done)
        self.assertFalse((self.target / PENDING).exists())

    def test_stale_bytecode_preparation_resumes_before_package_publication(self):
        shutil.rmtree(self.target / '.codex/orchestration/.cocolo-bytecode')
        crashed = subprocess.run(
            [installer._python(), '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
             '-c', CRASH, str(installer.CODEX_INSTALLER), str(self.target), '1', 'prepare-bytecode'],
            capture_output=True, timeout=60, check=False)
        self.assertEqual(73, crashed.returncode, crashed.stderr + crashed.stdout[-1200:])
        self.assertTrue(list(self.target.rglob('.building-*')))
        self.assertFalse((self.target / PENDING).exists())
        self.wizard()
        done = installer.operate('install', self.target, apply=True)
        self.assertTrue(done['ok'], done)
        self.assertEqual([], list(self.target.rglob('.building-*')))
        manifest = json.loads((self.target / installer.CODEX_MANIFEST).read_bytes())
        for name, digest in manifest['files'].items():
            self.assertEqual(digest, hashlib.sha256((self.target / name).read_bytes()).hexdigest(), name)


class FailedUpdateRollbackUnitTests(unittest.TestCase):
    """The failed-update rollback pieces, each on its own (D1688 correction 4): the folder-mode restore of the installer's
    rollback, the hand-over record's 'discarded' acceptance and the wizard's cleanup call."""

    __why_not_scenario__ = 'Direct tests of rollback helpers on disposable folders; the end-to-end journey is test_e2e_dupd1_upgrade_journey_rollback.'

    def folders(self, parts, **options):
        import tempfile
        base = Path(tempfile.mkdtemp(dir=os.environ.get('TMPDIR')))
        self.addCleanup(shutil.rmtree, base, True)
        root = os.open(base, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, root)
        old = os.umask(0o022)
        self.addCleanup(os.umask, old)
        descriptor = installer._open_folder(root, parts, create=True, **options)
        os.close(descriptor)
        return base

    @staticmethod
    def mode(base, relative):
        return os.stat(base / relative).st_mode & 0o7777

    @requirements('L11.2', why_not_scenario='A rollback helper on a disposable folder.')
    def test_a_folder_made_again_by_rollback_takes_its_saved_mode(self):
        base = self.folders(['a', 'b'], modes={'a': 0o700, 'a/b': 0o750})
        self.assertEqual((0o700, 0o750), (self.mode(base, 'a'), self.mode(base, 'a/b')))

    @requirements('L11.2', why_not_scenario='A rollback helper on a disposable folder.')
    def test_a_folder_with_no_saved_mode_is_made_0755(self):
        for options in ({}, {'modes': {}}, {'modes': {'other': 0o700}}):
            with self.subTest(options=options):
                base = self.folders(['a', 'b'], **options)
                self.assertEqual((0o755, 0o755), (self.mode(base, 'a'), self.mode(base, 'a/b')))
        partial = self.folders(['a', 'b'], modes={'a/b': 0o700})
        self.assertEqual((0o755, 0o700), (self.mode(partial, 'a'), self.mode(partial, 'a/b')))

    @requirements('L11.2', why_not_scenario='A rollback helper on a disposable folder.')
    def test_a_saved_mode_is_exact_whatever_the_umask(self):
        import tempfile
        base = Path(tempfile.mkdtemp(dir=os.environ.get('TMPDIR')))
        self.addCleanup(shutil.rmtree, base, True)
        root = os.open(base, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, root)
        old = os.umask(0o077)
        self.addCleanup(os.umask, old)
        os.close(installer._open_folder(root, ['p'], create=True, modes={'p': 0o755}))
        self.assertEqual(0o755, self.mode(base, 'p'))

    def preparation(self, *, phase='entered', complete=True, project=None, stage=None, protected='p', record='r',
                    lifetime='l', protected_stage=None, earlier='a' * 64,
                    earlier_interpreter='b' * 64):
        """handover.preparation over a recorded 'entered' request, with its disk facts given. Returns the exception
        class raised, or 'reached' when preparation went past the publication check (begin is the sentinel)."""
        import tempfile
        from setup_wizard import handover

        class Reached(Exception):
            pass
        base = Path(tempfile.mkdtemp(dir=os.environ.get('TMPDIR')))
        self.addCleanup(shutil.rmtree, base, True)
        name = '.cocolo-stage-' + 'a' * 32
        prior = dict(phase=phase, stage=name, runtime=earlier, interpreter=earlier_interpreter)
        identities = {'project_stage': stage, 'protected_stage': protected_stage, 'registration': None}

        def identity(root, parts):
            return (identities[('project_stage' if parts == (name,) else 'protected_stage'
                                if parts[-1] == name else 'registration')],)

        def facts(home, root, key, runtime, interpreter):
            # Present facts exist only for the release the earlier record names: snapshotting the incoming
            # release's files instead finds nothing published.
            if (runtime, interpreter) != (earlier, earlier_interpreter):
                return dict(project=(None,), protected=(None,), record=(None,), lifetime=(None,))
            return dict(project=(project,), protected=(protected,), record=(record,), lifetime=(lifetime,))
        with mock.patch.object(handover, 'locked', lambda *a, **k: contextlib.nullcontext(0)), \
                mock.patch.object(handover, '_previous', return_value=prior), \
                mock.patch.object(handover, '_exclude_late_entry'), \
                mock.patch.object(handover, '_isolation_complete', return_value=False), \
                mock.patch.object(handover, '_snapshot', side_effect=facts), \
                mock.patch.object(handover, '_identity', side_effect=identity), \
                mock.patch.object(handover, '_publication_complete', return_value=complete), \
                mock.patch.object(handover, 'begin', side_effect=Reached):
            try:
                with handover.preparation(base, base, 'a' * 64, 'b' * 64, private=True):
                    pass
            except Reached:
                return 'reached'
            except handover.PublicationUnconfirmed:
                return 'unconfirmed'
            except ValueError:
                return 'value_error'

    @requirements('L11.2', why_not_scenario='The hand-over record read on disposable facts.')
    def test_a_published_request_whose_project_candidate_was_discarded_is_prepared_again(self):
        self.assertEqual('reached', self.preparation())

    @requirements('L11.2', why_not_scenario='The hand-over record read on disposable facts.')
    def test_a_discarded_candidate_is_accepted_only_for_an_entered_request_with_empty_stages(self):
        refused = {
            'a request that is not entered': dict(phase='prepared'),
            'a project stage still present': dict(stage='s'),
            'a protected stage still present': dict(protected_stage='s'),
            'the protected copy missing': dict(protected=None),
            'the record missing': dict(record=None),
            'the lifetime pin missing': dict(lifetime=None),
        }
        for case, options in refused.items():
            with self.subTest(case):
                self.assertEqual('unconfirmed', self.preparation(**options))

    @requirements('L11.2', why_not_scenario='The hand-over record read on disposable facts.')
    def test_an_earlier_release_is_accepted_only_when_its_publication_is_complete(self):
        """110H-1/110H-2/110H-4: an earlier record of a different release proceeds when moved and complete, or when
        complete with only its project candidate discarded (as for the same release); every incomplete or
        ambiguous publication of an earlier release stays unconfirmed."""
        earlier = 'e' * 64
        self.assertEqual('reached', self.preparation(earlier=earlier, project='c'))
        self.assertEqual('reached', self.preparation(earlier=earlier))
        refused = {
            'publication markers present but nothing moved': dict(project=None, stage='s', protected_stage='s'),
            'a request that is not entered': dict(project='c', phase='prepared'),
            'a project stage still present': dict(project='c', stage='s'),
            'a protected stage still present': dict(project='c', protected_stage='s'),
            'the protected copy missing': dict(project='c', protected=None),
            'the record missing': dict(project='c', record=None),
            'the lifetime pin missing': dict(project='c', lifetime=None),
        }
        for case, options in refused.items():
            with self.subTest(case):
                self.assertEqual('unconfirmed', self.preparation(earlier=earlier, **options))
        # Not published at all and a stage still present: never resumed for a different release.
        self.assertEqual('value_error', self.preparation(earlier=earlier, project='c', complete=False, stage='s'))

    @requirements('L11.2', why_not_scenario='The hand-over record read on disposable facts.')
    def test_a_staged_record_without_a_valid_release_is_refused_as_invalid(self):
        """110H (review r-ho LOW-2): a staged earlier record whose runtime or interpreter is missing or malformed is
        refused as an invalid record (fail-closed), not reported as an unconfirmed publication."""
        for earlier in (None, '', 'E' * 64, 'e' * 63, 7):
            with self.subTest(earlier=earlier):
                self.assertEqual('value_error', self.preparation(earlier=earlier, project='c'))
                self.assertEqual('value_error', self.preparation(earlier_interpreter=earlier, project='c'))

    @requirements('L11.2', why_not_scenario='A wizard method with its collaborators stood in.')
    def test_a_pending_takeover_with_no_account_home_keeps_no_handover_record_and_still_prepares_and_hands_over(self):
        from setup_wizard import flow
        wizard = mock.Mock()
        wizard.takeover_plan = {'takeover': 'planned'}
        wizard.ledger_upgrade_approved = True
        wizard.install_exists = True
        wizard.prepare_bytecode_update.return_value = True
        wizard._dispatch_takeover.return_value = True
        for home, expected in ((None, 0), (Path('/home'), 1)):
            with self.subTest(home=home):
                wizard.reset_mock()
                records = mock.Mock()
                records.record_home.return_value = home
                with mock.patch.object(flow, 'bytecode_records', return_value=records), \
                        mock.patch.object(flow.handover, 'preparation') as preparation, \
                        mock.patch.object(flow.inproc, 'load_cli', return_value=mock.Mock(COLLECTOR_RUNTIME_DIGEST='a' * 64)):
                    preparation.return_value.__enter__ = mock.Mock(return_value=None)
                    preparation.return_value.__exit__ = mock.Mock(return_value=False)
                    self.assertTrue(flow.Wizard.prepare_update_takeover(wizard))
                self.assertEqual(expected, preparation.call_count)
                wizard.prepare_bytecode_update.assert_called_once()
                wizard._dispatch_takeover.assert_called_once()
                self.assertIsNone(wizard._dispatch_takeover.call_args.args[1], 'no hand-over record, so no ticket')

    @requirements('L11.2', why_not_scenario='A wizard method with its collaborators stood in.')
    def test_a_failed_cleanup_of_the_prepared_bytecode_is_ignored_and_names_the_native_operation(self):
        from setup_wizard import flow
        wizard = mock.Mock()
        wizard.run_inproc_op.side_effect = RuntimeError('cleanup failed')
        self.assertIsNone(flow.Wizard.discard_prepared_bytecode(wizard, '/project'))
        argv = wizard.run_inproc_op.call_args.args[2]
        self.assertEqual(['discard-candidate-bytecode', '--target', '/project'], argv[1:])
        self.assertEqual('install.py', Path(argv[0]).name)
