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
    owner.enterClassContext(mock.patch.object(subprocess, "Popen", watchdog_pinning_popen(subprocess.Popen, path, digest)))


# D1721 R-REAL-5: the product starts its watchdog as a FRESH interpreter (bridge._WatchdogOwner.start: isolation flags,
# bare environment, the protected copy's process_tree.py), which never sees a patch made in the test process or in the
# service child. The switched-off build records no engine fingerprint, so that interpreter's checked_engine raised "installed
# helper has no recorded digest" 0.1 s after start (run 4: watchdog record exit 2). The accepted D1707 pattern: record the
# fingerprint as a LITERAL in the launched interpreter (helper_pins.engine_bootstrap), never through an environment
# variable or a product bypass. Only the watchdog launch is rewritten; the protected copy's files were already verified by
# protected_helper before the command was built, and the rewritten command imports that very copy.
WATCHDOG_HELPER = "codex_agents/process_tree.py"


def watchdog_command(command, path, digest):
    """`command` with a literal engine fingerprint in the launched watchdog, or `command` unchanged when it is not the
    container-mode watchdog launch (interpreter, isolation flags, `.../codex_agents/process_tree.py`, `--container`)."""
    command = list(command)
    if not command or command[0] != sys.executable or "--container" not in command or "-c" in command:
        return command
    index = next((i for i, part in enumerate(command) if str(part).endswith("/" + WATCHDOG_HELPER)), None)
    if index is None:
        return command
    root = os.path.dirname(os.path.dirname(str(command[index])))  # the verified runtime copy's orchestration folder
    bootstrap = (f"import sys; sys.path.insert(0, {root!r}); "
                 "from codex_agents import container_runtime as cr, installed_helpers; "
                 f"cr.PODMAN_PATHS = ({str(path)!r},); "
                 f"installed_helpers.ENGINE_DIGESTS = {{{str(path)!r}: {digest!r}}}; "
                 "import runpy; sys.argv = ['process_tree.py', *sys.argv[1:]]; "
                 "runpy.run_module('codex_agents.process_tree', run_name='__main__')")
    return [*command[:index], "-c", bootstrap, *command[index + 1:]]


def watchdog_pinning_popen(popen, path, digest):
    """A `subprocess.Popen` replacement that starts the container watchdog with the engine fingerprint (see above). A
    subclass while `popen` is a class, so isinstance checks and subclassing elsewhere still work."""
    if isinstance(popen, type):
        class PinningPopen(popen):
            def __init__(self, command, *args, **kwargs):
                if isinstance(command, (list, tuple)):
                    command = watchdog_command(command, path, digest)
                super().__init__(command, *args, **kwargs)
        return PinningPopen

    def start(command, *args, **kwargs):
        if isinstance(command, (list, tuple)):
            command = watchdog_command(command, path, digest)
        return popen(command, *args, **kwargs)
    return start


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
            remove_container(call, name)


def remove_labelled_networks(call, label, value, prefix="cocolo-test-"):
    listing = checked(call("network", "ls", f"--filter=label={label}={value}", "--format=json"), "network ls")
    for row in json.loads(listing.stdout or "[]"):
        if row["name"].startswith(prefix) and row.get("labels", {}).get(label) == value:
            removed = call("network", "rm", row["name"])
            if not is_absent(removed):
                checked(removed, f"network rm {row['name']}")


def runner(path, *, evidence=None, **kwargs):
    """A SubprocessPodman whose every container create names the fixed hostname, and whose every command runs in the
    Podman environment the account really has (the one at import), not a fixture's replaced HOME (D1665).

    D1721 R-REAL-5: with `evidence` (a callable taking one line of text) the client also reports the engine timeout each
    `create` carries and, before the first `rm`/`stop` of a container (the product removes a refused container), that
    container's `inspect` State (ExitCode, Error, StartedAt, FinishedAt, OOMKilled). It only reads; it never raises."""
    from codex_agents.container_runtime import SubprocessPodman

    class PinnedHostname(SubprocessPodman):
        def __call__(self, args, timeout):
            args = list(args)
            if args[:1] == ["create"]:
                args.insert(1, "--hostname=" + HOSTNAME)
            if evidence is not None:
                self._report(args)
            return super().__call__(args, timeout)

        def _report(self, args):
            try:
                if args[:1] == ["create"]:
                    given = [item for item in args if str(item).startswith("--timeout")]
                    evidence(f"podman create carries {given or 'no --timeout'}")
                elif args[:1] in (["rm"], ["stop"]) and args[-1:] and not str(args[-1]).startswith("-") \
                        and args[-1] not in self.__dict__.setdefault("_reported", set()):
                    self._reported.add(args[-1])
                    found = super().__call__(["container", "inspect", args[-1], "--format",
                                              "{{json .State}} timeout={{.Config.Timeout}}"],
                                             EVIDENCE_INSPECT_SECONDS)
                    evidence(f"before `{args[0]}` of {args[-1]}: "
                             + (found.stdout.strip() if found.returncode == 0 else
                                f"inspect exit {found.returncode}: {(found.stderr or '').strip()}"))
            except Exception as error:  # noqa: BLE001 - evidence must never replace the failure it describes
                evidence(f"<evidence unavailable: {type(error).__name__}: {error}>")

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
    # These primitive probes exercise the Linux container contract through the existing test engine (including
    # inside Podman's VM on Darwin); CoCoLo machine selection/binding has its own machine-spec tests.
    return {"workspace_base": reviewed["workspace_base"], "state_root": reviewed["state_root"], "platform": "linux"}


def patch_in_child(reviewed):
    """For a child process: the same recipe patch, from the dict `review` returned (passed as JSON)."""
    from codex_agents import container_runtime as cr
    from codex_agents import installed_helpers
    import atexit
    from codex_agents.git_admission import admission_authority
    path, digest = reviewed["test_engine"]
    mock.patch.dict(installed_helpers.ENGINE_DIGESTS, {path: digest}).start()
    installed_helpers.checked_engine(path, cr.PODMAN_PATHS)
    mock.patch.object(subprocess, "Popen", watchdog_pinning_popen(subprocess.Popen, path, digest)).start()  # D1721 R-REAL-5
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


# ---------------------------------------------------------------------------------------------------------------------
# D1720 R-REAL-4: a failing real test says what happened, so a product stop defect can be told from a fixture or a
# budget problem. Everything below is evidence gathering only: it never raises, never stops or removes anything.
# ---------------------------------------------------------------------------------------------------------------------
def stop_budget():
    """The watchdog's real worst case from the product's own constants: (seconds, explanation).

    The watchdog polls its parent every WATCHDOG_INTERVAL_SECONDS, then `_stop_and_end` gives the stop plus the tree's end
    WATCHDOG_STOP_TOTAL_SECONDS in all (the stop gets that less WATCHDOG_TERMINATE_RESERVE_SECONDS)."""
    from codex_agents import process_tree
    poll, total = process_tree.WATCHDOG_INTERVAL_SECONDS, process_tree.WATCHDOG_STOP_TOTAL_SECONDS
    reserve = process_tree.WATCHDOG_TERMINATE_RESERVE_SECONDS
    return poll + total, (f"detection poll {poll:g} s + stop-and-end total {total:g} s (stop gets {total - reserve:g} s, "
                          f"tree end the last {reserve:g} s) = {poll + total:g} s")


def _safe(what, call):
    try:
        return call()
    except Exception as error:  # noqa: BLE001 - evidence gathering must never mask the failure it describes
        return f"<{what} unavailable: {type(error).__name__}: {error}>"


def watchdog_records(directory):
    """Every watchdog result record (`<token>.watchdog`) in a launch-journal folder, as text."""
    from pathlib import Path
    def read():
        found = sorted(Path(directory).glob("*.watchdog"))
        if not found:
            return "no watchdog result record was written (the watchdog died, never reached its stop, or the journal has no record path)"
        return "; ".join(f"{path.name}: {path.read_text()[:600]}" for path in found)
    return _safe("watchdog record", read)


def watchdog_processes(name):
    """The `process_tree.py --container` processes that still name the container (ps), or why that is unknown.
    A watchdog is detached from the service, so its exit status is not reachable from the test: only its record
    (`exit` field, see process_tree.WATCHDOG_EXIT_*) and whether it is still running can be shown."""
    def read():
        listing = subprocess.run(["/bin/ps", "-axww", "-o", "pid=,ppid=,command="], capture_output=True, text=True,
                                 env={"PATH": os.defpath, "LC_ALL": "C"}, timeout=10, check=True).stdout
        mine = [line.strip()[:160] for line in listing.splitlines() if "process_tree.py" in line and name in line]
        return "; ".join(mine) if mine else "no watchdog process names it (exited)"
    return _safe("watchdog process list", read)


def container_state(call, name):
    """`podman inspect` State and labels of the container, or podman's own failure words."""
    def read():
        found = call("container", "inspect", name, "--format", "{{json .State}} labels={{json .Config.Labels}}")
        return found.stdout.strip() if found.returncode == 0 else f"inspect exit {found.returncode}: {(found.stderr or '').strip()}"
    return _safe("inspect", read)


def stop_evidence(call, name, directory, killed_at, waited, now=None):
    """The failure text for a watchdog stop that left the container: record, process, State, labels, and the time from
    the service's kill versus the product's own worst-case stop time."""
    import time
    elapsed = (time.monotonic() if now is None else now) - killed_at
    budget, how = stop_budget()
    verdict = ("the test's wait is SHORTER than the product's own worst case: report, do not edit"
               if waited < budget else f"the test's wait ({waited:g} s) covers the product's worst case ({budget:g} s)")
    return ("the watchdog did not stop the container\n"
            f"[R-REAL-4] {elapsed:.1f} s from the service kill to this assertion; wait {waited:g} s; product worst case: "
            f"{how}; {verdict}\n"
            f"[R-REAL-4] watchdog record: {watchdog_records(directory)}\n"
            f"[R-REAL-4] watchdog processes: {watchdog_processes(name)}\n"
            f"[R-REAL-4] podman State and labels of {name}: {container_state(call, name)}")


STOP_WAIT_SECONDS = 20  # the wait the watchdog-stop tests give the product; the evidence reports this same figure
SERVICE_REAP_SECONDS = 10
EVIDENCE_INSPECT_SECONDS = 2  # D1723: the evidence runner's own inspect must not delay the product's cleanup


def exists(call, name):
    """True/False for `podman container exists`; any other exit (125 = cannot connect) raises, never reads as absent."""
    code = call("container", "exists", name).returncode
    if code not in (0, 1):
        raise PodmanFailed(f"podman container exists {name} failed (exit {code}): not the same as absent")
    return code == 0


def remove_container(call, name):
    """Force-remove one named container; only podman's own no-such-container answer is tolerated (D1723, R-REAL-2)."""
    removed = call("rm", "--force", "--time=0", name)
    if not is_absent(removed):
        checked(removed, f"rm {name}")


def end_service_group(process):
    """Kill the service's process group once, WITHOUT ever raising (D1720, D1723): a cleanup that raises replaces the
    failure the test is reporting. Returns a note saying what happened.

    The group (pgid == the leader's pid: the service is spawned with start_new_session) is signalled only while the leader
    is still ours, that is, not yet reaped (`returncode` is None; a reaped pid may be reused by an unrelated process and is
    never signalled). A leader that was already reaped leaves members that may remain: the note says so. A refused or gone
    group falls back to killing the leader itself."""
    import signal
    if process.returncode is not None:
        return (f"the service had already exited with status {process.returncode} and was reaped: its group is not ours to "
                "signal any more, so group members may remain")
    try:
        os.killpg(process.pid, signal.SIGKILL)
        return "the service's process group was killed"
    except OSError as error:
        note = f"killpg({process.pid}) refused ({type(error).__name__}: {error}); "
    try:
        process.kill()
        return note + "killed the service process itself; group members may remain"
    except OSError as again:
        return note + f"the process could not be killed either ({again}); group members may remain"


def finish_service_checked(process, wait=SERVICE_REAP_SECONDS):
    """The whole cleanup of a real test's service, never raising: end the group, reap with a bounded wait, close the
    streams. Returns (note, failed): every step is recorded in the note (D1723); `failed` is True only when the service
    could not be reaped within the wait or a stream could not be closed (D1724: a recorded but harmless note is not one)."""
    notes = [_safe("group kill", lambda: end_service_group(process))]
    failed = False
    try:
        process.wait(wait)
    except subprocess.TimeoutExpired:
        notes.append(f"the service was not reaped within {wait} s")
        failed = True
    except Exception as error:  # noqa: BLE001
        notes.append(f"waiting for the service failed ({type(error).__name__}: {error})")
        failed = True
    for stream in (process.stdout, process.stderr):
        try:
            if stream is not None:
                stream.close()
        except Exception as error:  # noqa: BLE001
            notes.append(f"closing a stream failed ({type(error).__name__}: {error})")
            failed = True
    return "; ".join(notes), failed


def finish_service(process, wait=SERVICE_REAP_SECONDS):
    """The note of `finish_service_checked` (never raises)."""
    return finish_service_checked(process, wait)[0]


class service_cleanup:
    """Context manager around a real test's service: on exit run `finish_service`; the note is kept as `.note` and, when
    the body failed, added to that failure (the failure itself is never replaced; D1723, R-REAL-4 "reason recorded").
    D1724: when the body PASSED but the service could not be reaped or a stream not closed, the test fails with an
    AssertionError carrying the note (before D1723 the unguarded wait failed it); a harmless note does not."""

    def __init__(self, process, wait=SERVICE_REAP_SECONDS):
        self.process, self.wait, self.note = process, wait, ""

    def __enter__(self):
        return self

    def __exit__(self, kind, error, trace):
        self.note, failed = finish_service_checked(self.process, self.wait)
        if error is None and failed:
            raise AssertionError(f"[R-REAL-4] service cleanup failed after a passing test body: {self.note}")
        if error is not None:
            try:
                error.add_note(f"[R-REAL-4] service cleanup: {self.note}")
            except Exception:  # noqa: BLE001
                pass
        return False
