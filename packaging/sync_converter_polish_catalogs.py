"""Synchronize the standalone converter's new messages with gettext catalogs."""

# SPDX-License-Identifier: GPL-3.0-or-later
import argparse
import struct
import subprocess
import sys
from pathlib import Path

MESSAGES = {
    "ru": {
        "Remove repeated headers and footers": "Убирать повторяющиеся колонтитулы",
        "Preserve PDF illustrations": "Сохранять иллюстрации PDF",
        "Remove only recurring margin labels and page numbers.": "Удаляются только повторяющиеся "
        "колонтитулы и номера страниц.",
        "Extract images and charts. Choose image pages for exact original layout.": "Извлекает "
        "изображения и "
        "схемы. Для "
        "точного "
        "исходного "
        "оформления "
        "выберите "
        "режим "
        "изображений.",
        "EPUB conversion": "Конвертация в EPUB",
        "Unsupported conversion format.": "Формат не поддерживается конвертером.",
        "Could not preserve PDF illustrations. Choose image pages or disable illustration extraction.": "Не "
        "удалось "
        "сохранить "
        "иллюстрации "
        "PDF. "
        "Выберите "
        "режим "
        "изображений "
        "либо "
        "отключите "
        "извлечение "
        "иллюстраций.",
        "Select the original HTML or Markdown file with its illustration folder.": "Выберите "
        "исходный HTML "
        "или Markdown "
        "вместе с "
        "папкой "
        "иллюстраций.",
        "OCR found no reliable text. Choose automatic or image mode.": "Не удалось надёжно "
        "распознать текст. Выберите "
        "автоматический режим или "
        "изображения.",
        "An Office document image is unsupported or invalid.": "Неподдерживаемое или повреждённое "
        "изображение в офисном документе.",
        "The Office document exceeds the image limit.": "Превышен допустимый объём иллюстраций "
        "офисного документа.",
        "External Office document resources are not supported.": "Внешние ресурсы офисных "
        "документов не поддерживаются.",
        "Embedded Office document objects are not supported.": "Встроенные объекты офисных "
        "документов не поддерживаются.",
        "The ODT document has no text body.": "В документе ODT отсутствует текст.",
        "The Office document has no readable content.": "В офисном документе нет читаемого "
        "содержимого.",
    },
    "de": {
        "Remove repeated headers and footers": "Wiederholte Kopf- und Fußzeilen entfernen",
        "Preserve PDF illustrations": "PDF-Abbildungen übernehmen",
        "Remove only recurring margin labels and page numbers.": "Nur wiederkehrende Randtexte und "
        "Seitenzahlen entfernen.",
        "Extract images and charts. Choose image pages for exact original layout.": "Bilder und "
        "Diagramme "
        "extrahieren. "
        "Für das "
        "exakte Layout "
        "Bildseiten "
        "wählen.",
        "EPUB conversion": "EPUB-Konvertierung",
        "Unsupported conversion format.": "Nicht unterstütztes Konvertierungsformat.",
        "Could not preserve PDF illustrations. Choose image pages or disable illustration extraction.": "PDF-Abbildungen "
        "konnten "
        "nicht "
        "übernommen "
        "werden. "
        "Bildseiten "
        "wählen "
        "oder "
        "Abbildungsextraktion "
        "deaktivieren.",
        "Select the original HTML or Markdown file with its illustration folder.": "Die "
        "ursprüngliche "
        "HTML- oder "
        "Markdown-Datei "
        "mit ihrem "
        "Bilderordner "
        "auswählen.",
        "OCR found no reliable text. Choose automatic or image mode.": "OCR konnte keinen "
        "zuverlässigen Text "
        "erkennen. Automatik- oder "
        "Bildmodus wählen.",
        "An Office document image is unsupported or invalid.": "Nicht unterstütztes oder "
        "ungültiges Bild im "
        "Office-Dokument.",
        "The Office document exceeds the image limit.": "Bildlimit des Office-Dokuments "
        "überschritten.",
        "External Office document resources are not supported.": "Externe "
        "Office-Dokumentressourcen werden "
        "nicht unterstützt.",
        "Embedded Office document objects are not supported.": "Eingebettete "
        "Office-Dokumentobjekte werden "
        "nicht unterstützt.",
        "The ODT document has no text body.": "Das ODT-Dokument enthält keinen Textkörper.",
        "The Office document has no readable content.": "Das Office-Dokument enthält keinen "
        "lesbaren Inhalt.",
    },
    "uk": {
        "Remove repeated headers and footers": "Прибирати повторювані колонтитули",
        "Preserve PDF illustrations": "Зберігати ілюстрації PDF",
        "Remove only recurring margin labels and page numbers.": "Видаляються лише повторювані "
        "колонтитули й номери сторінок.",
        "Extract images and charts. Choose image pages for exact original layout.": "Видобуває "
        "зображення та "
        "схеми. Для "
        "точного "
        "оформлення "
        "виберіть "
        "режим "
        "зображень.",
        "EPUB conversion": "Конвертація в EPUB",
        "Unsupported conversion format.": "Формат не підтримується конвертером.",
        "Could not preserve PDF illustrations. Choose image pages or disable illustration extraction.": "Не "
        "вдалося "
        "зберегти "
        "ілюстрації "
        "PDF. "
        "Виберіть "
        "режим "
        "зображень "
        "або "
        "вимкніть "
        "їх "
        "видобування.",
        "Select the original HTML or Markdown file with its illustration folder.": "Виберіть "
        "початковий "
        "HTML або "
        "Markdown разом "
        "із папкою "
        "ілюстрацій.",
        "OCR found no reliable text. Choose automatic or image mode.": "Не вдалося надійно "
        "розпізнати текст. Виберіть "
        "автоматичний режим або "
        "зображення.",
        "An Office document image is unsupported or invalid.": "Непідтримуване або пошкоджене "
        "зображення в офісному документі.",
        "The Office document exceeds the image limit.": "Перевищено допустимий обсяг ілюстрацій "
        "офісного документа.",
        "External Office document resources are not supported.": "Зовнішні ресурси офісних "
        "документів не підтримуються.",
        "Embedded Office document objects are not supported.": "Вбудовані об'єкти офісних "
        "документів не підтримуються.",
        "The ODT document has no text body.": "Документ ODT не містить тексту.",
        "The Office document has no readable content.": "Офісний документ не містить читабельного "
        "вмісту.",
    },
}

for lang, mode, page_range, tip in (
    (
        "ru",
        "Режим страниц",
        "Страницы (0 = до конца)",
        "Автоматический режим использует текст, а при отсутствии надёжного текста сохраняет изображение страницы.",
    ),
    (
        "de",
        "Seitenmodus",
        "Seiten (0 = bis Ende)",
        "Automatik verwendet Text und greift bei fehlendem zuverlässigem Text auf Bildseiten zurück.",
    ),
    (
        "uk",
        "Режим сторінок",
        "Сторінки (0 = до кінця)",
        "Автоматичний режим використовує текст, а за відсутності надійного тексту зберігає зображення сторінки.",
    ),
):
    MESSAGES[lang].update(
        {
            "Page conversion mode": mode,
            "Page range (0 = last page)": page_range,
            "Automatic mode uses text and falls back to images when reliable text is unavailable.": tip,
        }
    )

MESSAGES["ru"]["Already in library: {count}"] = "Уже в библиотеке: {count}"
MESSAGES["de"]["Already in library: {count}"] = "Bereits in der Bibliothek: {count}"
MESSAGES["uk"]["Already in library: {count}"] = "Уже в бібліотеці: {count}"

MESSAGES["ru"]["Illustrations not preserved: {count}"] = (
    "Не удалось перенести иллюстрации: {count}"
)
MESSAGES["de"]["Illustrations not preserved: {count}"] = (
    "Nicht übernommene Abbildungen: {count}"
)
MESSAGES["uk"]["Illustrations not preserved: {count}"] = (
    "Не вдалося перенести ілюстрації: {count}"
)

MESSAGES["ru"]["The Office document exceeds the structure limit."] = (
    "Превышен допустимый размер структуры офисного документа."
)
MESSAGES["de"]["The Office document exceeds the structure limit."] = (
    "Das Office-Dokument überschreitet das Strukturlimit."
)
MESSAGES["uk"]["The Office document exceeds the structure limit."] = (
    "Перевищено допустимий розмір структури офісного документа."
)

for lang, textmode, tip, missing in (
    (
        "ru",
        "Текстовый режим",
        "Автоматический режим сохраняет нераспознанные страницы как изображения; текстовый требует читаемого текста на каждой странице.",
        "Не удалось восстановить структуру страниц PDF: {count}. Режим изображений сохраняет исходный вид.",
    ),
    (
        "de",
        "Textmodus",
        "Automatik nutzt Bilder für unlesbare Seiten; der Textmodus erfordert lesbaren Text auf jeder Seite.",
        "PDF-Seiten ohne verfügbare Struktur: {count}. Bildseiten erhalten das Originalaussehen.",
    ),
    (
        "uk",
        "Текстовий режим",
        "Автоматичний режим зберігає нерозпізнані сторінки як зображення; текстовий потребує читабельного тексту на кожній сторінці.",
        "Не вдалося відновити структуру сторінок PDF: {count}. Режим зображень зберігає оригінальний вигляд.",
    ),
):
    MESSAGES[lang].update(
        {
            "Reflowable text": textmode,
            "Automatic mode falls back to images on unreadable pages; text mode requires readable text on each page.": tip,
            "PDF pages with unavailable structure: {count}. Image-page mode preserves the original appearance.": missing,
        }
    )

OBSOLETE = {
    "Calibre (optional)",
    "Calibre available.",
    "Calibre is not installed. Native conversion works without it.",
    "Install Calibre to use the advanced converter.",
    "Calibre could not convert this book.",
    "This format requires the optional Calibre converter.",
    "These conversion options require the built-in converter.",
    "Conversion engine",
    "Built-in converter",
}


def update_mo(path, additions):
    raw = path.read_bytes()
    endian = "<" if raw[:4] == b"\xde\x12\x04\x95" else ">"
    magic, revision, count, source_table, target_table, _, _ = struct.unpack_from(
        endian + "7I", raw
    )
    if magic != 0x950412DE or revision != 0:
        raise ValueError(f"Unsupported MO format: {path}")
    messages = {}
    for i in range(count):
        length, start = struct.unpack_from(endian + "2I", raw, source_table + i * 8)
        size, offset = struct.unpack_from(endian + "2I", raw, target_table + i * 8)
        messages[raw[start : start + length]] = raw[offset : offset + size]
    for key in OBSOLETE:
        messages.pop(key.encode("utf-8"), None)
    messages.update(
        {key.encode("utf-8"): value.encode("utf-8") for key, value in additions.items()}
    )
    ordered = sorted(messages.items())
    count = len(ordered)
    offset = 28 + 16 * count
    original_table, translated_table = [], []
    originals, targets = bytearray(), bytearray()
    for key, _value in ordered:
        original_table.extend((len(key), offset + len(originals)))
        originals.extend(key + b"\0")
    offset += len(originals)
    for _key, value in ordered:
        translated_table.extend((len(value), offset + len(targets)))
        targets.extend(value + b"\0")
    path.write_bytes(
        struct.pack("<7I", 0x950412DE, 0, count, 28, 28 + count * 8, 0, 0)
        + struct.pack(f"<{len(original_table)}I", *original_table)
        + struct.pack(f"<{len(translated_table)}I", *translated_table)
        + originals
        + targets
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--locale-dir",
        type=Path,
        help="update installed MO catalogs instead of editable PO files",
    )
    args = parser.parse_args()
    if args.locale_dir:
        for path in args.locale_dir.glob("*/LC_MESSAGES/malferma-libro.mo"):
            update_mo(path, MESSAGES.get(path.parent.parent.name, {}))
        return
    import translations

    command = [sys.executable, str(Path(translations.__file__))]
    subprocess.run(command + ["--extract"], check=True)
    references = translations.source_messages()
    for code, additions in MESSAGES.items():
        path = translations.PO_DIR / f"{code}.po"
        entries = translations.read_po(path)
        for entry in entries:
            if entry.msgid in additions and not entry.obsolete:
                entry.translations = {0: additions[entry.msgid]}
                entry.fuzzy = False
        translations.write_po(path, entries, references)
    subprocess.run(command + ["--compile"], check=True)


if __name__ == "__main__":
    main()
