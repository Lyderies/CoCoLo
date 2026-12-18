"""Isolated project driver preview using the same disposable bundle and fake tools."""
from pathlib import Path
import sys
from unittest import mock


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from tests import support  # noqa: F401
    from tests.learning_support import trusted_tools
    import cli
    from codex_agents import learning_store

    bundle, tools = map(Path, sys.argv[1:3])
    sys.argv = ['cli.py', 'dispatch-preflight', *sys.argv[3:]]
    with trusted_tools(tools), mock.patch.object(cli, 'BUNDLE_ROOT', bundle), mock.patch.object(
        learning_store.LearningLedger, '__init__', side_effect=AssertionError('ledger opened')
    ) as ledger:
        code = cli.main()
        ledger.assert_not_called()
        return code


if __name__ == '__main__':
    raise SystemExit(main())
