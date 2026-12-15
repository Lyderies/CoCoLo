# Container package inventory

Combining the container branch with the published client updates changed 30 module fingerprints. The inventory has the same launch sites and categories as the disabled feature branch. The release review must check the combined source.

| Module or site | Previous SHA-256 | Integrated SHA-256 |
|---|---|---|
| `cli.py` | `1d43cd898692b0d60f14fc1cdb28a3d41787f4704774c38591df3730f3ab006d` | `b7016b46fca81f8e3fb462988056dc09a80c9296dcfa0de944daabb161073871` |
| `cli.py:main:os.execv:0` | `1d43cd898692b0d60f14fc1cdb28a3d41787f4704774c38591df3730f3ab006d` | `b7016b46fca81f8e3fb462988056dc09a80c9296dcfa0de944daabb161073871` |
| `codex_agents/adapters/claude.py` | `08abbaece0db7393f80a9214cd4928c373613544fdb582fcc1ddb9f0b0df6512` | `db19b01f2e3268af49f74e6ce356836e41bd5f004d2e799fec26b33e47aa2a62` |
| `codex_agents/adapters/claude.py:GatedLaunch.spawn:subprocess.Popen:0` | `08abbaece0db7393f80a9214cd4928c373613544fdb582fcc1ddb9f0b0df6512` | `db19b01f2e3268af49f74e6ce356836e41bd5f004d2e799fec26b33e47aa2a62` |
| `codex_agents/adapters/claude_runner.py` | `6ac2716f949f090c2f7659abd16c64881b9d817ba499870132017fa0b8b89482` | `3544597532d5a2b80592dfaa220e9cebc304de067f9f3158170f6367a6585c5d` |
| `codex_agents/admission_metadata.py` | `11598809bf3f0457bec9a454dcc0cb2a3cb8c4c161386b086c27b4681d13b61f` | `4a10c3432b1ee8a8e46ed40db03d2e9ae9a99e6bc5f17c30493721fdab5d1e10` |
| `codex_agents/billing_probe_contracts.py` | `589430c35023353828dab2f4171376cb61b08eef9ab9327f8273960daca69779` | `384179b24d6726400e7b4f95a52af87897d4b18b6b83b475bb1543814544d821` |
| `codex_agents/bridge.py` | `64bcace2145d8df66c6dd21ea5624c489fedbb904698539fdf76fc73e06c5e56` | `3269b8bfe55687623e68d9412ae914b614631073cdf756343fa3727a6cc9ed9c` |
| `codex_agents/bridge.py:_WatchdogOwner.start:subprocess.Popen:0` | `64bcace2145d8df66c6dd21ea5624c489fedbb904698539fdf76fc73e06c5e56` | `3269b8bfe55687623e68d9412ae914b614631073cdf756343fa3727a6cc9ed9c` |
| `codex_agents/child_launch.py` | `98081a49266b7c783330ab0d9b38d082abf99a32e5197be6f89a785bed781121` | `f8337607d9051284ac727d192ca577a8f928db098c40b58896955a5e16a63fbe` |
| `codex_agents/client_check.py` | `55bc1bc66257cd46f05235dcb72f5a60930c8fa316cd61829a2b88269cdba83c` | `21abc534d0a277037934d539fd12a5e9ffbc27ebf14c9511e7c5196eb191faf2` |
| `codex_agents/codex_worker.py` | `5189493f294b3c65886e37b5f1dd5358d83b5f34e0454feab24feffb651fd344` | `2ce8ce26e2acce461328e149a99cc85fbc669c524f5bf31abfbe97d20e087b8e` |
| `codex_agents/contracts.py` | `7f42e4c39ad3b5bb768a5c1510bf277cb37d7bc64967a93712a90dcf4d71d2db` | `ea41c240c944bc6a7995275d2b728c74b31f3b9c2455a8515e4bd0c29dd93113` |
| `codex_agents/dispatch_api.py` | `616df0012b0f371cb2b0a9b4fcdb965a1323b0a35dcbdf06655f5b5c9bcd3017` | `82b4006f920876b24cabef9b6a945d12d374b3d667a4abcb628a534a4fa8a27e` |
| `codex_agents/hook_config.py` | `4d7aa76f7519d6869e6f797695469884d1de6549ed3c2c66b3b432e1375524a5` | `1302f6ea1bb383382236504de3eb2a063d8188952212e3b50de4969f48c74d22` |
| `codex_agents/learning_engine.py` | `c3175da9628f72f2b127aa297b715809925d3ea0e1281622f9c6236b9a1216b1` | `0e825a22cdda89e9b162ce2ee9d5f075c0bf9c7f9b63c122e6313b4619f4a010` |
| `codex_agents/learning_engine.py:OwnerGrantAuthority._verify_payload:subprocess.run:0` | `c3175da9628f72f2b127aa297b715809925d3ea0e1281622f9c6236b9a1216b1` | `0e825a22cdda89e9b162ce2ee9d5f075c0bf9c7f9b63c122e6313b4619f4a010` |
| `codex_agents/learning_engine.py:operational_sandbox_preflight:subprocess.run:0` | `c3175da9628f72f2b127aa297b715809925d3ea0e1281622f9c6236b9a1216b1` | `0e825a22cdda89e9b162ce2ee9d5f075c0bf9c7f9b63c122e6313b4619f4a010` |
| `codex_agents/learning_engine.py:run_operational_check_suite:subprocess.Popen:0` | `c3175da9628f72f2b127aa297b715809925d3ea0e1281622f9c6236b9a1216b1` | `0e825a22cdda89e9b162ce2ee9d5f075c0bf9c7f9b63c122e6313b4619f4a010` |
| `codex_agents/learning_store.py` | `8fc82ac7737d470c1d9f3b50d3a5e6b8f9417dfbddf69e76e305208c35005571` | `60a546e385d45a1ce654a6f376679e7948abc4ab6dedbf83c077955a511070f0` |
| `codex_agents/model_catalogue.py` | `bb660ea7c343e03407813696484aab5e399bea3333503ad81527b80f956b56d0` | `affe567ccb8e4deff9a059dd382eaa51292829e137b4973ca9f666ba4a4a7b24` |
| `codex_agents/orch_goal.py` | `19a7b4cf8e489ef040b40c479e00e8b78584ffa4c6d48c48229d329272fe663a` | `f316fa43d57405df95b08c131ae8313167169a4349934358fa48bc0387b65767` |
| `codex_agents/orch_goal_engine.py` | `db4cf0ebf988e2410da7940c41c97a3426c172ae53cac31901ed4803baf5c7e3` | `70f5e350b32979c4aeb95a65bbe7a84d12079939b5f9d70adbb4b953136f43ac` |
| `codex_agents/refusal_steps.py` | `5f26c6ba6e687d6a2fd93abb56ef05286b0af6a3e86397be8ae973c4e79015b6` | `a93bf994b780d9f1a0e2f7197b8fc2e10a0a5048bdb9866c67ccf23dc502fd8f` |
| `codex_agents/review_runner.py` | `2adb39b8727aa68264c3df7e0657121d60db1ce0ed4522f6af37d776e63257bb` | `6328bff91d2210ffedbb4a5d64cd1ea8cb331ae2cbe7fd45f79a586d58c01ce4` |
| `codex_agents/routing.py` | `0d21c81f24e7295a71316feb147729eead76cf5b2705a0e870e33e21ab85eb00` | `0c55a5f311ba6ce534a14763453f10eaad8c39f4f5a0a852c0b2968392afa0e6` |
| `codex_agents/runner.py` | `68ed4c6e09244b3dab4905d7e0df76e6881141f2900d5d5802cd4a311829da71` | `ec4b823a9888c4c6fb9c23d9deb72045539cd46f560b0d5c0fea0b7feca165be` |
| `codex_agents/runner_policy.py` | `838c7d0d75791bc5f448b20a1c4fa726cfa807f6a34b2400bbac46002ce8c90e` | `3d6df8f1fa86d2a5e717b17bae3beaafe47960071adf512f8d5350fe39790ae8` |
| `codex_agents/user_settings.py` | `72c95a1d4acd07d703ddbe59e4c137797e0d7387877b8505ec1ba8370997bafd` | `0bd448131b1d586a0649d902a68147a5880f1454033b82881e0f3b7229b68fbf` |
| `codex_agents/validation.py` | `8191fe249fcd024bc03db5733733b022c08e05e475318385e11d84e58d8e3190` | `096fe451767946861eed7fe3f835501faa3b7d3d558374b54e05ab834d3a31c2` |
