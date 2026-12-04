"""Codex structured-output schema subset shared by the bridge and executable fake.

This is the adapter's supported subset, not a full JSON Schema validator. In
particular, `not` is refused (real Codex HTTP 400, owner decision 836).
"""

KEYWORDS = frozenset({
    'type', 'properties', 'required', 'additionalProperties', 'items',
    'enum', 'const', 'anyOf', '$defs', '$ref', 'description', 'title',
    'format', 'pattern', 'minLength', 'maxLength', 'minimum', 'maximum',
    'exclusiveMinimum', 'exclusiveMaximum', 'multipleOf', 'minItems', 'maxItems',
})


def accepts_strict_schema(schema):
    if not isinstance(schema, dict) or set(schema) - KEYWORDS:
        return False
    properties = schema.get('properties', {})
    if not isinstance(properties, dict):
        return False
    kind = schema.get('type')
    if 'properties' in schema or kind == 'object' or isinstance(kind, list) and 'object' in kind:
        if (set(schema.get('required', [])) != set(properties)
                or schema.get('additionalProperties') is not False):
            return False
    # Property names and enum/const values are data, not schema keywords.
    children = [*properties.values(), *schema.get('$defs', {}).values(), *schema.get('anyOf', [])]
    if 'items' in schema:
        children.append(schema['items'])
    return all(accepts_strict_schema(child) for child in children)
