# Malferma Libro — user guide

A GTK 4 and libadwaita reader for Linux, with DEB packages for
Debian 13 and Ubuntu 24.04 and an RPM for Fedora 45.
Use the .pkg.tar.zst package on Arch Linux or Manjaro. On Nura Linux edge for ARM64, use the native .apk with apk-tools 3. AppImage and .run bundles are available for x86_64 and aarch64 systems with glibc.

This English guide is bundled with the application and is available without
an internet connection. Open it from the main menu, with F1 by default, or with
`malferma-libro --manual=en`.

The complete guide is available in Russian, English, German and Ukrainian.
The language selector in the guide defaults to automatic selection and follows
the interface language immediately. Other interface languages use the English
guide. In a terminal, `--manual` selects the language from the locale environment;
`--manual=ru`, `--manual=en`, `--manual=de` and `--manual=uk` select it explicitly.

The shortcuts in this guide refer to the default profile. If you have
customized them, open “Keyboard shortcuts” in the main menu to see
the currently active bindings.

## What's new in 0.10.0

- **Conversion.** Open the converter from the toolbar or library. Drop books into the queue, compare the preview with the original and check the whole book. Choose Export and select a folder to save outside the library.
- **Notes and history.** Click a note number to read the note beside the text. Auto-scroll pauses. Use the clock on the bottom bar to revisit up to 128 locations per book.
- **Appearance.** Ctrl+Shift+D cycles through five modes. Edit the Day, Evening and Night profiles. Apply a reading style to all text books or only the current book.
- **Facing pages.** F8 starts or pauses auto-scroll. Use + and − next to the number to adjust the speed.

## First launch and opening books

Start Malferma Libro from the applications menu or with `malferma-libro`.
Use the open-book button in the top bar or press Ctrl+O. You can select
several files at once. Supported formats are EPUB, MOBI, FB2, FB2.ZIP, TXT, PDF,
DjVu (including .djv), HTML/XHTML (.html, .htm, .xhtml), Markdown (.md,
.markdown) and CBZ comics. The file chooser uses the system
portal; if the portal is unavailable, the application opens a GTK dialog.

Books are copied into your personal library. Moving the original file after
import does not prevent you from reading the saved copy. Importing identical
bytes again does not create another entry: the application offers to open
the existing book with its previous bookmarks and reading position. When
you open several books, all of them are added to the library; return to
the others from “My books”.

Covers are selected automatically from images embedded in EPUB and FB2,
the first suitable image among the first 32 CBZ pages, or image URLs supplied by an OPDS catalog.
Thumbnails are prepared
in the background and saved in a local cache. The application does not
query outside cover-search services by ISBN or book title. A missing
or unsuitable cover does not prevent opening or reading the book.

Thumbnails appear in the library and the continue-reading card. In an OPDS
catalog, images are requested for rows that enter the visible part of the
list; saved covers are reused from the cache. A standard book icon appears
while no cover is available. Failed remote cover requests are remembered
for the current session without a retry loop; restarting the application
and opening the catalog lets it try again.

Examples of launching from a terminal:

```sh
malferma-libro
malferma-libro "Книга с пробелами.epub" "Другая книга.fb2"
malferma-libro -- -книга.txt
```

Quotation marks keep a filename containing spaces together as one argument.
After `--`, all arguments are treated as filenames: a file named `--version`,
for example, does not trigger version output. The only launch command is
`malferma-libro`.

## Main window

The top bar contains book-opening controls, search,
fullscreen mode and the main menu. In the reader it also contains the table
of contents, previous and next navigation, bookmarks, the “Accessibility”
menu and additional page tools. The accessibility menu contains reading aids. Hold the pointer over a button to read its tooltip.
A command that is unavailable in the current section is disabled or hidden.

Related commands are grouped: opening and navigation are on the left,
search and book tools are nearer the center, theme selection and fullscreen are
beside each other, and Accessibility and the main menu are at the outer edge.
One previous/next pair stays in the toolbar at every window width.
The table of contents is the sole chapter list. The three text-size commands
are in “Accessibility”, without a second size menu. The page tools menu
appears only for PDF, DjVu and CBZ. Keyboard shortcuts and mouse gestures
remain available.

Open these sections from the first group in the main menu:

- “My books” — imported books, with search by title and author.
- “Reading” — the open book and its saved position.
- “Online libraries” — OPDS catalogs and book downloads.

The default shortcuts are Ctrl+1, Ctrl+2 and Ctrl+3 respectively.
Interface text is 15% larger than the system font and follows its family
and desktop scale. Book text size is configured separately.

The header centers the book title and author. The bottom toolbar contains
navigation history, footnotes, the page slider, reading progress and narration controls.
Completion messages appear briefly over the window.

In narrow windows the book title and author appear between navigation and reading controls. Hover over a truncated title to see it in full. When the bottom bar has limited space, the page counter uses the short form “12–13 / 320”. Its full description remains available in the tooltip and to screen readers.

The window uses a thin border and a light shadow. The outer border is hidden
when maximized or fullscreen. You can still resize the window by dragging
its edges; high-contrast mode keeps the outline clearly visible.

## Continuing reading and organizing the library

Drag one or more books from your file manager into My books. The reader keeps its own copies and leaves the library open. Dropping the same file again does not create a duplicate. FB2.ZIP counts as a book.

“My books” shows two columns in a wide window and one in a narrow window.
Open a book to resume from its saved position. The “Continue reading” card
appears in the unfiltered library when the last opened book is farther down
the list.

The last book opens at the saved position on startup. To start in the library,
turn off “Open the last book at startup” in Settings. “Reading” still resumes
the book. If you have never opened a book, it shows the library. An explicitly
selected book takes precedence.

Filters and sorting are in a popover on the library's top bar. Show all books
or filter by “Not started”, “Reading” or “Finished”. Sort by “Recently opened”,
“Recently added”, author or title. “Recently added” puts the newest imports
first, whether or not you have opened them. Library search checks the title,
author and format.

Use the menu beside a book to change its status or choose “Delete book”.
Confirm to remove the library copy, bookmarks and reading position.
The original file remains on disk.
Opening a book for the first time changes “Not started” to “Reading”. The
percentage shows the saved position, while “Finished” is set manually:
reaching the end of the book does not change this status automatically.

## Reading, the table of contents and search

Use − and + on the reading toolbar to resize text. Page settings include first-line indentation in pixels and text justification. Right-to-left books show the contents on the right.

Markdown headings form the outline. Add [TOC] as a separate paragraph to open the outline from the text. Enable “Ignore diacritics” in book search to find café by typing cafe.

Choose a book in the library. The application restores its chapter and
reading position. Your position is saved automatically as you read,
navigate and close the window. EPUB, MOBI, FB2, TXT, HTML/XHTML and Markdown use
chapter navigation; PDF, DjVu and CBZ use pages. The arrow keys and Alt+← / Alt+→ move
to the adjacent chapter or page. Navigation stops at the book's boundaries.

Choose “Go to page” between the book start and end buttons. Enter a page number from the footer and press Enter. The button between − and + restores text size 20 or 100% zoom. Narration controls appear on PDF and DjVu pages with text and stay hidden for CBZ.

Click or drag the bottom toolbar's slider to jump to a page.
The counter shows the current position in the whole book. The counter
updates when you scroll with the mouse or keyboard, or navigate using the
table of contents, search or bookmarks. If the visible text spans several
reference pages, it shows a range, such as “Pages 12–13 of 640”.

EPUB, MOBI, FB2, TXT, HTML/XHTML and Markdown use continuous reference page numbers:
each chapter has at least one reference page, with up to 1800 Unicode characters per page, including spaces and line breaks.
Chapter texts are counted consecutively, without inserting empty pages or
padding the end of a chapter. A new chapter can continue on the same page.
Changing the font, line spacing or window size does not change page numbers
or the total page count, although the visible range may change. These are
not the page numbers of a particular printed edition. The counter's tooltip
says “Reference pages for the whole book”.

PDF and DjVu retain the document's original pages; CBZ uses images in reading
order. Their page numbers are independent of zoom and scrolling within an
image.

Open the table of contents with its top-bar button or F9. Select an entry
to go to it. In a narrow window the sidebar overlays the book and can be
closed with the same button. In a wide window it occupies a narrow strip.

The sidebar preserves the hierarchy of chapters and subsections, with notes
grouped separately. An EPUB table-of-contents entry can point to a particular
heading within a chapter: selecting it scrolls to that position rather than
just opening the beginning of the file. FB2 notes are retained and available
in the table of contents.
HTML/XHTML and Markdown headings also retain their hierarchy in the table
of contents. They point within a single text document; selecting an entry
scrolls to the corresponding heading.

Ctrl+F opens search for the current section:

- In the library, search filters books by title, author and format.
- While reading, search checks the whole book, including chapters you have
  not yet opened. Results show a chapter title and a short text excerpt.
- In PDF and DjVu, search checks the pages' text layers one at a time.
  It does not generate images of every page or perform OCR. A match opens
  in the page-text panel; it is not a highlighted region on the scanned image.
- CBZ contains page images without a text layer. Full-text search is unavailable. Drag across an area to copy or save it, or use optional Tesseract OCR.
- Catalogs can be searched using a compatible OPDS template, or by title
  and author in a complete list of books with no pagination or sections.

Search and additional tools open when needed and do not permanently reduce
the reading area's height. Escape closes an open popover.

Typing a query fills the results list without moving the book. Select a
result or press Enter to go to a match; Shift+Enter and the previous-match
button move backward. The next- and previous-match buttons cycle through
the results. Beside them is “Return to the position before searching”, which
restores the chapter or page and position where searching began in that book.

The list displays the first 200 matches. If there are more, a message asks
you to refine the query. Search ignores letter case; the original characters
are selected correctly even when case conversion expands a character,
as with ß → ss. Cancel search with its own button or in the list of background
operations. If the text of some pages could not be read, the list reports
this while keeping the available matches from other pages visible. You can
view a scan without a text layer, but cannot search for words in its image.

## Text size and appearance

Choose Day, Evening or Night in the Theme menu. Use the pencil beside a profile to adjust paper, brightness, text contrast and line spacing. Apply saves and activates it. To restore a profile, choose Reset and then Apply. Evening starts with sepia at 88% brightness. User settings and Default remain available. Ctrl+Shift+D cycles through all five modes.

In paginated prose, edge punctuation can extend slightly into the margin. The reader moves lines together where possible to avoid isolated first and last lines. Hyphenate long words adds discretionary syllable breaks in Russian prose without changing the book file.

**Navigation history.** After a jump, select the clock between the double arrows on the bottom bar to revisit a location. The arrows or Backspace and Shift+Backspace move back and forward. Up to 128 positions are saved per book across sessions. Links, contents, bookmarks, quotes, search results and explicit page or book jumps count. Paging and footnote previews do not. A new jump replaces the forward path. Clear history affects only the open book and keeps bookmarks and reading position.

Single arrows browse footnotes and the button between them opens notes. Each control can be hidden in panel settings.

The “Accessibility” menu in the reader's top bar provides three buttons:
decrease text size, restore the standard size and increase text size.
Their keyboard equivalents are Ctrl+−,
Ctrl+0 and Ctrl++. For text books the standard size is 20; Settings provides
a range of 12–96. For PDF, DjVu and CBZ the same buttons change page zoom:
the standard zoom is 100%, with a range of 25–300%.

Open “Settings” from the main menu or press Ctrl+,.

- The window follows the system theme by default. Change modes with the Theme button on the top bar.
- Symbolic icons follow the system theme.
- A new library uses white pages with a Ceratopsian surround. You can change both colors separately under Reading. Select **Restore default colors** to restore both. System, day, sepia and night palettes are also available.
- Book font: system, Noto Serif, Noto Sans or Liberation Serif. Additional
  bundled fonts help display other writing systems.
- Maximum text width: 480–2400 logical pixels, with a default of 760.
  With automatic page margins, the target line width follows the font and
  text size without exceeding the chosen maximum.
  Text is centered on a wide monitor; in a narrow window the column shrinks
  to the available width.
- Page brightness: 30–100%. This dims the book's content rather than changing
  the monitor's backlight. Other windows and system settings are unaffected.

The interface language changes as soon as you select it in Settings. The
open book and position are preserved. There are 31 interface localizations, including Japanese, Simplified Chinese and Korean. Panels change direction for languages written from right
to left; the direction of book paragraphs follows their text independently
of the menu language.

## Fullscreen mode and monitors

Press the fullscreen button in the top bar or F11. Press it again to return
to a normal window. Escape first closes a popover or cancels a gesture;
if neither action is needed, it leaves fullscreen mode.

Enable automatic hiding in windowed mode in the book page settings. Bars hide when the pointer leaves them. Move the pointer to the top or bottom edge to reveal that bar. Tab reveals both bars, and F10 moves focus to the top bar. Pin either bar separately in the book page settings.

GTK accounts for monitor scaling. When you move the window between screens
with different scaling, text stays in logical units and the PDF/DjVu/CBZ page is
rendered again for the display's pixel density. On a large screen you can
increase the column width in Settings or keep it narrow for comfortable
reading. There is no need to set global GDK_SCALE variables.

The application processes only the requested PDF/DjVu/CBZ page. The raster is
limited to 4096 pixels on its longest edge and 12 MiPixels. On an 8K display
or at high zoom, the image may be enlarged from this bounded raster: the
page retains its size, but detail is not unlimited. The original document
is unchanged.

## Mouse-gesture navigation

In the book area, hold the right mouse button and make a clear horizontal
movement:

- Left — next chapter or page.
- Right — previous chapter or page.

Navigation happens when you release the button, once per gesture. Short,
mostly vertical and diagonal movements do not turn the page. Escape cancels
the current gesture. With gestures enabled, a brief right click opens the
copying and text-selection menu. With gestures disabled, the text widget's
standard context menu remains available.

Turn gestures off in the “Reading” section of Settings. The navigation
buttons and Alt+← / Alt+→ work whether gestures are enabled or not.

## Accessibility

The “Accessibility” button in the reader's top bar opens a compact menu
with text size, high contrast, bold text, line spacing from 1.0 to 2.0,
and a low-vision preset. Appearance options can also
be changed in Settings. Ctrl+Shift+A opens the menu even when the top bar
is hidden in fullscreen; Ctrl+Shift+Ф also works with the Russian layout.
The text-size controls sit below their label.
The scrollbar has its own space beside the content. The menu height fits
the window; scroll to reach the tools farther down.
The preset applies text
size 32, Noto Sans, bold text, high contrast, line spacing of 1.5 and a column
width of 1000. For an open PDF/DjVu/CBZ document it raises zoom to at least 150%.
You can adjust each setting separately afterward.

The same menu lets you enable the “Reading area magnifier” and choose
between 2× and 4× magnification. It enlarges part of the displayed page,
follows the mouse pointer over the reading area; otherwise it magnifies
the center. It does not change the text-size setting, line
wrapping or the original PDF/DjVu/CBZ layout. Enabling the magnifier lasts
for the current session only: turn it on again after restarting the application.

Font and line-spacing settings affect text books and extracted page text;
they do not change the fonts in PDF/DjVu scans. Use zoom for a scan or CBZ
page. High
contrast applies to text; it does not turn the original document image into
text or perform OCR.

Tab and Shift+Tab move focus between available controls; Enter or Space
activates the selected button. Buttons have text labels for GTK accessibility
tools. Compatibility with a particular Orca and desktop configuration depends
on the installed AT-SPI infrastructure; Piper narration does not replace
the system screen reader.

## Narration

Narration uses Piper exclusively and works locally once the runtime is
installed and the required voice model has been downloaded. Book text is
not sent online. Models are not included in the application package and
are downloaded separately at your request; the catalog offers only models
whose free licenses have been checked.

Install Piper in a separate per-user Python environment, rather than using
`sudo pip` with the system Python. Audio playback requires `paplay`
from `pulseaudio-utils` or `aplay` from `alsa-utils`. A typical setup with
PulseAudio or PipeWire is:

```sh
sudo apt install python3-venv pulseaudio-utils
piper_env="${XDG_DATA_HOME:-$HOME/.local/share}/malferma-libro/piper"
python3 -m venv "$piper_env"
"$piper_env/bin/python" -m pip install --upgrade "pip>=26.3.1"
"$piper_env/bin/python" -m pip install "piper-tts==1.9.2"
```

The application discovers this environment automatically with the default
data location. If XDG_DATA_HOME is set, use an absolute path.
`PIPER_PYTHON` can explicitly select another Python that has Piper installed.
Changes to `PIPER_PYTHON` apply when the application is launched again.
Voice models become available without restarting.

Supported languages are Russian, Ukrainian, English, German, French, Spanish,
Italian and Portuguese. The selected language needs a compatible installed
Piper model. The checked download catalog contains voices for English,
Ukrainian, German, French, Spanish and Italian. Russian and Portuguese
currently require adding a local model; the application does not certify
the license of a file you select yourself.

Open “Settings” → “Narration” or use ⚙ in the bottom toolbar and choose
“Piper voices”. Select a language and voice. The voice
list is filtered by language. Selecting a specific voice sets its language;
changing to an incompatible language restores automatic voice selection.
For a catalog model, use the download button: no model is downloaded
without this action. Download progress and cancellation are available in
the background-operation list; the voice is available after completion.
To add a local voice, use the add-voice button and select its `.onnx` file; the
matching `.onnx.json` must be beside it. Check the local model's license
and your permission to use it separately.

The sample-preview button plays a short example with the chosen voice
offline. It pauses any current book narration and leaves it paused.
The Piper installation-instructions button opens this guide. Downloaded
models are saved in `voices/` under the application data directory.

Use ⚙ in the bottom toolbar to choose a language and a speed from 44–250%.
“Detect from chapter text” tries to identify one of these eight languages;
for short or ambiguous text, it is better to select the language manually.
Narration in other languages is not claimed; this does not restrict interface
translations or the display of books.
100% is the model's normal speed. Percentages control relative synthesis
speed; the actual words per minute depend on the model and text.

Open a book and press 🔊 in the bottom toolbar to read aloud from the current
position. During playback it changes to ⏸; press it to pause, then press 🔊
to resume. The adjacent ■ button stops narration and is enabled only during
playback or a pause. Hover over a button to see its action. Use ⚙ to open the narration section in Settings.

If Piper or the required voice is missing, a message stays visible until
dismissed and offers a button leading to installation instructions or voice
selection. Nothing is downloaded without your action.

Shift+Space starts, pauses and resumes narration when focus is in the reading area
rather than an input field or button. Ctrl+Shift+S also stops narration.
Leaving the reader section pauses narration.
Manually switching to a different chapter stops the previous narration.

For PDF and DjVu, narration uses the current page's text layer. A page that
contains only an image can be viewed, but its text cannot be searched or
read aloud. There is no automatic text recognition here.
CBZ has no text layer and cannot be read aloud.

## Bookmarks

Open the bookmarks menu in the top bar and choose to add a bookmark, or
press Ctrl+B in “Reading” with a book open. A bookmark saves the current
chapter or page and position. Select it in the same menu to return to it.
For a text book, the list shows the chapter title and a readable excerpt
near the saved position. For PDF/DjVu, it shows the page number, starting
from 1, and selected text; if nothing is selected, it uses the beginning of
the page's text layer. A scan without text retains its page-number label.
Within a PDF/DjVu page, the saved position refers to image scrolling,
not a character offset in the text.
For CBZ, a bookmark saves the image page and scroll position. Its label
contains a page number without a text excerpt.

The note button beside a bookmark opens an editor with a 2000-character
limit. A counter shows the length; saving is disabled if the limit is
exceeded. Saving changes only that bookmark's note; empty text removes
the note. If the bookmark has been deleted or another book is open, the
editor does not apply changes to a different entry. The delete button
beside a bookmark removes only that bookmark.

Bookmarks and the last reading position are saved locally. Deleting the
original book file after import does not remove the library's copy or
its bookmarks.

## Reading layout

Choose one page, two pages or automatic layout. Automatic layout uses the available width and font size. The bottom slider jumps through the book.

For reflowable books, set margins, maximum text width and hyphenation separately. Left and right arrow keys turn the visible spread; up and down scroll manually. The shared slider jumps to the selected reference page. DRM-free MOBI books open using libmobi-tools.

For PDF, DjVu and CBZ, the shared slider selects a spread. The **Book page** menu offers width and whole-page fitting and 90° rotation. The top-bar rotation button turns the document by 90°. Page rotation preferences set the button direction and the current document angle. Fit and rotation are saved for each book. You can hide individual controls in the panel settings.

PDF, DjVu and CBZ use continuous scrolling by default in single-page **Fit width** mode. Hold ↑ or ↓ to scroll smoothly across pages. Change this setting in **Page layout**. The bottom bar shows the page number. The choice is saved per book and suspended in spreads or whole-page mode. Auto-scroll also works in a spread. When both pages fit, the reader allows twice as much time as for one page.

In PDF, DjVu and CBZ, press **Space** in the reading area or **F8** to start or pause auto-scroll. Adjust speed in the footer. Scrolling continues on the next page. When the page fits, the delay in seconds is the viewport height in pixels divided by the speed. Auto-scroll stays on when you use the wheel or turn a page manually. Scroll down at the bottom to turn forward or up at the top to return to the bottom of the previous page.

In **Book page**, select **Night mode** to read light text on a dark background. Each PDF, DjVu and CBZ remembers its own setting independently of the app theme. The effect also changes the brightness of illustrations on screen. The original file, printing, exports, copied regions and OCR retain the original colors.

In book page settings you can choose separate colors for the page and the area around it. The reset button restores the theme color.

Set the height of each toolbar and the width of the contents sidebar in their respective settings groups.

## Online OPDS libraries

Click the magnifying glass in the top bar. In **Search**, leave “All catalogues” selected or pick one source. Enter a title or author and press Enter. Results appear as sources respond. A complete list of books without
pagination or sections can be filtered even if the source has no search
endpoint. Other catalogs can still be browsed. Use **Remove catalogue…** to select and confirm a source to remove. Books already imported stay in your library.

Open **Online libraries** using the button on the left of the top bar. The default list includes Project Gutenberg, English Wikisource, Unglue.it, ManyBooks, Fireside Folio, Ebooks libres et gratuits, textos.info, Wolne Lektury, and Bokselskap.
Select a catalogue in the sidebar. Its sections and books appear alongside it.
In a narrow window, use the **My OPDS catalogues** button to open the sidebar.

To add a catalogue, select “+” in Online libraries and enter its name and full public OPDS 1.x or 2.0 URL.

Browse the catalog's sections, use its search if available and move between
pages with the navigation buttons. If several formats are offered, pick one.
**Add to My Books** saves the book without leaving the catalog.
**Download and read** saves it and opens it right away. Either way, the book
remains available without a connection to the catalog.
Supported download formats match those for local file imports.

Back returns to the previous results and scroll position without sending
a new request. If a download fails, retry it or select **Try another format**
to choose an available format of that publication. The reader does not
change the format automatically.

Removing a catalog with “−” removes it from the connection list; previously
imported books remain. HTTP and HTTPS are supported, without a password in
the URL. Authenticated catalogs and DRM are not supported.

## Background operations, cancellation and errors

Book opening and imports, downloads, whole-book search and page preparation
run in the background. The “Background operations” button in the top bar
shows current tasks, available progress and cancellation buttons. Not every
stage has a known percentage: sometimes an activity indicator is displayed.

Cancellation stops further steps at the next safe opportunity. A network
request or external processor that is already running may finish later;
cancellation does not instantly interrupt every system call. Books already
imported and other changes already saved remain in the library. A canceled
or outdated result must not switch the open book.

An error message explains the action and cause. Where possible, “Retry”
starts the action again. If a file is missing, use “Choose a book…” to
select an available copy. For a network error, check the connection and
catalog address; for an access error, check permissions and disk availability.

## Keyboard shortcuts

To change keys, open “Settings” → “Keyboard shortcuts”. Under “Mode”,
choose “Default” or “Custom”. The custom profile inherits every default
binding that you have not changed.

1. Select “Change shortcut” beside an action.
2. Press the new key combination in the dialog. “Disable” removes that
   action's keyboard binding; “Default” restores its original keys.
3. Select “Save” to apply the change immediately and keep it between
   sessions. “Cancel” or Escape closes the dialog without changes.

Replacing a binding removes the action's previous default keys, including
their Russian-layout aliases. Conflicting shortcuts are rejected, including
Latin and Cyrillic bindings on the same physical key. Escape, Tab, standard
Ctrl+C/V/X/A/Z/Y editing commands, ordinary typing and unmodified navigation
keys are reserved. Use Ctrl, Alt or a function key; Super combinations are
not supported. Unmodified Space is available for auto-scroll and narration and acts
when the reading area has focus.

Changing “Mode” takes effect immediately. Switching back to “Default” keeps
your custom profile so that you can enable it again. “Reset all shortcuts”
immediately clears all custom bindings and selects the default profile;
it does not change other application settings. “Keyboard shortcuts” in the
main menu shows the bindings that are currently active. The table below
lists the defaults; normal GTK commands, including Escape, are independent
of the profile.

The commands below apply to the main window. Open dialogs and input fields
retain normal GTK behavior; reading commands, including adding a bookmark
and stopping narration, require the “Reading” section to be active with
a book open.

| Shortcut | Action |
| --- | --- |
| Ctrl+O | Open one or more books |
| Ctrl+F | Search the current section |
| Ctrl+, | Settings |
| Ctrl+Shift+A | Open Accessibility, even when the top bar is hidden |
| Ctrl+Shift+D | Cycle themes |
| Ctrl+1 | My books |
| Ctrl+2 | Reading |
| Ctrl+3 | Online libraries |
| Ctrl+B | Add a bookmark in the open book |
| Ctrl+− / Ctrl++ | Decrease / increase text size or PDF/DjVu/CBZ zoom |
| Ctrl+0 | Standard text size or 100% zoom |
| Alt+← / Alt+→ | Previous / next chapter, page or spread |
| F9 | Show or hide the table of contents |
| F11 | Enter or leave fullscreen mode |
| F10 | Reveal the hidden top bar and focus its buttons |
| Escape | Close a menu, cancel a gesture or leave fullscreen |
| Space / F8 | Start or pause auto-scroll in single-page and spread modes, including PDF, DjVu and CBZ |
| Shift+Space | Narrate / pause / resume with focus in the reading area |
| Ctrl+Shift+S | Stop narration |
| F1 | Open this guide |
| Ctrl+? (Ctrl+Shift+/) | Show keyboard shortcuts |
| Ctrl+Q | Close the main window |

Use + and − or enter a speed from 8 to 160 pixels per second before starting, during auto-scroll or on pause. The speed applies to all books and is saved across restarts.

In Reading, the arrow keys navigate even after you click a toolbar button,
a contents entry or the page slider. Text fields, open menus and dialogs keep
their usual arrow keys. Focus the reading area to use the other navigation keys.

| Reading keys | Action |
| --- | --- |
| ← / Page Up | Previous |
| → / Page Down | Next |
| ↑ / ↓ | Manual scrolling up / down. In PDF, DjVu and CBZ, scrolling continues on the adjacent page at its edge; in text books, on the adjacent chapter. |
| Home / End | Beginning / end of the current chapter or document page |
| Ctrl+Home / Ctrl+End | Beginning / end of the whole book |

Swipe left to advance or right to go back.
A custom binding for a Ctrl combination takes precedence over scrolling.
Shift variants keep GTK's normal text-selection behavior; Ctrl+C copies
selected text where the widget supports it. In the book-search field, Enter
moves to the next result and Shift+Enter to the previous one.
Numeric-keypad navigation keys work with Num Lock off; with Num Lock on,
digits remain digits. These reading commands also appear in the shortcut
reference; a Ctrl combination replaced by a custom binding is not shown
as a scrolling command.

## Help in a terminal

```sh
malferma-libro --help
malferma-libro --manual
malferma-libro --manual=ru
malferma-libro --manual=en
malferma-libro --manual=de
malferma-libro --manual=uk
malferma-libro --license
malferma-libro --version
man malferma-libro
```

The `man` command is provided by the optional `man-db` package. If it is
missing, install it with `sudo apt install man-db` or use `--manual` and
the built-in help, which work without `man-db`.

The application's informational commands require no GTK, running graphical
session, audio device or network access. `-h` is equivalent to `--help`.
Concise help uses Russian, German or Ukrainian for those locales and English
for all others. `--manual` selects the complete guide from the locale
environment, with the same English fallback. Use `--manual=ru`, `--manual=en`,
`--manual=de` or `--manual=uk` to choose one of the four guide languages
explicitly. In the graphical guide, the language selector defaults to
automatic selection, which follows interface-language changes immediately;
you can also choose any of the four languages there. `--license` prints
the complete original GNU GPL v3 text, rather than a summary.

GTK 4 chooses the graphical session from the system environment, including
DISPLAY and WAYLAND_DISPLAY. Unknown options are rejected with exit code 2.
Informational commands exit without opening any supplied books. Exit code 0
means success; code 1 indicates that the application could not start or
a required resource could not be read. Only one informational mode can be
selected in a single invocation.

## Data storage and backups

Choose **Back up library** in the main menu. One `.zip` file contains your
imported books, bookmarks, notes, and reading positions. On another computer,
choose **Restore library from backup** and select that file. Older TAR backups are also supported. You can also drop a single ZIP or TAR backup into My books, separately from books.

In an empty library, choose **Restore** to recover books, notes, bookmarks, reading positions, shelves and statistics. Otherwise choose **Add missing books**. New books come with their archived notes and bookmarks. Existing books keep their local data. Current statistics and shelves with matching names are preserved.

Preferences, imported fonts, and Piper voices
are not included.

New installations store data in `~/.local/share/malferma-libro/`, or
`$XDG_DATA_HOME/malferma-libro/` when XDG_DATA_HOME is absolute.
User books are not automatically moved or deleted.

It contains `library.json` with the library, settings, reading statuses,
last opened book, bookmarks, notes and reading positions; the recovery copy
`library.json.bak`; `books/` with managed book copies; the local cover cache
`covers/`; Piper voice models in `voices/`; and the temporary download
directory `downloads/`.

For a complete backup, close the application and copy the entire data
directory. Close the application before restoring it as well. Do not
replace a single JSON file without the corresponding books: entries refer
to local copies. The application can recover corrupted metadata from
the recovery copy and retains the damaged file separately for inspection.
If it reports a newer data schema, use a compatible application version.

Removing the package with APT does not delete the personal library from
your home directory. Cross-device synchronization and cloud storage
are not implemented.

## Format limitations and troubleshooting

The reader uses Cairo software rendering by default to avoid the reported
crashes when resizing the window or enlarging text. This setting affects only
the application process. An explicit `GSK_RENDERER` value takes precedence.
If you previously set that variable and crashes return, close the reader
completely and run `GSK_RENDERER=cairo malferma-libro`.

EPUB and FB2 are converted into text chapters with illustrations. Images fit
the reading column; select one to open a separate viewer. Use “Zoom in”,
“Zoom out” and “Fit to window” to adjust its size; the +, − and 0 keys
perform the same actions, respectively. Escape closes the viewer
and returns to the book. Illustrations do not change the text used by search,
narration, bookmarks or the page count across the book.

Use **Save** (Ctrl+S) to export the original PNG, JPEG or WebP without resizing or re-encoding. Explicit EPUB and FB2 captions appear with their illustrations.

EPUB supports local PNG and JPEG images, including raster images inside SVG
wrappers; FB2 and FB2.ZIP support embedded images from binary blocks. WebP
requires a suitable installed GdkPixbuf loader. Vector SVG artwork, external
images, original CSS, interactive elements and exact layout are not reproduced.
Reading a book does not download images from the internet. Missing, damaged,
unsupported or oversized illustrations do not prevent the text from opening.

Each illustration is limited to 8 MiB; encoded image data retained when
parsing a book is limited to 32 MiB. At most 512 distinct images and 2048 image references are
processed. Library covers are prepared separately.

TXT is displayed as text; PDF and DjVu preserve the page image and element
positions. DRM-protected books are not supported. The graphical interface
does not yet provide password entry for protected PDFs. Standalone DjVu
files and bundled books are supported; external-component documents must
be bundled beforehand.

Embedded PDF and DjVu links can jump to another page; Back and Forward revisit those positions. Clicking an HTTP(S) link opens it in your browser. PDF links also require `gir1.2-poppler-0.18`.

If a book will not open, check its format, file access and the application's
message. PDF requires `poppler-utils`; DjVu requires `djvulibre-bin`.
PDF/DjVu source files are limited to 64 MiB and 10,000 pages. These limits
protect application resources without changing the original book.

HTML/XHTML is converted to text without JavaScript execution, browser layout,
CSS or external file/image loading. Markdown uses CommonMark through
`markdown-it-py`: headings, lists, quotations, code blocks and emphasized
content become readable text. Supported links are active. HTML and Markdown show embedded PNG, JPEG and WebP data URIs and keep the alt text. Raw HTML in Markdown remains literal. A standalone `[TOC]` paragraph opens the reader's contents. Pipe tables are displayed row by row. Footnotes such as `[^1]` open next to the reference. HTML/XHTML and Markdown files are limited
to 64 MiB, with at most 32 × 1024 × 1024 decoded characters.
Complex markup nesting can exceed separate parser limits even in a smaller file.

Recognized EPUB and FB2 footnotes, and HTML/XHTML links marked as footnote
references, open beside the reference. Scroll long notes independently.
Press Esc, click the close button or click outside to dismiss the note.
Automatic scrolling pauses while the note is open.

CBZ is a ZIP archive of page images. PNG and JPEG are supported; WebP requires
a suitable installed GdkPixbuf loader. Pages use natural path/filename order,
so 2 comes before 10. Hidden files and `__MACOSX` entries are skipped.
ComicInfo.xml can supply a title and author. Images are loaded one page at a
time; CBZ has no text, search or narration. The archive limit is 512 MiB,
expanded entries total at most 1 GiB, with at most 10,000 pages and 20,000 ZIP
entries. Each source image is limited to 32 MiB, 32 MiPixels and 16,384 pixels
on either edge. Display rendering has the shared limit of 4096 pixels on
the longest edge and 12 MiPixels.

EPUB/FB2 and OPDS covers support PNG and JPEG up to 4 MiB, with neither dimension above
4096 pixels and at most 4 MiPixels in total. Unsupported, oversized
or damaged images are skipped; the book itself remains available.
A CBZ cover is prepared separately from the first valid image among the
first 32 pages, scaled to at most 1024 pixels on the longest edge. Source-page limits are listed
above; later pages remain available for reading.

If the interface will not start, Debian 13 and Ubuntu 24.04 require `python3-gi`,
`gir1.2-gtk-4.0` and `gir1.2-adw-1`; the vector logo requires
`librsvg2-common`. When running from source, use the system
`/usr/bin/python3`; Markdown uses `python3-markdown-it` and `python3-mdit-py-plugins`.
Concise help and the guide are available without these
graphical dependencies. If narration is unavailable, check Piper in the
selected Python environment, the installed model for the required language,
and `paplay` or `aplay`. If PDF/DjVu search is unavailable,
check for a text layer. If OPDS will not open, check the network and make
sure the URL identifies an OPDS catalog rather than an ordinary library
web page.

## Licenses and application information

The source code is distributed under GPL-3.0-or-later. The complete GNU GPL v3
text is supplied in LICENSE and is available with `malferma-libro --license`.
The “About” window shows the standard GPL notice. Permission to use a later
GPL version is stated in the project's licensing metadata.

The logo and derived icons, including vector artwork, are distributed under
GPL-3.0-or-later with the project owner's confirmation; the permission record
is in LOGO_LICENSE.md. Fonts retain SIL OFL 1.1; their license texts and
attributions are in FONT_LICENSES.md and the font files. AppStream metadata
is licensed under CC0-1.0. Resource origins and the licensing review are
described in LICENSE_AUDIT.md.
Piper and voice models retain their own licenses. Model sources and terms
are described in PIPER_LICENSES.md; the application license does not
relicense separate voice models.

Third-party system libraries retain their own licenses. The program is
provided without warranty to the extent specified by the GPL.

This guide is distributed under GPL-3.0-or-later.


## System and custom fonts

Book font preferences list the installed font families and support search. Add font… imports a local TTF or OTF file (up to 32 MiB) into the reader’s private user data folder. The original file can then be moved. Fonts load immediately and on later launches. Remove added font deletes only the reader’s copies of the selected family and restores Noto Serif; system fonts remain installed. Font preview shows the selected family. PDF, DjVu and CBZ retain their original document fonts.

## Auto-scroll

Click the auto-scroll button in the bottom bar to start or stop scrolling. Click the number next to it. Use + and − or enter a value from 8 to 160 pixels per second. You can adjust the speed while stopped or scrolling, and the reader remembers it. In both layouts, Space in the reading area and F8 also toggle auto-scroll. DRM-free MOBI requires libmobi-tools.

## Reading tools

Use the button beside the library filter to show the shelves. In narrow windows the sidebar overlays the books and closes when you select a shelf. Its name appears in the header. Quotes, statistics and the EPUB converter stay at the bottom of the sidebar as you scroll. Click the star to mark a favorite. Pin a catalog in the online library to keep it near the top.

Select a passage and choose a color. In Quotes, search your notes and open a match to return to the book. PDF and DjVu need a text layer for text selection. Open Search and expand **Page text** for text quotes. Where copying is permitted, select available text directly on the PDF page and press **Ctrl+C**. Press **Esc** to clear the selection. Hold **Shift** or enable **Select area** in the PDF context menu to select a region instead. Drag a rectangle in PDF, DjVu or CBZ to save a PNG or recognize text with optional Tesseract and language data.

Set a daily goal in My Statistics and select a calendar date to see its reading time. Set the sleep timer by time, page count or chapter end to stop narration and auto-scroll. Library ZIP backups include shelves, quotes, statistics and the goal.

## Print and PDF

Press Ctrl+P to select pages, chapters, paper, margins, type and footnotes. Save as PDF in the preview exports that layout. The main menu exports the complete book. Booklet mode arranges two pages per side. Check short-edge duplex in the printer dialog and avoid applying booklet layout twice. Print selections, illustrations, page regions and filtered quotes from their respective menus.

## Scanned books (PDF, DjVu, CBZ)

Open Scanned books in the page menu. Choose original, automatic or manual
margins. Automatic cropping keeps the full page when uncertain; adjust the
manual frame with its corners or the four percentage controls. Apply a frame
to the current, all, odd or even pages. Split a scanned spread, adjust its
fold and reading order, and turn the two halves separately (also with
auto-scroll). Original page numbers are unchanged. Continuous strips support
cropping, but are temporarily unavailable during splitting. The adjacent
original-page button temporarily restores the full sheet. Contrast and
brightness adjustments are display-only. The book remembers settings,
zoom and half; printing, export and copied regions use the source data.

## Quote actions

Selecting a row in My quotes opens an action menu instead of opening the book.
Jump to the quote, copy, edit its note and color, print or export that quote.
Removal requires confirmation. In a PDF with a text layer, selecting text
directly on the page offers to save a quote. The text and precise line
regions are saved without OCR; the highlight remains in source-page
coordinates when rotating, cropping or splitting a scan. Ctrl+C remains
available. You can also save a quote from the selection context menu.
Scanned pages without a text layer still support region selection and OCR.

## PDF and DjVu links

Click an embedded link to reach its destination. Right-click an internal link and choose Preview link to inspect the destination without leaving your current position. Web links can be opened or copied. Back and Forward remember the viewport, zoom and split half. Dragging to select text does not follow a link. Link maps are loaded before text geometry. Document actions that execute commands or open local files are not supported.

## Interface organization

The current section is highlighted in the top toolbar. The main menu groups book actions, library management, settings and help. Rotation is displayed only for paged books. The context menu offers actions appropriate to a link, text selection or page region.

Settings has five tabs: Interface (toolbars and startup), Reading (page appearance, typography, layout, gestures and rotation), Accessibility, Narration and Keyboard shortcuts. Page brightness and contrast use consistent sliders. Auto-scroll speed remains in its bottom-bar menu. Quotes and statistics are grouped after the library shelves.

Settings reopen on the last tab you used until you quit the app. In Reading, use Typography for first-line indentation, justification and hyphenation. Reading navigation groups page turn animation and mouse gestures.

**Reading style.** Choose a style for all text books or override it for the open book. Use global style follows the shared selection. Default uses your regular typography settings. Custom saves line spacing, first-line indent, paragraph spacing and justification. The preview is approximate. Original files and fixed-layout pages are unchanged.

**Text books.** In font settings, choose Paragraph spacing, em. At 20 px, 0.5 adds 10 px after a paragraph. Automatic restores the original spacing. Under appearance, select a heading color and a page texture from Paper, Linen, Parchment or Canvas. The reader adjusts heading colors too close to the background. High contrast temporarily disables both customizations.

## Convert to EPUB

Drop files into the converter window. For one book you can edit the title, author, language and cover. Page options appear for PDF, DjVu and CBZ.

In My books, open a book's actions menu and choose **Convert to EPUB**. The Library section of the main menu opens the batch converter. The converter displays only its queue. Choose **Add from library…** to search by title or author and select books; results are paged in groups of ten, and selections persist across pages and searches. **Add files…** opens the system multi-file picker. Remove items from the queue without deleting originals. Source books, bookmarks and reading progress remain unchanged.

Choose **Add folder…** or drag a folder into the converter to search it and its subfolders for supported books. Hidden entries and symbolic links are skipped. Cancelling the search leaves the queue unchanged. Review the list and choose **Convert** to create one EPUB per book.

**Add to My Books** is selected by default. To save EPUBs without adding them to the library, select **Export**, choose a folder and click **Convert**. The folder applies to the whole queue. Existing files are preserved by numbering new copies, such as Book (2).epub. The results show the saved paths. To save a separate file, use **Save EPUB copy…** in an EPUB book's actions.

For one book, choose a PNG or JPEG cover up to 4 MiB and 4 megapixels. Reset the selection to use the original cover where available. Inline illustrations are preserved.

The EPUB includes both EPUB 3 navigation and a matching NCX for older readers. Readers that support EPUB page lists can jump to original PDF, DjVu and CBZ page numbers, even after range selection or paragraph merging. Right-to-left languages use right-to-left page progression.

**Book structure.** In TXT and in PDF or DjVu without an authored outline, the converter looks for standalone part, chapter and section headings. For example, “4.1 Origins” can appear under “Chapter IV”. In TXT, repeated short uppercase headings followed by substantial text can also appear in the contents. Review ambiguous cases manually.

**Columns and margin notes.** When reflowing PDF and DjVu pages, the converter uses available line coordinates. It reads columns in sequence up to a spanning heading or block. Narrow small-print side notes follow the nearest paragraph. OCR uses recognized word positions to order columns. Check complex tables and pages with unclear gutters. Choose image pages for an exact visual layout.

When reflowing PDF and DjVu, the converter builds tables from three or more aligned rows with numerical data or known column labels. Standalone formulas made of recognized characters get separate blocks. Check merged cells, stacked fractions and scans without text layers. OCR can correct one similar Latin letter, 0 or 3 in a lowercase Russian word if a confident reading of the word occurs on the same page.

**Footnotes after OCR.** The converter matches bracketed numbers, superscripts, asterisks, † and ‡ to small-print notes at the bottom of the same page. Each reference has a return link. If several notes on one page use the same marker, their text stays in place without an inferred link. Check pages manually if OCR missed a marker entirely.

When reflowing PDF and DjVu, the converter also checks the first footnote at the bottom of the next page. A unique matching marker on the previous page with no local reference on the current page can receive a link and a backlink. This requires line coordinates and both pages in the selected range. Paragraph reconstruction considers punctuation and prepositions before names and dates.

**Scan cleanup.** With **Reflow document text** enabled, the converter removes isolated lines of scan debris and stray byte order marks in OCR text. **Remove repeated headers and footers** also removes recurring margin labels and sequential page numbers from PDF, DjVu and OCR output. This requires text coordinates and at least three pages in the selected range. The original page numbers remain in EPUB navigation. Turn off header removal to keep printed numbers in the text.

The converter formats paired straight quotes, dashes and nonbreaking spaces in Russian text. If the language is unknown, it uses Cyrillic as a cue. EPUB styles indent consecutive prose paragraphs. FB2 stanzas and epigraphs keep their grouping. In TXT, PDF and DjVu, detection of short stanzas and quotations with a separate attribution such as “— А. Пушкин” depends on preserved line breaks.

Before saving, the converter compares prepared text with EPUB sections and checks separately stored footnotes. It ignores spacing, line breaks, quotes and dashes. Warnings list affected EPUB section numbers or a count of suspect footnotes. Section numbers can differ from original chapters and page numbers. Conversion stops if paragraph reconstruction changes the text. This check cannot detect text missed by OCR.

Choose “Edit contents” beside a queued book. A temporary EPUB is generated for the selected range. Select an entry to change its title, level or destination. Add inserts a new entry after the selection. Name it and select a paragraph or section. Remove deletes only the entry. Keep at least one entry. Reset restores the automatic contents. Apply saves edits for this queued book. Close without applying to discard changes. Review the contents again if the page range or structure changes.

For a single book, expand Metadata and open Publication details. Set the series, volume number, publisher, publication year, ISBN, genre and multiline description. Blank fields retain available FB2 and HTML metadata during conversion. Re-enter the volume when changing series. Use a four-digit year. ISBN-10 and ISBN-13 checksums are verified. Spaces and hyphens are accepted. Batch conversion keeps each book’s metadata separate.

In Cover design, Automatic preserves existing covers and creates missing ones, using a consistent style for each series. Original only disables generation. Midnight, Linen and Garnet replace the cover in the output EPUB. A manually selected image takes priority. You can override the style for individual books. Check the cover at the start of the EPUB preview. Covers are generated locally at 1200 × 1800 pixels.

Under Conversion profile, use + to save current settings under a name. Select a profile to apply it. The last choice is remembered. The controls update, rename or delete a profile and restore defaults. Profiles include mode, image quality, size target, OCR language, text and illustration settings and cover style. Book metadata, selected image, contents, page range and export folder stay separate. Restored queues keep their own settings.

Long TXT chapters split at paragraph boundaries into files targeting 240 KiB. Only the original sections appear in the contents. A single oversized paragraph stays intact.

The built-in converter works locally without an external conversion engine. Supported input: FB2/FB2.ZIP, DRM-free MOBI and AZW/AZW3, TXT, HTML, Markdown, DOCX, ODT, RTF, PDF, DjVu and CBZ. It creates EPUB 3 with available headings, contents, notes, internal links, illustrations and metadata. Supported semantic markup, lists and tables are retained in HTML, Markdown and Office documents; long documents are split at headings. For HTML or Markdown with separate image files, select the original with Add files…: only local images from its directory and subdirectories are read. Remote resources are not fetched and embedded executable Office objects are unsupported.

**Reprocess EPUB.** Choose **Reprocess EPUB** from the book menu or drop the file into the converter. Edit metadata or the cover and save a separate copy. Blank fields keep their original values. The EPUB version (2 or 3), chapters, styles, fonts, illustrations and navigation are retained. The contents editor is disabled for this operation. Signed, encrypted and multiple-rendition editions are unsupported. Use **Save EPUB copy…** for an exact copy.

**Collections.** Add at least two books to a new queue and enable Combine into one EPUB. Enter a title and use the up arrow to change the order. Each book gets its own section in the table of contents. Choose the library or export to a folder. The result uses one reflowable layout, so original formatting can change. Originals are kept. Restart the collection from the beginning after closing the application.

**Splitting into volumes.** Add one book to a new queue, enable Split into volumes and select 2 to 20 volumes. The converter prefers contents entries, then chapters and finally paragraph breaks. Choose fewer volumes if there are too few boundaries. Each volume has its own contents and number. Cross-volume links become notes naming the volume and section. Formatting may change. All volumes are checked before saving. Cancelling during publication leaves already saved volumes in the library or selected folder.

**EPUB recovery.** Add a damaged file directly to the converter and open the preview. The converter can restore the pointer to a unique package without changing chapters. For deeper damage it tries to rebuild an EPUB 3 from available chapters. Check the warnings, order and layout. If reading order is lost, the converter uses navigation and file names. Missing text cannot be recreated. Unreadable or unsafe archives produce no copy.

**CSS templates.** Choose one of four styles in the converter or keep Default to preserve existing EPUB styles. Adjust line spacing, first-line indent, paragraph spacing and justification. The sample is approximate and reader preferences can override the result. Expand CSS to edit the rules and save your settings in a profile. Fixed-layout pages are skipped. Only a subset of CSS is accepted, up to 4096 characters, without imports or external resources.

```css
body { font-family: serif; line-height: 1.3; }
p { text-indent: 1.2em; margin-bottom: 0.1em; }
h1, h2 { text-align: center; }
```

Open the EPUB converter with the second button from the left on the top bar (book with an arrow). The library sidebar and main menu open the same queue.

**Settings for one book.** With several books in the queue, click the gear on a row. For example, choose a page range and OCR language for one PDF and image mode for another. Select Apply. A highlighted gear marks settings that stay with this book even when the shared profile changes. Choose Reset in the book settings to use the shared settings again. The destination applies to the entire queue.

The reader controls line spacing in converted EPUBs. In Malferma Libro, select a recognized footnote number and close the popup to keep reading in place. In a reader that opens a separate notes page, follow ↩ or the linked number to return. Shared notes can have several return links. For TXT, PDF and DjVu, the converter can pair bracketed numbers with unambiguous definitions under a separate Notes, Footnotes or Endnotes heading. Image-only pages have no text links.

Choose an RTF file in the converter or drag it into the queue. Conversion preserves paragraphs, marked heading levels, basic emphasis, footnote text, ordinary web links and embedded PNG and JPEG images. Unicode and Windows-1251 are supported. Tables are flattened into rows of text. Page layout, fonts and complex drawings may differ. The converter does not fetch external files or run embedded objects.

**One book in two formats.** Newly converted EPUBs added to the library share a card with the exact source PDF if both are in the library. Choose a format from the card menu. The last format used opens by default. Switching formats restores the matching passage or the start of the corresponding page. Pages omitted from a partial conversion leave the EPUB position unchanged. Bookmarks and text quotes with notes are copied only for unique text matches. Copies can be edited or deleted independently. Originals are preserved. Image selections stay in the PDF.

The progress bar appears above the current cover when available. Select EPUB converter again to reopen the minimized window. Pause takes effect after the current book. Resume continues the queue. The estimate in HH:MM:SS starts after one book and excludes pauses. In the results, retry only failed books after fixing their sources or choose Save to… to copy all EPUBs to a folder. Each distinct book is copied once, including available results from a restored queue. Conflicting names receive a number. Cancelling leaves completed files intact.

Open the EPUB converter and drag a book card from the library into its window. To add several books, tick their checkboxes and drag any checked card. The queue skips duplicates. Originals stay in the library.

Settings appear beside the queue in wide windows and below it in narrow ones. When you add a second book, the converter keeps the first book’s title, author, language and cover until you remove that book. These edits return when it is the only book left. In a narrow preview, switch between Original and EPUB without converting again.

Preview is available for every input format. Text documents use approximate pages. For structured files the converter creates a temporary EPUB before displaying the sample.

**Full preview.** Choose Check whole book to build one temporary EPUB with your current settings and edited contents. For PDF, DjVu and CBZ the check covers the selected page range. Scans may take time. Search Chapters for a heading to jump to its target paragraph. The matching original position is approximate for flowing text.

Pages to review lists pages flagged during conversion and those with a highlighted replacement character (�). Select a page to compare it with the original. The report includes internal link checks and note counts. Navigation reuses the temporary EPUB. Closing the preview removes it. Check again after changing settings.

The results compare the EPUB with detected contents entries, images and note references before export. Repeated references count separately. A dash means the source count is unknown. Matching totals do not guarantee complete recognition. The link count includes EPUB navigation. Review the listed original PDF or DjVu pages for uncertain structure or missing or damaged text, even after OCR. For image pages, zero selects automatic sizing. A target in MiB lets the converter adjust JPEG quality across the remaining pages. A warning indicates an unmet target.

PDF, DjVu and CBZ offer automatic mode, text mode (no page-image fallback for missing text), and image pages (fixed-layout EPUB). For text-layer PDFs, the converter reconstructs column order, paragraphs and line breaks and preserves supported semantic font styles. Recurring margin labels can be removed. When illustration extraction is enabled, raster artwork and recognizable graphical areas, including diagrams and tables, are retained. Reliably matched text links, bookmarks and recognizable printed notes are preserved; links to explicit notes sections become footnotes, while bibliography links remain navigational. Complex diagrams, tables and unusual notes may require review. Choose image pages for exact visual layout. OCR uses installed Tesseract with a separate increased rendering resolution; automatic mode preserves the original page when recognition is unreliable.

**Automatic OCR language selection.** Choose Automatic under OCR language (optional). OCR is off by default. For each book the converter considers its declared language, available text and, with the osd model, the script of a scan. It uses up to three installed Tesseract models per pass and lists their codes in the report. If the declared model is missing, automatic page mode retains scans as images while text mode stops on a page without text. For uncommon languages or complex bilingual books, set the codes manually, e.g. `rus+eng`.

The separate converter window shows the current book, progress, warnings and results. Reading and library browsing remain available. Closing a busy converter minimizes it. Reopen it from the library or use Stop to cancel. A batch can pause after the current book. Choose Back to settings to return to the queue. Cancel at any time; completed books remain. Identical EPUBs are not added again and are counted separately. Each EPUB is reopened and checked, and individual failures do not stop the rest. Unavailable or unsupported source illustrations are reported. Large scans may need smaller ranges or lower image quality: output is limited to 64 MiB with 32 MiB of embedded raster images; an over-limit book is not partially imported.

TXT retains source text and derives a contents list from explicit chapter headings. Unambiguous publisher metadata or user overrides supply title and author. HTML retains a marked contents list, supported links and notes, including legacy Project Gutenberg notes. MOBI retains supported semantic styles. DRM and CBR are not supported by the built-in converter. Source files are not changed.
