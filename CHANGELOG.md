# Changelog

## 0.10.0 (packages 0.10.0-1)

### EPUB conversion

- Open the converter in a separate window from the toolbar or library. Drag several books or a folder into the queue. Follow progress, pause, cancel or restore unfinished work.
- Set options per book, save profiles, edit the table of contents and preview the result next to the source. Check the complete conversion for missing text, illustrations and note links.
- Save directly to a folder, create a collection, split a book into volumes or try to recover a damaged EPUB. The source stays intact.
- Improve chapter detection, paragraph joins, typography and handling of columns, notes, simple tables and standalone formulas in PDF and DjVu. Choose OCR languages from installed Tesseract data.
- Customize covers, publication metadata and CSS. Keep linked PDF and EPUB copies together on one library card when the original PDF matches.

### Reading and navigation

- Open footnotes beside their markers. Browse up to 128 jumps per book and go back or forward from the bottom bar.
- Edit Day, Evening and Night profiles. Apply reading styles globally or per text book. Set the page texture independently of the surrounding area.
- Use auto-scroll in facing pages. Improve paragraph breaks, optical margins and optional Russian hyphenation.
- Save reading progress in the background. Improve compact panels, Breeze scrollbar sizing and page turns in PDF and DjVu.

### Packages

- Add a native Nura Linux edge package for aarch64. Keep DEB, Arch Linux, Fedora RPM, AppImage, .run and source archives.

## 0.9.0 (packages 0.9.0-2)

- Add an Arch Linux package alongside the DEB, RPM and portable builds.

- Start and stop auto-scroll directly from the bottom bar. The adjacent arrow opens a vertical speed slider, and the reader remembers the chosen speed.
- Put Online libraries before My books in the top toolbar.
- Use white pages on a Ceratopsian surround for new profiles. Restore both colors from Reading preferences. The window follows the system theme by default.

- Drag books into My books to keep local copies without opening them. Drop a ZIP or legacy TAR backup separately to review the restore action.
- Restore after removing the last book even when the previous index still lists it. Verify and reuse matching files left behind after an interrupted restore. Offer to add missing books to a populated library while preserving current bookmarks, progress and statistics.
- Drop files into the EPUB converter. Show formats and authors in the queue, adapt controls to narrow windows and group metadata and document options by source type.

- Stop polling idle reader windows on X11 and Wayland. Avoid duplicate line and page calculations while scrolling and preserve the new reading position when GTK finishes laying out images.
- Use square outer window corners with Cairo above 100% scale to reduce clipping work. Move controls to a second row before large icons and Plasma window buttons run out of space.
- Stop automatic scrolling at the requested page even when the next sheet finishes loading at the same time.
- Keep inline pictures visible until the resized raster is ready. Prioritize visible figures over prefetching, use the actual display scale and show embedded PNG, JPEG and WebP data in HTML and Markdown.
- Choose a cover for individual EPUB conversions. Preserve source page numbers, include matching EPUB 3 and NCX navigation, support right-to-left page progression and split long plain-text chapters at paragraph boundaries.

- Keep text and document pages still under the animated fold. Align scrolling with physical pixels and render PDFs at the actual Wayland display scale.
- Keep book navigation together on the second toolbar row in compact windows so large icons fit alongside Plasma window controls.
- Fill missing GTK icons in Breeze and Breeze Dark, including reading settings, keyboard shortcuts and area selection. Quotes and statistics now follow the text color in dark themes.
- Add a symbolic tray icon for KDE Plasma and match the X11 window class to the desktop launcher.

- Add batch EPUB conversion with a library picker, per-file results, and native support for DOCX and ODT. Reflow readable PDF text or preserve pages as images.
- Use consistent dialog sizes and make Up and Down scroll in text books.

- Group book start, page jump and book end in the header. Reset text size or page zoom between the zoom buttons. Hide narration controls on image-only document pages.

- Keep PDF text sharp during scrolling and across page boundaries by matching the display pixel grid. Preserve wheel velocity between successive notches in PDF, DjVu and CBZ.

- Smooth mouse-wheel movement in classic document mode. At a page edge, Up or Down and the wheel now continue at the nearest edge of the adjacent page, spread or scan half.

- Hold Up or Down to scroll PDF, DjVu and CBZ pages at a steady speed. Continuous scrolling now defaults to on for CBZ in single-page Fit width mode. Document page numbers appear only in the bottom bar.

- Accept exact 12% scan crops and avoid storing redundant page overrides when adjusting the image.

- Add reversible Smart Scans controls for PDF, DjVu and CBZ: automatic and manual crop, odd/even page margins, split scanned spreads, brightness and contrast, original-page preview, and per-book view persistence.
- Improve quote actions, PDF highlight geometry, and navigation to internal PDF and DjVu links.
- Reorganize reader menus and library actions, improve quote and scrolling stability, and smooth continuous document scrolling.
- Support arrow-key scrolling in fixed-layout documents.

- Select and copy text directly on eligible PDF pages, including rotated pages. Hold Shift while dragging or use OCR / PNG in the page context menu to select an image region.
- Move continuous scrolling to the page layout menu and page text to Search. Keep auto-scroll running across manual page turns, reduce per-frame work and distinguish narration with a speaker icon.
- Keep dialogs attached to the foreground reader window and restore focus on close.
- Read older EPUB packages with inert external declarations and legacy archive paths while rejecting traversal, aliases and custom entities.

- Keep zoom controls stationary when a background task starts or stops. Show routine page hints in the status area without covering the page. Warnings remain visible.
- Increase night-mode contrast for fixed-layout documents and cache up to four visible regions within a memory budget. Clear the cache on book changes or when night mode is turned off.

- Adjust auto-scroll speed before starting, while scrolling or on pause using a slider or numeric input. The reader remembers the speed across books and restarts.

- Prepare the next PDF, DjVu or CBZ spread in the reading direction and reuse finished frames on backtracking. Reduce cache sizes when available memory is low. Continuous scrolling refills adjacent pages sooner after a boundary crossing.
- Speed up library opens with short-lived, isolated PDF and DjVu workers. They start without a book or credentials, expire after 12 seconds and are disabled under memory pressure.

- Reduced time to first paint by overlapping isolated Poppler startup with PDF loading and starting DjVuLibre decoding of the requested page during reader layout.

- Added optional continuous scrolling for PDF, DjVu and CBZ in single-page Fit width mode. Each book remembers its setting. The viewer keeps only the current sheet and adjacent sheets in the scrolling window.
- Switched DjVu display to a persistent isolated DjVuLibre stream and PDF display to a reusable Poppler/Cairo renderer with a compatibility fallback. CBZ images and rotated pages reach GTK directly from memory. Printing and export remain separate.
- Enabled single-page auto-scroll and mouse wheel navigation at page edges for comics and DjVu. Switching to a spread pauses auto-scroll and hides its controls.

- PDF auto-scroll now follows pages and spreads, with a timed pause when the entire page fits. The mouse wheel moves between pages at their edges.
- PDF viewing now uses a bounded in-memory raster cache, background preparation of the next spread and parallel text extraction. Printing and export retain their original rendering path.

- Replaced the document menu’s nested fit selector with two inline buttons. The compact menu now closes on an outside click after changing page fit on X11. A document settings icon replaces the three dots.

- Added a per-book night mode for PDF, DjVu and CBZ. Only the on-screen view changes. Printing, PDF export, copied images and OCR use the original colors.

## 0.8.0 (packages 0.8.0-1)

### Library and catalogs

- Smart shelves group books by rules. You can mark favorites, create collections and track reading progress. Counting books in collections is faster.
- OPDS catalogs now support pinned sources, browsing history, breadcrumbs and a cover grid. You can open a book already in your library directly from the catalog.
- ZIP backups now include shelves, quotes, statistics and your daily reading goal.

### Reading and highlights

- Narration supports both Piper 1.9.2 and 1.8.0. You can keep your installed voices.
- AppImage and .run bundles include markdown-it-py 4.4.0 and mdit-py-plugins 0.8.0. DEB and RPM packages use the distribution's libraries.
- Footnotes in Project Gutenberg EPUBs open in a pop-up. Multiple references can point to the same note.
- Five muted highlight colors adapt to the page background. You can search quotes and notes, jump to them in the book and export them as TXT, Markdown or HTML.
- Select text in PDFs and DjVu files with a text layer. In PDF, DjVu and CBZ, you can select a rectangular area, add a note, copy the image or save it as a PNG. Local OCR requires Tesseract and the appropriate language packs.
- In some EPUBs without footnote links, the reader recognizes markers such as `[1]` and `[1*]` when it can match them to notes in the chapter.
- Headings use bold type and illustration captions use italics. Both keep the body text size and retain their original alignment when body text is justified. Line spacing is available in page settings.
- My statistics now includes an activity calendar, a daily goal, reading speed and a reading streak. A failed save no longer causes reading time to be counted twice.
- The sleep timer stops narration and auto-scroll after a set time, after a number of pages or at the end of a chapter. You can add a bookmark and hide the timer button on the bottom bar.

### Printing and interface

- Ctrl+P opens print preview. Choose pages, chapters, margins, fonts, footnotes and booklet layout. You can print a selection, an illustration or a collection of quotes.
- Save as PDF… exports the entire book from the main menu or saves the selected layout from print preview.
- Updated window titles, counters and buttons in the library and reading tools. Refreshed all 30 interface translations.

## 0.7.0 (packages 0.7.0-1)

### Reading and layout

- When switching from a PDF to a long text, GTK no longer processes the entire chapter to draw the first frame. Clicking before the text appears no longer leaves the page blank.
- After page turns in PDF, DjVu and CBZ, completed background tasks now release page images and text when you close the book.
- Poems, epigraphs and quotations have distinct styles in EPUB and FB2. Headings are easier to distinguish in EPUB, FB2, HTML and Markdown.
- If the first line of text will not fit below a heading, both move to the next page. This also works in two-page spreads.
- Automatic margins now take the selected font's metrics and size into account when calculating line width. The maximum width and manual mode are unchanged.
- Fixed thin strokes disappearing from letters while reading, including with custom fonts.
- Marked-up EPUB captions have a distinct style and stay with their illustrations when both fit on the page.
- Explicit illustration captions in FB2 and FB2.ZIP use the caption style without repeating the same paragraph.
- Save illustrations from the viewer in their original PNG, JPEG or WebP format without resizing or re-encoding.
- EPUBs reopen at the saved position after a font size change. Bookmarks and notes are preserved.
- When you resize the window, text pages align immediately with your reading position without scrolling through intermediate positions.
- The text page border now includes the page number strip. The bottom reading bar aligns with the page or spread and stays clear of the open table of contents.
- Added − and + buttons to the reading bar. First-line indentation and justification have separate settings. Scrolling over settings fields no longer changes values accidentally.
- In continuous single-page mode, Space and F8 start and pause auto-scroll. Shift+Space now controls narration. Auto-scroll starts at 14 pixels per second. You can change speed while scrolling, and partially visible illustrations stay on screen when you pause.
- Narrow settings windows show the full tab names and the selected page mode.

### Navigation and search

- Footnote pop-ups adapt to the text length and scroll for long notes. Markdown footnotes such as `[^1]` and explicitly marked HTML/XHTML footnotes open in the same pop-up. The pop-up omits return links.
- In long books, search results appear before layout finishes. Following a result keeps the selected line in view.
- Book search displays results in small batches so long lists do not delay typing or redraws.
- PDF and DjVu links can open document pages and web pages. Back and Forward let you retrace your jumps.
- Markdown lists once again show numbering and nesting clearly. Code uses a monospaced font, and block quotes stand apart from body text.
- A standalone `[TOC]` paragraph opens the table of contents. The same text inside quotes and code blocks is left alone. Links to the current Markdown file work after reopening it from the library.
- Fixed a jump to a different line when delayed layout finished after reopening a long text.
- Fixed FB2 illustration links, HTML links to the current file and navigation to repeated Markdown headings.
- The table of contents opens on the right for right-to-left books. In narrow windows, Esc closes it without shifting the text.
- Fixed the search panel closing when the pointer moved into it from a narrow, auto-hiding toolbar.
- Book search can ignore diacritics, so `cafe` also finds `café`.

### Security and packaging

- Added an RPM for Fedora 45. Reading MOBI files with the RPM requires `mobitool`. Portable builds already include it.
- Portable builds use their bundled PDF, DjVu and MOBI tools to avoid mixing decoder and library versions with those on the system.
- Quality and security checks now run on the testing branch. Installation and launch instructions include verifying the selected file's checksum before proceeding.

### Library and OPDS

- The magnifying glass in the top bar now handles all online library searches, across all catalogs or within a single source. Catalog buttons share a consistent style.
- Clicking outside the OPDS search window closes it again after using the catalog list.
- A single ZIP backup stores books, bookmarks, notes and reading positions. If the filename is already in use, the app warns you before copying books and leaves the existing file intact. You can still restore older TAR backups. Restore requires an empty library and never overwrites existing books.
- My books can now sort by Recently added. From an online catalog, you can add a book to the library or open it immediately.
- Catalog search shows results as they arrive. Going back restores the query, selected catalog and scroll position. If a download fails, you can choose another available format.
- Browse and search public OPDS 2.0 catalogs and download DRM-free books.

Updated the Russian, English, German and Ukrainian guides and the screenshot of a two-page spread in the README.

## 0.6.0 (DEB 0.6.0-1)

**After the update**, the last book opens automatically even if you previously disabled this option. To start in the library, turn off Open the last book at startup in settings. The app remembers your choice.

- Open DRM-free MOBI books and return to your last book at startup.
- Choose a single page, a two-page spread or automatic layout. Continuous mode supports auto-scroll with adjustable speed.
- Follow internal links and return to your reading position. Rotate PDF, DjVu and CBZ pages and fit them to the window.
- Adjust margins, hyphenation, colors and toolbar sizes. Search system fonts or add your own TTF and OTF files.
- My books now has a Continue reading card. Wide screens show books in two columns.
- Nine built-in OPDS catalogs are available. Search one catalog or all searchable sources at once.
- The ⏏ button opens Piper narration settings.
- The interface is available in 31 languages, including Japanese, Simplified Chinese and Korean. All 527 messages have translations in each of the 30 languages besides English.

## 0.5.0 (DEB 0.5.0-4)

- The header shows the book title and author on one line. Reading progress as a percentage now appears beside the page counter.

## 0.5.0 (DEB 0.5.0-3)

### Reading and interface

- The top bar is more compact. Back and Forward have separate buttons.
- A slider on the bottom bar lets you jump anywhere in a book. It uses virtual pages for text formats and document pages for PDF, DjVu and CBZ.
- The bottom bar is about 36 pixels high and contains the page counter and narration controls.
- The table of contents panel is narrower. In narrow settings windows, wide fields appear below their labels.
- The logo and icons use the high-contrast Ceratopsian Dark palette.

### Narration

- Play, Pause and Stop moved to the bottom bar. Eject opens a menu with language and speed settings and a shortcut to Piper voices.
- Added spacing between the button rows, voice status and help text in narration settings.

### Local library

- The book menu now asks for confirmation before removing a book. Removal deletes the library copy, its bookmarks and saved reading position. The original file stays intact.

### Online libraries

- Project Gutenberg, English Wikisource and Unglue.it are enabled by default. Upgrades add these sources to saved catalogs.
- Unglue.it now opens collections of popular and recently added books.

## 0.1.4 (DEB 0.1.4-1)

### Reading and interface

- In FB2 and EPUB, footnote links open the note over the book. Closing it returns you to the same reading position.
- All reading buttons remain on the toolbar. Related actions are grouped, narration controls have equal widths and the original spacing is preserved.
- A new setting lets you minimize to the system tray when closing the window. The tray icon menu can reopen the window or quit the app. Added support for context menus and grouped commands on XFCE panels.

### Piper narration

- Several rapid speed changes now take effect in a single update after a short pause.
- The popover closes before voice settings open. The voice list waits until selection is complete before refreshing. The list model is replaced when its contents change.

### Online library

- Custom catalogs persist between sessions. Opening the online library loads the last catalog that opened successfully. New sources appear in the list as soon as you add them.
- Sources appear in a grid of two or three columns. You can browse sections and download books.
- Global search queries saved catalogs and groups results by source as responses arrive. Errors appear under the relevant server. Each catalog shows the first 30 results and offers access to more when available.
- Added support for direct OPDS 1.x search links and OpenSearch descriptions that return Atom feeds. Improved compatibility with feeds that use HTML space entities in XML.

### Data on installation

New profiles start with an empty OPDS list. You choose which sources to add. In an empty library, the Project Gutenberg button adds the catalog only when clicked. Upgrades keep the existing profile's catalogs, books and settings.

## 0.1.3 (DEB 0.1.3-2)

- Cairo is now the default renderer to avoid crashes users confirmed when resizing the window or enlarging text. Explicit `GSK_RENDERER` settings still take precedence.
- Moved Play, Pause, Resume and Stop to the reading bar and removed duplicate menu items.
- Messages about a missing Piper installation or voice offer a shortcut to setup and remain visible until dismissed.
- Added checks for startup, resizing an empty window, redrawing text and controlling narration. Updated four guides and the command-line man pages.

## 0.1.3 (DEB 0.1.3-1)

- Background downloads of OPDS covers, including redirects, are restricted to public IP addresses.
- The on-disk cover cache is limited to 64 MiB and 2,048 entries. These limits also apply to previously cached covers.
- CI tests upgrades from the published `0.1.2-1` package on Debian 13 and Ubuntu 24.04, checking that books, reading positions, bookmarks, notes, settings and OPDS catalogs survive the upgrade.
- Updated testing, build and release documentation.
- Removed the GitHub statistics archive and its collection tool.
- Added a separate README to the DEB with links to four offline guides and command-line help.
- Fixed an intermittent Piper test failure on file systems with low-resolution `ctime` timestamps.

## 0.1.2 (DEB 0.1.2-1) — November 17, 2026

- To guard against CVE-2026-107705, the reader rejects PDF passwords longer than 127 bytes before starting Poppler. The limit also applies to passwords containing multibyte characters.
- Removed an unnecessary list copy when sorting the library.
- The GitHub statistics collector rejects HTTP redirects to protect its token.
- EPUB, CBZ metadata and OPDS now use `defusedxml` for XML parsing. The parser blocks entity declarations and external references and retains the limits on node count and nesting depth.
- Added `python3-defusedxml` as a DEB dependency.
- CI checks fresh installations and upgrades from the published 0.1.1-4 package on Debian 13 and Ubuntu 24.04, including preservation of the test library.
- Added Python quality and dependency checks, GitHub traffic archiving and snapshots of download counts.

## 0.1.1-4 — October 26, 2026

- Limited individual and combined URL lengths and the number of OPDS entries and links. Catalog parsing now responds to cancellation.
- Cancellation and the overall timeout stop OPDS and Piper network requests even while waiting for DNS, response headers or a slow data stream.
- Optional JPEG APP2/ICC profiles are removed before caching and decoding covers, illustrations and CBZ pages.
- The release workflow requires a protected `main` branch, verifies the current commit and checks that the tag does not already exist. A GitHub administrator configures the release environment rules separately.
- The app, AppStream metadata, desktop launcher and icon filenames now consistently use `io.github.malferma_libro.Reader`.
- Removed support for the previous project's data directory. No user files are moved or deleted.
- Prepared DEB revision 0.1.1-4 as an upgrade from the published 0.1.1-3 package. CI verifies the checksum of 0.1.1-3 before testing the upgrade. Earlier tags and release files remain intact.

## 0.1.1-3 — October 20, 2026

- Refined German translations for accessibility controls and updated the German guide to match.
- Fixed the initial illustration zoom level. Fitting the image now waits until GTK reports the actual window size.
- Added an English note on recovering the source code and a reusable checklist for manual desktop testing.
- Published DEB 0.1.1-3, matching source archives and checksums. The application version remains 0.1.1. The [validation report](https://github.com/gagafes/malferma-libro/blob/main/VALIDATION.md) and [release checklist](https://github.com/gagafes/malferma-libro/blob/main/docs/RELEASE_CHECKLIST.md) document automated installation and upgrade checks from 0.1.1-2, maintainer feedback and testing limitations.

## 0.1.1-2 — October 19, 2026

- Added screenshots taken on Debian 13 and a reproducible script for capturing them with a separate demo library.
- Fixed compatibility of image page flags with GTK/PyGObject on Debian 13 and added a native test.
- Covers and the Continue reading card no longer stretch to fill unused library space. Verified the compact layout.
- Packaged these fixes in a new DEB revision with matching source archives and checksums. The application version remains 0.1.1. Previously published release files are unchanged.

## 0.1.1-1 — October 19, 2026

- Acknowledged OpenAI Codex contributions in the README and DEB documentation. Retained the GPL and copyright notices for the code, fonts and logo.
- Tightened limits on archives, HTML and cover searches. Fixed handling of imported files replaced with a FIFO or symbolic link during import.
- Added memory and output file limits for PDF and DjVu processors, support for canceling HTML and Markdown parsing, and cleanup of OPDS error responses.
- Pinned GitHub Actions dependencies to specific commits. The [security review](https://github.com/gagafes/malferma-libro/blob/main/docs/SECURITY_REVIEW.md) documents the results and scope of testing.
- Released DEB revision 0.1.1-1 with matching source archives and checksums. The application version remains 0.1.1. Files from the earlier v0.1.1 release are unchanged.

## 0.1.1 — October 19, 2026

- Added inline raster illustrations in EPUB, FB2 and FB2.ZIP, including images inside EPUB SVG wrappers and books without text chapters.
- Illustrations fit the reading area. Clicking an image opens a separate viewer with zoom-in, zoom-out and fit-to-window controls.
- Images decode in the background with limits on queue length and memory use.
- Preserved original text offsets and chapter indices for search, narration, bookmarks, page numbers and previously saved reading positions.
- Translated viewer controls in all 48 translation catalogs and updated four guides. GTK checks run in separate processes, including at 200% scale.
- Updated the release number and direct DEB link in the README.

## 0.1.0

- Recovered the available desktop reader code and resources from a saved DEB.
- Created a single `malferma-libro` source tree with the `malferma_libro` module.
- Rebuilt the packaging, editable translations, tests and repository structure for publication on GitHub.
- Increased the interface font size and reorganized repeated menu items.
- Set the version to 0.1.0 at the project owner's request.

See [RECOVERY.md](https://github.com/gagafes/malferma-libro/blob/main/RECOVERY.md) for details and limitations of the recovery.
