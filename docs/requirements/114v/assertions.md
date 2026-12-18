# 114v assertion changes

The 114v builder brief sets the batch version to 0.8.114. D1849 approves requirement-driven assertion changes.

- In `test_runtime_release`, `test_upd0888_older_install_bytecode`, and `test_s47d_claude`, the current version changes from `0.8.113` to `0.8.114`. Each release list changes from `[-21:]` ending in `0.8.113` to `[-22:]` ending in `0.8.114`. In `test_s47d_claude.VersionRecordTests`, the key for `COLLECTOR_RUNTIME_DIGEST` also changes from `0.8.113` to `0.8.114`.
- In those three modules, the current digest comparison for 0.8.113 becomes a historical pin to `2f5d52fd6eb95e5121bb0398e5f9be93fa9dc019172c00fbc0c92eba6a40da4b` from published merge `4b927880` (PR #18). Each module also checks that this historical digest differs from the current one.
- In `test_b4t_native_p69`, the stored floor and the version accepted at that floor change from `0.8.113` to `0.8.114`. The docstring, scenario annotation, and refusal comment follow the same change.
- In `test_b4t_takeover_store`, the runtime floor changes from `0.8.113` to `0.8.114` so the loop checks every recorded release below the new floor.
- In Claude's `test_previous_release_catalogue`, both expected counts change from `59` to `60`, and the comment listing accepted records adds `0.8.113`. The new record uses published merge `4b927880`, Claude package version `0.0.0`, and the published bundle digest `eb34209dacdac6d3fe00fcd8a3f4c055bb3cdf661683ea270abc527f95ff62d3`.
- The sorted `RUNTIME_FILES` manifest changes the 0.8.114 digest from `a2865f638d232de459e73fe598c5d6a1c7b256d13805e20e911616e5760b5422` to `1305cc196e639ab21056e6016488c384bb1e81b662a7239f01e6fde28856c216` in `runtime-releases.json`. The runtime release assertions still compare the recorded digest with the digest computed from the current tree.
- In `golive_spawn_inventory.json`, the reordered manifest changes the `runtime_files.py` AST hash from `f9b2d3f022dfbb97dfd249f7bee78fd2d8a2a41fd5dda1f70a64f3e38f5a8d0d` to `0a9224971bd05478b5f6298e6f165621732953646128c6edd6fb658a3e244e8e`.
