# S29a CI probe review

This recipe pins the Docker Official Image Python 3.12.12 slim-bookworm multi-platform index
`sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c`.
The [Docker Hub image metadata](https://hub.docker.com/layers/library/python/3.12.12-slim-bookworm/images/sha256-8003f1b8d1cc3d35c25b7a89769131b31d98d628f25119c84750bf1cdde40463)
publishes the index reference and Python build ENV. The pinned index selects the runner's platform; no moving tag is pulled.
The first five environment entries are the image's complete declared ENV, pinned here rather than accepted from an
inspection at run time. The last three account for Podman's `container` marker, the product's own `--hostname=cocolo-contained`,
and the product's explicit HOME. The product checks the effective ENV exactly, including its sanitized git settings;
any extra or missing variable still refuses. CI must verify this metadata against its actual image and runtime.

`linux_limits_check.py` copies the unchanged product package into a private temporary directory and installs this
file there as `codex_agents/child-image-recipe.json`. It loads the copy in a separate Python package namespace.
The same product `reviewed_recipe`, `reviewed_image_problems`, `reviewed_start_arguments` and effective-start checks
read that file. No mocks, callbacks replacing review, product flags, environment bypass, or inspection-derived
allowlist are used. `--image` can select a candidate, but only the exact reviewed reference passes.
The bundled seccomp bytes/digest and private state/workspace roots are passed to the ordinary product constructor.
The checker leaves the product's hostname untouched (LL-4: an earlier different probe hostname was overridden by the
product's, so the effective HOSTNAME differed from this recipe and every cap probe was refused).

This is a narrow approval for disposable memory/pids/disk probes with no credentials, provider clients or egress.
It does not satisfy the S20 provider-image build/sign-in contract or approve any production child image.
`images/child/recipe.json` and its packaged copy stay unchanged (`output_image: null`); production still refuses.
Updating this pin/ENV is a repository review change, never an automatic promotion of a pulled tag.
Git >=2.50.1 is checked on the Ubuntu runner (GA-12), not claimed for this probe image.
Only the GitHub run can prove availability of the pin/tools, the exact Podman ENV, rootless setup and actual caps.
The job stays outside required checks until two successful runs and the owner's ruleset decision.
