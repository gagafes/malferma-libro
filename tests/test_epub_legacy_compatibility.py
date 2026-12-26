"""Regression cases for legacy EPUB packaging without weakening archive isolation."""
from pathlib import Path
import tempfile
import struct
import zlib
import unittest
from unittest.mock import patch
import zipfile

from malferma_libro.books import BookError, load_book
from malferma_libro.covers import extract_cover

# Generate a small valid PNG without depending on external codecs.
def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
PNG = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
       + chunk(b"IDAT", zlib.compress(b"\x00\x11\x22\x33")) + chunk(b"IEND", b""))

PACKAGE = """<package xmlns="http://www.idpf.org/2007/opf" version="2.0">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Legacy test</dc:title>
<meta name="cover" content="cover"/></metadata><manifest>
<item id="text" href="Text/chapter.xhtml" media-type="application/xhtml+xml"/>
<item id="cover" href="Images/cover.png" media-type="image/png"/>
<item id="toc" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
</manifest><spine toc="toc"><itemref idref="text"/></spine></package>"""
CONTAINER = '<container><rootfiles><rootfile full-path="OPS/content.opf"/></rootfiles></container>'
NCX = '<ncx><navMap><navPoint><navLabel><text>Chapter one</text></navLabel><content src="Text/chapter.xhtml#begin"/></navPoint></navMap></ncx>'
CHAPTER = '<html><body><h1 id="begin">Chapter one</h1><p>Readable text.</p><img src="../Images/cover.png"/></body></html>'

class LegacyEPUBTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "legacy.epub"

    def write(self, *, package=PACKAGE, container=CONTAINER, name=lambda x: x, extra=()):
        with zipfile.ZipFile(self.path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for filename, data in {
                "META-INF/container.xml": container, "OPS/content.opf": package,
                "OPS/toc.ncx": NCX, "OPS/Text/chapter.xhtml": CHAPTER,
                "OPS/Images/cover.png": PNG,
            }.items():
                archive.writestr(name(filename), data)
            for filename, data in extra:
                archive.writestr(filename, data)
        return self.path

    def assert_book(self, path):
        book = load_book(path)
        self.assertEqual(book.title, "Legacy test")
        self.assertIn("Readable text.", book.chapters[0].text)
        self.assertEqual(book.outline[0].title, "Chapter one")
        self.assertEqual(len(book.chapters[0].images), 1)
        self.assertIsNotNone(book.cover)
        self.assertIsNotNone(extract_cover(path))

    def test_external_package_dtd_is_inert(self):
        for dtd in ('<!DOCTYPE package PUBLIC "+//ISBN 0-9673008-1-9//DTD OEB 1.2 Package//EN" "http://openebook.org/dtds/oeb-1.2/oebpkg12.dtd">',
                    '<!DOCTYPE package SYSTEM "file:///nonexistent.dtd">', '<!DOCTYPE package>'):
            with self.subTest(dtd=dtd), patch("socket.create_connection", side_effect=AssertionError("network")), patch("urllib.request.urlopen", side_effect=AssertionError("network")):
                self.assert_book(self.write(package=dtd + PACKAGE))

    def test_archive_root_dot_prefix(self):
        self.assert_book(self.write(name=lambda x: "./" + x, extra=(("./", b""),)))

    def test_internal_dot_and_repeated_separators(self):
        self.assert_book(self.write(name=lambda x: x.replace("/", "//./")))

    def test_relative_windows_member_names(self):
        self.assert_book(self.write(name=lambda x: x.replace("/", "\\")))

    def test_archive_aliases_must_not_collide(self):
        for alias in ("./OPS/content.opf", "OPS//content.opf", "OPS/./content.opf", "OPS\\content.opf"):
            with self.subTest(alias=alias), self.assertRaises(BookError):
                load_book(self.write(extra=((alias, PACKAGE),)))

    def test_unsafe_roots_and_traversal_remain_rejected(self):
        for member in ("../escape", "OPS/../escape", "/absolute", "\\absolute", "C:/escape", "./C:/escape", "C:\\escape", "OPS\\..\\escape", "\\\\server\\file"):
            with self.subTest(member=member), self.assertRaises(BookError):
                load_book(self.write(extra=((member, b"bad"),)))

    def test_nul_in_original_member_name_is_rejected(self):
        path = self.write(extra=(("nameXsuffix", b"data"),))
        data = path.read_bytes()
        self.assertEqual(data.count(b"nameXsuffix"), 2)
        path.write_bytes(data.replace(b"nameXsuffix", b"name\0suffix"))
        with self.assertRaises(BookError):
            load_book(path)

    def test_custom_entities_remain_forbidden(self):
        for declaration in (
            '<!DOCTYPE package [<!ENTITY x "expanded">]>',
            '<!DOCTYPE package [<!ENTITY x SYSTEM "file:///etc/passwd">]>',
            '<!DOCTYPE package [<!ENTITY % ext SYSTEM "https://example.invalid/x.dtd">%ext;]>',
            '<!DOCTYPE package [<!ENTITY x "x"><!ENTITY y "&x;&x;&x;">]>',
        ):
            with self.subTest(declaration=declaration), self.assertRaisesRegex(BookError, "DTD and XML entity"):
                load_book(self.write(package=declaration + PACKAGE))

if __name__ == "__main__":
    unittest.main()
