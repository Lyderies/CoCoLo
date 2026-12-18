# S45e product step 1: goal evidence names the review outcome (RT-16; decision 1359)

The goal loop (S36f) already carries later evidence (review, merge, owner_decision) into the ledger as untrusted goal_evidence
records, and the ledger links each copy to the record named as its source (S36F-LINEAGE). For a review unit, the engine
named its own unit id as the source. That is never a ledger record, so goal review evidence was never joined to the CoCoLo
outcome of the review that produced it, and the S39 engine could not use it.

- S45E-LINK-1 (built here): a review result carrying `outcome_record_id` makes that id the evidence source.
- S45E-LINK-2 (planned, S36h): the live goal launcher returns that id. Today the engine is wired only in tests.

Not in scope: acceptance authority. goal_evidence stays untrusted lifecycle data. Learning acceptance still needs CoCoLo's
own QA or an owner-signed attestation (the candidate-eligibility rule), so an orchestrator model cannot steer its own learning.
Finding ids (result schema change, needs a live provider probe) stay a later step.
