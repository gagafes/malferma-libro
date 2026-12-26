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
