# Invalid installer state location

An invalid `XDG_STATE_HOME` could reach guarded Git in `check_target` before
settings planning returned its existing plain location error. In a reused
interpreter, the permanent native launch guard could therefore refuse first.
Apply could also reach state preparation before producing the settings report.

`operate("install", ...)` now calls the existing read-only
`attest.host_paths.default_state_root()` validator before state preparation,
target checks or package previews. A `HostPathError` returns the existing plain
message under `claude_settings.error`, with top-level `ok: false` and
`applied: false`. The existing CLI summary handling returns exit status 2.
The validator's messages do not include the absolute input location. This
check runs on every install call, without caching an environment-dependent
result, so the same ordering applies in fresh and reused interpreters.

The early check creates no directories, state or records and loads no admission
module. It catches only `HostPathError`; admission exceptions are neither
caught nor suppressed by this correction. Valid locations continue through the
existing flow, including apply preparation, owner-state selection, legacy-only
handling, competing-root refusal and history checks. Remove and verify do not
run the new check. No guard or legacy selection is changed.

Only `scripts/install.py` and this document were changed. Tests, lint, registry
work and commits are reserved for the primary. No tests, installation,
activation, staging or commits were performed by this builder; fresh/reused
interpreter behavior and compatibility remain for primary validation.
