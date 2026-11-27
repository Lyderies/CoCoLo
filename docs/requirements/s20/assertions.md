# S20 assertion changes

Only one existing assertion changed:

- `tests.test_container_runtime.LaunchIdentityTests.test_hardened_profile_arguments`: image in expected final argv `python:3.12-slim` -> `python@sha256:` followed by 64 `a` characters. Reason: the accepted fake image fixture must satisfy S20-1. The command and argv-position assertions are unchanged; no assertion is removed or weakened.

Fixture input changes (no assertion changes): fake launch configurations use the same pinned reference; fake seccomp files copy the bundled profile instead of `{}`; the missing-image case uses an absent pinned reference instead of `example.org/nosuch:1`, retaining `image_missing`, no-pull and cleanup assertions. FakePodman models tmpfs read-back from its actual create options. New tests are additive.
