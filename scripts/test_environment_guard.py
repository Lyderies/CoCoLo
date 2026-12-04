"""Static guard against test controls silently removed by the worker environment filter."""
import ast


def dropped_environment_reads(source, allowlist):
    tree = ast.parse(source)
    aliases = {'os': 'os'}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                if item.name == 'os':
                    aliases[item.asname or 'os'] = 'os'
        elif isinstance(node, ast.ImportFrom) and node.module == 'os':
            for item in node.names:
                aliases[item.asname or item.name] = 'os.' + item.name

    def name(node):
        if isinstance(node, ast.Name):
            return aliases.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return name(node.value) + '.' + node.attr
        return ''

    found = []
    for node in ast.walk(tree):
        key = None
        if isinstance(node, ast.Call) and name(node.func) in ('os.getenv', 'os.environ.get', 'os.environ.__getitem__'):
            key = node.args[0] if node.args else None
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and name(node.value) == 'os.environ':
            key = node.slice
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            if key.value not in allowlist and not key.value.startswith('COCOLO_TEST_'):
                found.append((node.lineno, key.value))
    return sorted(found)
