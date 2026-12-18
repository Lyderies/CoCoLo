# 109: batch test failures (D1679, test-only)

Source: 26 tests failed identically on 0.8.107 and 0.8.108 in ten codex modules (list: reviews/040-109-batch-tests/base-failures.txt
in the control project). Scope: fix stale fixtures and machine-dependent fixtures; product code unchanged; existing assertions unchanged except the three owner-approved updates P1-P3 (D1681).

- 109-A (order-dependent installed-engine fixture): test_stale_pending_binding must pass when it is the first fixture user in
  a process. The shared installed-engine fixture (tests/helper_pins.py) is built once per process and records the package
  version current at that time; the module's setUp patches the version to 0.8.78 around that build, so the build recorded
  0.8.78 while the validator reads the real version ("installed collector identity is inconsistent", 10 tests).
- 109-B (placeholder Codex homes): launch fixtures that name a nonexistent Codex home or an unnamed container login home must
  not trip S47E-R2 (a home that cannot be lstat'ed, or an unnamed container home, is correctly refused; that refusal has its own
  tests in test_s47e_personal_refusal and test_s20_image). Covers test_a2a3_followups (marker tests), test_prompt_stdin
  (container command) and, as 109-C, test_s17c_installed_catalogue (faked account home).
- 109-C (faked account home in the read-only transcript): test_s17c_installed_catalogue launch_transcript fakes '/trusted/account'.
- 109-D (Popen replaced by the engine pins): test_host_slots subclasses subprocess.Popen while the pins have replaced it by a
  function ("function() argument 'code' must be code"); subclass the real class taken at import.
- 109-E (fixture frame model stale against routing): test_golive_results_fix1/fix2 feed an init frame for the fixed model
  claude-opus-5-5; routing (0.8.91 owner model table) now picks a different Claude model, so the dispatch correctly stops
  `init_model_mismatch`. The frame must report the routed model.
- 109-P (needed an assertion change; approved by the owner, D1681, and applied): see STATUS.md and assertions.md P1 to P3.

Group (c) check: no COCOLO_CHILD_SESSION or other child marker leaks from this machine's environment (only the Claude Code
variable CLAUDE_CODE_CHILD_SESSION exists, which CoCoLo ignores). The HostCommandError is the intended 0.8.94 product behaviour
(P2).
- 109-F (ordered-lane leak from test_golive_recovery): its setUp built the process-wide git project template
  (tests/test_bridge.project_template, cached in _PROJECT_TEMPLATE) while test_bridge.git was mocked, so the cached
  template has no .git. Every later BridgeTestCase-style test in the same process (test_host_slots 4, test_s47d_claude 7)
  copied that project and the product correctly refused it ("project repository cannot be trusted"). test_golive_recovery
  must not leave a template built under its mock; a module-level guard fails if one remains.
- 109-Q (D1768, owner decision answering Q1731, 15 Dec 2026; product change): the owner model table's Claude first choice for
  bounded research (review task.type bounded_research, including root-cause analyses; policy cell
  provider_candidates.research.bounded_research) is claude-sonnet-5-5 at effort high, replacing claude-haiku-5-5 high.
  Reason: 3 of 4 Haiku bounded-research runs returned an invalid result on 300-700 line packets. The Codex candidate
  (gpt-6-luna high), the Codex route routes.families.research.bounded_research (gpt-6-luna high, no Claude entry) and every
  other cell, including research.bounded, are unchanged. This amends the bounded_research row of astra63 AS-6 (D1361).
