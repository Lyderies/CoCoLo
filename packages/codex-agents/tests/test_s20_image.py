"""S20 image, init and start-time tmpfs contracts, fakes only."""

import hashlib
import json
from pathlib import Path

from tests.test_container_runtime import RuntimeCase
from tests.support import REPOSITORY_ROOT
from test_framework import requirements
from codex_agents import container_runtime as cr, container_launch

IMAGE = "localhost/cocolo-child@sha256:" + "a" * 64
APPROVED_IMAGE = "localhost/cocolo-child@sha256:f0d0305808ad453a79bd97714d6440f7c2fc5a3e0f85496160faa3900886073f"
APPROVED_BASE = "docker.io/library/alpine@sha256:b5ac4df5e99669dffdfe70f57cf3002dc86c84de66424814811c8c035428ed4a"
APPROVED_ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "USE_BUILTIN_RIPGREP": "0"}
PROFILE = REPOSITORY_ROOT / "native-package/.codex/orchestration/codex_agents/child-seccomp.json"


class ImageTests(RuntimeCase):
    __why_not_scenario__ = "Temporary workspaces, fake runtime and kernel observations; no real containers."

    def setUp(self):
        super().setUp()
        from unittest import mock
        from codex_agents import host_paths
        self.enterContext(mock.patch.object(host_paths, 'host_scratch_base', return_value=self.root))

    def secure_spec(self, **changes):
        self.assertTrue(PROFILE.is_file(), "S20 bundled seccomp file missing")
        Path(self.seccomp).write_bytes(PROFILE.read_bytes())
        self.podman.images.add(IMAGE)
        self.fake_recipe["output_image"] = IMAGE
        return self.spec(image=IMAGE, **changes)

    @requirements("S20-1")
    def test_unpinned_and_malformed_images_refuse_before_create(self):
        for image in ("local:latest", "sha256:" + "a" * 64, "local@sha256:no", "local@sha256:" + "G" * 64):
            self.assert_refused(self.launch(self.spec(image=image)), "invalid_spec")
        self.assertFalse(self.podman.commands("create"))

    @requirements("S20-2")
    def test_profile_mismatch_and_symlink_refuse_before_create(self):
        spec = self.secure_spec()
        Path(self.seccomp).write_text("{}")
        self.assert_refused(self.launch(spec), "invalid_spec")
        Path(self.seccomp).unlink()
        Path(self.seccomp).symlink_to(PROFILE)
        self.assert_refused(self.launch(spec), "invalid_spec")
        self.assertFalse(self.podman.commands("create"))

    @requirements("S20-2")
    def test_profile_changed_after_create_never_opens_gate(self):
        spec = self.secure_spec()
        self.podman.on_create = lambda *args: Path(self.seccomp).write_text("{}")
        result = self.launch(spec)
        self.assert_refused(result, "start_check_failed")
        self.assertTrue(result.cleanup.gone)
        self.assertFalse(any(c[-2:] == ("touch", cr.GATE_FILE) for c in self.podman.calls))

    @requirements("S20-3")
    def test_init_adopts_and_reaps_orphaned_grandchild(self):
        self.assertTrue(self.launch(self.secure_spec()).ok)
        parents, zombies = {2: 1, 3: 2}, set()
        del parents[2]
        parents[3] = 1
        zombies.add(3)
        if "--init" in self.podman.commands("create")[0]:
            for pid in list(zombies):
                if parents[pid] == 1:
                    zombies.remove(pid)
                    del parents[pid]
        self.assertEqual({}, parents)
        self.assertEqual(set(), zombies)

    @requirements("S20-7")
    def test_both_tmpfs_observed_before_gate(self):
        result = self.launch(self.secure_spec())
        self.assertTrue(result.ok, result)
        for path in ("/tmp", cr.CONTAINER_HOME):
            self.assertEqual(f"tmpfs {64 * 1024 * 1024}", dict(result.checks)["tmpfs " + path])
        probe = next(i for i, c in enumerate(self.podman.calls) if "/proc/self/mountinfo" in "".join(c))
        gate = next(i for i, c in enumerate(self.podman.calls) if c[-2:] == ("touch", cr.GATE_FILE))
        self.assertLess(probe, gate)

    @requirements("S20-7")
    def test_wrong_size_type_missing_malformed_and_unreadable_refuse(self):
        spec, normal = self.secure_spec(), self.podman
        outputs = []
        for path in ("/tmp", cr.CONTAINER_HOME):
            for bad in (["tmpfs", 4096], ["ext4", spec.limits.tmpfs_bytes], None, ["tmpfs", True]):
                values = {p: ["tmpfs", spec.limits.tmpfs_bytes] for p in ("/tmp", cr.CONTAINER_HOME)}
                values[path] = bad
                outputs.append((0, json.dumps(values)))
        outputs.extend(((127, ""), (0, "bad json"), (0, "[]")))
        for status, output in outputs:

            def runner(args, timeout):
                if args[0] == "exec" and "python3" in args:
                    return cr.PodmanResult(status, output, "fake probe")
                return normal(args, timeout)

            self.runtime.runner = runner
            result = self.launch(spec)
            self.assert_refused(result, "start_check_failed")
            self.assertTrue(result.cleanup.gone)
        self.assertFalse(any(c[-2:] == ("touch", cr.GATE_FILE) for c in normal.calls))

    @requirements("S20-5")
    def test_inherited_credential_environment_refused_and_switch_off(self):
        for name in (
            "GIT_CONFIG_GLOBAL",
            "GIT_CONFIG_COUNT",
            "GIT_SSH_COMMAND",
            "SSH_AUTH_SOCK",
            "CODEX_HOME",
            "CLAUDE_CONFIG_DIR",
            "XDG_CONFIG_HOME",
            "PATH",
            "LD_PRELOAD",
        ):
            self.assert_refused(
                self.launch(self.secure_spec(environment={name: "/owner/store"})), "invalid_spec"
            )
        self.assertIsNone(container_launch.SETTINGS)

    @requirements("S20-2", "S20-8")
    def test_recipe_floor_and_profile_digest(self):
        recipe = json.loads((REPOSITORY_ROOT.parents[1] / "images/child/recipe.json").read_text())
        self.assertEqual("2.50.1", recipe["git_minimum"])
        self.assertEqual("approved-image-activation-blocked", recipe["status"])
        self.assertEqual(APPROVED_IMAGE, recipe["output_image"])
        self.assertEqual(cr.BUNDLED_SECCOMP_SHA256, hashlib.sha256(PROFILE.read_bytes()).hexdigest())
        self.assertEqual("SCMP_ACT_ERRNO", json.loads(PROFILE.read_bytes())["defaultAction"])

    @requirements("S20-4", "S20-5", "S20-6")
    def test_owned_login_mount_requires_lease_and_is_released_only_when_gone(self):
        from codex_agents.login_store import LoginStore, LoginBusy
        from codex_agents.adapters.codex import CodexAdapter
        from unittest import mock

        owner = Path(self.root) / "owner"
        owner.mkdir()
        store = LoginStore(Path(self.root) / "state", owner_home=owner)
        selected = store.login("codex", "primary")
        self.assert_refused(self.launch(self.secure_spec(login=selected)), "invalid_spec")
        plans = []

        def run(plan):
            plans.append(plan)
            return self.launch(self.secure_spec(login=plan.login))

        lease = store.start(CodexAdapter(), "primary", request={"prompt": "x"}, run=run)
        self.assertTrue(lease.handle.ok, lease.handle)
        args = self.podman.commands("create")[-1]
        self.assertFalse(any(str(selected.path) in arg for arg in args))  # GL-CON-11
        self.assertNotIn(str(owner), str(args))
        with self.assertRaises(LoginBusy):
            store.start(CodexAdapter(), "primary", login=True, run=lambda p: None)
        result = self.runtime.stop(lease.handle.identity.name, grace_seconds=0)
        self.assertTrue(result.gone)
        self.assertFalse(lease.active)
        again = store.start(CodexAdapter(), "primary", login=True, run=lambda p: None)
        again.finish(gone=True)
        for relative in (".codex", ".claude", ".config", ".ssh", ".aws"):
            folder = owner / relative
            folder.mkdir()
            with mock.patch("codex_agents.login_store.Path.home", return_value=owner):
                self.assert_refused(self.launch(self.secure_spec(workspace=str(folder))), "invalid_spec")

    @requirements("S20-1", "S20-2", "S20-4", "S20-6")
    def test_launcher_provider_route_uses_adapter_and_owned_login(self):
        self.assertTrue(
            hasattr(container_launch.ContainerLauncher, "start_provider"), "S20 provider launch route missing"
        )
        import time
        from tests.test_container_launch_journal import fake_launcher, write_intent, deadline_ms
        from codex_agents.login_store import LoginStore
        from codex_agents.adapters.claude import ClaudeAdapter
        from codex_agents.adapters.codex import CodexAdapter

        launcher = fake_launcher(self)
        owner = Path(self.root) / "owner"
        owner.mkdir()
        store = LoginStore(Path(self.root) / "state", owner_home=owner)
        for index, adapter in enumerate((ClaudeAdapter(), CodexAdapter()), 1):
            token = write_intent(launcher)
            bridge_id = "brg_" + str(index) * 32
            self.journal.admitted(token, bridge_id, deadline_ms())
            lease = launcher.start_provider(
                bridge_id,
                adapter,
                store,
                "primary",
                request={"prompt": "hello"},
                workspace=self.workspace,
                run_tag="s20",
                deadline_ns=time.monotonic_ns() + 60_000_000_000,
            )
            if adapter.provider_id == "codex":
                from codex_agents.child_launch import CodexPersonalInstructionsRefused
                with self.assertRaises(CodexPersonalInstructionsRefused):
                    adapter.container_command({"prompt": "hello"})
                home = store.login("codex", "primary").path
                expected = adapter.container_command({"prompt": "hello"}, container_home=home)
            else:
                expected = adapter.container_command({"prompt": "hello"})
            self.assertEqual(expected, tuple(self.podman.commands("create")[-1][-len(expected) :]))
            self.assertEqual("started", self.journal.entry(token)["state"])
            self.assertTrue(lease.active)
            self.assertTrue(launcher.stop(lease.handle))
            self.assertFalse(lease.active)

    @requirements("S20-6", "S20-7")
    def test_refused_start_with_unknown_cleanup_keeps_login_writer(self):
        import time
        from tests.test_container_launch_journal import fake_launcher, write_intent, deadline_ms, BRIDGE
        from codex_agents.login_store import LoginStore, LoginBusy
        from codex_agents.adapters.codex import CodexAdapter

        launcher = fake_launcher(self)
        owner = Path(self.root) / "owner"
        owner.mkdir()
        store = LoginStore(Path(self.root) / "state", owner_home=owner)
        token = write_intent(launcher)
        self.journal.admitted(token, BRIDGE, deadline_ms())
        self.podman.unshare_result = (0, "")
        self.podman.rm_fails = self.podman.stop_does_nothing = True
        with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
            launcher.start_provider(
                BRIDGE,
                CodexAdapter(),
                store,
                "primary",
                request={"prompt": "x"},
                workspace=self.workspace,
                run_tag="s20",
                deadline_ns=time.monotonic_ns() + 60_000_000_000,
            )
        self.assertTrue(caught.exception.login_lease.active)
        with self.assertRaises(LoginBusy):
            store.start(CodexAdapter(), "primary", login=True, run=lambda p: None)
        self.podman.rm_fails = self.podman.stop_does_nothing = False
        self.assertTrue(
            launcher.runtime.stop(self.journal.entry(token)["container_name"], grace_seconds=0).gone
        )
        self.assertFalse(caught.exception.login_lease.active)


class ApprovedImageRecipeTests(RuntimeCase):
    __why_not_scenario__ = "Reads the two recipe copies and drives fake-runtime launches; no real containers."

    def both_copies(self):
        source = REPOSITORY_ROOT.parents[1] / "images/child/recipe.json"
        bundled = Path(cr.__file__).with_name("child-image-recipe.json")
        return source.read_bytes(), bundled.read_bytes()

    @requirements("IMG-1")
    def test_both_recipe_copies_are_identical_and_carry_the_approved_values(self):
        source, bundled = self.both_copies()
        self.assertEqual(source, bundled)
        recipe = json.loads(bundled)
        self.assertEqual(APPROVED_BASE, recipe["base_image"])
        self.assertEqual(APPROVED_IMAGE, recipe["output_image"])
        self.assertEqual(APPROVED_ENV, recipe["environment"])
        self.fake_recipe.clear()
        self.fake_recipe.update(recipe)
        self.assertEqual([], cr.reviewed_image_problems(APPROVED_IMAGE))

    def load_approved_recipe(self):
        self.fake_recipe.clear()
        self.fake_recipe.update(json.loads(self.both_copies()[1]))

    @requirements("IMG-1")
    def test_a_different_reference_still_refuses_before_create(self):
        self.load_approved_recipe()
        digest = APPROVED_IMAGE.rsplit(":", 1)[1]
        # Positive control: the exact approved reference passes the review-gate comparison.
        self.assertEqual([], cr.reviewed_image_problems(APPROVED_IMAGE))
        differs = "the image differs from the reviewed recipe output digest"
        for image in ("localhost/cocolo-child@sha256:" + "0" * 64,  # wrong digest
                      "localhost/cocolo-child:latest",  # tag only
                      "localhost/other@sha256:" + digest):  # same digest, other repository
            with self.subTest(image=image):
                self.assertEqual([differs], cr.reviewed_image_problems(image))
                result = self.launch(self.spec(image=image))
                self.assert_refused(result, "invalid_spec")
                self.assertIn(differs, result.message)
        self.assertFalse(self.podman.commands("create"))

    @requirements("IMG-1")
    def test_effective_environment_uses_the_approved_map(self):
        names = ["container", "HOSTNAME", "HOME"]
        env = ["%s=%s" % item for item in APPROVED_ENV.items()] + ["container=podman", "HOME=/", "HOSTNAME=abc"]
        info = {"HostConfig": {"Init": True}, "Config": {"Hostname": "abc", "Env": env}}
        recipe = json.loads(self.both_copies()[1])
        self.assertEqual(names, recipe["engine_environment"])
        self.fake_recipe.clear()
        self.fake_recipe.update(recipe)
        self.assertEqual([], cr.effective_start_problems(info, {}))
        info["Config"]["Env"][0] = "PATH=/usr/bin:/bin"
        self.assertTrue(cr.effective_start_problems(info, {}))

    @requirements("IMG-1")
    def test_activation_stays_blocked(self):
        self.assertTrue(container_launch.ACTIVATION_BLOCKERS)

    @requirements("IMG-1")
    def test_approved_recipe_and_reference_still_stop_at_activation_before_proxy_or_create(self):
        """Production path: launcher_for with the real ACTIVATION_BLOCKERS refuses before machine, state, runtime,
        proxy or create, even with the approved recipe and the exact approved reference configured."""
        from unittest import mock
        self.load_approved_recipe()
        self.assertEqual([], cr.reviewed_image_problems(APPROVED_IMAGE))
        config = container_launch.ContainerLaunchConfig(APPROVED_IMAGE, "profile")
        self.assertIn("reviewed_image", dict(container_launch.ACTIVATION_BLOCKERS))
        with mock.patch.object(container_launch, "SETTINGS", config), \
                mock.patch.object(container_launch, "machine_for") as machine, \
                mock.patch.object(container_launch, "runtime_for") as runtime, \
                mock.patch.object(container_launch, "networks_for_runtime") as networks:
            with self.assertRaisesRegex(container_launch.ContainerLaunchRefused, "S26 activation refused") as caught:
                container_launch.launcher_for("project", object(), runtime_options={"runner": self.podman})
            self.assertIn("reviewed child image digest has not been approved", str(caught.exception))
            machine.assert_not_called()
            runtime.assert_not_called()
            networks.assert_not_called()
        self.assertEqual([], self.podman.calls)
