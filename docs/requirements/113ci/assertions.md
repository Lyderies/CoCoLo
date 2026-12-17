# 113ci-1 assertion record (D1849)

The existing equality assertion `self.assertEqual(stored.spec(), container_launch.machine_for(self.state, system="darwin"))` is preserved verbatim inside the inspection patch. The test now also asserts that the resolver inspects the stored spec exactly once.

## Round 2 (D1849; G4F6-OWNER)

Changed assertions old -> new: **none**. All 173 health, 138 goal and 8 socket
assert/fail calls are AST-identical to dd11015d1, including the seven previously
failing assertions. Only their fixtures change: legacy/outside-run construction
-> registered disposable owner stores and actual Runner.run authority.

The health fixture executes its existing assertions from run's load-state callback,
after real registration resolution, flock acquisition and run-thread publication.
It unwinds through real shutdown before the automatic first session. Fake adapter
metering and liveness have concrete values so shutdown can serialize state.
The goal fixture removes its owner-store lookup mock. The socket core and runner
share the registered store; all core-death, continuation and status assertions remain.

## Round 3 (D1849, CI113-3)

The two source methods were in `test_golive_results.ContainedResultsTests`.
Each destination module has `test_claude_result` and `test_codex_result`.

| Old method | New module | Partition in each provider method | Subtests across both methods | Two-frame split cases across both methods |
| --- | --- | --- | ---: | ---: |
| `test_wrapped_base64_every_offset_and_wrap_position_on_both_result_paths` | `test_golive_results_wrapped_standard` | Standard base64, offsets 0–3, LF and CRLF | 16 | 38,692 |
| `test_wrapped_base64_every_offset_and_wrap_position_on_both_result_paths` | `test_golive_results_wrapped_urlsafe` | URL-safe base64, offsets 0–3, LF and CRLF | 16 | 38,692 |
| `test_fix1_exact_wrapped_surfaces_at_every_split` | `test_golive_results_exact_offsets_03` | Offsets 0 and 3, all eight credentials, both alphabets and all four newline forms | 32 | 158,788 |
| `test_fix1_exact_wrapped_surfaces_at_every_split` | `test_golive_results_exact_offsets_12` | Offsets 1 and 2, all eight credentials, both alphabets and all four newline forms | 32 | 162,120 |

All 16 assertion call sites, both `subTest` labels and the shared attachment
outcome assertion are preserved. Before and after, the matrices cover 96
subtests and 398,292 two-frame splits. Both matrices pass a 60-second deadline.
The four modules also give CI separate module totals when it combines shards.
