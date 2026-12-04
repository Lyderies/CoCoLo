# F4-ONE STATUS (decision 825; terminal half; branch term/batch-0880 from 14bee79)

Defect: CH-U3's F4 rule (updateRefusal) needed the core's install read to name the control project; at the 'older' gate no core
is connected, so the gate Update was always refused (TestE2EAnEngineKilledMidRunGivesTheHonestTextAndRestoresTheScreen failed).

Fix: the engine's session.open reply carries `control_project` (a JSON boolean, the engine's authoritative answer; engine repo
since one/int 60412ea4). flow.dial keeps it on the update gate (sessionGate.Control, only a JSON true/false counts; nil otherwise)
with the project it was given for (sessionGate.Project). Model.controlAnswer is F4's one decision: the core install read when it
exists (untrusted while coreErr is set -> unknown), else the engine's answer for this same project; neither, or the two
disagreeing -> unknown -> refused. updateRefusal and isControlProject both use it. The engine enforces F4 again on update.run.

Tests (red -> green), f4one_test.go: TestF4OneGateUpdateRunsWhenTheEngineSaysThisIsNotTheControlProject,
TestF4OneGateNeverUpdatesWhatTheEngineNamesAsTheControlProject, TestF4OneGateRefusesWhenTheEngineAnswerIsMissingOrNotABoolean,
TestF4OneGateRefusesWhenTheCoreAndTheEngineDisagree, TestF4OneTheEngineAnswerBelongsToTheProjectItWasGivenFor.
TestFlowUpdateOfferFailsClosedWithoutTheControlProjectIdentity unchanged and green (its stand-in sends no answer).

## Review round 1 fix (decision 834; last fix round, confirm next)
- HIGH (with the engine): a real engine now answers control_project null (no trusted record, decision 607); Go already read
  null as unknown. The refusal text is updateUnknownText: S33e's sentence plus the plain way, `./setup.sh --update` with this
  project's path from the CoCoLo folder (the control project only through a reviewed install). Test (red -> green):
  TestF4OneRealEngineNullAnswerRefusesWithThePlainSetupUpdateReason. e2e stand-in's false re-described (assertions.md).
- LOW symlinks (also 607's LOW-5): controlAnswer compares paths through resolvedPath (filepath.EvalSymlinks, the engine's
  non-strict Path.resolve(): a missing tail is kept; any other error -> unknown, fail closed). Tests:
  TestF4OneASymlinkedControlProjectIsStillTheControlProject (red -> green), TestF4OneAnUnresolvableProjectPathIsUnknown.
  TERM-17 (rendering reads no files, TestRound2APIOnlyRendering): the install screen's text line uses updateRefusalShown
  (lexical paths); every decision (gateKey, launchWizard, startRun) uses updateRefusal (resolved).
- Results: go vet clean; go test ./... and go test -race ./... pass; gated real-engine tests
  (COCOLO_ENGINE_FOLDER=cocolo-batch0880, throwaway project under /tmp/claude-501/f4one2) pass, throwaway removed.
