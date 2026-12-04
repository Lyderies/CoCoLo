"""Structured Outputs subset shared by the bridge and executable fake.

Basis: https://developers.openai.com/api/docs/guides/structured-outputs#supported-schemas
(reviewed 2026-12-04). This models base models, not the narrower fine-tuned subset.
It checks schema shape/keywords, not reference resolution or provider size limits.
The documented unsupported composition includes `not`, also observed as a real
Codex HTTP 400 in owner decision 836. No other live acceptance probe is claimed.
"""

import json
import math

# Basis by keyword group in the guide's Supported schemas section:
KEYWORDS = frozenset({
    # Supported types; required fields; closed objects; array and enum examples.
    'type', 'properties', 'required', 'additionalProperties', 'items', 'enum',
    # anyOf, Definitions are supported, Recursive schemas are supported.
    'anyOf', '$defs', '$ref',
    # Examples/SDK schema annotations; const is named in total-string-size limits.
    'description', 'title', 'const',
    # Supported properties; min/maxLength and patternProperties are excluded only
    # for fine-tuned models in Some type-specific keywords are not yet supported.
    'format', 'pattern', 'minLength', 'maxLength', 'patternProperties',
    'minimum', 'maximum', 'exclusiveMinimum', 'exclusiveMaximum', 'multipleOf',
    'minItems', 'maxItems',
})
# allOf/not/dependentRequired/dependentSchemas/if/then/else are explicitly unsupported.
# definitions (the legacy alias), default, oneOf and boolean subschemas have no
# documented strict-mode support in that guide, so are outside this model.
TYPES = frozenset({'object', 'array', 'string', 'number', 'integer', 'boolean', 'null'})


def accepts_strict_schema(schema):
    """Return False for malformed input, including cyclic/deep Python containers."""
    try:
        # Enum/const payloads are data, but must still be finite, serializable JSON.
        json.dumps(schema, allow_nan=False)
        return _accepts(schema)
    except (TypeError, ValueError, RecursionError):
        return False


def _accepts(schema):
    if not isinstance(schema, dict) or set(schema) - KEYWORDS:
        return False
    kind = schema.get('type')
    if 'type' in schema:
        kinds = kind if isinstance(kind, list) else [kind]
        if not kinds or any(not isinstance(k, str) or k not in TYPES for k in kinds):
            return False
    children = []
    for key in ('properties', '$defs', 'patternProperties'):
        mapping = schema.get(key, {})
        if not isinstance(mapping, dict) or any(not isinstance(k, str) for k in mapping):
            return False
        children.extend(mapping.values())
    required = schema.get('required', [])
    if not isinstance(required, list) or any(not isinstance(k, str) for k in required):
        return False
    if len(required) != len(set(required)):
        return False
    if 'properties' in schema or kind == 'object' or isinstance(kind, list) and 'object' in kind:
        if (set(required) != set(schema.get('properties', {}))
                or schema.get('additionalProperties') is not False):
            return False
    if 'additionalProperties' in schema and schema['additionalProperties'] is not False:
        return False
    if 'anyOf' in schema:
        variants = schema['anyOf']
        if not isinstance(variants, list) or not variants:
            return False
        children.extend(variants)
    if 'items' in schema:
        children.append(schema['items'])
    for key in ('$ref', 'description', 'title', 'format', 'pattern'):
        if key in schema and not isinstance(schema[key], str):
            return False
    for key in ('minLength', 'maxLength', 'minItems', 'maxItems'):
        if key in schema and (type(schema[key]) is not int or schema[key] < 0):
            return False
    for key in ('minimum', 'maximum', 'exclusiveMinimum', 'exclusiveMaximum', 'multipleOf'):
        if key in schema and (type(schema[key]) not in (int, float)
                              or isinstance(schema[key], float) and not math.isfinite(schema[key])):
            return False
    if 'multipleOf' in schema and schema['multipleOf'] <= 0:
        return False
    if 'enum' in schema and (not isinstance(schema['enum'], list) or not schema['enum']):
        return False
    # Property names and enum/const values are data, not schema keywords.
    return all(_accepts(child) for child in children)
