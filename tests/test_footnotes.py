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

if __name__ == "__main__":
    unittest.main()
