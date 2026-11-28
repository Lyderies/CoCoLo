# S36b round 2 accepted corrections

Authority: owner round-2 brief; full review 040-s36b-build/RESULT-review.md;
DESIGN-0.4.0-goal-loop.md §§2, 3.6, 5, 6, GL-19 and GL-26.

- S36B-MED1: 14-day failure counts have at most 100 timestamp bins per class,
  including under a moving clock; 1500 writes retain their count within the window.
- S36B-MED2: every count/byte-cap write refusal pauses the previous goal with a
  readable reason and preserves its existing records, including transaction,
  add_block, add_evidence and answer paths.
- S36B-LOW1: DONE requires at least one known check and evidence; unknown checks
  and draft/paused step transitions are plain refusals. Engine rechecks remain S36d.
- S36B-LOW2: malformed status, missing table, >40 steps and active-goal imports
  refuse atomically; escaped pipes survive a parse/export without double escaping.
- S36B-LOW3: a file-import helper reads at most 128 KiB plus one byte and refuses
  symlinks/nonregular files before parsing, alongside the text import API.
- S36B-LOW4: S36d owns resolution and implementation of ended-goal evidence expiry:
  §2 says last five goals remain full, but evidence expires with the summary at
  90 days. Preserve the existing assertions pending that explicit policy decision.
- S36B-LOW5: separate GL-19.G1 and GL-26.G1 record proofs from the full GL-19/26
  requirements, which remain unchecked while S36d engine tests are pending.

No existing assertion may be changed. Add tests and record their red results
before implementation. Leave all work uncommitted.
