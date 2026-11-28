# Existing assertions changed

None. AST comparison against 4de7c129 preserves every existing class method in
the five authorized modules (82 existing tests). Round 2 only adds tests;
lifetime cap-site metadata is updated without changing guard assertions.

## 0.8.76 round 3 port (S23-8b, decision 510)
Changed existing assertion, `test_envelope_binds_child_workspace_verifier_and_policy` (S23-8a), packages/codex-agents/tests/test_patch_out.py:
- old: `hashlib.sha256(m._json(['checks', 'other']))` == `verifier_inputs_digest`
- new: `hashlib.sha256(m._json([['checks'], ['other']]))` == `verifier_inputs_digest`
- reason: canonical form change. Each path is hashed as a JSON array of its components, not a '/'-joined string, so a component
  containing U+FF0F no longer collides with a real separator. Same normalisation, sort and de-duplication.
Added: `test_verifier_inputs_digest_distinguishes_fullwidth_slash` (S23-8b), shown red before the product change.
