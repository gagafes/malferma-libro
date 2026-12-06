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
- After editing `po/*.po`, run `make translations` to update the tracked MO files.
- Keep the four user guides in sync with their copies in `src/malferma_libro/assets/docs/`. Update the man pages when CLI behavior changes.
- Open a pull request against `main` with the change and its test results.

## Build a release candidate

```sh
make release
(cd dist && sha256sum --check SHA256SUMS)
```

The version in `src/malferma_libro/__init__.py` and the Debian revision in `packaging/revision` determine the artifact filenames and release tag. Follow the [release checklist](docs/RELEASE_CHECKLIST.md).
