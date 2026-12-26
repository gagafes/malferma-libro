#!/usr/bin/env python3
"""Merge the quote action labels into the editable locale catalogs."""
# SPDX-License-Identifier: GPL-3.0-or-later
import sys

MESSAGES=("Go to quote","Edit note and color","Remove quote","Remove quote?","Save quote")
ROWS={
"ru":"Перейти к цитате|Изменить заметку и цвет|Удалить цитату|Удалить цитату?|Сохранить цитату",
"uk":"Перейти до цитати|Змінити нотатку й колір|Видалити цитату|Видалити цитату?|Зберегти цитату",
"de":"Zur Textstelle|Notiz und Farbe bearbeiten|Zitat löschen|Zitat löschen?|Zitat speichern",
"fr":"Aller à la citation|Modifier la note et la couleur|Supprimer la citation|Supprimer la citation ?|Enregistrer la citation",
"es":"Ir a la cita|Editar nota y color|Eliminar cita|¿Eliminar la cita?|Guardar cita",
"it":"Vai alla citazione|Modifica nota e colore|Elimina citazione|Eliminare la citazione?|Salva citazione",
"pt":"Ir para a citação|Editar nota e cor|Eliminar citação|Eliminar a citação?|Guardar citação",
"nl":"Naar citaat|Notitie en kleur wijzigen|Citaat verwijderen|Citaat verwijderen?|Citaat opslaan",
"sv":"Gå till citatet|Ändra anteckning och färg|Ta bort citat|Ta bort citatet?|Spara citat",
"pl":"Przejdź do cytatu|Edytuj notatkę i kolor|Usuń cytat|Usunąć cytat?|Zapisz cytat",
"cs":"Přejít na citát|Upravit poznámku a barvu|Odstranit citát|Odstranit citát?|Uložit citát",
"sk":"Prejsť na citát|Upraviť poznámku a farbu|Odstrániť citát|Odstrániť citát?|Uložiť citát",
"sl":"Pojdi na navedek|Uredi opombo in barvo|Odstrani navedek|Odstranim navedek?|Shrani navedek",
"hr":"Idi na citat|Uredi napomenu i boju|Izbriši citat|Izbrisati citat?|Spremi citat",
"sr":"Иди на цитат|Уреди белешку и боју|Избриши цитат|Избрисати цитат?|Сачувај цитат",
"bg":"Към цитата|Редактирай бележката и цвета|Изтрий цитата|Да се изтрие цитатът?|Запази цитата",
"ro":"Mergi la citat|Editează nota și culoarea|Șterge citatul|Ștergi citatul?|Salvează citatul",
"ca":"Ves a la citació|Edita la nota i el color|Suprimeix la citació|Suprimir la citació?|Desa la citació",
"lt":"Pereiti prie citatos|Keisti pastabą ir spalvą|Pašalinti citatą|Pašalinti citatą?|Išsaugoti citatą",
"lv":"Pāriet uz citātu|Rediģēt piezīmi un krāsu|Dzēst citātu|Dzēst citātu?|Saglabāt citātu",
"et":"Mine tsitaadi juurde|Muuda märkust ja värvi|Eemalda tsitaat|Eemaldada tsitaat?|Salvesta tsitaat",
"tr":"Alıntıya git|Notu ve rengi düzenle|Alıntıyı sil|Alıntı silinsin mi?|Alıntıyı kaydet",
"sq":"Shko te citati|Ndrysho shënimin dhe ngjyrën|Fshi citatin|Të fshihet citati?|Ruaj citatin",
"ar":"الانتقال إلى الاقتباس|تعديل الملاحظة واللون|حذف الاقتباس|حذف الاقتباس؟|حفظ الاقتباس",
"he":"מעבר לציטוט|עריכת הערה וצבע|מחיקת ציטוט|למחוק את הציטוט?|שמירת ציטוט",
"fa":"رفتن به نقل‌قول|ویرایش یادداشت و رنگ|حذف نقل‌قول|نقل‌قول حذف شود؟|ذخیرهٔ نقل‌قول",
"am":"ወደ ጥቅሱ ሂድ|ማስታወሻና ቀለም አርትዕ|ጥቅሱን አስወግድ|ጥቅሱን ማስወገድ?|ጥቅሱን አስቀምጥ",
"ja":"引用箇所へ移動|メモと色を編集|引用を削除|引用を削除しますか？|引用を保存",
"zh":"转到引文|编辑笔记和颜色|删除引文|删除此引文？|保存引文",
"ko":"인용 위치로 이동|메모와 색상 편집|인용 삭제|인용을 삭제할까요?|인용 저장",
}


def translations_for(language):
    values=ROWS[language].split("|")
    if len(values)!=len(MESSAGES):
        raise ValueError(f"{language}: incomplete quote translations")
    return dict(zip(MESSAGES,values))


def main():
    import translations
    sys.argv=[sys.argv[0],"--extract"]
    if translations.main()!=0:
        return 1
    refs=translations.source_messages()
    for path in sorted(translations.PO_DIR.glob("*.po")):
        messages=translations_for(path.stem)
        try:
            from sync_scan_view_catalogs import translations_for as scan_messages
        except ImportError:
            pass
        else:
            messages=scan_messages(path.stem) | messages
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
