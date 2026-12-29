"""Reopen the EPUB, and also check both directions without the popup reader."""
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from malferma_libro.books import Book, Chapter, Footnote
from malferma_libro.epub_converter import convert_epub, write_epub
from test_converter_multipage import page
from test_converter_quality import line, make_pdf

TYPE = "{http://www.idpf.org/2007/ops}type"


class ConvertedReadingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "read.epub"

    def convert(self, suffix, text):
        source = self.root / ("input." + suffix)
        source.write_text(text)
        self.out.unlink(missing_ok=True)
        return convert_epub(source, self.out)

    def verify_routes(self, book, count):
        notes = [note.text for ch in book.chapters for note in ch.footnotes]
        self.assertEqual(len(notes), count)
        self.assertTrue(all("↩" not in text for text in notes))
        with ZipFile(self.out) as archive:
            docs = {Path(p).name: ET.fromstring(archive.read(p))
                    for p in archive.namelist() if p.endswith(".xhtml")}
        references = 0
        for name, root in docs.items():
            for node in root.iter():
                if node.get(TYPE) != "noteref":
                    continue
                references += 1
                self.assertTrue(node.get("id"))
                file, anchor = node.get("href").split("#")
                dest = file or name
                target = docs[dest].find(f".//*[@id='{anchor}']")
                self.assertIsNotNone(target)
                backs = []
                for item in target.iter():
                    if item.get(TYPE) == "backlink":
                        path, key = item.get("href").split("#")
                        backs.append((path or dest, key))
                self.assertEqual(backs.count((name, node.get("id"))), 1)
        self.assertEqual(references, count)
        return notes

    def test_return_to_every_reference_even_in_different_chapters(self):
        chapters = [Chapter("A", "A[1]", footnotes=[Footnote(1, 4, "One.")]),
                    Chapter("B", "B[2] and [3]", footnotes=[
                        Footnote(1, 4, "One."), Footnote(9, 12, "One.")])]
        book = write_epub(Book("Ref", "", chapters, "FB2"), self.out)
        self.assertEqual(self.verify_routes(book, 3), ["One."] * 3)

    def test_preserve_existing_return_and_add_missing_one(self):
        book = self.convert("html", '<p>See <a id="a" href="#n">1</a> and '
                            '<a href="#n">1</a>.</p><aside id="n" role="doc-footnote">'
                            '<p>First. <a href="#a" role="doc-backlink">↩</a></p></aside>')
        self.assertEqual(self.verify_routes(book, 2), ["First."] * 2)

    def test_office_route_through_rtf(self):
        book = self.convert("rtf", r"{\rtf1\ansi Text{\footnote Real note.} More.}")
        self.assertEqual(self.verify_routes(book, 1), ["Real note."])

    def test_legacy_html_numeric_footnote_with_return(self):
        book = self.convert("html", '<p>Слово<a href="#pr1">1</a><a id="pr1b"></a>.</p>'
                            '<h2>Примѣчанія</h2><p><span class="pagenum">[64]</span>'
                            '<span class="footnote"><a id="pr1"></a>'
                            '<a href="#pr1b">1</a></span> Поясненіе.</p>')
        self.assertEqual(self.verify_routes(book, 1), ["Поясненіе."])
        self.assertIn("[64]", book.chapters[0].text)
        self.assertIn("1 Поясненіе.", book.chapters[0].text)
        self.assertEqual(len(book.chapters[0].links), 1)

    def test_cross_document_return_target(self):
        book = self.convert("html", '<h1>One</h1><p>Text<a href="#note">1</a></p><p>'
                            + ("Long prose. " * 1600)
                            + '</p><h1>Two</h1><aside epub:type="footnote" id="note">Note.</aside>')
        self.assertEqual(len(book.chapters), 2)
        self.assertEqual(self.verify_routes(book, 1), ["Note."])

    def test_widely_spaced_pdf_prose_uses_reader_wrapping(self):
        rows = [
            "The knight was riding down the long winding road, when suddenly",
            "he saw an old man standing by the gate and gesturing to the",
            "strangers on their horses, asking them to wait for him by the",
            "old bridge.",
        ]
        for step in (20, 22, 24, 29):
            with self.subTest(step=step):
                path = self.root / f"prose-{step}.pdf"
                stream = "".join(line(55, 710 - step * i, text) for i, text in enumerate(rows))
                make_pdf(path, [stream + line(55, 530, "Another paragraph.")])
                out = path.with_suffix(".epub")
                book = convert_epub(path, out)
                self.assertEqual(book.chapters[0].text, " ".join(rows) + "\n\nAnother paragraph.")
                with ZipFile(out) as archive:
                    page_xml = ET.fromstring(archive.read("EPUB/chapter-00001.xhtml"))
                    self.assertFalse(page_xml.findall(".//{*}br"))

    def test_wrapped_russian_dialogue_and_lists(self):
        from malferma_libro.epub_converter import _reflow

        prose = ("— Ваша светлость, — начал он, — вольна теперь располагать собой,\n"
                 "как ей заблагорассудится, ибо наглость ваших похитителей уже\n"
                 "повержена в прах.")
        other = "— Кто?\n— Я.\n\n1. Один\n2. Два\n\nТихо.\nНочь.\nТемно."
        text = prose + "\n" + other
        expected = prose.replace("\n", " ") + "\n" + other
        self.assertEqual(self.convert("txt", text).chapters[0].text, expected)
        self.assertEqual(_reflow(text), expected)

    def test_fb2_physical_wrap_keeps_markup_and_verse(self):
        prose = ("такой яростной отвагой напал на одного из монахов, что, если бы тот сам\n"
                 "не бросился на землю, он бы, наверное, вышиб его из седла и опасно\n"
                 "ранил, а не то, пожалуй, и убил.")
        xml = ('<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
               '<body><section><p>' + prose + ' <strong>Конец</strong></p>'
               '<poem><stanza><v>Строка</v><v>Другая строка</v></stanza></poem>'
               '</section></body></FictionBook>')
        book = self.convert("fb2", xml)
        self.assertIn(prose.replace("\n", " ") + " Конец", book.chapters[0].text)
        self.assertRegex(book.chapters[0].text, r"Строка\n+Другая строка")
        with ZipFile(self.out) as archive:
            chapter = ET.fromstring(archive.read("EPUB/chapter-00001.xhtml"))
        self.assertEqual(chapter.find(".//{*}strong").text, "Конец")

    def test_pdf_isolated_lines_keep_stanzas(self):
        path = self.root / "stanzas.pdf"
        make_pdf(path, ["".join(line(55, y, text) for y, text in zip(
            (710, 690, 670, 610, 590, 570),
            ("Spring", "Summer", "Autumn", "One", "Two", "Three"),
        ))])
        book = convert_epub(path, self.out)
        self.assertEqual(book.chapters[0].text, "Spring\nSummer\nAutumn\n\nOne\nTwo\nThree")

    def test_separator_hiding_leaves_code_headings_and_stanzas_alone(self):
        from malferma_libro.textlayout import compact_separators

        text = "Title\n\nBody A\n\nBody B\n\nCode\n\nA\nB\nC\n\nD\nE\nF"
        start = text.index("Code")
        ch = Chapter("C", text, headings=[(0, 5, 1)], code_ranges=[(start, start + 4)])
        self.assertEqual(list(compact_separators(ch)), [text.index("Body B") - 1])
        self.assertEqual(ch.text, text)

    def test_pdf_repeated_reference_and_continuation(self):
        path = self.root / "notes.pdf"
        make_pdf(path, [page("Look [1] and [1].", "[1] A long note"),
                        page("Next page.", "with more detail.")])
        self.assertEqual(self.verify_routes(convert_epub(path, self.out), 2),
                         ["A long note with more detail."] * 2)

    def test_text_notes_keep_source_offsets_and_ignore_ambiguous_numbers(self):
        body = "Фраза[1]. Ещё[1]. Год [2020]. И [2].\n\nПримечания\n\n[1] Верный текст.\n\n[2] A.\n\n[2] Б."
        b = self.convert("txt", body)
        self.assertEqual(self.verify_routes(b, 2), ["Верный текст."] * 2)
        self.assertEqual(b.chapters[0].text, body)
        self.assertEqual([body[n.start:n.end] for n in b.chapters[0].footnotes], ["[1]"] * 2)
        other = self.convert("txt", "Цитата [1].\n\nЛитература\n\n[1] Название, 2017.")
        self.assertFalse(other.chapters[0].footnotes)

    def test_layout_uses_reader_leading_and_preserves_verse(self):
        text = ("В начале довольно длинного прозаического предложения случайно\n"
                "оказался перенос.\n\nТихо.\nНочь.\nТемно.\n\n— Кто?\n— Я.")
        b = self.convert("txt", text)
        self.assertIn("случайно оказался", b.chapters[0].text)
        self.assertIn("Тихо.\nНочь.\nТемно.\n\n— Кто?\n— Я.", b.chapters[0].text)
        with ZipFile(self.out) as z:
            css = z.read("EPUB/style.css")
            self.assertNotIn(b"line-height:1.45", css)
            self.assertNotIn(b"margin:.65em", css)
        self.assertTrue(b.compact_paragraphs)
        self.assertFalse(Book("A", "", [], "EPUB").compact_paragraphs)

    def test_unwrapped_prose_does_not_create_a_book_with_subchapters(self):
        body = "Here is an ordinary paragraph of prose. " * 4
        inline = ("BOOK III. An example in the text, describing a series of other works.\n"
                  "Here the discussion of this subject continues for many lines in\n"
                  "a paragraph that is very long and should never become a heading.\n"
                  "Finally the discussion ends with a complete sentence.")
        book = self.convert("txt", "\n\n".join(("CHAPTER 1", body, inline, body,
                                                 "CHAPTER 2", body)))
        self.assertEqual([(n.title, n.level) for n in book.outline],
                         [("CHAPTER 1", 0), ("CHAPTER 2", 0)])

    def test_short_russian_titles_and_printed_notes(self):
        for title, ref, marker in (("Глава первая", "[1]", "1."),
                                   ("Глава 1", "¹", "¹"), ("Часть I", "[1]", "1)")):
            body = f"{title}\n\nТекст{ref}.\n\nПримечания\n\n{marker} Пояснение."
            book = self.convert("txt", body)
            ch = book.chapters[0]
            self.assertEqual(ch.text, body)
            self.assertEqual(ch.headings[0][:2], (0, len(title)))
            self.assertEqual(self.verify_routes(book, 1), ["Пояснение."])
            note, = ch.footnotes
            self.assertEqual(body[note.start:note.end], ref)
            with ZipFile(self.out) as archive:
                html = archive.read("EPUB/chapter-00001.xhtml").decode()
                self.assertIn(f"<h{ch.headings[0][2]}>", html)

    def test_notes_do_not_capture_numbers_in_prose_or_duplicate_definitions(self):
        b = self.convert("txt", "Глава первая осталась в прошлом. Год 2021. 2¹ и текст[1]."
                         "\n\nПримечания\n\n1. A.\n\n1) Б.")
        self.assertFalse(b.chapters[0].footnotes)
        self.assertEqual(len(b.chapters[0].headings), 1)
