from __future__ import annotations

# ruff: noqa: I001 -- tests.support bootstraps the native package import path.

import json
import unittest

import tests.support  # noqa: F401
from tests.support import BUNDLE_ROOT, REPOSITORY_ROOT
from test_framework import requirements

from codex_agents.learning_store import COLLECTOR_RUNTIME_DIGEST
from codex_agents.runtime_files import (
    PACKAGE_DATA_FILES,
    RUNTIME_FILES,
    runtime_digest,
)

RELEASES = REPOSITORY_ROOT / "runtime-releases.json"


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


class RuntimeReleaseTests(unittest.TestCase):
    """A collector authorizes one build per version, so a runtime change needs a new version."""

    def test_current_runtime_is_recorded_for_the_current_version(self) -> None:
        releases = json.loads(RELEASES.read_text(encoding="utf-8"))
        version = (BUNDLE_ROOT / "VERSION").read_text(encoding="ascii").strip()
        self.assertEqual("0.8.114", version)
        self.assertEqual(["0.8.93", "0.8.94", "0.8.95", "0.8.96", "0.8.97", "0.8.98", "0.8.99", "0.8.100", "0.8.101", "0.8.102", "0.8.103", "0.8.104", "0.8.105", "0.8.106", "0.8.107", "0.8.108", "0.8.109", "0.8.110", "0.8.111", "0.8.112", "0.8.113", "0.8.114"], list(releases)[-22:])
        self.assertEqual('e33cd1c5e17eefc09ed9521267e84854a370ace2a541cfc93a58fa558dc55f7d', releases['0.8.108'])
        self.assertNotEqual(releases['0.8.108'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('7a07ebe2e4bd0d08ba4813fba0a97796da84c34fdc6af63ba19a44ed0607afe7', releases['0.8.110'])
        self.assertNotEqual(releases['0.8.110'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('ab90397956c4d8598b407f29d674e8dd8e476d980a6b22aaafb64bcb75ccd2db', releases['0.8.111'])
        self.assertNotEqual(releases['0.8.111'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('741b71a994034dc59e82696f356619ef09d54567c606da7e2d047def99b15066', releases['0.8.112'])
        self.assertNotEqual(releases['0.8.112'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('2f5d52fd6eb95e5121bb0398e5f9be93fa9dc019172c00fbc0c92eba6a40da4b', releases['0.8.113'])
        self.assertNotEqual(releases['0.8.113'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('2f282d177645b90484ac56275d13a9f1d1bf4aa6f28f0c131ec718e5bb617d92', releases['0.8.109'])
        self.assertNotEqual(releases['0.8.109'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('9d92bce00985bdaccee77bb3fed3d918850c9587b5d938cd25ebed1e48be8658', releases['0.8.107'])
        self.assertNotEqual(releases['0.8.107'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('c27d78f8eb37a2b02ab0ad9adbdfc44e86dd00586945e90ce7d64c07d0421ba6', releases['0.8.106'])
        self.assertNotEqual(releases['0.8.106'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('456061cf30011ce8c0bc375daacef9bbc42e25863faf38f854bb1b81f296ed8e', releases['0.8.105'])
        self.assertNotEqual(releases['0.8.105'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('ea6968e378bae5e5bf62e66e120588ab914ef8e732ef64a7034bde61360d72b5', releases['0.8.104'])
        self.assertNotEqual(releases['0.8.104'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('b457e602684bef43980384cf99f73cb8501e226d6e9568fd1d267fefd4d2c64f', releases['0.8.103'])
        self.assertNotEqual(releases['0.8.103'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('8a30377d643dfc7cabf4647a13465ed88968dbc06badbfc2acffe532a96067d4', releases['0.8.102'])
        self.assertNotEqual(releases['0.8.102'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('50c812324c0a54715d4c416aafc7ffe08397ee1a6bbb71723dcf7006bf4060f2', releases['0.8.101'])
        self.assertNotEqual(releases['0.8.101'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('28b1478c2622cf69d1386dc4dd7614f22538a749969c981b62a79a849b3b936b', releases['0.8.100'])
        self.assertNotEqual(releases['0.8.100'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual('1a742e1103d2c6bdc8cc6c255b590eb1b4b26e28d195767a7bafc24b01e54191', releases['0.8.99'])
        self.assertNotEqual(releases['0.8.99'], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual(
            "c0d15547fe20e3cf96aca84b27aaf8f7bf1b1536f4f3da6a1e1c4775456ecefc", releases["0.8.98"],
        )
        self.assertNotEqual(releases["0.8.98"], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual(
            "512759a9d0c4bdb971c9ab5ac37098d7fd6920ec82f086fc901ee7a8d2169057", releases["0.8.97"],
        )
        self.assertNotEqual(releases["0.8.97"], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual(
            "c5f1d74fe3118bb9bb8a42c2014ea316afc72d19071ed0ada07c24f637c506be", releases["0.8.96"],
        )
        self.assertNotEqual(releases["0.8.96"], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual(
            "72dda5985fadbf4a86c98e6b0fbd0fc073bedc2b502f31e4d346d8d51b8e24fc", releases["0.8.95"],
        )
        self.assertNotEqual(releases["0.8.95"], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual(
            "4a8599d647a0e2c27910a2e023bfff1dd9dfe2b416133dc7f4ac039a0789dcb7", releases["0.8.94"],
        )
        self.assertNotEqual(releases["0.8.94"], COLLECTOR_RUNTIME_DIGEST)
        self.assertEqual(
            "4726d9cfbbe1a0f219e84406a86714ca864e864fc48909aa37b009e12aa53de8", releases["0.8.92"],
        )
        self.assertEqual(
            "2992f9789ef51d782c0cec79927c94d2639c1fc74bd605586ae6b5dcbf9178fe", releases["0.8.93"],
        )
        self.assertIn(
            version, releases,
            f"VERSION {version} has no entry in runtime-releases.json",
        )
        self.assertEqual(
            releases[version], COLLECTOR_RUNTIME_DIGEST,
            "the collector runtime changed: bump VERSION and record the new digest",
        )

    @requirements("AS-5")
    def test_AS_5_astra_63_release_retains_previous_digest(self) -> None:
        releases = json.loads(RELEASES.read_text(encoding="utf-8"))
        self.assertIn("0.8.91", releases)
        self.assertEqual("9ae116eeee2fbbea9918e46dfc35035ab725eb87d20da9468da4367dd4a7e5b8",
                         releases["0.8.91"])
        self.assertEqual("0b8582d3654a74a80899497c144cf9ce110451c22b2ad7ebfdf57717e6669933",
                         releases["0.8.90"])

    def test_the_runtime_file_set_is_exactly_the_package_orchestration_files(self) -> None:
        # The protected copy and the runtime digest use this constant, never a
        # project's manifest, so it must name every file the CLI may load.
        orchestration = BUNDLE_ROOT / ".codex" / "orchestration"
        bundled = {
            path.relative_to(orchestration).as_posix()
            for path in orchestration.rglob("*")
            if path.is_file() and "__pycache__" not in path.parts
            and path.name != ".DS_Store"
        }
        self.assertEqual(bundled, {*RUNTIME_FILES, *PACKAGE_DATA_FILES})
        self.assertEqual(list(RUNTIME_FILES), sorted(set(RUNTIME_FILES)))
        self.assertEqual(
            COLLECTOR_RUNTIME_DIGEST,
            runtime_digest({
                relative: (orchestration / relative).read_bytes()
                for relative in RUNTIME_FILES
            }),
        )

    def test_versions_increase_and_digests_are_unique(self) -> None:
        releases = json.loads(RELEASES.read_text(encoding="utf-8"))
        versions = list(releases)
        self.assertEqual(versions, sorted(versions, key=_version_key))
        self.assertEqual(len(set(releases.values())), len(releases))

    @requirements("R110S-4")
    def test_release_cut_has_no_duplicate_digest_and_no_version_gap(self) -> None:
        """R110S-4: runtime_lineage.release_versions empties the whole map on one duplicate digest, and a missing
        version breaks the chain of verified predecessors. 0.8.39 was a candidate that was never released."""
        self.assertEqual([], release_cut_problems(json.loads(RELEASES.read_text(encoding="utf-8"))))
        self.assertTrue(release_cut_problems({"0.8.1": "a" * 64, "0.8.2": "a" * 64}))
        self.assertTrue(release_cut_problems({"0.8.1": "a" * 64, "0.8.3": "b" * 64}))
        self.assertEqual([], release_cut_problems({"0.8.1": "a" * 64, "0.8.2": "b" * 64}))
        self.assertEqual([], release_cut_problems({"0.8.2": "b" * 64, "0.9.0": "c" * 64}))
        self.assertTrue(release_cut_problems({"0.8.2": "b" * 64, "0.9.1": "c" * 64}))
        self.assertTrue(release_cut_problems({"0.8.3": "b" * 64, "0.8.1": "a" * 64}))


UNRELEASED = {"0.8.39"}


def release_cut_problems(releases: dict) -> list[str]:
    problems = []
    digests = list(releases.values())
    problems += [f"duplicate digest {d[:12]}" for d in set(digests) if digests.count(d) > 1]
    keys = sorted(_version_key(v) for v in releases)
    for before, after in zip(keys, keys[1:]):
        bump = after[:2] == (before[0], before[1] + 1) and after[2] == 0
        gap = not bump and (after[:2] != before[:2] or after[2] != before[2] + 1)
        skipped = ".".join(map(str, (*before[:2], before[2] + 1)))
        if gap and not (after[:2] == before[:2] and after[2] == before[2] + 2 and skipped in UNRELEASED):
            problems.append(f"version gap after {'.'.join(map(str, before))}")
    return problems


if __name__ == "__main__":
    unittest.main()
