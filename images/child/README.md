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

Round 2: the installed `codex_agents/child-image-recipe.json` is an exact packaged copy of this recipe, covered by
runtime integrity. Update both in one owner review. Both child and proxy starts compare the complete configured
image reference with `output_image`; while it is null they refuse plainly with "image not reviewed yet". The
`environment` map must enumerate the reviewed image's complete Config.Env before acceptance; the current empty map
is a placeholder alongside the null output, not approval of any image defaults. Effective container environment is
compared with that map plus explicit run environment, and engine HTTP proxy inheritance is disabled.
The bundled profile's source is the single `BUNDLED_SECCOMP_PATH` point. Choice 6 remains OPEN; bundled is interim.
The engine receives an owner-only private copy of the exact hashed bytes under the CoCoLo state root. Containers
remain disabled. Real init, platform seccomp and reviewed image acceptance remain primary/owner work.

S26 go-live U17d (GL-CON-3a, S20 LOW-D): `engine_environment` lists, by name only, the variables the container engine
itself adds that a start may show: `container` (must read back as `podman`), `HOSTNAME` (must equal the inspected
Config.Hostname and be a plain host name) and `HOME` (must be `/`, podman's value for a user with no passwd entry, seen
on the egress proxy). The value rules live in `container_runtime.ENGINE_ENVIRONMENT_RULES`; a listed name without a rule
makes the recipe invalid, any other added variable refuses the start, and a recipe without the list keeps the exact
comparison. Every variable CoCoLo intends (including a child's own HOME) is still compared exactly.
