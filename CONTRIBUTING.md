# Contributing

Contributions use GPL-3.0-or-later. Preserve third-party license notices and keep personal books, voices, settings and credentials out of commits.

## Report or test

Search existing issues, then use the [issue forms](https://github.com/gagafes/malferma-libro/issues/new/choose). Include the version and desktop environment. Use the [desktop checklist](docs/TESTING.md) to record test results.

## Develop

Use Debian 13 or Ubuntu 24.04 and the system Python. Install the [runtime dependencies](README.md#run-from-source), then run:

```sh
sudo apt install dpkg-dev python3-setuptools python3-wheel
make check
```

- Run `make gui-test` in a graphical session for GTK changes.
- Keep the four user guides in sync with their copies in `src/malferma_libro/assets/docs/`. Update the man pages when CLI behavior changes.
- Open a pull request against `main` with the change and its test results.
- CI runs automatically for pull requests and pushes to `main`. For a branch without a pull request, select that branch in the Actions tab and run the relevant workflow manually.

## Translate the interface

- Write source messages in English. Each other interface language has one `.po` file under `po/`, such as `de.po`, `uk.po` or `ru.po`. Put the translation in `msgstr`, keeping the English `msgid` and any placeholders intact.
- Run `/usr/bin/python3 -B packaging/translations.py --extract` after changing source messages. It updates the shared `po/malferma-libro.pot` template and the language catalogs. Leave missing translations empty so the app displays the English source.
- Run `make translations` to regenerate the `.mo` files shipped with the app, then `make translations-check` to verify them and see translation coverage.

## Build a release candidate

```sh
make release
(cd dist && sha256sum --check SHA256SUMS)
```

The version in `src/malferma_libro/__init__.py` and the Debian revision in `packaging/revision` determine the artifact filenames and release tag. Follow the [release checklist](docs/RELEASE_CHECKLIST.md).
