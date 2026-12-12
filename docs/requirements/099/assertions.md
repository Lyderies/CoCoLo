# Upgrade tests

No existing assertion changed. Add the prepared collector selection check to
the historical installer fixture and a separate partial-install journey to
the real service scenarios. The latter records whether the test-only fault
actually fired. Keep the original rollback scenario and all its expectations.

Added separate preinstall authorization and owner report tests under the
approved pause after failed installation. No existing assertion changed.
Earlier running-successor assertions still apply after successful publication.
