"""Real ebook fixtures and hostile-input regressions.

SPDX-License-Identifier: GPL-3.0-or-later
"""

from pathlib import Path
import stat
import tempfile
import unittest
import warnings
import zipfile

from malferma_libro.books import BookError, load_book


FB2 = '''<?xml version="1.0" encoding="UTF-8"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">
 <description><title-info><book-title>Contra spem spero!</book-title>
 <author><first-name>Леся</first-name><last-name>Українка</last-name></author>
 </title-info></description>
 <body><section id="poem"><title><p>Надія</p></title>
 <p>Гетьте, думи, ви хмари осінні!</p>
 <section id="second"><title><p>Друга строфа</p></title><p>Так! я буду крізь сльози сміятись.</p></section>
 </section></body>
 <body name="notes"><section id="n1"><title><p>1</p></title><p>Примітка автора.</p></section></body>
</FictionBook>'''


def write_epub(path, *, chapter_href="chapter.xhtml", extra=(), overrides=None):
    """Create a small EPUB 3 with nested navigation and notes in reading order."""
    files = {
        "mimetype": "application/epub+zip",
        "META-INF/container.xml": '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>',
        "OPS/book.opf": f'''<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
        <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Між рядків</dc:title><dc:creator>Леся Українка</dc:creator></metadata>
        <manifest><item id="main" href="{chapter_href}" media-type="application/xhtml+xml"/>
        <item id="notes" href="notes.xhtml" media-type="application/xhtml+xml"/>
        <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/></manifest>
        <spine><itemref idref="main"/><itemref idref="notes"/></spine></package>''',
        "OPS/chapter.xhtml": '''<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head><title>Hidden</title><script>discardMe()</script></head><body><h1 id="start">Надія</h1><p>Гетьте, думи!</p><h2 id="next">Наступна строфа</h2><p>שלום مرحبًا 🙂</p></body></html>''',
        "OPS/notes.xhtml": '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body epub:type="endnotes"><h1>Примечания</h1><p id="n1">Точне пояснення.</p></body></html>',
        "OPS/nav.xhtml": '''<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body><nav epub:type="toc"><ol><li><a href="chapter.xhtml#start">Поезія</a><ol><li><a href="chapter.xhtml#next">Строфа</a></li></ol></li><li epub:type="endnotes"><a href="notes.xhtml#n1">Пояснення</a></li></ol></nav></body></html>''',
    }
    files.update(overrides or {})
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, value in files.items():
            archive.writestr(name, value)
        for name, value in extra:
            archive.writestr(name, value)
    return path


class BookLoadingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def write(self, name, data):
        path = self.root / name
        path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return path

    def test_utf8_book_keeps_multilingual_text(self):
        book = load_book(self.write("Поезія.txt", "\ufeff  Українська  мова\n\nשלום مرحبًا Ĝojo 🙂  "))
        self.assertEqual((book.title, book.format), ("Поезія", "TXT"))
        self.assertEqual(book.chapters[0].text, "Українська мова\n\nשלום مرحبًا Ĝojo 🙂")

    def test_windows_1251_is_supported(self):
        text = "Ще не вмерла України і слава, і воля"
        book = load_book(self.write("старе.txt", text.encode("cp1251")))
        self.assertEqual(book.chapters[0].text, text)

    def test_binary_and_empty_text_are_rejected(self):
        for data in (b"hello\x00world", b" \n\t "):
            with self.subTest(data=data), self.assertRaises(BookError):
                load_book(self.write("bad.txt", data))

    def test_missing_unsupported_and_directory_paths_are_rejected(self):
        for path in (self.root / "missing.txt", self.root, self.write("book.exe", b"MZ")):
            with self.subTest(path=path), self.assertRaises(BookError):
                load_book(path)

    def test_fb2_metadata_nested_sections_and_notes(self):
        book = load_book(self.write("poem.fb2", FB2))
        self.assertEqual((book.title, book.author, book.format), ("Contra spem spero!", "Леся Українка", "FB2"))
        self.assertEqual([chapter.kind for chapter in book.chapters], ["chapter", "chapter", "notes"])
        self.assertIn("Гетьте, думи", book.chapters[0].text)
        self.assertNotIn("Так!", book.chapters[0].text)
        self.assertIn("Так!", book.chapters[1].text)
        self.assertGreater(book.outline[1].level, book.outline[0].level)
        self.assertEqual(book.outline[-1].kind, "notes")
        self.assertIn("n1", book.chapters[-1].anchors)

    def test_fb2_title_already_in_body_is_styled_once(self):
        xml = """<FictionBook><body><section><title><p>Chapter</p></title>
        <p>Chapter</p><p>Paragraph.</p></section></body></FictionBook>"""
        chapter = load_book(self.write("heading.fb2", xml)).chapters[0]
        self.assertEqual(chapter.display_title, "")
        self.assertEqual(chapter.text.count("Chapter"), 1)
        self.assertEqual(chapter.headings, [(0, 7, 1)])

    def test_literary_blocks_in_fb2_keep_canonical_text_and_anchors(self):
        xml = """<FictionBook><description><title-info><book-title>Fixture</book-title>
        </title-info></description><body><section><title><p>Chapter</p></title>
        <epigraph><p>Épigraphe.</p></epigraph><p>Prose <a href="#later">link</a>.</p>
        <poem><stanza><v>Строка один</v><v>Строка два</v></stanza>
        <stanza><v>Строка три</v></stanza></poem>
        <cite><p>Quotation.</p></cite><p id="later">Continue.</p>
        </section></body></FictionBook>"""
        chapter = load_book(self.write("literary.fb2", xml)).chapters[0]
        self.assertEqual(chapter.text,
                         "Épigraphe.\n\nProse link.\n\nСтрока один\n\nСтрока два\n\nСтрока три"
                         "\n\nQuotation.\n\nContinue.")
        self.assertEqual([(kind, chapter.text[start:end]) for start, end, kind in chapter.literary_blocks],
                         [("epigraph", "Épigraphe."), ("stanza", "Строка один\n\nСтрока два"),
                          ("stanza", "Строка три"), ("quote", "Quotation.")])
        self.assertEqual(chapter.anchors["later"], chapter.text.index("Continue."))
        self.assertEqual(chapter.links[0].offset, chapter.anchors["later"])

    def test_literary_blocks_in_epub_use_explicit_semantics_not_css_classes(self):
        xhtml = """<html xmlns:epub="http://www.idpf.org/2007/ops"><body>
        <blockquote epub:type="epigraph"><p>Épigraphe.</p></blockquote>
        <blockquote><p>Quotation.</p></blockquote>
        <div epub:type="z3998:poem">First<br/>Second</div>
        <p class="verse" id="later">Ordinary paragraph.</p>
        </body></html>"""
        chapter = load_book(write_epub(self.root / "literary.epub", overrides={
            "OPS/chapter.xhtml": xhtml,
        })).chapters[0]
        self.assertEqual([(kind, chapter.text[start:end]) for start, end, kind in chapter.literary_blocks],
                         [("epigraph", "Épigraphe."), ("quote", "Quotation."), ("verse", "First\nSecond")])
        self.assertEqual(chapter.anchors["later"], chapter.text.index("Ordinary paragraph."))

    def test_compressed_fb2_loads_without_extracting_files(self):
        path = self.root / "poem.fb2.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("books/poem.fb2", FB2)
        self.assertEqual(load_book(path).author, "Леся Українка")
        self.assertEqual(sorted(item.name for item in self.root.iterdir()), ["poem.fb2.zip"])

    def test_compressed_fb2_requires_exactly_one_book(self):
        path = self.root / "bad.fb2.zip"
        for names in (("readme.txt",), ("first.fb2", "second.fb2")):
            with zipfile.ZipFile(path, "w") as archive:
                for name in names:
                    archive.writestr(name, FB2)
            with self.subTest(names=names), self.assertRaises(BookError):
                load_book(path)

    def test_fb2_rejects_wrong_root_and_entity_expansion(self):
        for xml in ('<document><p>Text</p></document>', '<!DOCTYPE FictionBook [<!ENTITY x "expanded">]><FictionBook><body><p>&x;</p></body></FictionBook>'):
            with self.subTest(xml=xml), self.assertRaises(BookError):
                load_book(self.write("unsafe.fb2", xml))

    def test_epub_figure_keeps_caption_text_and_offsets(self):
        from test_illustrations import png

        markup = ('<html><body><p id="before">До 🙂</p>'
                  '<figure><img alt="Alt is not a caption" src="plate.png"/>'
                  '<figcaption id="caption"><p>Таблица I: <em>Собор</em></p>'
                  '<p>Описание.</p></figcaption></figure>'
                  '<p id="after">Обычный абзац.</p>'
                  '<figure><img src="plate.png"/><p>Not a caption.</p></figure></body></html>')
        book = load_book(write_epub(self.root / "captions.epub",
                                    extra=(("OPS/plate.png", png()),),
                                    overrides={"OPS/chapter.xhtml": markup}))
        chapter = book.chapters[0]
        self.assertEqual(chapter.text, "До 🙂\n\nТаблица I: Собор\n\nОписание.\n\nОбычный абзац.\n\nNot a caption.")
        start, end = getattr(chapter.images[0], "caption", None) or (0, 0)
        self.assertEqual(chapter.text[start:end], "Таблица I: Собор\n\nОписание.")
        self.assertEqual(chapter.anchors["caption"], start)
        self.assertEqual(chapter.anchors["after"], chapter.text.index("Обычный"))
        self.assertIsNone(chapter.images[1].caption)

    def test_epub_nested_figures_and_missing_image_do_not_steal_captions(self):
        from test_illustrations import png

        markup = ('<html><body><figure><figure><img src="plate.png"/>'
                  '<figcaption>Inner</figcaption></figure><figcaption>Outer</figcaption>'
                  '</figure><figure><figcaption>Before the image</figcaption><img src="plate.png"/>'
                  '</figure><figure><img src="missing.png"/><figcaption>Still text</figcaption>'
                  '</figure></body></html>')
        chapter = load_book(write_epub(self.root / "nested.epub",
                                       extra=(("OPS/plate.png", png()),),
                                       overrides={"OPS/chapter.xhtml": markup})).chapters[0]
        self.assertEqual(chapter.text, "Inner\n\nOuter\n\nBefore the image\n\nStill text")
        self.assertEqual([chapter.text[a:b] for a, b in
                          (image.caption for image in chapter.images)], ["Inner", "Before the image"])

    def test_epub_gutenberg_footnote_targets_and_returns(self):
        markup = """<body><p>Text<a id="fnref-1" href="#fn-1"><sup>[1]</sup></a>
          and <a href="chapter.xhtml#fn-1">[1]</a> again.
          <a id="fnref-2" href="#fn-2">[2]</a></p>
          <p class="footnote" id="fn-1"><a href="#fnref-1">[1]</a> First.</p>
          <div class="extra footnote"><a class="label pginternal" id="fn-2"
             href="chapter.xhtml#fnref-2">[2]</a> Second <em>note</em>.<p>More.</p></div>
          <p>Outside. <a class="pginternal" href="#fn-3">[3]</a></p>
          <p id="fn-3">Ordinary target.</p></body>"""
        chapter = load_book(write_epub(self.root / "classic.epub",
                            overrides={"OPS/chapter.xhtml": markup})).chapters[0]
        self.assertEqual([(chapter.text[n.start:n.end], n.text) for n in chapter.footnotes],
                         [("[1]", "First."), ("[1]", "First."), ("[2]", "Second note.\n\nMore.")])
        self.assertEqual([link.offset for link in chapter.links],
                         [chapter.anchors[name] for name in ("fnref-1", "fnref-2", "fn-3")])

    def test_epub_links_and_notes_are_distinct(self):
        path = write_epub(self.root / "links.epub", overrides={
            "OPS/chapter.xhtml": '<body><p><a href="#next">jump</a> <a role="doc-noteref" href="notes.xhtml#n1">1</a>'
                                 ' <a href="https://example.org">site</a></p><p id="next">target</p></body>',
            "OPS/notes.xhtml": '<body><p id="n1">Note. <a href="chapter.xhtml#next">return</a></p></body>',
        })
        first, second = load_book(path).chapters
        jump, site = first.links
        self.assertEqual(first.text[jump.start:jump.end], "jump")
        self.assertEqual(first.text[jump.offset:], "target")
        self.assertEqual(site.url, "https://example.org")
        self.assertEqual(len(first.footnotes), 1)
        self.assertEqual((second.links[0].chapter, second.links[0].offset), (0, jump.offset))

    def test_epub_note_ref_to_numbered_section(self):
        path = write_epub(self.root / "sections.epub", overrides={
            "OPS/nav.xhtml": '<nav xmlns:epub="http://www.idpf.org/2007/ops" epub:type="toc"><ol><li><a href="chapter.xhtml">Text</a></li></ol></nav>',
            "OPS/chapter.xhtml": (
                '<p>Read<a id="ref_N1" class="extra note-ref" href="notes.xhtml#N1"><sup>[1]</sup></a>'
                ' <a href="notes.xhtml#N1">jump</a> <a class="note-ref" href="notes.xhtml#N2">[2]</a>'
                ' <a class="note-ref" href="notes.xhtml#N3">[3]</a>'
                ' <a class="note-ref" href="notes.xhtml#N4">[4]</a>'
                ' <a class="note-ref" href="notes.xhtml#N5">[5]</a>'
                ' <a class="note-ref" href="notes.xhtml#N2">[9]</a></p>'),
            "OPS/notes.xhtml": (
                '<section><h2 id="N1">1</h2><p>First.</p><p>More.</p></section>'
                '<p class="note-back"><a href="chapter.xhtml#ref_N1">Return</a></p>'
                '<section><h2 id="N2">2</h2><p>Second.</p></section>'
                '<section><h2 id="N3">Chapter</h2><p>Ordinary prose.</p></section>'
                '<section><h2 id="N4">4</h2></section>'
                '<section><h2 id="N5">5</h2><p>A</p><h2>6</h2><p>B</p></section>'),
        })
        first, notes = load_book(path).chapters
        self.assertEqual([(first.text[n.start:n.end], n.text.split()) for n in first.footnotes],
                         [("[1]", ["First.", "More."]), ("[2]", ["Second."])])
        self.assertEqual([first.text[x.start:x.end] for x in first.links], ["jump", "[3]", "[4]", "[5]", "[9]"])
        self.assertEqual((notes.links[0].chapter, notes.links[0].offset), (0, first.text.index("[1]")))
        self.assertFalse(notes.footnotes)

    def test_fb2_links_only_resolve_known_destinations(self):
        book = load_book(self.write("links.fb2", """<FictionBook xmlns:l="http://www.w3.org/1999/xlink">
            <body><section><p>A <a l:href="#n">jump</a> <a l:href="https://example.org">site</a>
            <a l:href="file:///tmp/test">local</a> <a l:href="#missing">unknown</a></p></section>
            <section id="n"><p>N.</p></section></body></FictionBook>"""))
        first = book.chapters[0]
        jump, site = first.links
        self.assertEqual(first.text[jump.start:jump.end], "jump")
        self.assertEqual((jump.chapter, jump.offset), (1, 0))
        self.assertEqual(site.url, "https://example.org")

    def test_html_link_ranges_after_whitespace_cleanup(self):
        page = load_book(self.write("a.html", '<p>  A   <a href="#n">jump</a> '
                                    '<a href="javascript:void(0)">ignore</a></p><p id="n">N.</p>')).chapters[0]
        jump, = page.links
        self.assertEqual(page.text[jump.start:jump.end], "jump")
        self.assertEqual(page.text[jump.offset:], "N.")

    def test_epub_reads_spine_and_resolves_navigation_anchors(self):
        book = load_book(write_epub(self.root / "poem.epub"))
        self.assertEqual((book.title, book.author, book.format), ("Між рядків", "Леся Українка", "EPUB"))
        self.assertEqual(len(book.chapters), 2)
        self.assertEqual([entry.title for entry in book.outline], ["Поезія", "Строфа", "Пояснення"])
        entry = book.outline[1]
        self.assertEqual((entry.chapter, entry.level), (0, 1))
        self.assertTrue(book.chapters[0].text[entry.offset:].startswith("Наступна строфа"))
        self.assertEqual(book.chapters[-1].kind, "notes")
        self.assertNotIn("discardMe", book.chapters[0].text)
        self.assertIn("שלום مرحبًا 🙂", book.chapters[0].text)

    def test_epub3_navigation_does_not_read_unused_broken_ncx(self):
        # Old export tools may leave a stale compatibility NCX beside the
        # authoritative EPUB 3 TOC. It must not stop a readable book opening.
        for legacy in (b"<ncx>", None):
            with self.subTest(legacy=legacy):
                path = write_epub(self.root / "legacy.epub")
                with zipfile.ZipFile(path) as archive:
                    package = archive.read("OPS/book.opf").decode("utf-8")
                package = package.replace("</manifest>", '<item id="ncx" href="legacy.ncx" media-type="application/x-dtbncx+xml"/></manifest>')
                package = package.replace("<spine>", '<spine toc="ncx">')
                extra = (("OPS/legacy.ncx", legacy),) if legacy is not None else ()
                book = load_book(write_epub(path, overrides={"OPS/book.opf": package}, extra=extra))
                self.assertEqual([entry.title for entry in book.outline], ["Поезія", "Строфа", "Пояснення"])

    def test_epub_ncx_remains_a_fallback_without_epub3_navigation(self):
        path = write_epub(self.root / "epub2.epub")
        with zipfile.ZipFile(path) as archive:
            package = archive.read("OPS/book.opf").decode("utf-8")
        package = package.replace('properties="nav"', '')
        package = package.replace("</manifest>", '<item id="ncx" href="legacy.ncx" media-type="application/x-dtbncx+xml"/></manifest>')
        package = package.replace("<spine>", '<spine toc="ncx">')
        ncx = '<ncx><navMap><navPoint><navLabel><text>Legacy chapter</text></navLabel><content src="chapter.xhtml#next"/></navPoint></navMap></ncx>'
        book = load_book(write_epub(path, overrides={"OPS/book.opf": package}, extra=(("OPS/legacy.ncx", ncx),)))
        self.assertEqual(book.outline[0].title, "Legacy chapter")
        self.assertTrue(book.chapters[0].text[book.outline[0].offset:].startswith("Наступна строфа"))

    def test_epub_text_limits_nesting_before_scanning_bad_closing_tags(self):
        chapter = "<html><body>" + "<div>" * 129 + "Readable text" + "</missing>" * 129 + "</div>" * 129 + "</body></html>"
        path = write_epub(self.root / "deep.epub", overrides={"OPS/chapter.xhtml": chapter})
        with self.assertRaises(BookError):
            load_book(path)

    def test_epub_rejects_archive_traversal_and_absolute_paths(self):
        for name in ("../escape.txt", "/absolute.txt", "C:/escape.txt", "dir\\..\\escape.txt", "dir/../escape.txt"):
            with self.subTest(name=name), self.assertRaises(BookError):
                load_book(write_epub(self.root / "unsafe.epub", extra=((name, "payload"),)))
        self.assertFalse((self.root.parent / "escape.txt").exists())

    def test_epub_rejects_duplicate_member_names(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            path = write_epub(self.root / "duplicate.epub", extra=(("OPS/chapter.xhtml", "different"),))
        with self.assertRaises(BookError):
            load_book(path)

    def test_epub_rejects_symlink_members(self):
        info = zipfile.ZipInfo("link")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        with self.assertRaises(BookError):
            load_book(write_epub(self.root / "link.epub", extra=((info, "/etc/passwd"),)))

    def test_epub_internal_references_cannot_leave_archive(self):
        for href in ("../../outside.xhtml", "https://example.org/book.xhtml", "%2e%2e/%2e%2e/outside.xhtml", "%2fetc/passwd"):
            with self.subTest(href=href), self.assertRaises(BookError):
                load_book(write_epub(self.root / "external.epub", chapter_href=href))

    def test_malformed_epub_is_a_user_facing_book_error(self):
        with self.assertRaises(BookError):
            load_book(self.write("broken.epub", b"not zip"))


if __name__ == "__main__":
    unittest.main()
