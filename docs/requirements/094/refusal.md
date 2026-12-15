# Installer native-launch refusal

The apply path can load the native package while checking the target, after
which its permanent launch guard can deny a subsequent Git subprocess with
`codex_agents.providers.NativeLaunchRefused`. The root installer's CLI previously
handled only `InstallRefused`, leaving this denial as an uncaught exception with
no JSON report.

The CLI now handles that specific native refusal at its reporting boundary,
preserving its message in the standard `operation` / `refused` JSON response and
returning refusal status 2. The exception type is resolved lazily through the
existing trusted runtime loader, so existing imports and permanent hook
installation remain in their original order. The denied operation is neither
retried nor treated as successful, and the handler writes no owner or target
state. Other exception types remain unhandled by this new clause.

This correction changes only refusal reporting. Startup, authority, preview,
migration, Git behavior, and tests are unchanged.

The active-session application and preview regression passes. The same eleven legacy state errors remain on the parent and this change. Full installer compatibility is still outstanding.
