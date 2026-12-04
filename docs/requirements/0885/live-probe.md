# One live Codex schema probe

Model: gpt-6-astra; effort: high; one codex exec invocation with the exact fixed
adapter --output-schema and a tiny arithmetic review prompt. Existing sign-in used
as-is; no credential files copied or inspected. No raw provider output retained.

- Strict launch schema SHA-256: b30e4a35830bb3ed5e4402eb13eef30eaaa4234428d2c8315e6263858b3ce877
- Exit: 1; outcome: permission_denied; verdict: unavailable; elapsed: 0.037 s.
- No retries by the builder. This probe is separate from fake-client regression evidence.
