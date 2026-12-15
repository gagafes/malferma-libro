"""Exercise Markdown through the managed GTK reader, including saved navigation."""
import unittest

import test_gui_hyperlinks as fixtures


class MarkdownReadingNativeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.LinkNavigationNativeTest.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        fixtures.LinkNavigationNativeTest.tearDownClass.__func__(cls)

    setUp = fixtures.LinkNavigationNativeTest.setUp
    close_window = fixtures.LinkNavigationNativeTest.close_window
    pump = fixtures.LinkNavigationNativeTest.pump
    open = fixtures.LinkNavigationNativeTest.open
    activate_link = fixtures.LinkNavigationNativeTest.activate_link

    def test_rendered_markers_code_and_canonical_positions_survive_reopen(self):
        from malferma_libro.storage import Library

        path = self.root / "reading notes.md"
        path.write_text("# Начало\n\n[TOC]\n\n7. Первая строка\n8. Вторая строка\n"
                        "   - Вложенная\n\nКоманда: `a   b`.\n\n> Цитата\n\n"
                        "[Ссылка](./reading%20notes.md#раздел)\n\n"
                        + ("Обычное чтение. " * 20 + "\n\n") * 12
                        + "## Раздел\n\nDistinct saved passage.\n\n" + "Далее. " * 150,
                        encoding="utf-8")
        book = self.open(path)
        w = self.window
        chapter = book.chapters[0]
        shown = w.buffer.get_text(w.buffer.get_start_iter(), w.buffer.get_end_iter(), True)
        self.assertIn("7. Первая строка", shown)
        self.assertIn("  • Вложенная", shown)
        self.assertIn("a   b", shown)
        self.assertIn("Команда: a b.", chapter.text)
        code = w.reader_iter_at_offset(chapter.text.index("a b"), after_images=True)
        self.assertTrue(code.has_tag(w.code_tag))
        for i in range(len(chapter.text) + 1):
            self.assertEqual(w.reader_text_offset(w.reader_iter_at_offset(i)), i)
        for link in chapter.links:
            if link.show_contents:
                self.activate_link(link.start)
                self.assertTrue(w.reader_split.get_show_sidebar())
                w.reader_split.set_show_sidebar(False)
                self.pump(.4)
            else:
                self.activate_link(link.start)
                self.assertEqual(w.visible_offset(), link.offset)

        saved = chapter.anchors["раздел"]
        record_id = w.record["id"]
        self.library.add_bookmark(record_id, 0, saved, "Раздел")
        w.save_progress()
        self.assertEqual(Library(self.library.root).find(record_id)["offset"], saved)
        path.unlink()
        w.open_library_book(record_id)
        for _attempt in range(30):
            self.pump(.1)
            if w.book is not book and not w._restoring:
                break
        self.assertIsNot(w.book, book)
        self.assertEqual(w.visible_offset(), saved)
        self.assertEqual(w.record["bookmarks"][0]["offset"], saved)
