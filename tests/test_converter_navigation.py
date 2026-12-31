"""Interoperable EPUB navigation, page references and reading order."""
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from malferma_libro.books import Book, BookLink, Chapter, NavigationEntry
from malferma_libro.epub_converter import ConversionOptions, convert_epub, write_epub
from test_formats import write_pdf, png

EPUB = "{http://www.idpf.org/2007/ops}"


class NavigationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.output = self.root / "book.epub"

    def read(self, name):
        with ZipFile(self.output) as archive:
            return ET.fromstring(archive.read("EPUB/" + name))

    def nav(self, kind):
        return next(n for n in self.read("nav.xhtml").iter() if n.get(EPUB + "type") == kind)

    def verify_tocs(self):
        package = self.read("package.opf")
        spine_ids = {ref.get("idref") for ref in package.findall("{*}spine/{*}itemref")}
        spine = {item.get("href") for item in package.findall("{*}manifest/{*}item")
                 if item.get("id") in spine_ids}
        for link in self.nav("landmarks").iterfind(".//{*}a"):
            self.assertIn(link.get("href").split("#")[0] or "nav.xhtml", spine)
        ncx = self.read("toc.ncx")
        self.assertEqual(package.find(".//{*}identifier").text,
                         ncx.find(".//{*}meta[@name='dtb:uid']").get("content"))
        manifest_id = package.find(".//{*}item[@href='toc.ncx']").get("id")
        self.assertEqual(package.find("{*}spine").get("toc"), manifest_id)
        modern = [(a.text, a.get("href")) for a in self.nav("toc").iterfind(".//{*}a")]
        legacy = [(n.find("{*}navLabel/{*}text").text, n.find("{*}content").get("src"))
                  for n in ncx.iterfind(".//{*}navPoint")]
        self.assertTrue(modern)
        self.assertEqual(modern, legacy)
        for label, href in modern:
            name, anchor = href.split("#")
            self.assertIn(anchor, [node.get("id") for node in self.read(name).iter()], label)
        return ncx

    def test_long_txt_splits_at_paragraphs_without_extra_headings(self):
        source = self.root / "novel.txt"
        body = "\n\n".join(f"{n} " + ("<&> Дальний свет. " * 60).strip() for n in range(165))
        titles = ["CHAPTER 1. First", "CHAPTER 2. Second"]
        text = "\n\n".join([titles[0], body, titles[1], body])
        source.write_text(text)
        converted = convert_epub(source, self.output)
        self.assertEqual("\n\n".join(ch.text for ch in converted.chapters), text)
        self.assertGreater(len(converted.chapters), 2)
        self.verify_tocs()
        toc = self.nav("toc").findall(".//{*}a")
        self.assertEqual([link.text for link in toc], titles)
        for link in toc:
            target = self.read(link.get("href").split("#")[0])
            self.assertEqual("".join(target.find(".//{*}h1").itertext()), link.text)
        with ZipFile(self.output) as epub:
            for entry in epub.infolist():
                if "chapter-" in entry.filename:
                    self.assertLess(entry.file_size, 260 * 1024)

    def test_link_to_non_linear_contents_survives_reopen(self):
        link = BookLink(0, 8, show_contents=True)
        book = Book("Title", "", [Chapter("A", "Contents", links=[link])], "TXT")
        opened = write_epub(book, self.output)
        self.assertEqual(opened.chapters[0].links, [link])
        self.assertEqual(len(opened.chapters), 1)

    def test_explicit_outline_matches_ncx_and_rtl_spine(self):
        book = Book("أ & ب", "", [Chapter("A", "First\n\nSecond")], "TXT",
                    outline=[NavigationEntry("First & <1>", 0), NavigationEntry("ب", 0, 7, 1)],
                    language="ar-EG")
        write_epub(book, self.output)
        ncx = self.verify_tocs()
        self.assertIsNotNone(ncx.find(".//{*}navPoint/{*}navPoint"))
        self.assertEqual(self.read("package.opf").find("{*}spine").get("page-progression-direction"), "rtl")
        self.assertEqual(self.read("chapter-00001.xhtml").get("dir"), "rtl")

    def test_markup_preserves_hierarchy_and_escaped_labels(self):
        path = self.root / "story.html"
        path.write_text("<h1>A &amp; B</h1><p>Text</p><h2>Section</h2><p>End</p>")
        convert_epub(path, self.output, ConversionOptions(language="ru"))
        self.assertIsNotNone(self.verify_tocs().find(".//{*}navPoint/{*}navPoint"))
        self.assertEqual(self.nav("toc").find("{*}h1").text, "Оглавление")
        self.assertIsNone(self.read("package.opf").find("{*}spine").get("page-progression-direction"))

    def test_reflow_keeps_exact_pdf_page_targets(self):
        source = write_pdf(self.root / "source.pdf")
        book = convert_epub(source, self.output)
        self.assertIn("First page", book.chapters[0].text)
        links = self.nav("page-list").findall(".//{*}a")
        self.assertEqual([link.text for link in links], ["1", "2"])
        for link, text in zip(links, ("First page", "Second page")):
            name, anchor = link.get("href").split("#")
            page = self.read(name)
            mark = page.find(f".//*[@id='{anchor}']")
            self.assertEqual(mark.get(EPUB + "type"), "pagebreak")
            self.assertIn(text, mark.tail or "")
        self.verify_tocs()

    def test_image_selection_retains_original_numbers(self):
        path = self.root / "comic.cbz"
        with ZipFile(path, "w") as archive:
            for n in (1, 2, 3):
                archive.writestr(f"{n}.png", png(90, 120+n))
        convert_epub(path, self.output, ConversionOptions(document_mode="images", first_page=2))
        pages = self.nav("page-list").findall(".//{*}a")
        self.assertEqual([p.text for p in pages], ["2", "3"])
        for link in pages:
            name, anchor = link.get("href").split("#")
            self.assertIsNotNone(self.read(name).find(f".//*[@id='{anchor}']"))
        self.verify_tocs()

    def assert_tree(self, expected):
        ncx = self.verify_tocs()

        def walk(parent, depth, modern):
            for item in parent.findall("{*}ol/{*}li" if modern else "{*}navPoint"):
                title = item.find("{*}a" if modern else "{*}navLabel/{*}text").text
                yield title, depth
                yield from walk(item, depth + 1, modern)

        self.assertEqual(list(walk(self.nav("toc"), 0, True)), expected)
        self.assertEqual(list(walk(ncx.find("{*}navMap"), 0, False)), expected)
        depth = ncx.find(".//{*}meta[@name='dtb:depth']").get("content")
        self.assertEqual(int(depth), max(d for _, d in expected) + 1)

    def test_russian_hierarchy_and_decimal_parents(self):
        from malferma_libro.books import load_book

        path = self.root / "hierarchy.txt"
        titles = ["Пролог", "Первая часть", "Глава I", "1.1 Истоки", "1.1.1 Карта",
                  "§ 2 Пути сообщения", "Глава двадцать первая", "21.1 Возвращение",
                  "Вторая часть", "Первая глава", "1.1 Встреча", "Эпилог"]
        depths = [0, 0, 1, 2, 3, 2, 1, 2, 0, 1, 2, 0]
        body = "Перед путниками открылась широкая долина. " * 4
        blocks = []
        for title in titles:
            blocks.append(title)
            if not title.endswith("часть"):
                blocks.append(body.strip())
        path.write_text("\n\n".join(blocks))
        result = convert_epub(path, self.output)
        self.assertEqual("\n\n".join(c.text for c in result.chapters), load_book(path).chapters[0].text)
        self.assert_tree(list(zip(titles, depths)))
        for link, depth in zip(self.nav("toc").findall(".//{*}a"), depths):
            chapter = self.read(link.get("href").split("#")[0])
            heading = chapter.find(".//{*}h" + str(depth + 1))
            self.assertEqual("".join(heading.itertext()), link.text)

    def test_caps_need_repeated_evidence_and_contents_are_not_chapters(self):
        path = self.root / "printed.txt"
        body = ("Это основной текст главы с несколькими предложениями. " * 3).strip()
        titles = ["Глава 1", "ПЕРВАЯ ВСТРЕЧА", "В ПУТИ", "Глава 2"]
        path.write_text("\n\n".join([titles[0], body, "Глава III ........ 17", body,
                                     titles[1], body, titles[2], body, titles[3], body]))
        convert_epub(path, self.output)
        self.assert_tree(list(zip(titles, [0, 1, 1, 0])))

    def test_isolated_notice_and_wrong_decimal_parent_remain_body_text(self):
        path = self.root / "notice.txt"
        body = "The road along the river led through a quiet town. " * 3
        path.write_text("\n\n".join(["Chapter IV", "IMPORTANT NOTICE", body,
                                     "4.1 The crossing", body, "Chapter V", body,
                                     "4.2 Wrong chapter", body, "Chapter IIII", body]))
        convert_epub(path, self.output)
        self.assert_tree([("Chapter IV", 0), ("4.1 The crossing", 1), ("Chapter V", 0)])

    def test_pdf_named_sections_and_numbered_subheadings(self):
        from test_converter_quality import line, make_pdf

        path = self.root / "structure.pdf"
        labels = ["Prologue", "Part I", "Chapter II", "2.1 Journey", "Epilogue"]
        make_pdf(path, [line(32, 710, title, 18, True) + line(32, 620, "Body of page " + str(i))
                        for i, title in enumerate(labels)])
        convert_epub(path, self.output)
        self.assert_tree(list(zip(labels, [0, 0, 1, 2, 0])))

    def test_ocr_titles_survive_line_joining(self):
        from unittest.mock import patch
        from test_converter_quality import make_pdf

        path = self.root / "scans.pdf"
        make_pdf(path, ["", "", ""])
        labels = ["Часть первая", "Глава двадцать четвёртая", "Эпилог"]
        pages = [title + "\nИ здесь начинается текст страницы." for title in labels]
        with patch("malferma_libro.epub_converter._ocr", side_effect=pages):
            book = convert_epub(path, self.output, ConversionOptions(ocr_language="rus"))
        self.assert_tree(list(zip(labels, [0, 1, 0])))
        self.assertEqual(sum(c.text.count("И здесь") for c in book.chapters), 3)

    def test_author_outline_has_priority_over_inferred_pdf_sections(self):
        from malferma_libro.converter_reflow import combine_pages

        pages = [Chapter("Page", "Part I\n\nChapter I\n\nText."),
                 Chapter("Page", "Epilogue\n\nFinal words.")]
        outline = [NavigationEntry("Publisher title", 0), NavigationEntry("End", 1)]
        _, entries = combine_pages(pages, outline, None)
        self.assertEqual([e.title for e in entries], ["Publisher title", "End"])

    def test_prologue_does_not_become_a_parent_of_all_chapters(self):
        path = self.root / "novel.txt"
        titles = ["Пролог", "Глава первая", "Глава вторая", "Эпилог"]
        body = ("Здесь начинается рассказ о долгом путешествии. " * 4).strip()
        path.write_text("\n\n".join(part for title in titles for part in (title, body)))
        convert_epub(path, self.output)
        self.assert_tree([(title, 0) for title in titles])

    def test_txt_preserves_parts_and_subchapters_across_flow_splits(self):
        from unittest.mock import patch

        source = self.root / "parts.txt"
        body = "Длинный абзац с описанием событий. " * 7
        expected = [("Часть I", 0), ("Глава 1", 1), ("Подглава 1.1", 2),
                    ("Подглава 1.2", 2), ("Глава 2", 1), ("Часть II", 0),
                    ("Глава 1", 1)]
        text = "\n\n".join(["Часть I", "Глава 1", "Подглава 1.1", body, body,
                            "Подглава 1.2", body, "Глава 2", body, "Часть II", "Глава 1", body]).strip()
        source.write_text(text)
        from malferma_libro.books import load_book
        original = load_book(source).chapters[0].text
        with patch("malferma_libro.epub_converter.TXT_FLOW_BYTES", 640):
            book = convert_epub(source, self.output)
        self.assertEqual("\n\n".join(ch.text for ch in book.chapters), original)
        self.assertGreater(len(book.chapters), len(expected))
        self.assert_tree(expected)
        for link, (_, level) in zip(self.nav("toc").findall(".//{*}a"), expected):
            chapter = self.read(link.get("href").split("#")[0])
            self.assertIsNotNone(chapter.find(".//{*}h" + str(level + 1)))

    def test_html_skipped_levels_do_not_create_false_children(self):
        path = self.root / "skipped.html"
        path.write_text("<h1>A</h1><h3>B</h3><h3>C</h3><h2>D</h2><h4>E</h4><h1>F</h1>")
        convert_epub(path, self.output)
        self.assert_tree(list(zip("ABCDEF", [0, 1, 1, 1, 2, 0])))

    def test_publisher_labels_keep_target_heading_levels(self):
        path = self.root / "contents.html"
        path.write_text('<table summary="Contents"><tr><td><a href="#a">Main</a></td></tr>'
                        '<tr><td><a href="#b">Sub</a></td></tr></table>'
                        '<h1 id="a">A</h1><p>Text</p><h3 id="b">B</h3><p>End</p>')
        convert_epub(path, self.output)
        self.assert_tree([("Main", 0), ("Sub", 1)])

    def test_pdf_infer_parts_without_bookmarks(self):
        from test_converter_quality import line, make_pdf

        path = self.root / "parts.pdf"
        labels = ["Part I", "Chapter 1", "Section 1", "Section 2", "Chapter 2"]
        make_pdf(path, [line(32, 710, title, 18, True) + line(32, 620, "Body of page " + str(i))
                        for i, title in enumerate(labels)])
        convert_epub(path, self.output)
        self.assert_tree(list(zip(labels, [0, 1, 2, 2, 1])))

    def test_outline_beginning_inside_a_part(self):
        labels = ["A", "B", "C", "D", "E"]
        book = Book("Title", "", [Chapter(s, s + " text") for s in labels], "TXT",
                    outline=[NavigationEntry(s, i, level=d)
                             for i, (s, d) in enumerate(zip(labels, [3, 3, 1, 4, 4]))])
        write_epub(book, self.output)
        self.assert_tree(list(zip(labels, [0, 0, 0, 1, 1])))

    def test_txt_decimal_subheadings_require_their_parent(self):
        path = self.root / "sections.txt"
        titles = ["Глава 1. Начало", "1.1 Истоки", "1.1.1 Подробности", "1.2 Дорога", "Глава 2"]
        body = "Длинный фрагмент основного текста книги. " * 5
        text = "\n\n".join(part for label in titles for part in (label, body.strip()))
        path.write_text(text + "\n\n8.5 Ложная ссылка\n\n" + body.strip())
        book = convert_epub(path, self.output)
        self.assertIn("8.5 Ложная ссылка", book.chapters[-1].text)
        self.assert_tree(list(zip(titles, [0, 1, 2, 1, 0])))

    def test_markdown_levels_reset_after_skipped_headings(self):
        path = self.root / "work.md"
        path.write_text("# A\n\n### B\n\n### C\n\n# D\n\nText.")
        convert_epub(path, self.output)
        self.assert_tree(list(zip("ABCD", [0, 1, 1, 0])))

    def test_plain_numbered_examples_are_not_a_table_of_contents(self):
        path = self.root / "list.txt"
        text = ("1.1 Один пример\n\n" + "Пример текста. " * 10 +
                "\n\n1.2 Другой пример\n\n" + "Пример текста. " * 10)
        path.write_text(text)
        book = convert_epub(path, self.output)
        self.assertEqual(len(book.chapters), 1)
