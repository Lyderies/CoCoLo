# 110v assertion changes (version bump 0.8.109 -> 0.8.110; reason for every entry: version pin, D1771 pin entries for reviewed code)

- test_runtime_release: version "0.8.109" -> "0.8.110"; last-N release list [-17:] (ends 0.8.109) -> [-18:] (ends 0.8.110). Version pin.
- test_s47d_claude: version '0.8.109' -> '0.8.110'; releases['0.8.109'] equals the current digest -> releases['0.8.110']; last-N list [-17:] -> [-18:] with 0.8.110 added. Version pin.
- test_upd0888_older_install_bytecode: version '0.8.109' -> '0.8.110'; last-N list [-17:] -> [-18:] with 0.8.110 added. Version pin.
- Added (pin entries, no existing assertion weakened) in the three modules above: releases['0.8.109'] is kept as 2f282d17...617d92 and differs from the current digest.
- test_b4t_takeover_store: floor '0.8.109' -> '0.8.110'. Version pin.
- test_b4t_native_p69: floor literals '0.8.109' -> '0.8.110' (two assertions, why_not_scenario text, docstring and comment). Version pin.
- packages/claude-agents test_previous_release_catalogue: released_bundles count 55 -> 56 (two assertions) and the listed releases gain 0.8.109, because previous-releases.json gains the 0.8.109 record (same pinned Claude bundle eb34209d, source a21f4a02). Version pin.
