"""Folder selection, cancellation and end-to-end folder export."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from malferma_libro.books import load_book
from malferma_libro.converter_batch import ConversionSource, convert_into_library
from malferma_libro.converter_selection import ConversionQueue, scan_sources
from malferma_libro.storage import Library
from malferma_libro.tasks import OperationToken, TaskCancelled


class FolderTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "Books"
        self.inner = self.folder / "Автор"
        self.inner.mkdir(parents=True)

    def test_nested_extensions_hidden_and_links(self):
        for name in ("b.PDF", "A.fB2.ZIP", "cover.png", "out.epub", ".private.txt"):
            (self.folder / name).touch()
        (self.folder / ".cache").mkdir()
        (self.folder / ".cache" / "hidden.txt").touch()
        (self.inner / "Русский.DJV").touch()
        (self.inner / "loop").symlink_to(self.folder)
        (self.inner / "alias.txt").symlink_to(self.folder / "b.PDF")
        os.mkfifo(self.inner / "pipe.txt")
        sources, errors = scan_sources([self.folder, self.inner, self.folder / "b.PDF"])
        self.assertEqual(errors, [])
        self.assertEqual([s.path.name for s in sources], ["A.fB2.ZIP", "b.PDF", "out.epub", "Русский.DJV"])

    def test_empty_missing_and_cancel(self):
        missing = self.folder / "gone"
        self.assertEqual(scan_sources([self.folder, missing]), ([], [missing]))
        token = OperationToken()
        token.cancel()
        with self.assertRaises(TaskCancelled):
            scan_sources([self.folder], token)

    def test_cancel_during_search_and_repeat(self):
        for i in range(50):
            (self.inner / f"{i}.txt").touch()
        checks = iter([False] * 10 + [True])
        queue = ConversionQueue()
        with self.assertRaises(TaskCancelled):
            scan_sources([self.folder], lambda: next(checks))
        for _ in range(2):
            for source in scan_sources([self.folder])[0]:
                queue.add(source)
        self.assertEqual(len(queue.sources()), 50)

    def test_queue_and_export(self):
        for parent in (self.folder, self.inner):
            (parent / "One.txt").write_text("Text from " + parent.name)
        queue = ConversionQueue()
        original = ConversionSource(self.folder / "One.txt", title="Edited")
        queue.add(original)
        for source in scan_sources([self.folder])[0]:
            queue.add(source)
        self.assertIs(queue.sources()[0], original)
        self.assertEqual(len(queue.sources()), 2)
        dest = self.root / "export"
        dest.mkdir()
        lib = Library(self.root / "library")
        result = convert_into_library(lib, queue.sources(), folder=dest)
        self.assertFalse(result.failures)
        self.assertEqual(len(result.exported), 2)
        self.assertFalse(lib.books)
        self.assertEqual({load_book(path).chapters[0].text for path in result.exported},
                         {"Text from Books", "Text from Автор"})
