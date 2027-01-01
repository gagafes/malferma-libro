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


class QueueOptionsTests(unittest.TestCase):
    def test_hidden_page_controls_do_not_block_text_books(self):
        from malferma_libro.converter_selection import queue_options
        from malferma_libro.epub_converter import ConversionOptions

        profile = ConversionOptions(document_mode="images", target_mib=8, ocr_language="rus")
        options = queue_options(profile, fixed=False, first=40, last=3,
                                metadata={"title": "Книга", "series": "Серия"})
        self.assertEqual(options, ConversionOptions(title="Книга", series="Серия"))
        self.assertEqual(profile.target_mib, 8)

    def test_fixed_modes_and_open_ended_range(self):
        from malferma_libro.converter_selection import queue_options
        from malferma_libro.epub_converter import ConversionOptions

        for mode, target, ocr in (("auto", 8, "rus"), ("text", 0, "rus"), ("images", 8, "")):
            with self.subTest(mode=mode):
                profile = ConversionOptions(document_mode=mode, target_mib=8, ocr_language="rus")
                options = queue_options(profile, fixed=True, first=4, last=0, metadata={})
                self.assertEqual(options, ConversionOptions(
                    document_mode=mode, first_page=4, target_mib=target, ocr_language=ocr,
                ))
                with self.assertRaises(ValueError):
                    queue_options(profile, fixed=True, first=4, last=2, metadata={})

    def test_individual_edits_stay_with_the_book_in_a_batch(self):
        from malferma_libro.converter_batch import source_options
        from malferma_libro.converter_selection import queue_options
        from malferma_libro.epub_converter import ConversionOptions

        profile = ConversionOptions()
        edits = dict(author="Автор", language="ru", cover_path="cover.png", year="1998")
        single = queue_options(profile, fixed=True, first=4, last=8, metadata=edits)
        batch = queue_options(profile, fixed=True, first=1, last=0, metadata={})
        original = ConversionSource(Path("one.pdf"), overrides=single)
        added = ConversionSource(Path("two.pdf"))
        self.assertEqual(source_options(original, batch, single=False), single)
        self.assertEqual(source_options(added, batch, single=False), profile)
