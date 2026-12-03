# ONE-EXE U2 requirements

Authority: DESIGN-0.4.0-one-executable.md sections 1, 2.2, 2.3, 6, 7 (ONE-7, ONE-7a, ONE-8, ONE-9, ONE-9c, ONE-10, ONE-11, ONE-15).
U2 adds the engine: `setup.sh --engine` -> `setup-wizard.py --engine` -> `scripts/setup_wizard/engine.py`. Protocol: JSON-RPC 2.0, one object
per line, requests in on fd 3, replies and notifications out on fd 4, fds 0-2 stay the terminal. States: starting, ready, running,
handover, cancelling, finishing. One thread, one cooperative event pump (maximum servicing interval 0.25 s in question waits, the
initialization wait and spinner waits; not during one in-process call or a spinner-less helper child, which are bounded by their
own scope or child deadlines). Bounded writer: 64 queued messages, a write stalled over 10 s means the terminal is lost (= SIGTERM).
`initialize` within 10 s. Line cap 64 KiB. Mutating request ids are never run twice. Question ids `<run>:<n>[:<plan digest>]` are
single use; a wrong, stale, duplicate or invalid answer is reported as `ui.rejected` and authorises nothing; a plan that changed
after the preview question was asked makes its answer void. `session.open` (U2c) and the Go client (U3a) are not part of U2.
