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
import time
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

    def released(self, folder):
        """The host's side of the handshake done up front: go, release and every step's sampled-<n> already there."""
        for name in ("go", "release", *(f"sampled-{number}" for number in range(1, 401))):
            Path(folder, name).write_text("1\n")

    def acknowledge(self, folder):
        """The host's per-step acknowledgement of the memory probe's progress (sampled-<n>)."""
        progress = Path(folder, "progress")
        text = progress.read_text().strip() if progress.exists() else ""
        if text.isdigit():
            Path(folder, f"sampled-{text}").write_text("1\n")

    def wait_for(self, path, process, seconds=20):
        deadline = time.monotonic() + seconds
        while not path.exists():
            self.assertIsNone(process.poll(), f"the probe ended before writing {path.name}")
            self.assertLess(time.monotonic(), deadline, f"no {path.name} within {seconds} s")
            self.acknowledge(path.parent)
            time.sleep(0.02)

    def assert_handshake(self, source, target, signal):
        """ready -> (nothing happens until go) -> result + signal -> (held, no timeout) -> ends only on release."""
        with tempfile.TemporaryDirectory() as folder:
            process = subprocess.Popen([sys.executable, "-B", "-c", source, folder, target], stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            try:
                self.wait_for(Path(folder, "ready"), process)
                # The probe names itself: its own pid and cgroup (the host checks them against what it reads).
                ready = Path(folder, "ready").read_text().strip()
                self.assertRegex(ready, r"^pid=\d+ cgroup=\S+$")
                self.assertEqual(f"pid={process.pid}", ready.split()[0])
                time.sleep(0.3)
                self.assertEqual({"ready"}, set(os.listdir(folder)) - {"ready.tmp"}, "the load started before go")
                Path(folder, "go").write_text("1\n")
                self.wait_for(Path(folder, signal), process)
                self.assertTrue(Path(folder, "result.txt").exists(), "the signal came before the result")
                time.sleep(1.0)
                self.assertIsNone(process.poll(), "the probe stopped holding before the release")
                Path(folder, "release").write_text("1\n")
                self.assertEqual(0, process.wait(timeout=20))
                self.files = {name: Path(folder, name).read_text() for name in os.listdir(folder)}
                return Path(folder, "result.txt").read_text().strip()
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                process.stderr.close()

    @requirements("S29a-1")
    def test_S29a_1_memory_probe_reports_done_when_nothing_stops_it(self):
        with tempfile.TemporaryDirectory() as folder:
            result = Path(folder, "result.txt")
            self.released(folder)
            done = self.run_probe(llc.MEMORY_PROBE, folder, "16")
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertEqual("done 16", result.read_text().strip())
            self.assertEqual("unenforced", llc.interpret("memory", outcome(result=result.read_text(), exit_code=0)).status)

    @requirements("S29a-1")
    def test_S29a_1_memory_probe_reports_the_childs_kill_signal_and_progress(self):
        with tempfile.TemporaryDirectory() as folder:
            self.released(folder)
            # The allocating child is SIGKILLed on its third chunk, as an out-of-memory kill would do.
            patch = ("import builtins, os\nreal = builtins.bytearray\ncalls = [0]\n"
                     "def chunk(size):\n    calls[0] += 1\n"
                     "    if calls[0] > 2:\n        os.kill(os.getpid(), 9)\n    return real(size)\n"
                     "builtins.bytearray = chunk\n")
            done = self.run_probe(patch + llc.MEMORY_PROBE, folder, "64")
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertEqual("killed signal=9 mib=8", Path(folder, "result.txt").read_text().strip())

    @requirements("S29a-1")
    def test_S29a_1_memory_probe_steps_only_after_the_host_sampled_the_last_one(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("go", "release"):
                Path(folder, name).write_text("1\n")
            process = subprocess.Popen([sys.executable, "-B", "-c", llc.MEMORY_PROBE, folder, "12"],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                progress = Path(folder, "progress")
                deadline = time.monotonic() + 20
                while not (progress.exists() and progress.read_text().strip() == "4"):
                    self.assertLess(time.monotonic(), deadline, "no first step")
                    time.sleep(0.02)
                time.sleep(0.5)
                self.assertEqual("4", progress.read_text().strip(), "the child went on without the host's sample")
                Path(folder, "sampled-4").write_text("1\n")
                while progress.read_text().strip() != "8":
                    self.assertLess(time.monotonic(), deadline, "no second step after sampled-4")
                    time.sleep(0.02)
            finally:
                process.kill()
                process.wait()

    @requirements("S29a-1")
    def test_S29a_1_memory_probe_allocates_only_after_go_and_holds_until_released(self):
        self.assertEqual("done 8", self.assert_handshake(llc.MEMORY_PROBE, "8", "finished"))

    @requirements("S29a-2")
    def test_S29a_2_pids_probe_reports_its_count_and_no_error_when_nothing_stops_it(self):
        with tempfile.TemporaryDirectory() as folder:
            result = Path(folder, "result.txt")
            self.released(folder)
            done = self.run_probe(llc.PIDS_PROBE, folder, "3")
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertEqual("count=3 error=", result.read_text().strip())

    @requirements("S29a-2")
    def test_S29a_2_pids_probe_forks_only_after_go_and_holds_its_children_until_released(self):
        self.assertEqual("count=3 error=", self.assert_handshake(llc.PIDS_PROBE, "3", "saturated"))
        children = self.files["children"].split()  # the held children's pids, for the host's identity check
        self.assertEqual(3, len(set(children)))
        self.assertTrue(all(child.isdigit() for child in children))
        self.assertNotIn("range(300)", llc.PIDS_PROBE)  # no timed wait: the host releases it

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
