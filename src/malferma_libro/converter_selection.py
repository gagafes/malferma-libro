"""Small, explicit conversion queue and a paged local-library picker.

SPDX-License-Identifier: GPL-3.0-or-later
"""

from os.path import abspath
from pathlib import Path
from unicodedata import combining, normalize

from .converter_batch import ConversionSource
from .epub_converter import NATIVE_SUFFIXES, source_suffix


def source_key(path):
    return abspath(path)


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

    def remove(self, path):
        return self._items.pop(source_key(path), None) is not None

    def clear(self):
        self._items.clear()

    def sources(self):
        return list(self._items.values())

    def __contains__(self, path):
        return source_key(path) in self._items


class LibraryPicker:
    """Only materialize one page; retain choices independently of the search."""

    PAGE_SIZE = 10

    def __init__(self, records, queue):
        available = {}
        for record in records:
            source = source_from_record(record)
            if (
                source_suffix(source.path) in NATIVE_SUFFIXES
                and source.path not in queue
            ):
                available.setdefault(source_key(source.path), source)
        self._available = available
        self._index = sorted(
            (
                (source, _search_key(source_description(source)))
                for source in available.values()
            ),
            key=lambda row: row[1],
        )
        self._chosen = {}
        self.set_query("")

    def set_query(self, query):
        tokens = _search_key(query).split()
        self._matches = [
            source
            for source, searchable in self._index
            if all(word in searchable for word in tokens)
        ]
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
