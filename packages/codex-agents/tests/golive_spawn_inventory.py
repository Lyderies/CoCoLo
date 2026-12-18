"""Conservative AST spawn inventory; changes to reviewed modules require review.

This is a static regression fence, not Python dataflow analysis or a sandbox.
Whole-module AST digests also pin argument construction at indirect spawn sites.
Embedded Python constants (notably container_runtime._GUARD) are scanned too.
"""
import ast
import hashlib

PROCESS_MODULES = {'subprocess', 'os', 'asyncio', 'pty'}
SUBPROCESS_VALUES = {'CompletedProcess', 'CalledProcessError', 'TimeoutExpired', 'SubprocessError', 'STARTUPINFO'}
SUBPROCESS = {'Popen', 'run', 'call', 'check_call', 'check_output', 'getoutput', 'getstatusoutput'}


def inventory(sources):
    result = {}
    for filename, source in sorted(sources.items()):
        tree = ast.parse(source, filename=filename)
        digest = hashlib.sha256(ast.dump(tree, include_attributes=False).encode()).hexdigest()

        result[filename] = {'module_ast_sha256': digest}

        def scan(tree, prefix='', embedded=False):
            aliases = {}

            def name(node):
                if isinstance(node, ast.Name):
                    return aliases.get(node.id, node.id)
                if isinstance(node, ast.Attribute):
                    return name(node.value) + '.' + node.attr
                if isinstance(node, ast.Call):
                    api = name(node.func)
                    if api in {'getattr', 'builtins.getattr'} and len(node.args) >= 2:
                        owner = name(node.args[0])
                        attribute = node.args[1]
                        if isinstance(attribute, ast.Constant) and isinstance(attribute.value, str):
                            return owner + '.' + attribute.value
                        if owner.split('.')[0] in PROCESS_MODULES or owner.startswith('!unresolved'):
                            return '!unresolved-process-attribute'
                    if api == 'functools.partial' and node.args:
                        return name(node.args[0])
                    if api in {'importlib.import_module', '__import__', 'builtins.__import__'}:
                        if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                            return node.args[0].value
                        return '!unresolved-process-import'
                return ''

            # Resolve imports and simple callable aliases conservatively, independent of control flow.
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for item in node.names:
                        aliases[item.asname or item.name] = item.name
                elif isinstance(node, ast.ImportFrom):
                    for item in node.names:
                        aliases[item.asname or item.name] = (node.module or '') + '.' + item.name
            # Iterate to cover aliases used before their definition in a function body.
            assignments = [node for node in ast.walk(tree) if isinstance(node, ast.Assign)]
            for _ in range(len(assignments) + 1):
                previous = dict(aliases)
                for node in assignments:
                    value = name(node.value)
                    if value:
                        for target in node.targets:
                            if isinstance(target, ast.Name):
                                aliases[target.id] = value
                if aliases == previous:
                    break

            class Visitor(ast.NodeVisitor):
                scope = []

                def visit_FunctionDef(self, node):
                    self.scope.append(node.name)
                    self.generic_visit(node)
                    self.scope.pop()

                visit_AsyncFunctionDef = visit_FunctionDef
                visit_ClassDef = visit_FunctionDef

                def visit_Call(self, node):
                    api = name(node.func)
                    if (api.startswith('!unresolved')
                            or api.startswith('subprocess.') and api.count('.') == 1
                            and api.split('.')[-1] not in SUBPROCESS | SUBPROCESS_VALUES
                            or api in {'importlib.import_module', '__import__', 'builtins.__import__'}
                            and name(node).startswith('!unresolved')):
                        raise ValueError(f'{filename}:{node.lineno}: unresolved call to a process API')
                    if (api in {'asyncio.create_subprocess_exec', 'asyncio.create_subprocess_shell', 'pty.spawn'}
                            or api.startswith('subprocess.') and api.split('.')[-1] in SUBPROCESS
                            or api.startswith(('os.exec', 'os.spawn', 'os.posix_spawn'))
                            or api in {'os.system', 'os.popen', 'Popen'}):
                        key = filename + ':' + prefix + '.'.join(self.scope or ['<module>']) + ':' + api
                        key += ':' + str(sum(k.startswith(key + ':') for k in result))
                        result[key] = {'call': ast.unparse(node), 'module_ast_sha256': digest}
                    self.generic_visit(node)

                def visit_Constant(self, node):
                    if not embedded and isinstance(node.value, str) and any(
                            word in node.value for word in ('subprocess', 'os.', 'Popen', 'asyncio', 'pty', 'importlib', '__import__')):
                        try:
                            nested = ast.parse(node.value)
                        except SyntaxError:
                            return
                        scan(nested, prefix=f'<python-string-{node.lineno}>.', embedded=True)

            Visitor().visit(tree)
        scan(tree)
    return result
