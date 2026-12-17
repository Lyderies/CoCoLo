# G4 F6d — close accepted-dark activation blockers

Authority: D1879 and the builder brief, accepted F6 at 7a4fe7a3e;
docs/requirements/g4f6/STATUS.md, Accepted dark; independent decision and
confirmation vresults 040-g4-f6-decision-run-20261218-024924 and
040-g4-f6-confirm2-run-20261218-021051 (control checkout).

- H-G4F6-1: verify current runner.lock authority after launch bookkeeping and
  before launch, and before every later send including queued transport writes.
  Replacement or unlock refuses dispatch and causes a controlled stop.
- H-G4F6-2: stopping() sees shutdown intent. Real failed_start does not retry
  after shutdown. Persistent cleanup happens before authority release, once;
  stale run unwinding cannot write state or other owner records after release.
- H-G4F6-3: owner-check OSError in fresh Codex construction (including retries
  and later starts) causes a controlled stop before further owner-store writes.
- H-G4F6-4: shutdown intent during _prepare_runner_writer prevents reservation.
- G4F6-OWNER / D1048: retain registered-store refusal before provider factory;
  exercise a clean early refusal through production Runner.run.

Proof: deterministic tests through production run/start/dispatch with disposable
owner stores, real OS locks and fake container engine. Mutate lock at each named
boundary; keep failed_start real in shutdown coverage. Run the F6 17 modules,
mandatory lifetime/activation, metadata gates and lint. Record any native sandbox
limits honestly. Runner remains OFF. No install, service change or commit.

The check is a current observation, not atomic enforcement of advisory locks
against external changes between an individual check and its following effect.

Completion correction (2026-12-18): H-G4F6-2 also requires custody tracker
publication to finish while the runner holds its construction/loop mutex.
Publication must not invert that mutex with runner_proc's journal lock. Fence
custody writes against retirement without holding a lock needed by the tracker
while waiting for journal publication. Existing A4R/S32 assertions stay intact.
