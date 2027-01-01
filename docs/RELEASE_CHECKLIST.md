<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Release checklist

## Preparing 0.10.0 from Alpha 68

The frozen application baseline is [a195b44](https://github.com/gagafes/malferma-libro/commit/a195b44046bacbb177ff29dccd8006a953cd6a6b). Documentation updates affect packaged files. Build fresh artifacts from the approved release commit.

1. After approval, set the application version to `0.10.0` and check `packaging/revision`. Revision 1 gives package version `0.10.0-1` and tag `v0.10.0-1`. Verify tag availability. Align the README, [release notes](../packaging/release-notes.md), changelog, AppStream release date and translation headers with the final version. Compile all catalogs and check all four bundled manuals.
2. Run `make check`. The [workflow](../.github/workflows/check.yml) currently tests upgrades from `0.8.0-1`. Also verify upgrades from the previous stable `0.9.0-2` and Alpha 68. Back up the library and compare books, positions, notes, profiles and settings across the upgrade.
3. Require both GitHub workflows on the exact candidate. Check fresh and upgrade installs on Debian 13 and Ubuntu 24.04, Fedora 45 RPM installation, and portable startup on x86_64 and aarch64. Verify Arch package metadata and installation on Arch or Manjaro. Review distribution security advisories separately from pip-audit.
4. Verify the Nura edge APK installs and opens a book on Alpine edge ARM64. Test on a Nura device before claiming device compatibility. Confirm the APK uses the same release revision as the DEB and appears in the combined checksum file.
5. Follow the [desktop checklist](TESTING.md). Record the commit, environment, package versions, test results and checksums in [VALIDATION.md](../VALIDATION.md). Use the SHA-256 of the exact final DEB tested on desktop. An Alpha 68 checksum cannot authorize the release build.
6. Only after explicit publication approval, follow the [publication controls](RELEASE_SECURITY.md). Run **Check and build** manually on protected `main`, enable **Publish the checked build**, enter `expected_deb_sha256` and choose the stable release channel.
7. Check the release tag and all 11 assets. Expect DEB, Arch, RPM, Nura APK, two AppImages, two .run files, two source archives and `SHA256SUMS`. Verify all ten entries with `sha256sum --check --strict SHA256SUMS`.

## Build environments

The portable jobs build on Ubuntu 24.04 using the distribution packages
listed in [check.yml](../.github/workflows/check.yml). Install those dependencies
on a matching Linux build host and run `make portable` to build for its CPU.
The build downloads the three pure Python wheels listed in packaging/portable-markdown.json.
Check their PyPI hashes, dependency ranges and license notices when changing the pins.
Each bundle includes the runtime package and source-version manifest under
`usr/share/doc/malferma-libro/`.

Build the Fedora package with `make rpm` on a host with `rpmbuild`. The workflow installs and tests the resulting RPM in an isolated Fedora 45 container. The RPM uses the distribution libraries and leaves `mobitool` optional.
