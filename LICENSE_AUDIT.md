# Malferma Libro licenses

This document lists the project's materials and their licenses.

## AI assistance and attribution

The project was developed with assistance from **OpenAI Codex**. The idea,
requirements and project direction are by **Andrey Popovich**. This information
is also published in English in the README and included in the documentation
installed by the DEB package.

The reference to Codex describes the development process. It does not identify
AI as an author or copyright holder, transfer rights to OpenAI, or imply
OpenAI's endorsement of the project. It does not replace existing copyright
notices or add restrictions to GPL-3.0-or-later.
Whether a particular result created with AI assistance is eligible for copyright
protection depends on applicable law and human contributions; this document
does not determine that status.

## Licenses of distributed materials

| Materials | Terms and notices |
| --- | --- |
| Project code, translations, tests, documentation and build scripts | GPL-3.0-or-later; full text in [LICENSE](LICENSE) |
| Logo and derived icons | GPL-3.0-or-later; owner's confirmation and provenance in [LOGO_LICENSE.md](LOGO_LICENSE.md) |
| Nine bundled Noto/Liberation font files | SIL OFL 1.1; see [FONT_LICENSES.md](https://github.com/gagafes/malferma-libro/blob/main/FONT_LICENSES.md) and the original notices alongside the TTF files |
| AppStream XML | CC0-1.0; `project_license` in the XML separately describes the application's license |
| Separately installed system dependencies | The respective Debian packages' own licenses |
| Piper and models downloaded by users | Their own licenses; see [PIPER_LICENSES.md](https://github.com/gagafes/malferma-libro/blob/main/PIPER_LICENSES.md) |

Copyright notices and license terms are preserved in `packaging/copyright`,
`src/malferma_libro/assets/fonts/LICENSE-Noto.txt` and
`src/malferma_libro/assets/fonts/LICENSE-Liberation.txt`. The fonts are not
relicensed under the GPL. The owner confirmed the logo's free license on
17 October 2026; no legal copyright holder's name has been invented.

The DEB uses separate system packages for GTK, libadwaita, Python/PyGObject,
markdown-it-py, mdit-py-plugins (MIT), defusedxml, Poppler, DjVuLibre and libmobi. Portable AppImage and
`.run` bundles include copies of the required runtime components. The packaged
distribution copyright notices and `usr/share/doc/malferma-libro/runtime-packages.tsv`
identify their versions and source locations. Portable builds use the pure Python
wheels for markdown-it-py, mdit-py-plugins and mdurl pinned by SHA-256 in
`packaging/portable-markdown.json`. Their license files are retained alongside
the modules in `usr/share/malferma-libro`. The AppImage also includes
`appimage-runtime.txt` for its pinned runtime. The Piper runtime and model
weights are excluded from both the DEB and portable artifacts. Verification
of the model catalog relies on retained upstream information; it does not
establish rights to an arbitrary locally imported voice or book.

When distributing a DEB, provide the corresponding source for that same build,
including editable translations, assets, documentation and the build script.
`make release` creates a matching set of DEB, ZIP and TAR.GZ files.
The version alone does not prove that the source and binary package match:
retain the actual release checksums.

The provenance of the logo and its derivatives is documented in
[LOGO_LICENSE.md](LOGO_LICENSE.md). Editable SVG files with paths are included
in the source.
