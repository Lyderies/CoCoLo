"""Every test of tests.test_s37_r8b_close_after_update, with a spy on the result-link recovery: when it refuses,
print the folder the descriptor really names (F_GETPATH) and every result/context entry with links, inode, mode (FLAKES.md F4). Diagnostic only, not a test module:

    cd packages/codex-agents && PYTHONPATH=../../scripts:../../docs/p6-integration TMPDIR=/tmp/claude-501/x \
      COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest diag_r8b_all
"""
import fcntl
import os
import stat
import sys
import tests.test_s37_r8b_close_after_update as m
from codex_agents import project_history as ph
real = ph.ProjectHistory._recover_result_link
def spy(self, binding):
    try:
        return real(self, binding)
    except Exception as error:
        try:
            where = fcntl.fcntl(self._directory_fd, 50, b"\0" * 1024).rstrip(b"\0").decode()  # F_GETPATH
        except OSError as e:
            where = repr(e)
        rows = []
        for n in sorted(os.listdir(self._directory_fd)):
            if n.startswith((".result-", ".context-")):
                i = os.stat(n, dir_fd=self._directory_fd, follow_symlinks=False)
                rows.append((n[:9] + n[-14:], i.st_nlink, i.st_ino, oct(stat.S_IMODE(i.st_mode)), i.st_size))
        print("DIAG", error, "fd", self._directory_fd, where, "expected", self._directory, rows, file=sys.stderr, flush=True)
        raise
ph.ProjectHistory._recover_result_link = spy
def load_tests(loader, tests, pattern):
    return loader.loadTestsFromModule(m)
