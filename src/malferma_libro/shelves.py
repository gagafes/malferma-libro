"""Portable shelf predicates and chapter-relative highlights."""
from collections import Counter
from datetime import datetime
from html import escape
import re
import time

from .appearance import LIGHT_MARKS as COLORS
from .regions import valid_box, MAX_TEXT_QUOTE_BOXES

FIELDS = ("pages", "author", "title", "format", "status", "color", "minimum", "maximum",
          "quotes", "favorite", "notes", "collection", "recent", "forgotten")


def valid_text(value, limit):
    return isinstance(value, str) and len(value) <= limit and "\0" not in value and not re.search(r"[\ud800-\udfff]", value)


def valid_shelves(items):
    if not isinstance(items, list):
        return False
    for item in items:
        if not isinstance(item, dict) or not valid_text(item.get("name"), 64):
            return False
        rules = item.get("rules")
        if not isinstance(rules, dict) or type(item.get("any", False)) is not bool:
            return False
        for key, value in rules.items():
            if key not in FIELDS or not valid_text(value, 128):
                return False
            if key in ("pages", "minimum", "maximum", "quotes", "color", "recent", "forgotten") and not value.isdecimal():
                return False
    return True


def valid_marks(book):
    if type(book.get("pages", 0)) is not int or book.get("pages", 0) < 0:
        return False
    marks = book.get("quotes", [])
    if not isinstance(marks, list) or type(book.get("favorite", False)) is not bool:
        return False
    if not valid_text(book.get("collections", ""), 1024):
        return False
    for q in marks:
        if not isinstance(q, dict) or not valid_text(q.get("text"), 16000):
            return False
        if "box" in q:
            if "text_boxes" in q or not valid_box(q["box"]):
                return False
        elif not q["text"].strip():
            return False
        if "text_boxes" in q:
            boxes = q["text_boxes"]
            if (not isinstance(boxes, list) or not 1 <= len(boxes) <= MAX_TEXT_QUOTE_BOXES
                    or not all(valid_box(box) for box in boxes)):
                return False
        if not valid_text(q.get("note", ""), 2000):
            return False
        if any(type(q.get(k)) is not int or not 0 <= q[k] <= 2147483647 for k in ("chapter", "start", "color")):
            return False
        if q["color"] >= len(COLORS):
            return False
    return True


def collection_counts(books, families=None):
    """Count a PDF and its EPUBs once per collection, including disjoint memberships."""
    grouped = {}
    names = {}
    counts = Counter()
    for book in books:
        seen = set()
        for item in book.get("collections", "").split(","):
            name = item.strip()
            if name:
                key = name.casefold()
                names.setdefault(key, name)
                seen.add(key)
        family = families.get(book["id"]) if families else None
        if family:
            previous = grouped.setdefault(family[0]["id"], set())
            seen.difference_update(previous)
            previous.update(seen)
        counts.update(seen)
    return {names[key]: counts[key] for key in sorted(names)}


def matches(book, shelf):
    marks = book.get("quotes", [])
    progress = int(book.get("progress_percent", 0))

    def test(key, value):
        if key in ("author", "title", "format"):
            return value.casefold() in book[key].casefold()
        if key == "collection":
            return value.casefold() in (s.strip().casefold() for s in book.get("collections", "").split(","))
        if key == "status":
            return book.get("reading_status", "unread") == value
        if key == "favorite":
            return book.get("favorite", False)
        if key == "notes":
            return any(q.get("note") for q in marks + book["bookmarks"])
        if key == "color":
            return any(q["color"] == int(value) for q in marks)
        if key == "quotes":
            return len(marks) >= int(value)
        if key == "pages":
            return 0 < book.get("pages", 0) <= int(value)
        if key == "minimum":
            return progress >= int(value)
        if key == "maximum":
            return progress <= int(value)
        try:
            date = book["added_at" if key == "recent" else "last_opened_at"]
            age = (time.time() - datetime.fromisoformat(date).timestamp()) / 86400
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            return False
        return age < int(value) if key == "recent" else age >= int(value)

    return (any if shelf.get("any") else all)(test(k, v) for k, v in shelf["rules"].items())


def export_text(rows, fmt):
    parts = ['<!doctype html><meta charset="utf-8"><title>Malferma Libro</title>'] if fmt == "html" else []
    for book, q in rows:
        title = " — ".join(filter(None, (book["title"], book["author"], str(q["chapter"] + 1))))
        text, note = q["text"], q.get("note", "")
        if fmt == "html":
            parts.append(f'<h3>{escape(title)}</h3><blockquote style="white-space:pre-wrap;color:#242424;background:{COLORS[q["color"]]}">'
                         f'{escape(text)}</blockquote><p style="white-space:pre-wrap">{escape(note)}</p>')
        elif fmt == "md":
            def safe(s):
                return re.sub(r"([\\`*_{}\[\]()#+.!|~-])", r"\\\1", escape(s, quote=False))
            parts.append("### " + safe(title) + "\n\n> " + safe(text).replace("\n", "\n> ") + "\n\n" + safe(note))
        else:
            parts.append(f"{title}\n{text}\n{note}")
    return "\n\n".join(parts)
