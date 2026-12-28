"""Cross-page PDF notes tested after converting and reopening a real EPUB."""

from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from malferma_libro.epub_converter import ConversionOptions, convert_epub
from test_converter_quality import line, make_pdf


def page(body, footer, *, size=9, x=55, bold=False):
    return (
        line(55, 705, body)
        + line(55, 685, "The main text stays here.")
        + line(x, 115, footer, size, bold)
    )


class PageNotes(unittest.TestCase):
    def convert(self, *pages, **options):
        with tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / "notes.pdf"
            make_pdf(pdf, pages)
            out = pdf.with_suffix(".epub")
            book = convert_epub(pdf, out, ConversionOptions(**options))
            self.body = " ".join(ch.text for ch in book.chapters)
            with ZipFile(out) as z:
                self.notes = ET.fromstring(z.read("EPUB/notes.xhtml"))
                ids = {node.get("id") for node in self.notes.findall(".//{*}aside")}
                refs = [
                    node.get("href")
                    for name in z.namelist()
                    if "chapter-" in name
                    for node in ET.fromstring(z.read(name)).iter()
                    if node.get("{http://www.idpf.org/2007/ops}type") == "noteref"
                ]
                self.assertTrue(refs)
                self.assertEqual(set(refs), {"notes.xhtml#" + key for key in ids})
            return [
                (ch.text[n.start : n.end], n.text)
                for ch in book.chapters
                for n in ch.footnotes
            ]

    def test_two_pages_and_following_note(self):
        notes = self.convert(
            page("See [7] and [7].", "[7] A note that continues"),
            page("another paragraph [8].", "on the following page.", bold=True)
            + line(55, 96, "[8] Independent note.", 9),
        )
        self.assertEqual(
            notes,
            [("[7]", "A note that continues on the following page.")] * 2
            + [("[8]", "Independent note.")],
        )
        self.assertIn("another paragraph", self.body)
        self.assertNotIn("A note that continues", self.body)
        self.assertNotIn("on the following page", self.body)
        self.assertIn(
            "on the following page.",
            ["".join(n.itertext()) for n in self.notes.findall(".//{*}strong")],
        )

    def test_three_pages_multiline_and_hyphen(self):
        notes = self.convert(
            page("See [1].", "[1] A well-"),
            page("Second page.", "known example")
            + line(55, 102, "continues here and", 9),
            page("Third page.", "ends here."),
        )
        self.assertEqual(
            notes, [("[1]", "A well-known example continues here and ends here.")]
        )

    def test_do_not_guess(self):
        for text, other in [
            ("Complete.", page("Body.", "unrelated footer")),
            ("Incomplete", page("Body.", "lowercase main text", size=12)),
            ("Incomplete", page("Body.", "unrelated caption", x=270)),
            ("Incomplete", page("Body.", "[1] New definition.")),
            ("Incomplete", page("Body.", "Figure 3. A caption.")),
            ("Incomplete", page("Body.", "fig. 3: a small caption")),
            ("Incomplete", page("Body.", "https://example.org")),
            ("Incomplete", page("Body.", "small caption", size=6)),
        ]:
            with self.subTest(text=text, other=other):
                self.assertEqual(
                    self.convert(page("See [1].", "[1] " + text), other),
                    [("[1]", text)],
                )

    def test_no_jump_over_page_or_range(self):
        first = page("See [1].", "[1] An open note")
        last = page("Next.", "in another section.")
        self.assertEqual(
            self.convert(first, line(55, 690, "Unrelated."), last),
            [("[1]", "An open note")],
        )
        self.assertEqual(
            self.convert(first, last, last_page=1), [("[1]", "An open note")]
        )

    def test_explicit_continuation_must_have_matching_marker(self):
        first = page("See [3].", "[3] First sentence.")
        second = page("Next paragraph.", "[3] (continued) Second sentence.")
        self.assertEqual(
            self.convert(first, second), [("[3]", "First sentence. Second sentence.")]
        )
        other = page("Next paragraph.", "[4] (continued) Second sentence.")
        self.assertEqual(self.convert(first, other), [("[3]", "First sentence.")])
        self.assertIn("Second sentence.", self.body)

    def test_folios_and_later_callout_offsets(self):
        first = page("See [1].", "[1] First note runs") + line(284, 28, "51")
        second = page("See [2].", "across the boundary.") + line(284, 28, "52")
        third = page("Last reference [3].", "[3] Still points here.")
        self.assertEqual(
            self.convert(first, second, third, remove_margins=False),
            [
                ("[1]", "First note runs across the boundary."),
                ("[3]", "Still points here."),
            ],
        )
        self.assertIn("51", self.body)
        self.assertIn("52", self.body)

    def test_restart_numbering_and_two_distinct_continuations(self):
        notes = self.convert(
            page("See [1].", "[1] A note starts"),
            page("Another chapter [1].", "and ends.")
            + line(55, 96, "[1] Next note starts", 9),
            page("More text.", "and also ends."),
        )
        self.assertEqual(
            notes,
            [
                ("[1]", "A note starts and ends."),
                ("[1]", "Next note starts and also ends."),
            ],
        )

    def test_russian_symbols_and_ambiguous_definitions(self):
        from malferma_libro.converter_notes import join_printed_notes
        from malferma_libro.converter_reflow import Line, Page, paragraphs, page_text
        from malferma_libro.books import Chapter

        def build(*strings):
            pages, blocks, chapters = [], [], []
            for footers in strings:
                rows = [Line("Ссылка [4] в тексте.", 50, 90, 300, 103)]
                rows.extend(
                    Line(value, 50, 650 + i * 12, 290, 659 + i * 12)
                    for i, value in enumerate(footers)
                )
                layout = Page(600, 800, [[r] for r in rows])
                pages.append(layout)
                blocks.append(paragraphs(layout))
                text, _, _, notes = page_text(blocks[-1], page=layout)
                chapters.append(Chapter("Тест", text, footnotes=notes))
            join_printed_notes(chapters, pages, blocks, None)
            return chapters[0].footnotes

        notes = build(["[4] См. описание"], ["в следующей главе."])
        self.assertEqual(notes[0].text, "См. описание в следующей главе.")
        notes = build(["[4] Первое."], ["[4] (продолжение) Второе."])
        self.assertEqual(notes[0].text, "Первое. Второе.")
        self.assertFalse(build(["[4] Вариант", "[4] Другой"], ["текст."]))

    def test_name_after_comma_keeps_note_but_not_figure(self):
        for tail, extra in [("Ivan Petrov.", " Ivan Petrov."), ("Figure 1. City", "")]:
            self.assertEqual(self.convert(page("See [1].", "[1] Source,"),
                                          page("Next.", tail)), [("[1]", "Source," + extra)])
