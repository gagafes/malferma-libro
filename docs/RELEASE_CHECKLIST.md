<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Release checklist

1. Set an unused full package version and update the [release notes](../packaging/release-notes.md).
2. Review the upgrade baseline and its SHA-256 in [check.yml](../.github/workflows/check.yml).
3. Confirm **Check and build** passes on the candidate commit, including clean installation and upgrade on Debian 13 and Ubuntu 24.04. Review **Python quality and security** for the same commit.
4. Test the candidate DEB with the [desktop checklist](TESTING.md). Record the environment, results and DEB SHA-256 in [VALIDATION.md](../VALIDATION.md).
5. Check the [publication controls](RELEASE_SECURITY.md). On protected `main`, manually run **Check and build** with **Publish the checked build** enabled. Enter the tested DEB SHA-256 as `expected_deb_sha256`. Select `release` for a stable release.
6. Confirm the [release page](https://github.com/gagafes/malferma-libro/releases/latest) has the expected tag, DEB, both source archives and `SHA256SUMS` from the publishing run.
