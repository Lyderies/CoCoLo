# 111v assertion changes (version bump 0.8.110 -> 0.8.111; reason for every entry: version pin, D1771 pin entries for reviewed code)

- test_runtime_release: version "0.8.110" -> "0.8.111"; last-N release list [-18:] (ends 0.8.110) -> [-19:] (ends 0.8.111). Version pin.
- test_s47d_claude: version '0.8.110' -> '0.8.111'; releases['0.8.110'] equals the current digest -> releases['0.8.111']; last-N list [-18:] -> [-19:] with 0.8.111 added. Version pin.
- test_upd0888_older_install_bytecode: version '0.8.110' -> '0.8.111'; last-N list [-18:] -> [-19:] with 0.8.111 added. Version pin.
- Added (pin entries, no existing assertion weakened) in the three modules above: releases['0.8.110'] is kept as 7a07ebe2...afe7 and differs from the current digest.
- test_b4t_takeover_store: floor '0.8.110' -> '0.8.111'. Version pin.
- test_b4t_native_p69: floor literals '0.8.110' -> '0.8.111' (two assertions, why_not_scenario text, docstring and comment). Version pin.
- packages/claude-agents test_previous_release_catalogue: released_bundles count 56 -> 57 (two assertions) and the listed releases gain 0.8.110, because previous-releases.json gains the 0.8.110 record (same pinned Claude bundle eb34209d, source af4adf03 = merge of PR #15). Version pin.
- Data: runtime-releases.json gains 0.8.111 = ab903979...ccd2db (computed from this tree after all other edits).
