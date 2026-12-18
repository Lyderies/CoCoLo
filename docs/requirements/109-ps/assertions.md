# 109-ps assertions changed (owner approval Q1773)

packages/codex-agents/tests/test_golive_fix1.py, test_H1_unknown_executables_shells_wrappers_and_parse_failures_refuse:

1. old: `assertIsNone(_native_spawn_guard('subprocess.Popen', ('/bin/ps', ['/bin/ps'], None, {})))`
   new: same assertion with `ps = os.path.realpath('/bin/ps')` in place of both `'/bin/ps'`. Meaning unchanged: the
   minimal native tool `ps` is permitted. Reason: Linux `/bin` is a link to `/usr/bin`; the guard accepts only the real path.

No other assertion changed. The two other "sibling" spellings do not exist in this file (only `/bin/sh` in the refused list, which stays refused).
