"""Small, explicit conversion queue and a paged local-library picker.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import os
import stat
from dataclasses import replace
from os.path import abspath
from pathlib import Path
from unicodedata import combining, normalize

from .converter_batch import ConversionSource
from .epub_converter import NATIVE_SUFFIXES, source_suffix
from .tasks import check_cancel


def queue_options(profile, *, fixed, first, last, metadata):
    """Apply visible book fields and ignore inactive document controls."""
    mode = profile.document_mode if fixed else "auto"
    return replace(
        profile,
        document_mode=mode,
        target_mib=profile.target_mib if fixed and mode != "text" else 0,
        ocr_language=profile.ocr_language if fixed and mode != "images" else "",
        first_page=first if fixed else 1,
        last_page=(last or None) if fixed else None,
        **metadata,
    )


def source_key(path):
    return abspath(path)


def scan_sources(paths, cancel=None):
    """Expand local folders off the GTK thread, without following links."""
    sources = {}
    errors = []
    visited = set()
    pending = list(reversed(paths))
    while pending:
        check_cancel(cancel)
        path = pending.pop()
        try:
            info = path.lstat()
            if stat.S_ISREG(info.st_mode) and source_suffix(path) in NATIVE_SUFFIXES:
                sources.setdefault(source_key(path), ConversionSource(path))
                continue
            if not stat.S_ISDIR(info.st_mode):
                errors.append(path)
                continue
            identity = (info.st_dev, info.st_ino)
            if identity in visited:
                continue
            visited.add(identity)
            children = []
            with os.scandir(path) as entries:
                for entry in entries:
                    check_cancel(cancel)
                    if entry.name.startswith("."):
                        continue
                    child = Path(entry.path)
                    try:
                        if entry.is_dir(follow_symlinks=False) or (
                            source_suffix(child) in NATIVE_SUFFIXES and entry.is_file(follow_symlinks=False)
                        ):
                            children.append(child)
                    except OSError:
                        errors.append(child)
            children.sort(key=lambda p: (p.name.casefold(), p.name), reverse=True)
            pending.extend(children)
        except OSError:
            errors.append(path)
    check_cancel(cancel)
    return list(sources.values()), errors


def source_from_record(record):
    return ConversionSource(
        Path(record["path"]),
        record["title"],
        record["author"],
        record.get("source_name"),
    )


def source_description(source):
    return (
        (source.title or source.path.name)
        + (f" — {source.author}" if source.author else "")
        + f" · {source_suffix(source.path).lstrip('.').upper()}"
    )


def _search_key(value):
    return "".join(c for c in normalize("NFKD", value.casefold()) if not combining(c))


class ConversionQueue:
    def __init__(self):
        self._items = {}

    def add(self, source):
        key = source_key(source.path)
        if key in self._items:
            return False
        self._items[key] = source
        return True

    def update(self, source):
        key = source_key(source.path)
        if key in self._items:
            self._items[key] = source

    def move_up(self, position):
        if not 0 < position < len(self._items):
            return False
        items = list(self._items.items())
        items[position - 1], items[position] = items[position], items[position - 1]
        self._items = dict(items)
        return True

    def remove(self, path):
        return self._items.pop(source_key(path), None) is not None

    def clear(self):
        self._items.clear()

    def sources(self):
        return list(self._items.values())

    def keys_snapshot(self):
        return frozenset(self._items)

    def __contains__(self, path):
        return source_key(path) in self._items


class LibraryPicker:
    """Only materialize one page; retain choices independently of the search."""

    PAGE_SIZE = 10

    def __init__(self, records, queue, *, cancel=None):
        excluded = queue.keys_snapshot() if isinstance(queue, ConversionQueue) else queue
        self._available = {}
        self._index = []
        for record in records:
            check_cancel(cancel)
            key = source_key(record["path"])
            if key in excluded or key in self._available:
                continue
            suffix = source_suffix(record["path"])
            if suffix not in NATIVE_SUFFIXES:
                continue
            source = source_from_record(record)
            self._available[key] = source
            self._index.append((source, _search_key(source_description(source))))
        check_cancel(cancel)
        self._index.sort(key=lambda row: row[1])
        check_cancel(cancel)
        self._chosen = {}
        self.set_query("")

    def set_query(self, query):
        tokens = _search_key(query).split()
        self._matches = [
            source
            for source, searchable in self._index
            if all(word in searchable for word in tokens)
        ] if tokens else [source for source, _ in self._index]
        self.offset = 0

    @property
    def total(self):
        return len(self._matches)

    def page(self):
        return self._matches[self.offset : self.offset + self.PAGE_SIZE]

    def move(self, delta):
        last = max(0, (self.total - 1) // self.PAGE_SIZE * self.PAGE_SIZE)
        self.offset = max(0, min(last, self.offset + delta * self.PAGE_SIZE))

    def toggle(self, path, active):
        key = source_key(path)
        if active and key in self._available:
            self._chosen[key] = self._available[key]
        else:
            self._chosen.pop(key, None)

    def is_selected(self, path):
        return source_key(path) in self._chosen

    def selected_sources(self):
        return list(self._chosen.values())
