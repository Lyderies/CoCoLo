# Assertions

No existing assertion changed. Check invalid answers on an empty account and
use the original fresh installation judge in full for valid answers. Reuse
the regular disposable terminal, fake clients and local services.

FreshInstallFailureTests now explicitly checks that the assertion home is
empty after Git fixture construction in another disposable home. All eight
existing test bodies are unchanged, including user edits and incomplete undo.
