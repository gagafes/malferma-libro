"""Local PDF/EPUB relationships and conservative, page-scoped text alignment."""

from bisect import bisect_right
from dataclasses import dataclass, field
from functools import lru_cache
import re
import subprocess

from .regions import MAX_TEXT_QUOTE_BOXES
from .tasks import check_cancel


def groups(records):
    """Only explicit conversions of the same PDF form a library card."""
    families = {r["id"]: [r] for r in records if r["format"] == "PDF"}
    for record in records:
        key = record.get("source_pdf_id")
        if record["format"] == "EPUB" and isinstance(key, str) and key in families:
            families[key].append(record)
    return {r["id"]: family for family in families.values() if len(family) > 1 for r in family}


def format_badge(family):
    """Show each format once, even if a PDF has several EPUB editions."""
    formats = dict.fromkeys(record["format"].upper() for record in family)
    return " + ".join(formats) if len(formats) > 1 else ""


def cards(records, families):
    if not families:
        return records
    selected = {}
    for record in records:
        family = families.get(record["id"])
        key = family[0]["id"] if family else record["id"]
        if key not in selected or record.get("last_opened_at", "") > selected[key].get("last_opened_at", ""):
            selected[key] = record
    return list(selected.values())


def counterpart(records, item):
    family = groups(records).get(item["id"], ())
    return max((r for r in family if r["format"] != item["format"]),
               key=lambda r: r.get("last_opened_at", ""), default=None)


def copy_key(source, mark):
    field = "start" if "start" in mark else "offset"
    return f"{source['id']}:{field}:{mark['chapter']}:{mark[field]}"


def _compact(text):
    return "".join(text.split())


def _match(text, needle):
    """Return original offsets for one unique, substantial whitespace-insensitive match."""
    needle = _compact(needle)
    if sum(c.isalnum() for c in needle) < 8:
        return None
    joined = _compact(text)
    pos = joined.find(needle)
    if pos < 0 or joined.find(needle, pos + 1) >= 0:
        return None
    nonspace = [i for i, c in enumerate(text) if not c.isspace()]
    return nonspace[pos], nonspace[pos + len(needle) - 1] + 1


@dataclass
class Transfer:
    position: tuple | None = None
    bookmarks: list = field(default_factory=list)
    quotes: list = field(default_factory=list)


def transfer(source, epub, document, cancel=None, *, move=True):
    """Use pagebreak anchors, not relative book lengths. Never change source records."""
    result = Transfer()
    if not epub.compact_paragraphs or document is None:
        return result
    anchors = sorted((i, offset, int(key[5:]) - 1)
                     for i, ch in enumerate(epub.chapters) for key, offset in ch.anchors.items()
                     if re.fullmatch(r"page-[1-9][0-9]{0,6}", key))
    if not anchors or any(n >= document.page_count for _, _, n in anchors):
        return result
    if any(a[:2] >= b[:2] or a[2] >= b[2] for a, b in zip(anchors, anchors[1:])):
        return result
    spans = {}
    for idx, (chapter, start, page) in enumerate(anchors):
        end = len(epub.chapters[chapter].text)
        if idx + 1 < len(anchors) and anchors[idx + 1][0] == chapter:
            end = anchors[idx + 1][1]
        spans[page] = chapter, start, end

    forward = source["format"] == "PDF"

    def locate(i, offset):
        if forward:
            return i if i in spans else None
        index = bisect_right(anchors, (i, offset, document.page_count)) - 1
        if index >= 0 and anchors[index][0] == i:
            return anchors[index][2]
        return None

    @lru_cache(maxsize=4)
    def contents(page):
        check_cancel(cancel)
        i, a, b = spans[page]
        text = epub.chapters[i].text[a:b]
        try:
            layout = document.page_text_layout(page)
            raw = layout.text if layout else document.page_text(page)
        except (ValueError, OSError, subprocess.SubprocessError):
            layout, raw = None, ""
        return text, raw, layout

    def position(i, offset, *, strict=False):
        page = locate(i, offset)
        if page is None:
            return None
        chapter, base, stop = spans[page]
        fallback = None if strict else ((chapter, base) if forward else (page, 0))
        if not strict and (offset == 0 if forward else offset == base):
            return fallback
        text, raw, layout = contents(page)
        if not raw or not text or len(text) > 100000 or len(raw) > 100000:
            return fallback
        if forward:
            if layout:
                candidates = ((abs(box[1] - offset / 100000), j)
                              for j, box in enumerate(layout.boxes) if box)
                pivot = min(candidates, default=(0, 0))[1]
            elif offset:
                return fallback
            else:
                pivot = 0
        else:
            pivot = offset - base
            if pivot > stop - base or layout is None:
                return fallback
        origin, target = (raw, text) if forward else (text, raw)
        # Match a window around the requested character, tolerating line wraps only.
        for size in (96, 48, 24):
            left = max(0, min(pivot - size // 3, len(origin) - size))
            window = origin[left:left + size]
            hit = _match(target, window)
            if not hit or not _match(origin, window):
                continue
            indices = [j for j in range(*hit) if not target[j].isspace()]
            where = indices[min(len(indices)-1, len(_compact(origin[left:pivot])))]
            if forward:
                return chapter, base + where
            if layout.boxes[where]:
                return page, round(layout.boxes[where][1] * 100000)
        return fallback

    if move:
        result.position = position(source["chapter"], source["offset"])
    for mark in source["bookmarks"]:
        check_cancel(cancel)
        if mark.get("paired_from") or "scan_half" in mark:
            continue
        mapped = position(mark["chapter"], mark["offset"], strict=True)
        if mapped is not None:
            new = dict(mark, chapter=mapped[0], offset=mapped[1], paired_from=source["id"],
                       paired_key=copy_key(source, mark))
            if forward:
                new.pop("page", None)
            else:
                new["page"] = mapped[0] + 1
            result.bookmarks.append(new)
    for quote in source.get("quotes", []):
        check_cancel(cancel)
        if quote.get("paired_from") or "box" in quote:
            continue
        page = locate(quote["chapter"], quote["start"])
        if page is None:
            continue
        chapter, base, _ = spans[page]
        text, raw, layout = contents(page)
        if max(len(raw), len(text)) > 100000:
            continue
        src, dst = (raw, text) if forward else (text, raw)
        original = _match(src, quote["text"])
        hit = _match(dst, quote["text"])
        if not hit or not original or original[0] != quote["start"] - (0 if forward else base):
            continue
        value = dst[slice(*hit)]
        if len(value) > 16000:
            continue
        new = dict(quote, text=value, paired_from=source["id"], paired_key=copy_key(source, quote))
        if forward:
            new.pop("text_boxes", None)
            new.update(chapter=chapter, start=base + hit[0])
        else:
            if not layout:
                continue
            _, boxes = layout.select(*hit)
            if not 1 <= len(boxes) <= MAX_TEXT_QUOTE_BOXES:
                continue
            new.update(chapter=page, start=hit[0], text_boxes=[list(b) for b in boxes])
        result.quotes.append(new)
    return result
