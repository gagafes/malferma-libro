<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Release publication controls

## Workflow gates

[Check and build](../.github/workflows/check.yml) publishes only after a manual request on protected `main`. The build, Debian, Ubuntu, Fedora RPM, Nura ARM64 and portable jobs must pass. The Nura job installs the local APK on Alpine edge and opens a book. The publishing job checks the expected versioned filename and digest before adding the APK to the release. The APK is unsigned. SHA-256 checks integrity and does not establish publisher identity. The DEB must match the SHA-256 supplied for the desktop-tested package. Both portable formats are built and tested for each architecture and verified against their build-job checksums before publication. The RPM is installed and exercised in Fedora 45 and verified against its build-job checksum before publication. The publication job uses the `github-release` environment and serializes attempts.

The [release guard](../packaging/release_guard.py) checks the exact checkout, current protected branch head and tag availability. An unavailable or malformed API response stops publication.

## GitHub settings

- [Protect `main`](https://github.com/gagafes/malferma-libro/settings/branches). Require an up-to-date pull request and successful `linux` and `Install and upgrade on Debian 13` checks. Disable force pushes and branch deletion.
- [Restrict `github-release`](https://github.com/gagafes/malferma-libro/settings/environments) to the `main` branch with zero tag rules. Review administrator bypass and release access before publishing.
- Review workflow changes and obsolete release-capable refs. The YAML gates apply to the workflow that runs. Repository permissions govern who can change workflows or publish directly.

Use the [release checklist](RELEASE_CHECKLIST.md) for publication and `PYTHONPATH=src:tests python3 -B -m unittest test_release_guard` for local verification.
