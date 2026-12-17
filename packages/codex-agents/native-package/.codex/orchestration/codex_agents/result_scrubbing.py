"""Host-only, fail-closed output inspection. State lives for one contained run."""
import base64
from collections import deque
from copy import deepcopy
import json
import math
import os
import re
import sys
from urllib.parse import quote, unquote, urlsplit

from .runner_records import read_bounded, UnsafeRecord

MIN_SECRET_LENGTH = 16
MIN_TRUNCATED_PREFIX = 8
MAX_CREDENTIAL_VALUES = 128
MAX_SECRET_BYTES = 4096
MAX_INSPECTION_BYTES = 1024 * 1024
MAX_INSPECTION_DEPTH = 64
MAX_AUTH_DOTS = 16
REFUSAL = 'contained result credentials could not be protected'
_CREDENTIAL = re.compile(r'(?:^|_)(?:access_token|refresh_token|id_token|api_key|private_key|token|key|cookie|password|passwd|secret|credential)s?$', re.I)
_METADATA_KEY = re.compile(r'(?:token_uri|.*_key_(?:id|path))$', re.I)
_SHAPE_PREFIXES = ('sk-', 'ghp_', 'gho_', 'ghu_', 'ghs_', 'ghr_', 'github_pat_',
                   'AKIA', 'AIza', 'xoxa-', 'xoxb-', 'xoxp-', 'xoxr-', 'xoxs-', 'eyJ', 'Bearer ', 'Basic ')
_SHAPE_TAIL = re.compile(r'\b(?:sk-|gh[pousr]_|github_pat_|AKIA|AIza|xox[abprs]-|eyJ)[A-Za-z0-9._~+/=-]*$', re.I)


def _credential_key(key):
    key = re.sub(r'(?<=[a-z0-9])(?=[A-Z])', '_', key)
    return not _METADATA_KEY.fullmatch(key) and bool(_CREDENTIAL.search(key))
# Structural and accounting fields are inspected but can never be rewritten.
_PROTECTED = frozenset(('type', 'subtype', 'method', 'id', 'role', 'session_id', 'threadId',
                        'turnId', 'itemId', 'usage', 'codex_usage', 'modelUsage', 'total_cost_usd',
                        'cost_usd', 'duration_ms', 'duration_api_ms', 'num_turns', 'is_error',
                        'tools', 'model', 'session_id', 'status', 'permissionMode', 'cwd'))
_AUTH = re.compile(r'\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{15,}[A-Za-z0-9_~+/=-]', re.I)
_AUTH_TAIL = re.compile(r'\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]*$', re.I)


def _shape_patterns():
    from .bridge import _SECRET_PATTERNS, _SECRET_ASSIGNMENT
    # Use the stricter auth matcher here; the general bridge matcher includes
    # sentence-ending periods in its token length and replacement.
    return (_AUTH, *(pattern for pattern in _SECRET_PATTERNS
                     if not pattern.pattern.startswith(r'\b[Bb]earer')), _SECRET_ASSIGNMENT)


def _inspect(value, depth=0):
    if depth > MAX_INSPECTION_DEPTH:
        raise ValueError(REFUSAL)
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError(REFUSAL)
            _inspect(item, depth + 1)
    elif type(value) is list:
        for item in value:
            _inspect(item, depth + 1)
    elif type(value) not in (str, int, float, bool, type(None)):
        raise ValueError(REFUSAL)
    elif type(value) is float and not math.isfinite(value):
        raise ValueError(REFUSAL)
    if depth == 0 and len(json.dumps(value, ensure_ascii=False).encode('utf-8')) > MAX_INSPECTION_BYTES:
        raise ValueError(REFUSAL)


def _forms(secret):
    raw = secret.encode('utf-8')
    forms = {secret, json.dumps(secret)[1:-1], json.dumps(secret, ensure_ascii=False)[1:-1],
             quote(secret, safe=''), ''.join('%%%02X' % b for b in raw),
             ''.join('\\u%04x' % ord(c) for c in secret)}
    forms.update(quote(secret, safe=safe) for safe in ('/', '=', '+', '=+', '=/', '+/', '=+/'))
    forms.update((raw.hex(), raw.hex().upper(), secret.replace('/', r'\/')))
    forms.update(quote(form, safe='') for form in tuple(forms) if '%' in form)
    forms |= {re.sub(r'%[0-9A-F]{2}', lambda m: m[0].lower(), form) for form in forms}
    forms.update(_base64_forms(secret))
    return forms


def _base64_forms(secret):
    raw = secret.encode('utf-8')
    forms = set()
    for offset in range(3):
        for encode in (base64.b64encode, base64.urlsafe_b64encode):
            # Only interior characters are independent of unknown adjacent bytes.
            encoded = encode(b'\0' * offset + raw).decode('ascii')
            start = (offset * 8 + 5) // 6
            forms.add(encoded[start:((offset + len(raw)) * 8) // 6])
            # When the credential ends the encoded value, the final sextet and
            # padding are known too. Prefer these complete forms to interiors.
            forms.add(encoded[start:])
            forms.add(encoded[start:].rstrip('='))
    return forms


# Both actual line wraps and their representation inside a JSON answer string.
_BASE64_WRAP = r'(?:\r?\n|\\r\\n|\\n|\\\\r\\\\n|\\\\n)'
_BASE64_WRAPS = re.compile(_BASE64_WRAP)
_WRAP_TEXTS = ('\n', '\r\n', r'\n', r'\r\n', r'\\n', r'\\r\\n')
_WRAP_PREFIXES = tuple(sorted({wrap[:cut] for wrap in _WRAP_TEXTS
                               for cut in range(1, len(wrap))}, key=len, reverse=True))


def _wrap_suffix(text, complete=False):
    choices = (*_WRAP_TEXTS, *_WRAP_PREFIXES) if complete else _WRAP_PREFIXES
    return max((len(wrap) for wrap in choices if text.endswith(wrap)), default=0)


_BASE64_TOKEN = re.compile(r'[A-Za-z0-9+/_-](?:' + _BASE64_WRAP
                           + r'?[A-Za-z0-9+/_-])*(?:' + _BASE64_WRAP + r'?=){0,2}')

_BASE64_PIECES = re.compile(_BASE64_WRAP + '|' + _BASE64_TOKEN.pattern)


def _base64_tokens(text, start, end):
    # Consume standalone escaped wraps as tokens too: their r/n characters
    # must never be mistaken for the beginning of an encoded value.
    for match in _BASE64_PIECES.finditer(text, start, end):
        if not _BASE64_WRAPS.fullmatch(match[0]):
            yield match


def _left_wrap_start(text, index):
    # A retained character's preceding wrap may span two original frames.
    return index - max((len(wrap) for wrap in _WRAP_TEXTS
                        if text.endswith(wrap, 0, index)), default=0)


def _unwrapped(text):
    normalized, positions = [], []
    cursor = 0
    for wrap in _BASE64_WRAPS.finditer(text):
        for index in range(cursor, wrap.start()):
            normalized.append(text[index])
            positions.append(index)
        cursor = wrap.end()
    for index in range(cursor, len(text)):
        normalized.append(text[index])
        positions.append(index)
    return ''.join(normalized), positions


def _short_boundary_forms(raw):
    # Include both boundary sextets: they contain secret bits even though some
    # adjacent bits are unknown. Only boundary bits vary; secret bytes are fixed.
    forms = set()
    for offset in range(3):
        for before in range(16):
            prefix = b'\0' * (offset - 1) + bytes([before]) if offset else b''
            for after in range(16):
                value = prefix + raw + bytes([after << 4])
                for encode in (base64.b64encode, base64.urlsafe_b64encode):
                    encoded = encode(value).decode()
                    forms.add(encoded[offset * 8 // 6:((offset + len(raw)) * 8 + 5) // 6])
    return forms


def _prefix_table(form):
    # KMP failure links: each source character advances or follows a link once.
    table = [0] * len(form)
    length = 0
    for index in range(1, len(form)):
        while length and form[index] != form[length]:
            length = table[length - 1]
        if form[index] == form[length]:
            length += 1
        table[index] = length
    return table


def _suffix_prefix(form, table, text, full):
    length = 0
    for char in text:
        while length and (length == len(form) or char != form[length]):
            length = table[length - 1]
        if char == form[length]:
            length += 1
    if length == len(form) and not full:
        length = table[length - 1]
    return length


def _canonical_escapes(text):
    return re.sub(r'%[0-9a-fA-F]{1,2}|\\u[0-9a-fA-F]{1,4}', lambda match: match[0].lower(), text)


def _overlapping_matches(matcher, text):
    # Keep the regex engine's literal-prefix search optimization, while moving
    # only one source character past each hit so overlapping starts survive.
    start = 0
    while (match := matcher.search(text, start)) is not None:
        yield match
        start = match.start() + 1


def _merge_spans(spans):
    merged = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def _form_pattern(form, wrapped=False):
    if wrapped:
        return (_BASE64_WRAP + '?').join(re.escape(char) for char in form)
    parts = re.split(r'(%[0-9a-fA-F]{2}|\\u[0-9a-fA-F]{4})', form)
    return ''.join(re.sub(r'[a-fA-F]', lambda m: '[' + m[0].lower() + m[0].upper() + ']', re.escape(part))
                   if index % 2 else re.escape(part) for index, part in enumerate(parts))


class ResultScrubber:
    def __init__(self, folders=(), environ=None):
        self._folders = tuple(folders)
        self._environ = dict(os.environ if environ is None else environ)
        self._values, self._identities, self._forms = set(), {}, ()
        self._matchers, self._prefix_forms = (), ()
        self._base64_forms = set()
        self._short_values = ()
        self._short_boundary = ()
        self._short_boundary_pattern = None
        self._base64_context = {}
        self._prefix_tables = ()
        self._short_matchers, self._short_forms = set(), set()
        self._protected_matchers = ()
        # One original character before retained slots, scoped to identity/path.
        self._left_context = {}
        self._left_context_sizes = {}
        self._left_context_bytes = 0
        self._left_context_key_bytes = 0
        self._carry = {}
        self._carry_offsets = {}
        self._coverage = {}
        self._shape_offsets = {}
        self._short_token_suffix = {}
        self._short_token_bytes = 0
        self._pending = deque()
        self._pending_sizes = {}
        self._pending_bytes = 0
        self._shape_continuations = set()
        self._auth_continuations = {}
        self._continuation_groups = {}
        self._continuation_sizes = {}
        self._continuation_bytes = 0
        self._failed = False
        try:
            for name, value in self._environ.items():
                if not isinstance(value, str):
                    continue
                if 'proxy' in name.lower():
                    parsed = urlsplit(value if '://' in value else '//' + value)
                    if parsed.username is not None:
                        for part in (parsed.username, parsed.password or '', parsed.netloc.rsplit('@', 1)[0]):
                            self._remember(part)
                            self._remember(unquote(part))
                elif _credential_key(name):
                    self._remember(value)
            self._refresh()
        except (OSError, ValueError, UnicodeError, RecursionError, UnsafeRecord):
            raise ValueError(REFUSAL) from None

    def _remember(self, value):
        if len(value.encode('utf-8')) > MAX_SECRET_BYTES:
            raise ValueError(REFUSAL)
        if not value:
            return
        self._values.add(value)
        if len(self._values) > MAX_CREDENTIAL_VALUES:
            raise ValueError(REFUSAL)

    def _extract(self, value, credential=False):
        if isinstance(value, str) and credential:
            self._remember(value)
        elif isinstance(value, dict):
            for key, item in value.items():
                # Containers such as "tokens" don't make their metadata secret.
                self._extract(item, _credential_key(key))
        elif isinstance(value, list):
            for item in value:
                self._extract(item, credential)

    def _refresh(self):
        if self._failed:
            raise ValueError(REFUSAL)
        old = set(self._values)
        for folder in self._folders:
            for name in ('auth.json', '.credentials.json', 'credentials.json'):
                path = folder / name
                try:
                    stat = path.lstat()
                except FileNotFoundError:
                    self._identities.pop(path, None)
                    continue
                identity = (stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
                if self._identities.get(path) == identity:
                    continue
                value = json.loads(read_bounded(path).decode('utf-8'))
                _inspect(value)
                if not isinstance(value, dict):
                    raise ValueError(REFUSAL)
                self._extract(value)
                after = path.lstat()
                if identity != (after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns, after.st_size):
                    raise ValueError(REFUSAL)
                self._identities[path] = identity
        if self._values != old or not self._forms:
            self._short_token_suffix.clear()
            self._short_token_bytes = 0
            self._forms = tuple(sorted({form for value in self._values for form in ({value} if len(value) < MIN_TRUNCATED_PREFIX else _forms(value))}, key=len, reverse=True))
            short = {value for value in self._values if len(value) < MIN_SECRET_LENGTH}
            self._base64_forms = {form for value in self._values if len(value) >= MIN_TRUNCATED_PREFIX
                                  for form in _base64_forms(value)}
            self._matchers = tuple(re.compile((r'(?<![\w])' + _form_pattern(form) + r'(?![\w])')
                                   if form in short else _form_pattern(form, form in self._base64_forms)) for form in self._forms)
            self._tail_window = max((len(form) * 7 + 6 for form in self._forms), default=0)
            self._short_values = tuple(value.encode('utf-8') for value in short if len(value) < MIN_TRUNCATED_PREFIX)
            self._short_boundary = tuple((form, _prefix_table(form))
                for form in {form for raw in self._short_values for form in _short_boundary_forms(raw)})
            self._short_boundary_pattern = (re.compile('|'.join(re.escape(form) for form, _ in self._short_boundary))
                                            if self._short_boundary else None)
            self._prefix_forms = tuple(_canonical_escapes(form) for form in self._forms)
            self._prefix_tables = tuple(_prefix_table(form) for form in self._prefix_forms)
            self._short_matchers = {matcher for form, matcher in zip(self._forms, self._matchers) if form in short}
            self._short_forms = {_canonical_escapes(form) for form in short}
            protected_forms = {form for value in self._values if len(value) >= MIN_TRUNCATED_PREFIX
                               for form in _forms(value)}
            self._protected_matchers = tuple(matcher for form, matcher in zip(self._forms, self._matchers)
                                             if form in protected_forms)

    def _short_base64_spans(self, text, closing=True, context=''):
        # A one-byte secret has only one context-independent base64 character.
        # Never search prose for those fragments. Validate a complete canonical
        # encoded token, then compare its decoded bytes with the exact values.
        # Remove the sextets carrying secret bits and terminal padding. Safe
        # prefix/suffix sextets survive identically at every frame split.
        if not self._short_values:
            return
        end = len(text) - _wrap_suffix(text, complete=True)
        # Released sextets apply only across leading wraps. Decide this once;
        # normalizing text[:match.start()] for every token is quadratic.
        context_end = 0
        if context:
            while (wrap := _BASE64_WRAPS.match(text, context_end, end)) is not None:
                context_end = wrap.end()
        for match in _base64_tokens(text, 0, end):
            if not closing and match.end() == end:
                continue
            encoded = _BASE64_WRAPS.sub('', match[0])
            prefix = len(context) if context and match.start() == context_end else 0
            if prefix:
                encoded = context + encoded
            unpadded = encoded.rstrip('=')
            if len(unpadded) % 4 == 1 or len(encoded) - len(unpadded) > 2:
                continue
            try:
                decoded = base64.b64decode(unpadded.replace('-', '+').replace('_', '/')
                                          + '=' * (-len(unpadded) % 4), validate=True)
            except ValueError:
                continue
            # Round-tripping rejects nonzero pad bits and mixed alphabets.
            if unpadded not in (base64.b64encode(decoded).decode().rstrip('='),
                                base64.urlsafe_b64encode(decoded).decode().rstrip('=')):
                continue
            ranges = []
            for secret in sorted(self._short_values, key=len, reverse=True):
                start = decoded.find(secret)
                while start != -1:
                    stop = start + len(secret)
                    ranges.append((start, stop))
                    start = decoded.find(secret, start + 1)
            # Merge only overlapping byte intervals, in source order. Adjacent
            # copies keep their individual markers; no occurrence searches all
            # previously accepted ranges.
            merged = []
            for start, stop in sorted(ranges):
                if merged and start < merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(stop, merged[-1][1]))
                else:
                    merged.append((start, stop))
            _, positions = _unwrapped(match[0])
            spans = []
            for start, stop in merged:
                left = start * 8 // 6 - prefix
                right = (stop * 8 + 5) // 6 - prefix
                if stop == len(decoded):
                    right = len(positions)
                if left < 0:
                    raise ValueError(REFUSAL)
                span = (match.start() + positions[left],
                        match.start() + positions[right - 1] + 1)
                if spans and span[0] < spans[-1][1]:
                    spans[-1] = (spans[-1][0], span[0])
                spans.append(span)
            yield from spans

    def _encoded_prefix(self, context, released):
        if not self._short_values:
            return ''
        text = context + released
        end = len(text) - _wrap_suffix(text, complete=True)
        prefix = ''
        for match in _base64_tokens(text, 0, end):
            if match.end() == end:
                encoded = _BASE64_WRAPS.sub('', match[0])
                # Complete groups need no context. Only the remaining sextets
                # (at most three) can affect decoding of the next held fragment.
                remainder = len(encoded) % 4
                if remainder and '=' not in encoded:
                    prefix = encoded[-remainder:]
        return prefix

    def _short_base64_tail(self, text):
        if not self._short_values:
            return 0
        end = len(text) - _wrap_suffix(text, complete=True)
        # Even a safe encoded prefix must not release half of a JSON wrap.
        tail = _wrap_suffix(text)
        for match in _base64_tokens(text, 0, end):
            if match.end() != end:
                continue
            normalized, offsets = _unwrapped(match[0])
            positions = [match.start() + index for index in offsets]
            complete = self._short_boundary_pattern.search(normalized)
            if complete:
                # Once secret bits appear, wait for a canonical token boundary.
                tail = len(text) - _left_wrap_start(text, positions[complete.start()])
            for form, table in self._short_boundary:
                length = _suffix_prefix(form, table, normalized[-len(form):], True)
                if length:
                    tail = max(tail, len(text) - _left_wrap_start(text, positions[-length]))
        return tail

    def _text(self, value, protected=False):
        from .bridge import _SECRET_ASSIGNMENT
        spans = list(self._short_base64_spans(value))
        if protected and spans:
            raise ValueError(REFUSAL)
        for matcher in (self._protected_matchers if protected else self._matchers):
            spans.extend(match.span() for match in _overlapping_matches(matcher, value))
        if not protected:
            for matcher in _shape_patterns():
                spans.extend((match.end(1) if matcher is _SECRET_ASSIGNMENT else match.start(), match.end())
                             for match in matcher.finditer(value))
        pieces, cursor = [], 0
        for start, end in _merge_spans(spans):
            pieces.extend((value[cursor:start], '[removed]'))
            cursor = end
        return ''.join((*pieces, value[cursor:]))

    def _scrub(self, value, protected=False):
        if isinstance(value, str):
            clean = self._text(value, protected)
            if protected and clean != value:
                raise ValueError(REFUSAL)
            return clean
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                self._scrub(key, True)
                result[key] = self._scrub(item, protected or key in _PROTECTED
                    or 'usage' in key.lower() or key.endswith('_tokens'))
            return result
        if isinstance(value, list):
            return [self._scrub(item, protected) for item in value]
        return value

    def __call__(self, value):
        try:
            self._refresh()
            _inspect(value)
            return self._scrub(value)
        except (OSError, ValueError, UnicodeError, RecursionError, UnsafeRecord):
            self._failed = True
            self._carry.clear()
            self._carry_offsets.clear()
            self._coverage.clear()
            self._short_token_suffix.clear()
            self._short_token_bytes = 0
            self._left_context.clear()
            self._base64_context.clear()
            self._left_context_sizes.clear()
            self._left_context_bytes = 0
            self._left_context_key_bytes = 0
            self._clear_continuations()
            raise ValueError(REFUSAL) from None

    def _tail(self, text, left_context=''):
        # Normalize each source character once, retaining source coordinates.
        # Consecutive wraps are invalid, just as in _form_pattern; insert a
        # mismatch rather than treating arbitrarily many wraps as a prefix.
        window = self._tail_window
        if window and len(text) > window:
            left_context = text[-window - 1]
            text = text[-window:]
        text = _canonical_escapes(text)
        window = max((len(form) * 7 + 6 for form in self._base64_forms), default=0)
        source = text[max(0, len(text) - window):] if window else ''
        normalized, positions = [], []
        cursor, previous_wrap = 0, False
        end = len(source) - _wrap_suffix(source)
        for match in _BASE64_WRAPS.finditer(source, 0, end):
            for index in range(cursor, match.start()):
                normalized.append(source[index])
                positions.append(index)
            if previous_wrap and cursor == match.start():
                normalized.append('\0')
                positions.append(match.start())
            previous_wrap = True
            cursor = match.end()
        for index in range(cursor, end):
            normalized.append(source[index])
            positions.append(index)
        normalized = ''.join(normalized)
        size = 0
        for form, table in zip(self._prefix_forms, self._prefix_tables):
            short = form in self._short_forms
            wrapped = form in self._base64_forms
            if wrapped:
                length = _suffix_prefix(form, table, normalized[-len(form):], True)
                start = len(text) - len(source) + positions[-length] if length else len(text)
            else:
                length = _suffix_prefix(form, table, text[-len(form):], short)
                start = len(text) - length
            left = text[start - 1:start] if start else left_context
            if length and not (short and re.match(r'\w', left)):
                size = max(size, len(text) - start)
        return size

    @staticmethod
    def _identity(value):
        params = value.get('params') or {}
        item = params.get('item') or value.get('item') or {}
        message = value.get('message') or {}
        kind = value.get('method', value.get('type', ''))
        if 'content_block' in kind:
            return ('claude', value.get('index'))
        identifier = params.get('itemId', item.get('id'))
        if identifier is not None:
            return ('item', params.get('threadId'), params.get('turnId'), identifier)
        if message.get('id') is not None:
            return ('message', message['id'])
        # Legacy frames without an identity still separate distinct delta streams.
        return ('stream', params.get('threadId'), params.get('turnId'), kind)

    def _replace(self, slots, start, end, replacement):
        offset = 0
        inserted = False
        for frame, node, key in slots:
            text = node[key]
            limit = offset + len(text)
            left, right = max(start, offset), min(end, limit)
            if left < right:
                node[key] = text[:left - offset] + (replacement if not inserted else '') + text[right - offset:]
                change = (len(json.dumps(node[key], ensure_ascii=False).encode('utf-8'))
                          - len(json.dumps(text, ensure_ascii=False).encode('utf-8')))
                self._pending_sizes[id(frame)] += change
                self._pending_bytes += change
                inserted = True
            offset = limit

    def _replace_short_spans(self, slots, spans):
        # Ordered disjoint spans address the original concatenated source.
        # Visit each span/slot once and serialize each changed field once.
        index, offset = 0, 0
        for frame, node, key in slots:
            text = node[key]
            limit = offset + len(text)
            pieces, cursor = [], 0
            while index < len(spans) and spans[index][0] < limit:
                entry = spans[index]
                start, end = entry[:2]
                pieces.append(text[cursor:max(0, start - offset)])
                if start >= offset:
                    pieces.append(entry[2] if len(entry) > 2 else '[removed]')
                cursor = min(end - offset, len(text))
                if end > limit:
                    break
                index += 1
            pieces.append(text[cursor:])
            clean = ''.join(pieces)
            if clean != text:
                node[key] = clean
                change = (len(json.dumps(clean, ensure_ascii=False).encode('utf-8'))
                          - len(json.dumps(text, ensure_ascii=False).encode('utf-8')))
                self._pending_sizes[id(frame)] += change
                self._pending_bytes += change
            offset = limit

    @staticmethod
    def _key_size(key):
        # Charge tuples/strings plus conservative dict/set/index bookkeeping.
        # Shared objects are deliberately charged per retained key.
        parts = [key]
        size = 1024
        while parts:
            part = parts.pop()
            size += sys.getsizeof(part)
            if isinstance(part, tuple):
                parts.extend(part)
        return size

    def _set_left_context(self, key, char='', encoded=''):
        previous = self._left_context.pop(key, '')
        previous_encoded = self._base64_context.pop(key, '')
        self._left_context_bytes -= len(previous.encode('utf-8')) + len(previous_encoded)
        if previous or previous_encoded:
            self._left_context_key_bytes -= self._left_context_sizes.pop(key)
        if not (char and re.match(r'\w', char)):
            char = ''
        if char:
            self._left_context[key] = char
        if encoded:
            self._base64_context[key] = encoded
        if char or encoded:
            self._left_context_bytes += len(char.encode('utf-8')) + len(encoded)
            size = self._key_size(key)
            self._left_context_sizes[key] = size
            self._left_context_key_bytes += size

    def _start_continuation(self, key):
        if key in self._shape_continuations:
            return
        size = self._key_size(key)
        self._continuation_sizes[key] = size
        self._continuation_bytes += size
        self._shape_continuations.add(key)
        identity = key[0]
        self._continuation_groups.setdefault(identity[0], {}).setdefault(identity, set()).add(key)

    def _end_continuation(self, key):
        self._auth_continuations.pop(key, None)
        self._shape_offsets.pop(key, None)
        size = self._continuation_sizes.pop(key, None)
        if size is None:
            return
        self._continuation_bytes -= size
        self._shape_continuations.discard(key)
        identity = key[0]
        group = self._continuation_groups[identity[0]]
        group[identity].remove(key)
        if not group[identity]:
            del group[identity]
        if not group:
            del self._continuation_groups[identity[0]]

    def _clear_continuations(self):
        self._shape_continuations.clear()
        self._auth_continuations.clear()
        self._shape_offsets.clear()
        self._continuation_groups.clear()
        self._continuation_sizes.clear()
        self._continuation_bytes = 0

    @staticmethod
    def _extend_short_token(suffix, piece):
        # Only the unfinished wrap is carried between frames. Padding or a
        # delimiter resolves the held token, including assignment boundaries.
        text = 'A' + suffix + piece
        wrap = _wrap_suffix(text, complete=True)
        body = text[:-wrap] if wrap else text
        if '=' in body or not _BASE64_TOKEN.fullmatch(body):
            return None
        return text[-wrap:] if wrap else ''

    def _hold_short_token(self, key, suffix=None):
        previous = self._short_token_suffix.pop(key, None)
        if previous is not None:
            self._short_token_bytes -= previous[1]
        if suffix is not None:
            size = (previous[1] - len(previous[0]) if previous is not None
                    else self._key_size(key)) + len(suffix)
            self._short_token_suffix[key] = (suffix, size)
            self._short_token_bytes += size

    def _resolve(self, key, closing=False):
        from .bridge import _SECRET_ASSIGNMENT
        self._hold_short_token(key)
        slots = self._carry[key]
        # Already emitted text in the first field is excluded from discovery.
        # The remaining source bytes are never rewritten before discovery.
        skip = self._carry_offsets.pop(key, 0)
        prefix = slots[0][1][slots[0][2]][:skip]
        work = [(frame, {'text': node[field][skip:] if i == 0 else node[field]}, 'text')
                for i, (frame, node, field) in enumerate(slots)]
        originals = [node[field] for _, node, field in work]
        text = ''.join(originals)
        left_context = self._left_context.get(key, '')
        encoded_context = self._base64_context.get(key, '')
        covered = self._coverage.pop(key, [])
        spans = [(start, end) for start, end, _ in covered]
        suppressed = [(start, end) for start, end, emitted in covered if emitted]
        auth_tail = 0
        if key in self._shape_continuations:
            offset = self._shape_offsets.get(key, 0)
            continuation = re.compile(r'[A-Za-z0-9._~+/=-]*').match(text, offset)
            end = continuation.end()
            consumed = end
            if key in self._auth_continuations:
                while consumed > offset and text[consumed - 1] == '.':
                    consumed -= 1
                if end == len(text) and not closing:
                    auth_tail = end - consumed
            if consumed > offset:
                spans.append((offset, consumed))
                suppressed.append((offset, consumed))
            if end != len(text) or closing:
                self._end_continuation(key)
            else:
                self._shape_offsets[key] = consumed
        # Every discovery, including short encoded tails, uses original text.
        spans.extend(self._short_base64_spans(text, closing, encoded_context))
        known_tail = self._tail(text, left_context)
        short_tail = self._short_base64_tail(text) if not closing else 0
        dot_start = len(text)
        while dot_start and text[dot_start - 1] == '.':
            dot_start -= 1
        shape_spans = []
        for matcher in (*self._matchers, *_shape_patterns()):
            credential = matcher in self._matchers
            matches = _overlapping_matches(matcher, text) if credential else matcher.finditer(text)
            for match in matches:
                start, end = match.span()
                if matcher in self._short_matchers:
                    if start == 0 and re.match(r'\w', left_context):
                        continue
                    if end == len(text) and not closing:
                        continue
                if matcher is _SECRET_ASSIGNMENT:
                    start = match.end(1)
                if not credential:
                    shape_spans.append((start, end))
                    if not closing and (end == len(text) or matcher is _AUTH and end >= dot_start):
                        self._start_continuation(key)
                        self._shape_offsets[key] = end
                        if matcher is _AUTH:
                            self._auth_continuations[key] = end
                            auth_tail = len(text) - end
                spans.append((start, end))
        tail = known_tail
        shape = _SHAPE_TAIL.search(text)
        if shape and not any(start <= shape.start() and end == len(text) for start, end in shape_spans):
            tail = max(tail, len(shape[0]))
        for token in _SHAPE_PREFIXES:
            for size in range(1, len(token)):
                if (text[-size:].lower() == token[:size].lower()
                        and (len(text) == size or not re.match(r'\w', text[-size - 1]))):
                    tail = max(tail, size)
        redaction_tail = tail
        tail = max(tail, auth_tail, short_tail)
        auth = _AUTH_TAIL.search(text)
        if auth and not any(start <= auth.start() and end >= dot_start for start, end in shape_spans):
            tail = max(tail, len(auth[0]))
        if auth_tail >= MAX_AUTH_DOTS or auth and len(text) - dot_start >= MAX_AUTH_DOTS:
            raise ValueError(REFUSAL)
        if closing:
            if redaction_tail >= MIN_TRUNCATED_PREFIX or shape and not shape_spans:
                spans.append((len(text) - redaction_tail, len(text)))
            retain_from = len(text)
        else:
            retain_from = len(text) - tail
        # Merge once. Coverage carries only intersections with the bounded
        # unresolved suffix, never the beginning of a connected match chain.
        merged = _merge_spans(spans)
        suppressed.sort()
        edits, retained_coverage = [], []
        index = 0
        for start, end in merged:
            while index < len(suppressed) and suppressed[index][1] <= start:
                index += 1
            emitted = index < len(suppressed) and suppressed[index][0] < end
            if start < retain_from:
                edits.append((start, min(end, retain_from), '' if emitted else '[removed]'))
                emitted = True
            if end > retain_from:
                retained_coverage.append((max(start, retain_from) - retain_from,
                                          end - retain_from, emitted))
        self._replace_short_spans(work, edits)
        # Locate the held suffix in original coordinates, then translate just
        # its first offset through the one batch of edits.
        offset, first = 0, len(slots)
        for i, original in enumerate(originals):
            if offset + len(original) > retain_from:
                first = i
                break
            offset += len(original)
        clean_cut = retain_from + sum(len(replacement) - (end - start)
                                     for start, end, replacement in edits)
        preceding = sum(len(node[field]) for _, node, field in work[:first])
        for i, ((_, node, field), (_, changed, name)) in enumerate(zip(slots, work)):
            node[field] = (prefix if i == 0 else '') + changed[name]
        if first < len(slots):
            self._carry[key] = slots[first:]
            self._carry_offsets[key] = clean_cut - preceding + (len(prefix) if first == 0 else 0)
            self._coverage[key] = retained_coverage
            if key in self._shape_continuations:
                self._shape_offsets[key] = max(0, self._shape_offsets[key] - retain_from)
            if short_tail and self._short_boundary_pattern.search(
                    _BASE64_WRAPS.sub('', text[-short_tail:])):
                suffix = self._extend_short_token('', text[-short_tail:])
                if suffix is not None:
                    self._hold_short_token(key, suffix)
        else:
            self._carry.pop(key)
            if key in self._shape_continuations:
                self._shape_offsets[key] = 0
                if key in self._auth_continuations:
                    self._auth_continuations[key] = 0
        if closing:
            self._set_left_context(key)
            self._end_continuation(key)
        elif self._short_matchers:
            released = text[:retain_from]
            self._set_left_context(key, released[-1:] or left_context,
                                   self._encoded_prefix(encoded_context, released))

    def _drain(self):
        # Pending frames drain in order. Each stream's first held frame blocks
        # all its later frames, so extending one token never scans its history.
        blocked = {id(slots[0][0]) for slots in self._carry.values() if slots}
        output = []
        while self._pending and id(self._pending[0]) not in blocked:
            frame = self._pending.popleft()
            self._pending_bytes -= self._pending_sizes.pop(id(frame))
            output.append(frame)
        return output

    def feed(self, value):
        try:
            self._refresh()
            _inspect(value)
            if not isinstance(value, dict):
                raise ValueError(REFUSAL)
            clean = deepcopy(value)
            identity = self._identity(clean)
            kind = clean.get('method', clean.get('type', ''))
            final = kind in ('result', 'turn.completed', 'turn/completed')
            completed = kind in ('item.completed', 'item/completed', 'content_block_stop', 'message_stop')
            # Claude messages and exec items are sequential. App-server delta
            # items and Claude content blocks may interleave and close explicitly.
            closing_keys = set()
            if final or kind == 'message_stop' or identity[0] == 'message' or kind.startswith('item.'):
                closing_keys.update(self._carry.keys() | self._left_context.keys() | self._base64_context.keys())
                families = set(self._continuation_groups) if final else set()
                if kind == 'message_stop':
                    families.update(('message', 'claude'))
                if identity[0] == 'message':
                    families.add('message')
                if kind.startswith('item.'):
                    families.add('item')
                for family in families:
                    for previous, keys in self._continuation_groups.get(family, {}).items():
                        if final or kind == 'message_stop' or previous != identity:
                            closing_keys.update(keys)
            for key in closing_keys:
                previous = key[0]
                close = (final
                         or (kind == 'message_stop' and previous[0] in ('message', 'claude'))
                         or (identity[0] == 'message' and previous[0] == 'message' and previous != identity)
                         or (kind.startswith('item.') and previous[0] == 'item' and previous != identity))
                if close:
                    if key in self._carry:
                        self._resolve(key, closing=True)
                    self._end_continuation(key)
                    self._set_left_context(key)
            # Include list delimiters/separators: sum(frame_bytes + 2) is the
            # exact serialized size of a nonempty pending list. Edits adjust only
            # the changed string's encoded size; no prior frame is reserialized.
            size = len(json.dumps(clean, ensure_ascii=False).encode('utf-8')) + 2
            self._pending.append(clean)
            self._pending_sizes[id(clean)] = size
            self._pending_bytes += size
            active_paths = set()
            def slot(node, key, path, protected):
                item = node[key]
                if isinstance(item, str) and not protected:
                    stream = (identity, kind, path)
                    active_paths.add(stream)
                    # Empty fragments cannot change prefix or token state.
                    # Keep their ordered pending frames, but no duplicate carry
                    # slots and no rescan of an undecided retained prefix.
                    if not item:
                        return
                    self._carry.setdefault(stream, []).append((clean, node, key))
                    held = self._short_token_suffix.get(stream)
                    suffix = self._extend_short_token(held[0], item) if held is not None and not final else None
                    if suffix is None:
                        self._resolve(stream, closing=final)
                    else:
                        self._hold_short_token(stream, suffix)
                else:
                    node[key] = walk(item, path, protected)
            def walk(node, path=(), protected=False):
                if isinstance(node, dict):
                    for key in node:
                        self._scrub(key, True)
                        locked = protected or key in _PROTECTED or 'usage' in key.lower() or key.endswith('_tokens')
                        slot(node, key, path + (key,), locked)
                elif isinstance(node, list):
                    for index in range(len(node)):
                        slot(node, index, path + (index,), protected)
                else:
                    return self._scrub(node, protected)
                return node
            walk(clean)
            # A path absent from this stream's next frame is released. Keep
            # left context for still-held paths and for the current frame only.
            for key in self._left_context.keys() | self._base64_context.keys():
                if key[:2] == (identity, kind) and key not in active_paths and key not in self._carry:
                    self._set_left_context(key)
            if completed:
                for key in list(self._carry):
                    if key[0] == identity:
                        self._resolve(key, closing=True)
                for key in tuple(self._continuation_groups.get(identity[0], {}).get(identity, ())):
                    self._end_continuation(key)
                for key in self._left_context.keys() | self._base64_context.keys():
                    if key[0] == identity:
                        self._set_left_context(key)
            if (self._pending_bytes + self._left_context_bytes + self._left_context_key_bytes
                    + self._continuation_bytes + self._short_token_bytes > MAX_INSPECTION_BYTES):
                raise ValueError(REFUSAL)
            return self._drain()
        except (OSError, ValueError, UnicodeError, RecursionError, UnsafeRecord, TypeError, AttributeError):
            self._failed = True
            self._carry.clear()
            self._carry_offsets.clear()
            self._coverage.clear()
            self._short_token_suffix.clear()
            self._short_token_bytes = 0
            self._left_context.clear()
            self._base64_context.clear()
            self._left_context_sizes.clear()
            self._left_context_bytes = 0
            self._left_context_key_bytes = 0
            self._pending.clear()
            self._pending_sizes.clear()
            self._pending_bytes = 0
            self._clear_continuations()
            raise ValueError(REFUSAL) from None

    def finish(self):
        self(None)
        for key in list(self._carry):
            self._resolve(key, closing=True)
        self._clear_continuations()
        self._short_token_suffix.clear()
        self._short_token_bytes = 0
        self._left_context.clear()
        self._base64_context.clear()
        self._left_context_sizes.clear()
        self._left_context_bytes = 0
        self._left_context_key_bytes = 0
        return self._drain()
