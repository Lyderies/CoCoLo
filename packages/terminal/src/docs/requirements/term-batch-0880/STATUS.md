# Terminal batch 0.8.80 (term/batch-0880, head 24b90ca at start)

Merged: term/one-head, one/u4 5fd9e06, feat/changes-screen 0a4af6d.

## Results (go vet clean; go test ./... and go test -race ./...: one failure each, same test)
FAIL TestE2EAnEngineKilledMidRunGivesTheHonestTextAndRestoresTheScreen (e2e_test.go, one/u4).
Cause: a real conflict between the two merged branches, not a flake. changes-screen F4 (flow.go gateKey/startRun,
install.go updateRefusal, test TestFlowUpdateOfferFailsClosedWithoutTheControlProjectIdentity) refuses update.run
until the core's own install read names the control project. one/u4's e2e stand-in engine answers session.open
"older" and expects Enter to send update.run. At the gate no core is connected, so m.install is nil and update
is always refused; the engine's session.open "older" reply (scripts/setup_wizard/session.py) carries no
control-project field. Needs a primary decision: the engine adds an optional control_project to the older/check
reply and the gate uses it, or the e2e test changes. No assertion was edited here.

## Release rules S33d / SW-12 (terminal digest / catalogue)
packages/terminal/catalogue.json lives in the package repo (status "pending owner repository pin and reviewed
release build", sha256 null x4, source_repository UNCONFIGURED). Digests are filled only from the reviewed
release build at the final terminal commit, with the owner's repository pin; nothing is fabricated here.
Step left: build the four targets at the final reviewed terminal commit, publish binaries and catalogue together.
