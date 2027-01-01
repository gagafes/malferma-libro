"""Printed note references in EPUBs without hyperlinks."""
import tempfile
import unittest
from pathlib import Path

from malferma_libro.books import BookLink, Chapter, Footnote, load_book
from malferma_libro.epub_notes import add_printed_notes
from test_books import write_epub


def section(title="Примечания", body=""):
    return Chapter(title, title + "\n\n" + body, "notes")


class PrintedNoteTests(unittest.TestCase):
    def test_scoped_series_and_stars(self):
        a = Chapter("Глава первая. Вступление", "A[1] B[1*] C[1]* D[2 ]")
        b = Chapter("Глава вторая", "B[1] C[1][*]")
        chapters = [a, b, section(), Chapter("Глава первая", "[1] a\n\n[2] b"),
                    Chapter("Глава вторая", "[1] c"), section("Комментарии"),
                    Chapter("Глава первая", "[1][*] d\n\ncontinued"),
                    Chapter("Глава вторая", "[1*] e")]
        original = [c.text for c in chapters]
        add_printed_notes(chapters)
        self.assertEqual([n.text for n in a.footnotes], ["a", "d\n\ncontinued", "d\n\ncontinued", "b"])
        self.assertEqual([n.text for n in b.footnotes], ["c", "e"])
        self.assertEqual([c.text for c in chapters], original)
        self.assertFalse(any(c.footnotes for c in chapters[2:]))

    def test_no_guessing_duplicate_or_unscoped_notes(self):
        a = Chapter("One", "Book [1] [2]")
        b = Chapter("Two", "Book [1]")
        add_printed_notes([a, b, section(body="[1] global"), Chapter("One", "[1] x\n\n[1] y")])
        self.assertFalse(a.footnotes or b.footnotes)
        add_printed_notes([a, Chapter("One", "[1] x")])
        self.assertFalse(a.footnotes)
        add_printed_notes([a, Chapter("One. Again", "[1]"), section(), Chapter("One", "[1] x")])
        self.assertFalse(a.footnotes)

    def test_explicit_links_take_priority(self):
        c = Chapter("One", "[1] [2] [3]", links=[BookLink(0, 3, 0)],
                    footnotes=[Footnote(4, 7, "authored")])
        add_printed_notes([c, section(body="[1] x\n\n[2] y\n\n[3] z")])
        self.assertEqual(c.footnotes, [Footnote(4, 7, "authored"), Footnote(8, 11, "z")])

    def test_joined_and_split_numbers(self):
        c = Chapter("One", "[47 12*] [50][5][1][52] [10*][1 1*][12*]")
        notes = "[47] a\n[50] b [51] c\n[52] d\n[10*] e\n[11*] f\n[12*] g"
        add_printed_notes([c, section(body=notes)])
        self.assertEqual([n.text for n in c.footnotes], list("agbcdefg"))
        self.assertEqual([c.text[n.start:n.end] for n in c.footnotes[:2]], ["[47", "12*]"])

    def test_real_epub_without_anchors(self):
        with tempfile.TemporaryDirectory() as root:
            path = write_epub(Path(root) / "plain.epub", overrides={
                "OPS/chapter.xhtml": "<html><body><p>Read[1] and [1*].</p></body></html>",
                "OPS/notes.xhtml": "<html><body><h1>Notes</h1><p>[1] one</p><p>[1][*] two</p></body></html>",
            })
            chapter = load_book(path).chapters[0]
            self.assertEqual([n.text for n in chapter.footnotes], ["one", "two"])

    def test_adjacent_superscript_and_bracket_are_separate(self):
        chapter = Chapter("One", "[1] A¹[2] [13]")
        add_printed_notes([chapter, section(body="[1] One\n\n[2] Two\n\n[13] Last")])
        self.assertEqual([n.text for n in chapter.footnotes], ["One", "One", "Two", "Last"])
