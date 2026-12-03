# T-FAST part 3 lane B: setup family (decision 897)

Status: done, committed on test/tfast3-b (base 85aaede2). Not pushed.

## Cut 2: one installed-project snapshot per run (tests/setup_snapshot.py)
- `SetupUpdateSupport.installed()` now goes through `setup_snapshot.installed(self, self.real_install)`; `real_install()` is the old
  wizard-driven body, unchanged. First test of a run installs for real and publishes a copy of its test folder under
  `$COCOLO_TEST_RUN_FOLDER/setup-installed-snapshot` (parallel_tests.py passes the run folder; a per-process folder otherwise).
  Later tests copy it into their own folder and relocate. A busy/failed/non-relocatable snapshot means a real install (never worse).
- Relocation: old folder -> new folder in every text file (logs, setup-projects, claude-settings record, hooks.json), hash pins of
  rewritten files (local-install.json), ownership record file renamed (name = sha256 of realpath(project)), and the path-bound verified
  bytecode: each .pyc rewritten (equal-length path), cache manifest entries and manifest digest recomputed with bytecode_runtime's own
  serialisation, install-manifest.json digest updated and the install commit amended. Equal-length check, residual-path scan, and
  "no git file or committed file holds the path" check at publish; otherwise fall back to a real install.
- Proof (equivalence, before the test acts): a real install made at exactly path B vs the snapshot restored to path B, for installed(),
  planted() and installed()+make_newer(): 650/651/650 entries (every file's mode+sha256 incl. logs, bytecode, manifests; git tree,
  commit count, status, ls-files) identical; only the commit id (timestamp) and COMMIT_EDITMSG differ.
- Debug/measure knob: COCOLO_TEST_FRESH_SETUP=1 forces every test to install for real.
- Stayed fresh: the straight tests that stop before the install (`to_fresh_choice`, `straight_set_up`) never used installed();
  test_setup_update_answers U3 "fresh project installed from an answers file" and the setup_sh/wizard_direct/version_jump/test_install
  flows keep real installs (they prove the install itself). The first test of every run also installs for real.

## Cut 1: CI-only (scripts/test-ci-only.json)
26 of the 30 setup_update/setup_straight modules are CI-only. Local smoke modules (4), kept on every local run:
- root:test_setup_update_answers: install from an answers file (U3, install path)
- root:test_setup_update_suw_2: update command (SUW-1)
- root:test_setup_update_suw_stopped_2: stopped update (SUW-4)
- root:test_setup_straight_billing_signature_b: straight set-up (S4-3)
Requirement coverage: only SUW-1, SUW-2, SUW-3, SUW-4, SUW-5, TESTSPEED2-1, TESTSPEED2-3 name tests in these modules; all are in
CI-only or smoke modules, and CI runs every CI-only module (--include-ci-only, test_ci_stages). SUW-1 and SUW-4 stay local too.
scripts/test-requirements.json regenerated twice: byte-identical and unchanged.

## Measurements (30 modules, 6 at a time, same machine, load average ~25)
before (COCOLO_TEST_FRESH_SETUP=1): 916 CPU-s (610 user + 306 sys), 220 s wall.
after (snapshot): 530 CPU-s (359 + 171), 101 s wall. All 30 modules pass in both. Local full run then skips 26 of them.
