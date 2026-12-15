# Recovery checks

Stage A verification inventory: 34 named modules. The module list is in [the verification inventory](README-u18.md).

No native batch was run by the fix-round-2 builder. Each mutation also encountered the activation prerequisite failure.

- mutation-custody: second failure = `tests.test_golive_activation.OrchSubcommandTests.test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing`
- mutation-identity: second failure = `tests.test_golive_activation.OrchSubcommandTests.test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing`
- mutation-replay: second failure = `tests.test_golive_activation.OrchSubcommandTests.test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing`
