# Deny-by-default Codex child configuration: investigation only

Inspected the installed `codex-cli 0.169.0`, without a model call, using fresh
temporary HOME and CODEX_HOME directories for feature inspection. This design is
**not implemented**. The S-1 fix centralizes the existing explicit restrictions;
it does not implement an automatically closed feature universe.

## What 0.169 supports

* An owned CODEX_HOME selects `config.toml` and authentication storage. The
  installed `codex exec --help` says `--ignore-user-config` skips that config
  while authentication still uses CODEX_HOME. `--ignore-rules` separately skips
  user/project execpolicy files. A home change therefore requires an explicit
  credential lifecycle; copying a config alone does not transfer a subscription.
  [Installed exec help](CODEX-0.169-HELP.md#exec-configuration)
* Individual overrides use `-c key=value`, dotted paths and TOML values.
  `--disable FEATURE` is repeatable and maps to `features.<name>=false`.
  `features list --help` documents listing known features, stage and effective state.
  [Installed configuration help](CODEX-0.169-HELP.md#configuration-and-features)
* `--strict-config` rejects unrecognized config fields where supported; it is
  about configuration parsing, not the default state of a newly added known
  feature. `codex features` explicitly refuses this option, even when placed
  before the subcommand. [Installed help and diagnostic](CODEX-0.169-HELP.md#strict-config)
* Resumed exec turns expose the same ignore-config/ignore-rules switches.
  App-server exposes named feature overrides, but its help does not expose
  exec's ignore-config/ignore-rules switches.
  [Installed resume/app-server help](CODEX-0.169-HELP.md#other-entry-points)

## What it does not establish

There is no documented “all features off unless allowed” or wildcard disable
switch in the installed help. In an empty temporary home, `features={}` retains
the built-in defaults: `plugins`, `apps`, `remote_plugin`, `multi_agent`, and
`shell_tool` still report true. `--disable '*'` fails with an unknown-feature
error. An empty config/feature table therefore does **not** mean deny-by-default,
and `--strict-config` cannot stop a future release adding a default-on feature.
[Installed feature diagnostics](CODEX-0.169-HELP.md#feature-defaults)

A feature flag is also not a complete permission boundary. The existing bridge's
verified `features.multi_agent_v2={enabled=false,disable_native_tools=true}` table
is required to suppress model-catalogue collaboration defaults, in addition to
the two multi-agent flags. Not every tool is governed by a named feature. A
configuration contract is not proof of network containment; the later Phase B
recordings must verify actual egress and the model-visible tool inventory.

## Candidate design for later work

Use a CoCoLo-owned home/config with controlled authentication, rules, MCP servers
and project configuration layers. Pin the CLI artifact and keep an explicit
reviewed allowlist plus the full known feature inventory for that artifact.
On a CLI change, enumerate features without spending tokens and refuse an unknown
feature or changed default until reviewed; generate explicit false settings for
every non-allowed known feature. Verify effective configuration and model-visible
tools, including model-catalogue tool overrides. Enforce the provider endpoint
restriction at the network boundary as well. This can close upgrades by refusing
them; 0.169's config alone cannot make an unknown future feature default to off.

Do not silently combine this with `--ignore-user-config`: that switch deliberately
skips the proposed owned config. Decide explicitly whether the owned home supplies
authentication only (all policy in argv), or policy too (with supported config-layer
controls). No home, credential, config, or upgrade-policy changes are built here.
