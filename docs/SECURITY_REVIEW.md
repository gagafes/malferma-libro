# Security review

| Boundary | Current checks |
| --- | --- |
| Book and image parsing | Size and structure limits for archives, markup and images. Native PDF, DjVu and MOBI helpers have process limits and timeouts. |
| OPDS | Bounded downloads and redirects. Automatic cover downloads require public IP addresses. Explicitly selected HTTP(S) catalog URLs can point to local servers. |
| Piper | The runtime and voice models are installed separately. Local narration processes text on the device. |
| Portable execution | The GdkPixbuf loader helper resolves inside the packaged runtime. Reader arguments are passed to the application unchanged. |
| Font import | Only local TTF and OTF files up to 32 MiB are copied into private storage. Fontconfig parses the file. Use fonts from trusted sources. |
| Releases | GitHub Actions checks the installed DEB. A separate [publication gate](RELEASE_SECURITY.md) checks the tested package checksum and protected release branch. |

Keep system libraries current and use voice models from trusted sources. Native helpers run with the user's permissions.

[Validation results](../VALIDATION.md) · [Historical security review](https://github.com/gagafes/malferma-libro/blob/25aaec08610fe3362cda9ac221cf26271c3da71a/docs/SECURITY_REVIEW.md)
