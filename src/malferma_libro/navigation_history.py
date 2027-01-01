"""Per-book navigation positions. Only coordinates, never excerpts, go to disk."""

LIMIT = 128


def _position(value):
    if not isinstance(value, (tuple, list)) or len(value) not in (2, 5):
        return None
    chapter, offset = value[:2]
    if any(type(n) is not int or n < 0 for n in (chapter, offset)):
        return None
    if len(value) == 2:
        return chapter, offset
    x, half, view = value[2:]
    if (offset > 100000 or type(x) not in (int, float) or not 0 <= x <= 1
            or (half is not None and (type(half) is not int or half not in (0, 1)))
            or not isinstance(view, (tuple, list)) or len(view) != 2):
        return None
    zoom, original = view
    if type(zoom) not in (float, int) or not 25 <= zoom <= 300 or type(original) is not bool:
        return None
    return chapter, offset, x, half, (zoom, original)


def normalize_history(data, book=None):
    if not isinstance(data, dict):
        return {}
    result = {}
    remaining = LIMIT
    for name in ("past", "future"):
        raw = data.get(name)
        if not remaining or not isinstance(raw, (tuple, list)):
            continue
        stack = []
        for value in raw[-remaining:]:
            entry = _position(value)
            if entry is None or (stack and stack[-1] == entry):
                continue
            if book is not None:
                if entry[0] >= len(book.chapters) or (len(entry) == 5) != (book.page_document is not None):
                    continue
                if len(entry) == 2 and entry[1] > len(book.chapters[entry[0]].text):
                    continue
            stack.append(entry)
        if stack:
            result[name] = stack
            remaining -= len(stack)
    return result


def traverse(source, other, origin, steps):
    """Move the history cursor several places with a single reader render."""
    if not 1 <= steps <= len(source):
        return None
    other.append(origin)
    for _ in range(steps - 1):
        other.append(source.pop())
    return source.pop()
