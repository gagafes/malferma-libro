"""Cancellation, duplicate handling, and real converter progress."""

import tempfile
import unittest
from pathlib import Path

from malferma_libro.converter_batch import ConversionSource, convert_into_library
from malferma_libro.storage import Library
from malferma_libro.tasks import OperationToken, TaskCancelled


class BatchQualityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.lib = Library(self.root / "library")

    def source(self, name, text):
        p = self.root / (name + ".txt")
        p.write_text(text)
        return ConversionSource(p)

    def test_batch_duplicate_is_reported_without_new_record(self):
        source = self.source("same", "Some unique content.")
        one = convert_into_library(self.lib, [source])
        two = convert_into_library(self.lib, [source])
        self.assertEqual(len(self.lib.books), 1)
        self.assertEqual(one.duplicates, 0)
        self.assertEqual(two.duplicates, 1)
        self.assertEqual(one.imported[0]["id"], two.imported[0]["id"])

    def test_batch_cancel_after_committed_book_keeps_that_book(self):
        one = self.source("one", "First source.")
        two = self.source("two", "Second source.")
        token = OperationToken()
        token.add_progress_callback(
            lambda done, total: token.cancel() if done >= 1 else None
        )
        with self.assertRaises(TaskCancelled):
            convert_into_library(self.lib, [one, two], cancel=token)
        self.assertEqual(len(self.lib.books), 1)
        self.assertEqual(one.path.read_text(), "First source.")
        self.assertEqual(two.path.read_text(), "Second source.")
        self.assertFalse(
            any(p.name.startswith(".import-") for p in self.lib.books_dir.iterdir())
        )

    def test_batch_progress_is_monotonic_and_independent_of_failures(self):
        first = self.source("one", "First source.")
        broken = self.root / "bad.fb2"
        broken.write_text("invalid")
        last = self.source("two", "Second source.")
        token = OperationToken()
        values = []
        token.add_progress_callback(lambda done, total: values.append((done, total)))
        result = convert_into_library(
            self.lib, [first, ConversionSource(broken), last], cancel=token
        )
        self.assertEqual(len(result.imported), 2)
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(values[0], (0, 3))
        self.assertEqual(values[-1], (3, 3))
        self.assertEqual([x[0] for x in values], sorted(x[0] for x in values))

    def test_worker_returns_image_warning_to_batch_result(self):
        p = self.root / "missing.fb2"
        p.write_text(
            '<FictionBook xmlns:l="http://www.w3.org/1999/xlink"><body><section><p>Text.</p><image l:href="#missing.png"/></section></body></FictionBook>'
        )
        result = convert_into_library(self.lib, [ConversionSource(p)])
        self.assertEqual(len(result.imported), 1)
        self.assertFalse(result.failures)
        self.assertEqual(len(result.warnings), 1)
