"""Typography must survive export and retain the original anchor offsets."""

from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from malferma_libro.books import Book, BookLink, Chapter, Footnote
from malferma_libro.converter_typography import literary_kind, typography
from malferma_libro.epub_converter import convert_epub, write_epub


class TypographyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "read.epub"

    def convert(self, ext, source):
        path = self.out.with_suffix(ext)
        path.write_text(source)
        return convert_epub(path, self.out).chapters[0]

    def xhtml(self):
        with ZipFile(self.out) as archive:
            return ET.fromstring(archive.read("EPUB/chapter-00001.xhtml"))

    def test_dialogue_and_nested_quotes(self):
        original = (
            '- Прочти "Книга "Сон"", - сказал он в пути. А. С. Пушкин, № 3, 5 км.'
        )
        result = typography(original, "ru-RU")
        self.assertEqual(
            result,
            "—\xa0Прочти «Книга „Сон“»,\xa0—\xa0сказал он в\xa0пути. А.\xa0С.\xa0Пушкин, №\xa03, 5\xa0км.",
        )
        self.assertEqual(len(result), len(original))
        self.assertEqual(typography(result, "ru"), result)

    def test_literals_and_foreign_language(self):
        text = 'Экран 15" 3 - 1 кто-то https://site/тест-1 "слово'
        self.assertEqual(typography(text, "und"), text)
        self.assertEqual(typography('"Сон" - текст', "uk"), '"Сон" - текст')

    def test_ambiguous_punctuation(self):
        for text in (
            "а - б = в",
            "- Первый пункт.\n- Второй пункт.",
            'Это "Текст на 12" экране".',
        ):
            self.assertEqual(typography(text, "ru").replace("\xa0", " "), text)

    def test_link_and_inline_code(self):
        url = "https://example.org/a?b=1&c=2"
        text = 'В "книге" ссылка.\n\nКод "текст"'
        i = text.index("ссылка")
        ch = Chapter(
            "A",
            text,
            links=[BookLink(i, i + 6, url=url)],
            conversion_styles=[(text.index("Код"), len(text), "code")],
        )
        out = write_epub(Book("B", "", [ch], "FB2"), self.out).chapters[0]
        self.assertEqual(out.text, 'В «книге» ссылка.\n\nКод "текст"')
        self.assertEqual(out.links[0].url, url)
        self.assertEqual(out.links[0].start, i)

    def test_note_and_emphasis(self):
        text = 'Это "слово" в тексте[1].'
        i = text.index("[")
        ch = Chapter(
            "A",
            text,
            footnotes=[Footnote(i, i + 3, 'Это "сноска".')],
            conversion_styles=[(5, 10, "strong")],
        )
        out = write_epub(Book("B", "", [ch], "FB2"), self.out).chapters[0]
        self.assertEqual(ch.text, text)
        self.assertEqual(out.text, "Это «слово» в тексте[1].")
        self.assertEqual(out.footnotes[0].start, i)
        self.assertEqual(out.footnotes[0].text, "Это «сноска».")
        self.assertEqual(self.xhtml().find(".//{*}strong").text, "слово")

    def test_fb2_grouping(self):
        ch = self.convert(
            ".fb2",
            "<FictionBook><body><section><epigraph><p>Мой текст</p>"
            "<text-author>Автор</text-author></epigraph><poem><stanza><v>Строка</v>"
            "<v>Вторая</v></stanza></poem><p>Проза.</p></section></body></FictionBook>",
        )
        self.assertEqual(
            [(ch.text[a:b], k) for a, b, k in ch.literary_blocks],
            [("Мой текст\n\nАвтор", "epigraph"), ("Строка\n\nВторая", "verse")],
        )

    def test_plain_blocks(self):
        ch = self.convert(
            ".txt",
            "«Слово»\n— А. Пушкин\n\nНочь была тиха,\nСвет луны сиял,\nВетер затихал.",
        )
        self.assertEqual([k for _, _, k in ch.literary_blocks], ["epigraph", "verse"])
        self.assertIsNone(literary_kind("— Да, да,\n— Это ты?\n— Это я."))
        self.assertIsNone(literary_kind("1. Один,\n2. Два,\n3. Три."))

    def test_markup_preserves_code(self):
        ch = self.convert(
            ".html", '<p>Это "слово".</p><pre><code>Это "слово".</code></pre>'
        )
        self.assertIn("Это «слово».", ch.text)
        self.assertIn('Это "слово".', ch.text)
