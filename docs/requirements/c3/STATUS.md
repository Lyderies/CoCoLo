# C3 claim-fence fix in batch 0.8.84 (decisions 992, 1001)
Taken from fix/c3-container-fence 9493d312 (product + test only; S26 itself stays on feat/s26, switched off): every claim fence is checked
against the recorded launch observation (learning_store._settle_unlaunched), including the process route's explicit identity. Normal-run
outcome unchanged (identity = the observation digest); a replaced/corrupted observation is refused (claim_denial_invalid) with bounded
retries. Evidence and review: feat/s26 line docs/requirements/s26/STATUS.md (C3 sections); 618-test native run D1000; Opus review D1001.
