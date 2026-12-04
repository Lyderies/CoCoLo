# Installed Codex 0.169 help sources

Scrubbed help excerpts and configuration-only diagnostics, 2026-12-04.
No provider requests; no owner configuration or credentials were used.

## Exec configuration

Source: `codex exec --help` (exit 0).

```text
      --ignore-user-config
          Do not load `$CODEX_HOME/config.toml`; auth still uses `CODEX_HOME`

      --ignore-rules
      --ignore-rules
          Do not load user or project execpolicy `.rules` files

      --output-schema <FILE>
```

## Configuration and features

Source: `codex features list --help` (exit 0).

```text
  -c, --config <key=value>
          Override a configuration value that would otherwise be loaded from `~/.codex/config.toml`.
          Use a dotted path (`foo.bar.baz`) to override nested values. The `value` portion is parsed
          as TOML. If it fails to parse as TOML, the raw string is used as a literal.
      --enable <FEATURE>
          Enable a feature (repeatable). Equivalent to `-c features.<name>=true`

      --disable <FEATURE>
      --disable <FEATURE>
          Disable a feature (repeatable). Equivalent to `-c features.<name>=false`

  -h, --help
```

## Strict config

Source: `codex --help` (exit 0).

```text
      --strict-config
          Error out when config.toml contains fields that are not recognized by this version of
          Codex

```

## Other entry points

Source: `codex exec resume --help` (exit 0).

```text
      --ignore-user-config
          Do not load `$CODEX_HOME/config.toml`; auth still uses `CODEX_HOME`

      --ignore-rules
      --ignore-rules
          Do not load user or project execpolicy `.rules` files

      --output-schema <FILE>
```

## App-server configuration

Source: `codex app-server --help` (exit 0).

```text
  -c, --config <key=value>
          Override a configuration value that would otherwise be loaded from `~/.codex/config.toml`.
          Use a dotted path (`foo.bar.baz`) to override nested values. The `value` portion is parsed
          as TOML. If it fails to parse as TOML, the raw string is used as a literal.
      --disable <FEATURE>
          Disable a feature (repeatable). Equivalent to `-c features.<name>=false`

      --startup-client-info <STARTUP_CLIENT_INFO>
      --strict-config
          Error out when config.toml contains fields that are not recognized by this version of
          Codex

```

## Feature defaults

Sources: `codex features list` and `codex features list -c features={}` in an empty home (both exit 0; complete outputs identical: true). Selected rows:

```text
apps                                     stable             true
multi_agent                              deprecated         true
multi_agent_v2                           stable             false
plugins                                  stable             true
remote_plugin                            stable             true
shell_tool                               stable             true
```

Source: `codex features list --disable '*'` (exit 1):

```text
Error: Unknown feature flag: *
```

Source: `codex --strict-config -c features.future_not_installed=false features list` (exit 1):

```text
Error: `--strict-config` is not supported for `codex features`
```
