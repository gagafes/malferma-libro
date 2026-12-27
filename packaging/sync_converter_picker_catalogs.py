"""Synchronize the converter queue's new messages with gettext catalogs."""

# SPDX-License-Identifier: GPL-3.0-or-later
import argparse
import struct
import subprocess
import sys
from pathlib import Path

MESSAGES = {
    "ru": {
        "Add from library…": "Из библиотеки…",
        "Choose books": "Выбор книг",
        "Converted EPUBs are added to My books. Originals are kept.": "Готовые EPUB появятся в «Моих книгах». Оригиналы сохраняются.",
        "Clear queue": "Очистить очередь",
        "Remove from queue": "Удалить из очереди",
        "The queue is empty. Add books or files.": "Очередь пуста. Добавьте книги или файлы.",
        "No matching books.": "Подходящих книг нет.",
    },
    "de": {
        "Add from library…": "Aus der Bibliothek…",
        "Choose books": "Bücher auswählen",
        "Converted EPUBs are added to My books. Originals are kept.": "Konvertierte EPUBs werden zu Meine Bücher hinzugefügt. Originale bleiben erhalten.",
        "Clear queue": "Warteschlange leeren",
        "Remove from queue": "Aus der Warteschlange entfernen",
        "The queue is empty. Add books or files.": "Die Warteschlange ist leer. Bücher oder Dateien hinzufügen.",
        "No matching books.": "Keine passenden Bücher.",
    },
    "uk": {
        "Add from library…": "З бібліотеки…",
        "Choose books": "Вибір книг",
        "Converted EPUBs are added to My books. Originals are kept.": "Готові EPUB з’являться в «Моїх книгах». Оригінали зберігаються.",
        "Clear queue": "Очистити чергу",
        "Remove from queue": "Видалити з черги",
        "The queue is empty. Add books or files.": "Черга порожня. Додайте книги або файли.",
        "No matching books.": "Відповідних книг немає.",
    },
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
        for code, additions in MESSAGES.items():
            update_mo(
                args.locale_dir / code / "LC_MESSAGES/malferma-libro.mo", additions
            )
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
