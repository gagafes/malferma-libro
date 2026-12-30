"""Structural checks for the EPUB 3 subset emitted by the built-in writers.

These are deliberately stricter than the legacy reader. Reuse its bounded
archive/XML parsers, and retain only identifiers and links across chapters.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import re
import zipfile
from datetime import datetime
from urllib.parse import unquote

from .books import _reference, _xml, web_link
from .i18n import _
from .tasks import check_cancel

_OCF = "{urn:oasis:names:tc:opendocument:xmlns:container}"
_OPF = "{http://www.idpf.org/2007/opf}"
_DC = "{http://purl.org/dc/elements/1.1/}"
_HTML = "{http://www.w3.org/1999/xhtml}"
_TYPE = "{http://www.idpf.org/2007/ops}type"
_NCX = "{http://www.daisy.org/z3986/2005/ncx/}"
_MEDIA = {
    "xhtml": "application/xhtml+xml",
    "css": "text/css",
    "ncx": "application/x-dtbncx+xml",
    "png": "image/png",
    "jpg": "image/jpeg",
}


class InvalidEPUB(ValueError):
    pass


def _require(condition, member, field):
    if not condition:
        raise InvalidEPUB(
            _("EPUB 3 validation failed in {file} ({field}).").format(
                file=member, field=field
            )
        )


def _one(root, tag, member):
    nodes = root.findall(tag)
    _require(len(nodes) == 1, member, tag.rsplit("}", 1)[-1])
    return nodes[0]


def _package_path(archive):
    info = archive.getinfo("mimetype")
    _require(
        info.header_offset == 0
        and not info.extra
        and info.compress_type == zipfile.ZIP_STORED
        and archive.read("mimetype", limit=20) == b"application/epub+zip",
        "mimetype",
        "OCF",
    )
    name = "META-INF/container.xml"
    root = _xml(archive.read(name), name)
    _require(
        root.tag == _OCF + "container" and root.get("version") == "1.0",
        name,
        "container",
    )
    entry = _one(_one(root, _OCF + "rootfiles", name), _OCF + "rootfile", name)
    path = entry.get("full-path", "")
    _require(
        entry.get("media-type") == "application/oebps-package+xml"
        and path in archive.names
        and _reference("", path) == path,
        name,
        "rootfile",
    )
    return path


def _metadata(package, member):
    _require(
        package.tag == _OPF + "package" and package.get("version") == "3.0",
        member,
        "package",
    )
    meta = _one(package, _OPF + "metadata", member)
    identifiers = meta.findall(_DC + "identifier")
    primary = [node for node in identifiers if node.get("id") == package.get("unique-identifier")]
    _require(len(primary) == 1, member, "unique-identifier")
    identifier = primary[0]
    _require(
        identifier.get("id")
        and identifier.get("id") == package.get("unique-identifier")
        and (identifier.text or "").strip(),
        member,
        "unique-identifier",
    )
    _require((meta.findtext(_DC + "title") or "").strip(), member, "dc:title")
    _require(
        re.fullmatch(
            r"[a-zA-Z]{2,8}(?:-[a-zA-Z0-9]{1,8})*",
            meta.findtext(_DC + "language") or "",
        ),
        member,
        "dc:language",
    )
    modified = (
        _one(meta, _OPF + "meta[@property='dcterms:modified']", member).text or ""
    )
    _require(
        re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", modified),
        member,
        "dcterms:modified",
    )
    try:
        datetime.fromisoformat(modified)
    except ValueError as exc:
        raise InvalidEPUB(_("Invalid EPUB modification date.")) from exc
    return identifier.text, meta.findtext(
        _OPF + "meta[@property='rendition:layout']"
    ) == "pre-paginated"


class GeneratedPackage:
    def __init__(self, archive, cancel):
        self.cancel = cancel
        _require("mimetype" in archive.names, "mimetype", "OCF")
        path = _package_path(archive)
        package = _xml(archive.read(path), path)
        self.uid, self.fixed = _metadata(package, path)
        self.media = {}
        self.ids = set()
        self.targets = set()
        self.internal_links = self.toc_count = 0
        self.nav = None
        cover = None
        by_id = {}
        for item in _one(package, _OPF + "manifest", path):
            check_cancel(cancel)
            key, href = item.get("id", ""), item.get("href", "")
            _require(
                item.tag == _OPF + "item"
                and key
                and key not in by_id
                and key != package.get("unique-identifier"),
                path,
                "manifest id",
            )
            member = _reference(path, href)
            kind = item.get("media-type", "")
            _require(
                href
                and member in archive.names
                and member not in self.media
                and kind == _MEDIA.get(member.rsplit(".", 1)[-1]),
                path,
                href or "manifest href",
            )
            by_id[key] = member
            self.media[member] = kind
            props = item.get("properties", "").split()
            if "nav" in props:
                _require(not self.nav and kind == _MEDIA["xhtml"], path, "nav")
                self.nav = member
            if "cover-image" in props:
                _require(not cover and kind.startswith("image/"), path, "cover-image")
                cover = member
        _require(self.nav, path, "nav")
        _require(
            archive.names
            == set(self.media) | {"mimetype", "META-INF/container.xml", path},
            path,
            "manifest",
        )
        spine = _one(package, _OPF + "spine", path)
        self.spine = set()
        linear = False
        for ref in spine:
            target = by_id.get(ref.get("idref"))
            _require(
                ref.tag == _OPF + "itemref"
                and self.media.get(target) == _MEDIA["xhtml"]
                and target not in self.spine
                and ref.get("linear", "yes") in {"yes", "no"},
                path,
                "spine idref",
            )
            self.spine.add(target)
            linear |= ref.get("linear", "yes") == "yes"
        _require(
            linear
            and self.spine | {self.nav}
            == {name for name, kind in self.media.items() if kind == _MEDIA["xhtml"]},
            path,
            "spine",
        )
        if "toc" in spine.attrib:
            _require(
                self.media.get(by_id.get(spine.get("toc"))) == _MEDIA["ncx"],
                path,
                "spine toc",
            )

    def document(self, member, root):
        _require(root.tag == _HTML + "html", member, "XHTML")
        head = _one(root, _HTML + "head", member)
        _one(head, _HTML + "title", member)
        body = _one(root, _HTML + "body", member)
        if self.fixed and member in self.spine:
            viewport = _one(head, _HTML + "meta[@name='viewport']", member)
            _require(
                re.fullmatch(
                    r"width=[1-9]\d*,height=[1-9]\d*", viewport.get("content", "")
                ),
                member,
                "viewport",
            )
        if member == self.nav:
            toc = [
                n for n in body.iter(_HTML + "nav") if "toc" in n.get(_TYPE, "").split()
            ]
            _require(len(toc) == 1, member, "toc")
            listing = _one(toc[0], _HTML + "ol", member)
            _require(
                listing.find(_HTML + "li/" + _HTML + "a") is not None, member, "toc"
            )
            self.toc_count = sum(1 for _ in listing.iter(_HTML + "a"))
            for link in body.iter(_HTML + "a"):
                _require(
                    link.get("href")
                    and "".join(link.itertext()).strip()
                    and not web_link(link.get("href")),
                    member,
                    "nav href",
                )

    def node(self, member, node):
        _require(node.tag.startswith(_HTML), member, "XHTML")
        if "id" in node.attrib:
            key = node.get("id")
            _require(
                key and not re.search(r"\s", key) and (member, key) not in self.ids,
                member,
                "id",
            )
            self.ids.add((member, key))
        if node.tag == _HTML + "img":
            source = node.get("src", "")
            _require(
                "alt" in node.attrib
                and self.media.get(_reference(member, source), "").startswith("image/"),
                member,
                "img",
            )
        elif node.tag == _HTML + "link":
            _require(
                self.media.get(_reference(member, node.get("href", ""))) == "text/css",
                member,
                "stylesheet",
            )
        elif node.tag == _HTML + "a" and "href" in node.attrib:
            href = node.get("href")
            if not web_link(href):
                self._target(member, href)
                self.internal_links += 1

    def _target(self, member, href):
        target = _reference(member, href)
        _require(href and target in self.spine, member, "href")
        try:
            fragment = unquote(href.partition("#")[2], errors="strict")
        except UnicodeError as exc:
            raise InvalidEPUB(_("Invalid EPUB link.")) from exc
        if fragment:
            self.targets.add((target, fragment))

    def ncx(self, member, root):
        _require(root.tag == _NCX + "ncx", member, "ncx")
        uid = _one(root, _NCX + "head/" + _NCX + "meta[@name='dtb:uid']", member)
        _require(uid.get("content") == self.uid, member, "dtb:uid")
        points = _one(root, _NCX + "navMap", member)
        _require(len(points), member, "navMap")
        for index, point in enumerate(points.iter(_NCX + "navPoint")):
            if index % 512 == 0:
                check_cancel(self.cancel)
            self._target(member, _one(point, _NCX + "content", member).get("src", ""))

    def finish(self):
        for index, target in enumerate(self.targets):
            if index % 512 == 0:
                check_cancel(self.cancel)
            if target not in self.ids:
                _require(False, target[0], "#" + target[1][:80])
