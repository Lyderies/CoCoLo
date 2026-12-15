from __future__ import annotations

import hashlib
import os
import pwd
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from setup_fixture_state import fixture_spawn_guard_state, guard_state_at, prepared_account_home, under_fixture_guard_state  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "setup.sh"

# Retired by mapping when setup.sh became a launcher for the Python wizard (S5, 2026-11-19): these read
# setup.sh's bash source; each property is now checked on the wizard's source in
# tests/test_setup_wizard_source.py. SetupScriptTests.<name> -> WizardSourceTests.<name>:
#   test_commands_and_commit_screens_say_what_the_rule_and_commit_do
#   test_every_git_call_uses_the_trusted_binary_with_helpers_off
#   test_every_git_call_with_paths_is_literal
#   test_every_python_the_wizard_starts_is_isolated
#   test_header_and_welcome_name_the_product
#   test_provider_clients_are_never_run_by_name
#   test_wizard_messages_for_the_polished_screens
# tests/test_setup_progress.py (bash run_cmd and terminal_width) -> tests/test_setup_wizard_progress.py.
ORCHESTRATION = ROOT / "packages" / "codex-agents" / "native-package" / ".codex" / "orchestration"
POLICY = ORCHESTRATION / "config" / "routing-policy.json"

# Constructs that bash 3.2 (macOS) does not support.
FORBIDDEN = {
    "associative array": r"(declare|local|typeset)\s+-[a-zA-Z]*A\b",
    "case-conversion expansion": r"\$\{[A-Za-z_][A-Za-z_0-9]*(,,|\^\^|,|\^)\}",
    "mapfile": r"\bmapfile\b",
    "readarray": r"\breadarray\b",
    "read -i": r"\bread\b[^\n]*\s-[a-zA-Z]*i\s",
    "fractional read timeout": r"\bread\b[^\n]*-t\s+0?\.\d",
    "&>> redirect": r"&>>",
    "negative substring offset": r"\$\{[A-Za-z_]+:\s+-\d",
    "coproc": r"\bcoproc\b",
    "|& pipe": r"\|&",
}

VALIDATE = (
    "import json, sys, tempfile\n"
    "from pathlib import Path\n"
    "from codex_agents.routing import load_policy, validate_provider_routing\n"
    "raw = sys.stdin.buffer.read()\n"
    "policy = load_policy(Path(sys.argv[1]))\n"
    "with tempfile.TemporaryDirectory() as directory:\n"
    "    config = validate_provider_routing(Path(directory), raw, policy)\n"
    "print(json.dumps(config, sort_keys=True))\n"
)


TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789SECRETTOKEN"


def interpreter_trusted() -> bool:
    """Whether the Codex rule may name this Python (CI toolcaches can be world-writable)."""

    completed = subprocess.run(
        [sys.executable, "-B", "-c",
         "import sys; sys.path.insert(0, sys.argv[1]);"
         "from codex_agents.host_commands import interpreter_path; interpreter_path()",
         str(ORCHESTRATION)],
        capture_output=True, stdin=subprocess.DEVNULL, check=False,
    )
    return completed.returncode == 0


TRUSTED_PYTHON = interpreter_trusted()
SCRATCH_CONTAINER = "agent-orchestration-owner"
FAKE_RULE = '"""A stand-in for the CLI\'s host-command and install-codex-rule replies (FAKE_RULE)."""\nimport hashlib, json, os, sys\nfrom pathlib import Path\nargs = sys.argv[1:]\nwith open(os.environ["FAKE_RULE_LOG"], "a") as log:\n    log.write(" ".join(args) + "\\n")\ncommand = next(item for item in args if item in ("host-command", "install-codex-rule"))\nroot = Path(os.path.realpath(args[args.index("--project-root") + 1]))\ndigest = hashlib.sha256(str(root).encode()).hexdigest()[:12]\nhome = Path(os.environ["HOME"]) / ".codex"\nrule = str(home / "rules" / f"agent-orchestration-{digest}.rules")\ncopy = str(home / "agent-orchestration" / digest / ("0" * 64))\nstatus = os.environ["FAKE_RULE"]\nif command == "host-command":\n    report = {"ready": status == "installed", "codex_rule": status, "rule_file": rule, "runtime_copy": copy}\nelif "--print" in args:\n    report = {"ready": True, "rule_file": rule, "runtime_copy": copy,\n              "rule_text": \'prefix_rule(pattern = ["python3"], decision = "allow")\\n\'}\nelse:\n    report = {"ready": True, "codex_rule": "replaced" if "--replace" in args else "created",\n              "rule_file": rule, "runtime_copy": copy, "runtime_copy_status": "created"}\nprint(json.dumps(report))\n'
ACCOUNT_HOME = Path(os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir))
# The real learning state the runtime would use without XDG_STATE_HOME; no test may create it.
REAL_STATE = ACCOUNT_HOME / ".local" / "state" / "codex-agents"
REAL_STATE_EXISTED = os.path.lexists(REAL_STATE)
# Runs attest.py's real client-status, as setup.sh asks for it, with the runtime's trusted
# search path pointed at the test's fake clients (FAKE_CLIENT_DIRS) instead of the system's.
CLIENT_TOOL = (
    '"""Runs attest.py client-status with the client search path set to FAKE_CLIENT_DIRS."""\n'
    "import importlib.util, os, sys\n"
    "args = sys.argv[1:]\n"
    "index = next(i for i, arg in enumerate(args) if arg.endswith('/scripts/attest.py'))\n"
    "spec = importlib.util.spec_from_file_location('agent_orchestration_attest', args[index])\n"
    "module = importlib.util.module_from_spec(spec)\n"
    "spec.loader.exec_module(module)\n"
    "providers = module.clone_module('providers')\n"
    "providers.TRUSTED_SEARCH_DIRECTORIES = tuple(os.environ['FAKE_CLIENT_DIRS'].split(':'))\n"
    "from pathlib import Path\n"
    "original_resolve = providers.resolve_client\n"
    "def guarded_resolve(*args, **kwargs):\n"
    "    result = original_resolve(*args, **kwargs)\n"
    "    assert any(Path(result[0]).resolve().is_relative_to(Path(p).resolve()) for p in providers.TRUSTED_SEARCH_DIRECTORIES), 'real provider executable resolved by wizard test'\n"
    "    return result\n"
    "providers.resolve_client = guarded_resolve\n"
    "sys.exit(module.owner_tool(args[index + 1:]))\n"
)
# Basic tools the wizard calls before (and after) its own checks. A planted copy of any of
# them, or of the clients, earlier on PATH must never run.
PLANTED_TOOLS = ("bash", "env", "uname", "id", "dirname", "basename", "readlink", "sed", "tput", "stty",
                 "fold", "mktemp", "cat", "tr", "cut", "grep", "sleep", "mkdir", "rm", "mv", "chmod",
                 "getconf", "git", "codex", "claude")


def plant_tools(folder: Path, marker: Path) -> None:
    """Fill `folder` with stand-ins for PLANTED_TOOLS that record that they ran."""

    folder.mkdir(parents=True, exist_ok=True)
    for name in PLANTED_TOOLS:
        (folder / name).write_text(f'#!/bin/sh\necho {name} >> "{marker}"\nexit 1\n')
        (folder / name).chmod(0o755)


def _host_paths():
    import importlib.util
    spec = importlib.util.spec_from_file_location("setup_tests_host_paths",
                                                  ORCHESTRATION / "codex_agents" / "host_paths.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HOST_PATHS = _host_paths()


def _rule_may_name(python: str) -> bool:
    """Whether the runtime's interpreter_path accepts `python` (what host-command checks)."""

    completed = subprocess.run(
        [python, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", "-c",
         "import sys; sys.path.insert(0, sys.argv[1]);"
         "from codex_agents.host_commands import interpreter_path; interpreter_path()",
         str(ORCHESTRATION)],
        capture_output=True, stdin=subprocess.DEVNULL, check=False)
    return completed.returncode == 0


def trusted_interpreter() -> tuple[str | None, bool]:
    """A Python 3.14+ the wizard will run: in one of the runtime's trusted installation folders
    and not macOS's /usr/bin shim. CI's toolcache Python is not, so another is looked for. One
    the Codex rule may also name is preferred; the second value says whether it can."""

    candidates = [os.environ.get("COCOLO_TEST_PYTHON", ""), sys.executable, "/opt/homebrew/bin/python3", "/usr/local/bin/python3",
                  "/Library/Frameworks/Python.framework/Versions/Current/bin/python3", "/usr/bin/python3"]
    usable = []
    for candidate in candidates:
        real = os.path.realpath(candidate)
        if real in usable or not os.path.isfile(real) or (
                sys.platform == "darwin" and os.path.dirname(real) == "/usr/bin"):
            continue
        if HOST_PATHS.install_location_problem(Path(real)) is not None:
            continue
        version = subprocess.run([real, "-I", "-c", "import sys; sys.exit(sys.version_info < (3, 14))"],
                                 capture_output=True, check=False)
        if version.returncode == 0:
            usable.append(real)
    for real in usable:
        if _rule_may_name(real):
            return real, True
    return (usable[0], False) if usable else (None, False)


TRUSTED_PY, RULE_MAY_NAME_TRUSTED_PY = trusted_interpreter()
if TRUSTED_PY and TRUSTED_PY != os.path.realpath(sys.executable):
    # Every setup.sh this process starts finds that interpreter first on PATH.
    _SHIM = Path(tempfile.mkdtemp(prefix="setup-tests-python-"))
    (_SHIM / "python3").symlink_to(TRUSTED_PY)
    os.environ["PATH"] = f"{_SHIM}{os.pathsep}{os.environ['PATH']}"


def account_home_folder(test: unittest.TestCase) -> Path:
    """A fresh folder inside a hidden top-level folder of the account's home, which the
    runtime's rule trusts for installed programs; removed after the test."""

    parent = ACCOUNT_HOME / ".cache" / "agent-orch-tests"
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=parent))
    test.addCleanup(shutil.rmtree, folder, True)
    return folder


def trusted_git() -> str:
    """The git binary setup.sh trusts (never the PATH one)."""

    return subprocess.run(["bash", str(SETUP), "--print-git"], capture_output=True, text=True,
                          check=True).stdout.strip()


def outside_temporary_folders() -> Path | None:
    """An existing folder outside every temporary root: the wizard's private working folder
    and its trusted Python may not live in one."""

    candidates = []
    if sys.platform == "darwin":
        candidates.append(subprocess.run(["/usr/bin/getconf", "DARWIN_USER_CACHE_DIR"], capture_output=True,
                                         text=True, check=False).stdout.strip())
    candidates += [os.environ.get("XDG_RUNTIME_DIR") or "", str(ROOT)]
    temporary = [Path(os.path.realpath(path)) for path in
                 ("/tmp", "/var/tmp", tempfile.gettempdir(), os.environ.get("TMPDIR") or "/tmp")]
    for candidate in candidates:
        real = Path(os.path.realpath(candidate)) if candidate else None
        if real and real.is_dir() and not any(real == root or root in real.parents for root in temporary):
            return real
    return None
NEEDS_TRUSTED_PYTHON = unittest.skipUnless(
    TRUSTED_PYTHON, "this machine's Python cannot be named by the Codex rule"
)


def write_routing(project: Path, codex: str = "on", claude: str = "on",
                  models: str = "claude-opus-5-5", bridge: str = "off") -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SETUP), "--write-provider-routing", str(project), codex, claude, models, bridge],
        capture_output=True, text=True, stdin=subprocess.DEVNULL,
    )


def routing(*choices: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SETUP), "--print-provider-routing", *choices],
        capture_output=True, text=True, stdin=subprocess.DEVNULL,
    )


class SetupScriptTests(unittest.TestCase):
    def test_syntax(self) -> None:
        for shell in ("bash", "/bin/bash"):
            if shutil.which(shell) or Path(shell).exists():
                result = subprocess.run([shell, "-n", str(SETUP)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_bash_4_constructs(self) -> None:
        lines = SETUP.read_text(encoding="utf-8").splitlines()
        for name, pattern in FORBIDDEN.items():
            for number, line in enumerate(lines, 1):
                if line.lstrip().startswith("#"):
                    continue
                with self.subTest(construct=name, line=number):
                    self.assertIsNone(re.search(pattern, line), f"{name}: {line.strip()}")

    @unittest.skipUnless(shutil.which("shellcheck"), "shellcheck is not installed")
    def test_shellcheck(self) -> None:
        result = subprocess.run(
            ["shellcheck", "-S", "warning", "-e", "SC2034,SC2155,SC2162,SC2206,SC2207,SC2178",
             str(SETUP)],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_leading_home_markers_are_expanded(self) -> None:
        home = "/Users/<you>"
        cases = {
            "~": home,
            "~/Code/app": f"{home}/Code/app",
            "~/my app": f"{home}/my app",
            "$HOME": home,
            "$HOME/Code/app": f"{home}/Code/app",
            "${HOME}/Code/app": f"{home}/Code/app",
            "  ~/Code/app  ": f"{home}/Code/app",
            "'~/Code/app'": f"{home}/Code/app",
            '"$HOME/Code/app"': f"{home}/Code/app",
            # Left alone: absolute and relative paths, other users, a ~ that is not leading.
            "/Code/app": "/Code/app",
            "Code/app": "Code/app",
            "~other/Code": "~other/Code",
            "/a/~/b": "/a/~/b",
            "$HOMEWORK/x": "$HOMEWORK/x",
        }
        for shell in ("bash", "/bin/bash"):
            if not (shutil.which(shell) or Path(shell).exists()):
                continue
            for value, expected in cases.items():
                with self.subTest(shell=shell, value=value):
                    result = subprocess.run(
                        [shell, str(SETUP), "--print-expanded-path", value],
                        capture_output=True, text=True, stdin=subprocess.DEVNULL,
                        env=dict(os.environ, HOME=home))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, expected + "\n")

    def codex_hint(self, wanted: str, ready: str, profile: str | None) -> list[str]:
        with tempfile.TemporaryDirectory() as directory:
            if profile is not None:
                (Path(directory) / "orchestrator.config.toml").write_text(profile)
            result = subprocess.run(
                ["bash", str(SETUP), "--print-codex-hint", wanted, ready],
                capture_output=True, text=True, stdin=subprocess.DEVNULL,
                env=dict(os.environ, CODEX_HOME=directory))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(TOKEN, result.stdout)
        return result.stdout.splitlines()

    def test_codex_hint_follows_the_profile_network_setting(self) -> None:
        secret = f"# {TOKEN}\nmodel = \"x\"\n"
        enabled = (
            secret + "sandbox_mode = \"workspace-write\"\n\n"
            "[other]\nnetwork_access = false\n\n"
            "[sandbox_workspace_write]  # allow network\nnetwork_access   =   true # yes\n")
        # A differing but network-enabled profile (the owner's case) is recommended.
        for wanted, ready in (("1", "0"), ("0", "0"), ("1", "1")):
            with self.subTest(wanted=wanted, ready=ready):
                self.assertEqual(self.codex_hint(wanted, ready, enabled)[0], "codex -p orchestrator")
        for name, profile in {
            "network off": secret + "[sandbox_workspace_write]\nnetwork_access = false\n",
            "setting in another table": secret + "[other]\nnetwork_access = true\n",
            "setting before any table": "network_access = true\n",
            "last assignment wins": "[sandbox_workspace_write]\nnetwork_access = true\nnetwork_access = false\n",
            "commented out": "[sandbox_workspace_write]\n# network_access = true\n",
        }.items():
            with self.subTest(profile=name):
                lines = self.codex_hint("1", "0", profile)
                self.assertEqual(lines[0], "codex")
                self.assertIn("network_access = true", lines[1])
        missing = self.codex_hint("1", "0", None)
        self.assertEqual(missing[0], "codex")
        self.assertIn("missing", missing[1])
        not_wanted = self.codex_hint("0", "0", None)
        self.assertEqual(not_wanted[0], "codex")
        self.assertIn("not chosen", not_wanted[1])
        self.assertEqual(self.codex_hint("1", "1", None)[0], "codex -p orchestrator")

    def test_codex_hint_ignores_a_symlinked_profile(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            real = base / "real.toml"
            real.write_text("[sandbox_workspace_write]\nnetwork_access = true\n")
            home = base / "codex"
            home.mkdir()
            (home / "orchestrator.config.toml").symlink_to(real)
            result = subprocess.run(
                ["bash", str(SETUP), "--print-codex-hint", "1", "0"], capture_output=True, text=True,
                stdin=subprocess.DEVNULL, env=dict(os.environ, CODEX_HOME=str(home)))
        self.assertEqual(result.stdout.splitlines()[0], "codex")

    def test_codex_hint_refuses_a_symlinked_codex_home(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(os.path.realpath(directory))
            real = base / "real"
            real.mkdir()
            (real / "orchestrator.config.toml").write_text(
                "[sandbox_workspace_write]\nnetwork_access = true\n")
            link = base / "link"
            link.symlink_to(real)
            for home, expected in ((real, "codex -p orchestrator"), (link, "codex")):
                with self.subTest(home=home.name):
                    result = subprocess.run(
                        ["bash", str(SETUP), "--print-codex-hint", "1", "0"], capture_output=True,
                        text=True, stdin=subprocess.DEVNULL, env=dict(os.environ, CODEX_HOME=str(home)))
                    self.assertEqual(result.stdout.splitlines()[0], expected)
            # A symlink in the middle of the path is refused as well.
            (base / "outer").mkdir()
            (base / "outer" / "inner").symlink_to(real)
            result = subprocess.run(
                ["bash", str(SETUP), "--print-codex-hint", "1", "0"], capture_output=True, text=True,
                stdin=subprocess.DEVNULL,
                env=dict(os.environ, CODEX_HOME=str(base / "outer" / "inner")))
            self.assertEqual(result.stdout.splitlines()[0], "codex")

    def test_codex_hint_does_not_hang_on_a_fifo_profile(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(os.path.realpath(directory))
            os.mkfifo(base / "orchestrator.config.toml")
            started = time.time()
            result = subprocess.run(
                ["bash", str(SETUP), "--print-codex-hint", "1", "0"], capture_output=True, text=True,
                stdin=subprocess.DEVNULL, env=dict(os.environ, CODEX_HOME=str(base)), timeout=20)
            self.assertLess(time.time() - started, 15)
        self.assertEqual(result.stdout.splitlines()[0], "codex")

    def test_codex_primary_follows_the_provider_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)

            def primary(path: Path) -> str:
                result = subprocess.run(
                    ["bash", str(SETUP), "--print-codex-primary", str(path)],
                    capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout.strip()

            # Without the file only Codex is enabled, so a Codex session may orchestrate.
            self.assertEqual(primary(base / "absent.json"), "yes")
            for choices, expected in (
                (("on", "off", "-", "off"), "yes"),
                (("off", "on", "claude-opus-5-5", "on"), "yes"),
                (("on", "on", "claude-opus-5-5", "off"), "yes"),
                (("off", "on", "claude-opus-5-5", "off"), "no"),
            ):
                with self.subTest(choices=choices):
                    path = base / ("-".join(choices) + ".json")
                    path.write_text(routing(*choices).stdout)
                    self.assertEqual(primary(path), expected)
            (base / "broken.json").write_text("{")
            self.assertEqual(primary(base / "broken.json"), "no")
            (base / "linked.json").symlink_to(base / "on-off---off.json")
            self.assertEqual(primary(base / "linked.json"), "no")
            os.mkfifo(base / "fifo.json")
            self.assertEqual(primary(base / "fifo.json"), "no")

    def private_owner_state(self, directory: str, env: dict) -> dict:
        """A test about summary listing, not fresh accounts: give it its own temporary HOME holding a prepared private
        owner state (made the way the install choice makes it), so it never reads or needs the developer's account."""
        home = Path(os.path.realpath(directory)) / "listing-home"
        home.mkdir(mode=0o700)
        env = dict(env, HOME=str(home), XDG_STATE_HOME=str(home / ".local" / "state"))
        project = Path(directory) / "state-project"
        project.mkdir()
        subprocess.run(["git", "init", "-q", str(project)], check=True, env=env)
        done = self.wizard(env, project, "choose")
        self.assertEqual(done.returncode, 0, done.stderr)
        return env

    def test_uncommitted_summary_keeps_rename_source_names_whole(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = self.git_project(directory)
            env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null",
                       GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                       GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
            env = self.private_owner_state(directory, env)
            (project / ".codex").mkdir()
            old = project / ".codex" / "old name .txt"
            old.write_text("same content for rename detection\n" * 5)
            git = ["git", "-C", str(project)]
            subprocess.run(git + ["add", "-A"], check=True, env=env)
            subprocess.run(git + ["commit", "-qm", "i"], check=True, env=env)
            subprocess.run(git + ["mv", ".codex/old name .txt", ".codex/new name.txt"], check=True, env=env)
            (project / ".codex" / "extra").write_text("x")
            result = subprocess.run(["bash", str(SETUP), "--print-uncommitted", str(project)],
                                    capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        # Found with plumbing: a rename is its new and its old name, each kept whole.
        self.assertEqual(lines, [".codex/extra", ".codex/new name.txt", ".codex/old name .txt"])

    def helper(self, *args: str, stdin: bytes = b"", env: dict | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(SETUP), "--helper", *args], input=stdin, capture_output=True,
                              env=dict(os.environ, **(env or {})))

    def planned_project(self, directory: str, obsolete: str) -> tuple[Path, Path]:
        import json
        project = Path(directory) / "project"
        (project / ".codex" / "orchestration").mkdir(parents=True)
        (project / ".codex" / "orchestration" / "install-manifest.json").write_text(
            json.dumps({"files": {obsolete: "0" * 64}}))
        preview = Path(directory) / "preview.json"
        preview.write_text(json.dumps({"codex": {"files": []}}))
        return project, preview

    def test_unsafe_file_names_are_refused_before_any_plan_text_exists(self) -> None:
        bundle = str(ORCHESTRATION.parents[1])
        names = {
            "newline injection": ".codex/old\nREMOVE private.txt",
            "carriage return": ".codex/old\rx",
            "tab": ".codex/old\tx",
            "escape sequence": ".codex/old\x1b[2Jx",
            "trailing space": ".codex/old ",
            "leading space": " .codex/old",
            "lone surrogate (invalid UTF-8)": ".codex/old\udcff",
            "parent traversal": ".codex/../../x",
            "absolute": "/etc/passwd",
        }
        for label, name in names.items():
            with self.subTest(name=label), tempfile.TemporaryDirectory() as directory:
                project, preview = self.planned_project(directory, name)
                plan = self.helper("plan", str(preview), str(project), bundle)
                self.assertEqual(plan.returncode, 0, plan.stderr)
                lines = plan.stdout.decode().splitlines()
                self.assertEqual(lines, ["UNSAFE"])
                paths = self.helper("planpaths", str(preview), str(project), bundle)
                self.assertEqual(paths.returncode, 3)
                self.assertEqual(paths.stdout, b"")

    def test_names_are_never_stripped_and_travel_nul_delimited(self) -> None:
        bundle = str(ORCHESTRATION.parents[1])
        with tempfile.TemporaryDirectory() as directory:
            project, preview = self.planned_project(directory, ".codex/my file (1).txt")
            result = self.helper("planpaths", str(preview), str(project), bundle)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, b".codex/my file (1).txt\0")

    def git_project(self, directory: str, quote_path: bool = False) -> Path:
        project = Path(directory) / "project"
        project.mkdir()
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
        subprocess.run(["git", "init", "-q", str(project)], check=True, env=env)
        subprocess.run(["git", "-C", str(project), "config", "core.quotePath", str(quote_path).lower()],
                       check=True, env=env)
        return project

    NOT_SET_UP = "(not checked: CoCoLo is not set up on this account yet)"
    WIZARD_SNIPPET = (
        "import sys\n"
        "sys.path.append(sys.argv[1])\n"
        "from setup_wizard import effects, inproc\n"
        "if sys.argv[3] == 'choose':\n"
        "    inproc.prepare_fresh_owner_state()\n"
        "why = []\n"
        "found = effects.git_changes(sys.argv[2], ['.codex'], why)\n"
        "print(repr(found), '|'.join(why))\n")

    def fresh_account(self, directory: str, history_witness: bool = False):
        """An account with no owner state at all (even ~/.local is absent), a project with one change, and the
        environment for it. D1711: the read-only summary paths must leave this home untouched."""
        home = Path(os.path.realpath(directory)) / "home"
        home.mkdir(mode=0o700)
        state = home / ".local" / "state"
        if history_witness:
            state.mkdir(parents=True, mode=0o700)
            witness = state / ".codex-agents-git-admission-history"
            witness.mkdir(mode=0o700)
            (witness / "git-admissions.json").write_text('{"version": 1, "workspaces": {}}\n')
            (witness / "git-admissions.json").chmod(0o600)
            for folder in (home / ".local", state):
                folder.chmod(0o700)
        project = self.git_project(directory)
        (project / ".codex").mkdir()
        (project / ".codex" / "extra").write_text("x")
        env = dict(os.environ, HOME=str(home), XDG_STATE_HOME=str(state),
                   GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
        return home, project, env

    @staticmethod
    def home_tree(home: Path) -> dict:
        return {str(path.relative_to(home)): oct(path.lstat().st_mode & 0o777) for path in sorted(home.rglob("*"))}

    def wizard(self, env: dict, project: Path, step: str):
        return subprocess.run([sys.executable, "-I", "-B", "-c", self.WIZARD_SNIPPET, str(ROOT / "scripts"),
                               str(project), step], capture_output=True, text=True, env=env)

    def test_fresh_account_preview_leaves_the_home_unchanged_and_says_why(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home, project, env = self.fresh_account(directory)
            result = subprocess.run(["bash", str(SETUP), "--print-uncommitted", str(project)],
                                    capture_output=True, text=True, env=env)
            tree = self.home_tree(home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [self.NOT_SET_UP])
        self.assertEqual(tree, {})

    def test_fresh_account_wizard_read_leaves_the_home_unchanged_and_answers_none(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home, project, env = self.fresh_account(directory)
            result = self.wizard(env, project, "preview")
            tree = self.home_tree(home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "None " + self.NOT_SET_UP[len("(not checked: "):-1])
        self.assertEqual(tree, {})

    def test_fresh_account_owner_git_changes_leaves_the_home_unchanged_and_says_why(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            from setup_wizard import effects
        finally:
            sys.path.remove(str(ROOT / "scripts"))
        with tempfile.TemporaryDirectory() as directory:
            home, project, env = self.fresh_account(directory)
            result = subprocess.run([sys.executable, "-I", "-B", "-c", effects.OWNER_GIT,
                                     str(ROOT / "scripts" / "install.py"), "changes", str(project)],
                                    capture_output=True, text=True, env=env)
            tree = self.home_tree(home)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr.strip(), self.NOT_SET_UP)
        self.assertEqual(tree, {})

    def test_fresh_account_install_choice_creates_the_private_state_then_changes_are_listed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home, project, env = self.fresh_account(directory)
            result = self.wizard(env, project, "choose")
            tree = self.home_tree(home)
            listed = subprocess.run(["bash", str(SETUP), "--print-uncommitted", str(project)],
                                    capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "['.codex/extra']")
        self.assertEqual(tree, {".local": "0o700", ".local/state": "0o700", ".local/state/codex-agents": "0o700"})
        self.assertEqual(listed.stdout.splitlines(), [".codex/extra"])

    ENTRY_SNIPPET = (
        "import sys\n"
        "from types import SimpleNamespace\n"
        "sys.path.append(sys.argv[1])\n"
        "from setup_wizard import flow\n"
        "answers = [int(item) for item in sys.argv[2].split(',')]\n"
        "terminal = SimpleNamespace(step=0, step_log=[], confirms_preview=False, screen_reset=lambda: None,\n"
        "                           body=lambda *a, **k: None, menu=lambda *a, **k: answers.pop(0))\n"
        "wizard = flow.Wizard.__new__(flow.Wizard)\n"
        "wizard.update = False\n"
        "wizard.answers = None\n"
        "wizard.straight = False\n"
        "wizard.t = terminal\n"
        "wizard.entry_install_intent = wizard.entry_setup = False\n"
        "try:\n"
        "    wizard.fresh_entry_choice()\n"
        "    print('CHOSEN', wizard.entry_install_intent)\n"
        "except flow.Stop as stop:\n"
        "    print('STOPPED', stop.code)\n")

    def test_the_wizards_entry_choice_prepares_the_state_only_when_install_is_chosen(self) -> None:
        private = {".local": "0o700", ".local/state": "0o700", ".local/state/codex-agents": "0o700"}
        cases = {"quit": ("2", "STOPPED 0", {}), "configure then skip the install": ("1,1", "STOPPED 0", {}),
                 "set up": ("0", "CHOSEN True", private), "configure then install now": ("1,0", "CHOSEN True", private)}
        for label, (menu, printed, tree) in cases.items():
            with self.subTest(choice=label), tempfile.TemporaryDirectory() as directory:
                home, _project, env = self.fresh_account(directory)
                result = subprocess.run([sys.executable, "-I", "-B", "-c", self.ENTRY_SNIPPET, str(ROOT / "scripts"), menu],
                                        capture_output=True, text=True, env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), printed)
                self.assertEqual(self.home_tree(home), tree)

    def test_the_installer_prepares_the_state_only_on_apply(self) -> None:
        install = str(ROOT / "scripts" / "install.py")
        with tempfile.TemporaryDirectory() as directory:
            home, project, env = self.fresh_account(directory)
            preview = subprocess.run([sys.executable, "-I", "-B", install, "install", "--target", str(project)],
                                     capture_output=True, text=True, env=env)
            after_preview = self.home_tree(home)
            subprocess.run([sys.executable, "-I", "-B", install, "install", "--target", str(project), "--apply"],
                           capture_output=True, text=True, env=env)
            after_apply = self.home_tree(home)
        self.assertEqual(after_preview, {})
        self.assertIn("Run ./setup.sh first to create your private folder", preview.stdout + preview.stderr)
        for folder in (".local", ".local/state", ".local/state/codex-agents"):
            self.assertEqual(after_apply.get(folder), "0o700", folder)

    def test_a_refusal_other_than_never_set_up_still_reaches_the_user_from_both_reads(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            from setup_wizard import effects
        finally:
            sys.path.remove(str(ROOT / "scripts"))
        for case in ("lost witness", "unsafe ancestor"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as directory:
                home, project, env = self.fresh_account(directory, history_witness=case == "lost witness")
                if case == "unsafe ancestor":
                    (home / ".local").mkdir(mode=0o700)
                    (home / ".local").chmod(0o775)
                before = self.home_tree(home)
                wizard = self.wizard(env, project, "preview")
                tool = subprocess.run([sys.executable, "-I", "-B", "-c", effects.OWNER_GIT,
                                       str(ROOT / "scripts" / "install.py"), "changes", str(project)],
                                      capture_output=True, text=True, env=env)
                after = self.home_tree(home)
            self.assertEqual(wizard.returncode, 0, wizard.stderr)
            found, _separator, reason = wizard.stdout.strip().partition(" ")
            self.assertEqual(found, "None")
            self.assertTrue(reason and "not set up" not in reason, wizard.stdout)
            self.assertEqual(tool.returncode, 2)
            self.assertEqual(tool.stdout, "")
            self.assertTrue(tool.stderr.strip() and "not set up" not in tool.stderr, tool.stderr)
            self.assertEqual(before, after)

    def test_uncommitted_summary_still_refuses_when_primary_history_was_lost(self) -> None:
        for step in ("preview", "choose"):
            with self.subTest(step=step), tempfile.TemporaryDirectory() as directory:
                home, project, env = self.fresh_account(directory, history_witness=True)
                if step == "preview":
                    result = subprocess.run(["bash", str(SETUP), "--print-uncommitted", str(project)],
                                            capture_output=True, text=True, env=env)
                    self.assertEqual(result.stdout.splitlines(), ["(not checked: Git could not read the project)"])
                else:
                    result = self.wizard(env, project, "choose")
                    self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(".local/state/codex-agents", self.home_tree(home))

    def test_commit_paths_are_literal_and_a_bad_list_fails_closed(self) -> None:
        import json
        with tempfile.TemporaryDirectory() as directory:
            project = self.git_project(directory)
            codex = project / ".codex"
            codex.mkdir()
            (codex / "local-other").write_text("x")
            (codex / "ok").write_text("x")
            git = ["git", "-C", str(project)]
            env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
            subprocess.run(git + ["add", "-A"], check=True, env=env)
            apply = Path(directory) / "apply.json"
            apply.write_text(json.dumps({"codex": {"project_configuration": {}}, "claude": {"changed_paths": []}}))
            plan = Path(directory) / "plan.nul"
            # `.codex/local*` is only a wildcard to Git, never a file here: it must not match local-other.
            plan.write_bytes(b".codex/local*\0.codex/ok\0")
            result = self.helper("paths", str(apply), str(project), str(plan), trusted_git())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, b".codex/ok\0")
            # Invalid UTF-8 in the plan fails closed with no output (core.quotePath=false).
            try:  # macOS file systems refuse invalid UTF-8 names; Linux accepts them.
                (codex / os.fsdecode(b"bad\xff")).write_text("x")
            except OSError:
                pass
            plan.write_bytes(b".codex/ok\0.codex/bad\xff\0")
            result = self.helper("paths", str(apply), str(project), str(plan), trusted_git())
            self.assertEqual(result.returncode, 3)
            self.assertEqual(result.stdout, b"")
            # A missing plan file fails closed too.
            result = self.helper("paths", str(apply), str(project), str(Path(directory) / "missing"), trusted_git())
            self.assertEqual(result.returncode, 3)
            self.assertEqual(result.stdout, b"")
            # A tracked file with an invalid-UTF-8 name does not break a valid list.
            subprocess.run(git + ["add", "-A"], check=True, env=env)
            plan.write_bytes(b".codex/ok\0")
            result = self.helper("paths", str(apply), str(project), str(plan), trusted_git())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, b".codex/ok\0")

    def test_the_helper_pattern_matches_the_installer(self) -> None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("install_for_pattern", ROOT / "scripts" / "install.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        pattern = re.search(r"^GIT_HELPER_KEYS='(.*)'$", SETUP.read_text(encoding="utf-8"), re.M).group(1)
        self.assertEqual(pattern, module.GIT_HELPER_KEYS)

    def test_the_trusted_git_is_never_the_path_one(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            stubs = Path(directory)
            (stubs / "git").write_text("#!/bin/sh\necho planted\n")
            (stubs / "git").chmod(0o755)
            found = subprocess.run(["bash", str(SETUP), "--print-git"], capture_output=True, text=True,
                                   env=dict(os.environ, PATH=f"{stubs}:{os.environ['PATH']}")).stdout.strip()
        self.assertNotEqual(found, str(stubs / "git"))
        if found != "none":
            self.assertTrue(os.path.isabs(found))
            if sys.platform == "darwin":
                self.assertNotEqual(os.path.dirname(found), "/usr/bin")  # the xcrun shim

    def test_the_shell_and_basic_tools_never_come_from_an_earlier_path_entry(self) -> None:
        self.assertTrue(SETUP.read_text(encoding="utf-8").startswith("#!/bin/bash\n"))
        expected = subprocess.run([str(SETUP), "--print-python"], capture_output=True, text=True,
                                  check=True).stdout
        self.assertNotIn("refused", expected)
        with tempfile.TemporaryDirectory() as directory:
            planted, marker = Path(directory) / "work" / "tools" / "bin", Path(directory) / "ran"
            plant_tools(planted, marker)
            env = dict(os.environ, PATH=f"{planted}:{os.environ['PATH']}")
            for hook in (["--print-python"], ["--print-git"], ["--print-expanded-path", "~/x"],
                         ["--print-uncommitted", directory]):
                with self.subTest(hook=hook[0]):
                    result = subprocess.run([str(SETUP), *hook], capture_output=True, text=True, env=env)
                    self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(subprocess.run([str(SETUP), "--print-python"], capture_output=True, text=True,
                                            env=env).stdout, expected)
            self.assertFalse(marker.exists(), marker.read_text() if marker.exists() else "")

    def test_helper_programs_in_the_repository_stop_porcelain_git(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = self.git_project(directory)
            marker = Path(directory) / "filter-ran"
            script = Path(directory) / "filter.sh"
            script.write_text(f"#!/bin/sh\ntouch '{marker}'\ncat\n")
            script.chmod(0o755)
            env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
            run = lambda *args: subprocess.run(["bash", str(SETUP), *args], capture_output=True, env=env)  # noqa: E731
            self.assertEqual(run("--print-git-helpers", str(project)).stdout.strip(), b"none")
            subprocess.run(["git", "-C", str(project), "config", "filter.planted.clean", str(script)],
                           check=True, env=env)
            (project / ".git" / "info").mkdir(exist_ok=True)
            (project / ".git" / "info" / "attributes").write_text("* filter=planted\n")
            (project / ".codex").mkdir()
            (project / ".codex" / "a").write_text("x")
            self.assertIn(b"filter.planted.clean", run("--print-git-helpers", str(project)).stdout)
            # Status is never run: every candidate counts as changed, the ignored query fails.
            self.assertEqual(run("--print-changed-paths", str(project), ".codex/a").stdout, b".codex/a\0")
            self.assertEqual(run("--print-ignored-paths", str(project), ".codex/a").stdout, b"!\0")
            self.assertIn(b"not checked", run("--print-uncommitted", str(project)).stdout)
            self.assertFalse(marker.exists())
            subprocess.run(["git", "-C", str(project), "config", "--unset", "filter.planted.clean"],
                           check=True, env=env)
            subprocess.run(["git", "-C", str(project), "config", "include.path", "../elsewhere"],
                           check=True, env=env)
            self.assertIn(b"include.path", run("--print-git-helpers", str(project)).stdout)

    def test_status_helpers_never_run_a_planted_fsmonitor(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = self.git_project(directory)
            marker = Path(directory) / "monitor-ran"
            monitor = Path(directory) / "monitor.sh"
            monitor.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n")
            monitor.chmod(0o755)
            env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
            subprocess.run(["git", "-C", str(project), "config", "core.fsmonitor", str(monitor)],
                           check=True, env=env)
            (project / ".codex").mkdir()
            (project / ".codex" / "a").write_text("x")
            for hook in (["--print-changed-paths", str(project), ".codex/a"],
                         ["--print-ignored-paths", str(project), ".codex/a"],
                         ["--print-uncommitted", str(project)]):
                result = subprocess.run(["bash", str(SETUP), *hook], capture_output=True, env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(marker.exists())

    def python_for(self, path_entry: Path, home: str = "/nonexistent-home-for-tests",
                   cwd: Path | None = None) -> str:
        result = subprocess.run(["bash", str(SETUP), "--print-python"], capture_output=True, text=True,
                                env=dict(os.environ, PATH=f"{path_entry}:/usr/bin:/bin", HOME=home),
                                cwd=cwd)
        return result.stdout.strip()

    def test_python_must_be_in_a_trusted_installation_folder(self) -> None:
        outside = outside_temporary_folders()
        if outside is None:
            self.skipTest("no folder outside the temporary roots is available")
        sibling = Path(tempfile.mkdtemp(prefix="agent-orch-test-", dir=outside)) / "tools"
        self.addCleanup(shutil.rmtree, sibling.parent, True)
        hidden = account_home_folder(self) / "bin"
        for folder, expected in ((sibling, "refused: install"), (hidden, None)):
            with self.subTest(folder=str(folder)):
                folder.mkdir(parents=True)
                (folder / "python3").write_text("#!/bin/sh\nexit 99\n")  # never run
                (folder / "python3").chmod(0o755)
                self.assertEqual(self.python_for(folder), expected or str(folder.resolve() / "python3"))

    def test_the_trusted_installation_folders_match_the_runtime(self) -> None:
        printed = subprocess.run(["bash", str(SETUP), "--print-trusted-roots"], capture_output=True,
                                 text=True, check=True).stdout.split()
        self.assertEqual(tuple(printed), HOST_PATHS.TRUSTED_INSTALL_ROOTS)

    def test_python_inside_the_starting_project_is_refused_before_it_runs(self) -> None:
        outside = outside_temporary_folders()
        if outside is None:
            self.skipTest("no folder outside the temporary roots is available")
        base = Path(tempfile.mkdtemp(prefix="agent-orch-test-", dir=outside))
        self.addCleanup(shutil.rmtree, base, True)
        project = base / "project"
        (project / "tools" / "bin").mkdir(parents=True)
        (project / ".git").mkdir()
        ran = base / "ran"
        (project / "tools" / "bin" / "python3").write_text(f"#!/bin/sh\ntouch '{ran}'\n")
        (project / "tools" / "bin" / "python3").chmod(0o755)
        (project / "src").mkdir()
        self.assertEqual(self.python_for(project / "tools" / "bin", cwd=project / "src"), "refused: project")
        self.assertFalse(ran.exists())

    @unittest.skipUnless(sys.platform == "darwin", "the xcrun shim is macOS's")
    def test_the_macos_python_shim_is_refused(self) -> None:
        if not Path("/usr/bin/python3").exists():
            self.skipTest("no /usr/bin/python3")
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(self.python_for(Path(directory)), "refused: shim")

    def test_python_is_the_real_file_and_never_temporary_or_a_virtual_environment(self) -> None:
        outside = outside_temporary_folders()
        if outside is None:
            self.skipTest("no folder outside the temporary roots is available")
        base = Path(tempfile.mkdtemp(prefix="agent-orch-test-", dir=outside))
        self.addCleanup(shutil.rmtree, base, True)
        if TRUSTED_PY is None:
            self.skipTest("no Python in a trusted installation folder")
        real = TRUSTED_PY
        linked = base / "linked"
        linked.mkdir()
        (linked / "python3").symlink_to(real)
        self.assertEqual(self.python_for(linked), real)  # a symlink runs as its real file
        venv = base / "venv"
        (venv / "bin").mkdir(parents=True)
        (venv / "bin" / "python3").write_text("#!/bin/sh\nexit 99\n")
        (venv / "bin" / "python3").chmod(0o755)
        (venv / "pyvenv.cfg").write_text("home = /elsewhere\n")
        self.assertEqual(self.python_for(venv / "bin"), "refused: venv")
        with tempfile.TemporaryDirectory() as directory:
            temporary = Path(directory)
            shutil.copy(real, temporary / "python3")
            self.assertEqual(self.python_for(temporary), "refused: temporary")
            # A link from a safe folder into a temporary one is judged by its real file.
            (linked / "python3").unlink()
            (linked / "python3").symlink_to(temporary / "python3")
            self.assertEqual(self.python_for(linked), "refused: temporary")

    def test_only_the_macos_only_check_failure_is_quiet_on_linux(self) -> None:
        import json
        sandbox = ("operational check sandbox preflight failed; validate from an owner shell or "
                   "approved unsandboxed command boundary")
        limited = {"ready": False, "codex": {"package_ready": True, "project_errors": [sandbox]},
                   "claude": {"result": "verified"}, "claude_settings": {"ready": True}}
        cases = {
            "ready": {**limited, "ready": True},
            "linux-limited": limited,
            "failed": None,
        }
        failures = [
            {**limited, "claude_settings": {"ready": False, "missing": ["Edit(/.git/**)"]}},
            {**limited, "codex": {"package_ready": True, "project_errors": [sandbox, "not committed and clean"]}},
            {**limited, "codex": {"package_ready": False, "project_errors": [sandbox]}},
            {**limited, "claude": {"error": "managed_file_modified"}},
            {"refused": "the project's Git settings name programs Git would run"},
            {},
        ]
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "verify.json"
            for expected, data in cases.items():
                for sample in ([data] if data is not None else failures):
                    with self.subTest(expected=expected, sample=str(sample)[:60]):
                        report.write_text(json.dumps(sample))
                        result = self.helper("verifyclass", str(report))
                        self.assertEqual(result.stdout.decode().strip(), expected)

    def test_changed_paths_lists_only_paths_with_real_changes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = self.git_project(directory)
            env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null",
                       GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                       GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
            env = self.private_owner_state(directory, env)
            (project / ".codex").mkdir()
            for name in ("a.json", "b c.json", "gone.json", "star*.json"):
                (project / ".codex" / name).write_text("x\n")
            git = ["git", "-C", str(project)]
            subprocess.run(git + ["add", "-A"], check=True, env=env)
            subprocess.run(git + ["commit", "-qm", "i"], check=True, env=env)
            candidates = [".codex/a.json", ".codex/b c.json", ".codex/gone.json", ".codex/star*.json",
                          ".codex/new.json"]

            def changed() -> list[bytes]:
                result = subprocess.run(
                    ["bash", str(SETUP), "--print-changed-paths", str(project), *candidates],
                    capture_output=True, env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout.split(b"\0")[:-1]

            self.assertEqual(changed(), [])  # clean project: nothing to commit
            (project / ".codex" / "b c.json").write_text("changed\n")
            (project / ".codex" / "gone.json").unlink()
            (project / ".codex" / "new.json").write_text("new\n")
            (project / ".codex" / "unrelated.json").write_text("not a candidate\n")
            self.assertEqual(sorted(changed()),
                             [b".codex/b c.json", b".codex/gone.json", b".codex/new.json"])

    def test_changed_paths_prints_every_candidate_when_git_cannot_answer(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                ["bash", str(SETUP), "--print-changed-paths", directory, ".codex/a", ".codex/b"],
                capture_output=True, env=dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null",
                                              GIT_CEILING_DIRECTORIES=str(Path(directory).parent)))
        self.assertEqual(result.stdout, b".codex/a\0.codex/b\0")

    def profile_compare(self, text: str | None) -> str:
        with tempfile.TemporaryDirectory() as directory:
            profile = Path(directory) / "orchestrator.config.toml"
            if text is not None:
                profile.write_text(text)
            result = self.helper("profilecmp", str(profile))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.decode().strip()

    def test_profile_compares_effective_settings_not_bytes(self) -> None:
        header = f"# written by hand {TOKEN}\n\n"
        same = (header + 'sandbox_mode = "workspace-write"  # keep\n\n'
                "[sandbox_workspace_write]\nnetwork_access = true\n")
        self.assertEqual(self.profile_compare(same), "same")
        extra = same + 'writable_roots = ["x"]\n'
        self.assertEqual(self.profile_compare(extra), "same")
        self.assertEqual(self.profile_compare(same.replace("= true", "= false")), "network_access")
        self.assertEqual(self.profile_compare(same.replace("workspace-write", "read-only")), "sandbox_mode")
        self.assertEqual(self.profile_compare('sandbox_mode = "workspace-write"\n'), "network_access")
        self.assertEqual(self.profile_compare("this is [not toml"), "unreadable")
        self.assertEqual(self.profile_compare(None), "unreadable")
        self.assertNotIn(TOKEN, self.profile_compare(same))

    def test_changed_paths_keeps_a_rename_source_that_is_a_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = self.git_project(directory)
            env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null",
                       GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                       GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
            env = self.private_owner_state(directory, env)  # D1716: own prepared state; a runner has none
            (project / ".codex").mkdir()
            (project / ".codex" / "old.txt").write_text("same content for rename detection\n" * 5)
            (project / ".codex" / "kept.txt").write_text("copy source\n" * 5)
            git = ["git", "-C", str(project)]
            subprocess.run(git + ["add", "-A"], check=True, env=env)
            subprocess.run(git + ["commit", "-qm", "i"], check=True, env=env)
            subprocess.run(git + ["mv", ".codex/old.txt", ".codex/new.txt"], check=True, env=env)
            status = subprocess.run(git + ["status", "--porcelain", "-z"], capture_output=True, env=env)
            self.assertEqual(status.stdout, b"R  .codex/new.txt\0.codex/old.txt\0")
            result = subprocess.run(
                ["bash", str(SETUP), "--print-changed-paths", str(project),
                 ".codex/new.txt", ".codex/old.txt", ".codex/kept.txt"],
                capture_output=True, env=env)
        self.assertEqual(sorted(result.stdout.split(b"\0")[:-1]), [b".codex/new.txt", b".codex/old.txt"])

    def test_ignored_untracked_candidates_are_reported_not_called_clean(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = self.git_project(directory)
            (project / ".gitignore").write_text(".codex/\n")
            (project / ".codex").mkdir()
            (project / ".codex" / "ours.json").write_text("x\n")
            (project / ".codex" / "sp ace.json").write_text("x\n")
            candidates = [".codex/ours.json", ".codex/sp ace.json", ".codex/absent.json"]
            env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
            env = self.private_owner_state(directory, env)  # D1716: own prepared state; a runner has none
            changed = subprocess.run(["bash", str(SETUP), "--print-changed-paths", str(project), *candidates],
                                     capture_output=True, env=env)
            ignored = subprocess.run(["bash", str(SETUP), "--print-ignored-paths", str(project), *candidates],
                                     capture_output=True, env=env)
        self.assertEqual(changed.stdout, b"")  # status never lists them: the reason for the check
        self.assertEqual(sorted(ignored.stdout.split(b"\0")[:-1]), [b".codex/ours.json", b".codex/sp ace.json"])

    def test_a_failed_ignored_file_query_is_reported_not_read_as_empty(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            # Not a repository: the trusted git cannot answer.
            result = subprocess.run(
                ["bash", str(SETUP), "--print-ignored-paths", directory, ".codex/a"],
                capture_output=True, env=dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null",
                                              GIT_CEILING_DIRECTORIES=str(Path(directory).parent)))
        self.assertEqual(result.stdout, b"!\0")

    def test_profile_larger_than_the_read_limit_is_unreadable(self) -> None:
        good = 'sandbox_mode = "workspace-write"\n[sandbox_workspace_write]\nnetwork_access = true\n'
        padded = good + "# pad\n" * 12000 + "network_access = false\n"
        self.assertGreater(len(padded), 65536)
        self.assertEqual(self.profile_compare(padded), "unreadable")
        self.assertEqual(self.profile_compare(good + "# pad\n" * 100), "same")

    def test_refuses_without_a_terminal(self) -> None:
        result = subprocess.run(["bash", str(SETUP)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 2)
        self.assertIn("must run in a terminal", result.stderr)
        self.assertIn("human step", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_provider_routing_matches_the_router_validator(self) -> None:
        models = "claude-opus-5-5,claude-sonnet-5-5,claude-haiku-5-5"
        cases = [
            ("on", "on", models, "off"),
            ("on", "on", "claude-haiku-5-5", "on"),
            ("on", "off", "-", "off"),
            ("off", "on", "claude-sonnet-5-5,claude-opus-5-5", "off"),
        ]
        env = dict(os.environ, PYTHONPATH=str(ORCHESTRATION))
        for case in cases:
            with self.subTest(case=case):
                made = routing(*case)
                self.assertEqual(made.returncode, 0, made.stderr)
                checked = subprocess.run(
                    [sys.executable, "-c", VALIDATE, str(POLICY)],
                    input=made.stdout, capture_output=True, text=True, env=env,
                )
                self.assertEqual(checked.returncode, 0, checked.stderr)
                import json
                config = json.loads(made.stdout)
                self.assertEqual(config["providers"]["codex"]["enabled"], case[0] == "on")
                self.assertEqual(config["providers"]["claude"]["enabled"], case[1] == "on")
                self.assertEqual(config["codex_primary_may_bridge_to_claude"], case[3] == "on")
                if case[1] == "on":
                    self.assertEqual(config["providers"]["claude"]["models"], case[2].split(","))
                else:
                    self.assertNotIn("models", config["providers"]["claude"])

    def test_invalid_provider_choices_are_rejected(self) -> None:
        for case in (
            ("off", "off", "-", "off"),
            ("on", "on", "-", "off"),
            ("on", "off", "-", "on"),
            ("on", "on", "bad model", "off"),
            ("maybe", "on", "claude-haiku-5-5", "off"),
        ):
            with self.subTest(case=case):
                result = routing(*case)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")

    def test_hook_requires_four_choices(self) -> None:
        result = routing("on", "on")
        self.assertEqual(result.returncode, 2)

    def test_symlinked_routing_destination_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = base / "project"
            (project / ".codex" / "orchestration").mkdir(parents=True)
            victim = base / "victim"
            victim.write_text("precious\n")
            link = project / ".codex" / "orchestration" / "provider-routing.json"
            link.symlink_to(victim)
            result = write_routing(project)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(victim.read_text(), "precious\n")
            self.assertTrue(link.is_symlink())
            # A symlinked parent directory is refused too.
            other = base / "other"
            (other / "orchestration").mkdir(parents=True)
            linked = base / "linked"
            (linked).mkdir()
            (linked / ".codex").symlink_to(other)
            result = write_routing(linked)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(list((other / "orchestration").iterdir()), [])

    def test_routing_is_written_atomically_without_leftovers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            target = project / ".codex" / "orchestration"
            target.mkdir(parents=True)
            self.assertEqual(write_routing(project).returncode, 0)
            self.assertEqual(
                [p.name for p in target.iterdir()], ["provider-routing.json"])
            self.assertTrue((target / "provider-routing.json").read_text().startswith("{"))
            # Replacing a regular file works.
            self.assertEqual(write_routing(project, "off", "on", "claude-haiku-5-5").returncode, 0)
            self.assertIn("claude-haiku-5-5", (target / "provider-routing.json").read_text())


# T8h: the wizard terminal tests that stay real terminal runs, because what they prove needs a real
# process, terminal or signal: the launcher, the full run's isolation and clean-up, a slow child stopped
# by SIGTERM, PATH-planted programs and a module planted in the orchestration folder (fresh
# interpreters), the real attest.py hand-off (passphrase, and ordinary billing back to the menu), the
# failure summary's process isolation, the client runtime-folder rule, the first screen's quit, a
# summary path written by a real process, reads split into 16-byte pieces, updates installed by real
# processes (nothing changed; an obsolete wildcard file), the collector through the real wrapper
# (still starting; move and upgrade) and a typed project path through the real terminal. The rest run
# in-process with the same bodies (test_setup_wizard_direct).
KEPT_TERMINAL_RUNS = frozenset({
    "test_changing_the_passphrase_hands_over_retries_and_backing_out_runs_nothing",
    "test_clients_outside_the_runtimes_folders_are_refused_and_never_run",
    "test_failure_summary_is_an_allowlist_and_never_echoes_output",
    "test_full_run_leaves_no_bytecode_quotes_commands_and_cleans_up",
    "test_planted_clients_and_tools_earlier_on_path_never_run",
    "test_quit_on_the_first_screen_changes_nothing",
    "test_set_up_checks_clients_and_login_after_explicit_preparation",
    "test_sigterm_during_a_slow_command_leaves_no_child",
    "test_summary_path_with_a_control_character_is_refused",
    "test_a_helper_planted_during_the_run_stops_git_and_the_commit",
    "test_commit_stages_updated_files_and_provider_routing",
    "test_an_update_that_changes_nothing_offers_no_commit",
    "test_wildcard_named_obsolete_file_is_removed_without_touching_its_neighbour",
    "test_a_file_planted_in_the_orchestration_folder_stops_the_install",
    "test_C6_setup_waits_for_a_collector_that_is_still_starting",
    "test_old_records_that_also_need_the_upgrade_get_both_questions_before_anything_moves",
    "test_declining_upgrade_after_move_consent_preserves_the_old_store",
    "test_changed_signers_after_display_cannot_be_moved",
    "test_back_to_the_main_menu_after_a_failure_then_another_option_works",
    "test_a_lost_tilde_is_reported_exactly_and_offered_back",
})


_PLANTS_OWNER_STATE = frozenset({  # their setUp plants old records (the one-time move) before the wizard starts
    "test_changed_signers_after_display_cannot_be_moved",
    "test_old_records_that_also_need_the_upgrade_get_both_questions_before_anything_moves",
    "test_declining_upgrade_after_move_consent_preserves_the_old_store",
    "test_changing_the_passphrase_hands_over_retries_and_backing_out_runs_nothing",
    "test_wildcard_named_obsolete_file_is_removed_without_touching_its_neighbour",
})


@unittest.skipUnless(sys.platform != "win32", "needs a pseudo-terminal")
class WizardTerminalTests(unittest.TestCase):
    # These scenarios start after machine initialization, even when the project is new.
    # Explicit names keep new first-use, cancellation and legacy tests empty by default.
    # See docs/requirements/094/wizard-homes.md for the excluded contracts.
    established_home_tests = frozenset({
        "test_C6_any_other_reason_still_fails_at_once",
        "test_C6_setup_waits_for_a_collector_that_is_still_starting",
        "test_H1a_6c_setup_waits_for_a_collector_whose_ledger_is_busy",
        "test_a_codex_session_able_to_write_this_clone_is_warned_about",
        "test_a_collector_that_did_not_start_after_registration_is_not_called_an_unfinished_registration",
        "test_a_failed_attestation_offers_try_again_and_succeeds_on_retry",
        "test_a_failed_path_helper_stages_and_commits_nothing",
        "test_a_failure_after_the_upgrade_is_never_described_as_records_left_unchanged",
        "test_a_file_planted_in_the_orchestration_folder_stops_the_install",
        "test_a_helper_planted_during_the_run_stops_git_and_the_commit",
        "test_a_lost_tilde_is_reported_exactly_and_offered_back",
        "test_a_modified_orchestrator_is_never_run",
        "test_a_project_codex_session_is_not_warned_about",
        "test_a_stale_rule_left_unchanged_keeps_its_undo_instruction",
        "test_an_earlier_versions_records_are_upgraded_only_when_approved",
        "test_an_unsupported_codex_home_is_explained_with_its_fix",
        "test_an_untrusted_python_is_explained_and_nothing_is_written",
        "test_an_update_that_changes_nothing_offers_no_commit",
        "test_an_upgrade_that_failed_before_changing_anything_says_so",
        "test_an_upgrade_whose_outcome_cannot_be_read_tells_the_owner_to_keep_everything",
        "test_another_folder_asks_for_a_path",
        "test_back_to_the_main_menu_after_a_failure_then_another_option_works",
        "test_cannot_open_without_a_home_match_offers_no_guess",
        "test_changing_the_passphrase_hands_over_retries_and_backing_out_runs_nothing",
        "test_clients_outside_the_runtimes_folders_are_refused_and_never_run",
        "test_commit_stages_updated_files_and_provider_routing",
        "test_declining_the_upgrade_changes_nothing",
        "test_failure_menu_defaults_to_the_main_menu_and_the_summary_can_go_back",
        "test_failure_summary_is_an_allowlist_and_never_echoes_output",
        "test_full_run_leaves_no_bytecode_quotes_commands_and_cleans_up",
        "test_going_back_does_not_leak_the_last_attempts_choices_into_the_next",
        "test_helpers_in_the_project_settings_stop_setup_before_any_git_porcelain",
        "test_home_markers_in_the_project_path_are_expanded",
        "test_linux_warns_that_operational_checks_need_macos",
        "test_no_move_no_records_sentence",
        "test_only_paths_with_changes_are_committed",
        "test_path_starting_with_a_dash_is_resolved",
        "test_planted_clients_and_tools_earlier_on_path_never_run",
        "test_projects_set_up_before_are_offered_in_a_list",
        "test_question_mark_shows_what_ran_in_the_step",
        "test_replace_a_lost_owner_key_is_offered_and_can_be_backed_out_of",
        "test_sessions_able_to_write_the_records_or_a_set_up_project_are_warned_about",
        "test_sigterm_during_a_slow_command_leaves_no_child",
        "test_started_from_the_orchestrator_it_suggests_no_project_and_refuses_itself",
        "test_summary_defaults_to_the_home_folder",
        "test_summary_inside_a_git_working_tree_asks_first",
        "test_summary_path_with_a_control_character_is_refused",
        "test_summary_says_commit_failed_when_git_refuses",
        "test_summary_says_not_committed_and_lists_what_is_left",
        "test_the_commit_never_runs_project_hooks",
        "test_the_hooks_are_offered_for_trust_only_after_the_runtime_check",
        "test_the_one_time_move_of_the_records_is_explained",
        "test_the_wizard_only_ends_on_quit_after_failures",
        "test_verify_reports_the_codex_commands_rule_without_writing_it",
        "test_verify_retry_back_and_the_summary_return_to_the_menu",
        "test_wildcard_named_obsolete_file_is_removed_without_touching_its_neighbour",
    })

    def setUp(self) -> None:
        # D1727: the fixture below starts helper processes (getconf, the trusted Python's state check, git). When this
        # process has imported the runtime's spawn guard, that guard judges them by this process's own owner state,
        # which a fresh CI account does not have. Only the fixture runs in a private prepared one; the wizard under
        # test never does (it reads its own HOME and XDG_STATE_HOME, and a fresh account stays fresh).
        with fixture_spawn_guard_state():
            self._fixture_set_up()

    def _fixture_set_up(self) -> None:
        if type(self) is WizardTerminalTests and self._testMethodName not in KEPT_TERMINAL_RUNS:
            self.skipTest("runs in-process with the same body (test_setup_wizard_direct)")
        if TRUSTED_PY is None:
            self.skipTest("no Python in a trusted installation folder")
        # A normal wrapper path puts the real legacy socket past macOS's
        # AF_UNIX path limit. Only these cases reach old-store maintenance.
        moving = self._testMethodName in {
            "test_old_records_that_also_need_the_upgrade_get_both_questions_before_anything_moves",
            "test_declining_upgrade_after_move_consent_preserves_the_old_store",
            "test_changed_signers_after_display_cannot_be_moved",
            "test_old_records_are_shown_and_moved_only_when_approved",
            "test_declining_the_move_registers_nothing",
        }
        self._tmp = tempfile.TemporaryDirectory(dir=os.path.realpath("/tmp") if moving else None)
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(os.path.realpath(self._tmp.name))
        # The fake python3 and the private working folder may not sit in a temporary folder.
        outside = outside_temporary_folders()
        if outside is None:
            self.skipTest("no folder outside the temporary roots is available")
        self.outside = Path(tempfile.mkdtemp(prefix="agent-orch-test-", dir=outside))
        self.addCleanup(shutil.rmtree, self.outside, True)
        # The fake python3 must sit in a trusted installation folder: a hidden folder of the
        # account's home, by the runtime's rule.
        self.fakes = account_home_folder(self) / "bin"
        self.fakes.mkdir()
        (self.fakes / "fake_rule.py").write_text(FAKE_RULE)
        (self.fakes / "fake_client_tool.py").write_text(CLIENT_TOOL)
        self.rule_log = self.base / "rule.log"
        # Canonical, as the runtime requires of XDG_STATE_HOME (macOS /var is /private/var).
        self.home = Path(os.path.realpath(self.base / "home"))
        self.home.mkdir()
        self.tmpdir = self.base / "tmp"
        self.tmpdir.mkdir()
        (self.fakes / "codex").write_text("#!/bin/sh\nexit 0\n")
        (self.fakes / "claude").write_text(
            '#!/bin/sh\necho \'{"loggedIn": true, "subscriptionType": "max", "authMethod": "x"}\'\n')
        self.py_log = self.base / "python.log"
        self.py_args = self.base / "python-args.log"
        self.py_full = self.base / "python-full.log"
        self.slow_pid = self.base / "slow.pid"
        # The private working folders this test's wizards create, as attest.py printed them.
        self.scratch_log = self.base / "scratch.log"
        (self.fakes / "python3").write_text(
            "#!/bin/sh\n"
            f'echo "$PYTHONDONTWRITEBYTECODE" >> "{self.py_log}"\n'
            f'echo "$1 $2 $3 $4 $5" >> "{self.py_args}"\n'
            f'printf "%s\\n" "$*" >> "{self.py_full}"\n'
            # ONE-4: the owner tools, the clone's CLI operations and the path helper run inside the wizard's own
            # process now; their FAKE_* branches live in inproc_shim.py, which the wizard's one start goes through.
            'case "$6" in */scripts/setup-wizard.py) shift 5;'
            f' exec "{TRUSTED_PY}" -I -B -S -X pycache_prefix=/dev/null "{Path(__file__).resolve().parent / "inproc_shim.py"}" "$@";; esac\n'
            # ONE-3: every other script start logs the Python launches it makes itself (audit hook, any path).
            'case "$1 $2 $3 $4 $5 $6" in "-I -B -S -X pycache_prefix=/dev/null "*.py|"-I -B -S -X pycache_prefix=/dev/null -c") shift 5;'
            f' exec "{TRUSTED_PY}" -I -B -S -X pycache_prefix=/dev/null "{Path(__file__).resolve().parent / "inproc_shim.py"}" --audit "$@";; esac\n'
            f'exec "{TRUSTED_PY}" "$@"\n')
        (self.fakes / "python3.real").symlink_to(TRUSTED_PY)
        for fake in self.fakes.iterdir():
            if not fake.is_symlink():
                fake.chmod(0o755)
        # CODEX_HOME is dropped so the commands step can only write under the test's HOME.
        # CODEX_THREAD_ID is dropped too, so nothing reads real Codex session records.
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "NO_COLOR",
                                 "PYTHONDONTWRITEBYTECODE", "CODEX_HOME", "CODEX_THREAD_ID")}
        self.env.update(
            PATH=f"{self.fakes}:{os.environ['PATH']}", HOME=str(self.home), TERM="xterm",
            FAKE_RULE_LOG=str(self.rule_log), FAKE_CLIENT_DIRS=str(self.fakes),
            COCOLO_SHIM_BASE=str(self.base), COCOLO_SHIM_FAKES=str(self.fakes), COCOLO_SHIM_TOKEN=TOKEN,
            # The learning state stays under the test's home, wherever the runtime places it.
            XDG_STATE_HOME=str(self.home / ".local" / "state"),
            TMPDIR=str(self.tmpdir), GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null",
            GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        # Guard: the learning state the wizard's owner tools would use lies in this test's home.
        state = subprocess.run(
            [TRUSTED_PY, "-I", "-B", "-S", "-c", "import sys; sys.path.insert(0, sys.argv[1]);"
             "from codex_agents.host_paths import owner_state_root; print(owner_state_root())",
             str(ORCHESTRATION)], env=self.env, capture_output=True, text=True, check=True).stdout.strip()
        self.assertTrue(Path(os.path.realpath(state)).is_relative_to(self.home), state)
        if self._testMethodName in self.established_home_tests:
            # Fixture state, before the test body takes any no-writes baseline. Only
            # new directories in this disposable HOME; no records or admission state.
            expected = self.home / ".local" / "state" / "codex-agents"
            self.assertEqual(expected, Path(state))
            current = self.home
            for part in expected.relative_to(self.home).parts:
                current = current / part
                current.mkdir(mode=0o700)
        self.addCleanup(lambda: self.assertEqual(os.path.lexists(REAL_STATE), REAL_STATE_EXISTED,
                                                 "a test created the real learning state"))
        if sys.platform == "darwin":  # the per-user cache folder, from getconf
            cache = subprocess.run(["/usr/bin/getconf", "DARWIN_USER_CACHE_DIR"], capture_output=True,
                                   text=True, check=True).stdout.strip()
            self.scratch = Path(os.path.realpath(cache)) / SCRATCH_CONTAINER
        else:  # a private XDG_RUNTIME_DIR for this test
            runtime = self.outside / "run"
            runtime.mkdir(mode=0o700)
            self.env["XDG_RUNTIME_DIR"] = str(runtime)
            self.scratch = runtime / SCRATCH_CONTAINER
        self.pid = 0
        self.fd = -1
        self.screen = ""
        self.transcript = ""

    def ops_lines(self) -> list[str]:
        """ONE-4: every in-process operation's argument text, in order (the observer's ops.log)."""
        try:
            return (self.base / "ops.log").read_text().splitlines()
        except FileNotFoundError:
            return []

    def apply_count(self) -> int:
        """How many times the wizard asked the installer (or prepare-bytecode) to write: top-level --apply operations."""
        return sum(1 for line in self.ops_lines()
                   if "--apply" in line and (str(SETUP.parent / "scripts" / "install.py") + " " in line
                                             or " prepare-bytecode " in line))

    def scratch_entries(self) -> set[str]:
        """The private working folders this test's wizards created, never another run's: the
        per-user cache folder that holds them is shared with every other checkout's tests."""

        try:
            return {line for line in self.scratch_log.read_text().splitlines() if line}
        except FileNotFoundError:
            return set()

    def assert_no_working_files_left(self) -> None:
        self.assertEqual(list(self.tmpdir.iterdir()), [], "something was written to TMPDIR")
        self.assertEqual([path for path in self.scratch_entries() if os.path.lexists(path)], [],
                         "the private working folder was kept")

    def assert_python_isolated(self) -> None:
        lines = self.py_args.read_text().splitlines()
        self.assertTrue(lines)
        for line in lines:
            self.assertEqual(line, "-I -B -S -X pycache_prefix=/dev/null", line)

    def start(self, cwd: Path, extra_env: dict | None = None, *, direct: bool = False, argv: list[str] | None = None) -> None:
        """Start the wizard in a pty: `bash setup.sh [ARGV]`, or with `direct` as `./setup.sh` would
        start it, through its own first line."""

        import fcntl
        import pty
        import struct
        import termios

        env = dict(self.env, **(extra_env or {}))
        # D1745B/D1746: pty.fork() copies this process's audit hook (the runtime's spawn guard, imported by these tests)
        # into the child, and the hook judges the child's own exec event BEFORE the image is replaced, against the
        # account view this process holds (pwd home and its owner state). On a fresh CI account that view has no
        # owner state, so the harness exec itself was refused, whatever the wizard would have seen. guard_state_at
        # changes only this child's Python-level view for that one exec; the exec then discards it, and the wizard
        # runs with exactly the explicit `env` below (its own fresh HOME and XDG_STATE_HOME, never the prepared one).
        self.assertEqual(str(self.home), env["HOME"])
        self.assertEqual(str(self.home / ".local" / "state"), env["XDG_STATE_HOME"])
        guard_home = tempfile.TemporaryDirectory()
        self.addCleanup(guard_home.cleanup)
        prepared = prepared_account_home(guard_home.name)
        for name in ("HOME", "XDG_STATE_HOME"):
            self.assertFalse(Path(env[name]).is_relative_to(prepared), (name, env[name], prepared))
        self.assertFalse(any(str(prepared) in str(value) for value in env.values()), "the prepared state reached the wizard env")
        # D1752/D1754: the product's own resolution, in a fresh interpreter started with EXACTLY the env the wizard gets
        # (the spawn is audited, so it runs in the same scoped harness state as the exec below). Three printed values:
        # the passwd account home (host_paths never reads HOME, so it is the real or emulated account's, NOT this test's
        # home, and is not compared with it); the owner state root, which IS test-owned (XDG_STATE_HOME inside this
        # test's home) and must lie inside it; and native_refusal for the exec path, the guard's own verdict on that
        # state. Product code (child_launch.runner_session_active): a state folder that does not exist cannot be
        # lstat-ed, so the guard "cannot rule out a session" and refuses with the unsafe-or-unreadable message; a private
        # (0700, own uid) state folder with no sessions gives None.
        if not getattr(self, "_wizard_resolution_checked", False):
            self._wizard_resolution_checked = True
            with guard_state_at(prepared):
                seen = subprocess.run(
                    [TRUSTED_PY, "-I", "-B", "-S", "-c", "import sys; sys.path.insert(0, sys.argv[1]);"
                     "from codex_agents.host_paths import account_home, owner_state_root;"
                     "from codex_agents.child_launch import native_refusal, NATIVE_SPAWN_PATH;"
                     "print(account_home()); print(owner_state_root()); print(native_refusal('provider', NATIVE_SPAWN_PATH))",
                     str(ORCHESTRATION)], env=env, capture_output=True, text=True, check=True).stdout.split("\n")
            root = Path(seen[1])
            self.assertTrue(root.is_relative_to(self.home), (root, self.home))
            self.assertFalse(any(str(prepared) in line for line in seen), (seen, prepared))
            # Tests that plant old records or a prepared state in setUp start from a root that exists by design; every
            # other test starts from a fresh account, whose state is absent and whose guard verdict is the refusal.
            plants = self._testMethodName in self.established_home_tests or self._testMethodName in _PLANTS_OWNER_STATE
            if root.exists():
                self.assertTrue(plants, f"a fresh account's owner state exists before the wizard runs: {root}")
            else:
                self.assertEqual(
                    "CoCoLo cannot rule out a session: the owner state root is unsafe or unreadable, so provider model children "
                    "run only inside CoCoLo's containers; this child was not started on this computer. This is not a failed "
                    "start: it can run once the runner session has ended.", seen[2])
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(cwd)
            with guard_state_at(prepared):
                if direct:
                    os.execve(str(SETUP), [str(SETUP)], env)
                os.execvpe("bash", ["bash", str(SETUP), *(argv or [])], env)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
        self.addCleanup(self._reap)

    def _reap(self) -> None:
        if self.pid:
            self._kill_and_wait()
        try:
            os.close(self.fd)
        except OSError:
            pass
        # A wizard killed with SIGKILL cannot remove its private working folder.
        for path in self.scratch_entries():
            if Path(path).parent == self.scratch:
                shutil.rmtree(path, ignore_errors=True)

    def _kill_and_wait(self) -> None:
        try:
            os.kill(self.pid, 9)
        except OSError:
            pass
        import select

        # A killed process cannot finish closing a terminal that still holds unread output
        # (macOS), so read and discard it while waiting.
        end = time.monotonic() + 5
        while time.monotonic() < end:
            try:
                done, _ = os.waitpid(self.pid, os.WNOHANG)
            except OSError:
                return
            if done:
                return
            try:
                if not (select.select([self.fd], [], [], 0.05)[0] and os.read(self.fd, 65536)):
                    time.sleep(0.01)  # Nothing read (or end of output): do not spin.
            except OSError:
                time.sleep(0.05)

    def wait_for_line_editor(self, timeout: float = 25.0) -> None:
        """Wait until the wizard's line editor reads keys itself (the terminal is out of line mode),
        so keys typed next are never handled by the terminal first (Linux load failure, 0.4.0 O3)."""
        import termios

        end = time.monotonic() + timeout
        while termios.tcgetattr(self.fd)[3] & termios.ICANON:
            self.assertLess(time.monotonic(), end, "the line editor never started")
            time.sleep(0.02)

    def expect(self, text: str, timeout: float = 25.0) -> None:
        import select

        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if text in self.screen:
                return
            ready, _, _ = select.select([self.fd], [], [], 0.2)
            if ready:
                try:
                    chunk = os.read(self.fd, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                self.screen += chunk.decode(errors="replace")
                self.transcript += chunk.decode(errors="replace")
        self.fail(f"never saw {text!r}; last screen: {re.sub(chr(27) + r'.*?[A-Za-z]', '', self.screen[-1500:])!r}")

    def choose_project(self) -> None:
        """Accept the project offered: the path prompt's default or, once a project is set up,
        the first entry of the list (the project set up last)."""
        end = time.monotonic() + 25
        while "Project path" not in self.screen and "Another folder..." not in self.screen:
            self.assertLess(time.monotonic(), end, "never saw the project question")
            self.settle(0.2)
        self.send("\r")

    def settle(self, seconds: float = 0.6) -> None:
        import select

        end = time.monotonic() + seconds
        while time.monotonic() < end:
            ready, _, _ = select.select([self.fd], [], [], 0.1)
            if ready:
                chunk = os.read(self.fd, 65536).decode(errors="replace")
                self.screen += chunk
                self.transcript += chunk

    def send(self, data: str) -> None:
        self.screen = ""
        os.write(self.fd, data.encode())

    def finish(self, timeout: float = 10.0) -> int:
        end = time.monotonic() + timeout
        import select

        while time.monotonic() < end:
            done, status = os.waitpid(self.pid, os.WNOHANG)
            if done:
                self.pid = 0
                return os.WEXITSTATUS(status) if os.WIFEXITED(status) else 128 + os.WTERMSIG(status)
            # Drain the terminal so the wizard never blocks on a full pty buffer.
            ready, _, _ = select.select([self.fd], [], [], 0.1)
            if ready:
                try:
                    chunk = os.read(self.fd, 65536).decode(errors="replace")
                    self.screen += chunk
                    self.transcript += chunk
                except OSError:
                    time.sleep(0.1)
        self.fail("the wizard did not exit")

    def non_temporary_base(self) -> Path:
        """A fresh folder outside every temporary root (a rule refuses those), or skip."""

        candidates = [os.environ.get("XDG_RUNTIME_DIR") or ""]
        if sys.platform == "darwin":
            cache = subprocess.run(["/usr/bin/getconf", "DARWIN_USER_CACHE_DIR"],
                                   capture_output=True, text=True, check=False).stdout.strip()
            candidates.insert(0, cache)
        temporary = {os.path.realpath(path) for path in
                     ("/tmp", "/var/tmp", tempfile.gettempdir(), os.environ.get("TMPDIR") or "/tmp")}
        for candidate in candidates:
            real = os.path.realpath(candidate) if candidate else ""
            if real and os.path.isdir(real) and not any(
                real == root or real.startswith(root + os.sep) for root in temporary
            ):
                base = Path(os.path.realpath(tempfile.mkdtemp(prefix="agent-orch-test-", dir=real)))
                self.addCleanup(shutil.rmtree, base, True)
                return base
        self.skipTest("no folder outside the temporary roots is available")

    @under_fixture_guard_state
    def make_project(self, name: str = "project", base: Path | None = None) -> tuple[Path, Path]:
        project = (base or self.base) / name
        project.mkdir()
        project.chmod(0o755)  # never group-writable, whatever the runner's umask
        subprocess.run(["git", "init", "-q", str(project)], check=True, env=self.env)
        (project / "qa-check").write_text("#!/usr/bin/python3\nprint(1)\n")
        (project / "qa-check").chmod(0o700)
        subprocess.run(["git", "-C", str(project), "add", "."], check=True, env=self.env)
        subprocess.run(["git", "-C", str(project), "commit", "-qm", "init"], check=True, env=self.env)
        import hashlib
        import json
        interpreter = hashlib.sha256(Path("/usr/bin/python3").read_bytes()).hexdigest()
        check = {
            "driver": "python-wrapper", "argv": ["./qa-check"],
            "executable_sha256": hashlib.sha256((project / "qa-check").read_bytes()).hexdigest(),
            "interpreter_sha256": interpreter, "runtime_tree": None, "timeout_seconds": 5,
        }
        checks = self.base / "operational-checks.json"
        checks.write_text(json.dumps({
            "version": 1,
            "deterministic_checks": [{"check_id": "tests", **check}],
            "security_checks": [{"check_id": "security", **check}],
        }))
        return project, checks

    def to_project_prompt(self, project: Path) -> None:
        self.start(project)
        self.expect("Everything looks good")
        self.send("\r")
        self.expect("Project path")

    def write_codex_session(self, workspace: Path, thread: str) -> None:
        """A synthetic Codex 0.164 session record for a session opened on `workspace`."""

        import json
        folder = self.home / ".codex" / "sessions" / "2026" / "11" / "01"
        folder.mkdir(parents=True, exist_ok=True)
        # No /tmp entry: this checkout sits in a temporary folder, which every real
        # session can write, so the warning would always name it.
        entries = [
            {"path": {"type": "special", "value": {"kind": "root"}}, "access": "read"},
            {"path": {"type": "path", "path": str(workspace)}, "access": "write"},
        ]
        lines = [
            {"timestamp": "2026-11-01T10:00:00Z", "type": "session_meta", "payload": {
                "id": thread, "cwd": str(workspace), "runtime_workspace_roots": [str(workspace)]}},
            {"timestamp": "2026-11-01T10:00:01Z", "type": "turn_context", "payload": {
                "cwd": str(workspace), "sandbox_policy": {"type": "workspace-write"},
                "file_system_sandbox_policy": {"entries": entries}}},
        ]
        (folder / f"rollout-2026-11-01T10-00-00-{thread}.jsonl").write_text(
            "".join(json.dumps(line) + "\n" for line in lines))

    def test_a_codex_session_able_to_write_this_clone_is_warned_about(self) -> None:
        # A temporary checkout's parent may also hold this test's HOME, which
        # correctly takes precedence as a different warning. Isolate clone risk.
        self.assertFalse(self.home.is_relative_to(ROOT))
        self.write_codex_session(ROOT, "019a2b3c-4d5e-7f60-8a9b-0c1d2e3f4a5b")
        self.start(self.base)
        self.expect("Read the warning above")
        self.expect("Up/Down move")
        plain = re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen))
        self.assertIn(f"A Codex session on 2026-11-01 could write to {ROOT}. Codex was opened on "
                      "a folder that holds this setup folder; open Codex on a project folder only.", plain)
        self.assertIn("Open Codex on the project itself: never on a folder that contains a set-up project, "
                      "this setup folder, your home folder, a folder above it or /.", plain)
        self.send("\r")  # Continue: it is a warning, not a stop
        self.expect("Project path")
        # Quit through the wizard: bash 5 runs the INT trap only once `read -e` returns.
        self.send("q\r")
        self.expect("Quit setup?")
        self.send("y")
        self.assertEqual(self.finish(), 130)
        self.assertEqual(list((self.home / ".codex").iterdir()), [self.home / ".codex" / "sessions"])

    def test_sessions_able_to_write_the_records_or_a_set_up_project_are_warned_about(self) -> None:
        import json
        # The runtime's own message is shown, with control characters removed; without one the
        # wizard says what the folder holds.
        warnings = [{"date": "2026-11-01", "holds": "state", "folder": "/x/state-parent"},
                    {"date": "2026-11-02", "holds": "project", "folder": "/x/projects",
                     "message": "Codex was opened on a folder that contains a set-up project (demo\x1b[2J); "
                                "open Codex on the project itself"}]
        self.start(self.base, {"FAKE_SCAN": json.dumps({"ready": True, "warnings": warnings})})
        self.expect("Read the warning above")
        self.expect("Up/Down move")
        plain = re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen))
        self.assertIn("A Codex session on 2026-11-01 could write to /x/state-parent. Codex was opened on a "
                      "folder that holds the orchestrator's learning state.", plain)
        self.assertIn("A Codex session on 2026-11-02 could write to /x/projects. Codex was opened on a "
                      "folder that contains a set-up project (demo[2J); open Codex on the project itself.", plain)
        self.assertNotIn("demo\x1b", self.screen)  # the escape never reached the terminal
        self.assertIn("never on a folder that contains a set-up project", plain)
        self.send("\x1b[B\r")  # Quit
        self.assertEqual(self.finish(), 0)

    def test_a_project_codex_session_is_not_warned_about(self) -> None:
        project = self.base / "some-project"
        project.mkdir()
        self.write_codex_session(project, "019a2b3c-4d5e-7f60-8a9b-0c1d2e3f4a5c")
        self.start(self.base)
        self.expect("Everything looks good")
        self.expect("Up/Down move")
        self.assertNotIn("A Codex session on", self.screen)
        self.send("q")
        self.expect("Quit setup?")
        self.send("y")
        self.assertEqual(self.finish(), 130)

    def test_planted_clients_and_tools_earlier_on_path_never_run(self) -> None:
        # A Codex session opened on ~/Work could plant programs in ~/Work/tools/bin, which the
        # owner's PATH lists first. Started as ./setup.sh, nothing there may ever run.
        planted, marker = self.base / "Work" / "tools" / "bin", self.base / "planted-ran"
        plant_tools(planted, marker)
        self.start(self.base, {"PATH": f"{planted}:{self.env['PATH']}"}, direct=True)
        self.expect("Everything looks good")
        self.expect("Up/Down move")
        plain = re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen))
        self.assertIn("codex: installed, signed in", plain)
        self.assertIn("claude: signed in (plan: max, login: x)", plain)
        self.send("q")
        self.expect("Quit setup?")
        self.send("y")
        self.assertEqual(self.finish(), 130)
        self.assertFalse(marker.exists(), marker.read_text() if marker.exists() else "")
        self.assert_no_working_files_left()

    def test_clients_outside_the_runtimes_folders_are_refused_and_never_run(self) -> None:
        # The search path holds a codex in a temporary folder (refused before it runs) and no
        # claude, while a claude on PATH is not where the orchestrator runs it from.
        untrusted, marker = self.base / "untrusted-bin", self.base / "client-ran"
        plant_tools(untrusted, marker)
        (untrusted / "claude").unlink()
        self.start(self.base, {"FAKE_CLIENT_DIRS": str(untrusted)})
        self.expect("Some checks failed")
        self.expect("Up/Down move")
        plain = re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen))
        self.assertIn("codex: refused, so it was not run", plain)
        self.assertIn("claude: found on your PATH, but not where the orchestrator runs it from", plain)
        self.assertIn("/opt/homebrew/bin, /usr/local/bin, /usr/bin, /bin or ~/.local/bin", plain)
        self.send("\x1b[B\x1b[B\r")  # Quit
        self.assertEqual(self.finish(), 1)
        self.assertFalse(marker.exists(), marker.read_text() if marker.exists() else "")

    def test_the_one_time_move_of_the_records_is_explained(self) -> None:
        project, checks = self.make_project()
        # The old copy's path, with a DEL byte (a control character JSON allows unescaped).
        moved = ('{"ready": true, "state_moved": "/somewhere/old\x7f copy", '
                 '"state_root": "/elsewhere/codex-agents"}')
        self.drive_to_commit_menu(project, checks, {"FAKE_REGISTER": moved})
        self.send("\r")
        self.expect("Continue")
        self.send("\r")
        self.expect("Register now")
        self.send("\r")
        self.expect("Collector status: ready")
        plain = re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen))
        self.assertIn("Moved your orchestrator records once to a protected folder, "
                      "~/.local/state/codex-agents. The old copy at /somewhere/old copy can be "
                      "deleted once you're happy.", plain)
        self.assertNotIn("\x7f", self.screen)  # control characters are removed
        self.assertNotIn("/elsewhere", plain)  # the state root itself is never shown

    @under_fixture_guard_state
    def plant_legacy_records(self) -> str:
        """An old-format records folder in the test home, as a session on ~/Library could make."""

        legacy = self.home / "Library" / "Application Support" / "codex-agents"
        legacy.mkdir(parents=True, mode=0o700)
        subprocess.run(["/usr/bin/ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(self.base / "k")],
                       check=True, capture_output=True)
        fields = (self.base / "k.pub").read_text().split()
        signers = f"codex-agents-owner {fields[0]} {fields[1]}\n".encode()
        (legacy / "owner-allowed-signers").write_bytes(signers)
        return hashlib.sha256(signers).hexdigest()

    def drive_to_legacy_question(self) -> Path:
        self.old = self.home / "Library" / "Application Support" / "codex-agents"
        self.new = self.home / ".local" / "state" / "codex-agents"
        self.signers = self.old / "owner-allowed-signers"
        self.signers.chmod(0o600)
        self.prepare_move_ledger(older=False)
        self.original = self.old_snapshot()
        project, checks = self.make_project()
        self.start(project, {"FAKE_REGISTER": '{"ready": true, "state_moved": null, "state_root": "/x"}'})
        self.expect("Move these records to the protected folder?")
        self.expect("No, leave them where they are")
        self.settle()
        self.assert_old_untouched(0)
        return checks

    @unittest.skipUnless(sys.platform == "darwin", "the old records folder was macOS's")
    def test_old_records_are_shown_and_moved_only_when_approved(self) -> None:
        digest = self.plant_legacy_records()
        checks = self.drive_to_legacy_question()
        last = self.screen.split("\x1b[2J")[-1]
        plain = re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", last))
        self.assertIn("still in the old folder ~/Library/Application Support/codex-agents (created 2", plain)
        self.assertRegex(plain, r"Owner key in those records: ssh-ed25519 SHA256:[A-Za-z0-9+/]+")
        self.assertIn("Your owner key file ~/.ssh/codex-agents-owner.pub:", plain)
        self.assertTrue(any(line in plain for line in ("They match", "They do not match", "cannot compare")))
        self.send("\r")  # Yes, move them
        self.expect("Everything looks good")
        moved, = self.early_moves()
        self.assertIn(f"--move-legacy-state {digest}", moved)
        self.assertNotIn("--upgrade-ledger", moved)
        self.assertFalse(os.path.lexists(self.old))
        archive, = self.old.parent.glob("codex-agents.moved-*")
        self.assertEqual(self.original[self.signers.name][1], (archive / self.signers.name).read_bytes())
        self.assertEqual(digest, hashlib.sha256((self.new / self.signers.name).read_bytes()).hexdigest())
        self.continue_to_commit_menu(checks)
        self.send("\r")
        self.expect("Continue")
        self.send("\r")
        self.expect("Register now")
        self.send("\r")
        self.expect("Collector status: ready")
        self.assertEqual([moved], self.early_moves())
        registered = (self.base / "register.log").read_text()
        self.assertIn("learning-register", registered)
        self.assertNotIn("--move-legacy-state", registered)
        self.assertNotIn("--upgrade-ledger", registered)

    @unittest.skipUnless(sys.platform == "darwin", "the old records folder was macOS's")
    def test_declining_the_move_registers_nothing(self) -> None:
        self.plant_legacy_records()
        self.drive_to_legacy_question()
        self.send("\x1b[B\r")  # No
        self.expect("The old records were not moved")
        self.assertFalse((self.base / "register.log").exists())
        self.assertEqual(1, self.finish())
        self.assert_old_untouched(0)

    def drive_to_upgrade_question(self, upgraded: str) -> None:
        project, checks = self.make_project()
        self.drive_to_commit_menu(project, checks, {"FAKE_UPGRADE": upgraded})
        self.send("\r")
        self.expect("Continue")
        self.send("\r")
        self.expect("Register now")
        self.send("\r")
        self.expect("Upgrade the records now?")
        self.expect("No, leave them as they are")
        self.settle()

    def test_an_earlier_versions_records_are_upgraded_only_when_approved(self) -> None:
        self.drive_to_upgrade_question(
            '{"ready": true, "state_moved": null, "ledger_upgraded_from": 6, "ledger_copy": "/kept/old ledger"}')
        last = self.screen.split("\x1b[2J")[-1]
        plain = re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", last))
        self.assertIn("written by an earlier version of the orchestrator", plain)
        self.assertIn("keeps a checked copy of everything as it is", plain)
        self.assertIn("until you run this setup for each of them", plain)
        asked = (self.base / "register.log").read_text().splitlines()
        self.assertEqual(1, len(asked))
        self.assertNotIn("--upgrade-ledger", asked[0])
        self.send("\r")  # Yes, upgrade them
        self.expect("Upgraded your orchestrator records. A copy of them as they were is at /kept/old ledger")
        self.expect("Collector status: ready")
        asked = (self.base / "register.log").read_text().splitlines()
        self.assertEqual(2, len(asked))
        self.assertIn("--upgrade-ledger", asked[1])

    def failed_upgrade(self, reason: str, said: str, never: str) -> None:
        self.drive_to_upgrade_question(
            '{"ready": false, "reason_code": "%s", "ledger_copy": "/kept/old ledger",'
            ' "state_moved": "/somewhere/old copy"}' % reason)
        self.send("\r")  # Yes, upgrade them
        self.expect("Collector registration failed")
        self.expect(said)
        self.expect("A copy of the records as they were before the upgrade is at /kept/old ledger")
        self.expect("stay there; the old copy is at /somewhere/old copy")
        self.settle()
        last = re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen.split("\x1b[2J")[-1]))
        self.assertNotIn(never, last)

    def test_an_upgrade_that_failed_before_changing_anything_says_so(self) -> None:
        self.failed_upgrade("ledger_upgrade_failed",
                            "Your records were not upgraded: they are as the earlier version left them.",
                            "were upgraded, but")

    def test_a_failure_after_the_upgrade_is_never_described_as_records_left_unchanged(self) -> None:
        self.failed_upgrade("registration_incomplete_after_upgrade",
                            "Your records were upgraded, but registering this project did not",
                            "as the earlier version left them")

    def test_a_collector_that_did_not_start_after_registration_is_not_called_an_unfinished_registration(self) -> None:
        self.failed_upgrade("collector_not_started_after_registration",
                            "This project is registered, but the collector",
                            "did not finish")

    def test_an_upgrade_whose_outcome_cannot_be_read_tells_the_owner_to_keep_everything(self) -> None:
        self.failed_upgrade("ledger_upgrade_unknown", "could not be read afterwards. Delete nothing",
                            "as the earlier version left them")

    def test_declining_the_upgrade_changes_nothing(self) -> None:
        self.drive_to_upgrade_question('{"ready": true}')
        self.send("\x1b[B\r")  # No
        self.expect("The records were not upgraded")
        self.expect("install the earlier version here again")
        asked = (self.base / "register.log").read_text().splitlines()
        self.assertEqual(1, len(asked))
        self.assertNotIn("--upgrade-ledger", asked[0])

    def prepare_move_ledger(self, *, older: bool):
        import sqlite3

        # An initialized disposable ledger requires both original authority
        # files. Use the same synthetic bytes as RealWizardDisplayMoveTests.
        fixture_digest = self.old / "digest.key"
        fixture_digest.write_bytes(bytes(range(32)))
        fixture_digest.chmod(0o600)
        database = self.old / "learning.sqlite3"
        connection = sqlite3.connect(database)
        try:
            with connection:
                connection.execute("CREATE TABLE projects (project_id TEXT PRIMARY KEY, root TEXT)")
                if older:
                    connection.execute("PRAGMA user_version=6")
        finally:
            connection.close()
        database.chmod(0o600)

    def begin_old_schema_move(self):
        self.old = self.home / "Library" / "Application Support" / "codex-agents"
        self.new = self.home / ".local" / "state" / "codex-agents"
        for root in (self.old, self.new):
            self.assertLessEqual(len(os.fsencode(root / "collector.sock")), 103)
        self.old.mkdir(parents=True, mode=0o700)
        # Public serialization fixture only. The PTY exercises the real display.
        public = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4"
        self.signers = self.old / "owner-allowed-signers"
        self.signers.write_text("codex-agents-owner " + public + "\n")
        self.signers.chmod(0o600)
        self.reviewed = hashlib.sha256(self.signers.read_bytes()).hexdigest()
        self.prepare_move_ledger(older=True)
        self.original = self.old_snapshot()
        project, checks = self.make_project()
        # Only later registration and its status use the existing stand-in.
        # Omitting state_moved ensures the wizard must retain the real move result.
        upgraded = ('{"ready": true, "ledger_upgraded_from": 6,'
                    ' "ledger_copy": "/kept/old ledger"}')
        self.start(project, {"FAKE_UPGRADE": upgraded})
        self.expect("Move these records to the protected folder?")
        self.expect("SHA256:lA19YOwnA8sKEBzmWH//YfBfLIamgNX1CzTbbjRJ13M")
        self.assert_old_untouched(0)
        return checks

    def old_snapshot(self):
        return {f.name: (f.stat().st_ino, f.read_bytes()) for f in self.old.iterdir()}

    def early_moves(self):
        return [line for line in self.ops_lines() if " move-reviewed-state " in line]

    def assert_old_untouched(self, attempts):
        self.assertEqual(self.original, self.old_snapshot())
        self.assertFalse(os.path.lexists(self.new))
        self.assertEqual([], list(self.old.parent.glob("codex-agents.moved-*")))
        self.assertFalse((self.base / "register.log").exists())
        self.assertFalse(any(" learning-register " in line for line in self.ops_lines()))
        moves = self.early_moves()
        self.assertEqual(attempts, len(moves))
        for attempt in moves:
            self.assertIn(f"--move-legacy-state {self.reviewed}", attempt)
            self.assertNotIn("--upgrade-ledger", attempt)

    def approve_only_the_move(self):
        self.send("\r")
        self.expect("Upgrade the records now?")
        self.settle()
        self.assert_old_untouched(1)

    @unittest.skipUnless(sys.platform == "darwin", "the old records folder was macOS's")
    def test_declining_upgrade_after_move_consent_preserves_the_old_store(self):
        self.begin_old_schema_move()
        self.approve_only_the_move()
        self.send("\x1b[B\r")
        self.assertEqual(1, self.finish())
        self.assertIn("upgrade was declined", self.transcript)
        self.assert_old_untouched(1)

    @unittest.skipUnless(sys.platform == "darwin", "the old records folder was macOS's")
    def test_changed_signers_after_display_cannot_be_moved(self):
        self.begin_old_schema_move()
        self.signers.write_bytes(self.signers.read_bytes() + b"# changed after display\n")
        self.original = self.old_snapshot()
        self.assertNotEqual(self.reviewed, hashlib.sha256(self.signers.read_bytes()).hexdigest())
        self.send("\r")
        self.assertEqual(1, self.finish())
        self.assertIn("could not be moved safely", self.transcript)
        self.assert_old_untouched(1)

    @unittest.skipUnless(sys.platform == "darwin", "the old records folder was macOS's")
    def test_old_records_that_also_need_the_upgrade_get_both_questions_before_anything_moves(self) -> None:
        checks = self.begin_old_schema_move()
        self.approve_only_the_move()
        self.send("\r")
        self.expect("Everything looks good")
        attempts = self.early_moves()
        self.assertEqual(2, len(attempts))
        self.assertEqual(attempts[0] + " --upgrade-ledger", attempts[1])
        self.assertFalse(os.path.lexists(self.old))
        archive, = self.old.parent.glob("codex-agents.moved-*")
        for name, (inode, content) in self.original.items():
            self.assertEqual(inode, (archive / name).stat().st_ino)
            self.assertEqual(content, (archive / name).read_bytes())
            self.assertNotEqual(inode, (self.new / name).stat().st_ino)
        self.assertEqual(self.reviewed, hashlib.sha256((self.new / self.signers.name).read_bytes()).hexdigest())
        self.assertFalse((self.base / "register.log").exists())
        self.continue_to_commit_menu(checks)
        self.send("\r")
        self.expect("Continue")
        self.send("\r")
        self.expect("Register now")
        self.send("\r")
        self.expect("Upgraded your orchestrator records. A copy of them as they were is at /kept/old ledger")
        self.expect("Moved your orchestrator records once to a protected folder")
        self.expect("Collector status: ready")
        asked = (self.base / "register.log").read_text().splitlines()
        self.assertEqual(1, len(asked))
        self.assertIn("--upgrade-ledger", asked[0])
        self.assertNotIn("--move-legacy-state", asked[0])
        self.assertEqual(attempts, self.early_moves())
        self.assertEqual([archive], list(self.old.parent.glob("codex-agents.moved-*")))

    def test_no_move_no_records_sentence(self) -> None:
        project, checks = self.make_project()
        self.drive_to_commit_menu(project, checks, {"FAKE_REGISTER": '{"ready": true, "state_moved": null}'})
        self.send("\r")
        self.expect("Continue")
        self.send("\r")
        self.expect("Register now")
        self.send("\r")
        self.expect("Collector status: ready")
        self.assertNotIn("Moved your orchestrator records", self.screen)

    def test_C6_setup_waits_for_a_collector_that_is_still_starting(self) -> None:
        # Every 0.3.3 install failed step 5: one status check 5 s after registering restarted the
        # collector, which takes 20 s or more to answer ready.
        project, checks = self.make_project()
        self.drive_to_commit_menu(project, checks, {"FAKE_REGISTER": '{"ready": true, "state_moved": null}',
                                                    "FAKE_STATUS_STARTING": "3"})
        self.send("\r")
        self.expect("Continue")
        self.send("\r")
        self.expect("Register now")
        self.send("\r")
        self.expect("Collector status: ready")
        self.assertEqual("4", (self.base / "status.count").read_text().strip())
        self.assertNotIn("not ready", self.screen)

    def test_H1a_6c_setup_waits_for_a_collector_whose_ledger_is_busy(self) -> None:
        project, checks = self.make_project()
        self.drive_to_commit_menu(project, checks, {"FAKE_REGISTER": '{"ready": true, "state_moved": null}',
                                                    "FAKE_STATUS_STARTING": "2",
                                                    "FAKE_STATUS_REASON": "status_ledger_busy"})
        self.send("\r")
        self.expect("Continue")
        self.send("\r")
        self.expect("Register now")
        self.send("\r")
        self.expect("Collector status: ready")
        self.assertEqual("3", (self.base / "status.count").read_text().strip())

    def test_C6_any_other_reason_still_fails_at_once(self) -> None:
        project, checks = self.make_project()
        self.drive_to_commit_menu(project, checks, {"FAKE_REGISTER": '{"ready": true, "state_moved": null}',
                                                    "FAKE_STATUS_STARTING": "3",
                                                    "FAKE_STATUS_REASON": "status_owner_key_missing"})
        self.send("\r")
        self.expect("Continue")
        self.send("\r")
        self.expect("Register now")
        self.send("\r")
        self.expect("not ready")
        self.assertEqual("1", (self.base / "status.count").read_text().strip())

    def test_set_up_checks_clients_and_login_after_explicit_preparation(self) -> None:
        self.start(self.base)
        self.expect("Step 1 of 9")
        self.expect("Set up (recommended)")
        self.assertIn("private state folder", self.screen)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertNotIn("signed in (plan: max, login: x)", self.transcript)
        self.send("\r")
        self.expect("Claude Orchestrator, Codex Orchestrator, Local Orchestrator")
        self.assertIn("COCOLO setup", self.screen)
        self.expect("signed in (plan: max, login: x)")
        self.expect("Everything looks good")
        path = self.home
        for part in (".local", "state", "codex-agents"):
            path /= part
            self.assertTrue(path.is_dir())
            self.assertFalse(path.is_symlink())
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        self.assertEqual(list(path.iterdir()), [])
        self.send("q")
        self.expect("Quit setup?")
        self.send("y")
        self.assertEqual(self.finish(), 130)
        self.assert_no_working_files_left()

    def test_quit_on_the_first_screen_changes_nothing(self) -> None:
        self.start(self.base)
        self.expect("Step 1 of 9")
        self.expect("Set up (recommended)")
        self.assertIn("COCOLO setup", self.screen)
        self.assertIn("private state folder", self.screen)
        self.assertNotIn("signed in (plan: max, login: x)", self.transcript)
        self.assertEqual(list(self.home.iterdir()), [])
        self.send("q")
        self.expect("Quit setup?")
        self.send("y")
        self.assertEqual(self.finish(), 130)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assert_no_working_files_left()

    def test_sigterm_during_a_slow_command_leaves_no_child(self) -> None:
        project, checks = self.make_project()
        self.start(project, {"FAKE_SLOW": "1"})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Path to operational-checks.json")
        self.send(f"{checks}\r")
        deadline = time.time() + 20
        while not self.slow_pid.exists() and time.time() < deadline:
            time.sleep(0.1)
        child = int(self.slow_pid.read_text())
        os.kill(child, 0)  # it is running
        os.kill(self.pid, signal.SIGTERM)
        self.assertEqual(self.finish(), 130)
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            self.fail("the slow child is still running")
        self.assert_no_working_files_left()

    @unittest.skipUnless(sys.platform == "darwin",
                         "operational checks use the macOS sandbox, so verify is not ready elsewhere")
    @__import__('test_framework').requirements('S13H-2', why_not_scenario='Bootstrap isolation contract, including historical and negative argv controls.')
    def test_full_run_leaves_no_bytecode_quotes_commands_and_cleans_up(self) -> None:
        # The Codex rule's replies come from the fake CLI (the runtime's account-home check
        # refuses a test HOME); test_install drives the real rule lifecycle in process.
        project, checks = self.make_project("my proj;x", self.non_temporary_base())
        self.env["FAKE_RULE"] = "missing"
        self.to_project_prompt(project)
        self.send("\r")
        self.expect("Path to operational-checks.json")
        self.send(f"{checks}\r")
        self.expect("fresh install is possible")
        self.send("\x1b[B\r\r")  # S4: Configure step by step, then Continue
        self.expect("Codex children")
        self.send("\r")
        self.expect("Looks right")
        self.send("\r")
        self.expect("Files to add")
        self.expect("Install now")
        self.send("\r")
        self.expect("Commit now")
        self.send("\r")
        self.expect("Verification passed")
        self.send("\r")
        self.expect("Register now")
        self.send("\x1b[B\r")
        self.expect("Start the attestation")
        self.send("\x1b[B\r")
        self.expect("Not chosen")
        self.send("\r")
        self.expect("Yes, allow these commands")
        self.assertIn("owner commands", self.screen)
        commands = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B|\r|\n|  +", " ", self.screen)
        self.assertIn("Every Codex session on this machine loads this rule", re.sub(" +", " ", commands))
        self.send("\x1b[B\x1b[B\r")
        self.expect("Codex commands rule: lines")
        self.send("q")
        self.expect("Yes, allow these commands")
        self.send("\x1b[B\r")
        self.expect("Rule created")
        self.send("\r")
        self.expect("Back to the main menu")
        self.assertIn("my\\ proj\\;x", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen))
        self.assertNotIn("codex -p orchestrator", self.screen.split("Codex, start")[-1][:60])
        final = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen.split("\x1b[2J")[-1]).replace("\r", "")
        self.assertIn("4. Install: installed and verified; committed", final)
        self.assertLess(final.index("7. Profile"), final.index("8. Commands: created"))
        self.assertLess(final.index("8. Commands"), final.index("How to use it"))
        self.assertLess(final.index("How to use it"), final.index("To remove everything"))
        self.assertRegex(final, r"To remove everything, including the Codex commands rule, run:\n"
                                r"\s+python3 -I -B -S .*install\.py.* remove --target ")
        self.assertEqual(final.count("To remove everything"), 1)
        self.assertRegex(final, r"to undo only the rule, delete:\n\s+\S*/\.codex/rules/agent-orchestration-[0-9a-f]{12}\.rules")
        self.assertRegex(final, r"and its copy:\n\s+\S*/\.codex/agent-orchestration/")
        self.send("\r")
        self.assertEqual(self.finish(), 0)
        cli = project / ".codex" / "orchestration" / "cli.py"
        # The rule was written by this checkout's own CLI, for this project.
        clone = str(ORCHESTRATION / "cli.py")
        rule_calls = self.rule_log.read_text().splitlines()
        self.assertEqual([call.split(clone + " ", 1)[1] for call in rule_calls if "install-codex-rule" in call],
                         [f"install-codex-rule --project-root {project} --print",
                          f"install-codex-rule --project-root {project}"])
        runs = self.py_log.read_text().split()
        self.assertTrue(runs and set(runs) == {"1"}, runs)
        self.assert_python_isolated()
        self.assert_no_working_files_left()
        # Owner commands ran this checkout's CLI with --project-root, never the project's copy.
        # ONE-4 (U1a): the clone's CLI operations run inside the wizard; the same argv text is in ops.log, not python-full.log.
        launched = self.py_full.read_text().splitlines() + (self.base / "ops.log").read_text().splitlines()
        ops = (self.base / "ops.log").read_text().splitlines()
        clone = str(ORCHESTRATION / "cli.py")
        owner = [line for line in ops if clone in line]
        self.assertTrue(any("host-command" in line for line in owner), ops)
        self.assertTrue(any("install-codex-rule" in line for line in owner), ops)
        self.assertFalse(any(str(cli) in line for line in launched), launched)
        status = subprocess.run(["git", "-C", str(project), "status", "--porcelain"],
                                capture_output=True, text=True, env=self.env).stdout
        self.assertEqual(status, "")

    @__import__('test_framework').requirements('S13H-2', why_not_scenario='Bootstrap isolation contract, including historical and negative argv controls.')
    def test_failure_summary_is_an_allowlist_and_never_echoes_output(self) -> None:
        project, checks = self.make_project()
        self.start(project, {"FAKE_FAIL": "1"})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Path to operational-checks.json")
        self.send(f"{checks}\r")
        self.expect("fresh install is possible")
        self.send("\x1b[B\r\r")  # S4: Configure step by step, then Continue
        for wait in ("Codex children", "Looks right", "Install now"):
            self.expect(wait)
            self.send("\r")
        self.expect("The install failed")
        self.expect("run it manually to see why")
        self.expect("Continue to the summary")
        self.send("\x1b[B\r")
        self.expect("Save a summary of what failed")
        self.send("\x1b[B\r")
        self.expect("Save the summary to")
        destination = self.base / "summary.txt"
        self.send(f"{destination}\r")
        self.expect("Saved a summary")
        self.send("\r")  # Continue: saving a summary does not end the wizard
        self.expect("Back to the main menu")
        self.send("\r")  # Exit
        self.assertEqual(self.finish(), 0)
        saved = destination.read_text()
        self.assertIn("exit code 2", saved)
        self.assertIn("install failed".lower(), saved.lower())
        for text in (saved, self.transcript):
            self.assertNotIn(TOKEN, text)
            self.assertNotIn("user@example.invalid", text)
        self.assertEqual(oct(destination.stat().st_mode & 0o777), "0o600")
        self.assert_python_isolated()
        self.assert_no_working_files_left()
        # Preview and install read one private snapshot of the chosen checks file, never the file.
        # ONE-4 (U1b): the installer runs inside the wizard; its argument text is in ops.log (top-level installer only).
        installs = [line for line in self.ops_lines() if str(SETUP.parent / "scripts" / "install.py") + " install" in line]
        self.assertEqual(len(installs), 2)
        for line in installs:
            self.assertNotIn(str(checks), line)
            self.assertRegex(line, SCRATCH_CONTAINER + r"/setup-[0-9a-f]+/inputs/operational-checks\.json")

    def commit_count(self, project: Path) -> int:
        return int(subprocess.run(["git", "-C", str(project), "rev-list", "--count", "HEAD"],
                                  capture_output=True, text=True, env=self.env).stdout.strip())

    def test_an_update_that_changes_nothing_offers_no_commit(self) -> None:
        project, checks = self.make_project()
        self.drive_to_commit_menu(project, checks)
        self.send("\r")
        self.finish_after_install()
        before = self.commit_count(project)
        self.assertEqual(before, 2)
        self.start(project)
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Update the install")
        self.send("\x1b[B\r")  # past "Update this project" (S1-U2)
        for wait in ("install can be updated", "Keep the existing configuration", "Install now"):
            self.expect(wait)
            self.send("\r")
        self.expect("Nothing to commit: the project already has these files committed")
        self.assertNotIn("Commit now", self.screen)
        self.assertNotIn("Next: commit the installed files", self.screen)
        final = self.finish_after_install()
        self.assertIn("nothing to commit", final)
        self.assertNotIn("commit failed", final)
        self.assertNotIn("The commit", final)
        self.assertEqual(self.commit_count(project), before)

    def test_a_helper_planted_during_the_run_stops_git_and_the_commit(self) -> None:
        project, checks = self.make_project()
        marker = self.base / "filter-ran"
        script = self.base / "filter.sh"
        script.write_text(f"#!/bin/sh\ntouch '{marker}'\ncat\n")
        script.chmod(0o755)
        (project / ".git" / "info").mkdir(exist_ok=True)
        (project / ".git" / "info" / "attributes").write_text("* filter=planted\n")
        before = self.commit_count(project)
        # The filter appears in .git/config right after the install, as a session opened on a
        # parent folder could do it.
        self.drive_to_commit_menu(project, checks, {"FAKE_PLANT": str(project), "FAKE_PLANT_SCRIPT": str(script)})
        self.assertIn("could not check whether installed files are ignored", self.screen)
        self.assertNotIn("Nothing to commit", self.screen)
        self.send("\r")  # Commit now
        # The status and detail arrive in separate terminal writes. Exercise
        # partial reads and wait for the detail rather than asserting mid-frame.
        original_read = os.read

        def read_part(fd: int, size: int) -> bytes:
            return original_read(fd, min(size, 16) if fd == self.fd else size)

        with mock.patch.object(os, "read", side_effect=read_part):
            self.expect("Not committed")
            self.expect("filter.planted.clean")
        plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen)
        self.assertIn("filter.planted.clean", plain)
        final = self.finish_after_install()
        self.assertNotIn("nothing to commit", final)
        self.assertEqual(self.commit_count(project), before)
        self.assertFalse(marker.exists(), "the planted filter ran")

    def test_helpers_in_the_project_settings_stop_setup_before_any_git_porcelain(self) -> None:
        project, checks = self.make_project()
        subprocess.run(["git", "-C", str(project), "config", "core.pager", "./pager.sh"],
                       check=True, env=self.env)
        self.to_project_prompt(project)
        self.send("\r")
        self.expect("Choose another path")
        plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B|\r|\n", " ", self.screen)
        self.assertIn("core.pager", plain)
        self.assertIn("will not run Git commands that could start them", re.sub(r"\s+", " ", plain))
        self.send("\x1b[B\r")
        self.assertEqual(self.finish(), 1)

    def test_only_paths_with_changes_are_committed(self) -> None:
        import json
        project, checks = self.make_project()
        routing_in = self.base / "par.json"
        routing_in.write_text(json.dumps({"version": 1, "roles": {}, "verifiers": {}}))
        with fixture_spawn_guard_state():  # D1727: fixture setup, before the wizard under test starts
            subprocess.run(
                [TRUSTED_PY, str(ROOT / "scripts" / "install.py"), "install", "--target", str(project),
                 "--project-agent-routing", str(routing_in), "--operational-checks", str(checks), "--apply"],
                check=True, capture_output=True, env=self.env)
            subprocess.run(["git", "-C", str(project), "add", "-A"], check=True, env=self.env)
            subprocess.run(["git", "-C", str(project), "commit", "-qm", "adopt"], check=True, env=self.env)
            before = self.commit_count(project)
        self.start(project)
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Update the install")
        self.send("\x1b[B\r")  # past "Update this project" (S1-U2)
        for wait in ("install can be updated", "Codex children", "Looks right", "Install now"):
            self.expect(wait)
            self.send("\r")
        self.expect("Commit now")
        plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen)
        self.assertIn("Only these 1 paths", plain)
        self.assertIn(".codex/orchestration/provider-routing.json", plain)
        self.assertNotIn("install-manifest.json", plain)
        self.send("\r")
        final = self.finish_after_install()
        self.assertIn("; committed", final)
        with fixture_spawn_guard_state():  # D1727: reading the result back, after the wizard ended
            self.assertEqual(self.commit_count(project), before + 1)
            changed = subprocess.run(
                ["git", "-C", str(project), "show", "--name-only", "--format=", "HEAD"],
                capture_output=True, text=True, env=self.env).stdout.split()
        self.assertEqual(changed, [".codex/orchestration/provider-routing.json"])

    def failed_install_to_summary_menu(self, project: Path, checks: Path) -> None:
        self.start(project, {"FAKE_FAIL": "1"})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Path to operational-checks.json")
        self.send(f"{checks}\r")
        self.expect("fresh install is possible")
        self.send("\x1b[B\r\r")  # S4: Configure step by step, then Continue
        for wait in ("Codex children", "Looks right", "Install now"):
            self.expect(wait)
            self.send("\r")
        self.expect("Continue to the summary")
        self.send("\x1b[B\r")
        self.expect("Save a summary of what failed")
        self.send("\x1b[B\r")
        self.expect("Save the summary to")

    def test_summary_defaults_to_the_home_folder(self) -> None:
        project, checks = self.make_project()
        self.failed_install_to_summary_menu(project, checks)
        self.assertIn(str(self.home / "agent-orchestration-setup-summary.txt"),
                      re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen))
        self.send("\r")
        self.expect("Saved a summary")
        self.send("\r")  # Continue: saving a summary does not end the wizard
        self.expect("Back to the main menu")
        self.send("\r")  # Exit
        self.assertEqual(self.finish(), 0)
        self.assertTrue((self.home / "agent-orchestration-setup-summary.txt").is_file())
        self.assertFalse((project / "agent-orchestration-setup-summary.txt").exists())
        self.assertFalse((ROOT / "agent-orchestration-setup-summary.txt").exists())

    def test_summary_inside_a_git_working_tree_asks_first(self) -> None:
        project, checks = self.make_project()
        self.failed_install_to_summary_menu(project, checks)
        destination = project / "summary.txt"
        self.send(f"{destination}\r")
        self.expect("inside a Git working tree")
        self.expect("Save it here anyway")
        self.assertFalse(destination.exists())
        self.send("\x1b[B\r")  # save it here anyway
        self.expect("Saved a summary")
        self.send("\r")  # Continue: saving a summary does not end the wizard
        self.expect("Back to the main menu")
        self.send("\r")  # Exit
        self.assertEqual(self.finish(), 0)
        self.assertTrue(destination.is_file())

    def test_summary_path_with_a_control_character_is_refused(self) -> None:
        project, checks = self.make_project()
        self.failed_install_to_summary_menu(project, checks)
        destination = self.base / "summary-bad.txt"
        self.wait_for_line_editor()  # Ctrl-V must reach the line editor, not the terminal's line mode.
        self.send(f"{self.base}/sum\x16\x01mary.txt\r")  # Ctrl-V Ctrl-A types a control character
        self.expect("control character")
        self.assertFalse(any(self.base.glob("sum*mary.txt")))
        self.assertFalse(destination.exists())
        self.send("\r")  # Continue: saving a summary does not end the wizard
        self.expect("Back to the main menu")
        self.send("\r")  # Exit
        self.assertEqual(self.finish(), 0)

    def to_failed_billing(self, fails: int) -> None:
        project, checks = self.make_project()
        self.drive_to_commit_menu(project, checks, {
            "FAKE_ATTEST": str(self.base / "attest.count"), "FAKE_ATTEST_FAILS": str(fails)})
        self.send("\r")
        self.expect("Continue")
        self.send("\r")
        self.expect("Register now")
        self.send("\x1b[B\r")
        self.expect("Start the attestation")
        self.send("\r")
        self.expect("attest stub run 1")
        self.expect("Press Enter to continue")
        self.send("\r")
        self.expect("Try again")

    def test_a_failed_attestation_offers_try_again_and_succeeds_on_retry(self) -> None:
        self.to_failed_billing(1)
        self.settle()
        self.assertIn("Skip for now", self.screen)
        self.assertIn("Back to the main menu", self.screen)
        self.send("\r")  # Try again is the default
        self.expect("attest stub run 2")
        self.expect("Press Enter to continue")
        self.send("\r")
        self.expect("attest.py ran")

    def test_back_to_the_main_menu_after_a_failure_then_another_option_works(self) -> None:
        self.to_failed_billing(1)
        self.send("\x1b[B\x1b[B\r")  # Back to the main menu
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Update the install")  # the existing-install menu, not the summary
        self.assertNotIn("Exit", self.screen)
        self.send("\x1b[B\x1b[B\x1b[B\r")  # Re-run the billing attestation only
        self.expect("Start the attestation")
        self.send("\r")
        self.expect("attest stub run 2")
        self.expect("Press Enter to continue")
        self.send("\r")
        self.expect("attest.py ran")
        self.send("\r")
        self.expect("Back to the main menu")
        self.send("\r")
        self.assertEqual(self.finish(), 0)

    def test_the_wizard_only_ends_on_quit_after_failures(self) -> None:
        self.to_failed_billing(2)
        self.send("\x1b[B\x1b[B\r")  # Back to the main menu
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Update the install")
        self.send("\x1b[B\x1b[B\x1b[B\r")  # Re-run the billing attestation only
        self.expect("Start the attestation")
        self.send("\r")
        self.expect("attest stub run 2")
        self.expect("Press Enter to continue")
        self.send("\r")
        self.expect("Try again")
        self.settle()
        self.assertNotIn("Skip for now", self.screen)  # attestation-only has nothing to skip to
        self.send("\x1b[B\r")  # Back to the main menu
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Update the install")
        self.settle()
        self.assertGreater(self.pid, 0)  # still running: a failure never ended the wizard
        self.send("\x1b[B\x1b[B\x1b[B\x1b[B\x1b[B\x1b[B\x1b[B\r")  # Quit
        self.expect("Stopped.")
        self.assertEqual(self.finish(), 0)

    def test_failure_menu_defaults_to_the_main_menu_and_the_summary_can_go_back(self) -> None:
        project, checks = self.make_project()
        self.start(project, {"FAKE_FAIL": "1"})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Path to operational-checks.json")
        self.send(f"{checks}\r")
        self.expect("fresh install is possible")
        self.send("\x1b[B\r\r")  # S4: Configure step by step, then Continue
        for wait in ("Codex children", "Looks right", "Install now"):
            self.expect(wait)
            self.send("\r")
        self.expect("Back to the main menu")
        self.send("\r")  # the default: back, not the summary
        self.choose_project()
        self.expect("Path to operational-checks.json")
        self.send(f"{checks}\r")
        self.expect("fresh install is possible")
        self.send("\x1b[B\r\r")  # S4: Configure step by step, then Continue
        for wait in ("Codex children", "Looks right", "Install now"):
            self.expect(wait)
            self.send("\r")
        self.expect("Continue to the summary")
        self.send("\x1b[B\r")
        self.expect("Save a summary of what failed")
        self.settle()
        self.assertIn("Back to the main menu", self.screen)
        self.send("\x1b[B\x1b[B\r")  # Back to the main menu from the summary
        self.expect("Project path")
        self.send("q\r")
        self.expect("Quit setup?")  # only an explicit quit ends the script
        self.send("y")
        self.assertEqual(self.finish(), 130)

    @unittest.skipUnless(sys.platform == "darwin",
                         "operational checks use the macOS sandbox, so verify is not ready elsewhere")
    def test_replace_a_lost_owner_key_is_offered_and_can_be_backed_out_of(self) -> None:
        import json
        project, checks = self.make_project(base=self.non_temporary_base())
        routing_in = self.base / "par.json"
        routing_in.write_text(json.dumps({"version": 1, "roles": {}, "verifiers": {}}))
        subprocess.run(
            [TRUSTED_PY, str(ROOT / "scripts" / "install.py"), "install", "--target", str(project),
             "--project-agent-routing", str(routing_in), "--operational-checks", str(checks), "--apply"],
            check=True, capture_output=True, env=self.env)
        self.start(project, {"FAKE_RULE": "missing"})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Replace a lost owner key")
        self.send("\x1b[B\x1b[B\x1b[B\x1b[B\x1b[B\r")
        self.expect("Use this only if you can no longer unlock your owner key")
        self.expect("Replace the owner key")
        self.send("\x1b[B\r")  # Back to the main menu
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Update the install")
        self.send("\x1b[B\x1b[B\x1b[B\x1b[B\x1b[B\x1b[B\x1b[B\r")  # Quit
        self.expect("Stopped.")
        self.assertEqual(self.finish(), 0)

    def test_changing_the_passphrase_hands_over_retries_and_backing_out_runs_nothing(self) -> None:
        """W7.4 (S5): the menu's passphrase change hands the terminal to attest.py --change-passphrase;
        backing out runs nothing; a failed change offers Try again; a finished one says so. (attest.py
        finds the key in the account's real ~/.ssh, so the passphrase itself is tested in test_attest.)"""
        import json
        project, checks = self.make_project(base=self.non_temporary_base())
        routing_in = self.base / "par.json"
        routing_in.write_text(json.dumps({"version": 1, "roles": {}, "verifiers": {}}))
        subprocess.run(
            [TRUSTED_PY, str(ROOT / "scripts" / "install.py"), "install", "--target", str(project),
             "--project-agent-routing", str(routing_in), "--operational-checks", str(checks), "--apply"],
            check=True, capture_output=True, env=self.env)
        count = self.base / "attest.count"
        self.start(project, {"FAKE_ATTEST": str(count), "FAKE_ATTEST_FAILS": "1"})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Change the owner key passphrase")
        self.send("\x1b[B\x1b[B\x1b[B\x1b[B\r")
        self.expect("this wizard never sees them")
        self.send("\x1b[B\r")  # Back to the main menu: attest.py never ran
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Change the owner key passphrase")
        self.assertFalse(count.exists())
        self.send("\x1b[B\x1b[B\x1b[B\x1b[B\r")
        self.expect("Change the passphrase")
        self.send("\r")
        self.expect("attest stub run 1")
        self.expect("Press Enter to continue")
        self.send("\r")
        self.expect("did not finish cleanly (exit code 1")
        self.expect("Try again")
        self.send("\r")
        self.expect("attest stub run 2")
        self.expect("Press Enter to continue")
        self.send("\r")
        self.expect("The owner key passphrase was changed.")
        self.send("\r")  # Continue
        self.expect("Back to the main menu")
        self.send("\r")  # Exit
        self.assertEqual(self.finish(), 0)
        handoffs = [line for line in self.ops_lines() if "attest.py --" in line]  # ONE-4 (U1b): in-process hand-offs
        self.assertEqual(2, len(handoffs))
        self.assertTrue(all(line.endswith("scripts/attest.py --change-passphrase") for line in handoffs), handoffs)

    @unittest.skipUnless(sys.platform == "darwin",
                         "operational checks use the macOS sandbox, so verify is not ready elsewhere")
    def test_verify_retry_back_and_the_summary_return_to_the_menu(self) -> None:
        import json
        project, checks = self.make_project(base=self.non_temporary_base())
        routing_in = self.base / "par.json"
        routing_in.write_text(json.dumps({"version": 1, "roles": {}, "verifiers": {}}))
        subprocess.run(
            [TRUSTED_PY, str(ROOT / "scripts" / "install.py"), "install", "--target", str(project),
             "--project-agent-routing", str(routing_in), "--operational-checks", str(checks), "--apply"],
            check=True, capture_output=True, env=self.env)  # left uncommitted: verification fails
        self.start(project, {"FAKE_RULE": "missing"})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Verify the install only")
        self.send("\x1b[B\x1b[B\r")
        self.expect("Try again")
        self.send("\r")  # Try again: still failing, so the menu comes back
        self.expect("Try again")
        self.send("\x1b[B\r")  # Back to the main menu
        self.expect("Another folder...")  # the project is in the list now
        subprocess.run(["git", "-C", str(project), "add", "-A"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(project), "commit", "-qm", "install"], check=True, env=self.env)
        self.send("\r")
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Verify the install only")
        self.send("\x1b[B\x1b[B\r")
        self.expect("Codex commands rule: missing")
        self.expect("Continue")
        self.send("\r")
        self.expect("Back to the main menu")  # the final summary
        self.settle()
        self.assertNotIn("Save a summary of what failed", self.screen)  # the old failures are gone
        self.send("\x1b[B\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Update the install")
        self.send("\x1b[B\x1b[B\x1b[B\x1b[B\x1b[B\x1b[B\x1b[B\r")  # Quit
        self.expect("Stopped.")
        self.assertEqual(self.finish(), 0)

    def test_going_back_does_not_leak_the_last_attempts_choices_into_the_next(self) -> None:
        project, checks = self.make_project()
        self.start(project, {"FAKE_ATTEST": str(self.base / "attest.count"), "FAKE_ATTEST_FAILS": "1"})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Path to operational-checks.json")
        self.send(f"{checks}\r")
        self.expect("fresh install is possible")
        self.send("\x1b[B\r\r")  # S4: Configure step by step, then Continue
        self.expect("Codex children")
        self.send("\x1b[B\x1b[B\x1b[B\x1b[B\x1b[B \r")  # also turn on bridging to Claude
        self.expect("Looks right")
        self.send("\r")
        self.expect("Install now")
        self.send("\r")
        self.expect("Commit now")
        self.send("\r")
        self.expect("Continue")
        self.send("\r")
        self.expect("Register now")
        self.send("\x1b[B\r")
        self.expect("Start the attestation")
        self.send("\r")
        self.expect("attest stub run 1")
        self.expect("Press Enter to continue")
        self.send("\r")
        self.expect("Try again")
        self.send("\x1b[B\x1b[B\r")  # Back to the main menu
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Update the install")
        self.send("\x1b[B\x1b[B\x1b[B\r")  # a different mode: attestation only
        self.expect("Start the attestation")
        self.send("\r")
        self.expect("Press Enter to continue")
        self.send("\r")
        self.expect("attest.py ran")
        self.send("\r")
        self.expect("Back to the main menu")
        self.settle()
        plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen)
        # This attempt never chose bridging, so the earlier attempt's profile choice must be gone.
        self.assertIn("bridging was not chosen", plain.replace("\r\n", " "))
        self.assertNotIn("orchestrator profile is missing", plain.replace("\r\n", " "))
        self.send("\r")
        self.assertEqual(self.finish(), 0)

    @unittest.skipUnless(sys.platform.startswith("linux"),
                         "the wizard's basic tools come from the system folders, so only Linux says Linux")
    def test_linux_warns_that_operational_checks_need_macos(self) -> None:
        self.start(self.base)
        self.expect("Operational checks need macOS today")
        self.expect("known limitation")
        self.assertNotIn("FAIL", self.screen)
        self.send("q")
        self.expect("Quit setup?")
        self.send("y")
        self.assertEqual(self.finish(), 130)

    def project_under_home(self) -> tuple[Path, Path]:
        project, checks = self.make_project("staging")
        (self.home / "Code").mkdir()
        moved = self.home / "Code" / "proj"
        project.rename(moved)
        return moved, checks

    def test_home_markers_in_the_project_path_are_expanded(self) -> None:
        for typed in ("~/Code/proj", "$HOME/Code/proj", "${HOME}/Code/proj", "'~/Code/proj'"):
            with self.subTest(typed=typed):
                self.setUp()
                project, _ = self.project_under_home()
                self.to_project_prompt(project)
                self.send(f"{typed}\r")
                self.expect("Path to operational-checks.json")
                self.assertNotIn("Cannot open", self.screen)
                self._reap()
                self.pid = 0

    def remembered(self, *projects: Path) -> Path:
        """Projects setup already set up, as it lists them in the records' installer folder."""
        installer = self.home / ".local" / "state" / "codex-agents" / "installer"
        installer.mkdir(parents=True, mode=0o700, exist_ok=True)
        for folder in (installer.parent, installer):
            folder.chmod(0o700)
        for project in projects:
            manifest = project / ".codex" / "orchestration" / "install-manifest.json"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text("{}\n")
        listed = installer / "setup-projects"
        listed.write_text("".join(f"{project}\n" for project in projects) + "relative/is-skipped\n")
        return listed

    def test_projects_set_up_before_are_offered_in_a_list(self) -> None:
        first, _ = self.make_project("first")
        second, _ = self.make_project("second")
        gone = self.base / "gone"
        self.remembered(first, second)
        listed = self.home / ".local" / "state" / "codex-agents" / "installer" / "setup-projects"
        listed.write_text(listed.read_text() + f"{gone}\n")  # removed since: not offered
        self.start(second)
        self.expect("Everything looks good")
        self.send("\r")
        self.expect("Another folder...")
        plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen)
        self.assertIn(str(first), plain)
        self.assertIn(str(second), plain)
        self.assertNotIn("(this folder)", plain)  # already in the list
        self.assertNotIn(str(gone), plain)
        self.assertNotIn("is-skipped", plain)
        self.assertNotIn("Project path", plain)
        self.send("\x1b[B\r")  # the second project
        self.expect("An existing install was found")
        self.expect(f"Project: {second}")
        self.assertEqual([str(second), str(first)], listed.read_text().splitlines()[:2])  # chosen first now

    def test_another_folder_asks_for_a_path(self) -> None:
        first, _ = self.make_project("first")
        self.remembered(first)
        other, _ = self.make_project("other")
        self.start(other)
        self.expect("Everything looks good")
        self.send("\r")
        self.expect("Another folder...")
        self.assertIn(f"{other} (this folder)", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen))
        self.send("\x1b[B\x1b[B\r")  # past the remembered project and this folder
        self.expect("Project path")

    def test_started_from_the_orchestrator_it_suggests_no_project_and_refuses_itself(self) -> None:
        # The first real install: Enter at the project question installed into this repository.
        self.start(ROOT)
        self.expect("Everything looks good")
        self.send("\r")
        self.expect("(type or paste the full path)")
        self.send("\r")  # nothing typed: asked again, nothing previewed
        self.expect("(type or paste the full path)")
        self.send(f"{ROOT}\r")
        self.expect("this orchestrator's own folder")
        self.assertFalse(any("install.py" in line for line in self.py_full.read_text().splitlines() + self.ops_lines()))

    def test_question_mark_shows_what_ran_in_the_step(self) -> None:
        project, _ = self.make_project("first")
        self.remembered(project)
        self.start(project)
        self.expect("Everything looks good")
        self.send("?")
        self.expect("What ran in this step, in order:")
        self.expect("Command output is kept private")
        self.send("\r")
        self.expect("Everything looks good")
        self.assertNotIn("? what ran", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen).split(
            "Everything looks good")[0])

    def test_a_lost_tilde_is_reported_exactly_and_offered_back(self) -> None:
        project, checks = self.project_under_home()
        self.to_project_prompt(project)
        self.send("/Code/proj\r")
        self.expect("Cannot open")
        self.expect("Choose another path")
        plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen)
        self.assertIn("Cannot open: [/Code/proj]", plain)
        self.assertIn("Type the full path, for example /Users/<you>/projects/app. Tab completes paths.", plain)
        self.assertIn(f"that path does not exist, but this one does: {project}".lower(), plain.lower())
        self.assertIn("Use the path shown above", plain)
        self.send("\r")
        self.expect("Path to operational-checks.json")

    def test_cannot_open_without_a_home_match_offers_no_guess(self) -> None:
        project, _ = self.project_under_home()
        self.to_project_prompt(project)
        self.send("~/Code/nowhere\r")
        self.expect("Cannot open")
        self.expect("Choose another path")
        plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen)
        self.assertIn(f"Cannot open: [{self.home}/Code/nowhere]", plain)
        self.assertIn("You typed: [~/Code/nowhere]", plain)
        self.assertIn("Tab completes paths", plain)
        self.assertNotIn("but this one does", plain)
        self.assertNotIn("Use the path shown above", plain)

    def drive_to_commit_menu(self, project: Path, checks: Path, extra_env: dict | None = None) -> None:
        self.start(project, extra_env)
        self.expect("Everything looks good")
        self.continue_to_commit_menu(checks)

    def continue_to_commit_menu(self, checks: Path) -> None:
        self.send("\r")
        self.choose_project()
        self.expect("Path to operational-checks.json")
        self.send(f"{checks}\r")
        self.expect("fresh install is possible")
        self.send("\x1b[B\r\r")  # S4: Configure step by step, then Continue
        for wait in ("Codex children", "Looks right", "Install now"):
            self.expect(wait)
            self.send("\r")
        self.expect("Commit now")

    def finish_after_install(self, trusted: bool = TRUSTED_PYTHON, temporary: bool = True) -> str:
        """Skip the collector, billing, profile and commands steps; return the final screen."""
        self.expect("Continue")
        self.send("\r")
        self.expect("Register now")
        self.send("\x1b[B\r")
        self.expect("Start the attestation")
        self.send("\x1b[B\r")
        self.expect("Not chosen")
        self.send("\r")
        if temporary:
            # Test projects live in the system temp folder, which never gets a rule.
            self.expect("This project is in a temporary folder")
        elif trusted:
            self.expect("No, not now")
        else:
            self.expect("This Python cannot be trusted")
        self.send("\r")
        self.expect("remove --target")
        self.settle()
        final = self.screen.split("\x1b[2J")[-1]
        self.send("\r")
        self.assertEqual(self.finish(), 0)
        return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", final).replace("\r", "")

    def test_summary_says_not_committed_and_lists_what_is_left(self) -> None:
        project, checks = self.make_project()
        self.drive_to_commit_menu(project, checks)
        self.send("\x1b[B\r")
        final = self.finish_after_install()
        self.assertIn("not committed (you chose to commit yourself)", final)
        self.assertIn("Left uncommitted in the project:", final)
        self.assertIn(".agents/skills/", final)
        self.assertRegex(final, r"\.\.\. and \d+ more")
        self.assertNotIn("commit failed", final)
        status = subprocess.run(["git", "-C", str(project), "status", "--porcelain"],
                                capture_output=True, text=True, env=self.env).stdout
        self.assertNotEqual(status, "")

    def test_the_hooks_are_offered_for_trust_only_after_the_runtime_check(self) -> None:
        project, checks = self.make_project()
        self.start(project)
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Path to operational-checks.json")
        self.send(f"{checks}\r")
        self.expect("fresh install is possible")
        self.send("\x1b[B\r\r")  # S4: Configure step by step, then Continue
        for wait in ("Codex children", "Looks right"):
            self.expect(wait)
            self.send("\r")
        self.expect("Close every Codex session in this project first.")
        self.expect("Install now")
        self.send("\r")
        self.expect("Commit now")
        plain = re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen))
        self.assertIn("In Codex, open /hooks and trust the orchestrator's learning hooks (main checkout only)", plain)
        self.assertNotIn("Do not trust", plain)
        self.send("\x1b[B\r")
        self.finish_after_install()

    def test_a_file_planted_in_the_orchestration_folder_stops_the_install(self) -> None:
        project, checks = self.make_project()
        planted = project / ".codex" / "orchestration"
        planted.mkdir(parents=True)
        (planted / "socket.py").write_text("raise SystemExit(1)\n")
        # Committed, as a session could have done before the install: the tree is clean.
        subprocess.run(["git", "-C", str(project), "add", "-f", ".codex"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(project), "commit", "-qm", "planted"], check=True, env=self.env)
        self.start(project)
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Path to operational-checks.json")
        self.send(f"{checks}\r")
        self.expect("holds files the orchestrator does not install")
        plain = re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen))
        self.assertNotIn("open /hooks", plain)
        self.assertFalse((project / ".codex" / "hooks.json").exists())
        self.assertFalse((project / ".codex" / "orchestration" / "install-manifest.json").exists())

    def test_a_failed_path_helper_stages_and_commits_nothing(self) -> None:
        project, checks = self.make_project()
        self.start(project, {"FAKE_PJ_FAIL": "1"})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Path to operational-checks.json")
        self.send(f"{checks}\r")
        self.expect("fresh install is possible")
        self.send("\x1b[B\r\r")  # S4: Configure step by step, then Continue
        for wait in ("Codex children", "Looks right", "Install now"):
            self.expect(wait)
            self.send("\r")
        self.expect("commit failed: no paths to commit")
        self.expect("Continue")
        self.assertNotIn("Commit now", self.screen)
        final = self.finish_after_install()
        self.assertIn("commit failed", final)
        count = subprocess.run(["git", "-C", str(project), "rev-list", "--count", "HEAD"],
                               capture_output=True, text=True, env=self.env).stdout.strip()
        self.assertEqual(count, "1")
        staged = subprocess.run(["git", "-C", str(project), "diff", "--cached", "--name-only"],
                                capture_output=True, text=True, env=self.env).stdout
        self.assertEqual(staged, "")

    def test_wildcard_named_obsolete_file_is_removed_without_touching_its_neighbour(self) -> None:
        import hashlib
        import json
        project, checks = self.make_project()
        routing_in = self.base / "par.json"
        routing_in.write_text(json.dumps({"version": 1, "roles": {}, "verifiers": {}}))
        subprocess.run(
            [TRUSTED_PY, str(ROOT / "scripts" / "install.py"), "install", "--target", str(project),
             "--project-agent-routing", str(routing_in), "--operational-checks", str(checks), "--apply"],
            check=True, capture_output=True, env=self.env)
        (project / ".codex" / "local*").write_text("local\n")
        (project / ".codex" / "local-other").write_text("other\n")
        manifest = project / ".codex" / "orchestration" / "install-manifest.json"
        data = json.loads(manifest.read_text())
        data["files"][".codex/local*"] = hashlib.sha256(b"local\n").hexdigest()
        manifest.write_text(json.dumps(data, indent=2))
        subprocess.run(["git", "-C", str(project), "add", "-A"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(project), "commit", "-qm", "adopt"], check=True, env=self.env)
        self.start(project)
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Update the install")
        self.send("\x1b[B\r")  # past "Update this project" (S1-U2)
        for wait in ("install can be updated", "Codex children", "Looks right", "Install now"):
            self.expect(wait)
            self.send("\r")
        self.expect("Commit now")
        self.assertIn(".codex/local*", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen))
        self.send("\r")
        final = self.finish_after_install()
        self.assertIn("; committed", final)
        tracked = subprocess.run(["git", "-C", str(project), "ls-files"],
                                 capture_output=True, text=True, env=self.env).stdout.splitlines()
        self.assertNotIn(".codex/local*", tracked)
        self.assertIn(".codex/local-other", tracked)
        self.assertEqual((project / ".codex" / "local-other").read_text(), "other\n")
        status = subprocess.run(["git", "-C", str(project), "status", "--porcelain"],
                                capture_output=True, text=True, env=self.env).stdout
        self.assertEqual(status, "")

    def test_the_commit_never_runs_project_hooks(self) -> None:
        project, checks = self.make_project()
        ran = self.base / "hook-ran"
        for hooks in (project / ".git" / "hooks", project / "githooks"):
            hooks.mkdir(exist_ok=True)
            for name in ("pre-commit", "prepare-commit-msg", "commit-msg", "post-commit"):
                (hooks / name).write_text(f"#!/bin/sh\necho {name} >> '{ran}'\nexit 1\n")
                (hooks / name).chmod(0o755)
        with fixture_spawn_guard_state():  # D1727: fixture setup, before the wizard under test starts
            subprocess.run(["git", "-C", str(project), "config", "core.hooksPath", "githooks"],
                           check=True, env=self.env)
        self.drive_to_commit_menu(project, checks)
        plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen)
        self.assertIn("Setup commits with Git's plumbing commands only", re.sub(r"\s+", " ", plain))
        self.send("\r")
        final = self.finish_after_install()
        self.assertIn("; committed", final)
        self.assertFalse(ran.exists(), "a project hook ran")

    def test_summary_says_commit_failed_when_git_refuses(self) -> None:
        project, checks = self.make_project()
        # Signing is switched off for the commit, so a signing setting never stops it.
        subprocess.run(["git", "-C", str(project), "config", "commit.gpgSign", "true"], check=True, env=self.env)
        self.drive_to_commit_menu(project, checks, {"GIT_AUTHOR_NAME": "", "GIT_COMMITTER_NAME": ""})
        self.send("\r")
        self.expect("Git identity")
        final = self.finish_after_install()
        self.assertIn("commit failed", final)
        self.assertNotIn("not committed", final)
        self.assertIn("Left uncommitted in the project:", final)

    @__import__('test_framework').requirements('S13H-2', why_not_scenario='Bootstrap isolation contract, including historical and negative argv controls.')
    def test_a_modified_orchestrator_is_never_run(self) -> None:
        project, checks = self.make_project()
        self.drive_to_commit_menu(project, checks, {"FAKE_ATTEST": str(self.base / "attest.count")})
        self.send("\r")
        self.finish_after_install()
        cli = project / ".codex" / "orchestration" / "cli.py"
        cli.write_text(cli.read_text() + "\nprint('changed')\n")
        subprocess.run(["git", "-C", str(project), "commit", "-qam", "change"], check=True, env=self.env)
        self.py_args.write_text("")
        self.start(project, {"FAKE_ATTEST": str(self.base / "attest.count")})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Update the install")
        self.send("\x1b[B\x1b[B\x1b[B\r")  # Re-run the billing attestation only
        self.expect("Start the attestation")
        self.send("\r")
        self.expect("does not match this setup")
        self.expect(".codex/orchestration/cli.py differs")  # the reason line may arrive later
        self.assertFalse((self.base / "attest.count").exists(), "attest.py ran")
        self.send("\r")
        self.expect("Back to the main menu")
        self.send("\r")
        self.assertEqual(self.finish(), 0)
        self.assertFalse(any("cli.py" in line for line in self.py_args.read_text().splitlines()))
        self.assert_python_isolated()

    def test_commit_stages_updated_files_and_provider_routing(self) -> None:
        project, checks = self.make_project()
        self.drive_to_commit_menu(project, checks)
        self.send("\r")
        final = self.finish_after_install()
        # A project in a temporary folder is told why and gets no rule.
        self.assertIn("8. Commands: project in a temporary folder", final)
        self.assertIn("This project is in a temporary folder, so Codex sessions cannot", final)
        self.assertNotIn("to undo only the rule, delete:", final)
        self.assertFalse((self.home / ".codex").exists())
        self.assertIn("; committed", final)
        self.assertNotIn("not committed", final)
        self.assertNotIn("Left uncommitted", final)
        tracked = subprocess.run(["git", "-C", str(project), "ls-files"],
                                 capture_output=True, text=True, env=self.env).stdout.split()
        self.assertIn(".codex/orchestration/provider-routing.json", tracked)
        self.assertIn(".codex/orchestration/install-manifest.json", tracked)
        status = subprocess.run(["git", "-C", str(project), "status", "--porcelain"],
                                capture_output=True, text=True, env=self.env).stdout
        self.assertEqual(status, "")

    def test_a_stale_rule_left_unchanged_keeps_its_undo_instruction(self) -> None:
        import hashlib
        project, checks = self.make_project(base=self.non_temporary_base())
        digest = hashlib.sha256(str(project.resolve()).encode()).hexdigest()[:12]
        self.drive_to_commit_menu(project, checks, {"FAKE_RULE": "stale"})
        self.send("\r")
        self.expect("Continue")
        self.send("\r")
        self.expect("Register now")
        self.send("\x1b[B\r")
        self.expect("Start the attestation")
        self.send("\x1b[B\r")
        self.expect("Not chosen")
        self.send("\r")
        self.expect("Leave it unchanged")
        self.assertIn("differs", self.screen)
        self.send("\r")
        self.expect("remove --target")
        self.settle()
        final = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "",
                       self.screen.split("\x1b[2J")[-1]).replace("\r", "")
        self.send("\r")
        self.assertEqual(self.finish(), 0)
        self.assertIn("8. Commands: exists, differs, left alone", final)
        self.assertIn("rule for this project is stale", final)
        self.assertNotIn("until the Codex commands rule exists", final)
        self.assertRegex(final, r"to undo only the rule, delete:\n\s+\S*/\.codex/rules/agent-orchestration-"
                         + digest + r"\.rules")
        self.assertNotIn("install-codex-rule", self.rule_log.read_text())  # left unchanged

    def test_verify_reports_the_codex_commands_rule_without_writing_it(self) -> None:
        import json
        project, checks = self.make_project(base=self.non_temporary_base())
        routing_in = self.base / "par.json"
        routing_in.write_text(json.dumps({"version": 1, "roles": {}, "verifiers": {}}))
        subprocess.run(
            [TRUSTED_PY, str(ROOT / "scripts" / "install.py"), "install", "--target", str(project),
             "--project-agent-routing", str(routing_in), "--operational-checks", str(checks), "--apply"],
            check=True, capture_output=True, env=self.env)
        subprocess.run(["git", "-C", str(project), "add", "-A"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(project), "commit", "-qm", "install"], check=True, env=self.env)
        self.start(project, {"FAKE_RULE": "missing"})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Verify the install only")
        self.send("\x1b[B\x1b[B\r")
        self.expect("Codex commands rule: missing")
        self.expect("Continue")
        self.send("\r")
        self.expect("remove --target")
        self.settle()
        final = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "",
                       self.screen.split("\x1b[2J")[-1]).replace("\r", "")
        self.send("\r")
        self.assertEqual(self.finish(), 0)
        self.assertIn("8. Commands: missing", final)
        self.assertIn("Codex sessions cannot reach the orchestrator", final)
        self.assertNotIn("to undo only the rule, delete:", final)
        self.assertFalse((self.home / ".codex").exists())

    @unittest.skipUnless(RULE_MAY_NAME_TRUSTED_PY,
                         "host-command checks the interpreter before the Codex home; none here passes")
    def test_an_unsupported_codex_home_is_explained_with_its_fix(self) -> None:
        import json
        project, checks = self.make_project(base=self.non_temporary_base())
        routing_in = self.base / "par.json"
        routing_in.write_text(json.dumps({"version": 1, "roles": {}, "verifiers": {}}))
        subprocess.run(
            [TRUSTED_PY, str(ROOT / "scripts" / "install.py"), "install", "--target", str(project),
             "--project-agent-routing", str(routing_in), "--operational-checks", str(checks), "--apply"],
            check=True, capture_output=True, env=self.env)
        subprocess.run(["git", "-C", str(project), "add", "-A"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(project), "commit", "-qm", "install"], check=True, env=self.env)
        # The real CLI, with HOME pointed at a test folder: not the account's home folder.
        self.start(project)
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # S4: Configure opens the menu below
        self.expect("Verify the install only")
        self.send("\x1b[B\x1b[B\r")
        self.expect("cannot be used with this Codex setup")
        self.expect("Continue")
        plain = re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B", "", self.screen))
        self.assertIn("HOME is not this account's home folder", plain)
        self.assertIn("run setup with HOME set to your own home folder", plain)
        self.assertNotIn("may be older", plain)
        self.send("\r")
        self.expect("Back to the main menu")
        self.send("\r")
        self.assertEqual(self.finish(), 0)
        self.assertFalse((self.home / ".codex").exists())

    def test_an_untrusted_python_is_explained_and_nothing_is_written(self) -> None:
        project, checks = self.make_project(base=self.non_temporary_base())
        self.drive_to_commit_menu(project, checks, {"FAKE_UNTRUSTED": "1"})
        self.send("\r")
        final = self.finish_after_install(trusted=False, temporary=False)
        self.assertIn("8. Commands: not checked", final)
        self.assertIn("until the Codex commands rule exists", final)
        self.assertNotIn("to undo only the rule, delete:", final)
        self.assertFalse((self.home / ".codex").exists())

    def test_path_starting_with_a_dash_is_resolved(self) -> None:
        (self.base / "-odd").mkdir()
        self.start(self.base)
        self.expect("Everything looks good")
        self.send("\r")
        self.expect("Project path")
        self.send("-odd\r")
        self.expect("not inside a Git working tree")
        self.assertNotIn("Cannot open", self.screen)


if __name__ == "__main__":
    unittest.main()
