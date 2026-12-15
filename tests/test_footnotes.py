import unittest
from pathlib import Path
from malferma_libro.books import _fb2

class FootnoteTests(unittest.TestCase):
    def test_fb2_note_range(self):
        book = _fb2(b'''<FictionBook xmlns:l="http://www.w3.org/1999/xlink">
        <body><section><p>A <a type="note" l:href="#n">[1]</a> B.</p></section></body>
        <body name="notes"><section id="n"><p>First note.</p></section>
        <section id="other"><p>Other note.</p></section></body></FictionBook>''', Path("test.fb2"))
        chapter = book.chapters[0]
        note, = chapter.footnotes
        self.assertEqual(chapter.text[note.start:note.end], "[1]")
        self.assertEqual(note.text, "First note.")

    def test_html_explicit_notes_do_not_convert_ordinary_links(self):
        from malferma_libro.markup import _book_from_html

        chapter, = _book_from_html("""
            <p>A <a role="doc-noteref" href="#n">[1]</a>,
            <a href="#n">normal link</a>, <a href="#chapter">chapter</a>.</p>
            <aside id="n" role="doc-footnote"><p>First line.</p><p>Second paragraph.</p></aside>
            <p id="chapter">Chapter text.</p>
            """, Path("test.html"), "HTML").chapters
        note, = chapter.footnotes
        self.assertEqual(chapter.text[note.start:note.end], "[1]")
        self.assertEqual(note.text, "First line.\n\nSecond paragraph.")
        self.assertEqual([link.offset for link in chapter.links],
                         [chapter.anchors["n"], chapter.anchors["chapter"]])

if __name__ == "__main__":
    unittest.main()
