"""What every real-podman test class needs since S20 (S20-1a, S20-5a, S19/S20 workspace base and state root).

No import-time work: `codex_agents` is imported inside the functions, so a child process of a real-podman test
(a script run with `python -c`) can use this module after putting the orchestration folder on sys.path.

Product start refuses every image that is not the output digest of the reviewed recipe, and the recipe shipped today has
output_image null (no image is approved). A real-podman test therefore uses a TEST-ONLY reviewed recipe that pins the
LOCAL probe image by its real repository digest (`image` is already that exact reference, from
linux_limits_check.pinned_local_image, never pulled). Its ENV is what podman itself reports for a container of that
image: the image ENV, the `container=podman` variable podman adds, HOME=/ (podman's value for a user with no passwd entry,
which the egress proxy shows; a child's own --env=HOME overrides it) and HOSTNAME (podman sets it to the container's own
random id, so the test's runner pins it with `--hostname` to a fixed name). Product code, the refusal of an
unreviewed image, the exact environment comparison and the bundled seccomp check are untouched and really exercised;
S20 LOW-D (an S26 item: podman-added variables vs the exact comparison) is the open product question this does not hide.
The patch is on `container_runtime.reviewed_recipe` only, removed again when the class ends."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
from unittest import mock

SHORT_TMP = "/private/tmp" if sys.platform == "darwin" else "/tmp"
HOSTNAME = "cocolo-test-host"



def process_free_worker():
    """The layer of this isolated test worker when it refuses every process start (TF: unit, component), else None.

    scripts/test_worker.py sets the layer per module; a real-podman probe made at import there (`podman info`) is a
    refused process start, and such a worker runs no real-podman class, so the probing modules skip the probe."""
    layer = "unit" if os.environ.get("COCOLO_TEST_STAGE") == "unit" else os.environ.get("COCOLO_TEST_LAYER", "scenario")
    return layer if layer in ("unit", "component") else None

def pin_test_engine(owner, path):
    """Scope one installed engine fingerprint to the real test class and its children."""
    from codex_agents import container_runtime as cr, installed_helpers
    from codex_agents.immutable_import import snapshot
    if path not in cr.PODMAN_PATHS:
        raise ValueError("real tests require a fixed Podman path")
    digest = hashlib.sha256(snapshot(path, 64 << 20)).hexdigest()
    owner.enterClassContext(mock.patch.dict(installed_helpers.ENGINE_DIGESTS, {path: digest}))
    installed_helpers.checked_engine(path, cr.PODMAN_PATHS)
    owner.test_engine = (path, digest)


def runner(path, **kwargs):
    """A SubprocessPodman whose every container create names the fixed hostname."""
    from codex_agents.container_runtime import SubprocessPodman

    class PinnedHostname(SubprocessPodman):
        def __call__(self, args, timeout):
            args = list(args)
            if args[:1] == ["create"]:
                args.insert(1, "--hostname=" + HOSTNAME)
            return super().__call__(args, timeout)

    return PinnedHostname(path, **kwargs)


def recipe_for(plain_runner, image):
    rows = json.loads(plain_runner(["image", "inspect", "--format=json", image], 30).stdout)
    environment = dict(entry.split("=", 1) for entry in rows[0]["Config"]["Env"])
    environment.update(container="podman", HOSTNAME=HOSTNAME, HOME="/")  # HOME: podman sets it for a user with no passwd entry (the proxy)
    return {"output_image": image, "environment": environment}


def review(owner, plain_runner, image):
    """Patch the reviewed recipe for the TestCase class `owner`; return what its runtimes need, as a plain dict:
    the recipe, a workspace_base that holds the test workspaces and a private 0700 state root outside them."""
    from codex_agents import container_runtime as cr
    recipe = recipe_for(plain_runner, image)
    patch = mock.patch.object(cr, "reviewed_recipe", return_value=recipe)
    patch.start()
    owner.addClassCleanup(patch.stop)
    state_root = os.path.realpath(tempfile.mkdtemp(prefix="cocolo-test-state-", dir=SHORT_TMP))
    owner.addClassCleanup(shutil.rmtree, state_root, True)
    return {"test_engine": owner.test_engine, "recipe": recipe, "workspace_base": os.path.realpath(SHORT_TMP), "state_root": state_root}


def options(reviewed):
    return {"workspace_base": reviewed["workspace_base"], "state_root": reviewed["state_root"]}


def patch_in_child(reviewed):
    """For a child process: the same recipe patch, from the dict `review` returned (passed as JSON)."""
    from codex_agents import container_runtime as cr
    from codex_agents import installed_helpers
    path, digest = reviewed["test_engine"]
    mock.patch.dict(installed_helpers.ENGINE_DIGESTS, {path: digest}).start()
    installed_helpers.checked_engine(path, cr.PODMAN_PATHS)
    mock.patch.object(cr, "reviewed_recipe", return_value=reviewed["recipe"]).start()
