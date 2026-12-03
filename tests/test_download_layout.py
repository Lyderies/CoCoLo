"""ONE-A: one download per platform: the CoCoLo folder with `cocolo` at the top, the catalogue and private names unchanged."""
import json
import os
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
        (self.source / "scripts" / "tool.py").write_text("print(1)\n")
        (self.source / "docs" / "guide.md").write_text("guide\n")
        (self.source / "docs" / "batch-0001-full-run.txt").write_text("log\n")
        (self.source / "docs" / "requirements" / "x.md").write_text("notes\n")
        (self.source / "tests" / "test_x.py").write_text("")
        for target in release.TARGETS:
            (self.builds / ("cocolo-terminal-" + target)).write_bytes(("binary " + target).encode())
        self.catalogue = release.catalogue(self.builds, release.SOURCE_COMMIT)
        (self.source / "packages" / "terminal" / "catalogue.json").write_text(json.dumps(self.catalogue))
        patch = unittest.mock.patch.object(release, "CATALOGUE_PATH", self.source / "packages" / "terminal" / "catalogue.json", create=True)
        patch.start()
        self.addCleanup(patch.stop)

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
        self.assertTrue((self.dest / "setup.sh").exists() and (self.dest / "docs" / "guide.md").exists())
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


if __name__ == "__main__":
    unittest.main()
