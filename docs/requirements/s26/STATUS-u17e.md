# Provider command validation

R6 refused by design: unknown options (including attached spellings), cross-provider options,
separator --, extra positional data, nested MCP (including empty Codex overrides), nonempty or file-based
Claude MCP declarations, malformed structured Codex config, config filenames in Codex -c/--config,
paths outside the workspace, traversal and symbolic links.

The runtime argv check is defence in depth for direct and fixed bridge provider launches
(codex/claude by basename). A provider reached through a generic executable
(env, sh -c, node, python3 -c) is not argv-checked at this layer. Owner channels stay closed
there through the other layers: no engine sockets, no owner mounts, workspace MCP configuration files refused
by name before create (a provider can still read files the workspace legitimately holds), no credential variables, no
inherited descriptors; network via the U17c proxy. Live assurance remains deferred to U19/U21.
