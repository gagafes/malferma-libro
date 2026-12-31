"""Regression tests for large-library conversion selection."""

import unittest
from pathlib import Path

from malferma_libro.converter_batch import ConversionSource

try:
    from malferma_libro.converter_selection import ConversionQueue, LibraryPicker
except ModuleNotFoundError:
    ConversionQueue = LibraryPicker = None


def records(count):
    return [
        {
            "id": str(i),
            "path": f"/books/{i}.fb2",
            "title": f"Book {i:04d}",
            "author": ("Author Zero" if i % 2 == 0 else "Другой автор"),
            "source_name": "original.fb2",
        }
        for i in range(count)
    ]


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(
            ConversionQueue, "Explicit conversion queue not implemented"
        )
        self.queue = ConversionQueue()

    def test_background_index_observes_cancellation_and_queue_snapshot(self):
        from malferma_libro.tasks import OperationToken, TaskCancelled

        rows = records(500)
        token = OperationToken()
        self.queue.add(ConversionSource(Path(rows[0]["path"])))
        excluded = self.queue.keys_snapshot()
        self.queue.clear()

        def feed():
            yield rows[0]
            token.cancel()
            yield rows[1]
            self.fail("Indexing continued after cancellation")

        with self.assertRaises(TaskCancelled):
            LibraryPicker(feed(), excluded, cancel=token)
        picker = LibraryPicker(rows, excluded)
        self.assertEqual(picker.total, 499)
        self.assertEqual(picker.page()[0].title, rows[1]["title"])

    def test_initial_queue_is_empty_and_deduplicates(self):
        self.assertEqual(self.queue.sources(), [])
        source = ConversionSource(Path("/books/1.fb2"), "Original", "A")
        self.assertTrue(self.queue.add(source))
        self.assertFalse(self.queue.add(ConversionSource(Path("/books/./1.fb2"))))
        self.assertEqual(self.queue.sources(), [source])
        self.assertTrue(self.queue.remove(source.path))
        self.assertEqual(self.queue.sources(), [])

    def test_search_pages_never_include_entire_library(self):
        picker = LibraryPicker(records(400), self.queue)
        self.assertEqual(picker.total, 400)
        self.assertEqual(len(picker.page()), 10)
        self.assertEqual(picker.page()[0].title, "Book 0000")
        for _ in range(100):
            picker.move(1)
        self.assertEqual(len(picker.page()), 10)
        self.assertEqual(picker.page()[-1].title, "Book 0399")

    def test_selection_persists_across_search_and_pages(self):
        picker = LibraryPicker(records(400), self.queue)
        one = picker.page()[0]
        picker.toggle(one.path, True)
        picker.move(1)
        two = picker.page()[0]
        picker.toggle(two.path, True)
        picker.set_query("другой АВТОР 0399")
        self.assertEqual(len(picker.page()), 1)
        last = picker.page()[0]
        picker.toggle(last.path, True)
        self.assertEqual(picker.selected_sources(), [one, two, last])
        self.assertEqual(self.queue.sources(), [], "Cancel must not change queue")
        for source in picker.selected_sources():
            self.queue.add(source)
        self.assertEqual(self.queue.sources(), [one, two, last])

    def test_unconvertible_and_queued_books_excluded(self):
        rows = records(20)
        rows.extend(
            [
                {
                    "id": "epub",
                    "path": "/books/epub.epub",
                    "title": "Existing EPUB",
                    "author": "",
                },
                {
                    "id": "bad",
                    "path": "/books/bad.exe",
                    "title": "Unsupported",
                    "author": "",
                },
            ]
        )
        self.queue.add(ConversionSource(Path(rows[0]["path"]), "Already queued"))
        picker = LibraryPicker(rows, self.queue)
        self.assertEqual(picker.total, 20)
        picker.set_query("existing EPUB")
        self.assertEqual(picker.total, 1)
        self.assertEqual(picker.page()[0].path, Path("/books/epub.epub"))
        picker.set_query("")
        self.assertNotIn(rows[0]["path"], [str(x.path) for x in picker.page()])

    def test_queue_clear_and_order(self):
        one, two = [ConversionSource(Path(f"/files/{i}.txt")) for i in range(2)]
        self.queue.add(one)
        self.queue.add(two)
        self.assertEqual(self.queue.sources(), [one, two])
        self.assertFalse(self.queue.move_up(0))
        self.assertFalse(self.queue.move_up(2))
        self.assertTrue(self.queue.move_up(1))
        self.assertEqual(self.queue.sources(), [two, one])
        self.assertFalse(self.queue.add(one))
        self.queue.clear()
        self.assertEqual(self.queue.sources(), [])
