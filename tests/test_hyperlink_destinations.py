"""Regression cases for authored ebook hyperlinks."""

import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from malferma_libro.books import load_book
from test_books import write_epub


class HyperlinkDestinationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_epub_links_can_jump_both_directions_across_spine_entries(self):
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
        book = load_book(path)
        first, second = book.chapters[:2]
        forward, = first.links
        back, = second.links
        self.assertEqual((forward.chapter, forward.offset), (1, second.text.index("Selected passage")))
        self.assertEqual((back.chapter, back.offset), (0, first.text.index("Opening paragraph")))

    def test_fb2_and_fb2_zip_resolve_explicit_image_ids(self):
        from base64 import b64encode
        from test_book_images import png

        encoded = b64encode(png()).decode("ascii")

        data = (f'<FictionBook xmlns:l="http://www.w3.org/1999/xlink">'
                '<body><section><title><p>Opening</p></title>'
                '<p><a l:href="#plate">See plate</a></p></section>'
                '<section><title><p>Plates</p></title><p>Before the picture</p>'
                '<image l:href="#image-data" id="plate"/><p>After the picture</p>'
                '</section></body>'
                f'<binary id="image-data" content-type="image/png">{encoded}</binary>'
                '</FictionBook>')
        path = self.root / "plates.fb2"
        zipped = self.root / "plates.fb2.zip"
        path.write_text(data, encoding="utf-8")
        with ZipFile(zipped, "w") as archive:
            archive.write(path, path.name)
        for source in (path, zipped):
            with self.subTest(format=source.name):
                book = load_book(source)
                first, second = book.chapters
                self.assertEqual(len(first.links), 1)
                self.assertEqual(second.anchors["plate"], second.images[0].offset)
                self.assertEqual((first.links[0].chapter, first.links[0].offset),
                                 (1, second.images[0].offset))

    def test_markdown_repeated_headings_have_distinct_numbered_targets(self):
        path = self.root / "repeat.md"
        path.write_text(
            "[First](#heading) [Second](#heading-1) [Third](#heading-2)\n\n"
            "# Heading\n\nOne\n\n# Heading\n\nTwo\n\n# Heading\n\nThree\n",
            encoding="utf-8",
        )
        book = load_book(path)
        chapter, = book.chapters
        self.assertEqual(len(chapter.links), 3)
        self.assertEqual([link.offset for link in chapter.links],
                         [entry.offset for entry in book.outline])

    def test_markdown_legacy_family_does_not_override_another_heading(self):
        path = self.root / "mixed.md"
        path.write_text(
            "[Real heading](#heading-2) [Legacy last](#heading-4) "
            "[First](#other) [Second](#other-1) [Third](#other-2)\n\n"
            "# Heading\n\n# Heading-2\n\n# Heading\n\n# Heading\n\n"
            "# Other\n\n# Other\n\n# Other\n",
            encoding="utf-8",
        )
        book = load_book(path)
        chapter, = book.chapters
        self.assertEqual(len(chapter.links), 5)
        self.assertEqual([link.offset for link in chapter.links],
                         [book.outline[i].offset for i in (1, 3, 4, 5, 6)])

    def test_html_self_file_links_and_top_do_not_open_other_documents(self):
        for suffix in (".html", ".htm", ".xhtml"):
            with self.subTest(format=suffix):
                path = self.root / ("my chapter" + suffix)
                path.write_text(
                    '<html><body><p>Beginning</p>'
                    f'<p><a href="./my%20chapter{suffix}#next">Here</a> '
                    '<a href="#">Top</a> <a href="elsewhere.html#next">Elsewhere</a></p>'
                    '<h1 id="next">Target heading</h1></body></html>',
                    encoding="utf-8",
                )
                chapter, = load_book(path).chapters
                self.assertEqual([chapter.text[link.start:link.end] for link in chapter.links],
                                 ["Here", "Top"])
                self.assertEqual([link.offset for link in chapter.links],
                                 [chapter.anchors["next"], 0])

    def test_html_self_file_links_survive_managed_reopen(self):
        from malferma_libro.storage import Library

        path = self.root / "original name.html"
        path.write_text(
            '<p><a href="original%20name.html#there">Link</a></p><p id="there">Target</p>',
            encoding="utf-8",
        )
        library = Library(self.root / "library")
        record, book = library.import_book_with_content(path)
        self.assertEqual(len(book.chapters[0].links), 1)
        self.assertNotEqual(path.name, Path(record["path"]).name)
        reopened = Library(library.root).find(record["id"])
        self.assertEqual(reopened.get("source_name"), path.name)
        chapter, = load_book(reopened["path"], source_name=reopened["source_name"]).chapters
        self.assertEqual(chapter.links[0].offset, chapter.anchors["there"])
        from malferma_libro.library_backup import export_library, restore_library
        package = self.root / "library.zip"
        export_library(library, package)
        restored_library = Library(self.root / "restored")
        self.assertEqual(restore_library(restored_library, package), 1)
        restored = restored_library.find(record["id"])
        self.assertEqual(restored["source_name"], path.name)
        chapter, = load_book(restored["path"], source_name=restored["source_name"]).chapters
        self.assertEqual(chapter.links[0].offset, chapter.anchors["there"])

    def test_html_reimport_restores_missing_name_without_touching_progress(self):
        from malferma_libro.storage import Library

        path = self.root / "known.html"
        path.write_text('<p><a href="known.html#there">Link</a></p><p id="there">Target</p>',
                        encoding="utf-8")
        library = Library(self.root / "library")
        record, _book = library.import_book_with_content(path)
        key = record["id"]
        record.pop("source_name")
        library.update_reading_progress(key, 0, 3, 10)
        library.add_bookmark(key, 0, 3, "Preserved")
        reopened = Library(library.root)
        self.assertNotIn("source_name", reopened.find(key))
        recovered, book = reopened.import_book_with_content(path)
        self.assertEqual((recovered["id"], recovered["offset"]), (key, 3))
        self.assertEqual(recovered["bookmarks"][0]["label"], "Preserved")
        self.assertEqual(recovered["source_name"], path.name)
        copy = self.root / "renamed.html"
        copy.write_bytes(path.read_bytes())
        again, book = reopened.import_book_with_content(copy)
        self.assertEqual(again["source_name"], path.name)
        self.assertEqual(len(book.chapters[0].links), 1)

    def test_plain_text_does_not_invent_link_targets(self):
        path = self.root / "plain.txt"
        path.write_text("https://example.org\n\n#not-a-markup-anchor", encoding="utf-8")
        chapter, = load_book(path).chapters
        self.assertEqual(chapter.links, [])
