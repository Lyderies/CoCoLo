# 109-ps: the system-tool test names the real path of ps (fix/109-ps)

CI run 13 shard 6 (Ubuntu): test_H1_unknown_executables_shells_wrappers_and_parse_failures_refuse errored. On Ubuntu `/bin`
links to `/usr/bin`; the launch guard correctly accepts only the real path of the system `ps`, so the test's literal
`/bin/ps` was refused. Owner approved (Q1773, 15 Dec). Product code is unchanged.

## Requirement

- PS-PATH-1: the launch-guard test names the system `ps` by asking the system for its real path
  (`os.path.realpath('/bin/ps')`, the idiom of test_golive_acceptance2), so it holds on macOS and on Linux where `/bin` is a link.
