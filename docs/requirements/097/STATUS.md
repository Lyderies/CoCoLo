# Disabled runner acceptance correction

The 0.8.96 integration tests failed on three methods. Require a bounded busy reply through the real caller and no rewrite after a refusal path lookup fails. Additionally distinguish a missing root while obtaining the marker path from a checked path where the marker itself is absent. Hold both counters, do not save fresh state or persist a new marker and release the lock. Preserve all earlier runtime records. See assertions.md. No activation.

The additional 36-method selection had five expected version failures and two lookup exceptions. The second exception test creates a prior marker and unfinished launch record. Require both to remain byte-identical. Lint and repeated catalogue generation passed.
