"""Read DjVuLibre's printed annotation data without executing it."""

import re
from urllib.parse import unquote, parse_qsl

from .document_links import DocumentLink, document_web_link

_TOKEN = re.compile(rb'\s+|"(?:[^"\\]|\\[\s\S])*"|[()]|[^"()\s]+')
_ESCAPE = re.compile(rb'\\([0-7]{1,3}|.)', re.DOTALL)
_NUMBER = re.compile(rb'[+-]?\d{1,8}\Z')


def _string(raw):
    if not raw.startswith(b'"') or len(raw) > 8194:
        return ""
    def replace(match):
        c = match[1]
        if c[:1] in b"01234567":
            return bytes((int(c, 8) & 255,))
        return {b"n": b"\n", b"r": b"\r", b"t": b"\t"}.get(c, c)
    return _ESCAPE.sub(replace, raw[1:-1]).decode("utf-8", errors="replace")


def _forms(data):
    """Stream balanced top-level records; bound token count and nesting."""
    stack = []
    end = 0
    for i, match in enumerate(_TOKEN.finditer(data)):
        if i >= 32768 or match.start() != end:
            return
        end = match.end()
        token = match[0]
        if token == b"(":
            if len(stack) >= 24:
                return
            stack.append([])
        elif token == b")":
            if not stack:
                return
            item = stack.pop()
            if stack:
                stack[-1].append(item)
            else:
                yield item
        elif stack and not token.isspace():
            stack[-1].append(token)


def _geometry(area, width, height):
    if not isinstance(area, list) or not area:
        return None
    kind, *args = area
    if not all(isinstance(value, bytes) and _NUMBER.fullmatch(value) for value in args):
        return None
    if not isinstance(kind, bytes) or kind not in {b"rect", b"text", b"oval", b"poly", b"line"}:
        return None
    vertices = ()
    if kind == b"poly":
        if not 6 <= len(args) <= 256 or len(args) % 2:
            return None
        values = list(map(int, args))
        x, y = min(values[::2]), min(values[1::2])
        right, top = max(values[::2]), max(values[1::2])
        vertices = tuple((px / width, 1 - py / height) for px, py in zip(values[::2], values[1::2]))
    elif kind == b"line" and len(args) == 4:
        a, b, c, d = map(int, args)
        vertices = ((a / width, 1 - b / height), (c / width, 1 - d / height))
        if vertices[0] == vertices[1]:
            return None
        x, right = min(a,c) - width * .008, max(a,c) + width * .008
        y, top = min(b,d) - height * .008, max(b,d) + height * .008
    elif len(args) == 4:
        x, y, w, h = map(int, args)
        right, top = x + w, y + h
    else:
        return None
    x, y, right, top = max(0, x), max(0, y), min(width, right), min(height, top)
    if x < right and y < top:
        return (x / width, 1 - top / height, right / width, 1 - y / height), kind.decode(), vertices
    return None


def parse_links(data, index, count, size, lookup_page):
    results = []
    for form in _forms(data):
        if len(form) < 4 or form[0] != b"maparea":
            continue
        target = form[1]
        if isinstance(target, list):
            target = target[1] if len(target) >= 2 and target[0] == b"url" else b""
        target = _string(target) if isinstance(target, bytes) else ""
        bounds = _geometry(form[3], *size)
        if not bounds or not target:
            continue
        box, shape, vertices = bounds
        if target.startswith(("#", "?")):
            if target.startswith("?"):
                # The DjVu viewer accepts CGI-style page destinations. Do
                # not process settings, remote documents or other directives.
                try:
                    query = parse_qsl(target[1:], strict_parsing=True, max_num_fields=1)
                except ValueError:
                    continue
                if len(query) != 1 or query[0][0] != "page":
                    continue
                key = query[0][1]
            else:
                key = unquote(target[1:])
            if re.fullmatch(r"[+-]?[0-9]{1,8}", key):
                page = index + int(key) if key.startswith(("+", "-")) else int(key) - 1
            else:
                page = lookup_page(key) if key else None
            if page is None or not 0 <= page < count:
                continue
            link = DocumentLink(*box, page=page, shape=shape, vertices=vertices)
        elif document_web_link(target):
            link = DocumentLink(*box, url=target, shape=shape, vertices=vertices)
        else:
            continue
        if link not in results:
            results.append(link)
        if len(results) >= 512:
            break
    return tuple(results)
