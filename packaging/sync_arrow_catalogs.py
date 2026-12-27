#!/usr/bin/env python3
"""Merge the document arrow shortcut descriptions into the editable locale catalogs."""
# SPDX-License-Identifier: GPL-3.0-or-later
import sys

MESSAGES=("Scroll up (PDF/DjVu/CBZ); previous page otherwise",
          "Scroll down (PDF/DjVu/CBZ); next page otherwise")
ROWS={
"ru":"Прокрутка вверх (PDF/DjVu/CBZ); иначе предыдущая страница|Прокрутка вниз (PDF/DjVu/CBZ); иначе следующая страница",
"uk":"Прокручування вгору (PDF/DjVu/CBZ); інакше попередня сторінка|Прокручування вниз (PDF/DjVu/CBZ); інакше наступна сторінка",
"de":"Nach oben scrollen (PDF/DjVu/CBZ); sonst vorherige Seite|Nach unten scrollen (PDF/DjVu/CBZ); sonst nächste Seite",
"fr":"Défiler vers le haut (PDF/DjVu/CBZ) ; sinon page précédente|Défiler vers le bas (PDF/DjVu/CBZ) ; sinon page suivante",
"es":"Desplazar arriba (PDF/DjVu/CBZ); si no, página anterior|Desplazar abajo (PDF/DjVu/CBZ); si no, página siguiente",
"it":"Scorri in alto (PDF/DjVu/CBZ); altrimenti pagina precedente|Scorri in basso (PDF/DjVu/CBZ); altrimenti pagina successiva",
"pt":"Rolar para cima (PDF/DjVu/CBZ); senão, página anterior|Rolar para baixo (PDF/DjVu/CBZ); senão, página seguinte",
"nl":"Omhoog scrollen (PDF/DjVu/CBZ); anders vorige pagina|Omlaag scrollen (PDF/DjVu/CBZ); anders volgende pagina",
"sv":"Rulla uppåt (PDF/DjVu/CBZ); annars föregående sida|Rulla nedåt (PDF/DjVu/CBZ); annars nästa sida",
"pl":"Przewiń w górę (PDF/DjVu/CBZ); w innych formatach poprzednia strona|Przewiń w dół (PDF/DjVu/CBZ); w innych formatach następna strona",
"cs":"Posun nahoru (PDF/DjVu/CBZ); jinak předchozí stránka|Posun dolů (PDF/DjVu/CBZ); jinak další stránka",
"sk":"Posun nahor (PDF/DjVu/CBZ); inak predchádzajúca strana|Posun nadol (PDF/DjVu/CBZ); inak ďalšia strana",
"sl":"Pomik navzgor (PDF/DjVu/CBZ); sicer prejšnja stran|Pomik navzdol (PDF/DjVu/CBZ); sicer naslednja stran",
"hr":"Pomak gore (PDF/DjVu/CBZ); inače prethodna stranica|Pomak dolje (PDF/DjVu/CBZ); inače sljedeća stranica",
"sr":"Померање нагоре (PDF/DjVu/CBZ); иначе претходна страница|Померање надоле (PDF/DjVu/CBZ); иначе следећа страница",
"bg":"Превъртане нагоре (PDF/DjVu/CBZ); иначе предишна страница|Превъртане надолу (PDF/DjVu/CBZ); иначе следваща страница",
"ro":"Derulare în sus (PDF/DjVu/CBZ); altfel pagina anterioară|Derulare în jos (PDF/DjVu/CBZ); altfel pagina următoare",
"ca":"Desplaçar amunt (PDF/DjVu/CBZ); altrament, pàgina anterior|Desplaçar avall (PDF/DjVu/CBZ); altrament, pàgina següent",
"lt":"Slinkti aukštyn (PDF/DjVu/CBZ); kitaip ankstesnis puslapis|Slinkti žemyn (PDF/DjVu/CBZ); kitaip kitas puslapis",
"lv":"Ritināt augšup (PDF/DjVu/CBZ); citādi iepriekšējā lapa|Ritināt lejup (PDF/DjVu/CBZ); citādi nākamā lapa",
"et":"Kerimine üles (PDF/DjVu/CBZ); muidu eelmine lehekülg|Kerimine alla (PDF/DjVu/CBZ); muidu järgmine lehekülg",
"tr":"Yukarı kaydır (PDF/DjVu/CBZ); diğerlerinde önceki sayfa|Aşağı kaydır (PDF/DjVu/CBZ); diğerlerinde sonraki sayfa",
"sq":"Lëviz lart (PDF/DjVu/CBZ); përndryshe faqja e mëparshme|Lëviz poshtë (PDF/DjVu/CBZ); përndryshe faqja tjetër",
"ar":"التمرير لأعلى (PDF/DjVu/CBZ)؛ وإلا الصفحة السابقة|التمرير لأسفل (PDF/DjVu/CBZ)؛ وإلا الصفحة التالية",
"he":"גלילה למעלה (PDF/DjVu/CBZ); אחרת הדף הקודם|גלילה למטה (PDF/DjVu/CBZ); אחרת הדף הבא",
"fa":"پیمایش به بالا (PDF/DjVu/CBZ)؛ در غیر این صورت صفحهٔ قبل|پیمایش به پایین (PDF/DjVu/CBZ)؛ در غیر این صورت صفحهٔ بعد",
"am":"ወደ ላይ ማሸብለል (PDF/DjVu/CBZ)፤ ካልሆነ ቀዳሚ ገጽ|ወደ ታች ማሸብለል (PDF/DjVu/CBZ)፤ ካልሆነ ቀጣይ ገጽ",
"ja":"上にスクロール（PDF/DjVu/CBZ）、その他は前のページ|下にスクロール（PDF/DjVu/CBZ）、その他は次のページ",
"zh":"向上滚动（PDF/DjVu/CBZ）；其他格式为上一页|向下滚动（PDF/DjVu/CBZ）；其他格式为下一页",
"ko":"위로 스크롤(PDF/DjVu/CBZ), 그 외 이전 페이지|아래로 스크롤(PDF/DjVu/CBZ), 그 외 다음 페이지",
}


def translations_for(language):
    values=ROWS[language].split("|")
    if len(values)!=len(MESSAGES):
        raise ValueError(f"{language}: incomplete shortcut translations")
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
        for module in ("sync_scan_view_catalogs", "sync_quote_catalogs", "sync_link_catalogs", "sync_menu_catalogs"):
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
