# Cd: accepted lane C activation blockers (D1884)

Authority: user brief and docs/requirements/g4c/STATUS.md, Accepted dark (D1884).
Runner and containers stay OFF. Fakes only. No changes to codex_preparation.py or
contained_custody.py. This unit strengthens existing G4C-1/G4C-2 requirements.

- H-G4C-1 / G4C-1: launcher registration atomically rejects overlapping private
  or export trees, including ancestors and filesystem aliases. Admission, registry
  lookup, cleanup and stop_preparation row selection use the same canonical path
  and device/inode identity, including Darwin case aliases. No matching custody
  proof may report cleanup success while a matching child remains live.
- H-G4C-2 / G4C-2: retain complete per-generation stop metadata independently of
  stop arrival; merge it into every stop descriptor. Successful create establishes
  a generation; pre-create recording/argument errors do not. Track uncertain create
  attempts separately; retire runner receipts/writers on every proven pre-create
  exception and retain them after uncertain create.
- H-G4C-3 / G4C-1/G4C-2: check admission under the run creation lock. Serialize
  launch/stop only for the same run, with bounded acquisition waits. Lock order is
  preparation row -> run creation -> stop record; registry/map locks protect only
  short map accesses. Notify listeners outside all creation and stop-record locks.
- H-G4C-4 / G4C-1: restore exact machine-set equality, post-start journal machine,
  preparation_not_authorized and negative journal machine/intent assertions.
  Preserve separate unregistered shared-workspace ordinary-launch compatibility
  and actual-runtime classification with an unregistered source.

Merge bar: red-before-code witnesses through production launch/project runtime
entries, required named wrapper suites and catalogue validation, inventory pins
recorded old -> new. Native Darwin/process acceptance, mounted-object identity,
production G2 and orphan/restart hand-offs remain with the primary; no activation.
