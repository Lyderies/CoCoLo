# S20 child image review description

`recipe.json` is the offline build and provenance contract. It now records the owner-delegated approved image
(D1831, CoCoLo decision D1835, control project `reviews/040-g1-image-decision-run-20261216-224415`): base
`docker.io/library/alpine@sha256:b5ac4df5e99669dffdfe70f57cf3002dc86c84de66424814811c8c035428ed4a`, output
`localhost/cocolo-child@sha256:f0d0305808ad453a79bd97714d6440f7c2fc5a3e0f85496160faa3900886073f` (image id
`23d5afad0c291c5baecb29467edba350085833587d79707a2d1a685a188c36a1`), environment PATH and USE_BUILTIN_RIPGREP=0.
Approved inputs: Alpine 3.25.1 arm64, git 2.56.1, codex 0.177.3 musl (signed by openai/codex rust-release.yml), claude 2.1.345
musl (PGP key 31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE). The recipe status is `approved-image-activation-blocked`: this approves
the image content only. Unshare denial, engine `--init`, owner sign-ins and activation have NOT passed; containers stay
disabled (ACTIVATION_BLOCKERS unchanged). Unpinned or different product launch references still fail before create.

Offline build: `podman build --pull=never --network=none --platform linux/arm64`. Digest-keeping transfer:
`podman push <ref> dir:<path>` then `podman pull dir:<path>` (oci-archive and save re-serialize the manifest and change the digest).
Known defect for the next rebuild: dangling `/bin/linux32` and `/bin/linux64`.

LATER GATES (each still open): engine --init reaping; private HOME tmpfs 0700; workspace and login mounts; non-root run user and
capability drop; arm64 seccomp; unshare/nsenter/setpriv denial; VM platform probe; whether the USE_BUILTIN_RIPGREP override is
needed at run time; explicit acceptance of Git file-transport local-path exposure and config-override tests (git-remote-ext and
fd remain); egress tests for every BusyBox network applet (nc, wget, udhcpc, ntpd, rdate, sendmail, nbd-client, arping, ip,
route and others) plus Python and client sockets; configuring the exact repository@sha256 reference only after owner sign-in tests, and only once it is confirmed to
resolve to the reviewed content: manifest sha256:f0d0305808ad453a79bd97714d6440f7c2fc5a3e0f85496160faa3900886073f and
image id 23d5afad0c291c5baecb29467edba350085833587d79707a2d1a685a188c36a1 (a local tag is mutable; re-serialising
transfers change the manifest digest).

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
