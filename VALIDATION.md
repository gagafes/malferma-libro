# Release validation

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
