#!/usr/bin/env python3
"""Merge the Smart Scans messages into the authoritative editable PO catalogs.

Run from the source checkout after applying the Smart Scans patch.
SPDX-License-Identifier: GPL-3.0-or-later
"""
import sys

_MESSAGES = ("Scanned books","Show original page","Original","Manual","Page margins","All pages",
             "Odd pages","Even pages","Apply to","Left","Top","Right","Bottom","Split scanned spread",
             "Fold position, %","Right to left","Brightness adjustment, %","Reset","Too many individual page settings")
_ROWS = {
"ru":"Сканированные книги|Показать оригинал|Оригинал|Вручную|Поля страницы|Все страницы|Нечётные страницы|Чётные страницы|Применить к|Слева|Сверху|Справа|Снизу|Разделить скан разворота|Положение сгиба, %|Справа налево|Коррекция яркости, %|Сбросить|Слишком много индивидуальных рамок страниц",
"uk":"Скановані книги|Показати оригінал|Оригінал|Вручну|Поля сторінки|Усі сторінки|Непарні сторінки|Парні сторінки|Застосувати до|Ліворуч|Зверху|Праворуч|Знизу|Розділити скан розвороту|Положення згину, %|Справа наліво|Корекція яскравості, %|Скинути|Забагато індивідуальних рамок сторінок",
"de":"Gescannte Bücher|Originalseite anzeigen|Original|Manuell|Seitenränder|Alle Seiten|Ungerade Seiten|Gerade Seiten|Anwenden auf|Links|Oben|Rechts|Unten|Gescannte Doppelseite teilen|Falzposition, %|Von rechts nach links|Helligkeitskorrektur, %|Zurücksetzen|Zu viele individuelle Seiteneinstellungen",
"fr":"Livres numérisés|Afficher la page originale|Original|Manuel|Marges de page|Toutes les pages|Pages impaires|Pages paires|Appliquer à|Gauche|Haut|Droite|Bas|Séparer la double page numérisée|Position du pli, %|De droite à gauche|Correction de luminosité, %|Réinitialiser|Trop de réglages de pages individuels",
"es":"Libros escaneados|Mostrar página original|Original|Manual|Márgenes de página|Todas las páginas|Páginas impares|Páginas pares|Aplicar a|Izquierda|Superior|Derecha|Inferior|Dividir doble página escaneada|Posición del pliegue, %|De derecha a izquierda|Ajuste de brillo, %|Restablecer|Demasiados ajustes de página individuales",
"it":"Libri digitalizzati|Mostra pagina originale|Originale|Manuale|Margini della pagina|Tutte le pagine|Pagine dispari|Pagine pari|Applica a|Sinistra|Alto|Destra|Basso|Dividi scansione a doppia pagina|Posizione della piega, %|Da destra a sinistra|Regolazione luminosità, %|Ripristina|Troppe impostazioni di pagina individuali",
"pt":"Livros digitalizados|Mostrar página original|Original|Manual|Margens da página|Todas as páginas|Páginas ímpares|Páginas pares|Aplicar a|Esquerda|Superior|Direita|Inferior|Dividir página dupla digitalizada|Posição da dobra, %|Da direita para a esquerda|Ajuste de brilho, %|Repor|Demasiadas definições de páginas individuais",
"nl":"Gescande boeken|Originele pagina tonen|Origineel|Handmatig|Paginamarges|Alle pagina’s|Oneven pagina’s|Even pagina’s|Toepassen op|Links|Boven|Rechts|Onder|Gescande dubbele pagina splitsen|Vouwpositie, %|Van rechts naar links|Helderheidscorrectie, %|Herstellen|Te veel individuele pagina-instellingen",
"sv":"Skannade böcker|Visa originalsidan|Original|Manuellt|Sidmarginaler|Alla sidor|Udda sidor|Jämna sidor|Tillämpa på|Vänster|Överkant|Höger|Underkant|Dela skannat uppslag|Vikningsposition, %|Höger till vänster|Justering av ljusstyrka, %|Återställ|För många individuella sidinställningar",
"pl":"Zeskanowane książki|Pokaż oryginalną stronę|Oryginał|Ręcznie|Marginesy strony|Wszystkie strony|Strony nieparzyste|Strony parzyste|Zastosuj do|Lewy|Górny|Prawy|Dolny|Podziel skan rozkładówki|Położenie zgięcia, %|Od prawej do lewej|Korekta jasności, %|Resetuj|Za dużo indywidualnych ustawień stron",
"cs":"Naskenované knihy|Zobrazit původní stránku|Originál|Ručně|Okraje stránky|Všechny stránky|Liché stránky|Sudé stránky|Použít na|Vlevo|Nahoře|Vpravo|Dole|Rozdělit naskenovanou dvojstranu|Poloha přehybu, %|Zprava doleva|Korekce jasu, %|Obnovit|Příliš mnoho individuálních nastavení stránek",
"sk":"Naskenované knihy|Zobraziť pôvodnú stranu|Originál|Ručne|Okraje strany|Všetky strany|Nepárne strany|Párne strany|Použiť na|Vľavo|Hore|Vpravo|Dole|Rozdeliť naskenovanú dvojstranu|Poloha prehybu, %|Sprava doľava|Korekcia jasu, %|Obnoviť|Príliš veľa individuálnych nastavení strán",
"sl":"Optično prebrane knjige|Pokaži izvirno stran|Izvirnik|Ročno|Robovi strani|Vse strani|Lihe strani|Sode strani|Uporabi za|Levo|Zgoraj|Desno|Spodaj|Razdeli optično prebrano dvojno stran|Položaj pregiba, %|Od desne proti levi|Prilagoditev svetlosti, %|Ponastavi|Preveč posameznih nastavitev strani",
"hr":"Skenirane knjige|Prikaži izvornu stranicu|Izvornik|Ručno|Margine stranice|Sve stranice|Neparne stranice|Parne stranice|Primijeni na|Lijevo|Gore|Desno|Dolje|Podijeli skeniranu dvostranu|Položaj pregiba, %|Zdesna nalijevo|Korekcija svjetline, %|Vrati|Previše pojedinačnih postavki stranica",
"sr":"Скениране књиге|Прикажи изворну страницу|Изворник|Ручно|Маргине странице|Све странице|Непарне странице|Парне странице|Примени на|Лево|Горе|Десно|Доле|Подели скенирану двострану|Положај прегиба, %|Здесна налево|Корекција осветљености, %|Врати|Превише појединачних подешавања страница",
"bg":"Сканирани книги|Покажи оригиналната страница|Оригинал|Ръчно|Полета на страницата|Всички страници|Нечетни страници|Четни страници|Приложи към|Ляво|Горе|Дясно|Долу|Раздели сканираната двойна страница|Позиция на сгъвката, %|Отдясно наляво|Корекция на яркостта, %|Нулирай|Твърде много индивидуални настройки на страници",
"ro":"Cărți scanate|Afișează pagina originală|Original|Manual|Margini pagină|Toate paginile|Pagini impare|Pagini pare|Aplică la|Stânga|Sus|Dreapta|Jos|Separă paginile duble scanate|Poziția pliului, %|De la dreapta la stânga|Ajustare luminozitate, %|Resetează|Prea multe setări individuale de pagină",
"ca":"Llibres escanejats|Mostra la pàgina original|Original|Manual|Marges de pàgina|Totes les pàgines|Pàgines senars|Pàgines parelles|Aplica a|Esquerra|Superior|Dreta|Inferior|Divideix la doble pàgina escanejada|Posició del plec, %|De dreta a esquerra|Ajust de brillantor, %|Restableix|Massa configuracions de pàgina individuals",
"lt":"Nuskaitytos knygos|Rodyti originalų puslapį|Originalas|Rankiniu būdu|Puslapio paraštės|Visi puslapiai|Nelyginiai puslapiai|Lyginiai puslapiai|Taikyti|Kairė|Viršus|Dešinė|Apačia|Padalyti nuskaitytą atvartą|Lenkimo vieta, %|Iš dešinės į kairę|Ryškumo korekcija, %|Atkurti|Per daug atskirų puslapių nustatymų",
"lv":"Skenētās grāmatas|Rādīt oriģinālo lapu|Oriģināls|Manuāli|Lapas piemales|Visas lapas|Nepāra lapas|Pāra lapas|Piemērot|Kreisā|Augšā|Labā|Apakšā|Sadalīt skenētu atvērumu|Locījuma vieta, %|No labās uz kreiso|Spilgtuma korekcija, %|Atiestatīt|Pārāk daudz individuālu lapu iestatījumu",
"et":"Skannitud raamatud|Kuva originaalleht|Originaal|Käsitsi|Lehe veerised|Kõik lehed|Paaritud lehed|Paarislehed|Rakenda|Vasak|Ülemine|Parem|Alumine|Jaga skannitud paarisleht|Murdejoone asukoht, %|Paremalt vasakule|Heleduse korrektsioon, %|Lähtesta|Liiga palju üksikute lehtede seadeid",
"tr":"Taranmış kitaplar|Özgün sayfayı göster|Özgün|Elle|Sayfa kenar boşlukları|Tüm sayfalar|Tek sayfalar|Çift sayfalar|Uygula|Sol|Üst|Sağ|Alt|Taranmış çift sayfayı böl|Kat yeri, %|Sağdan sola|Parlaklık ayarı, %|Sıfırla|Çok fazla sayfaya özel ayar",
"sq":"Libra të skanuar|Shfaq faqen origjinale|Origjinali|Me dorë|Kufijtë e faqes|Të gjitha faqet|Faqet teke|Faqet çifte|Zbato te|Majtas|Sipër|Djathtas|Poshtë|Ndaj faqen e dyfishtë të skanuar|Pozicioni i palosjes, %|Nga e djathta në të majtë|Rregullimi i ndriçimit, %|Rivendos|Shumë cilësime individuale të faqeve",
"ar":"الكتب الممسوحة ضوئيًا|عرض الصفحة الأصلية|الأصل|يدوي|هوامش الصفحة|كل الصفحات|الصفحات الفردية|الصفحات الزوجية|تطبيق على|يسار|أعلى|يمين|أسفل|تقسيم صفحتين ممسوحتين ضوئيًا|موضع الطي، ٪|من اليمين إلى اليسار|ضبط السطوع، ٪|إعادة ضبط|عدد كبير جدًا من إعدادات الصفحات الفردية",
"he":"ספרים סרוקים|הצגת העמוד המקורי|מקור|ידני|שולי עמוד|כל העמודים|עמודים אי־זוגיים|עמודים זוגיים|החלה על|שמאל|למעלה|ימין|למטה|פיצול כפולת עמודים סרוקה|מיקום הקפל, %|מימין לשמאל|תיקון בהירות, %|איפוס|יותר מדי הגדרות עמודים נפרדות",
"fa":"کتاب‌های اسکن‌شده|نمایش صفحهٔ اصلی|اصل|دستی|حاشیه‌های صفحه|همهٔ صفحات|صفحات فرد|صفحات زوج|اعمال به|چپ|بالا|راست|پایین|جداسازی دو صفحهٔ اسکن‌شده|محل تاخوردگی، ٪|از راست به چپ|تنظیم روشنایی، ٪|بازنشانی|تنظیمات جداگانهٔ صفحات بیش از حد زیاد است",
"am":"የተቃኙ መጻሕፍት|ዋናውን ገጽ አሳይ|ዋና|በእጅ|የገጽ ህዳጎች|ሁሉም ገጾች|ነጠላ ቁጥር ገጾች|ጥንድ ቁጥር ገጾች|ተግብር|ግራ|ላይ|ቀኝ|ታች|የተቃኘ ድርብ ገጽ ክፈል|የእጥፋት ቦታ፣ %|ከቀኝ ወደ ግራ|የብሩህነት ማስተካከያ፣ %|ዳግም አስጀምር|በጣም ብዙ የተናጠል ገጽ ቅንብሮች",
"ja":"スキャン書籍|原稿ページを表示|原稿|手動|ページ余白|すべてのページ|奇数ページ|偶数ページ|適用先|左|上|右|下|スキャン見開きを分割|折り目の位置、%|右から左へ|明るさ補正、%|リセット|個別ページ設定が多すぎます",
"zh":"扫描书籍|显示原始页面|原始|手动|页面边距|所有页面|奇数页|偶数页|应用到|左|上|右|下|拆分扫描跨页|折缝位置，%|从右向左|亮度调整，%|重置|单独页面设置过多",
"ko":"스캔한 책|원본 페이지 표시|원본|수동|페이지 여백|모든 페이지|홀수 페이지|짝수 페이지|적용 대상|왼쪽|위쪽|오른쪽|아래쪽|스캔 펼침면 분할|접힌 부분 위치, %|오른쪽에서 왼쪽으로|밝기 조정, %|초기화|개별 페이지 설정이 너무 많습니다",
}


def translations_for(language):
    values=_ROWS[language].split("|")
    if len(values)!=len(_MESSAGES):
        raise ValueError(f"{language}: incomplete Smart Scans translations")
    return dict(zip(_MESSAGES,values))


def main():
    import translations
    sys.argv=[sys.argv[0],"--extract"]
    if translations.main()!=0:
        return 1
    refs=translations.source_messages()
    for path in sorted(translations.PO_DIR.glob("*.po")):
        messages=translations_for(path.stem)
        entries=translations.read_po(path)
        for entry in entries:
            if entry.msgid in messages and not entry.obsolete and not entry.translations.get(0):
                entry.translations={0:messages[entry.msgid]}
                entry.fuzzy=False
        translations.write_po(path,entries,refs)
    for action in ("--compile","--check"):
        sys.argv=[sys.argv[0],action]
        if translations.main()!=0:
            return 1
    return 0


if __name__=="__main__":
    raise SystemExit(main())
