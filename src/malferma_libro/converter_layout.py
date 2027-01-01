"""Conservative page zoning for the EPUB converter, in source coordinates."""

from collections import Counter, defaultdict
from dataclasses import replace
from statistics import median
import unicodedata

from .tasks import check_cancel, report_progress


def _segments(line, gap):
    """Some extractors put words from both columns in one physical line."""
    words = line.words
    cuts = [i for i in range(1, len(words)) if words[i][1] - words[i - 1][3] >= gap]
    if not cuts or " ".join(w[0] for w in words) != line.text:
        yield line
        return
    start = 0
    for end in cuts + [len(words)]:
        group = words[start:end]
        yield replace(line, text=" ".join(w[0] for w in group), words=group,
                      x=min(w[1] for w in group), right=max(w[3] for w in group))
        start = end


def _numeric_row(row):
    # A label followed by one or more numeric cells is a weak column cue.
    return len(row) >= 2 and any(
        any(c.isdigit() for c in line.text) and not any(c.isalpha() for c in line.text)
        for _, line in row
    )


def _gutter(rows, width, height):
    """Look for repeated horizontal whitespace between simultaneous lines."""
    votes = Counter()
    unit = width / 100
    for row in rows:
        if _numeric_row(row):
            continue
        for (_, a), (_, b) in zip(row, row[1:]):
            if b.x - a.right < max(height, width * .022):
                continue
            # A single small marginal annotation may have no second row.
            weight = 1
            if (min(a.height, b.height) < .85 * max(a.height, b.height)
                    and max(a.right - a.x, b.right - b.x) > .42 * width):
                weight = 2
            for x in range(max(7, int(a.right / unit) + 1), min(94, int(b.x / unit) + 1)):
                votes[x] += weight
    if not votes or max(votes.values()) < 2:
        return None
    peak = max(votes.values())
    first = min(x for x, v in votes.items() if v == peak)
    last = first
    while votes.get(last + 1) == peak:
        last += 1
    return (first + last) * unit / 2


def _rows(page, height):
    items = []
    gap = max(height * 1.6, page.width * .035)
    for i, block in enumerate(page.blocks):
        for line in block:
            for piece in _segments(line, gap):
                items.append((i, piece))
                if len(items) > 4000:
                    return []
    rows = []
    baseline = 0
    for item in sorted(items, key=lambda pair: pair[1].y + pair[1].height / 2):
        line = item[1]
        center = line.y + line.height / 2
        if not rows or center - baseline > height * .64:
            baseline = center
            rows.append([])
        rows[-1].append(item)
    for row in rows:
        row.sort(key=lambda pair: pair[1].x)
    return rows


def _blocks(items):
    blocks = []
    previous = None
    for index, line in items:
        if index != previous:
            blocks.append([])
        blocks[-1].append(line)
        previous = index
    return blocks


def _is_margin(side, body, width):
    if not side or len(body) < 2:
        return False
    narrow = max(line.right for _, line in side) - min(line.x for _, line in side)
    wide = max(line.right for _, line in body) - min(line.x for _, line in body)
    return (narrow <= width * .24 and narrow < wide * .55
            and median(l.height for _, l in side) < .9 * median(l.height for _, l in body)
            and max(l.bottom for _, l in side) > min(l.y for _, l in body)
            and min(l.y for _, l in side) < max(l.bottom for _, l in body))


def _with_notes(body, notes):
    """Insert marginalia after the nearest complete paragraph, never mid-sentence."""
    attached = defaultdict(list)
    for note in notes:
        nearest = min(range(len(body)), key=lambda i: (
            max(0, body[i].y - note.y, note.y - body[i].bottom), abs(body[i].y - note.y)))
        attached[nearest].append(replace(note, sidebar=True, heading=False))
    return [p for i, paragraph in enumerate(body) for p in (paragraph, *attached[i])]


def _columns(page):
    lines = page.lines()
    if not 2 <= len(lines) <= 2000:
        return [], 0, None
    height = median(l.height for l in lines)
    rows = _rows(page, height)
    return rows, height, _gutter(rows, page.width, height)


_HEADERS = frozenset("""
    название автор год дата страна столица город наименование тип количество цена
    единица значение параметр описание обозначение символ термин определение
    name title author year date country capital city type quantity price unit
    value parameter description symbol term definition
""".split())


def _tables(rows, height):
    """Distinguish aligned rows of data from parallel columns of prose."""
    i = 0
    while i < len(rows):
        first = rows[i]
        end = i + 1
        if 2 <= len(first) <= 24:
            while end < len(rows):
                row = rows[end]
                if (len(row) != len(first)
                        or row[0][1].y - rows[end - 1][0][1].bottom > 3 * height
                        or any(min(abs(a.x - b.x), abs(a.right - b.right)) > height
                               for (_, a), (_, b) in zip(first, row))):
                    break
                end += 1
            labels = {line.text.strip().casefold() for _, line in first}
            if end - i >= 3 and (len(labels & _HEADERS) >= 2 or sum(map(_numeric_row, rows[i:end])) >= 2):
                yield i, end
        i = end


def _grid(rows):
    from .converter_reflow import _make_paragraph

    cells = [line for row in rows for _, line in row]
    block = _make_paragraph(cells, literal=True)
    # Both separators occupy one character, preserving all line offsets.
    text = "\n".join("\t".join(line.text for _, line in row) for row in rows)
    return replace(block, text=text)


def ordered_paragraphs(page, render, depth=0):
    """Split at a supported gutter, restarting at each spanning block."""
    if depth >= 3:
        return render(page)
    rows, height, cut = _columns(page)
    if depth == 0:
        grids = list(_tables(rows, height))
        if grids:
            result = []
            offset = 0
            for start, end in [*grids, (len(rows), len(rows))]:
                if start > offset:
                    blocks = _blocks(item for row in rows[offset:start] for item in row)
                    result.extend(ordered_paragraphs(replace(page, blocks=blocks), render, 1))
                if start < end:
                    result.append(_grid(rows[start:end]))
                offset = end
            return result
    if cut is None:
        return render(page)

    result, left, right, across = [], [], [], []

    def section(items):
        return replace(page, blocks=_blocks(items))

    def flush():
        if not left or not right:
            result.extend(render(section(left or right)))
        elif _is_margin(left, right, page.width) or _is_margin(right, left, page.width):
            side, main = (left, right) if _is_margin(left, right, page.width) else (right, left)
            result.extend(_with_notes(ordered_paragraphs(section(main), render, depth + 1),
                                     render(section(side))))
        else:
            columns = [left, right]
            directions = Counter(unicodedata.bidirectional(c) for _, l in left + right for c in l.text[:80])
            if directions["R"] + directions["AL"] > directions["L"]:
                columns.reverse()
            for column in columns:
                result.extend(ordered_paragraphs(section(column), render, depth + 1))
        left.clear()
        right.clear()

    for row in rows:
        # Keep small-print footers below both columns. A short centered
        # title can span the gutter even when its ink misses the cut.
        single = row[0][1] if len(row) == 1 else None
        footer = single and single.y >= page.height * .68 and single.height < height * .88
        title = (single and single.height > height * 1.25
                 and abs((single.x + single.right) / 2 - page.width / 2) < page.width * .12)
        if footer or title or _numeric_row(row) or any(l.x < cut < l.right for _, l in row):
            if left or right:
                flush()
            across.extend(row)
        else:
            if across:
                result.extend(render(section(across)))
                across.clear()
            for item in row:
                (left if item[1].right <= cut else right).append(item)
    if across:
        result.extend(render(section(across)))
    if left or right:
        flush()
    return result


def _djvu_page(form):
    """DjVu coordinates start at the lower left. Reject incomplete text trees."""
    from .converter_reflow import Line, Page
    from .djvu_links import _string

    if not isinstance(form, list) or len(form) < 6 or form[0] != b"page":
        return None
    x0, y0, x1, y1 = map(int, form[1:5])
    if not (0 < x1 - x0 <= 100000 and 0 < y1 - y0 <= 100000):
        return None

    def bounds(node):
        x, y, right, top = map(int, node[1:5])
        if not (x0 <= x < right <= x1 and y0 <= y < top <= y1):
            raise ValueError
        return x - x0, y1 - top, right - x0, y1 - y

    blocks = []

    def visit(node):
        if not isinstance(node, list) or len(node) < 6:
            raise ValueError
        if node[0] != b"line":
            for child in node[5:]:
                visit(child)
            return
        words = []
        for child in node[5:]:
            if isinstance(child, bytes) and len(node) == 6:
                raw, box = child, bounds(node)
            elif isinstance(child, list) and len(child) == 6 and child[0] == b"word":
                raw, box = child[5], bounds(child)
            else:
                raise ValueError
            text = _string(raw).strip()
            if not text or "\n" in text:
                raise ValueError
            words.append((text, *box))
        blocks.append([Line(" ".join(w[0] for w in words), *bounds(node), tuple(words))])

    visit(form)
    return Page(x1 - x0, y1 - y0, blocks)


def read_djvu_layouts(document, first, last, cancel, edges=None):
    """Request bounded batches from the existing DjVuLibre installation."""
    from .converter_reflow import clean_scan_lines, edge_lines, note_body_height
    from .djvu import _run
    from .djvu_links import _forms

    pages = []
    count = chars = 0
    for start in range(first, last, 8):
        check_cancel(cancel)
        end = min(last, start + 8)
        try:
            # A dense batch may exceed the token limit of the DjVu
            # parser. Try line-level boxes before falling back to plain text.
            for detail in ("word", "line"):
                raw = _run(document.path, "djvutxt", [f"--detail={detail}", f"--page={start + 1}-{end}"],
                           limit=8 * 1024 * 1024)
                forms = list(_forms(raw))
                if len(forms) == end - start:
                    break
        except (OSError, ValueError):
            forms = []
        report_progress(cancel, end - first, last - first)
        if len(forms) != end - start:
            pages.extend([None] * (end - start))
            continue
        for form in forms:
            try:
                page = _djvu_page(form)
            except (TypeError, ValueError, AttributeError):
                page = None
            # Plain text loses the distinction between prose and small-print notes.
            if page:
                rows, height, cut = _columns(page)
            if (page and cut is None and not note_body_height(page, page.lines())
                    and not any(_tables(rows, height))):
                if edges is not None:
                    edges[len(pages)] = edge_lines(page)
                page = None
            if page:
                clean_scan_lines(page)
                count += len(page.blocks)
                chars += sum(len(line.text) for line in page.lines())
                if count > 250000 or chars > 24 * 1024 * 1024:
                    return [None] * (last - first)
            pages.append(page)
    return pages


def ocr_order(groups, original, sidebars=None, *, notes=None, page_height=0, reflow=True, margins=None, footer=None):
    """Use Tesseract coordinates for reading order, page edges and notes."""
    from .converter_reflow import Line, Page, _make_paragraph, _printed_footnotes, clean_scan_lines, edge_lines

    if not 2 <= len(groups) <= 2000:
        return original
    blocks = []
    previous = None
    width = height = 0
    for key, words in groups:
        if key[:3] != previous:
            blocks.append([])
            previous = key[:3]
        x = min(w[1] for w in words)
        y = min(w[2] for w in words)
        right = max(w[3] for w in words)
        bottom = max(w[4] for w in words)
        width, height = max(width, right), max(height, bottom)
        blocks[-1].append(Line(" ".join(w[0] for w in words), x, y, right, bottom, tuple(words)))
    page = Page(width, max(height, page_height), blocks)
    if reflow:
        clean_scan_lines(page)
        if margins is not None and page_height >= height:
            margins.update(edge_lines(page))

    def render(region):
        return [_make_paragraph(block, literal=True) for block in region.blocks]

    ordered = ordered_paragraphs(page, render) if reflow else render(page)
    if sidebars is not None:
        sidebars.update(i for i, paragraph in enumerate(ordered) if paragraph.sidebar)
    text = "\n\n".join(p.text for p in ordered)
    if notes is not None:
        notes.extend(_printed_footnotes(page, ordered, text, ocr=True, footer=footer))
    return text
