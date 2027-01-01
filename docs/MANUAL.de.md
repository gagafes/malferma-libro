# Malferma Libro — Benutzerhandbuch

Ein E-Book-Reader für Linux mit GTK 4 und libadwaita. Das DEB-Paket ist
für Debian 13 und Ubuntu 24.04 bestimmt, das RPM-Paket für Fedora 45.
Für Arch Linux und Manjaro gibt es ein Paket im Format .pkg.tar.zst, für Nura Linux edge auf ARM64 ein natives .apk für apk-tools 3. Für Systeme mit glibc stehen AppImage und .run für x86_64 und aarch64 bereit.

Dieses vollständige deutsche Handbuch wird mit der Anwendung geliefert und
ist ohne Internetverbindung verfügbar. Öffnen Sie es im Hauptmenü, standardmäßig mit F1
oder ausdrücklich auf Deutsch mit `malferma-libro --manual=de`.

Vollständige Handbücher stehen auf Russisch, Englisch, Deutsch und Ukrainisch
bereit. Im Handbuchfenster ist „Oberflächensprache“ standardmäßig ausgewählt.
Dabei folgt das Handbuch der aktuellen Oberflächensprache sofort;
für andere Oberflächensprachen wird Englisch verwendet. Im selben Menü
können Sie eine der vier Handbuchsprachen ausdrücklich wählen.
Im Terminal wählt `malferma-libro --manual` die Sprache automatisch anhand
der Sprachumgebung. Mit `--manual=ru`, `--manual=en`, `--manual=de` oder
`--manual=uk` lässt sie sich ausdrücklich festlegen.

Die Tastenkürzel in diesem Handbuch beziehen sich auf das Standardprofil.
Wenn Sie eigene Kombinationen festgelegt haben, zeigt „Tastenkombinationen“
im Hauptmenü die aktuell wirksamen Kürzel.

## Neu in 0.10.0

- **Konvertierung.** Öffnen Sie den Konverter über die Werkzeugleiste oder die Bibliothek. Ziehen Sie Bücher in die Warteschlange, vergleichen Sie die Vorschau mit dem Original und prüfen Sie das ganze Buch. Wählen Sie zum Export einen Ordner außerhalb der Bibliothek.
- **Fußnoten und Verlauf.** Ein Klick auf eine Fußnotennummer öffnet die Anmerkung direkt am Text. Das automatische Scrollen pausiert. Das Uhrsymbol unten öffnet bis zu 128 gespeicherte Lesestellen pro Buch.
- **Darstellung.** Ctrl+Shift+D wechselt zwischen fünf Modi. Die Profile Tag, Abend und Nacht lassen sich bearbeiten. Wählen Sie einen Lesestil für alle Textbücher oder nur für das aktuelle Buch.
- **Doppelseiten.** F8 startet oder pausiert das automatische Scrollen. Ändern Sie die Geschwindigkeit mit + und − neben der Zahl.

## Erster Start und Öffnen von Büchern

Starten Sie Malferma Libro über das Anwendungsmenü oder mit `malferma-libro`.
Klicken Sie in der oberen Leiste auf die Schaltfläche zum Öffnen von Büchern
oder drücken Sie Ctrl+O. Sie können mehrere Dateien gleichzeitig auswählen.
Unterstützt werden EPUB, MOBI, FB2, FB2.ZIP, TXT, HTML/XHTML, Markdown, PDF, DjVu
und CBZ. HTML-Dateien dürfen auf .html, .htm oder .xhtml enden,
Markdown-Dateien auf .md oder .markdown und DjVu-Dateien auch auf .djv.
Die Dateiauswahl verwendet das Systemportal. Falls dieses
nicht verfügbar ist, öffnet die Anwendung den GTK-Dateidialog.

HTML/XHTML und Markdown werden als Text eingelesen. Markdown verwendet
CommonMark mit einfacher Darstellung von Pipe-Tabellen, und Fußnoten wie `[^1]`.
Die Anwendung führt keine Skripte aus und
lädt keine verknüpften Webseiten, Bilder oder anderen externen Ressourcen.
CBZ ist ein ZIP-Archiv mit Bildseiten. Seine Seiten werden bei Bedarf
angezeigt; sie erhalten keine automatische Texterkennung.

Bücher werden in Ihre persönliche Bibliothek kopiert. Sie können die
Originaldatei nach dem Import verschieben und die gespeicherte Kopie
weiterlesen. Ein erneuter Import identischer Dateiinhalte erzeugt keinen
zweiten Eintrag: Die Anwendung bietet an, das bereits gespeicherte Buch mit
seinen bisherigen Lesezeichen und seiner Leseposition zu öffnen. Wenn Sie
mehrere Bücher öffnen, werden alle der Bibliothek hinzugefügt. Die anderen
Bücher erreichen Sie anschließend im Bereich „Meine Bücher“.

Titelbilder werden automatisch aus eingebetteten Bildern in EPUB und FB2,
aus der ersten geeigneten unter den ersten 32 Bildseiten eines CBZ oder aus den von einem
OPDS-Katalog angegebenen Bildadressen übernommen.
Vorschaubilder werden im Hintergrund aufbereitet und lokal zwischengespeichert.
Die Anwendung fragt keine externen Titelbild-Suchdienste anhand von ISBN
oder Buchtitel ab. Fehlende oder ungeeignete Titelbilder verhindern weder
das Öffnen noch das Lesen des Buches.

Vorschaubilder erscheinen in der Bibliothek und auf der Karte zum Weiterlesen.
In OPDS-Katalogen werden Bilder für Zeilen angefordert, die im sichtbaren
Teil der Liste liegen; bereits gespeicherte Titelbilder werden aus dem Cache
verwendet. Ohne verfügbares Titelbild erscheint ein gewöhnliches Buchsymbol.
Fehlgeschlagene Bildabrufe werden für die laufende Sitzung vermerkt und nicht
in einer Schleife wiederholt. Nach einem Neustart und dem Öffnen des Katalogs
ist ein neuer Versuch möglich.

Beispiele für den Start im Terminal:

```sh
malferma-libro
malferma-libro "Buch mit Leerzeichen.epub" "Ein weiteres Buch.fb2"
malferma-libro -- -buch.txt
```

Anführungszeichen fassen einen Dateinamen mit Leerzeichen zu einem Argument
zusammen. Nach `--` gelten alle Argumente als Dateinamen. Eine Datei namens
`--version` löst dort beispielsweise keine Versionsausgabe aus. Der einzige
Startbefehl lautet `malferma-libro`.

## Das Hauptfenster

Die obere Leiste enthält das Öffnen von Büchern, die
Suche, den Vollbildmodus und das Hauptmenü. Im Lesebereich kommen
Inhaltsverzeichnis, Vor- und Zurücknavigation, Lesezeichen und
weitere Seitenwerkzeuge hinzu. Das kompakte Menü „Barrierefreiheit“ in der
oberen Leiste bietet wichtige Lesehilfen. Wenn Sie den Mauszeiger auf
einer Schaltfläche ruhen lassen, erscheint ein Hinweis. Befehle, die im
aktuellen Bereich nicht verfügbar sind, werden deaktiviert oder ausgeblendet.

Zusammengehörige Befehle sind gruppiert: Öffnen und Navigation befinden sich
links, Suche und Buchwerkzeuge näher an der Mitte. Designauswahl und
Vollbildmodus liegen nebeneinander, Barrierefreiheit und Hauptmenü am Rand.
Ein einziges Paar zum Vor- und Zurückblättern bleibt bei jeder Fensterbreite
in der Leiste. Das Inhaltsverzeichnis ist die einzige Kapitelliste. Die drei
Größenbefehle stehen im Menü „Barrierefreiheit“; ein zweites Größenmenü
entfällt. Die Seitenwerkzeuge erscheinen nur für PDF, DjVu und CBZ.
Tastenkombinationen und Mausgesten bleiben verfügbar.

Im ersten Abschnitt des Hauptmenüs öffnen Sie diese Bereiche:

- „Meine Bücher“ — importierte Bücher sowie die Suche nach Titel und Autor.
- „Lesen“ — das geöffnete Buch und die gespeicherte Leseposition.
- „Online-Bibliotheken“ — OPDS-Kataloge und das Herunterladen von Büchern.

Die Standardkürzel dafür sind Ctrl+1, Ctrl+2 und Ctrl+3. Die Schrift der Oberfläche
ist 15 % größer als die Systemschrift und folgt ihrer Schriftfamilie und
der Desktopskalierung. Die Buchschriftgröße wird getrennt eingestellt.

Das Fenster hat einen schmalen Rand und einen dezenten Schatten. Im maximierten
Fenster und im Vollbildmodus wird der äußere Rand ausgeblendet. Die Fenstergröße
lässt sich weiterhin durch Ziehen an den Rändern ändern; im Kontrastmodus bleibt
die Kontur deutlich sichtbar.

In der Mitte der Titelleiste stehen Buchtitel und Autor. Die untere Leiste
enthält den Seitenschieber, die Seitenanzeige, den prozentualen Lesefortschritt
und die Vorlesesteuerung. Statusmeldungen erscheinen kurz über dem Fensterinhalt.

In schmalen Fenstern stehen Titel und Autor zwischen den Schaltflächen für Navigation und Leseeinstellungen. Zeigen Sie mit der Maus auf einen gekürzten Titel, um ihn vollständig zu lesen. Bei wenig Platz zeigt die untere Leiste die Kurzform „12–13 / 320“. Der vollständige Text bleibt als Kurzinfo und für Screenreader verfügbar.

## Weiterlesen und Ordnung in der Bibliothek

Ziehen Sie ein oder mehrere Bücher aus dem Dateimanager in „Meine Bücher“. Die Anwendung speichert eigene Kopien und lässt die Bibliothek geöffnet. Dieselbe Datei wird nur einmal hinzugefügt. FB2.ZIP gilt als Buch.

„Meine Bücher“ zeigt in einem breiten Fenster zwei Spalten und in einem
schmalen Fenster eine. Öffnen Sie ein Buch, um an der gespeicherten Stelle
weiterzulesen. Die Karte „Weiterlesen“ erscheint in der ungefilterten
Bibliothek, wenn das zuletzt geöffnete Buch weiter unten in der Liste steht.

Beim Start öffnet sich das letzte Buch an der gespeicherten Stelle. Um mit
der Bibliothek zu beginnen, deaktivieren Sie „Beim Start das letzte Buch öffnen“
in den Einstellungen. Über „Lesen“ gelangen Sie weiterhin zum letzten Buch.
Wurde noch kein Buch geöffnet, erscheint die Bibliothek. Ein ausdrücklich
ausgewähltes Buch hat Vorrang.

Filter und Sortierung befinden sich im aufklappbaren Menü der oberen
Bibliotheksleiste. Sie können alle Bücher oder die Status „Nicht begonnen“,
„Wird gelesen“ und „Gelesen“ anzeigen. Sortieren Sie nach „Zuletzt geöffnet“,
„Zuletzt hinzugefügt“, Autor oder Titel. „Zuletzt hinzugefügt“ zeigt neue
Importe zuerst, auch wenn sie noch nicht geöffnet wurden. Die Bibliothekssuche
berücksichtigt Titel, Autor und Format.

Im Menü neben einem Buch können Sie seinen Lesestatus ändern oder
„Buch löschen“ wählen. Nach der Bestätigung werden die Bibliothekskopie,
Lesezeichen und Leseposition gelöscht. Die Originaldatei bleibt erhalten.
Beim ersten Öffnen wird aus „Nicht begonnen“ der Status „Wird gelesen“.
Die Prozentangabe gibt die gespeicherte Position wieder. „Gelesen“ wird
manuell gesetzt: Das Erreichen des Buchendes ändert diesen Status nicht
automatisch.

## Lesen, Inhaltsverzeichnis und Suche

Mit − und + in der Leseleiste ändern Sie die Schriftgröße. In den Seiteneinstellungen können Sie den Erstzeileneinzug in Pixeln festlegen und Blocksatz aktivieren. Bei Büchern mit Leserichtung von rechts nach links erscheint das Inhaltsverzeichnis rechts.

Markdown-Überschriften bilden das Inhaltsverzeichnis. Mit [TOC] als eigenem Absatz öffnen Sie das Inhaltsverzeichnis aus dem Text. Wenn Sie bei der Suche diakritische Zeichen ignorieren, findet cafe auch café.

Wählen Sie ein Buch in der Bibliothek. Die Anwendung stellt Kapitel und
Leseposition wieder her. Die Position wird beim Lesen, beim Wechseln und
beim Schließen des Fensters automatisch gespeichert. EPUB, MOBI, FB2, TXT,
HTML/XHTML und Markdown werden als Text gelesen; PDF, DjVu und CBZ werden
nach Dokumentseiten durchblättert.
← / → und Alt+← / Alt+→ wechseln zum vorherigen oder
nächsten Kapitel beziehungsweise zur vorherigen oder nächsten Seite.
Über den Anfang oder das Ende des Buches hinaus wird nicht gewechselt.

Wählen Sie zwischen Buchanfang und Buchende „Gehe zu Seite“. Geben Sie die Seitenzahl aus der unteren Leiste ein und drücken Sie die Eingabetaste. Die Taste zwischen − und + stellt die Schriftgröße 20 oder den Zoom von 100 % wieder her. Die Vorlesefunktion erscheint auf PDF- und DjVu-Seiten mit Text und bleibt bei CBZ ausgeblendet.

Klicken Sie auf den Seitenschieber in der unteren Leiste oder ziehen Sie
ihn, um zu einer Seite zu springen. Daneben zeigt die Seitenanzeige die
Position im gesamten Buch. Sie wird beim Scrollen mit Maus oder Tastatur und beim Wechseln über
Inhaltsverzeichnis, Suche oder Lesezeichen aktualisiert. Umfasst der sichtbare
Text mehrere Referenzseiten, erscheint ein Bereich wie „Seiten 12–13 von 640“.

EPUB, MOBI, FB2, TXT, HTML/XHTML und Markdown verwenden durchgehende Referenzseiten:
Eine Seite umfasst 1800 Unicode-Zeichen einschließlich Leerzeichen und
Zeilenumbrüchen. Die Kapiteltexte werden unmittelbar hintereinander gezählt,
ohne leere Seiten oder Auffüllen am Kapitelende. Ein neues Kapitel kann auf
derselben Seite weitergehen. Schrift, Zeilenabstand und Fenstergröße ändern
weder die Seitennummern noch die Gesamtseitenzahl; der sichtbare Bereich kann
sich dabei ändern. Die Zahlen entsprechen keiner bestimmten Druckausgabe.
Der Hinweis zur Anzeige lautet „Referenzseiten des gesamten Buches“.

PDF und DjVu behalten ihre ursprünglichen Dokumentseiten; bei CBZ entspricht
jede berücksichtigte Bilddatei einer Seite. Ihre Nummerierung bleibt beim
Zoomen und beim Scrollen innerhalb des Bildes unverändert.

Öffnen Sie das Inhaltsverzeichnis über seine Schaltfläche in der oberen
Leiste oder mit F9. Wählen Sie den gewünschten Eintrag zum Wechseln.
In schmalen Fenstern legt sich die Seitenleiste über das Buch; dieselbe
Schaltfläche schließt sie wieder. In breiten Fenstern belegt sie nur einen
schmalen Bereich neben der Seite.

Die Seitenleiste erhält die Hierarchie von Kapiteln und Unterabschnitten;
Anmerkungen werden getrennt gruppiert. Ein EPUB-Inhaltsverzeichniseintrag
kann auf eine bestimmte Überschrift innerhalb eines Kapitels verweisen.
Bei seiner Auswahl wird zu dieser Stelle gescrollt, statt nur der Anfang
der Datei geöffnet. FB2-Anmerkungen bleiben erhalten und sind über das
Inhaltsverzeichnis erreichbar.

HTML/XHTML- und Markdown-Dateien werden jeweils als ein Textkapitel
eingelesen. Ihre Überschriften bilden ein hierarchisches Inhaltsverzeichnis;
die Einträge führen zur jeweiligen Stelle innerhalb dieses Kapitels.

Ctrl+F öffnet die Suche für den aktuellen Bereich:

- In der Bibliothek filtert sie Bücher nach Titel, Autor und Format.
- Beim Lesen durchsucht sie das gesamte Buch, einschließlich noch nicht
  geöffneter Kapitel. Die Ergebnisse zeigen Kapiteltitel und einen kurzen
  Textauszug.
- Bei PDF und DjVu werden die Textebenen der Seiten nacheinander durchsucht.
  Dafür werden keine Bilder sämtlicher Seiten erzeugt, und es findet keine
  Texterkennung per OCR statt. Ein Treffer wird im Bereich für den
  Seitentext angezeigt; er markiert keine Bildregion im Scan.
- CBZ-Bildseiten enthalten für die Anwendung keinen Text. Wortsuche und
  Vorlesen stehen dafür nicht zur Verfügung; OCR ist für ausgewählte Bereiche möglich.
- Die Katalogsuche nutzt eine kompatible OPDS-Suchvorlage oder filtert
  eine vollständige Bücherliste ohne Unterkataloge oder Folgeseiten.

Suche und zusätzliche Werkzeuge werden nur bei Bedarf geöffnet. Sie
verkleinern die Höhe des Lesebereichs daher nicht dauerhaft. Escape schließt
ein geöffnetes aufklappbares Menü.

Beim Eingeben des Suchbegriffs wird die Ergebnisliste gefüllt. Die
Leseposition ändert sich dadurch noch nicht. Wählen Sie ein Ergebnis oder
drücken Sie Enter, um zu einem Treffer zu wechseln. Shift+Enter und die
Schaltfläche für den vorherigen Treffer wechseln zurück. Die Schaltflächen
für den nächsten und vorherigen Treffer durchlaufen die Ergebnisse zyklisch.
Daneben befindet sich „Zur Position vor der Suche zurückkehren“: Diese
Schaltfläche stellt Kapitel oder Seite und die Position wieder her, an der
die Suche in diesem Buch begonnen hat.

Die Liste zeigt die ersten 200 Treffer. Gibt es weitere, fordert ein Hinweis
dazu auf, die Suche genauer einzugrenzen. Groß- und Kleinschreibung werden
nicht unterschieden. Auch bei Umwandlungen wie ß → ss werden die
ursprünglichen Zeichen korrekt markiert. Sie können die Suche mit ihrer
Abbruchschaltfläche oder in der Liste der laufenden Vorgänge abbrechen.
Falls der Text einzelner Seiten nicht gelesen werden konnte, weist die
Ergebnisliste darauf hin; verfügbare Treffer anderer Seiten bleiben sichtbar.
Scans ohne Textebene lassen sich betrachten, ihre Bildinhalte aber nicht
nach Wörtern durchsuchen.

## Textgröße und Darstellung

Wählen Sie unter „Design“ das Profil Tag, Abend oder Nacht. Über den Stift neben dem Profil ändern Sie Papierfarbe, Helligkeit, Textkontrast und Zeilenabstand. Mit „Anwenden“ speichern und aktivieren Sie das Profil. Das Abendprofil verwendet zunächst Sepia bei 88 % Helligkeit. Benutzereinstellungen und Standard bleiben verfügbar. Ctrl+Shift+D wechselt zwischen allen fünf Modi.

In der Seitenansicht ragen Satzzeichen am Zeilenrand leicht in den Rand. Einzelne Absatzzeilen am Seitenanfang oder Seitenende werden nach Möglichkeit vermieden. Bei aktiver Silbentrennung erhalten lange russische Wörter zusätzliche Trennstellen.

**Navigationsverlauf.** Nach einem Sprung öffnet die Uhr zwischen den Doppelpfeilen unten links den Verlauf. Mit den Pfeilen oder der Rücktaste und Umschalt+Rücktaste blättern Sie im Verlauf zurück und vor. Bis zu 128 Positionen bleiben pro Buch gespeichert. Sprünge über Verweise, Inhaltsverzeichnis, Lesezeichen, Zitate, Suchergebnisse und Seitenwahl werden erfasst. Normales Blättern und die Fußnotenvorschau ändern den Verlauf nicht. Ein neuer Sprung ersetzt den Vorwärtspfad. Das Löschen betrifft nur den Verlauf des geöffneten Buchs. Leseposition und Lesezeichen bleiben erhalten.

Die einfachen Pfeile wechseln zwischen Fußnoten. Die Schaltfläche dazwischen öffnet die Anmerkungen. Die Schaltflächen lassen sich einzeln ausblenden.

Im Menü „Barrierefreiheit“ der oberen Leseleiste stehen drei Größenbefehle
zur Verfügung: Text verkleinern, Standardgröße wiederherstellen und Text
vergrößern. Die Tastenkürzel lauten Ctrl+−, Ctrl+0 und Ctrl++. Bei Textbüchern beträgt die
Standardgröße 20; in den Einstellungen sind Werte von 12 bis 96 möglich.
Für PDF, DjVu und CBZ ändern dieselben Schaltflächen den Seitenzoom: Der
Standardwert ist 100 %, der verfügbare Bereich reicht von 25 bis 300 %.

Öffnen Sie „Einstellungen“ im Hauptmenü oder drücken Sie Ctrl+,.

- Das Fenster folgt standardmäßig dem Systemthema. Wechseln Sie den Modus über „Design“ in der oberen Leiste.
- Symbolische Icons folgen dem Systemthema.
- Eine neue Bibliothek zeigt weiße Seiten mit einem Hintergrund in Ceratopsian. Beide Farben sind unter „Lesen“ einzeln einstellbar. Mit **Standardfarben wiederherstellen** setzen Sie beide Farben zurück. Die Farbschemata „Wie im System“, „Tag“, „Sepia“ und „Nacht“ stehen ebenfalls zur Verfügung.
- Buchschriftart: Systemschrift, Noto Serif, Noto Sans oder Liberation Serif.
  Mitgelieferte ergänzende Schriftarten helfen bei anderen Schriftsystemen.
- Maximale Textbreite: 480–2400 logische Pixel, standardmäßig 760.
  Bei automatischen Seitenrändern richtet sich die Zeilenbreite nach der
  Schriftart und Schriftgröße, ohne die eingestellte Obergrenze zu überschreiten.
  In breiten Fenstern steht die Textspalte mittig. In schmalen Fenstern wird
  sie an den verfügbaren Platz angepasst.
- Seitenhelligkeit: 30–100 %. Damit wird der Buchinhalt gedämpft, nicht die
  Hintergrundbeleuchtung des Monitors verändert. Andere Fenster und
  Systemeinstellungen bleiben unverändert.

Die Oberflächensprache wechselt unmittelbar nach der Auswahl in den
Einstellungen. Das geöffnete Buch und seine Leseposition bleiben erhalten.
Es stehen 31 Sprachen und Schriftvarianten zur Verfügung, darunter Japanisch, vereinfachtes Chinesisch und Koreanisch. Bei Sprachen,
die von rechts nach links geschrieben werden, wechselt die Richtung der
Bedienelemente. Die Absatzrichtung des Buches richtet sich unabhängig von
der Menüsprache nach seinem Text.

## Vollbildmodus und Monitore

Klicken Sie auf die Vollbildschaltfläche in der oberen Leiste oder drücken
Sie F11. Eine erneute Betätigung stellt das normale Fenster wieder her.
Escape schließt zuerst ein aufklappbares Menü oder bricht eine Mausgeste ab.
Ist beides nicht nötig, beendet die Taste den Vollbildmodus.

In den Buchseiteneinstellungen lässt sich das automatische Ausblenden im Fenstermodus aktivieren. Die Leisten verschwinden beim Verlassen mit dem Mauszeiger sofort. Zeigen Sie auf den oberen oder unteren Fensterrand, um die jeweilige Leiste einzublenden. Tab zeigt beide Leisten an. F10 setzt den Fokus auf die obere Leiste. In den Einstellungen für Buchseiten kann jede Leiste einzeln angeheftet werden.

GTK berücksichtigt die Monitorskalierung. Beim Verschieben zwischen
Bildschirmen mit unterschiedlicher Skalierung bleibt Text in logischen
Einheiten bemessen; PDF-, DjVu- und CBZ-Seiten werden entsprechend der Pixeldichte
neu gerendert. Auf großen Bildschirmen können Sie die Spalte in den
Einstellungen verbreitern oder für angenehmes Lesen schmal lassen.
Globale Variablen wie GDK_SCALE müssen dafür nicht gesetzt werden.

Die Anwendung verarbeitet jeweils nur die angeforderte PDF-, DjVu- oder CBZ-Seite.
Das Raster ist auf 4096 Pixel an der längsten Kante und 12 MiPixels begrenzt.
Auf einem 8K-Bildschirm oder bei hohem Zoom kann das begrenzte Raster
vergrößert dargestellt werden: Die Seitengröße bleibt korrekt, die
Detailauflösung ist jedoch nicht unbegrenzt. Das Originaldokument wird
nicht verändert.

## Navigation mit Mausgesten

Halten Sie im Buchbereich die rechte Maustaste gedrückt und bewegen Sie
die Maus deutlich in horizontaler Richtung:

- Nach links — nächstes Kapitel oder nächste Seite.
- Nach rechts — vorheriges Kapitel oder vorherige Seite.

Der Wechsel erfolgt erst beim Loslassen, einmal pro Geste. Kurze,
überwiegend vertikale oder diagonale Bewegungen blättern nicht um.
Escape bricht die aktuelle Geste ab. Bei eingeschalteten Gesten öffnet ein
kurzer Rechtsklick das Menü zum Kopieren und Auswählen von Text. Wenn
Gesten ausgeschaltet sind, bleibt das übliche Kontextmenü des Textwidgets
erhalten.

Sie können Gesten unter „Lesen“ in den Einstellungen
abschalten. Die Navigationsschaltflächen und Alt+← / Alt+→ funktionieren
unabhängig davon.

## Barrierefreiheit

Öffnen Sie das kompakte Menü „Barrierefreiheit“ über seine Schaltfläche in
der oberen Leiste oder mit Ctrl+Shift+A. Bei kyrillischer Tastaturbelegung
funktioniert auch Ctrl+Shift+Ф. Das Tastenkürzel öffnet das Menü auch bei
ausgeblendeter oberer Leiste.

Das Menü bietet Textgrößenänderung, hohen Kontrast, Fettdruck,
Zeilenabstand und
die Voreinstellung für Menschen mit Sehschwäche. Die entsprechenden
Darstellungseinstellungen bleiben auch im Einstellungsfenster verfügbar.
Die Textgrößenbefehle stehen unter ihrer Beschriftung. Die Bildlaufleiste hat neben dem Inhalt einen eigenen Platz.
Die Menühöhe passt sich dem Fenster an; weiter unten liegende Werkzeuge
erreichen Sie durch Scrollen.

Unter „Barrierefreiheit“ in den Einstellungen finden Sie weiterhin „Hoher Kontrast“,
„Fetter Text“, einen Zeilenabstand von 1,0–2,0 und einen „Modus für Menschen
mit Sehschwäche“. Diese Voreinstellung setzt die Textgröße auf 32, verwendet
Noto Sans und Fettdruck, aktiviert hohen Kontrast und stellt den
Zeilenabstand auf 1,5 sowie die Spaltenbreite auf 1000. Bei geöffneten
PDF-, DjVu- oder CBZ-Dokumenten wird der Zoom auf mindestens 150 % erhöht.
Anschließend können Sie jede Einstellung einzeln ändern.

Schrift- und Zeilenabstandseinstellungen verändern Textbücher und den
extrahierten Seitentext. Sie setzen die Schrift in PDF-/DjVu-Scans nicht
neu. Vergrößern Sie einen Scan stattdessen über den Zoom. Hoher Kontrast
wirkt auf den Text; das Originalbild wird weder in Text umgewandelt noch
per OCR erkannt.
Auch CBZ-Bildseiten werden über den Zoom vergrößert; Schriftwahl und
Zeilenabstand verändern die in den Bildern enthaltenen Buchstaben nicht.

Im kompakten Menü können Sie außerdem die Lupe für den Lesebereich
einschalten und unter „Vergrößerungsfaktor“ einen Wert von 2–4× wählen.
Sie vergrößert einen Ausschnitt des Buchinhalts, ohne Schriftgröße,
Zeilenumbrüche oder das Layout einer PDF-, DjVu- oder CBZ-Seite zu ändern.
Beim Einschalten zeigt sie die Mitte des Lesebereichs vergrößert.
Innerhalb des Lesebereichs folgt sie
dem Mauszeiger; außerhalb davon wird wieder die Mitte vergrößert.
Damit ist sie auch ohne Mausbewegung nutzbar. Die Aktivierung gilt nur
für die laufende Sitzung und wird beim nächsten Start nicht übernommen.

Tab und Shift+Tab verschieben den Fokus zwischen erreichbaren Elementen;
Enter oder die Leertaste aktiviert die ausgewählte Schaltfläche.
Schaltflächen haben Textbezeichnungen für die Barrierefreiheitsfunktionen
von GTK. Die Zusammenarbeit mit einer bestimmten Orca-Konfiguration und
Arbeitsumgebung hängt von der installierten AT-SPI-Infrastruktur ab.
Die Vorlesefunktion mit Piper ersetzt keinen systemweiten Screenreader.

## Vorlesen

Die Vorlesefunktion verwendet ausschließlich Piper und arbeitet lokal,
sobald die Laufzeitumgebung und das gewünschte Sprachmodell installiert
sind. Buchtext wird nicht ins Internet übertragen. Die Modelle gehören
nicht zum Anwendungspaket und werden auf Ihren ausdrücklichen Wunsch
separat heruntergeladen. Der Katalog bietet nur Modelle mit geprüfter
freier Lizenz an.

Installieren Sie Piper in einer eigenen Python-Umgebung im Benutzerkonto,
statt `sudo pip` mit dem systemweiten Python zu verwenden.
Für die Audioausgabe benötigen Sie `paplay` aus `pulseaudio-utils` oder
`aplay` aus `alsa-utils`. Eine übliche Einrichtung mit PulseAudio oder PipeWire:

```sh
sudo apt install python3-venv pulseaudio-utils
piper_env="${XDG_DATA_HOME:-$HOME/.local/share}/malferma-libro/piper"
python3 -m venv "$piper_env"
"$piper_env/bin/python" -m pip install --upgrade "pip>=26.3.1"
"$piper_env/bin/python" -m pip install "piper-tts==1.9.2"
```

Beim üblichen Datenpfad findet die Anwendung diese Umgebung automatisch.
Wenn XDG_DATA_HOME gesetzt ist, muss der Pfad absolut sein.
Mit `PIPER_PYTHON` lässt sich ausdrücklich ein anderer Python-Interpreter
mit installiertem Piper auswählen.
Änderungen an `PIPER_PYTHON` gelten beim nächsten Anwendungsstart.
Sprachmodelle werden ohne Neustart verfügbar.

Unterstützt werden Russisch, Ukrainisch, Englisch, Deutsch, Französisch,
Spanisch, Italienisch und Portugiesisch. Die ausgewählte Sprache benötigt
ein kompatibles installiertes Piper-Modell. Der geprüfte Downloadkatalog
enthält Stimmen für Englisch, Ukrainisch, Deutsch, Französisch, Spanisch
und Italienisch. Für Russisch und Portugiesisch muss derzeit ein lokales
Modell hinzugefügt werden. Die Anwendung bestätigt nicht die Lizenz einer
selbst ausgewählten Datei.

Öffnen Sie „Einstellungen“ → „Vorlesen“ oder wählen Sie über ⚙ in der
unteren Leiste „Piper-Stimmen“. Wählen Sie Sprache und Stimme.
Die Stimmenliste wird nach Sprache gefiltert. Die Auswahl einer bestimmten
Stimme stellt deren Sprache ein; ein Wechsel zu einer unvereinbaren Sprache
setzt die Stimmenwahl auf automatisch zurück. Ein Katalogmodell wird erst
heruntergeladen, wenn Sie die Download-Schaltfläche betätigen. Fortschritt
und Abbruch finden Sie in der Liste laufender Vorgänge; die Stimme ist nach
Abschluss verfügbar. Um eine lokale Stimme hinzuzufügen, verwenden Sie die
entsprechende Schaltfläche und wählen Sie deren `.onnx`-Datei; die passende
`.onnx.json`-Datei muss daneben liegen. Prüfen Sie die Lizenz und Ihre
Nutzungsberechtigung für ein lokales Modell gesondert.

Mit der Hörprobe wird offline ein kurzer Beispieltext mit der gewählten
Stimme vorgelesen. Laufendes Vorlesen eines Buchs wird pausiert und bleibt
pausiert. Die Schaltfläche zur Piper-Installationsanleitung öffnet dieses
Handbuch. Heruntergeladene Modelle liegen unter `voices/` im Datenverzeichnis.

Öffnen Sie mit ⚙ in der unteren Leiste die Vorleseeinstellungen. Wählen Sie dort
die Sprache und ein Sprechtempo von 44–250 %. Dieselben Einstellungen finden Sie auch im
Einstellungsfenster. Die Auswahl
„Anhand des Kapiteltexts erkennen“ versucht, eine dieser acht Sprachen zu
erkennen. Bei kurzem oder mehrdeutigem Text sollten Sie die Sprache
manuell festlegen. Für andere Sprachen wird keine Vorleseunterstützung
zugesagt; dies schränkt weder Oberflächenübersetzungen noch die Anzeige
von Büchern ein.
100 % entspricht dem normalen Tempo des Modells. Die Prozentangabe bestimmt
die relative Synthesegeschwindigkeit; die tatsächliche Wortzahl pro Minute
hängt vom Modell und vom Text ab.

Öffnen Sie ein Buch und drücken Sie 🔊 in der unteren Leiste, um an der
aktuellen Lesestelle mit dem Vorlesen zu beginnen. Während der Wiedergabe
wechselt die Schaltfläche zu ⏸: Drücken Sie sie zum Pausieren und anschließend
🔊 zum Fortsetzen. Die benachbarte Schaltfläche ■ beendet das Vorlesen; sie
ist nur während der Wiedergabe oder einer Pause aktiv. Beim Darüberfahren
zeigt ein Hinweis die Aktion. Mit ⚙ öffnen Sie die Vorleseeinstellungen.

Fehlt Piper oder die benötigte Stimme, bleibt eine Meldung bis zum Schließen
sichtbar. Ihre Schaltfläche führt zur Installationsanleitung oder Stimmenwahl.
Ohne Ihre Aktion wird nichts heruntergeladen.

Umschalt+Leertaste startet, pausiert und setzt das Vorlesen fort, wenn der Fokus
im Lesebereich liegt. Ctrl+Shift+S beendet es. Beim Verlassen des Bereichs
„Lesen“ wird das Vorlesen pausiert; ein manueller Kapitelwechsel beendet es.

Für PDF und DjVu verwendet die Vorlesefunktion die Textebene der aktuellen
Seite. Besteht die Seite nur aus einem Bild, lässt sie sich anzeigen,
aber Textsuche und Vorlesen stehen dafür nicht zur Verfügung.
Eine automatische Texterkennung findet nicht statt.
CBZ besteht aus Bildseiten ohne Textebene; diese Seiten können nicht
vorgelesen oder nach Wörtern durchsucht werden.

## Lesezeichen

Öffnen Sie das Lesezeichenmenü in der oberen Leiste und wählen Sie das
Hinzufügen eines Lesezeichens. Alternativ drücken Sie bei geöffnetem Buch
im Bereich „Lesen“ Ctrl+B. Ein Lesezeichen speichert das aktuelle Kapitel
oder die aktuelle Seite und die Position. Wählen Sie es im selben Menü,
um dorthin zurückzukehren. Bei Textbüchern werden Kapiteltitel und ein
lesbarer Auszug nahe der Lesestelle angezeigt. Bei PDF/DjVu sehen Sie die
Seitennummer, beginnend mit 1, und den ausgewählten Text. Ohne Auswahl wird
der Anfang der Textebene dieser Seite verwendet. Bei einem Scan ohne
Text bleibt die Beschriftung mit der Seitennummer.
Bei CBZ enthält das Lesezeichen die Seitennummer und die Bildlaufposition,
ohne Textauszug. Die gespeicherte Position in PDF, DjVu und CBZ bezieht sich
auf den Bildlauf, nicht auf eine
Zeichennummer im Text.

Die Notizschaltfläche neben einem Lesezeichen öffnet einen Editor für bis
zu 2000 Zeichen. Ein Zähler zeigt die Länge; oberhalb der Grenze ist das
Speichern nicht möglich. Gespeichert wird nur die Notiz dieses
Lesezeichens; leerer Text entfernt die Notiz. Wurde das Lesezeichen
inzwischen gelöscht oder ein anderes Buch geöffnet, wendet der Editor
die Änderungen nicht auf einen anderen Eintrag an. Die Löschschaltfläche
neben dem Lesezeichen entfernt ausschließlich dieses Lesezeichen.

Lesezeichen und letzte Leseposition bleiben lokal gespeichert.
Wenn Sie die Originaldatei nach dem Import löschen, bleiben die
Bibliothekskopie und ihre Lesezeichen erhalten.

## Leselayout

Wählen Sie eine Seite, zwei Seiten oder das automatische Layout. Die Automatik berücksichtigt die verfügbare Breite und Schriftgröße. Der untere Schieberegler springt innerhalb des Buches.

Bei Textbüchern lassen sich Seitenränder, maximale Textbreite und Silbentrennung getrennt einstellen. Die linke und rechte Pfeiltaste blättern die sichtbare Ansicht um; ↑ und ↓ scrollen manuell. Der gemeinsame Schieberegler springt zur gewählten Referenzseite. DRM-freie MOBI-Bücher werden mit libmobi-tools geöffnet.

Bei PDF, DjVu und CBZ wählt der gemeinsame Schieberegler eine Seitenansicht. Im Menü **Buchseite** können Sie die Ansicht an die Breite anpassen, die ganze Seite einpassen und um 90° drehen. Die Schaltfläche in der oberen Leiste dreht das Dokument um 90°. In den Einstellungen für Seitendrehung lassen sich die Drehrichtung der Schaltfläche und der aktuelle Winkel einstellen. Die Seitenanpassung und Drehung werden pro Buch gespeichert. Einzelne Bedienelemente lassen sich in den Einstellungen ausblenden.

Bei PDF, DjVu und CBZ ist fortlaufendes Scrollen im Einzelseitenmodus mit angepasster Breite standardmäßig aktiv. Halten Sie ↑ oder ↓ gedrückt, um fließend über Seitengrenzen hinweg zu scrollen. Die Einstellung finden Sie unter **Seitenlayout**. Die Seitenzahl steht in der unteren Leiste. Die Wahl wird pro Buch gespeichert und bei Doppelseiten oder ganzen Seiten ausgesetzt. Automatisches Scrollen ist auch bei Doppelseiten verfügbar. Sind beide Seiten vollständig sichtbar, bleibt doppelt so viel Zeit wie für eine Seite.

Bei PDF, DjVu und CBZ startet oder pausiert die **Leertaste** im Lesebereich oder **F8** das automatische Scrollen. Ändern Sie die Geschwindigkeit in der unteren Leiste. Am Ende folgt die nächste Seite. Passt die Seite vollständig ins Fenster, ergibt sich die Wartezeit in Sekunden aus der Höhe des Lesebereichs in Pixeln geteilt durch die Geschwindigkeit. Beim manuellen Blättern bleibt der automatische Bildlauf aktiv. Das Mausrad blättert am unteren Rand weiter oder am oberen Rand zum Ende der vorherigen Seite zurück.

Aktivieren Sie unter **Buchseite** den **Nachtmodus**, um hellen Text auf dunklem Hintergrund zu lesen. Die Einstellung gilt unabhängig vom App-Design für jede PDF-, DjVu- oder CBZ-Datei einzeln. Auch die Helligkeit der Bilder auf dem Bildschirm ändert sich. Die Originalfarben bleiben in der Datei, beim Drucken, Exportieren und Kopieren von Ausschnitten sowie bei der Texterkennung erhalten.

In den Buchseiteneinstellungen lassen sich die Seite und ihr Umfeld getrennt einfärben. Die Schaltfläche zum Zurücksetzen stellt die Designfarbe wieder her.

Die Höhe der oberen und unteren Leiste und die Breite der Inhaltsleiste lassen sich in den jeweiligen Einstellungsgruppen festlegen.

## OPDS-Online-Bibliotheken

Klicken Sie auf die Lupe in der oberen Leiste. Lassen Sie in der **Suche** „Alle Kataloge“ ausgewählt oder wählen Sie eine einzelne Quelle. Geben Sie einen Titel oder Autor ein und drücken Sie die Eingabetaste. Ergebnisse erscheinen, sobald die Quellen antworten. Eine vollständige
Bücherliste ohne Folgeseiten oder Unterkataloge lässt sich auch ohne
Suchschnittstelle filtern. Andere Kataloge bleiben durchsuchbar über ihre Rubriken. Mit **Katalog entfernen…** lässt sich ein Katalog auswählen und nach Bestätigung entfernen. Bereits importierte Bücher bleiben in der Bibliothek.

Öffnen Sie **Online-Bibliotheken** über die Schaltfläche links in der oberen Leiste. Die Liste enthält Project Gutenberg, das englischsprachige Wikisource, Unglue.it, ManyBooks, Fireside Folio, Ebooks libres et gratuits, textos.info, Wolne Lektury und Bokselskap. Wählen Sie links einen Katalog aus. Seine
Rubriken und Bücher erscheinen daneben. In einem schmalen Fenster öffnet
die Schaltfläche **Meine OPDS-Kataloge** die Seitenleiste.

Um einen Katalog hinzuzufügen, klicken Sie in den Online-Bibliotheken auf „+“ und geben Sie den Namen und die vollständige URL eines öffentlichen OPDS-1.x- oder OPDS-2.0-Katalogs ein.

Öffnen Sie Katalogbereiche, nutzen Sie eine angebotene Suche und wechseln
Sie mit den Navigationsschaltflächen zwischen Katalogseiten. Wenn mehrere
Formate angeboten werden, wählen Sie das gewünschte aus.
**Zu „Meine Bücher“ hinzufügen** speichert das Buch, ohne den Katalog zu
verlassen. **Herunterladen und lesen** speichert und öffnet es sofort. Das
Buch bleibt in beiden Fällen ohne Verbindung zum Katalog verfügbar.
Direkte Downloads werden für EPUB, MOBI, FB2, TXT, PDF, DjVu, HTML/XHTML,
Markdown und CBZ unterstützt.

**Zurück** stellt die bisherigen Ergebnisse und die Scrollposition ohne
neue Anfrage wieder her. Schlägt ein Download fehl, können Sie ihn erneut
versuchen oder mit **Anderes Format versuchen** ein verfügbares Format
derselben Ausgabe wählen. Das Format wird nicht automatisch gewechselt.

Mit „−“ entfernen Sie einen Katalog aus der Verbindungsliste.
Bereits importierte Bücher bleiben erhalten. Unterstützt werden HTTP
und HTTPS ohne Passwort in der Adresse. Kataloge mit Anmeldung und Bücher mit DRM werden nicht unterstützt.

## Hintergrundvorgänge, Abbrechen und Fehler

Öffnen, Importieren, Herunterladen, die Suche im gesamten Buch und die
Seitenaufbereitung laufen im Hintergrund. Die Schaltfläche „Laufende
Vorgänge“ in der oberen Leiste zeigt aktive Aufgaben, verfügbaren
Fortschritt und Abbruchschaltflächen. Nicht in jeder Phase ist ein
genauer Prozentwert bekannt; teilweise erscheint eine Warteanzeige.

Ein Abbruch verhindert weitere Schritte, sobald dies sicher möglich ist.
Eine bereits laufende Netzwerkanfrage oder ein externer Verarbeitungsschritt
kann später enden. Ein Abbruch unterbricht nicht jeden Systemaufruf sofort.
Bereits importierte Bücher und andere schon gespeicherte Änderungen
bleiben in der Bibliothek. Ein abgebrochenes oder überholtes Ergebnis
soll das aktuell geöffnete Buch nicht wechseln.

Fehlermeldungen erläutern Vorgang und Ursache. Wo möglich startet
„Erneut versuchen“ den Vorgang erneut. Fehlt eine Datei, können Sie
„Buch auswählen…“ verwenden und eine erreichbare Kopie angeben.
Prüfen Sie bei Netzwerkfehlern Verbindung und Katalogadresse, bei
Zugriffsfehlern die Berechtigungen und die Erreichbarkeit des Datenträgers.

## Tastaturbefehle

Um die Tastenbelegung zu ändern, öffnen Sie „Einstellungen“ →
„Tastenkombinationen“. Wählen Sie unter „Modus“ zwischen „Standard“ und
„Benutzerdefiniert“. Das benutzerdefinierte Profil übernimmt alle
Standardbelegungen, die Sie nicht geändert haben.

1. Wählen Sie neben einer Aktion „Tastenkombination ändern“.
2. Drücken Sie im Dialog die neue Tastenkombination. „Deaktivieren“ entfernt
   die Tastenbelegung dieser Aktion; „Standard“ stellt ihre ursprünglichen
   Tasten wieder her.
3. Mit „Speichern“ wird die Änderung sofort wirksam und für spätere Starts
   gespeichert. „Abbrechen“ oder Escape schließt den Dialog ohne Änderungen.

Eine neue Belegung ersetzt auch die bisherigen Varianten der Standardtasten
für die russische Tastaturbelegung. Bereits belegte Kombinationen werden
abgewiesen; dabei werden auch lateinische und kyrillische Zeichen auf
derselben physischen Taste berücksichtigt. Escape, Tab, die üblichen
Bearbeitungsbefehle Ctrl+C/V/X/A/Z/Y, normale Texteingaben und Navigationstasten
ohne Zusatztaste bleiben reserviert. Verwenden Sie Strg (Ctrl), Alt oder eine
Funktionstaste; Kombinationen mit Super werden nicht unterstützt. Die
Leertaste allein ist für automatisches Scrollen und Vorlesen zulässig und wirkt bei Fokus
im Lesebereich.

Ein Wechsel des „Modus“ gilt sofort. Beim Zurückwechseln zu „Standard“ bleibt
das benutzerdefinierte Profil für eine spätere Aktivierung gespeichert.
„Alle Tastenkombinationen zurücksetzen“ löscht dagegen sofort alle eigenen
Belegungen und aktiviert das Standardprofil. Andere Einstellungen bleiben
erhalten. „Tastenkombinationen“ im Hauptmenü zeigt die tatsächlich aktive
Belegung. Die folgende Tabelle beschreibt die Standardtasten; normale
GTK-Befehle wie Escape sind vom Profil unabhängig.

Die folgenden Befehle gelten im Hauptfenster. Offene Dialoge und Eingabefelder
behalten das gewohnte GTK-Verhalten bei. Lesebefehle, einschließlich des
Hinzufügens von Lesezeichen und des Beendens der Vorlesefunktion, erfordern
den aktiven Bereich „Lesen“ und ein geöffnetes Buch. Ctrl entspricht der
Strg-Taste, Shift der Umschalttaste.

| Tastenkürzel | Aktion |
| --- | --- |
| Ctrl+O | Ein oder mehrere Bücher öffnen |
| Ctrl+F | Suche im aktuellen Bereich |
| Ctrl+, | Einstellungen |
| Ctrl+Shift+A | Barrierefreiheit öffnen; bei kyrillischer Belegung auch Ctrl+Shift+Ф |
| Ctrl+Shift+D | Design wechseln |
| Ctrl+1 | Meine Bücher |
| Ctrl+2 | Lesen |
| Ctrl+3 | Online-Bibliotheken |
| Ctrl+B | Lesezeichen im geöffneten Buch hinzufügen |
| Ctrl+− / Ctrl++ | Textgröße oder PDF-/DjVu-/CBZ-Zoom verkleinern / vergrößern |
| Ctrl+0 | Standardtextgröße oder Zoom von 100 % |
| Alt+← / Alt+→ | Vorheriges / nächstes Kapitel oder vorherige / nächste Seitenansicht |
| F9 | Inhaltsverzeichnis ein- oder ausblenden |
| F11 | Vollbildmodus ein- oder ausschalten |
| F10 | Ausgeblendete obere Leiste zeigen und ihre Schaltflächen fokussieren |
| Escape | Menü schließen, Geste abbrechen oder Vollbildmodus verlassen |
| Leertaste / F8 | Automatisches Scrollen bei Einzel- und Doppelseiten für Text, PDF, DjVu und CBZ starten oder pausieren |
| Umschalt+Leertaste | Vorlesen / pausieren / fortsetzen bei Fokus im Lesebereich |
| Ctrl+Shift+S | Vorlesen beenden |
| F1 | Dieses Handbuch öffnen |
| Ctrl+? (Ctrl+Shift+/) | Tastaturbefehle anzeigen |
| Ctrl+Q | Hauptfenster schließen |

Stellen Sie vor dem Start, beim Scrollen oder in einer Pause mit + und − oder per Zahleneingabe 8 bis 160 Pixel pro Sekunde ein. Die Geschwindigkeit gilt für alle Bücher und bleibt nach einem Neustart erhalten.

In der Leseansicht funktionieren die Pfeiltasten auch nach einem Klick auf eine
Schaltfläche, einen Eintrag im Inhaltsverzeichnis oder den Seitenregler.
In Eingabefeldern, offenen Menüs und Dialogen funktionieren sie wie gewohnt.
Für die übrigen Navigationstasten wählen Sie den Lesebereich aus.

| Lesetasten | Aktion |
| --- | --- |
| ← / Page Up | Zurück |
| → / Page Down | Weiter |
| ↑ / ↓ | Manuell nach oben / unten scrollen. In PDF, DjVu und CBZ wird am Seitenrand auf der Nachbarseite weitergescrollt, in Textbüchern im nächsten bzw. vorherigen Kapitel. |
| Home / End (Pos1 / Ende) | Anfang / Ende des aktuellen Kapitels oder der aktuellen Dokumentseite |
| Ctrl+Home / Ctrl+End (Strg+Pos1 / Strg+Ende) | Anfang / Ende des gesamten Buches |

Wischen Sie nach links zum Vorblättern oder nach rechts zum Zurückblättern.
Eine eigene Belegung einer Ctrl-Kombination hat Vorrang
vor dem Bildlauf. Varianten mit Shift behalten die normale Textauswahl
von GTK bei; Ctrl+C kopiert ausgewählten Text, soweit das jeweilige Widget
dies unterstützt. Im Buchsuchfeld wechselt Enter zum nächsten Treffer,
Shift+Enter zum vorherigen.
Die Navigationstasten des Ziffernblocks funktionieren bei ausgeschaltetem
Num Lock; bei eingeschaltetem Num Lock bleiben Ziffern normale Ziffern.
Diese Lesebefehle erscheinen auch in der Tastenkürzelübersicht. Eine durch
eine eigene Belegung ersetzte Ctrl-Kombination wird dort nicht mehr als
Bildlaufbefehl angezeigt.

## Hilfe im Terminal

```sh
malferma-libro --help
malferma-libro --manual
malferma-libro --manual=de
malferma-libro --license
malferma-libro --version
man malferma-libro
```

`man` wird vom optionalen Paket `man-db` bereitgestellt. Falls der Befehl
nicht gefunden wird, installieren Sie es mit `sudo apt install man-db`
oder verwenden Sie `--manual` beziehungsweise die eingebaute Hilfe:
Beide kommen ohne `man-db` aus.

Die Informationsbefehle `--help`, `--manual`, `--license` und `--version`
benötigen weder GTK noch eine laufende grafische Sitzung, ein Audiogerät
oder Netzwerkzugriff. `-h` bedeutet dasselbe wie `--help`.
Die Kurzhilfe ist auf Russisch, Englisch, Deutsch und Ukrainisch verfügbar.
Handbücher werden für diese vier Sprachen vollständig mitgeliefert.
Bei anderen Sprachumgebungen dient Englisch als Ausweichsprache.
`--manual` wählt automatisch, `--manual=ru|en|de|uk` beschreibt die vier
ausdrücklichen Varianten: Verwenden Sie jeweils genau einen Sprachcode,
zum Beispiel `--manual=de`. Die Sprache kann auch im Handbuchfenster
ausgewählt werden; „Automatisch“ folgt dort der aktuellen Oberflächensprache.
`--license` gibt den vollständigen Originaltext der GNU GPL v3 aus,
keine Zusammenfassung.

GTK 4 wählt die grafische Sitzung anhand der Systemumgebung, darunter
DISPLAY und WAYLAND_DISPLAY. Unbekannte Optionen werden mit Status 2
abgewiesen. Informationsbefehle öffnen keine mitgegebenen Bücher.
Status 0 bedeutet Erfolg, Status 1 einen fehlgeschlagenen Start oder eine
nicht lesbare erforderliche Ressource. Pro Aufruf kann nur einer der
Informationsmodi gewählt werden.

## Speicherort der Daten und Sicherungskopien

Wählen Sie im Hauptmenü **Bibliothek sichern**. Eine `.zip`-Datei enthält
die importierten Bücher, Lesezeichen, Notizen und Lesepositionen. Wählen
Sie auf dem anderen Rechner **Bibliothek aus Sicherung wiederherstellen**
und öffnen Sie diese Datei. Ältere TAR-Sicherungen lassen sich ebenfalls öffnen. Sie können auch eine einzelne ZIP- oder TAR-Sicherung getrennt von Büchern in „Meine Bücher“ ziehen.

Wählen Sie in einer leeren Bibliothek **Wiederherstellen**, um Bücher, Notizen, Lesezeichen, Lesepositionen, Regale und Statistiken wiederherzustellen. Andernfalls wählen Sie **Fehlende Bücher hinzufügen**. Neue Bücher erhalten ihre gesicherten Notizen und Lesezeichen. Bei vorhandenen Büchern bleiben die lokalen Daten erhalten, ebenso die aktuellen Statistiken und gleichnamige Regale.

Einstellungen, hinzugefügte Schriften und Piper-Stimmen
sind nicht enthalten.

Neue Installationen speichern Daten unter `~/.local/share/malferma-libro/`
oder, bei absolut gesetztem XDG_DATA_HOME, unter
`$XDG_DATA_HOME/malferma-libro/`.
Bücher werden nicht automatisch verschoben oder gelöscht.

Das Verzeichnis enthält `library.json` mit Bibliothek, Einstellungen,
Lesestatus, zuletzt geöffnetem Buch, Lesezeichen, Notizen und Lesepositionen,
die Sicherung `library.json.bak`, das Unterverzeichnis `books/` mit den
verwalteten Buchkopien, den lokalen Titelbild-Cache `covers/`, Piper-Modelle
unter `voices/` und das Zwischenverzeichnis `downloads/` für Downloads.

Für eine vollständige Sicherung schließen Sie die Anwendung und kopieren
das gesamte Datenverzeichnis. Schließen Sie die Anwendung auch vor einer
Wiederherstellung. Ersetzen Sie nicht nur eine JSON-Datei ohne die
dazugehörigen Bücher: Die Einträge verweisen auf lokale Kopien.
Die Anwendung kann beschädigte Metadaten aus der Sicherung wiederherstellen
und bewahrt die beschädigte Datei zur Untersuchung gesondert auf.
Meldet sie ein neueres Datenschema, verwenden Sie eine dazu kompatible
Anwendungsversion.

Das Entfernen des Pakets mit APT löscht Ihre persönliche Bibliothek im
Benutzerverzeichnis nicht. Eine Synchronisierung zwischen Geräten und
Cloud-Speicherung sind nicht implementiert.

## Formatgrenzen und Fehlerbehebung

Das Leseprogramm verwendet standardmäßig die Softwaredarstellung Cairo.
Damit wird der Darstellungspfad umgangen, bei dem Abstürze beim Ändern der
Fenster- oder Textgröße gemeldet wurden. Die Einstellung gilt nur für diesen
Anwendungsprozess. Ein ausdrücklich gesetzter Wert für `GSK_RENDERER`
bleibt erhalten. Treten damit erneut Abstürze auf, schließen Sie das Programm
vollständig und starten Sie es mit `GSK_RENDERER=cairo malferma-libro`.

EPUB und FB2 werden in Textkapitel mit Abbildungen umgewandelt. Bilder passen
sich der Breite des Lesebereichs an. Klicken Sie auf ein Bild, um es in einem
eigenen Fenster zu öffnen. Mit „Vergrößern“, „Verkleinern“ und „An Fenster
anpassen“ ändern Sie seine Größe. Dieselben Funktionen sind über die Tasten
+, − und 0 erreichbar. Escape schließt die Ansicht und führt zum
Buch zurück. Abbildungen verändern nicht den Text, auf dem Suche, Vorlesen,
Lesezeichen und die Seitenzählung des gesamten Buches beruhen.

Mit „Speichern“ (Ctrl+S) speichern Sie das ursprüngliche PNG, JPEG oder WebP unverändert. Ausdrücklich angegebene EPUB- und FB2-Bildunterschriften stehen bei den Abbildungen.

EPUB unterstützt lokale PNG- und JPEG-Bilder, auch Rasterbilder innerhalb
von SVG-Hüllen. FB2 und FB2.ZIP unterstützen eingebettete Bilder aus
binary-Blöcken. Für WebP wird ein geeigneter installierter GdkPixbuf-Lader
benötigt. SVG-Vektorgrafiken, externe Bilder, ursprüngliche CSS-Stile,
interaktive Elemente und das genaue Layout werden nicht nachgebildet.
Beim Lesen werden keine Bilder aus dem Internet geladen. Fehlende,
beschädigte, nicht unterstützte oder zu große Abbildungen verhindern
nicht das Lesen des Textes.

Jede Abbildung ist auf 8 MiB begrenzt; beim Einlesen eines Buches werden
höchstens 32 MiB kodierte Bilddaten gespeichert. Es werden bis zu 512 verschiedene Bilder
und 2048 Bildverweise verarbeitet. Titelbilder für die Bibliothek werden
gesondert aufbereitet.

TXT, HTML/XHTML und Markdown werden als Text dargestellt; das ursprüngliche
Webseitenlayout und CSS werden nicht nachgebildet. Markdown wird nach
CommonMark eingelesen. Pipe-Tabellen werden zeilenweise angezeigt; Fußnoten wie `[^1]` öffnen sich direkt am Verweis. Drücken Sie Esc oder klicken Sie außerhalb der Fußnote, um sie zu schließen.
In Markdown enthaltenes rohes HTML bleibt wörtlicher Text. HTML und Markdown zeigen eingebettete PNG-, JPEG- und WebP-Bilder aus Daten-URIs an. Der Alternativtext bleibt erhalten. Unterstützte Links sind anklickbar. Ein alleinstehender `[TOC]`-Absatz öffnet das Inhaltsverzeichnis. Eingerückte und mit Codezäunen markierte Codeblöcke bleiben als Text erhalten. JavaScript,
externe Bilder und Netzwerkressourcen werden nicht ausgeführt oder geladen.
HTML-/Markdown-Quelldateien dürfen bis zu 64 MiB groß sein; der dekodierte
Text ist auf 32 × 1024 × 1024 Zeichen begrenzt. Auch kleinere Dateien können
bei zu großer Verschachtelung oder Komplexität abgewiesen werden.

Für HTML/XHTML und Markdown wird UTF-8 empfohlen. Eine Byte-Reihenfolge-Markierung
erkennt UTF-8, UTF-16 und UTF-32. HTML kann außerdem unterstützte
Textkodierungen in XML- oder Meta-Angaben deklarieren. Ohne solche Angaben
wird zuerst UTF-8 und danach Windows-1251 versucht.

PDF und DjVu bewahren das Seitenbild und die Anordnung seiner Elemente.
CBZ zeigt seine Bildseiten mit erhaltenem Seitenverhältnis. DRM-geschützte Bücher
werden nicht unterstützt. Die Eingabe eines Passworts für geschützte PDFs
ist in der grafischen Oberfläche noch nicht vorgesehen. DjVu unterstützt
eigenständige Dateien und gebündelte Bücher; externe Teildateien müssen
vorher zu einer Datei zusammengefasst werden.

Eingebettete PDF- und DjVu-Links führen zu Dokumentseiten. Zurück und Vorwärts stellen die Sprungposition wieder her. Ein Klick auf einen HTTP(S)-Link öffnet den Browser. PDF-Links benötigen zusätzlich `gir1.2-poppler-0.18`.

Prüfen Sie bei Fehlern beim Öffnen das Format, die Zugriffsrechte und die
Meldung der Anwendung. Für PDF wird `poppler-utils` benötigt, für DjVu
`djvulibre-bin`, für Markdown `python3-markdown-it` (mindestens Version 3.0.0) und `python3-mdit-py-plugins`.
Installieren Sie dieses Debian-Paket auch beim Start aus dem Quellcode.
PDF-/DjVu-Quelldateien sind auf 64 MiB und 10 000 Seiten
begrenzt. Diese Grenzen schützen die Ressourcen der Anwendung und
verändern das Originalbuch nicht.

CBZ-Archive sind auf 512 MiB Quelldateigröße, 1 GiB entpackten Inhalt,
20 000 ZIP-Einträge und 10 000 Bildseiten begrenzt. PNG und JPEG werden
unterstützt; WebP benötigt einen installierten GdkPixbuf-Lader für dieses
Format. SVG wird nicht als Bildseite geöffnet. Jede Quellbilddatei darf
höchstens 32 MiB groß sein, höchstens 16 384 Pixel je Bildkante und
insgesamt 32 MiPixels enthalten. Die gerenderte Seite bleibt auf 4096 Pixel
an der längsten Kante und 12 MiPixels begrenzt.

Die Seitenreihenfolge folgt den Pfaden und Dateinamen mit natürlicher
Zahlensortierung: beispielsweise kommt Seite 2 vor Seite 10. Versteckte
Einträge und Inhalte von __MACOSX werden ignoriert. Wenn eine geeignete
ComicInfo.xml enthalten ist, können daraus Titel und Autor übernommen
werden. Für das Titelbild werden höchstens die ersten 32 geordneten
Bildseiten geprüft. Die erste gültig dekodierbare Seite wird auf höchstens
1024 Pixel je Kante verkleinert und als PNG vorbereitet. Spätere Bildseiten
bleiben unabhängig von dieser Titelbildsuche lesbar. Die Grenze von 4 MiB
für Titelbilder begrenzt nicht die CBZ-Quellseite; für diese gelten die
gesonderten Quellbildgrenzen oben. CBZ liefert keinen
Seitentext für Suche oder Vorlesen. Für markierte Bereiche ist Tesseract OCR optional verfügbar.

Für Titelbilder werden PNG und JPEG bis zu 4 MiB unterstützt, mit höchstens
4096 Pixeln je Bildkante und insgesamt höchstens 4 MiPixels. Nicht unterstützte,
zu große oder beschädigte Bilder werden übersprungen; das Buch bleibt verfügbar.

Falls die Oberfläche nicht startet, benötigen Sie unter Debian 13 oder Ubuntu 24.04
`python3-gi`, `gir1.2-gtk-4.0` und `gir1.2-adw-1`; für das Vektorlogo wird
`librsvg2-common` benötigt. Verwenden Sie beim
Start aus dem Quellcode das systemeigene `/usr/bin/python3`; Kurzhilfe und
Handbuch sind auch ohne diese grafischen Abhängigkeiten verfügbar.
Wenn das Vorlesen nicht funktioniert, prüfen Sie Piper in der ausgewählten
Python-Umgebung, das installierte Modell für die gewünschte Sprache und
`paplay` oder `aplay`. Falls die Suche in PDF/DjVu fehlt, prüfen Sie, ob eine
Textebene vorhanden ist. Falls OPDS nicht geöffnet werden kann, prüfen
Sie Netzwerk und URL: Benötigt wird eine OPDS-Adresse, nicht die
gewöhnliche Webseite einer Bibliothek.

## Lizenzen und Programminformationen

Der Quellcode steht unter GPL-3.0-or-later. Der vollständige Text der
GNU GPL v3 wird als LICENSE mitgeliefert und ist mit
`malferma-libro --license` verfügbar. Das Fenster mit den
Programminformationen zeigt den üblichen GPL-Hinweis. Die Erlaubnis,
eine spätere GPL-Version zu verwenden, ist in den Lizenzmetadaten
des Projekts festgehalten.

Logo und abgeleitete Symbole stehen mit Bestätigung des Projektinhabers
unter GPL-3.0-or-later; die Erlaubnis ist in LOGO_LICENSE.md dokumentiert.
Für die Schriftarten gilt weiterhin SIL OFL 1.1. Lizenztexte und
Namensnennungen stehen in FONT_LICENSES.md und den Schriftdateien.
AppStream-Metadaten stehen unter CC0-1.0. Herkunft der Ressourcen und
die Lizenzprüfung sind in LICENSE_AUDIT.md beschrieben.
Piper und Sprachmodelle behalten ihre eigenen Lizenzen. Quellen und
Modellbedingungen stehen in PIPER_LICENSES.md; die Anwendungslizenz
ändert die Lizenzen einzelner Modelle nicht.
Systembibliotheken Dritter behalten ihre eigenen Lizenzen. Das Programm
wird im Rahmen der GPL ohne Gewährleistung bereitgestellt.

Dieses Handbuch wird unter GPL-3.0-or-later verbreitet.


## Systemschriften und eigene Schriften

Die Einstellung „Buchschrift“ zeigt installierte Schriftfamilien mit Suchfunktion. „Schrift hinzufügen…“ importiert lokale TTF- oder OTF-Dateien (bis 32 MiB) in den privaten Benutzerordner des Readers. Die Originaldatei kann danach verschoben werden. Die Schrift ist sofort und nach einem Neustart verfügbar. „Hinzugefügte Schrift entfernen“ löscht nur die Kopien der gewählten Familie im Reader und stellt Noto Serif wieder her. Systemschriften bleiben erhalten. Die Vorschau zeigt die gewählte Schrift. PDF, DjVu und CBZ behalten ihre ursprünglichen Schriften.

## Automatischer Bildlauf

Die Taste für den automatischen Bildlauf in der unteren Leiste startet oder stoppt den Bildlauf sofort. Klicken Sie auf die Zahl daneben. Verwenden Sie + und − oder geben Sie einen Wert ein. Die Geschwindigkeit lässt sich von 8 bis 160 Pixel pro Sekunde einstellen und wird gespeichert. In beiden Ansichten können Sie auch die Leertaste im Lesebereich oder F8 drücken. Für MOBI ohne DRM ist libmobi-tools erforderlich.

## Lesewerkzeuge

Öffnen Sie die Regale über die Schaltfläche neben dem Bibliotheksfilter. In schmalen Fenstern liegt die Seitenleiste über den Büchern und schließt sich nach der Auswahl. Der Regalname erscheint in der Kopfzeile. Zitate, Statistik und EPUB-Konverter bleiben beim Scrollen unten in der Seitenleiste sichtbar. Mit dem Stern markieren Sie Favoriten. In der Onlinebibliothek können Sie häufig genutzte Kataloge oben anheften.

Markieren Sie eine Passage und wählen Sie eine Farbe. In der Zitatliste können Sie Notizen suchen und zur Textstelle springen. PDF und DjVu benötigen dafür eine Textebene. Den Seitentext für Zitate finden Sie in der Suche. Wenn das Kopieren erlaubt ist, markieren Sie verfügbaren Text direkt auf der PDF-Seite und drücken Sie **Strg+C**. Mit **Esc** heben Sie die Auswahl auf. Für einen Bildausschnitt halten Sie die **Umschalttaste** gedrückt oder aktivieren **Bereich auswählen** im Kontextmenü der PDF-Seite. Ziehen Sie in PDF, DjVu oder CBZ einen Rahmen, um den Ausschnitt als PNG zu speichern oder mit Tesseract und den passenden Sprachdaten Text zu erkennen.

Legen Sie in der Statistik ein Tagesziel fest und wählen Sie im Kalender einen Tag aus, um die Lesezeit zu sehen. Der Einschlaftimer beendet Vorlesen und automatisches Scrollen nach einer Zeitspanne, einer Seitenzahl oder am Kapitelende. ZIP-Sicherungen enthalten Regale, Zitate, Statistik und Tagesziel.

## Drucken und PDF

Mit Strg+P wählen Sie Seiten, Kapitel, Papier, Ränder, Schrift und Fußnoten aus. In der Vorschau können Sie dieses Layout als PDF speichern. Das Hauptmenü exportiert das gesamte Buch. Im Broschürenmodus stehen zwei Seiten auf jeder Blattseite. Prüfen Sie im Druckdialog den Duplexdruck an der kurzen Kante und vermeiden Sie eine zweite Broschürenanordnung. Textauswahl, Bilder, Seitenausschnitte und gefilterte Zitate lassen sich separat drucken.

## Gescannte Bücher (PDF, DjVu, CBZ)

Öffnen Sie „Gescannte Bücher“ im Seitenmenü. Wählen Sie originale,
automatische oder manuelle Seitenränder. Bei Unsicherheit bleibt die
volle Seite sichtbar; der manuelle Rahmen lässt sich an den Ecken oder über
vier Prozentwerte einstellen. Er gilt für die aktuelle, alle, gerade oder
ungerade Seiten. Teilen Sie eine gescannte Doppelseite, legen Sie Falz und
Leserichtung fest und blättern Sie die Hälften einzeln, auch beim automatischen
Scrollen. Die ursprünglichen Seitennummern bleiben erhalten. Die fortlaufende
Ansicht unterstützt den Zuschnitt, ist beim Teilen aber vorübergehend
deaktiviert. Die Schaltfläche daneben zeigt vorübergehend das Original.
Kontrast und Helligkeit gelten nur für die Anzeige. Einstellungen, Zoom und
Hälfte werden pro Buch gespeichert; Druck, Export und kopierte Bereiche
verwenden die Originaldaten.

## Aktionen für Zitate

Ein Klick auf einen Eintrag unter „Meine Zitate“ öffnet ein Aktionsmenü,
nicht das Buch. Wechseln Sie zur Textstelle, kopieren Sie das Zitat,
bearbeiten Sie Notiz und Farbe oder drucken bzw. exportieren Sie das einzelne
Zitat. Das Löschen erfordert eine Bestätigung. Beim Markieren von Text direkt
auf einer PDF-Seite mit Textebene erscheint ein Menü zum Speichern des Zitats.
Text und genaue Zeilenbereiche werden ohne OCR gespeichert; die Markierung
bleibt beim Drehen, Zuschneiden und Teilen an der ursprünglichen Stelle.
Strg+C und das Kontextmenü stehen weiterhin zur Verfügung. Bei Scans ohne
Textebene können Sie weiterhin einen Bereich auswählen und OCR nutzen.

## Links in PDF und DjVu

Ein Klick auf einen eingebetteten Link öffnet das Ziel. Mit der rechten Maustaste und „Linkvorschau“ wird das Ziel angezeigt, ohne die Leseposition zu ändern. Weblinks können geöffnet oder kopiert werden. Zurück und Vorwärts stellen Position, Zoom und Seitenhälfte wieder her. Eine Textauswahl durch Ziehen aktiviert keinen Link. Linkdaten werden vor der Textgeometrie geladen. Befehle und lokale Dateiverweise werden nicht ausgeführt.

## Aufbau der Oberfläche

Die obere Leiste hebt den aktuellen Bereich hervor. Das Hauptmenü gliedert sich in Buchaktionen, Bibliotheksverwaltung, Einstellungen und Hilfe. Drehen ist nur bei seitenfesten Formaten sichtbar. Das Kontextmenü zeigt passende Aktionen für Links, Text und Seitenausschnitte.

Die Einstellungen sind in Oberfläche, Lesen, Barrierefreiheit, Vorlesen und Tastenkürzel gegliedert. Unter Lesen befinden sich Seitengestaltung, Typografie, Layout, Gesten und Drehung. Helligkeit und Kontrast verwenden einheitliche Schieberegler. Zitate und Statistik stehen unterhalb der Regale.

Bis zum Beenden der Anwendung öffnen sich die Einstellungen auf dem zuletzt verwendeten Reiter. Unter „Lesen“ finden Sie Erstzeileneinzug, Blocksatz und Silbentrennung in der Gruppe „Typografie“. Die Gruppe „Lesenavigation“ enthält die Blätteranimation und Mausgesten.

**Lesestil.** Wählen Sie einen Stil für alle Textbücher oder nur für das aktuelle Buch. „Allgemeinen Stil verwenden“ übernimmt den gemeinsamen Stil. Der Standardstil nutzt die normalen Schrifteinstellungen. Im eigenen Stil lassen sich Zeilenabstand, Einzug, Absatzabstand und Ausrichtung anpassen. Die Vorschau ist beispielhaft. Dateien und Seiten mit festem Layout bleiben unverändert.

**Textbücher.** Stellen Sie unter Schrift den Absatzabstand in em ein. Bei 20 px fügt 0,5 nach jedem Absatz 10 px hinzu. Automatisch stellt den ursprünglichen Abstand wieder her. Wählen Sie unter Darstellung die Überschriftenfarbe und Papier, Leinen, Pergament oder Leinwand als Seitenstruktur. Bei geringem Kontrast zum Hintergrund passt das Programm die Überschriftenfarbe an. Hoher Kontrast deaktiviert beide Anpassungen vorübergehend.

## In EPUB konvertieren

Ziehen Sie Dateien ins Konverterfenster. Bei einem Buch können Sie Titel, Autor, Sprache und Cover ändern. Bei PDF, DjVu und CBZ erscheinen die Seitenoptionen.

Öffnen Sie in „Meine Bücher“ das Aktionsmenü eines Buches und wählen Sie **In EPUB konvertieren**. Im Hauptmenü unter Bibliothek steht die Stapelkonvertierung zur Verfügung. Der Konverter zeigt nur die Warteschlange. Wählen Sie **Aus der Bibliothek…**, suchen Sie nach Titel oder Autor und markieren Sie Bücher. Pro Seite werden zehn Treffer angezeigt; die Auswahl bleibt beim Blättern und Suchen erhalten. **Dateien hinzufügen…** öffnet die Dateiauswahl mit Mehrfachauswahl. Einträge können entfernt werden, ohne Originale zu löschen. Originale, Lesezeichen und Lesefortschritt bleiben unverändert.

Wählen Sie **Ordner hinzufügen…** oder ziehen Sie einen Ordner in den Konverter. Auch Unterordner werden durchsucht. Versteckte Dateien und Ordner sowie symbolische Links werden übersprungen. Ein Abbruch der Suche lässt die Warteschlange unverändert. Prüfen Sie die Liste und starten Sie die Konvertierung. Pro Buch entsteht eine EPUB-Datei.

Standardmäßig landen EPUBs in „Meine Bücher“. Um sie ohne Bibliothekseintrag zu speichern, wählen Sie **Exportieren**, geben Sie einen Ordner für die gesamte Warteschlange an und starten Sie die Konvertierung. Bei gleichen Namen erhält die neue Datei eine Nummer, etwa „Buch (2).epub“. Die Ergebnisse zeigen die Dateipfade. Über **EPUB-Kopie speichern…** im Buchmenü lässt sich eine separate Datei speichern.

Für ein einzelnes Buch können Sie ein PNG- oder JPEG-Titelbild mit bis zu 4 MiB und 4 Megapixeln auswählen. Beim Zurücksetzen wird das ursprüngliche Titelbild verwendet, falls vorhanden. Abbildungen im Text bleiben erhalten.

Das EPUB enthält ein EPUB-3-Inhaltsverzeichnis und eine entsprechende NCX-Datei für ältere Geräte. Lesegeräte mit Unterstützung für EPUB-Seitenlisten können auch nach der Bereichsauswahl und dem Zusammenführen von Absätzen zu den ursprünglichen Seitenzahlen von PDF, DjVu und CBZ springen. Bei Sprachen mit Schreibrichtung von rechts nach links wird von rechts nach links geblättert.

**Buchstruktur.** Bei TXT sowie PDF und DjVu ohne vorgegebenes Inhaltsverzeichnis sucht der Konverter nach eigenständigen Teil-, Kapitel- und Abschnittsüberschriften. So kann „4.1 Anfänge“ unter „Kapitel IV“ stehen. In TXT können auch mehrere kurze Überschriften in Großbuchstaben mit längerem Folgetext ins Inhaltsverzeichnis aufgenommen werden. Prüfen Sie unklare Fälle von Hand.

**Spalten und Randnotizen.** Beim Textumbruch in PDF und DjVu nutzt der Konverter verfügbare Zeilenkoordinaten. Er liest Spalten nacheinander bis zu einer spaltenübergreifenden Überschrift oder einem breiten Textblock. Schmale Randnotizen in kleiner Schrift folgen dem nächsten Absatz. Bei der OCR bestimmen die Wortpositionen die Spaltenfolge. Prüfen Sie komplexe Tabellen und Seiten mit unklaren Spaltenabständen. Für ein exaktes Layout wählen Sie Bildseiten.

Beim Neuumbruch von PDF und DjVu erkennt der Konverter Tabellen ab drei ausgerichteten Zeilen mit Zahlen oder bekannten Spaltennamen. Einzelne Formeln aus erkannten Zeichen erhalten eigene Blöcke. Prüfen Sie verbundene Zellen, mehrzeilige Brüche und Scans ohne Textebene. Bei der OCR kann ein ähnlicher lateinischer Buchstabe, 0 oder 3 in einem kleingeschriebenen russischen Wort korrigiert werden, wenn das Wort auf derselben Seite sicher erkannt wurde.

**Fußnoten nach der OCR.** Der Konverter ordnet Zahlen in eckigen Klammern, hochgestellte Ziffern, Sternchen, † und ‡ den kleingedruckten Fußnoten derselben Seite zu. Jeder Verweis hat einen Rücksprung. Bei mehrdeutiger Nummerierung bleibt der Text ohne automatisch erzeugten Verweis erhalten. Prüfen Sie Seiten mit fehlenden Fußnotenzeichen von Hand.

Beim Neuumbruch von PDF und DjVu prüft der Konverter auch die erste Fußnote der Folgeseite. Gibt es auf der vorigen Seite ein eindeutiges Verweiszeichen und auf der aktuellen Seite keinen eigenen Verweis, kann er Hin- und Rückverweis erstellen. Dazu sind Zeilenkoordinaten und beide Seiten im ausgewählten Bereich erforderlich. Beim Zusammenfügen von Absätzen berücksichtigt er Satzzeichen und Präpositionen vor Namen und Datumsangaben.

**Scanbereinigung.** Bei aktiviertem „Dokumenttext neu umbrechen“ entfernt der Konverter einzelne Zeilen mit Scanartefakten und störende Byte-Reihenfolgezeichen im OCR-Text. „Wiederholte Kopf- und Fußzeilen entfernen“ löscht auch wiederkehrende Randtexte und fortlaufende Seitenzahlen in PDF, DjVu und OCR-Ergebnissen. Dafür sind Textkoordinaten und mindestens drei ausgewählte Seiten erforderlich. Die ursprünglichen Seitenzahlen bleiben in der EPUB-Navigation erhalten. Deaktivieren Sie die zweite Option, um gedruckte Seitenzahlen im Text zu behalten.

Bei russischen Texten formatiert der Konverter paarige gerade Anführungszeichen, Gedankenstriche und geschützte Leerzeichen. Fehlt die Sprachangabe, dient kyrillische Schrift als Hinweis. Im EPUB erhalten aufeinanderfolgende Prosaabsätze einen Erstzeileneinzug. Strophen und Mottos aus FB2 bleiben gruppiert. In TXT, PDF und DjVu hängt die Erkennung kurzer Strophen und Zitate mit eigener Autorenzeile wie „— А. Пушкин“ von erhaltenen Zeilenumbrüchen ab.

Vor dem Speichern vergleicht der Konverter den aufbereiteten Text mit den EPUB-Abschnitten und prüft separat gespeicherte Fußnoten. Abstände, Zeilenumbrüche, Anführungszeichen und Striche bleiben unberücksichtigt. Warnungen nennen betroffene EPUB-Abschnitte oder die Anzahl auffälliger Fußnoten. Abschnittsnummern können von Kapitel- und Seitenzahlen abweichen. Ändert sich der Text beim Zusammenfügen der Absätze, stoppt die Konvertierung. Von der OCR übersehene Texte werden nicht erkannt.

Wählen Sie in der Warteschlange „Inhaltsverzeichnis bearbeiten“. Der Konverter erstellt eine temporäre EPUB-Datei für den gewählten Bereich. Ändern Sie Titel, Ebene oder Ziel eines Eintrags. Fügen Sie nach der Auswahl einen Eintrag ein und geben Sie Titel und Zielabsatz an. Entfernen löscht nur den Eintrag. Mindestens ein Eintrag muss bleiben. Zurücksetzen stellt das automatische Verzeichnis wieder her. Übernehmen speichert die Änderungen für dieses Buch. Schließen ohne Übernahme verwirft sie. Prüfen Sie nach einer Änderung des Seitenbereichs oder der Struktur das Verzeichnis erneut.

Öffnen Sie bei einem einzelnen Buch unter Metadaten die Publikationsdaten. Geben Sie Reihe, Bandnummer, Verlag, Erscheinungsjahr, ISBN, Genre und eine mehrzeilige Beschreibung ein. Leere Felder übernehmen vorhandene Daten aus FB2 und HTML. Geben Sie bei einem Reihenwechsel die Bandnummer erneut ein. Verwenden Sie eine vierstellige Jahreszahl. ISBN-10 und ISBN-13 werden anhand der Prüfziffer geprüft. Leerzeichen und Bindestriche sind erlaubt. Bei der Stapelkonvertierung bleiben die Angaben der Bücher getrennt.

Unter Covergestaltung behält Automatisch vorhandene Cover bei und erstellt fehlende im gleichen Stil für eine Reihe. Nur Original deaktiviert den Generator. Mitternacht, Leinen und Granat ersetzen das Cover in der EPUB-Datei. Ein manuell ausgewähltes Bild hat Vorrang. Sie können den Stil pro Buch ändern. Das Cover erscheint am Anfang der EPUB-Vorschau. Die Bilder entstehen lokal mit 1200 × 1800 Pixeln.

Unter „Konvertierungsprofil“ speichern Sie die aktuellen Einstellungen mit + unter einem Namen. Die letzte Auswahl bleibt gespeichert. Sie können Profile aktualisieren, umbenennen oder löschen und die Standardeinstellungen wiederherstellen. Profile enthalten Modus, Bildqualität, Zielgröße, OCR-Sprache, Text- und Bildeinstellungen sowie den Coverstil. Metadaten, eigene Coverdatei, Inhaltsverzeichnis, Seitenbereich und Exportordner bleiben getrennt. Wiederhergestellte Warteschlangen behalten ihre Einstellungen.

Lange TXT-Kapitel werden an Absatzgrenzen in Dateien mit einer Zielgröße von 240 KiB aufgeteilt. Die Gliederung bleibt erhalten. Einzelne überlange Absätze bleiben ungeteilt.

Der integrierte Konverter arbeitet lokal ohne externen Konverter. Unterstützt werden FB2/FB2.ZIP, MOBI und AZW/AZW3 ohne DRM, TXT, HTML, Markdown, DOCX, ODT, RTF, PDF, DjVu und CBZ. Er erstellt EPUB 3 mit verfügbaren Überschriften, Inhaltsverzeichnissen, Fußnoten, internen Links, Bildern und Metadaten. Unterstützte semantische Formatierung, Listen und Tabellen bleiben in HTML-, Markdown- und Office-Dokumenten erhalten; lange Dokumente werden an Überschriften aufgeteilt. Bei HTML oder Markdown mit separaten Bildern wählen Sie die Originaldatei über Dateien hinzufügen…; lokale Bilder werden nur aus ihrem Verzeichnis und Unterverzeichnissen gelesen. Entfernte Ressourcen werden nicht geladen; eingebettete ausführbare Office-Objekte werden nicht unterstützt.

**EPUB erneut verarbeiten.** Wählen Sie diese Aktion im Buchmenü oder ziehen Sie die Datei in den Konverter. Ändern Sie Metadaten oder das Cover und speichern Sie eine eigene Kopie. Leere Felder behalten die ursprünglichen Werte. EPUB-Version (2 oder 3), Kapitel, Stile, Schriften, Bilder und Navigation bleiben erhalten. Die Inhaltsverzeichnisbearbeitung ist deaktiviert. Signierte und verschlüsselte Bücher sowie Ausgaben mit mehreren Fassungen werden nicht unterstützt.

**Sammelband.** Fügen Sie einer neuen Warteschlange mindestens zwei Bücher hinzu und wählen Sie „Zu einer EPUB-Datei zusammenfügen“. Geben Sie einen Titel ein und ändern Sie die Reihenfolge mit dem Pfeil nach oben. Jedes Buch erhält einen Abschnitt im Inhaltsverzeichnis. Wählen Sie die Bibliothek oder einen Exportordner. Das gemeinsame flexible Layout kann von der Vorlage abweichen. Die Originale bleiben erhalten. Nach dem Schließen des Programms müssen Sie die Erstellung neu starten.

**Aufteilen in Bände.** Fügen Sie einer neuen Warteschlange ein Buch hinzu, aktivieren Sie „In Bände aufteilen“ und wählen Sie 2 bis 20 Bände. Der Konverter nutzt zuerst das Inhaltsverzeichnis, dann Kapitel und bei Bedarf Absätze. Wählen Sie bei zu wenigen Trennstellen weniger Bände. Jeder Band erhält ein Inhaltsverzeichnis und eine Nummer. Verweise auf andere Bände werden zu Fußnoten mit Bandnummer und Abschnitt. Die Formatierung kann sich ändern. Alle Bände werden vor dem Speichern geprüft. Bei Abbruch bleiben bereits gespeicherte Bände erhalten.

**EPUB-Wiederherstellung.** Fügen Sie die beschädigte Datei direkt im Konverter hinzu und öffnen Sie die Vorschau. Ein eindeutiger Verweis auf die Paketdatei lässt sich ohne Änderungen an den Kapiteln wiederherstellen. Bei größeren Schäden versucht der Konverter, aus verfügbaren Kapiteln eine EPUB-3-Datei zu erstellen. Prüfen Sie Warnungen, Reihenfolge und Layout. Fehlt die Lesereihenfolge, dienen Inhaltsverzeichnis und Dateinamen als Orientierung. Fehlender Text bleibt verloren. Bei unlesbaren oder unsicheren Archiven wird keine Kopie erstellt.

**CSS-Vorlagen.** Wählen Sie im Konverter einen von vier Stilen oder behalten Sie die Standardoption bei, um die EPUB-Gestaltung zu erhalten. Passen Sie Zeilenabstand, Erstzeileneinzug, Absatzabstand und Blocksatz an. Das Beispiel ist eine Annäherung. Leseeinstellungen können die Darstellung ändern. Öffnen Sie CSS zum Bearbeiten und speichern Sie Ihre Einstellungen in einem Profil. Seiten mit festem Layout bleiben unverändert. Erlaubt ist eine Auswahl an CSS-Regeln mit bis zu 4096 Zeichen ohne Importe oder externe Ressourcen.

```css
body { font-family: serif; line-height: 1.3; }
p { text-indent: 1.2em; margin-bottom: 0.1em; }
h1, h2 { text-align: center; }
```

Klicken Sie in der Seitenleiste der Bibliothek unter der Statistik auf „EPUB-Konverter“. Sie öffnen damit dieselbe Warteschlange wie über das Hauptmenü.

Das Leseprogramm bestimmt den Zeilenabstand im konvertierten EPUB. Klicken Sie in Malferma Libro auf die Nummer einer erkannten Fußnote. Nach dem Schließen des Fensters lesen Sie an derselben Stelle weiter. Wenn ein anderes Leseprogramm die Anmerkungen auf einer eigenen Seite öffnet, führt ↩ oder die verlinkte Nummer zurück. Für mehrere Verweise kann es mehrere Rücksprünge geben. In TXT, PDF und DjVu ordnet der Konverter Nummern in eckigen Klammern eindeutigen Einträgen unter der Überschrift „Anmerkungen“ oder „Fußnoten“ zu. Reine Bildseiten haben keine Textlinks.

Wählen Sie eine RTF-Datei im Konverter aus oder ziehen Sie sie in die Warteschlange. Absätze, ausgewiesene Überschriftenebenen, einfache Hervorhebungen, Fußnotentexte, gewöhnliche Weblinks und eingebettete PNG- und JPEG-Bilder bleiben erhalten. Unicode und Windows-1251 werden unterstützt. Tabellen werden zeilenweise in Text umgewandelt. Seitenlayout, Schriften und komplexe Zeichnungen können abweichen. Externe Dateien werden nicht geladen und eingebettete Objekte nicht ausgeführt.

**Ein Buch in zwei Formaten.** Neu konvertierte und zur Bibliothek hinzugefügte EPUBs teilen sich eine Karte mit der exakt gleichen PDF-Quelldatei in der Bibliothek. Wählen Sie das Format im Kartenmenü. Standardmäßig öffnet sich das zuletzt verwendete Format. Beim Wechsel sucht das Programm die passende Textstelle oder den Seitenanfang. Fehlt die Seite im EPUB, bleibt die bisherige EPUB-Position erhalten. Lesezeichen und Textzitate samt Notizen werden nur bei eindeutiger Textübereinstimmung kopiert. Sie können Kopien unabhängig bearbeiten und löschen. Die Originale bleiben erhalten. Bildausschnitte werden nicht übertragen.

**Einstellungen für einzelne Bücher.** Die zweite Schaltfläche von links in der oberen Leiste (Buch mit Pfeil) öffnet den EPUB-Konverter. Bei mehreren Büchern in der Warteschlange klicken Sie auf das Zahnrad neben einem Buch. Ändern Sie die Einstellungen und klicken Sie auf „Anwenden“. Ein hervorgehobenes Zahnrad zeigt individuelle Einstellungen an. Mit „Zurücksetzen“ gelten wieder die gemeinsamen Einstellungen. Der Zielordner gilt für alle Bücher.

Unter dem Fortschrittsbalken erscheint das Cover des aktuellen Buchs, sofern verfügbar. Die Pause beginnt nach dem aktuellen Buch. Mit „Fortsetzen“ läuft die Warteschlange weiter. Die Schätzung in HH:MM:SS beginnt nach dem ersten Buch und schließt Pausen aus. In den Ergebnissen können Sie nur fehlgeschlagene Aufgaben wiederholen oder mit „Speichern in…“ alle EPUBs in einen Ordner kopieren. Jedes Buch wird einmal kopiert, einschließlich verfügbarer Ergebnisse der wiederhergestellten Warteschlange. Bei gleichen Namen wird eine Nummer angehängt. Beim Abbrechen bleiben fertige Dateien erhalten.

Öffnen Sie den EPUB-Konverter und ziehen Sie eine Buchkarte aus der Bibliothek in sein Fenster. Für mehrere Bücher markieren Sie die Kontrollkästchen und ziehen eine der markierten Karten. Die Warteschlange enthält jedes Buch nur einmal. Die Originale bleiben in der Bibliothek.

In breiten Fenstern stehen die Einstellungen neben der Warteschlange, in schmalen darunter. Wenn Sie ein zweites Buch hinzufügen, bleiben Titel, Autor, Sprache und Cover des ersten Buchs erhalten. Sie erscheinen wieder, sobald nur noch das erste Buch in der Warteschlange steht. Wenn Sie es entfernen, wird der Entwurf gelöscht. In der schmalen Vorschau wechseln Sie ohne erneute Konvertierung zwischen Original und EPUB.

Die Vorschau ist für alle Eingabeformate verfügbar. Textdokumente verwenden ungefähre Seiten. Für strukturierte Dateien wird vor der Vorschau ein temporäres EPUB erstellt.

**Vollständige Vorschau.** „Ganzes Buch prüfen“ erstellt eine temporäre EPUB-Datei mit den aktuellen Einstellungen und dem bearbeiteten Inhaltsverzeichnis. Bei PDF, DjVu und CBZ gilt der gewählte Seitenbereich. Die Erkennung von Scans kann einige Zeit dauern. Unter „Kapitel“ führt die Suche nach einer Überschrift zum Zielabsatz. Bei Fließtext ist die Position im Original ein Näherungswert.

„Seiten prüfen“ führt zu auffälligen Seiten und markierten Ersatzzeichen (�). Der Bericht zählt geprüfte interne Links und Fußnotenverweise. Beim Wechsel der Seiten wird dieselbe temporäre EPUB-Datei verwendet. Beim Schließen der Vorschau wird sie gelöscht. Prüfen Sie nach Änderungen erneut.

Das Ergebnis vergleicht das EPUB mit den vor dem Export erkannten Inhaltseinträgen, Bildern und Fußnotenverweisen. Mehrfachverweise zählen einzeln. Ein Strich bedeutet eine unbekannte Ausgangszahl. Gleiche Zahlen garantieren keine vollständige Erkennung. Die Linkprüfung umfasst die EPUB-Navigation. Prüfen Sie die genannten PDF- oder DjVu-Seiten bei unklarer Struktur oder fehlendem bzw. beschädigtem Text auch nach der OCR. Bei Bildseiten bedeutet Null automatische Größe. Für ein Ziel in MiB passt das Programm die JPEG-Qualität der verbleibenden Seiten an und warnt bei Überschreitung.

Für PDF, DjVu und CBZ gibt es Automatik-, Textmodus (ohne Ersatz durch Bildseiten bei fehlendem Text) und Bildseitenmodus (EPUB mit festem Layout). Bei PDF-Dateien mit Textschicht werden Spaltenreihenfolge, Absätze und Zeilenumbrüche rekonstruiert und unterstützte semantische Schriftstile übernommen. Wiederholte Kopf- und Fußzeilen können entfernt werden. Bei aktivierter Bildübernahme werden Rasterbilder und erkennbare grafische Bereiche einschließlich Diagrammen und Tabellen extrahiert. Zuverlässig zugeordnete Textlinks, Lesezeichen und erkennbare gedruckte Fußnoten bleiben erhalten. Links zu ausdrücklich bezeichneten Anmerkungen werden Fußnoten, Literaturverweise bleiben Navigationslinks. Komplexe Grafiken, Tabellen und ungewöhnliche Fußnoten müssen ggf. geprüft werden. Bildseiten erhalten das genaue visuelle Layout. OCR verwendet installiertes Tesseract mit erhöhter Auflösung; bei unzuverlässiger Erkennung behält die Automatik die Originalseite als Bild.

**Automatische OCR-Sprachwahl.** Wählen Sie bei der OCR-Sprache „Automatisch“. OCR ist standardmäßig deaktiviert. Der Konverter berücksichtigt die Buchsprache, vorhandenen Text und mit dem Modell osd die Schrift des Scans. Pro Durchlauf verwendet er bis zu drei installierte Tesseract-Modelle. Der Bericht zeigt die Sprachcodes. Fehlt das angegebene Modell, bleibt eine Seite ohne Text im Automatikmodus als Bild erhalten. Im Textmodus stoppt die Konvertierung. Bei seltenen Sprachen oder zweisprachigen Büchern können Sie die Codes manuell angeben, etwa `rus+eng`.

Das separate Konvertierungsfenster zeigt Buch, Fortschritt, Warnungen und Ergebnisse an. Lesen und Bibliothek bleiben verfügbar. Beim Schließen während der Arbeit wird das Fenster minimiert. Öffnen Sie es über die Bibliothek erneut. Stopp bricht den Vorgang ab. Eine Pause beginnt nach dem aktuellen Buch. Über „Zu den Einstellungen“ gelangen Sie zur Warteschlange. Bereits fertige Bücher bleiben bei Abbruch erhalten. Identische EPUBs werden nicht erneut hinzugefügt und separat gezählt. Jedes EPUB wird erneut geöffnet und geprüft; Fehler einzelner Dateien stoppen die anderen nicht. Fehlende oder nicht unterstützte Quellbilder werden gemeldet. Große Scans können kleinere Seitenbereiche oder geringere Bildqualität erfordern: 64 MiB EPUB, 32 MiB eingebettete Rasterbilder. Eine zu große Datei wird nicht teilweise importiert.

TXT behält den Ausgangstext und erzeugt bei eindeutigen Kapitelüberschriften ein Inhaltsverzeichnis. Eindeutige Metadaten oder Benutzereingaben liefern Titel und Autor. HTML übernimmt markierte Inhaltsverzeichnisse, unterstützte Links und Fußnoten, auch ältere Project-Gutenberg-Anmerkungen. MOBI behält unterstützte semantische Stile. DRM und CBR werden vom integrierten Konverter nicht unterstützt. Quelldateien bleiben unverändert.
