import sys, unittest, os
ROOT=os.path.expanduser('~/Code/temp/cocolo-ci')
sys.path[:0]=[ROOT+'/tests', ROOT+'/scripts', ROOT+'/packages/codex-agents/native-package/.codex/orchestration']
if os.environ.get('SIM_LINUX'):
    import bytecode_runtime as bc
    orig = bc._identity
    def _identity():
        d = orig(); d['version'] = d['version'] + ' (toolcache)'; return d
    bc._identity = _identity
import wizard_direct_driver as w
if os.environ.get('SIM_LINUX'): w.foreign_interpreter = lambda: True
name = sys.argv[1]
unittest.main(module=None, argv=['x', name], exit=False)
