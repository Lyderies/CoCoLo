"""S29a: the probe programs of scripts/linux_limits_check.py, run locally at tiny sizes.

The lines they write are the ones the interpreters read, so a probe that never wrote its line would leave every cap
"unknown" and fail the job. They start a python process each; no podman, no container.
"""
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from test_framework import requirements  # noqa: E402

_SPEC = importlib.util.spec_from_file_location("linux_limits_check_probes", ROOT / "scripts" / "linux_limits_check.py")
llc = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = llc
_SPEC.loader.exec_module(llc)

MIB = 1024 * 1024


def outcome(**values):
    return llc.Outcome(**{"start": "launched", **values})


class ProbeCommandTests(unittest.TestCase):
    """The probe programs run locally at tiny sizes: the lines they write are the ones the interpreters read."""

    __why_not_scenario__ = "The probe programs run in a real container only in the linux-limits CI job on Linux."

    def run_probe(self, source, *arguments):
        return subprocess.run([sys.executable, "-B", "-c", source, *arguments], capture_output=True, text=True,
                              timeout=60, stdin=subprocess.DEVNULL)

    @requirements("S29a-1")
    def test_S29a_1_memory_probe_reports_done_when_nothing_stops_it(self):
        with tempfile.TemporaryDirectory() as folder:
            result = Path(folder, "result.txt")
            done = self.run_probe(llc.MEMORY_PROBE, str(result), "16")
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertEqual("done 16", result.read_text().strip())
            self.assertEqual("unenforced", llc.interpret("memory", outcome(result=result.read_text(), exit_code=0)).status)

    @requirements("S29a-2")
    def test_S29a_2_pids_probe_reports_its_count_and_no_error_when_nothing_stops_it(self):
        with tempfile.TemporaryDirectory() as folder:
            result = Path(folder, "result.txt")
            done = self.run_probe(llc.PIDS_PROBE, str(result), "3")
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertEqual("count=3 error=", result.read_text().strip())

    @requirements("S29a-2")
    def test_S29a_2_pids_probe_in_hold_mode_waits_for_the_release_file_then_ends(self):
        with tempfile.TemporaryDirectory() as folder:
            result, release = Path(folder, "result.txt"), Path(folder, "release")
            release.write_text("1")  # already released: the probe must not wait the full 30 s
            done = self.run_probe(llc.PIDS_PROBE, str(result), "2", "hold", str(release))
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertEqual("count=2 error=", result.read_text().strip())

    @requirements("S29a-3")
    def test_S29a_3_disk_probe_reports_bytes_written_and_no_error_when_nothing_stops_it(self):
        with tempfile.TemporaryDirectory() as folder:
            result = Path(folder, "result.txt")
            done = self.run_probe(llc.DISK_PROBE, str(result), folder, str(2 * MIB))
            self.assertEqual(0, done.returncode, done.stderr)
            found = re.fullmatch(r"fstype=(\S+) total=(\d+) avail=(\d+) written=(\d+) error=", result.read_text().strip())
            self.assertIsNotNone(found, result.read_text())
            self.assertEqual(2 * MIB, int(found.group(4)))
            self.assertGreater(int(found.group(2)), 0)
            self.assertEqual([], [name for name in os.listdir(folder) if name != "result.txt"])

    @requirements("S29a-3")
    def test_S29a_3_disk_probe_reports_enospc_when_the_fill_runs_out_of_space(self):
        with tempfile.TemporaryDirectory() as folder:
            result = Path(folder, "result.txt")
            patch = ("import errno, os\nreal = os.write\ncalls = [0]\n"
                     "def write(fd, data):\n    calls[0] += 1\n"
                     "    if calls[0] > 3:\n        raise OSError(errno.ENOSPC, 'full')\n    return real(fd, data)\n"
                     "os.write = write\n")
            done = self.run_probe(patch + llc.DISK_PROBE, str(result), folder, str(64 * MIB))
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertRegex(result.read_text(), r"^fstype=\S+ total=\d+ avail=\d+ written=\d+ error=ENOSPC\n?$")

    @requirements("S29a-1", "S29a-2", "S29a-3")
    def test_S29a_probe_sources_compile_and_the_caps_sit_below_their_targets(self):
        for name in ("MEMORY_PROBE", "PIDS_PROBE", "DISK_PROBE"):
            compile(getattr(llc, name), name, "exec")
        self.assertLess(llc.MEMORY_CAP_BYTES, llc.MEMORY_TARGET_MIB * MIB)
        self.assertLess(llc.PIDS_CAP, llc.PIDS_TARGET)
        self.assertLess(llc.DISK_CAP_BYTES, llc.DISK_TARGET_BYTES)


if __name__ == "__main__":
    unittest.main()
