"""ONE-A: one download per platform: the CoCoLo folder with `cocolo` at the top, the catalogue and private names unchanged."""
import ast
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.append(str(ROOT / "scripts"))

from test_framework import requirements  # noqa: E402


class DownloadLayoutTests(unittest.TestCase):
    def setUp(self):
        from setup_wizard import terminal_release as release
        self.release = release
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(os.path.realpath(self.tmp.name))
        self.source, self.builds, self.dest = base / "source", base / "builds", base / "download"
        for folder in (self.source / "scripts", self.source / "packages" / "terminal", self.source / "docs" / "requirements",
                       self.source / "tests", self.builds):
            folder.mkdir(parents=True)
        self.builds.chmod(0o755)
        (self.source / "setup.sh").write_text("#!/bin/bash\n")
        (self.source / "setup.sh").chmod(0o755)
        (self.source / "scripts" / "install.py").write_text("print(1)\n")
        (self.source / "docs" / "getting-started.md").write_text("guide\n")
        (self.source / "docs" / "batch-0001-full-run.txt").write_text("log\n")
        (self.source / "docs" / "requirements" / "x.md").write_text("notes\n")
        (self.source / "tests" / "test_x.py").write_text("")
        for target in release.TARGETS:
            (self.builds / ("cocolo-terminal-" + target)).write_bytes(("binary " + target).encode())
        self.catalogue = release.catalogue(self.builds, release.SOURCE_COMMIT)
        (self.source / "packages" / "terminal" / "catalogue.json").write_text(json.dumps(self.catalogue))
        self.git_commit_all()
        patch = unittest.mock.patch.object(release, "CATALOGUE_PATH", self.source / "packages" / "terminal" / "catalogue.json", create=True)
        patch.start()
        self.addCleanup(patch.stop)

    def git_commit_all(self):
        for args in (["init", "-q"], ["add", "-A", "-f"]):
            subprocess.run(["git", "-C", str(self.source)] + args, check=True, capture_output=True)

    def add_tracked(self, name, content="x\n"):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        subprocess.run(["git", "-C", str(self.source), "add", "-f", name], check=True, capture_output=True)

    @requirements('ONE-A', why_not_scenario='Builds the layout from fixtures with fake binaries; the layout is the scenario.')
    def test_the_download_has_cocolo_at_the_top_with_the_catalogues_bytes_and_unchanged_names(self):
        from build_download_layout import lay_out
        lay_out(self.source, self.builds, "darwin-arm64", self.dest)
        top = self.dest / "cocolo"
        self.assertEqual(b"binary darwin-arm64", top.read_bytes())  # the very bytes the catalogue's digest names
        self.assertTrue(os.access(top, os.X_OK))
        shipped = json.loads((self.dest / "packages" / "terminal" / "catalogue.json").read_text())
        self.assertEqual(self.catalogue, shipped)  # unchanged: the release names stay cocolo-terminal-<target>
        self.assertEqual("cocolo-terminal-darwin-arm64", shipped["binaries"]["darwin-arm64"]["file"])
        self.assertEqual([], [p.name for p in self.dest.rglob("cocolo-terminal-*")])  # exactly one terminal in the download
        self.assertTrue((self.dest / "setup.sh").exists() and (self.dest / "docs" / "getting-started.md").exists())
        self.assertFalse((self.dest / "tests").exists())
        self.assertFalse((self.dest / "docs" / "requirements").exists())
        self.assertFalse((self.dest / "docs" / "batch-0001-full-run.txt").exists())

    @requirements('ONE-A', why_not_scenario='Builds the layout from fixtures with fake binaries; the refusal is the scenario.')
    def test_a_binary_that_is_not_the_catalogues_or_a_used_folder_writes_nothing(self):
        from build_download_layout import lay_out
        (self.builds / "cocolo-terminal-linux-amd64").write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            lay_out(self.source, self.builds, "linux-amd64", self.dest)
        self.assertFalse(self.dest.exists())
        self.dest.mkdir()
        (self.dest / "keep").write_text("mine")
        with self.assertRaises(ValueError):
            lay_out(self.source, self.builds, "darwin-arm64", self.dest)
        self.assertEqual(["keep"], [p.name for p in self.dest.iterdir()])

    @requirements('ONE-A', why_not_scenario='Builds the layout from a fixture repository; the manifest is the scenario.')
    def test_only_the_distribution_manifest_ships(self):
        from build_download_layout import lay_out
        for name in ("packages/codex-agents/tests/test_x.py", "packages/claude-agents/tests/test_y.py", "docs/ci5-full-run.txt",
                     "docs/standard/REVIEW-r1-RESPONSE.md", "docs/p6-integration/RESULT.md", "packages/terminal/cocolo-terminal-linux-amd64",
                     "scripts/measure_s14c.py", "REVIEW-LOWS.md", "docs/standard/COCOLO-STANDARD-0.1.md"):
            self.add_tracked(name)
        (self.source / "docs" / "untracked-notes.md").write_text("never shipped")  # untracked: not shipped
        lay_out(self.source, self.builds, "darwin-arm64", self.dest)
        shipped = sorted(str(p.relative_to(self.dest)) for p in self.dest.rglob("*") if p.is_file())
        for name in ("packages/codex-agents/tests/test_x.py", "packages/claude-agents/tests/test_y.py", "docs/ci5-full-run.txt",
                     "docs/standard/REVIEW-r1-RESPONSE.md", "docs/p6-integration/RESULT.md", "packages/terminal/cocolo-terminal-linux-amd64",
                     "scripts/measure_s14c.py", "REVIEW-LOWS.md", "docs/untracked-notes.md"):
            self.assertNotIn(name, shipped)
        self.assertIn("docs/standard/COCOLO-STANDARD-0.1.md", shipped)
        self.assertIn("cocolo", shipped)

    @requirements('ONE-A', why_not_scenario='Builds the layout from a fixture repository; the refusal is the scenario.')
    def test_a_git_less_source_is_refused(self):
        from build_download_layout import lay_out
        shutil.rmtree(self.source / ".git")
        with self.assertRaises(ValueError):
            lay_out(self.source, self.builds, "darwin-arm64", self.dest)
        self.assertFalse(self.dest.exists())

    @requirements('ONE-A', why_not_scenario='Builds the layout from fixtures with planted symlinks; the refusal is the scenario.')
    def test_a_symlink_on_the_source_path_refuses_and_writes_nothing(self):
        from build_download_layout import lay_out
        outside = self.source.parent / "outside"
        outside.mkdir()
        (outside / "evil.py").write_text("stolen")
        shutil.rmtree(self.source / "scripts")
        self.add_tracked("scripts/setup_wizard/evil.py")
        subprocess.run(["git", "-C", str(self.source), "commit", "-qm", "x", "--allow-empty"], capture_output=True)
        shutil.rmtree(self.source / "scripts" / "setup_wizard")
        os.symlink(outside, self.source / "scripts" / "setup_wizard")  # parent directory symlink, tracked children regular outside
        with self.assertRaises(ValueError):
            lay_out(self.source, self.builds, "darwin-arm64", self.dest)
        self.assertFalse(self.dest.exists())
        link = self.source.parent / "source-link"
        os.symlink(self.source, link)  # the source root reached through a symlink
        with self.assertRaises(ValueError):
            lay_out(link, self.builds, "darwin-arm64", self.dest)

    @requirements('ONE-A', why_not_scenario='Builds the layout from fixtures with planted symlinks; the refusal is the scenario.')
    def test_a_symlink_on_the_destination_path_refuses_even_when_empty(self):
        from build_download_layout import lay_out
        real = self.source.parent / "real-empty"
        real.mkdir()
        os.symlink(real, self.dest)  # an empty symlinked destination
        with self.assertRaises(ValueError):
            lay_out(self.source, self.builds, "darwin-arm64", self.dest)
        self.assertEqual([], list(real.iterdir()))
        holder = self.source.parent / "holder"
        holder.mkdir()
        os.symlink(holder, self.source.parent / "alias")  # an ancestor of the destination is a symlink
        with self.assertRaises(ValueError):
            lay_out(self.source, self.builds, "darwin-arm64", self.source.parent / "alias" / "download")
        self.assertEqual([], list(holder.iterdir()))


class BuiltDownloadWorksTests(unittest.TestCase):
    """ONE-A: a built download must WORK, not just look right: the engine's own initialize preload runs from the laid-out folder."""

    @requirements('ONE-A', why_not_scenario='Checks the real manifest against file-based imports discovered in the entry-point source.')
    def test_every_path_loaded_helper_is_in_the_download_manifest(self):
        from build_download_layout import shipped_files
        shipped = shipped_files(ROOT)
        for entrypoint in ("packages/codex-agents/scripts/install.py", "scripts/attest.py"):
            source = ROOT / entrypoint
            namespace = runpy.run_path(str(source))
            loads = [node for node in ast.walk(ast.parse(source.read_text()))
                     if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                     and node.func.attr == "spec_from_file_location"]
            self.assertTrue(loads, entrypoint)
            for call in loads:
                # Resolve the source expression, including named path constants, rather than pinning today's helper names.
                location = (call.args[1] if len(call.args) > 1 else
                            next(keyword.value for keyword in call.keywords if keyword.arg == "location"))
                path = eval(compile(ast.Expression(location), str(source), "eval"), namespace)
                relative = Path(path).resolve().relative_to(ROOT).as_posix()
                with self.subTest(entrypoint=entrypoint, helper=relative):
                    self.assertIn(relative, shipped)

    @requirements('ONE-A', why_not_scenario='Imports the real installer and attestation tool in isolation from a built download.')
    def test_installer_and_attest_import_from_a_built_download(self):
        from setup_wizard import terminal_release as release
        from build_download_layout import lay_out
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(os.path.realpath(tmp))
            builds, dest = base / "builds", base / "download"
            builds.mkdir(mode=0o755)
            for target in release.TARGETS:
                (builds / ("cocolo-terminal-" + target)).write_bytes(("binary " + target).encode())
            catalogue = base / "catalogue.json"
            catalogue.write_text(json.dumps(release.catalogue(builds, release.SOURCE_COMMIT)))
            with unittest.mock.patch.object(release, "CATALOGUE_PATH", catalogue, create=True):
                lay_out(ROOT, builds, "darwin-arm64", dest)
            for entrypoint in ("packages/codex-agents/scripts/install.py", "scripts/attest.py"):
                with self.subTest(entrypoint=entrypoint):
                    code = ("import runpy\n"
                            "runpy.run_path(%r)\nprint('ready')\n" % str(dest / entrypoint))
                    done = subprocess.run(
                        [sys.executable, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", "-c", code],
                        cwd=base, env={"PATH": os.defpath}, capture_output=True, text=True, timeout=120)
                    self.assertEqual((0, "ready"), (done.returncode, done.stdout.strip()), done.stderr[-2000:])

    @requirements('ONE-A', why_not_scenario='Lays out the real repository into a temp folder and loads the engine from there; the download working is the scenario.')
    def test_the_engine_preload_runs_from_a_built_download(self):
        from setup_wizard import terminal_release as release
        from build_download_layout import lay_out
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(os.path.realpath(tmp))
            builds, dest = base / "builds", base / "download"
            builds.mkdir()
            builds.chmod(0o755)
            for target in release.TARGETS:
                (builds / ("cocolo-terminal-" + target)).write_bytes(("binary " + target).encode())
            catalogue = base / "catalogue.json"
            catalogue.write_text(json.dumps(release.catalogue(builds, release.SOURCE_COMMIT)))
            with unittest.mock.patch.object(release, "CATALOGUE_PATH", catalogue, create=True):
                lay_out(ROOT, builds, "darwin-arm64", dest)
            code = ("import sys; sys.path.insert(0, %r)\n"
                    "from setup_wizard import inproc\n"
                    "from pathlib import Path\n"
                    "assert inproc.CLONE == Path(%r), inproc.CLONE\n"
                    "inproc.preload()\nprint('ready')\n" % (str(dest / "scripts"), str(dest)))
            done = subprocess.run([sys.executable, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", "-c", code],
                                  cwd=str(base), capture_output=True, text=True, timeout=120)
            self.assertEqual((0, "ready"), (done.returncode, done.stdout.strip()), done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
