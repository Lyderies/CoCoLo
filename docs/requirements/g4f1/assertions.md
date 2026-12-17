# F1 round 1 assertion mapping (GL-ID-5 / BLK-9)

Requirement: a sent-then-denied, undispatched claim releases its login admission;
no denial proof means the admission stays held.

- Direct denial: unchanged `closing`, `denied`, admission-absent and writer-free
  assertions; extracted the production denial transition into `deny_claim`.
- Fencing: old hand-assigned `state = 'fencing'` -> `_advance` of an invalid
  claim reply enters fencing. Existing settling/admission-absent/writer-free
  assertions retained in a separate test; denial and pre-fence retention checks added.
- Failed closure: old hand-assigned `state = 'closing', denied = True` followed
  by `_fail` -> production claiming -> closing -> settling -> failed via
  `_advance`, with the persistence lane reporting failed settlement. Existing
  admission-absent/writer-free assertions retained; failed/denied and initial
  reservation-held assertions added. Initial release alone is temporarily mocked
  to model a residual reservation and isolate the independent failure cleanup.
- Undecided retention: old direct `_fail(run, 'run_failed')` -> `_advance` of an
  invalid claim reply enters `_fail` and fencing; a second `_advance` sees an
  unanswered fence. Existing admission-present/writer-busy assertions retained
  after both steps; fencing/not-denied assertions added.

No requirement or assertion was weakened or removed without replacement. No
product change, new module, or requirement ID. Three additional methods in the
existing registered module are tagged GL-ID-5 and added to the catalogue.
