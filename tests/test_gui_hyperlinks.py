"""Native smoke tests for authored hyperlinks and their return paths."""

import unittest
from unittest.mock import ANY, patch

from test_books import write_epub
import test_gui_ui

class LinkNavigationNativeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_gui_ui.ReaderInterfaceTests.setUpClass.__func__(cls)
    @classmethod
    def tearDownClass(cls):
        test_gui_ui.ReaderInterfaceTests.tearDownClass.__func__(cls)

    setUp = test_gui_ui.ReaderInterfaceTests.setUp
    close_window = test_gui_ui.ReaderInterfaceTests.close_window
    pump = test_gui_ui.ReaderInterfaceTests.pump

    def open(self, path):
        from malferma_libro.books import load_book
        book = load_book(path)
        self.window.set_default_size(1100, 670)
        self.window.page_layout_options[0].set_active(True)
        self.window.show_book(self.library.import_book(path, book), book)
        self.pump(0.7)
        return book

    def activate_link(self, offset):
        window = self.window
        iterator = window.reader_iter_at_offset(offset, after_images=True)
        window.buffer.place_cursor(iterator)
        self.assertTrue(window.footnote_key_pressed(None, self.Gdk.KEY_Return, 0,
                                                       self.Gdk.ModifierType(0)))
        self.pump(0.7)

    def test_numbered_section_popup_keeps_reader_position_and_history(self):
        path = write_epub(self.root / "sections.epub", overrides={
            "OPS/nav.xhtml": '<nav xmlns:epub="http://www.idpf.org/2007/ops" epub:type="toc">'
                             '<ol><li><a href="chapter.xhtml">Text</a></li></ol></nav>',
            "OPS/chapter.xhtml": '<p>Read<a class="note-ref" href="notes.xhtml#N"><sup>[1]</sup></a></p>',
            "OPS/notes.xhtml": '<section><h2 id="N">1</h2><p>Explanation.</p></section>',
        })
        book = self.open(path)
        w = self.window
        before = w.current_offset()
        self.activate_link(book.chapters[0].text.index("[1]"))
        self.assertIsNotNone(w.note_popup)
        self.assertEqual((w.chapter_index, w.current_offset()), (0, before))
        self.assertFalse(w.link_past or w.link_future)
        w.note_popup.popdown()

    def test_printed_epub_notes_open_in_place(self):
        path = write_epub(self.root / "printed.epub", overrides={
            "OPS/chapter.xhtml": "<html><body><p>Read[1] and [1*].</p></body></html>",
            "OPS/notes.xhtml": "<html><body><h1>Notes</h1><p>[1] one</p><p>[1][*] two</p></body></html>",
        })
        book = self.open(path)
        before = self.window.current_offset()
        with patch.object(self.window, "popup_footnote") as popup:
            for marker, body in (("[1]", "one"), ("[1*]", "two")):
                self.activate_link(book.chapters[0].text.index(marker))
                popup.assert_called_with(self.window.text_view, ANY, body)
        self.assertEqual(self.window.current_offset(), before)

    def test_gutenberg_return_label_opens_complete_note_in_place(self):
        path = write_epub(self.root / "classic.epub", overrides={
            "OPS/chapter.xhtml": '<body><p>Text<a id="fnref-5" href="#fn-5"><sup>[5]</sup></a></p>'
                                 '<p class="footnote"><a id="fn-5" href="#fnref-5">[5]</a> Explanation.</p></body>',
        })
        book = self.open(path)
        before = self.window.current_offset()
        with patch.object(self.window, "popup_footnote") as popup:
            self.activate_link(book.chapters[0].text.index("[5]"))
            popup.assert_called_once_with(self.window.text_view, ANY, "Explanation.")
        self.assertEqual(self.window.current_offset(), before)

    def test_epub_click_and_back_forward(self):
        path = write_epub(self.root / "jumps.epub", overrides={
            "OPS/chapter.xhtml": (
                '<html><body><p id="start">Opening paragraph</p>'
                '<p><a href="notes.xhtml#next">Jump forward</a></p></body></html>'
            ),
            "OPS/notes.xhtml": (
                '<html><body><p>Second section</p><p id="next">Selected passage</p>'
                '<p><a href="chapter.xhtml#start">Go back</a></p></body></html>'
            ),
        })
        book = self.open(path)
        window = self.window
        link, = book.chapters[0].links
        view = window.text_view
        position = view.get_iter_location(window.reader_iter_at_offset(link.start + 2))
        x, y = view.buffer_to_window_coords(self.Gtk.TextWindowType.WIDGET,
                                             position.x + 1, position.y + position.height // 2)
        hit = window.link_iterator(view, x, y)
        self.assertIsNotNone(hit)
        click = next(controller for controller in view.observe_controllers()
                     if isinstance(controller, self.Gtk.GestureClick)
                     and controller.get_propagation_phase() == self.Gtk.PropagationPhase.CAPTURE)
        click.emit("released", 1, x, y)
        self.pump(0.7)
        self.assertEqual(window.chapter_index, 1)
        self.assertEqual(window.visible_offset(), link.offset)
        window.link_back.emit("clicked")
        self.pump(0.7)
        self.assertEqual(window.chapter_index, 0)
        self.assertEqual(window.visible_offset(), 0)
        window.link_forward.emit("clicked")
        self.pump(0.7)
        self.assertEqual(window.chapter_index, 1)
        self.assertEqual(window.visible_offset(), link.offset)

    def test_markdown_and_html_links_go_to_authored_destinations(self):
        window = self.window
        for suffix, content in (
            (".md", "[Third](#title-2)\n\n# Title\n\nOne\n\n# Title\n\nTwo\n\n# Title\n\nThree"),
            (".xhtml", '<html><body><p><a href="./native.xhtml#dest">Target</a></p>'
                       '<p>Earlier text</p><h2 id="dest">Here</h2></body></html>'),
        ):
            with self.subTest(suffix=suffix):
                path = self.root / ("native" + suffix)
                path.write_text(content, encoding="utf-8")
                book = self.open(path)
                link, = book.chapters[0].links
                self.activate_link(link.start)
                self.assertEqual(window.visible_offset(), link.offset)
                window.link_back.emit("clicked")
                self.pump(0.7)
                self.assertEqual(window.visible_offset(), 0)

    def test_html_self_link_survives_reopen_from_managed_library(self):
        path = self.root / "source name.xhtml"
        path.write_text('<p><a href="./source%20name.xhtml#target">Go to paragraph</a></p>'
                        '<p id="target">Destination</p>', encoding="utf-8")
        original = self.open(path)
        window = self.window
        identifier = window.record["id"]
        path.unlink()
        window.open_library_book(identifier)
        for _attempt in range(24):
            self.pump(0.10)
            if window.book is not original and not window._restoring:
                break
        self.assertIsNot(window.book, original)
        link, = window.book.chapters[0].links
        self.activate_link(link.start)
        self.assertEqual(window.visible_offset(), link.offset)
        window.link_back.emit("clicked")
        self.pump(0.6)
        self.assertEqual(window.visible_offset(), 0)

    def test_external_link_uses_desktop_handler_without_changing_reading_history(self):
        path = self.root / "external.html"
        path.write_text('<p><a href="https://example.org/book">External reference</a></p>',
                        encoding="utf-8")
        book = self.open(path)
        window = self.window
        link, = book.chapters[0].links
        offset = window.visible_offset()
        with patch("malferma_libro.app.Gtk.show_uri") as browser:
            self.activate_link(link.start)
            browser.assert_called_once_with(window, link.url, self.Gdk.CURRENT_TIME)
        self.assertEqual(window.visible_offset(), offset)
        self.assertEqual(window.link_past, [])

    def test_fb2_and_zip_jump_to_the_same_authored_image_and_return(self):
        from base64 import b64encode
        from zipfile import ZipFile
        from test_book_images import png

        window = self.window
        encoded = b64encode(png()).decode("ascii")
        source = self.root / "plates.fb2"
        source.write_text(
            '<FictionBook xmlns:l="http://www.w3.org/1999/xlink">'
            '<body><section><title><p>Opening</p></title>'
            '<p><a l:href="#plate">See plate</a></p></section>'
            '<section><title><p>Other chapter</p></title><p>Before</p>'
            '<image l:href="#image-data" id="plate" title="Plate A"/><p>After</p>'
            '</section></body>'
            f'<binary id="image-data" content-type="image/png">{encoded}</binary>'
            '</FictionBook>', encoding="utf-8",
        )
        zipped = self.root / "plates.fb2.zip"
        with ZipFile(zipped, "w") as archive:
            archive.write(source, source.name)
        for path in (source, zipped):
            with self.subTest(path=path.name):
                book = self.open(path)
                link, = book.chapters[0].links
                self.activate_link(link.start)
                self.assertEqual(window.chapter_index, 1)
                self.assertEqual(window.visible_offset(), book.chapters[1].anchors["plate"])
                window.link_back.emit("clicked")
                self.pump(0.7)
                self.assertEqual((window.chapter_index, window.visible_offset()), (0, 0))

    def test_converted_book_heading_and_notes_on_page(self):
        from malferma_libro.epub_converter import convert_epub

        src = self.root / "short.txt"
        path = self.root / "short.epub"
        src.write_text("Глава первая\n\nТекст[1].\n\nЕщё[2].\n\nПримечания\n\n1. Один.\n\n2. Два.")
        convert_epub(src, path)
        book = self.open(path)
        w = self.window
        self.assertTrue(w.notes_button.get_visible())
        tag = w.heading_tags[book.chapters[0].headings[0][2] - 1]
        self.assertGreater(tag.props.scale, 1)
        self.assertTrue(w.reader_iter_at_offset(0).has_tag(tag))
        first, second = book.chapters[0].footnotes
        view = w.text_view
        rect = view.get_iter_location(w.reader_iter_at_offset(first.start))
        x, y = view.buffer_to_window_coords(self.Gtk.TextWindowType.WIDGET,
                                            rect.x + rect.width // 2, rect.y + rect.height // 2)
        self.assertIsNotNone(w.link_iterator(view, x, y))
        w.notes_button.emit("clicked")
        self.pump()
        dialog = next(d for d in self.Gtk.Window.get_toplevels()
                      if isinstance(d, self.Gtk.Dialog) and d.get_visible() and d.get_transient_for() is w)
        children = list(test_gui_ui.descendants(dialog.get_content_area()))
        buttons = [c for c in children if isinstance(c, self.Gtk.Button)]
        text = next(c for c in children if isinstance(c, self.Gtk.TextView))
        self.assertIn("Один.", text.get_buffer().props.text)
        buttons[1].emit("clicked")
        self.assertIn("Два.", text.get_buffer().props.text)
        with patch.object(w, "jump_to_link") as jump:
            buttons[2].emit("clicked")
            jump.assert_called_once_with(0, second.start)
