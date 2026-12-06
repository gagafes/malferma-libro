# Release validation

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
