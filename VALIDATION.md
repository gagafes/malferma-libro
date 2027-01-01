# Release validation

## 0.10.0 preparation · Alpha 68 · 1 January 2027

Baseline [a195b44](https://github.com/gagafes/malferma-libro/commit/a195b44046bacbb177ff29dccd8006a953cd6a6b) precedes the documentation refresh. These are development results. Final release checksums and desktop acceptance remain open.

| Scope | Evidence |
| --- | --- |
| [Python checks](https://github.com/gagafes/malferma-libro/actions/runs/53110454143) | pytest passed 918 tests and skipped 191. Ruff, Bandit, Semgrep and pip-audit passed the configured checks. |
| [Linux job](https://github.com/gagafes/malferma-libro/actions/runs/53110454175/job/164462983304) | GTK passed 191 of 191 cases under Xvfb and 17 of 17 illustration checks at 200% scale. EPUBCheck and the native performance checks passed. |
| [Package checks](https://github.com/gagafes/malferma-libro/actions/runs/53110454175) | Debian 13 and Ubuntu 24.04 fresh installs and upgrades, Fedora 45 RPM and both portable architectures passed. |
| [Nura package](https://github.com/gagafes/malferma-libro/actions/runs/53110454175/job/164462982983) | The Alpine edge ARM64 container installed the APK and opened a book. Physical Nura hardware remains unverified. |
| Arch and Debian reference packages | Compared 237 installed files and their permissions. pacman read the Arch metadata. An installed Manjaro desktop session requires separate verification. |

Reference SHA-256 values for the original test downloads only

- DEB `0.10.0~alpha68-1` — `a321bdfb76016d9fff0f32aef80091c3b6036732d50d5e656067ca4b09eea6ec`
- Arch `0.10.0alpha68-1` — `720c6323bb096dfbcfec840846d0a4aa93e75b447b5760fc5e0022943888dc41`

Use the [release checklist](docs/RELEASE_CHECKLIST.md) for the approved release commit.

## Malferma Libro 0.8.0-1 · Compact statistics · 20 December 2026

The only installed file changed from the desktop-tested candidate below is stats_ui.py. The daily goal's Save button now moves below the input on narrow screens. The previous DEB failed the expanded font regression. The corrected package passed at 100% and 200% under Xvfb, including saving and reopening the goal from disk. All 30 statistics locales opened. The maintainer confirmed the corrected DEB on Xfce, including resizing and saving the daily goal. The earlier physical printer result applies to the preceding DEB.

- DEB SHA-256 `276bac9f35006e1a7d2907d4cf35b98dc6be8f9918e6733ef370bed2bda91aa8`
- Local RPM SHA-256 `4b803b9a6270cce9a6a6739e957f52e33e7b5c35de51faa9ddedde25cdb5b135`

## Malferma Libro 0.8.0-1 · Piper and Markdown update · 20 December 2026

This candidate replaces the Gutenberg build below. The package version remains 0.8.0-1. Reinstall the local DEB to replace an earlier candidate with the same version.

- The reader selected piper.voice on Piper 1.8.0 and piper_tts.voice on 1.9.2. Each engine produced valid 22,050 Hz WAV data with three local voices. The player was mocked for these checks. No listening test was performed.
- Local Debian 13 checks covered 443 core tests, 132 GTK cases and 15 extra illustration cases at 200%. One redirect test failed during concurrent builds and passed in a complete rerun with the original timeout.
- The x86_64 AppImage in extraction mode and the .run bundle opened a Markdown book under Xvfb. Both package manifests include markdown-it-py 4.4.0, mdit-py-plugins 0.8.0 and mdurl 0.1.2. The portable loader clears the bundled Python paths after startup so an external voice environment can use its own standard library.
- Clean installation and an isolated upgrade from 0.7.0-1 passed. The RPM passed digest verification. These local portable files are Debian 13 builds for testing. Use CI for Ubuntu-based portable release artifacts and aarch64 validation.
- The maintainer confirmed successful Xfce and physical printer tests on the exact DEB identified below. Verify the CI artifact against that hash before publication.

DEB SHA-256 `8afdf76656c3cfac92f3050493612a848bd03eb605ef3f67d3762de5e7a6d165`

RPM SHA-256 `bcd64f042c354557a0f95eddf021025a4f75fd97128a309f855903624aa5e90d`

## Malferma Libro 0.8.0-1 · Gutenberg footnote fix · 20 December 2026

This candidate supersedes the December 19 build. The package version is unchanged. For the earlier local build, reinstall the new DEB and restart the reader.

- In an isolated GTK session using the DEB payload, simulated clicks on all 23 references in an illustrated Moby-Dick EPUB opened the corresponding 22 notes. Compared dialog text with the XHTML after whitespace normalization. Closing each popup kept the chapter and reading position.
- Compared all 1,360 footnotes in an EPUB of The Autumn of the Middle Ages with the previous build. Text and offsets were unchanged. Chapter text and anchors in both books were unchanged.
- 441 core tests passed. Ten targeted GTK cases passed, including authored links, printed notes, the Gutenberg regression and print layout. All 30 translation catalogs passed validation. Clean installation and the isolated upgrade from 0.7.0-1 passed.
- Xfce and physical printer confirmations below apply to the December 19 package. Repeat desktop checks for the new hash before publication. The GitHub CI matrix is pending.

Current SHA-256 values

- DEB — `b6d833d149383f147607e42f4f076c16b86568b8e7182fcdb6fe8df1fc404684`
- RPM — `8195f3b6306dede04978b89542daad07b57329fe9bd43a7885f8fdcbcfa865b4`

## Malferma Libro 0.8.0-1 · 19 December 2026

Local release candidate on Debian 13 x86_64, GTK 4.18.6 and libadwaita 1.7.6. Graphical checks used Xvfb with Cairo rendering and disposable profiles.

| Check | Result and scope |
| --- | --- |
| Core | 440 tests passed. Six GTK classes excluded by the headless runner were exercised separately. |
| Desktop | 131 distinct native GTK cases passed, plus 15 illustration cases at 200% scale. After the last adjustment to custom font button wrapping, 15 affected interface, language and settings tests were repeated. |
| Rendering | Inspected 11 demonstration scenes including light, dark, compact, RTL and HiDPI layouts. Cyrillic glyph ink passed in single and facing pages. The simulated illustration save error produced GTK label measurement warnings. Error handling and the viewer recovery assertions passed. |
| Languages | 30 gettext catalogs, 641 entries each. Checked compilation, completeness, formatting fields and live print controls in all 31 interface languages. This was a technical check, without native-speaker review. Complete offline manuals and concise CLI help use English, German, Russian or Ukrainian. |
| Library | On 1,500 synthetic books in 60 collections, median sidebar filtering time fell from 464.9 ms in local11 to 120.1 ms in seven runs per version. |
| Page changes | Under concurrent test load, median key event to next GTK after-paint was 89 ms for one page and 115 ms for facing pages. The 95th percentiles were 116 and 221 ms. Each layout used 30 alternating Page Down and Page Up events after four warm-ups. These figures do not measure display refresh rate or full pagination. |
| Printing | Checked PDF text, captions, page count and geometry for A3, A4, A5 and Letter in both orientations. Checked a PDF page selection in native mode and at 150, 300 and 600 dpi. |
| Xfce desktop | The maintainer confirmed that the 0.8.0-1 DEB passed testing on a ThinkPad T410i running Xfce. |
| Physical printer | The maintainer tested the 0.8.0-1 DEB on a physical printer and reported no issues. |
| Upgrade | Installed into a disposable dpkg root with host dependencies and triggers disabled. Tested a clean install and a direct upgrade from the published 0.7.0-1 DEB. Checked book bytes, position, last book, bookmarks, notes, settings, OPDS, restart preferences, imported font and restoration of a 0.7 ZIP into a different folder. |
| Local checks | Desktop file and AppStream validation, Ruff, Bandit at medium severity/confidence, Semgrep at error level and pip-audit for the three declared PyPI dependencies. The Python audit excludes distribution packages. |
| Packages | DEB tested locally. RPM built with rpmbuild and checked with rpm -K. Both source archives contain the same files. |

Package SHA-256 values

- Published 0.7.0-1 — `a3e2814d531b4f721d2dc71700b6d98cc600d8d2fca808a4923537772208634c`
- Candidate 0.8.0-1 — `708cbfc52399d2e1be40d664bf981abc5dec11eae5c694f36a937dc30bb7f92e`
- Locally built RPM 0.8.0-1 — `f4ecd0d6fc4b977cbb41e5ee1960e4493bd0fd02e3aaa2dcf8b34524cdcee719`

Before publication, record the exact GitHub candidate commit, CI run and artifact hashes. Confirm the [release checklist](docs/RELEASE_CHECKLIST.md), including Debian and Ubuntu installation with dependency resolution, Fedora runtime and portable x86_64 and aarch64 builds. Compare the CI DEB with the desktop-tested SHA-256 above and repeat desktop checks if it differs.

## Malferma Libro 0.7.0 · 15 December 2026

The published upgrade baseline is `0.6.0-1`. Build
[49602515254](https://github.com/gagafes/malferma-libro/actions/runs/49602515254)
tested the candidate packages built from `7ef47179ec2992f2a9de8cb35b0505513bf68863`.

| Check | Result and scope |
| --- | --- |
| Desktop | The maintainer confirmed that the supplied `0.7.0-1` DEB installed and restored the reading position after restarting the reader. |
| DEB installation and upgrade | Debian 13 and Ubuntu 24.04 passed tests for installation and for upgrading a seeded library from `0.6.0-1`. |
| RPM | Fedora 45 x86_64 installed the RPM with DNF, opened a book, and passed the targeted Markdown footnote and HiDPI illustration tests. |
| GTK | 110 native GUI cases and 15 illustration cases at 200% in virtual X11 displays. |
| Portable | AppImage and `.run` opened a book on x86_64 and aarch64. AppImage startup in native FUSE mode also passed on both architectures. |
| Automated quality checks | [Pytest, Ruff, Bandit, Semgrep, and pip-audit](https://github.com/gagafes/malferma-libro/actions/runs/49602515431) passed on the same candidate. This is not a full native-dependency audit. |

- Desktop-tested DEB SHA-256: `a3e2814d531b4f721d2dc71700b6d98cc600d8d2fca808a4923537772208634c`
- Fedora-tested RPM SHA-256: `7addf11443d73b1e3d99c35c492fd4aeb94c647a60da6897a145e4841b20850d`

The publishing workflow must verify the desktop-tested DEB digest again and
run the checks on protected `main`. See the [release checklist](docs/RELEASE_CHECKLIST.md).

## Malferma Libro 0.6.0-1 · 12 December 2026

The release series started from local41. The upgrade baseline is the published DEB 0.5.0-4.

**Current candidate DEB SHA-256** `5f30b6bcce2a97190b587083aae9f804bace4626e8373bf3ff353a33f5b6fbba`

| Check | Result and scope |
| --- | --- |
| Translations | All 30 catalogs cover 527 messages. The 2,184 new entries were checked for omissions, technical names and correspondence with the compiled catalogs. Native-speaker review is separate. |
| Desktop | The maintainer confirmed successful desktop checks including Piper and FUSE for the preceding candidate. Two local Russian voices also produced 22,050 Hz WAV audio in a separate synthesis test. The digest above identifies the subsequent translation and layout update. |
| GTK | The first [build and upgrade run](https://github.com/gagafes/malferma-libro/actions/runs/49007112179) passed 53 native cases plus eight at 200% scale. A width warning remained with 64 px bars at 560 px window width. The compact layout now reduces padding and window control width so that the reading icons can still grow. Inspect the latest run for the final commit. |
| CI | The initial run covered clean installation and upgrades on Debian 13 and Ubuntu 24.04, and opening a book in .run and AppImage builds for x86_64 and aarch64, including native FUSE. [Quality and security](https://github.com/gagafes/malferma-libro/actions/runs/49007112089) passed on the same initial commit. |
| Profile upgrade | Books, positions, bookmarks, notes and custom OPDS sources survived the isolated migration. Automatic reopening is enabled once on upgrade. Explicit opt-out was verified after reopening. |
| Performance sample | Five runs per version with a 2,205,009-byte UTF-8 TXT file and a match at the end. Median load and search times were 438 ms and 62 ms in 0.5.0-4, 415 ms and 52 ms in the initial candidate. This is a local sample under varying load. |

For publication, use the [workflow results for the exact release commit](https://github.com/gagafes/malferma-libro/actions) and match the tested DEB against the build checksum.

## Malferma Libro 0.5.0-3 · 6 December 2026

**DEB SHA-256** `ebca5beb82fc48c82cdcc6af1b03d06ad1f62e9be3cac825f5ada403e0d2a2c8`

| Check | Result |
| --- | --- |
| [GitHub Actions #184](https://github.com/gagafes/malferma-libro/actions/runs/47619215684) | Passed for [`25aaec0`](https://github.com/gagafes/malferma-libro/commit/25aaec08610fe3362cda9ac221cf26271c3da71a). The DEB checksum matched the manually tested candidate. |
| Clean install and upgrade | Debian 13 and Ubuntu 24.04 passed. Upgrade from `0.1.2-1` preserved the seeded library, progress, bookmarks, notes, settings and OPDS catalog. |
| Tests | 323 offline tests and 48 translation catalogs passed. The separate display jobs passed 29 GTK scenarios and 8 illustration checks at 200%. |
| Manual desktop | The owner confirmed local testing in XFCE and GNOME. |
| OPDS | Project Gutenberg, English Wikisource and Unglue.it opened. Sample EPUBs downloaded and opened. |
| Static analysis | Ruff passed. Semgrep reported zero findings. Bandit reported no medium or high findings. |

Earlier checks for this release series include [Piper, AT-SPI and the Debian dependency audit](https://github.com/gagafes/malferma-libro/blob/25aaec08610fe3362cda9ac221cf26271c3da71a/VALIDATION.md#кандидат-050-1--6-декабря-2026). The Debian tracker reported 33 distinct CVEs for installed Python and Poppler packages in that audit. Applicability to the reader was not determined.

[Historical validation](https://github.com/gagafes/malferma-libro/blob/25aaec08610fe3362cda9ac221cf26271c3da71a/VALIDATION.md) · [Changelog](CHANGELOG.md) · [Desktop checklist](docs/TESTING.md)
