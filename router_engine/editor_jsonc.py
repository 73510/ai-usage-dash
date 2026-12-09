"""Small, offset-preserving edits to VS Code's JSON-with-comments settings."""
import json
import re


def masked(text, trailing_commas=True):
    chars = list(text)
    i = 0
    while i < len(text):
        if text[i] == '"':
            _, i = json.JSONDecoder().raw_decode(text, i)
        elif text.startswith('//', i) or text.startswith('/*', i):
            if text.startswith('//', i):
                end = text.find('\n', i)
                end = len(text) if end < 0 else end
            else:
                end = text.find('*/', i + 2)
                if end < 0:
                    raise ValueError('Unterminated settings comment')
                end += 2
            for j in range(i, end):
                if chars[j] not in '\r\n':
                    chars[j] = ' '
            i = end
        else:
            i += 1
    clean = ''.join(chars)
    if not trailing_commas:
        return clean
    i = 0
    while i < len(clean):
        if clean[i] == '"':
            _, i = json.JSONDecoder().raw_decode(clean, i)
        else:
            if clean[i] == ',' and re.match(r'\s*[}\]]', clean[i + 1:]):
                chars[i] = ' '
            i += 1
    return ''.join(chars)


def loads(text):
    value = json.loads(masked(text))
    if not isinstance(value, dict):
        raise ValueError('Editor settings must be an object')
    return value


def set_property(text, name, value=None, *, remove=False):
    clean = masked(text)
    separators = masked(text, trailing_commas=False)
    before = loads(text)
    decoder = json.JSONDecoder()
    opening = clean.index('{')
    i = opening + 1
    fields = []
    while True:
        i = re.search(r'\S', clean[i:]).start() + i
        if clean[i] == '}':
            break
        start = i
        key, i = decoder.raw_decode(clean, i)
        i = re.search(r'\S', clean[i:]).start() + i
        if clean[i] != ':':
            raise ValueError('Invalid editor setting')
        i = re.search(r'\S', clean[i + 1:]).start() + i + 1
        value_start = i
        _, end = decoder.raw_decode(clean, i)
        i = re.search(r'\S', separators[end:]).start() + end
        comma = i if separators[i] == ',' else None
        fields.append((key, start, value_start, end, comma))
        if comma is not None:
            i += 1
        elif clean[i] != '}':
            raise ValueError('Invalid editor setting separator')
    matches = [f for f in fields if f[0] == name]
    if len(matches) > 1:
        raise ValueError('Duplicate managed editor setting')
    expected = dict(before)
    if remove:
        expected.pop(name, None)
        if not matches:
            return text
        field = matches[0]
        _, start, _, end, comma = field
        edits = [(start, end, '')]
        if comma is not None:
            edits.append((comma, comma + 1, ''))
        else:
            index = fields.index(field)
            if index:
                comma = fields[index - 1][4]
                edits.append((comma, comma + 1, ''))
        for start, end, replacement in sorted(edits, reverse=True):
            text = text[:start] + replacement + text[end:]
    else:
        expected[name] = value
        encoded = json.dumps(value, ensure_ascii=False, indent=4).replace('\n', '\n    ')
        if matches:
            _, _, start, end, _ = matches[0]
            text = text[:start] + encoded + text[end:]
        else:
            entry = '\n    ' + json.dumps(name) + ': ' + encoded
            entry += ',' if fields else '\n'
            text = text[:opening + 1] + entry + text[opening + 1:]
    if loads(text) != expected:
        raise ValueError('Editor edit would change unrelated settings')
    return text
