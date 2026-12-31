"""Counts from the conversion model and independently reopened EPUB."""

import re

from .i18n import _


def source_counts(book):
    return {
        "toc": len(book.outline or book.chapters),
        "images": sum(len(ch.images) for ch in book.chapters) + book.conversion_report.get("missing", 0),
        "notes": sum(len(ch.footnotes) for ch in book.chapters),
    }


def finish_report(opened, source, counts):
    report = opened.conversion_report
    report["source"] = counts
    report["images"] = sum(len(ch.images) for ch in opened.chapters)
    report["notes"] = sum(len(ch.footnotes) for ch in opened.chapters)
    if report["notes"] and not counts["notes"]:
        counts["notes"] = None  # inferred only when reopening the output
    if "ocr" in source.conversion_report:
        report["ocr"] = source.conversion_report["ocr"]
    report["review"] = source.conversion_report.get("review", [])
    return opened


def report_text(report):
    """Treat worker data as untrusted. Never claim success for missing data."""
    if not isinstance(report, dict) or not isinstance(report.get("source"), dict):
        return ""
    def valid(n):
        return type(n) is int and 0 <= n <= 100_000_000

    parts = []
    for key in ("toc", "images", "notes"):
        before, after = report["source"].get(key), report.get(key)
        if not valid(after) or (before is not None and not valid(before)):
            return ""
        parts.append(f"{after}/{before if before is not None else '—'}")
    links = report.get("links")
    pages = report.get("review")
    if not valid(links) or not isinstance(pages, list) or not all(valid(p) and p for p in pages):
        return ""
    text = _("EPUB / detected in source · Contents {toc} · Images {images} · Note references {notes}").format(
        toc=parts[0], images=parts[1], notes=parts[2])
    text += "\n" + _("Internal links checked: {count}").format(count=links)
    sections = report.get("text_sections")
    if valid(sections) and sections:
        text += "\n" + _("EPUB sections checked for text loss: {count}").format(count=sections)
    if pages:
        text += " · " + _("Pages to review: {pages}").format(pages=page_ranges(pages))
    ocr = report.get("ocr")
    if isinstance(ocr, str) and re.fullmatch(r"[a-zA-Z0-9_]{2,61}(?:[+][a-zA-Z0-9_]{2,61}){0,6}", ocr):
        text += "\nOCR · " + _("Automatic") + " · " + ocr
    return text


def page_ranges(pages):
    spans = []
    for n in sorted(set(pages)):
        if spans and n == spans[-1][1] + 1:
            spans[-1][1] = n
        else:
            spans.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in spans)
