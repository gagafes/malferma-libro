# Release validation

## Malferma Libro 0.6.0-1 · 12 December 2026

Local candidate on Debian 13 x86_64, Python 3.13, GTK 4 under Xvfb. The reference package was 0.5.0-4 from the published release. Candidate application code comes from local41.

**DEB SHA-256** `c694bbaeb2392e450ffd82e3f4f92c586f159b44394251a6c756cd01ad2eac3b`

| Check | Local result |
| --- | --- |
| Source and translations | 348 unittest cases passed. Two GUI classes were skipped by design and exercised separately. All 30 PO/MO catalogs matched 527 English messages. Six have all strings, 24 have 436 each. |
| Native GUI | All 53 cases passed across the original run and targeted reruns. Eight additional illustration cases passed at 200% scale. GTK and Adwaita logged width warnings during resize and shortcut tests. The reading view was inspected at 560 and 1180 pixels. |
| Static and dependency checks | Ruff E9/F, actionlint and desktop-file-validate passed. Bandit found no medium or high severity issues at the CI threshold. Semgrep reported zero findings with 65 rules on 69 files after the portable helper fix. pip-audit found no known vulnerabilities in the resolved Markdown and XML requirements. This check excludes distribution libraries and optional Piper. |
| Library upgrade | Package contents were extracted into isolated directories. The test profile from 0.5.0-4 retained the book, reading position, bookmark, note and custom OPDS source. Resuming the last book is enabled once on upgrade. Explicit opt-out was verified after reopening. |
| Delivery | APT simulated the upgrade from local41. Verified package payload checksums, CLI version and four guides. AppImage in extraction mode and the self-extracting .run file opened a test book under Xvfb. |
| Performance sample | Five runs per version with a 2,205,009-byte UTF-8 TXT file and a match at the end. Median load and search times were 438 ms and 62 ms in 0.5.0-4, 415 ms and 52 ms in this candidate. This is a local sample under varying load. |

Publication still requires the remote workflows on the candidate commit, including clean APT installs and upgrades on Debian 13 and Ubuntu 24.04, and the portable build matrix for x86_64 and aarch64. The local portable builds use Debian 13 libraries. Native FUSE mounting, audio playback and assistive technology need desktop verification.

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
