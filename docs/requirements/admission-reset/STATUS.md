# admission-reset (S42 follow-up, decision 894)
Perf fix, no behaviour change: `reset_early` in admission_metadata.py scanned every own record per (record, window), quadratic
at 4,200+ seeded headroom records. Now `_reset_early_check` indexes qualifying candidate windows once per classification.
Done: code, tests/test_admission_reset_index.py (reference copy of the old scan, Hypothesis equivalence 300+200 examples, edge cases, linear-growth counter test), registered, catalogue regenerated.
Left: primary runs --affected and the full pre-install run.
