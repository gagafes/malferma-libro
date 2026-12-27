# The builder supplies the version and release from the same source as the DEB.
# The payload contains only shareable Python, data, and an interpreted launcher.
%global __os_install_post %{nil}
Name:           malferma-libro
Version:        %{reader_version}
Release:        %{reader_release}
Summary:        GTK ebook reader and OPDS library
License:        GPL-3.0-or-later AND CC0-1.0 AND OFL-1.1-RFN AND OFL-1.1-no-RFN
URL:            https://github.com/gagafes/malferma-libro
Source0:        payload.tar.gz
BuildArch:      noarch

Requires:       python3 >= 3.11
Requires:       python3-gobject >= 3.42
Requires:       python3-cairo
Requires:       python3-markdown-it-py >= 3.0.0
Requires:       python3-mdit-py-plugins >= 0.4.0
Requires:       python3-defusedxml >= 0.7.1
Requires:       gtk4 >= 4.8
Requires:       libadwaita >= 1.4
Requires:       fontconfig
Requires:       hicolor-icon-theme
Requires:       librsvg2
Requires:       poppler-glib
Requires:       poppler-utils
Requires:       djvulibre
# Fedora repositories may not provide the optional MOBI conversion tool.
Recommends:     /usr/bin/mobitool

%description
Malferma Libro is a GTK 4 reader for local books and OPDS catalogues.
It supports EPUB, FB2, HTML, Markdown and text as well as fixed-page PDF,
DjVu and CBZ. DRM-free MOBI requires the optional mobitool program.

%prep
# The Python release builder has validated and staged the payload.

%build

%install
install -d "%{buildroot}"
tar -xzf "%{SOURCE0}" --no-same-owner -C "%{buildroot}"

%files
%defattr(-,root,root,-)
%license /usr/share/licenses/malferma-libro/LICENSE
%doc /usr/share/doc/malferma-libro
/usr/bin/malferma-libro
/usr/share/malferma-libro
/usr/share/applications/io.github.malferma_libro.Reader.desktop
/usr/share/metainfo/io.github.malferma_libro.Reader.metainfo.xml
/usr/share/icons/hicolor/*/apps/io.github.malferma_libro.Reader.*
/usr/share/icons/hicolor/scalable/status/io.github.malferma_libro.Reader-symbolic.svg
/usr/share/man/man1/malferma-libro.1.gz
/usr/share/man/*/man1/malferma-libro.1.gz
