# Existing assertions

Proposed and applied strengthening for S1-1, without dropping any original argv
element or changing equality to a subset comparison:

* `test_codex_gate_transport.CodexGateTests.test_owned_launch_untrusted_no_network_and_bounded_kill`:
  old exact argv = `['/trusted/codex', 'app-server', '--listen', 'stdio://']`;
  new exact argv = the same executable, subcommand and stdio options, plus explicit
  disables for all 13 bridge features and the native-collaboration/web-search
  configuration overrides, written literally in the expected list. The unchanged
  old equality went red after the product fix (91-test run). The added arguments
  are the required security behavior; no prior expectation is relaxed.

All other pre-existing assertions remain unchanged. No version/digest pin is
updated. Any further incompatible assertion will be proposed here before editing.
