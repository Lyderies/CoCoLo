# S20 child image review description

`recipe.json` is the offline build and provenance contract. It is not a built image or a claim that an output digest
has been approved. No base/provider artifact digests were supplied with this build round, so base and output references
remain null rather than fabricated. The owner must provide the exact locally available base and client artifacts,
review each sha256, build without fetching anything, and record the output repository@sha256 reference. Unpinned product
launch references fail before create. The only synthetic digests in tests are explicitly fake image references.

The recipe requires git >= 2.50.1, both reviewed provider clients at the adapter command paths (`/usr/local/bin/claude`
and `/usr/local/bin/codex`), Python 3 with the standard library, the shell gate tools, util-linux unshare and container
engine init compatibility. The provider versions must match the existing installed adapter/catalogue policy. No owner
credential is copied into the build context or image. Runtime HOME is a capped tmpfs; only the selected separate CoCoLo
login is mounted. Git config/helpers are isolated and transport is file-only. S26 owns provider egress and enabling the
switch. Owner acceptance covers both provider logins, actual init reaping, seccomp behavior and both tmpfs capacities.

The bundled seccomp file is a default-deny review candidate: no mount, setns or unshare; clone cannot request namespaces;
clone3 returns ENOSYS for libc fallback. Its exact bytes are pinned by BUNDLED_SECCOMP_SHA256. A security reviewer must
validate the supported Linux architectures/client versions before owner activation.
