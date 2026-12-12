"""GL-STORE-9 Y7/Z8: closed, named inventory of runtime process boundaries."""
import importlib.util
import json
from pathlib import Path
import unittest

from tests.support import ORCHESTRATION_ROOT
from codex_agents.runtime_files import RUNTIME_FILES
from test_framework import requirements


@requirements('GL-STORE-9', why_not_scenario='Static AST inventory and in-memory planted source; no runtime execution.')
class GitInventoryTests(unittest.TestCase):
    __why_not_scenario__ = 'Static AST inventory and in-memory planted source; no runtime execution.'

    def test_Y7_Z8_runtime_spawn_inventory_rejects_planted_second_sites(self):
        self.assertIsNotNone(importlib.util.find_spec('tests.golive_spawn_inventory'),
                             'the named runtime spawn inventory is missing')
        from tests.golive_spawn_inventory import inventory
        expected = json.loads(Path(__file__).with_name('golive_spawn_inventory.json').read_text())
        sources = {name: (ORCHESTRATION_ROOT / name).read_text()
                   for name in RUNTIME_FILES if name.endswith('.py')}
        self.assertEqual(expected, inventory(sources))
        self.assertEqual(2, sum(name.startswith('codex_agents/git_plumbing.py:') for name in expected))
        plants = [
            "import subprocess\nsubprocess.run(['git', 'status'])",
            "import subprocess as sp\nsp.Popen(['git', 'status'])",
            "from subprocess import run as launch\nlaunch(['git', 'status'])",
            "from subprocess import Popen\nPopen(['git', 'status'])",
            "import os\nos.system('git status')",
            "import os\nos.popen('git status')",
            "import os\nos.execve('/usr/bin/git', ['git', 'status'], {})",
            "import os as operating\noperating.spawnvp(0, 'git', ['git', 'status'])",
            "from os import posix_spawn as spawn\nspawn('/usr/bin/git', ['git'], {})",
            "import subprocess\nlaunch = subprocess.run\nlaunch(['git', 'status'])",
            "CODE = \"import subprocess; subprocess.run(['git', 'status'])\"",
        ]
        for name in ('codex_agents/runner_git.py', 'codex_agents/git_plumbing.py'):
            for plant in plants:
                with self.subTest(module=name, plant=plant):
                    changed = dict(sources)
                    changed[name] += '\n' + plant + '\n'
                    self.assertNotEqual({k: v for k, v in expected.items() if k == name or k.startswith(name + ':')},
                                        inventory({name: changed[name]}), 'planted second spawn escaped inventory')
        # A substitution at an already reviewed site must also require review.
        changed = dict(sources)
        changed['codex_agents/git_plumbing.py'] = sources['codex_agents/git_plumbing.py'].replace(
            'subprocess.run(argv,', "subprocess.run(['git', 'status'],")
        self.assertNotEqual(expected, inventory(changed))

    def test_C1_async_pty_and_indirect_process_calls_are_inventoried(self):
        from tests.golive_spawn_inventory import inventory
        plants = {
            'asyncio.create_subprocess_exec': [
                "import asyncio\nasyncio.create_subprocess_exec('git', 'status')",
                "from asyncio import create_subprocess_exec as launch\nlaunch('git')",
            ],
            'asyncio.create_subprocess_shell': [
                "import asyncio as aio\naio.create_subprocess_shell('git status')",
            ],
            'pty.spawn': ["import pty\npty.spawn(['git', 'status'])"],
            'subprocess.Popen': [
                "import subprocess\ngetattr(subprocess, 'Popen')(['git'])",
                "import subprocess\nlaunch = getattr(subprocess, 'Popen')\nlaunch(['git'])",
                "import functools, subprocess\nlaunch = functools.partial(subprocess.Popen, ['git'])\nlaunch()",
                "from functools import partial as bind\nfrom subprocess import Popen as start\nbind(start, ['git'])()",
                "import importlib\nimportlib.import_module('subprocess').Popen(['git'])",
                "from importlib import import_module as load\nsp = load('subprocess')\nsp.Popen(['git'])",
                "__import__('subprocess').Popen(['git'])",
            ],
        }
        for api, variants in plants.items():
            for source in variants:
                with self.subTest(source=source):
                    rows = inventory({'planted.py': source})
                    self.assertTrue(any(':' + api + ':' in key for key in rows),
                                    'process API escaped the site inventory: ' + source)
        embedded = "CODE = \"import asyncio; asyncio.create_subprocess_shell('git status')\""
        self.assertTrue(any(':asyncio.create_subprocess_shell:' in key
                            for key in inventory({'embedded.py': embedded})))

    def test_C1_unresolved_process_indirection_fails_inventory(self):
        from tests.golive_spawn_inventory import inventory
        for source in (
            "import subprocess\ngetattr(subprocess, chosen)(['git'])",
            "import asyncio\nlaunch = getattr(asyncio, chosen)\nlaunch('git')",
            "import functools, subprocess\nfunctools.partial(getattr(subprocess, chosen), ['git'])()",
            "import importlib\nimportlib.import_module(chosen).Popen(['git'])",
            "__import__(chosen).system('git status')",
            "import subprocess\nsubprocess.unknown_process_api(['git'])",
        ):
            with self.subTest(source=source):
                with self.assertRaisesRegex(ValueError, 'unresolved.*process'):
                    inventory({'planted.py': source})

    def test_C1_every_runtime_module_has_a_hash_even_without_spawns(self):
        from tests.golive_spawn_inventory import inventory
        sources = {name: (ORCHESTRATION_ROOT / name).read_text()
                   for name in RUNTIME_FILES if name.endswith('.py')}
        expected = json.loads(Path(__file__).with_name('golive_spawn_inventory.json').read_text())
        self.assertEqual(set(sources), {key for key in expected if ':' not in key},
                         'every runtime module needs an independent review hash')
        self.assertEqual(expected, inventory(sources))
        name = 'codex_agents/runner_git.py'
        baseline = inventory({name: sources[name]})
        # Unknown dataflow still changes the whole-module fence, even if no API resolves.
        self.assertNotEqual(baseline, inventory({name: sources[name] + '\nfactory()(command)\n'}))
        self.assertNotEqual(baseline, inventory({name: sources[name] + '\nimport pty\npty.spawn(command)\n'}))
