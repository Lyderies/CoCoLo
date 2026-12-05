# UPD-0888 changed assertions (old -> new, why)

No assertion was weakened or removed. Only the release-process pins every version bump moves (mirrors A13 of
docs/requirements/batch0887/assertions.md, the 0.8.87 bump):

## U1 (UPD-0888-4, 0.8.88 bump): packages/claude-agents/tests/test_previous_release_catalogue.py
- old: `assertEqual(47, len(released_bundles(self.source)))` (twice; comment ends "0.8.86 (last forty-six: same bundle)").
- new: `48` (twice; comment ends "0.8.86, 0.8.87 (last forty-seven: same bundle)").
- why: previous-releases.json gains the published 0.8.87 Claude bundle (source 10e556ca, compiled from that commit's
  own source: bundle_sha256 eb34209d..., the same files as the 0.8.86 record, so PINNED_RELEASE_DIGESTS is unchanged).

## U2 (UPD-0888-4): packages/codex-agents/tests/test_b4t_native_p69.py
- old: floor `'0.8.87'` (assertEqual on runtime_floor and `check_floor(db, '0.8.87', ...)`).
- new: `'0.8.88'`. 0.8.69 is still refused. Why: IP-G (decision 370): the floor this build writes is its own PACKAGE_VERSION.

## U3 (UPD-0888-4): packages/codex-agents/tests/test_b4t_takeover_store.py FloorTests
- old: `[(1, '0.8.87')]`; refused older versions 0.8.68..0.8.86; name `..._0884_0885_and_0886`.
- new: `[(1, '0.8.88')]`; refused older versions 0.8.68..0.8.87 (gains '0.8.87', stronger); name `..._0884_0885_0886_and_0887`
  (scripts/test-requirements.json check names renamed with it). Why: IP-G, as U2.

## Fix round 1 (FIX-R1.md, security review M1/M2)
No existing assertion changed or removed. The module test_upd0888_older_install_bytecode gains 8 tests (UPD-0888-5/-6);
all 14 earlier tests are unchanged and still pass. Only the module's test-timings.json entry moves (38.5 -> 67.5 s,
measured).

## UPD-0888-7 (FIX-STOP.md)
No existing assertion changed or removed. New module test_upd0888_handover_stop (2 tests). Only release-record data
moved: runtime-releases.json "0.8.88" digest 5f8d9349... -> 2c63c2ed... (a runtime file changed; 0.8.88 unpublished).
