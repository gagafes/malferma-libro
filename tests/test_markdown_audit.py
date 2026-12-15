"""Markdown reader regressions with stable stored character positions."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from malferma_libro.books import load_book
from malferma_libro.storage import Library


class MarkdownAuditTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_only_standalone_unescaped_contents_markers_are_clickable(self):
        source = self.root / "contents.md"
        source.write_text("# Main\n\n> [TOC]\n\n[TOC]\n\n\\[TOC\\]\n\n"
                          "```\n[TOC]\n```\n\n## Next\n\n[toc]\n", encoding="utf-8")
        chapter = load_book(source).chapters[0]
        self.assertEqual(chapter.text.count("[TOC]"), 4)
        offsets = [chapter.text.index("[TOC]", chapter.text.index("[TOC]") + 1),
                   chapter.text.index("[toc]")]
        self.assertEqual([link.start for link in chapter.links if link.show_contents], offsets)

    def test_same_document_relative_link_survives_import_and_removal_of_source(self):
        path = self.root / "my notes.markdown"
        path.write_text("# Overview\n\n[Here](./my%20notes.markdown#target) "
                        "[Other](other.markdown#target)\n\n## Target\n\nLater.", encoding="utf-8")
        library_root = self.root / "library"
        record, original = Library(library_root).import_book_with_content(path)
        path.unlink()
        item = Library(library_root).find(record["id"])
        reopened = load_book(item["path"], source_name=item.get("source_name"))
        for book in (original, reopened):
            chapter = book.chapters[0]
            self.assertEqual([(chapter.text[link.start:link.end], link.offset) for link in chapter.links],
                             [("Here", chapter.text.index("Target"))])

    def test_visual_code_whitespace_and_list_markers_do_not_shift_real_offsets(self):
        path = self.root / "technical.md"
        path.write_text("# Header\n\n5. one\n6. two\n   - child\n\n"
                        "> Quotation.\n\nUse `a   b`.\n\n## Target\n", encoding="utf-8")
        chapter = load_book(path).chapters[0]
        self.assertEqual(chapter.text, "Header\n\none\n\ntwo\n\nchild\n\nQuotation.\n\nUse a b.\n\nTarget")
        markers = getattr(chapter, "display_inserts", [])
        self.assertEqual(markers, [(chapter.text.index("one"), "5. "),
                                   (chapter.text.index("two"), "6. "),
                                   (chapter.text.index("child"), "  • "),
                                   (chapter.text.index("b."), "  ")])
        self.assertEqual(chapter.anchors["target"], chapter.text.index("Target"))
        self.assertEqual([chapter.text[a:b] for a, b in chapter.code_ranges], ["a b"])
        self.assertEqual([chapter.text[a:b] for a, b, kind in chapter.literary_blocks if kind == "quote"],
                         ["Quotation."])

    def test_pipe_table_empty_cells_escaped_pipes_and_following_anchor(self):
        path = self.root / "tables.md"
        path.write_text("# Version\n\n| One | Two | Three |\n| --- | :---: | ---: |\n"
                        "|   | A \\| B | [after](#after) |\n| 2 | | |\n\n## After\n",
                        encoding="utf-8")
        chapter = load_book(path).chapters[0]
        self.assertIn("One | Two | Three\n| | A | B | after\n| 2 | |", chapter.text)
        self.assertNotIn(":---:", chapter.text)
        link, = chapter.links
        self.assertEqual(chapter.text[link.start:link.end], "after")
        self.assertEqual(chapter.text[link.offset:], "After")

    def test_common_encodings_and_long_line_have_same_offsets(self):
        markdown = "# Україна\r\n\r\n" + "Параграф. " * 1200 + "\r\n\r\n## Розділ\r\n"
        paths = []
        for i, encoding in enumerate(("utf-8", "utf-8-sig", "utf-16", "cp1251")):
            path = self.root / f"encoding{i}.md"
            path.write_bytes(markdown.encode(encoding))
            paths.append(path)
        results = [(book.chapters[0].text, book.chapters[0].anchors) for book in map(load_book, paths)]
        self.assertTrue(all(result == results[0] for result in results))
        self.assertGreater(results[0][1]["розділ"], 10000)
