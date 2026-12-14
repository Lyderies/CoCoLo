"""Part 2 of the 0.8.76 split of test_installer.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_installer.py."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from tests.support import MACOS_SANDBOX_ONLY, TEMP_ROOT
from codex_agents import hook_config, host_paths, validation
from tests.test_installer import InstallerTests as _HomeInstallerTests  # noqa: E402
from tests.test_installer import (  # noqa: E402
    REAL_HOOK_INTERPRETER,
    hook_errors,
    installer,
    private_owner_state,
    trust_hook_python,
)


class RenderedHookTests(unittest.TestCase):
    """The installer renders .codex/hooks.json per checkout and tracks it locally."""

    def setUp(self) -> None:
        self.hook_python = trust_hook_python(self)
        private_owner_state(self)
        self.directory = tempfile.mkdtemp(dir=TEMP_ROOT)
        self.addCleanup(subprocess.run, ["rm", "-rf", self.directory], check=False)
        self.target = InstallerTests.target(self, self.directory)
        self.inputs = InstallerTests.project_inputs(self, self.directory)
        self.root = self.target.resolve()

    def install(self, **options) -> dict:
        return installer.install(self.target, apply=True, **self.inputs, **options)

    def rewrite_hooks(self, interpreter: Path, *, content: bytes | None = None) -> None:
        """Write hooks (rendered for `interpreter` unless `content`) and a matching record."""

        hooks = content if content is not None else hook_config.render_hooks(interpreter, self.root)
        (self.root / hook_config.HOOKS_RELATIVE).write_bytes(hooks)
        (self.root / hook_config.LOCAL_MANIFEST_RELATIVE).write_bytes(
            hook_config.render_local_manifest(interpreter, hooks))

    def legacy_hooks(self) -> bytes:
        handler = {"type": "command", "command": hook_config.LEGACY_HOOK_COMMAND, "timeout": 3}
        hooks = {
            event: [{"hooks": [{**handler, **({"async": True} if event in hook_config.ASYNC_HOOK_EVENTS else {})}]}]
            for event in hook_config.HOOK_EVENTS
        }
        return (json.dumps({"description": "Observational, redacted codex-agents learning telemetry.",
                            "hooks": hooks}, indent=2) + "\n").encode()

    def test_install_writes_rendered_hooks_the_local_record_tracks(self) -> None:
        report = self.install()
        self.assertEqual(report["local_files"], sorted(hook_config.LOCAL_FILES))
        hooks = (self.root / hook_config.HOOKS_RELATIVE).read_bytes()
        self.assertEqual(hooks, hook_config.render_hooks(self.hook_python, self.root))
        interpreter, files = hook_config.parse_local_manifest(
            (self.root / hook_config.LOCAL_MANIFEST_RELATIVE).read_bytes())
        self.assertEqual(interpreter, self.hook_python)
        self.assertEqual(files[hook_config.HOOKS_RELATIVE], hashlib.sha256(hooks).hexdigest())
        manifest = json.loads((self.root / installer.MANIFEST_PATH).read_text())
        self.assertNotIn(hook_config.HOOKS_RELATIVE, manifest["files"])
        self.assertNotIn(hook_config.LOCAL_MANIFEST_RELATIVE, manifest["files"])
        self.assertIn(".codex/.gitignore", manifest["files"])
        # Both stay out of Git, in every clone, through the committed .codex/.gitignore.
        ignored = subprocess.run(
            ["git", "-C", str(self.root), "check-ignore", *hook_config.LOCAL_FILES],
            capture_output=True, text=True, check=False)
        self.assertEqual(ignored.stdout.split(), list(hook_config.LOCAL_FILES))
        self.assertEqual(hook_errors(self.target), [])
        self.assertFalse(any("hook" in item for item in installer.verify(self.target)["errors"]))
        # An unchanged update keeps the same bytes.
        self.install(update=True)
        self.assertEqual(hooks, (self.root / hook_config.HOOKS_RELATIVE).read_bytes())

    def test_remove_takes_the_hooks_and_record_and_refuses_edited_hooks(self) -> None:
        self.install()
        hooks = self.root / hook_config.HOOKS_RELATIVE
        original = hooks.read_bytes()
        hooks.write_bytes(original.replace(b"-I -B", b"-B"))
        with self.assertRaisesRegex(installer.InstallError, "refusing to remove"):
            installer.remove(self.target, apply=True)
        with self.assertRaisesRegex(installer.InstallError, "modified installed file: .codex/hooks.json"):
            self.install(update=True)
        hooks.write_bytes(original)
        report = installer.remove(self.target, apply=True)
        self.assertEqual(report["local_files"], sorted(hook_config.LOCAL_FILES))
        for relative in hook_config.LOCAL_FILES:
            self.assertFalse((self.root / relative).exists(), relative)

    def test_update_replaces_the_static_hooks_of_an_earlier_release(self) -> None:
        self.install()
        # What 0.8.x left: the static, committed hooks file owned by the install manifest,
        # and no local record.
        legacy = self.legacy_hooks()
        (self.root / hook_config.HOOKS_RELATIVE).write_bytes(legacy)
        (self.root / hook_config.LOCAL_MANIFEST_RELATIVE).unlink()
        manifest_path = self.root / installer.MANIFEST_PATH
        manifest = json.loads(manifest_path.read_text())
        manifest["files"][hook_config.HOOKS_RELATIVE] = hashlib.sha256(legacy).hexdigest()
        manifest_path.write_text(json.dumps(manifest))
        self.assertTrue(any("old form" in item and "./setup.sh" in item for item in hook_errors(self.target)))
        report = self.install(update=True)
        self.assertEqual(report["local_files"], sorted(hook_config.LOCAL_FILES))
        self.assertEqual((self.root / hook_config.HOOKS_RELATIVE).read_bytes(),
                         hook_config.render_hooks(self.hook_python, self.root))
        manifest = json.loads(manifest_path.read_text())
        self.assertNotIn(hook_config.HOOKS_RELATIVE, manifest["files"])
        self.assertEqual(hook_errors(self.target), [])

    def test_an_edited_static_file_of_an_earlier_release_is_not_replaced(self) -> None:
        self.install()
        legacy = self.legacy_hooks()
        manifest_path = self.root / installer.MANIFEST_PATH
        manifest = json.loads(manifest_path.read_text())
        manifest["files"][hook_config.HOOKS_RELATIVE] = hashlib.sha256(legacy).hexdigest()
        manifest_path.write_text(json.dumps(manifest))
        (self.root / hook_config.LOCAL_MANIFEST_RELATIVE).unlink()
        (self.root / hook_config.HOOKS_RELATIVE).write_bytes(legacy + b" ")
        with self.assertRaisesRegex(installer.InstallError, "modified obsolete file: .codex/hooks.json"):
            self.install(update=True)

    def test_verify_fails_on_old_edited_and_untrusted_hooks(self) -> None:
        self.install()
        hooks = self.root / hook_config.HOOKS_RELATIVE
        rendered = hooks.read_bytes()
        # The old $(git rev-parse) form, even though structurally valid.
        self.rewrite_hooks(self.hook_python, content=self.legacy_hooks())
        self.assertTrue(any("old form" in item for item in hook_errors(self.target)))
        # A hand-edited command, with the record updated to match its digest.
        self.rewrite_hooks(self.hook_python, content=rendered.replace(b"-I -B", b"-B", 1))
        self.assertTrue(any("differs from what the installer renders" in item
                            for item in hook_errors(self.target)))
        # The project moved: the rendered paths no longer name this checkout.
        hooks.write_bytes(rendered)
        (self.root / hook_config.LOCAL_MANIFEST_RELATIVE).write_bytes(
            hook_config.render_local_manifest(self.hook_python, rendered))
        self.assertEqual(hook_errors(self.target), [])
        # An interpreter in a temporary folder (a session can write it).
        planted = Path(os.path.realpath(self.directory)) / "python3"
        planted.write_text("#!/bin/sh\n")
        self.rewrite_hooks(planted)
        self.assertTrue(any("cannot be trusted" in item and "temporary" in item
                            for item in hook_errors(self.target)))
        # An interpreter outside every trusted installation folder.
        self.rewrite_hooks(self.hook_python)
        with patch.object(host_paths, "TRUSTED_INSTALL_ROOTS", ()), \
                patch.object(host_paths, "trusted_location_problem", lambda path, untrusted: None), \
                patch.object(host_paths, "account_home", lambda: Path("/nonexistent-home")), \
                patch.object(validation, "interpreter_problem", hook_config.interpreter_problem):
            self.assertTrue(any("trusted installation folder" in item for item in hook_errors(self.target)))
        # macOS's /usr/bin/python3 xcrun shim.
        self.rewrite_hooks(Path("/usr/bin/python3"))
        with patch.object(sys, "platform", "darwin"), \
                patch.object(validation, "interpreter_problem", hook_config.interpreter_problem):
            self.assertTrue(any("xcrun shim" in item for item in hook_errors(self.target)))
        # No record at all.
        hooks.write_bytes(rendered)
        (self.root / hook_config.LOCAL_MANIFEST_RELATIVE).unlink()
        self.assertTrue(any("record is missing" in item for item in hook_errors(self.target)))
        hooks.unlink()
        self.assertTrue(any("not installed in this checkout" in item for item in hook_errors(self.target)))

    def test_files_planted_in_the_orchestration_folder_refuse_before_any_write(self) -> None:
        orchestration = self.root / ".codex" / "orchestration"
        orchestration.mkdir(parents=True)
        (orchestration / "socket.py").write_text("raise SystemExit('planted')\n")
        (orchestration / "evil\x1b[31m.py").write_text("")
        (orchestration / "codex_agents" / "__pycache__").mkdir(parents=True)
        before = sorted(str(path) for path in self.root.rglob("*") if ".git" not in path.parts)
        for apply in (False, True):
            with self.subTest(apply=apply):
                with self.assertRaises(installer.InstallError) as caught:
                    installer.install(self.target, apply=apply, **self.inputs)
                message = str(caught.exception)
                self.assertIn(".codex/orchestration holds files the orchestrator does not install", message)
                self.assertIn("socket.py", message)
                self.assertIn("codex_agents", message)
                self.assertIn("evil[31m.py", message)  # control characters stripped
                self.assertNotIn("\x1b", message)
                self.assertIn("remove them and run ./setup.sh again", message)
        self.assertEqual(before, sorted(str(path) for path in self.root.rglob("*") if ".git" not in path.parts))
        # On an installed project, update refuses as well, and verify reports it.
        for path in ((orchestration / "socket.py"), (orchestration / "evil\x1b[31m.py")):
            path.unlink()
        (orchestration / "codex_agents" / "__pycache__").rmdir()
        (orchestration / "codex_agents").rmdir()
        self.install()
        (orchestration / "secrets.py").write_text("")
        with self.assertRaisesRegex(installer.InstallError, "secrets.py; remove them"):
            self.install(update=True)
        self.assertTrue(any("secrets.py; remove them" in error for error in installer.verify(self.target)["errors"]))

    def test_install_refuses_an_untrusted_interpreter_or_an_unquotable_project(self) -> None:
        planted = Path(os.path.realpath(self.directory)) / "python3"
        planted.write_text("#!/bin/sh\n")
        with patch.object(installer, "hook_interpreter", REAL_HOOK_INTERPRETER), \
                patch.object(installer, "interpreter_path", lambda project_root: str(planted)):
            with self.assertRaisesRegex(installer.InstallError, "cannot install the learning hooks"):
                installer.install(self.target, apply=False, **self.inputs)
        self.assertFalse((self.root / hook_config.HOOKS_RELATIVE).exists())
        quoted = Path(self.directory) / "it's"
        quoted.mkdir()
        target = InstallerTests.target(self, str(quoted))
        inputs = InstallerTests.project_inputs(self, str(quoted))
        with self.assertRaisesRegex(installer.InstallError, "cannot install the learning hooks.*quote"):
            installer.install(target, apply=True, **inputs)
        self.assertFalse((target / installer.MANIFEST_PATH).exists())


class InstallerTests(_HomeInstallerTests):
    @MACOS_SANDBOX_ONLY
    def test_clean_project_mapping_can_select_packaged_agent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = self.empty_target(directory)
            inputs = self.project_inputs(directory)
            inputs["project_agent_routing"].write_text(
                json.dumps(
                    {
                        "version": 1,
                        "roles": {"planning": "codex_agents_planner"},
                        "verifiers": {},
                    }
                ),
                encoding="utf-8",
            )

            report = installer.install(target, apply=True, **inputs)

            self.assertTrue(report["package_ready"], report)
            self.assertFalse(report["project_ready"], report)
            subprocess.run(["git", "-C", str(target), "add", "."], check=True)
            subprocess.run(
                ["git", "-C", str(target), "commit", "-qm", "install package"],
                check=True,
            )
            self.assertTrue(installer.verify(target)["ready"])

    def test_remove_preserves_unmanifested_bytecode(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = self.target(directory)
            installer.install(target, apply=True, **self.project_inputs(directory))
            cache = target / ".codex" / "orchestration" / "codex_agents" / "__pycache__"
            cache.mkdir()
            managed = cache / "routing.cpython-999.pyc"
            unknown = cache / "owner.cpython-999.pyc"
            managed.write_bytes(b"managed bytecode")
            unknown.write_bytes(b"owner bytecode")
            report = installer.remove(target, apply=True)
            self.assertNotIn("generated_files", report)
            self.assertTrue(managed.exists())
            self.assertTrue(unknown.exists())

    def test_modified_file_blocks_remove_and_update(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = self.target(directory)
            inputs = self.project_inputs(directory)
            installer.install(target, apply=True, **inputs)
            agent = target / ".codex" / "agents" / "codex_agents_researcher.toml"
            agent.write_text(agent.read_text() + "\n# local change\n")
            with self.assertRaisesRegex(installer.InstallError, "modified installed file"):
                installer.install(target, apply=True, update=True, **inputs)
            with self.assertRaisesRegex(installer.InstallError, "refusing to remove"):
                installer.remove(target, apply=True)

    def test_manifest_cannot_claim_git_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = self.target(directory)
            manifest = target / installer.MANIFEST_PATH
            manifest.parent.mkdir(parents=True)
            manifest.write_text(
                json.dumps(
                    {"format": 1, "version": "0", "files": {".git/config": "0" * 64}}
                )
            )
            with self.assertRaisesRegex(installer.InstallError, "unsupported package path"):
                installer.verify(target)

    def test_dangling_manifest_symlink_is_rejected_without_outside_write(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = self.target(directory)
            manifest = target / installer.MANIFEST_PATH
            manifest.parent.mkdir(parents=True)
            outside = Path(directory) / "outside.json"
            manifest.symlink_to(outside)
            with self.assertRaisesRegex(installer.InstallError, "symlinked install path"):
                installer.install(
                    target, apply=True, **self.project_inputs(directory)
                )
            self.assertFalse(outside.exists())

    def test_manifest_parent_symlink_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = self.target(directory)
            outside = Path(directory) / "outside"
            outside.mkdir()
            (target / ".codex" / "orchestration").symlink_to(
                outside, target_is_directory=True
            )
            with self.assertRaisesRegex(installer.InstallError, "symlinked install path"):
                installer.install(target, apply=True)
            self.assertEqual([], list(outside.iterdir()))

    def test_install_retains_pinned_root_during_root_symlink_swap(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = self.target(directory)
            inputs = self.project_inputs(directory)
            detached = Path(directory) / "target-detached"
            outside = Path(directory) / "outside"
            outside.mkdir()
            original = installer._plan_install

            def swap_after_plan(*args, **kwargs):
                plan = original(*args, **kwargs)
                target.rename(detached)
                target.symlink_to(outside, target_is_directory=True)
                return plan

            with patch.object(installer, "_plan_install", side_effect=swap_after_plan):
                with self.assertRaises(installer.InstallError):
                    installer.install(target, apply=True, **inputs)
            self.assertTrue((detached / installer.MANIFEST_PATH).is_file())
            self.assertFalse((outside / installer.MANIFEST_PATH).exists())

    def test_missing_project_inputs_fail_before_install(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = self.target(directory)
            with self.assertRaisesRegex(
                installer.InstallError, "required project agent routing configuration"
            ):
                installer.install(target, apply=True)
            self.assertFalse((target / installer.MANIFEST_PATH).exists())


for _name in dir(_HomeInstallerTests):  # every other test of InstallerTests runs in test_installer
    if _name.startswith("test") and _name not in vars(InstallerTests):
        setattr(InstallerTests, _name, None)
del _HomeInstallerTests
