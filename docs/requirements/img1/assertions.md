# IMG-1 changed assertions (old -> new)
Reason: the child image recipe now records the approved image (D1831, D1835); the null placeholder is no longer true.
- test_s20_image test_recipe_floor_and_profile_digest: status "owner-build-required" -> "approved-image-activation-blocked"; output_image None -> approved digest.
- test_s20_security test_installed_recipe_matches_review_source_and_null_stays_closed: bundled output_image None -> approved digest (a null recipe output still refuses, kept).
- test_golive_s20d test_engine_names_are_reviewed_in_the_recipe...: bundled output_image None -> approved digest.
- test_linux_limits_check test_S29a_8_isolated_recipe_uses_product_review...: production recipe output_image None -> approved digest (production file still unchanged by the probe).
# STATUS
Recipe, README and tests done; version not bumped (batch does it); containers disabled.

## Fix round 1 (review 040-img1-review)
- test_s20_image test_a_different_reference_still_refuses_before_create (new test in the prior commit, strengthened): loaded the fake default recipe -> now loads the approved recipe, adds a positive control (exact approved reference passes), and asserts the reference-comparison refusal text for wrong digest, tag only and same-digest-other-repository; still no create.
- New: test_approved_recipe_and_reference_still_stop_at_activation_before_proxy_or_create (launcher_for with real ACTIVATION_BLOCKERS refuses before machine, runtime, proxy network or any engine call).
- README later-gate line: exact repository@sha256 reference only after owner sign-in tests and confirmed to resolve to manifest f0d03058... / image id 23d5afad...
