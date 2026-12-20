"""Conservative fallback for EPUBs with printed, chapter-scoped endnotes."""
import re
from collections import defaultdict
from itertools import islice

from .tasks import check_cancel

# Some converters put the translator's star outside the brackets, or even
# give it a pair of its own. Never conflate starred and unstarred series.
_MARK = re.compile(r"\[ *([1-9][0-9]{0,4}) *(?:(\*) *\]|\](\*|\[ *\* *\])?)")
_SOURCE = re.compile(_MARK.pattern + r"|\[(?P<left>[1-9][0-9]{0,3}) +(?P<right>[1-9][0-9]{0,3})(?:\*\]|\]\*)")
_MAX_MARKS = 20000


def _key(title):
    return " ".join(re.split(r"[.:;(]| [–—-] ", title[:512], maxsplit=1)[0].casefold().split())


def _number(match):
    return (int(match[1]), bool(match[2] or match[3])) if match[1] else None


def _definitions(text):
    """Recognize paragraphs, plus a missing line break between sequential notes."""
    # OCR may turn the digit 6 into Cyrillic б. Require both neighbours.
    text = re.sub(r"(?m)(^\[5\*\][^\n]*\n+\[)б(?=\*\][^\n]*\n+\[7\*\])", r"\g<1>6", text)
    marks = list(islice(_MARK.finditer(text), _MAX_MARKS + 1))
    if not marks or len(marks) > _MAX_MARKS:
        return
    starts = []
    for i, m in enumerate(marks):
        n, star = _number(m)
        if m.start() == 0 or text[m.start()-1] == "\n":
            starts.append(m)
        elif (starts and text[m.start()-1] == " " and _number(starts[-1]) == (n-1, star)
              and i+1 < len(marks) and _number(marks[i+1]) == (n+1, star)
              and text[marks[i+1].start()-1] == "\n"):
            starts.append(m)
    for i, m in enumerate(starts):
        end = starts[i+1].start() if i+1 < len(starts) else len(text)
        if end - m.end() <= 32768:
            yield _number(m), text[m.end():end].strip()


def _references(text, notes):
    """Repair split numbers only if the surrounding sequence confirms them."""
    marks = list(islice(_SOURCE.finditer(text), _MAX_MARKS + 1))
    if len(marks) > _MAX_MARKS:
        return
    i = 0
    while i < len(marks):
        m = marks[i]
        if m["left"]:
            left, right = int(m["left"]), int(m["right"])
            combined = int(m["left"] + m["right"]), True
            if (combined in notes and 0 < i < len(marks)-1
                    and _number(marks[i-1]) == (combined[0]-1, True)
                    and _number(marks[i+1]) == (combined[0]+1, True)):
                yield m.start(), m.end(), combined
            elif (left, False) in notes and (right, True) in notes and combined not in notes:
                yield m.start(), m.end("left"), (left, False)
                yield m.start("right"), m.end(), (right, True)
        elif (0 < i < len(marks)-2 and m.end() == marks[i+1].start()
              and marks[i+1][1] and not _number(m)[1]
              and (key := (int(m[1] + marks[i+1][1]), _number(marks[i+1])[1])) in notes
              and _number(marks[i-1]) == (key[0]-1, key[1])
              and _number(marks[i+2]) == (key[0]+1, key[1])):
            yield m.start(), marks[i+1].end(), key
            i += 1
        else:
            yield m.start(), m.end(), _number(m)
        i += 1


def add_printed_notes(chapters, cancel=None):
    from .books import Footnote, _title_kind

    def section_heading(c):
        # The table of contents can use a different label from the heading.
        return c.kind == "notes" and "notes" in (_title_kind(c.title),
                                                 _title_kind(c.text[:128].partition("\n")[0]))

    first = next((i for i, c in enumerate(chapters) if section_heading(c)), None)
    if not first:
        return
    sources = defaultdict(list)
    for index, c in enumerate(chapters[:first]):
        if c.kind == "chapter" and "[" in c.text:
            sources[_key(c.title)].append(index)

    tables = defaultdict(dict)
    remaining = _MAX_MARKS
    in_section = False
    for c in chapters[first:]:
        check_cancel(cancel)
        heading = section_heading(c)
        if heading:
            in_section = True
        if not in_section:
            continue
        candidates = sources.get(_key(c.title), ())
        if heading and len(sources) == 1:
            candidates = next(iter(sources.values()))
        if len(candidates) != 1:
            in_section = heading
            continue
        table = tables[candidates[0]]
        found = False
        for number, body in _definitions(c.text):
            remaining -= 1
            if remaining < 0:
                return
            found = True
            # A repeated definition has no reliable destination.
            table[number] = body if number not in table else None
        in_section = heading or found

    for index, table in tables.items():
        check_cancel(cancel)
        chapter = chapters[index]
        occupied = sorted((item.start, item.end) for item in (*chapter.links, *chapter.footnotes))
        cursor = 0
        for start, end, number in _references(chapter.text, table):
            body = table.get(number)
            if not body:
                continue
            while cursor < len(occupied) and occupied[cursor][1] <= start:
                cursor += 1
            if cursor < len(occupied) and occupied[cursor][0] < end:
                continue
            if not remaining:
                return
            remaining -= 1
            chapter.footnotes.append(Footnote(start, end, body))
        chapter.footnotes.sort(key=lambda note: note.start)
