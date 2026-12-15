# S26 go-live unit U17b (builder brief)
Build ONLY unit U17b of docs/requirements/s26/GO-LIVE-REQUIREMENTS.md ("Build order" table; its requirement rows), on top of the merged go-live branch (U2-U6c, U9 and the others; U9 is the sealed
runner-write launch, structural native refusal; ; your branch feat/s26-golive-u17b starts at feat/s26-golive HEAD). Read GO-LIVE-REQUIREMENTS.md, GO-LIVE-BLOCKERS.md and
D-U0.md (the decided design; its "transport" and "deadline" sections; verifier text wins). Everything stays SWITCHED OFF: no container or
runner enabled, no live call, no image, no sign-in. Red first. No existing assertion weakened (list any change in
docs/requirements/s26/assertions-u17b.md). Register tests/requirement IDs (new tests/requirements/s26-golive-u17b.json); metadata_errors [].
Do not bump the version. COCOLO_SKIP_REAL_PODMAN=1. Keep docs/requirements/s26/STATUS-u17b.md current; report <10 lines (every requirement
ID -> evidence). Every test run includes tests.test_golive_activation and tests.test_lifetime_cap_guard (register any new limit in
packages/codex-agents/tests/lifetime_caps.json with a past-the-limit test).
Unit U17b = GL-CON-1 (S20 LOW-B mount isolation): from inside the container the child cannot read state and secret descendants, the
siblings of the mount root control.parent (raw answers, other runs, signed claim data), or the runner store. U6c (accepted, merged)
built the share and mount plan and its refusals; U17b proves and closes the remaining LOW-B paths against the EFFECTIVE mounts (the
create arguments podman would receive), not only the plan: every bind source is exactly a planned source, nothing above control.parent
or under state/store is bound, read-only where planned. Test named in the row:
test_golive_mounts.test_mount_plan_refuses_store_state_and_scratch_siblings (plus discriminating cases for each protected class through
the effective create arguments). `probe: state-scratch-store-reads-refused` is U19/U21 (say so in STATUS). Unit tests only; no podman.
