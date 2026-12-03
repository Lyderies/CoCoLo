# PROMPT-STDIN-927 — owner 927 (question 926 B), batch 0.8.83

Assignment/task text must never enter either provider's argv. Codex exec receives
UTF-8 text on stdin with a final `-`; Claude retains stream-json output and receives
one stream-json user message on stdin, as in claude_runner.py. Close stdin after
delivery, bound its size, and handle partial/nonblocking writes under the existing
deadline and process cleanup fences. Preserve schemas, settings, environment,
limits and verified role instructions. Audit other provider launches and supply a
standalone, temporary-directory live probe using adapter-built argv.

Merge bar (round 1 of at most 2): no HIGH findings; MED findings on this requirement
fixed; new ideas and LOW findings recorded for follow-up. The primary runs live
providers and native process/socket checks. No commits in this sandbox.
