#!/usr/bin/env python3
"""Add single-purpose scroll-key labels to existing gettext catalogs without losing messages.

SPDX-License-Identifier: GPL-3.0-or-later
Run in the project root (or pass the packaged locale directory).
"""
import argparse
import gettext
import json
import struct
from pathlib import Path

LABELS = ("Scroll up", "Scroll down")
TRANSLATIONS = {
    'am': ('ወደ ላይ ማሸብለል', 'ወደ ታች ማሸብለል'),
    'ar': ('التمرير لأعلى', 'التمرير لأسفل'),
    'bg': ('Превъртане нагоре', 'Превъртане надолу'),
    'ca': ('Desplaçar amunt', 'Desplaçar avall'),
    'cs': ('Posun nahoru', 'Posun dolů'),
    'de': ('Nach oben scrollen', 'Nach unten scrollen'),
    'es': ('Desplazar arriba', 'Desplazar abajo'),
    'et': ('Kerimine üles', 'Kerimine alla'),
    'fa': ('پیمایش به بالا', 'پیمایش به پایین'),
    'fr': ('Défiler vers le haut', 'Défiler vers le bas'),
    'he': ('גלילה למעלה', 'גלילה למטה'),
    'hr': ('Pomak gore', 'Pomak dolje'),
    'it': ('Scorri in alto', 'Scorri in basso'),
    'ja': ('上にスクロール', '下にスクロール'),
    'ko': ('위로 스크롤', '아래로 스크롤'),
    'lt': ('Slinkti aukštyn', 'Slinkti žemyn'),
    'lv': ('Ritināt augšup', 'Ritināt lejup'),
    'nl': ('Omhoog scrollen', 'Omlaag scrollen'),
    'pl': ('Przewiń w górę', 'Przewiń w dół'),
    'pt': ('Rolar para cima', 'Rolar para baixo'),
    'ro': ('Derulare în sus', 'Derulare în jos'),
    'ru': ('Прокрутка вверх', 'Прокрутка вниз'),
    'sk': ('Posun nahor', 'Posun nadol'),
    'sl': ('Pomik navzgor', 'Pomik navzdol'),
    'sq': ('Lëviz lart', 'Lëviz poshtë'),
    'sr': ('Померање нагоре', 'Померање надоле'),
    'sv': ('Rulla uppåt', 'Rulla nedåt'),
    'tr': ('Yukarı kaydır', 'Aşağı kaydır'),
    'uk': ('Прокручування вгору', 'Прокручування вниз'),
    'zh': ('向上滚动', '向下滚动'),
}

def update_mo(path, labels):
    data = path.read_bytes()
    endian = "<" if data[:4] == b"\xde\x12\x04\x95" else ">"
    magic, revision, count, source, target, *_ = struct.unpack_from(endian+"7I", data)
    assert magic == 0x950412de and revision == 0
    catalog = {}
    for i in range(count):
        sl, so = struct.unpack_from(endian+"2I", data, source+8*i)
        tl, to = struct.unpack_from(endian+"2I", data, target+8*i)
        catalog[data[so:so+sl]] = data[to:to+tl]
    before = len(catalog)
    catalog.update({key.encode(): value.encode() for key, value in labels.items()})
    keys = sorted(catalog)
    n = len(keys)
    src, dst = bytearray(), bytearray()
    st, tt = [], []
    for key in keys:
        st.append((len(key), 28+n*16+len(src)))
        src.extend(key+b"\0")
    for key in keys:
        value = catalog[key]
        tt.append((len(value), 28+n*16+len(src)+len(dst)))
        dst.extend(value+b"\0")
    out = struct.pack("<7I", 0x950412de, 0, n, 28, 28+8*n, 0, 0)
    out += b"".join(struct.pack("<2I", *pair) for pair in st+tt)+src+dst
    checked = gettext.GNUTranslations(__import__("io").BytesIO(out))
    assert all(checked.gettext(key) == value for key, value in labels.items()) and before <= n <= before+2
    path.write_bytes(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("locale", type=Path, nargs="?", default=Path("src/malferma_libro/locale"))
    args = parser.parse_args()
    for lang, values in TRANSLATIONS.items():
        labels = dict(zip(LABELS, values))
        folder = args.locale/lang/"LC_MESSAGES"
        po, mo = folder/"malferma-libro.po", folder/"malferma-libro.mo"
        if po.exists():
            text = po.read_text(encoding="utf-8")
            for key, value in labels.items():
                entry = "msgid " + json.dumps(key)
                if entry not in text:
                    text += "\n" + entry + "\nmsgstr " + json.dumps(value, ensure_ascii=False) + "\n"
            po.write_text(text, encoding="utf-8")
        if mo.exists():
            update_mo(mo, labels)


if __name__ == "__main__":
    main()
