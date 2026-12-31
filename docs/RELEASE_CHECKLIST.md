<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Release checklist

## Current release candidate

Release `0.8.0-1` is the upgrade baseline for 0.9.0. Use the exact candidate commit and its CI artifacts. Record the full package version, commit SHA, tested DEB and RPM SHA-256 values and manual desktop results in [VALIDATION.md](../VALIDATION.md).

## Publication steps

1. Set an unused full package version and update the [release notes](../packaging/release-notes.md).
2. Review the upgrade baseline and its SHA-256 in [check.yml](../.github/workflows/check.yml).
3. Verify that the Nura edge aarch64 APK installs and opens a book on Alpine edge ARM64. Test on a Nura device before claiming device compatibility. Confirm **Check and build** passes on the candidate commit, including clean installation and upgrade on Debian 13 and Ubuntu 24.04 RPM installation and reading smoke tests on Fedora 45, and portable startup on x86_64 and aarch64. Require **Python quality and security** for the same commit. Check the distro security trackers and compare the actual portable manifests with package advisories; pip-audit does not cover native packages.
4. Test the candidate DEB with the [desktop checklist](TESTING.md). Record the environment, results and DEB SHA-256 in [VALIDATION.md](../VALIDATION.md).
5. Check the [publication controls](RELEASE_SECURITY.md). On protected `main`, manually run **Check and build** with **Publish the checked build** enabled. Enter the tested DEB SHA-256 as `expected_deb_sha256`. Select `release` for a stable release.
6. Confirm the [release page](https://github.com/gagafes/malferma-libro/releases/latest) has the expected tag, DEB, Arch package, RPM, the Nura edge aarch64 APK, both source archives, both AppImages, both `.run` bundles and `SHA256SUMS` from the publishing run.

Do not publish from a draft or use the previous candidate's checksum. Do not treat a successful test of an earlier candidate as final desktop acceptance.

The portable jobs build on Ubuntu 24.04 using the distribution packages
listed in [check.yml](../.github/workflows/check.yml). Install those dependencies
on a matching Linux build host and run `make portable` to build for its CPU.
The build downloads the three pure Python wheels listed in packaging/portable-markdown.json.
Check their PyPI hashes, dependency ranges and license notices when changing the pins.
Each bundle includes the runtime package and source-version manifest under
`usr/share/doc/malferma-libro/`.

Build the Fedora package with `make rpm` on a host with `rpmbuild`. The workflow installs and tests the resulting RPM in an isolated Fedora 45 container. The RPM uses the distribution libraries and leaves `mobitool` optional.
