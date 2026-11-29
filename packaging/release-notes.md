Malferma Libro **0.1.3-1** updates background OPDS cover loading and the Debian package.

- Automatic OPDS cover requests and redirects are limited to public IP addresses. The disk cache is bounded to 64 MiB and 2,048 entries, including covers already on disk.
- The DEB includes a dedicated offline README linking to the English, Russian, German and Ukrainian user guides and the command reference.
- Release CI checks clean installation and upgrade from the published, checksum-pinned **0.1.2-1** DEB on Debian 13 and Ubuntu 24.04. The upgrade tests check books, reading positions, bookmarks, notes, settings and OPDS configuration.

Install the DEB with `sudo apt install ./malferma-libro_0.1.3-1_all.deb`. Release files include the DEB, matching ZIP and TAR.GZ source archives, and `SHA256SUMS`.
