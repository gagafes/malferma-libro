#!/usr/bin/env python3
"""Merge the fixed-document link labels into the editable locale catalogs."""
# SPDX-License-Identifier: GPL-3.0-or-later
import sys

MESSAGES=("Preview link","Copy link")
ROWS={
"ru":"Предпросмотр ссылки|Копировать ссылку",
"uk":"Перегляд посилання|Копіювати посилання",
"de":"Linkvorschau|Link kopieren",
"fr":"Aperçu du lien|Copier le lien",
"es":"Vista previa del enlace|Copiar enlace",
"it":"Anteprima del collegamento|Copia collegamento",
"pt":"Pré-visualizar ligação|Copiar ligação",
"nl":"Linkvoorbeeld|Link kopiëren",
"sv":"Förhandsvisa länk|Kopiera länk",
"pl":"Podgląd odnośnika|Kopiuj odnośnik",
"cs":"Náhled odkazu|Kopírovat odkaz",
"sk":"Náhľad odkazu|Kopírovať odkaz",
"sl":"Predogled povezave|Kopiraj povezavo",
"hr":"Pretpregled poveznice|Kopiraj poveznicu",
"sr":"Преглед везе|Копирај везу",
"bg":"Преглед на връзката|Копиране на връзката",
"ro":"Previzualizare link|Copiază linkul",
"ca":"Previsualitza l’enllaç|Copia l’enllaç",
"lt":"Nuorodos peržiūra|Kopijuoti nuorodą",
"lv":"Saites priekšskatījums|Kopēt saiti",
"et":"Lingi eelvaade|Kopeeri link",
"tr":"Bağlantıyı önizle|Bağlantıyı kopyala",
"sq":"Parapamje e lidhjes|Kopjo lidhjen",
"ar":"معاينة الرابط|نسخ الرابط",
"he":"תצוגה מקדימה של קישור|העתקת קישור",
"fa":"پیش‌نمایش پیوند|کپی پیوند",
"am":"አገናኝ ቅድመ ዕይታ|አገናኝ ቅዳ",
"ja":"リンクのプレビュー|リンクをコピー",
"zh":"预览链接|复制链接",
"ko":"링크 미리 보기|링크 복사",
}


def translations_for(language):
    values=ROWS[language].split("|")
    if len(values)!=len(MESSAGES):
        raise ValueError(f"{language}: incomplete link translations")
    return dict(zip(MESSAGES,values))


def main():
    import translations
    sys.argv=[sys.argv[0],"--extract"]
    if translations.main()!=0:
        return 1
    refs=translations.source_messages()
    for path in sorted(translations.PO_DIR.glob("*.po")):
        messages=translations_for(path.stem)
        from importlib import import_module
        for module in ("sync_scan_view_catalogs", "sync_quote_catalogs"):
            try:
                earlier = import_module(module)
            except ImportError:
                continue
            messages = earlier.translations_for(path.stem) | messages
        entries=translations.read_po(path)
        for entry in entries:
            if entry.msgid in messages and not entry.obsolete and not entry.translations.get(0):
                entry.translations={0:messages[entry.msgid]}
                entry.fuzzy=False
        translations.write_po(path,entries,refs)
    for stage in ("--compile","--check"):
        sys.argv=[sys.argv[0],stage]
        if translations.main()!=0:
            return 1
    return 0


if __name__=="__main__":
    raise SystemExit(main())
