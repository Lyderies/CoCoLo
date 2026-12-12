# Shared tree compatibility

The mount check refuses hard links wholly inside the project, including objects created by `git clone --local` and hard-linked package stores. The owner sees this at layout approval.

The additions are eleven test methods plus one helper. The historical module selection was recorded as

```
$PY -B -m unittest tests.test_golive_mounts tests.test_golive_store tests.test_golive_activation tests.test_lifetime_cap_guard
```
