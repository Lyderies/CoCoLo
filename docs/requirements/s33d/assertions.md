# S33d round 2 assertion audit
No existing assertion changed or removed. The original installer fixture now injects
its fake catalogue through the fixed reviewed-tree reader and calls the installer
without a caller-supplied catalogue. The original entry refusal fixture explicitly
requests installation, keeping it on the binary path now that non-TTY entry streams.
The scenario rationale now describes the registered offline scenario accurately;
the metadata framework requires this field even for the scenario layer.

## Integration merge with S33e (int/p6-runahead) - decision 664

S33e's supervised launch wins (decision 578 clean-up: the verified private copy is started as a CHILD, never
os.execve, and removed afterwards). TERM-39.MED-2 (what runs is exactly the verified file; no swap between check and
run) is kept: the started executable is the same verified private copy in the owner-only 0700 folder.
Only the launch-syscall assertion of tests/test_s33d_terminal_release.py
`test_exec_uses_private_verified_copy_despite_source_rename` changed:

- old: `patch.object(terminal_release.os, 'execve', side_effect=execute)`; `execute(path, argv, env)` checks
  `Path(path) != binary`, bytes == b'checked bytes', folder mode 0o700 and uid, `argv[1:] == ['--project', '/fake']`,
  raises InterruptedError, expected out of `terminal_release.execute`.
- new: `patch('subprocess.run', side_effect=execute)` (the child start) with `os.execve` patched to raise
  AssertionError; `execute(argv, **kwargs)` takes `path = argv[0]` and keeps every old check (not the source, checked
  bytes, folder 0o700 and owner uid), adds: not a symlink, sha256 of the started file == the catalogue digest; the
  forwarded arguments are the last two argv items (`argv[-2:]`, the supervisor puts `--setup-script <setup.sh>`
  before them); InterruptedError still expected; `started.assert_called_once()`.
- Reason: decision 664; the old assertion pinned the syscall, an implementation detail that decision 578's clean-up
  replaced. Red on the merged code before the change: OSError Exec format error (the real subprocess started the
  fake bytes). Swap refusal stays covered unchanged by test_parent_directory_swap_cannot_redirect_open_descriptor
  and the forged-catalogue entry test (`execve` and `execv` still assert_not_called).
