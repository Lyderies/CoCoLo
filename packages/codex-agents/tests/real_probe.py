"""What every real-podman test class needs since S20 (S20-1a, S20-5a, S19/S20 workspace base and state root).

No import-time work: `codex_agents` is imported inside the functions, so a child process of a real-podman test
(a script run with `python -c`) can use this module after putting the orchestration folder on sys.path.

Product start refuses every image that is not the output digest of the reviewed recipe, and the recipe shipped today has
output_image null (no image is approved). A real-podman test therefore uses a TEST-ONLY reviewed recipe that pins the
LOCAL probe image by its real repository digest (`image` is already that exact reference, from
linux_limits_check.pinned_local_image, never pulled). Keep the image environment distinct from the engine-added
names declared in the bundled recipe. The production read-back checks every supplied value. Real tests
use a private host state root for workspace admission and never approve a production engine or image."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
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


# D1665: the Podman environment (HOME, TMPDIR, ...) this process had when the test module was imported, before any
# fixture (`pin_helpers` -> ServiceLaunchTests.located) replaced HOME for a test. Plain dict copy, no I/O.
SNAPSHOT_VARIABLE = "COCOLO_TEST_PODMAN_ENVIRONMENT"
# D1669: a child process of a real test (its HOME is the fixture's) receives the top process's snapshot through
# SNAPSHOT_VARIABLE (see child_environment) and uses it as its own; the top process snapshots its own environment.
_IMPORT_PODMAN_ENVIRONMENT = json.loads(os.environ[SNAPSHOT_VARIABLE]) if SNAPSHOT_VARIABLE in os.environ else {
    name: os.environ[name] for name in (
    "HOME", "USER", "LOGNAME", "TMPDIR", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "CONTAINER_HOST",
    "CONTAINER_CONNECTION", "CONTAINER_SSHKEY", "CONTAINERS_CONF", "CONTAINERS_REGISTRIES_CONF",
    "CONTAINERS_STORAGE_CONF") if name in os.environ}


def child_environment():
    """The environment for a child process of a real test: this process's, with its whole Podman variable set replaced by
    the import-time snapshot (so the service and the watchdog it spawns read the account's), plus the snapshot itself.
    D1671: like product run_guarded, the child's whole PODMAN_ENVIRONMENT set is REPLACED: every such name is removed, then
    exactly the snapshot's values are added (a name absent from the snapshot stays absent, whatever a fixture set)."""
    from codex_agents.container_runtime import PODMAN_ENVIRONMENT
    environment = {name: value for name, value in os.environ.items() if name not in PODMAN_ENVIRONMENT}
    environment.update(_IMPORT_PODMAN_ENVIRONMENT)
    environment[SNAPSHOT_VARIABLE] = json.dumps(_IMPORT_PODMAN_ENVIRONMENT)
    return environment


class PodmanFailed(RuntimeError):
    """A raw podman call of a real test failed (D1717): never read as empty or absent."""


ABSENT_MARKERS = ("no such container", "no container with name or id", "no such network", "network not found",
                  "no such object")


def podman(path, *args, timeout=60):
    """D1717 R-REAL-1: a raw podman call of a real test, in the Podman environment of the import (never the
    current os.environ, which a fixture may have drifted)."""
    return subprocess.run([path, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                          env=child_environment())


def checked(result, what):
    """D1717 R-REAL-2: the result, or PodmanFailed carrying podman's own stderr."""
    if result.returncode != 0:
        raise PodmanFailed(f"podman {what} failed (exit {result.returncode}): {(result.stderr or '').strip()}")
    return result


def is_absent(result):
    return result.returncode != 0 and any(marker in (result.stderr or "").lower() for marker in ABSENT_MARKERS)


def container_status(call, name):
    """The container's state, 'absent' only for podman's own no-such-container answer; any other failure raises."""
    found = call("container", "inspect", name, "--format", "{{.State.Status}}")
    if is_absent(found):
        return "absent"
    return checked(found, f"container inspect {name}").stdout.strip()


def remove_labelled_containers(call, label, value, prefix="cocolo-test-"):
    """Remove exactly the containers carrying `label=value` whose name starts with `prefix`; a failed listing or
    removal raises (a failed listing is not "nothing to remove")."""
    listing = checked(call("ps", "--all", f"--filter=label={label}={value}", "--format=json"), "ps")
    for row in json.loads(listing.stdout or "[]"):
        name = row["Names"][0]
        if name.startswith(prefix) and row["Labels"].get(label) == value:
            removed = call("rm", "--force", "--time=0", name)
            if not is_absent(removed):
                checked(removed, f"rm {name}")


def remove_labelled_networks(call, label, value, prefix="cocolo-test-"):
    listing = checked(call("network", "ls", f"--filter=label={label}={value}", "--format=json"), "network ls")
    for row in json.loads(listing.stdout or "[]"):
        if row["name"].startswith(prefix) and row.get("labels", {}).get(label) == value:
            removed = call("network", "rm", row["name"])
            if not is_absent(removed):
                checked(removed, f"network rm {row['name']}")


def runner(path, **kwargs):
    """A SubprocessPodman whose every container create names the fixed hostname, and whose every command runs in the
    Podman environment the account really has (the one at import), not a fixture's replaced HOME (D1665)."""
    from codex_agents.container_runtime import SubprocessPodman

    class PinnedHostname(SubprocessPodman):
        def __call__(self, args, timeout):
            args = list(args)
            if args[:1] == ["create"]:
                args.insert(1, "--hostname=" + HOSTNAME)
            return super().__call__(args, timeout)

    client = PinnedHostname(path, **kwargs)
    client._environment = dict(_IMPORT_PODMAN_ENVIRONMENT)
    return client


def recipe_for(plain_runner, image):
    rows = json.loads(plain_runner(["image", "inspect", "--format=json", image], 30).stdout)
    environment = dict(entry.split("=", 1) for entry in rows[0]["Config"]["Env"])
    from codex_agents import container_runtime as cr
    return {"output_image": image, "environment": environment,
            "engine_environment": cr.reviewed_recipe()["engine_environment"]}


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
    from codex_agents.git_admission import admission_authority
    owner.enterClassContext(admission_authority(state_root))
    return {"test_engine": owner.test_engine, "recipe": recipe, "workspace_base": os.path.realpath(SHORT_TMP), "state_root": state_root}


def options(reviewed):
    return {"workspace_base": reviewed["workspace_base"], "state_root": reviewed["state_root"]}


def patch_in_child(reviewed):
    """For a child process: the same recipe patch, from the dict `review` returned (passed as JSON)."""
    from codex_agents import container_runtime as cr
    from codex_agents import installed_helpers
    import atexit
    from codex_agents.git_admission import admission_authority
    path, digest = reviewed["test_engine"]
    mock.patch.dict(installed_helpers.ENGINE_DIGESTS, {path: digest}).start()
    installed_helpers.checked_engine(path, cr.PODMAN_PATHS)
    authority = admission_authority(reviewed["state_root"])
    authority.__enter__()
    atexit.register(authority.__exit__, None, None, None)
    mock.patch.object(cr, "reviewed_recipe", return_value=reviewed["recipe"]).start()


def readable_intent(launcher, *, project_id="prj_" + "a" * 32, run_handle="hrn_" + "b" * 48, attempt=1,
                    claim_request_id="claim-" + "f" * 32, identity_digest="e" * 64, identity_decided=True):
    """Write a launch intent whose custody recovery and the health check can read (sealed storage evidence plus
    lease binding, as the unit fixtures' complete_recovery_intent writes), so a real-podman test exercises
    recovery rather than its custody refusal. Usable from a child script after the orchestration folder is on sys.path."""
    from codex_agents.claim_storage import encode_storage_evidence
    from codex_agents.result_contracts import ResultLease, ResultLeaseBinding
    binding = ResultLeaseBinding(project_id, "primary", "3" * 64, "supervisor", 1, "orc_" + "4" * 48, run_handle,
                                 "run-1", attempt, claim_request_id, "5" * 64)
    lease = ResultLease(binding, "6" * 64, 1, 60001, "claim_pending", "1" * 64)
    token = launcher.intent(run_handle=run_handle, attempt=attempt, host_client="codex-host-v1",
                            lease=binding.as_data(), identity_digest=identity_digest,
                            claim_request_id=claim_request_id,
                            storage_evidence=encode_storage_evidence(b"t" * 32, lease), workspace=None)
    if identity_decided:
        launcher.journal.identity_admitted(token)
    return token
