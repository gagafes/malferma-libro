"""MOBI import through libmobi and the ordinary library workflow."""

from pathlib import Path
from shutil import which
from struct import pack
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from malferma_libro.books import BookError, load_book
from malferma_libro.storage import Library


def write_palmdoc(path, encryption=0):
    """Build two small, uncompressed PalmDOC records in a Mobipocket container."""
    text = b"First line of the synthetic book.\n\nAnother paragraph."
    database = bytearray(78)
    database[:11] = b"Smoke title"
    database[60:68] = b"TEXtREAd"
    database[76:78] = pack(">H", 2)
    header = pack(">HHIHHHH", 1, 0, len(text), 1, 4096, encryption, 0)
    path.write_bytes(database + pack(">IIIIH", 96, 1, 112, 2, 0) + header + text)
    return path


class MobiTests(unittest.TestCase):
    def test_rejects_bad_signatures_and_drm(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "broken.mobi"
            path.write_bytes(b"not a book")
            with self.assertRaisesRegex(BookError, "not a MOBI"):
                load_book(path)
            write_palmdoc(path, encryption=1)
            with self.assertRaisesRegex(BookError, "DRM"):
                load_book(path)

    def test_converter_image_padding_does_not_hide_cover_or_illustrations(self):
        from malferma_libro.books import _epub
        from malferma_libro.mobi import _MobiArchive
        from test_book_images import JPEG
        from test_books import write_epub

        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "converted.epub"
            write_epub(path)
            with ZipFile(path) as source:
                files = {name: source.read(name) for name in source.namelist()}
            files["OPS/book.opf"] = files["OPS/book.opf"].replace(
                b"</manifest>", b'<item id="cover" href="cover.jpg" media-type="image/jpeg" properties="cover-image"/></manifest>',
            )
            files["OPS/chapter.xhtml"] = files["OPS/chapter.xhtml"].replace(
                b"</body>", b'<img src="cover.jpg" alt="Cover illustration"/></body>',
            )
            files["OPS/cover.jpg"] = JPEG + b"\0" * 2
            with ZipFile(path, "w") as target:
                for name, data in files.items():
                    target.writestr(name, data)
            self.assertIsNone(_epub(path).cover)
            book = _epub(path, archive_type=_MobiArchive)
            self.assertEqual(book.cover.data, JPEG)
            self.assertEqual(book.chapters[0].images[0].image.data, JPEG)

    @unittest.skipUnless(which("mobitool"), "libmobi-tools is not installed")
    def test_converts_imports_and_reopens_a_real_book(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = write_palmdoc(root / "Example.MOBI")
            library = Library(root / "library")
            book = load_book(path)
            self.assertEqual((book.format, book.title), ("MOBI", "Smoke title"))
            self.assertIn("Another paragraph.", book.chapters[0].text)
            record = library.import_book(path, book)
            managed = Path(record["path"])
            self.assertEqual(managed.suffix, ".mobi")
            self.assertEqual(managed.read_bytes(), path.read_bytes())
            self.assertEqual(load_book(managed).chapters[0].text, book.chapters[0].text)
