# F4-ONE assertions changed (terminal repo)

Round 0 (56bcdaf): no assertion changed or removed. Stand-in changes (protocol fakes, not assertions):
- flow_test.go TestFlowHelperProcess: an optional cfg["control"] (raw JSON) adds `control_project` to the session.open reply;
  absent by default, so every existing rig test sees the same reply as before.

Review round 1 (decisions 607, 834). No existing assertion changed or removed. Changes:
- e2e_test.go standInEngine: `"control_project":false` kept, but its description is CORRECTED. Round 0 said it is "what the
  real engine sends for an older install in a normal package (no reviewed adapter -> False)"; that was the HIGH. It now stands
  for an engine WITH a known control-project record naming another folder. A real engine today has no record and answers null
  (decision 607), which the gate refuses: TestF4OneRealEngineNullAnswerRefusesWithThePlainSetupUpdateReason.
- e2e_boundary_test.go proseAllowed: one entry ADDED, the owner-facing sentence updateUnknownText (it names ./setup.sh --update
  as text to type; nothing runs it). No existing entry or check changed.
- install.go updateRefusal's unknown text: S33e's sentence "The control project identity could not be checked. Wait for the
  core to supply it before updating." -> updateUnknownText (S33e's opening, then: Update is closed here and nothing was
  changed; if this is not the control project, update it with ./setup.sh --update and this project's path; the control
  project only through a reviewed install). No test asserted the old wording (grep).
Added tests: TestF4OneRealEngineNullAnswerRefusesWithThePlainSetupUpdateReason, TestF4OneASymlinkedControlProjectIsStillTheControlProject,
TestF4OneAnUnresolvableProjectPathIsUnknown (f4one_test.go).
