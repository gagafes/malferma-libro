<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Desktop test checklist

Record the package version or commit, distribution, desktop, display server, scale, theme and interface language. Use an EPUB you can share with at least two chapters and an inline illustration. Mark each check **Pass**, **Fail** or **Not tested**.

| ID | Check |
| --- | --- |
| S01 | [Install](../README.md#installation-and-launch) and launch from the desktop menu. |
| S02 | Import and read a book. Remove its library copy and confirm the original file remains. |
| S03 | Restart the app and confirm Continue reading restores the selected passage. |
| S04 | Open the table of contents with F9 and jump to a heading. |
| S05 | Search for a passage and return to the position before searching. |
| S06 | Open an inline illustration, zoom it and return to reading. |
| S07 | Increase, decrease and reset text size. Check that the total page count stays stable. |
| S08 | Switch between light and dark appearance. Check the reading position. |
| S09 | Navigate with keys and Tab. Use the page slider to jump within the book. |
| S10 | Enter and leave fullscreen. Check the reading controls. |
| S11 | Resize and maximize the window. Check the toolbar, sidebar and open menus. |
| S12 | Toggle high contrast and bold text, and change line spacing. |
| S13 | Enable the reading magnifier and move the pointer over the book. |
| S14 | Check legibility and clipping at 200% or on another monitor, if available. |
| S15 | On Plasma, launch the pinned reader and check that its window groups under the same icon. Switch between Breeze and Breeze Dark. Check the tray, settings tabs, area selection, quotes and statistics. Repeat on XFCE with the system theme. |
| S16 | At 125% and 150% on Wayland, turn pages in both directions in EPUB and PDF. Check that letters stay still away from the fold. Zoom and slowly scroll a PDF in day and night modes. |
| S17 | On KDE with both X11 and Wayland, import and reopen EPUB, FB2, FB2.ZIP, MOBI, TXT, HTML, XHTML, Markdown, PDF, DjVu and CBZ. Check that every supported illustration and the surrounding text remain visible without flicker through zoom, page turns, window resizing and display scale changes. Compare with XFCE and Cairo. |
| S18 | Include ten small illustrations on one page. Drag the scrollbar to the end of a long illustrated chapter while images are loading. Check for missing pictures, placeholders during resize, jumps back and idle frame activity. |
| S19 | Convert with PNG and JPEG covers, reset the cover, and check a chapter larger than 260 KiB. Compare NCX with the EPUB 3 outline and follow original page numbers after reflow or range selection. Check RTL order and validate with EPUBCheck. |
| S20 | Drop several files including FB2.ZIP and a duplicate into My books on X11 and Wayland. Move the originals, restart and open the copies. Drop a ZIP or TAR separately. Check cancellation, restore after removing the last book and adding missing books twice without losing local progress. |
| S21 | Drop a text file and a PDF into the converter. Remove one, clear the queue and switch sources. Check metadata isolation and narrow layouts in light and dark themes. |
| F01 | Try other available formats. For PDF/DjVu/CBZ, check navigation and zoom. |
| P01 | With [Piper](MANUAL.en.md#narration) installed, open the speech menu and try play, pause, resume and stop. |
| A01 | If using Orca or another screen reader, check spoken labels and keyboard access. |
| O01 | Open an OPDS catalog, download a book and confirm it is available offline. |

Use the [test report form](https://github.com/gagafes/malferma-libro/issues/new?template=03_test_report.yml). Include step IDs, expected and actual results, with personal data removed. See [VALIDATION.md](../VALIDATION.md) for completed checks.

## Native performance and memory

See [Reader performance and memory](PERFORMANCE.md) for reproducible measurements and CI reports.

## Release 0.10.0

| ID | Action and expected result |
| --- | --- |
| R01 | Open an EPUB footnote while auto-scrolling in a spread. Check that the note fits at narrow widths, scrolling pauses and the history does not grow. |
| R02 | Jump via contents, search and bookmarks in two books. Restart, revisit jumps using the clock and move back and forward. A new jump replaces the forward path for that book only. |
| R03 | Edit Evening, cycle all five modes and restore user settings. Verify the page surround stays independent. Check the compact footer and Breeze scrollbars under X11 and Wayland. |
| R04 | Drop a folder and multiple library cards into the converter. Set a cover for one book, pause, cancel and restore the pending queue. Check that completed exports are not duplicated. |
| R05 | Compare the preview and whole-book check with a two-column scan. Inspect notes, tables, formulas and page joins. Export to a folder and confirm the library count does not change. |
| R06 | Add the converted copy of a matching library PDF. Check format switching, anchors and independent copies of matched bookmarks and quotations. |
| R07 | Reopen a large library after rapid scrolling, switching books and closing the application. Check the last saved location and responsiveness during background saves. |
| R08 | On Nura edge ARM64, verify the release digest, install the APK and open a book from the launcher. Record the device and display backend separately from the Alpine container run. |

## Upgrade and reading checks

- Compare shelf counts after changing collections. Export and restore a ZIP with highlights, notes, a reading goal and statistics.
- Check light, dark and right-to-left layouts. Test a narrow quote list, calendar and print preview at both 100% and 200%.
- Follow numbered EPUB notes. Select PDF and DjVu text and verify image regions after zoom and rotation. Test CBZ region export with and without Tesseract.
- Compare direct PDF export with a chapter preview. Check footnotes, filtered quotes, booklet order, cancellation and duplex output on paper.
- Check that the sleep timer stops narration and auto-scroll and that a restart does not duplicate reading time.

- Upgrade a disposable profile from `0.7.0-1`. Verify the last book, saved passage, bookmarks, notes, custom OPDS sources and imported fonts. Check automatic reopening both enabled and disabled.
- Back up a disposable library to ZIP and restore it into an empty profile; also restore an older TAR. Confirm a non-empty profile is not overwritten.
- Follow an embedded internal link in PDF and DjVu, then return to the same viewport. Reflow an EPUB in a wide/narrow window and verify the original passage remains visible.
- Search a single OPDS catalog and all catalogs; download, open and return to the results. Check large match lists with keyboard and mouse at normal and 200% scale.
- In EPUB and FB2, save an illustration from the viewer and compare it with the original file. In Markdown test standalone `[TOC]`, links across headings, and reopen to the saved paragraph.
- Load a DRM-free MOBI, follow an internal link and return. Change the text size and alternate between one page, facing pages and continuous reading. Toggle auto-scroll with F8 and interrupt it by hand.
- Check rotation and page seeking with PDF, DjVu and CBZ. Import and remove a test font, restart, and check that system fonts remain available.
- Switch between English, Cyrillic, Japanese, Chinese and Korean. Check the translated auto-scroll, page layout and font controls. Test English fallback with a missing catalog in a disposable profile.

## EPUB 3 conformance

The converter checks its own output before publication. Legacy EPUB imports and
exports of existing files keep their normal compatibility rules. The built-in
checks cover the structure emitted by the writers. For independent validation,
CI runs EPUBCheck 5.4.0 on fresh samples with notes and cross-chapter links,
illustrated HTML, RTF and fixed-layout pages. Errors and warnings fail this check.

To repeat the check offline, set `EPUBCHECK_JAR` to the absolute path of
`epubcheck.jar` from the extracted [EPUBCheck distribution](https://github.com/w3c/epubcheck/releases/tag/v5.4.0).
Keep its adjacent `lib` directory and use a Java runtime. From the repository root run

```sh
PYTHONPATH=src:tests python3 -m unittest -v test_converter_epub3
```

Without `EPUBCHECK_JAR` the tests exercise only the local structural checks.
