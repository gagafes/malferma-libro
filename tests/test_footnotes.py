import tempfile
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

    def test_markdown_repeated_refs_blocks_and_literals(self):
        from malferma_libro.markup import load_markdown

        source = """# Chapter

Text[^note] and again[^note]. Missing[^absent]. `Literal[^note]`.

```md
[^note]: Not a definition in a fenced block.
```

[Regular link](#chapter)

[^note]: First *paragraph*, with a word: вернуться.

    Second paragraph.
"""
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, "notes.md")
            path.write_text(source)
            chapter, = load_markdown(path).chapters
        self.assertEqual([chapter.text[n.start:n.end] for n in chapter.footnotes],
                         ["[^note]", "[^note]"])
        self.assertEqual({n.text for n in chapter.footnotes},
                         {"First paragraph, with a word: вернуться.\n\nSecond paragraph."})
        self.assertIn("Missing[^absent]", chapter.text)
        self.assertIn("Literal[^note]", chapter.text)
        labels = [chapter.text[link.start:link.end] for link in chapter.links]
        self.assertEqual(labels[0], "Regular link")
        self.assertEqual(len([label for label in labels[1:] if label.startswith("↩")]), 2)

    def test_html_return_labels_are_removed_only_from_popup(self):
        from malferma_libro.markup import _book_from_html

        chapter, = _book_from_html("""
            <p id="ref">Здесь <a role="doc-noteref" href="#n">[1]</a>.</p>
            <aside id="n"><p>Можно вернуться к чтению.</p>
            <p><a href="#ref">Вернуться</a> <a href="#ref" role="doc-backlink">1</a></p></aside>
            """, Path("test.html"), "HTML").chapters
        note, = chapter.footnotes
        self.assertEqual(note.text, "Можно вернуться к чтению.")
        self.assertIn("Вернуться", chapter.text)
        self.assertEqual(len(chapter.links), 2)

    def test_fb2_return_link_is_kept_in_book_not_in_popup(self):
        book = _fb2("""<FictionBook xmlns:l="http://www.w3.org/1999/xlink">
        <body><section><p id="ref">Text <a type="note" l:href="#n">[1]</a>.</p></section></body>
        <body name="notes"><section id="n"><p>Обычное слово: вернуться.</p>
        <p><a l:href="#ref">Вернуться к тексту</a></p></section></body>
        </FictionBook>""".encode(), Path("test.fb2"))
        self.assertEqual(book.chapters[0].footnotes[0].text, "Обычное слово: вернуться.")
        self.assertIn("Вернуться к тексту", book.chapters[1].text)
        self.assertEqual(len(book.chapters[1].links), 1)

if __name__ == "__main__":
    unittest.main()
