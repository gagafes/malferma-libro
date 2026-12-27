#!/usr/bin/env python3
"""Merge the interface-group labels into the editable locale catalogs."""
# SPDX-License-Identifier: GPL-3.0-or-later
import sys

MESSAGES=("Help","Page layout","Select area","Typography")
ROWS={
"ru":"Справка|Макет страницы|Выделить область|Типографика",
"uk":"Довідка|Макет сторінки|Виділити область|Типографіка",
"de":"Hilfe|Seitenlayout|Bereich auswählen|Typografie",
"fr":"Aide|Mise en page|Sélectionner une zone|Typographie",
"es":"Ayuda|Diseño de página|Seleccionar región|Tipografía",
"it":"Aiuto|Impaginazione|Seleziona area|Tipografia",
"pt":"Ajuda|Disposição da página|Selecionar área|Tipografia",
"nl":"Hulp|Pagina-indeling|Gebied selecteren|Typografie",
"sv":"Hjälp|Sidlayout|Markera område|Typografi",
"pl":"Pomoc|Układ strony|Zaznacz obszar|Typografia",
"cs":"Nápověda|Rozložení stránky|Vybrat oblast|Typografie",
"sk":"Pomocník|Rozloženie strany|Vybrať oblasť|Typografia",
"sl":"Pomoč|Postavitev strani|Izberi območje|Tipografija",
"hr":"Pomoć|Izgled stranice|Odaberi područje|Tipografija",
"sr":"Помоћ|Распоред странице|Изабери област|Типографија",
"bg":"Помощ|Оформление на страницата|Избиране на област|Типография",
"ro":"Ajutor|Aspectul paginii|Selectează zona|Tipografie",
"ca":"Ajuda|Disposició de pàgina|Seleccionar àrea|Tipografia",
"lt":"Žinynas|Puslapio išdėstymas|Pasirinkti sritį|Tipografija",
"lv":"Palīdzība|Lapas izkārtojums|Atlasīt apgabalu|Tipogrāfija",
"et":"Abi|Lehekülje paigutus|Vali ala|Tüpograafia",
"tr":"Yardım|Sayfa düzeni|Alan seç|Tipografi",
"sq":"Ndihmë|Paraqitja e faqes|Zgjidh zonën|Tipografia",
"ar":"مساعدة|تخطيط الصفحة|تحديد منطقة|الطباعة",
"he":"עזרה|פריסת עמוד|בחירת אזור|טיפוגרפיה",
"fa":"راهنما|چیدمان صفحه|انتخاب ناحیه|حروف‌چینی",
"am":"እገዛ|የገጽ አቀማመጥ|ቦታ ምረጥ|የጽሑፍ አቀማመጥ",
"ja":"ヘルプ|ページレイアウト|領域を選択|文字組み",
"zh":"帮助|页面布局|选择区域|排版",
"ko":"도움말|페이지 레이아웃|영역 선택|타이포그래피",
}


def translations_for(language):
    values=ROWS[language].split("|")
    if len(values)!=len(MESSAGES):
        raise ValueError(f"{language}: incomplete interface translations")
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
        for module in ("sync_scan_view_catalogs", "sync_quote_catalogs", "sync_link_catalogs"):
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
