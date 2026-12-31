"""Conservative EPUB repair on the converter's immutable, bounded snapshot."""

import posixpath
import re
from contextlib import closing
from pathlib import PurePosixPath
from urllib.parse import quote
from xml.etree import ElementTree as ET

from .books import (
    BookError,
    _Archive,
    _child,
    _children,
    _epub,
    _epub_navigation,
    _local,
    _reference,
    _xml,
)
from .covers import epub_cover
from .i18n import _
from .tasks import check_cancel

CONTAINER = "META-INF/container.xml"
XHTML = "application/xhtml+xml"
NCX = "application/x-dtbncx+xml"


def package_location(archive):
    """Only substitute a broken rootfile pointer if the target is unambiguous."""
    from .epub_converter import ConversionError

    if archive.names.intersection({"META-INF/encryption.xml", "META-INF/rights.xml"}):
        raise ConversionError(_("Encrypted book archives are not supported"))
    if "META-INF/signatures.xml" in archive.names:
        raise ConversionError(_("Unsupported conversion format."))
    try:
        container = _xml(archive.read(CONTAINER), CONTAINER)
    except BookError:
        container = None
    if container is not None:
        roots = [n for n in container.iter() if _local(n.tag) == "rootfile"]
        if len(roots) > 1:
            raise ConversionError(_("Unsupported conversion format."))
        if roots and roots[0].get("full-path"):
            path = _reference("", roots[0].get("full-path"))
            if path in archive.names:
                return path, {}
    candidates = [p for p in archive.names if p.lower().endswith(".opf")]
    if len(candidates) > 1:
        raise ConversionError(_("Unsupported conversion format."))
    if not candidates and CONTAINER not in archive.names and "mimetype" not in archive.names:
        raise BookError(_("The EPUB contains no book description"))
    path = candidates[0] if candidates else "recovered.opf"
    root = ET.Element("container", version="1.0", xmlns="urn:oasis:names:tc:opendocument:xmlns:container")
    ET.SubElement(ET.SubElement(root, "rootfiles"), "rootfile", {
        "full-path": path, "media-type": "application/oebps-package+xml",
    })
    return path, {CONTAINER: ET.tostring(root, encoding="utf-8")}


def _natural(path):
    return [part.zfill(20) if part.isdigit() else part for part in re.split(r"([0-9]+)", path.casefold())]


def _recover_structure(archive, opf, root, token):
    """Build a temporary reading model, never publish the synthetic package."""
    from .epub_converter import MAX_PAGES

    lost = []
    docs = {}
    navigation = []
    manifest = _child(root, "manifest")
    spine = _child(root, "spine")
    if manifest is not None:
        for node in _children(manifest, "item"):
            check_cancel(token)
            key, href = node.get("id"), node.get("href")
            if not key or not href:
                continue
            if key in docs:
                raise BookError(_("Duplicate ID in the EPUB file manifest"))
            path = _reference(opf, href)
            media = node.get("media-type")
            if "nav" in node.get("properties", "").split() or media == NCX:
                navigation.append((path, media))
            elif media in {XHTML, "text/html"}:
                docs[key] = path

    order = []
    if spine is not None:
        for ref in _children(spine, "itemref"):
            if ref.get("linear") == "no":
                continue
            key = ref.get("idref", "")
            if key in docs:
                order.append(docs[key])
            elif key:
                lost.append(key)

    # If the OPF vanished, look for conventional navigation documents and
    # local chapter files, excluding container metadata and hidden entries.
    if not docs or lost:
        for name in sorted(archive.names):
            check_cancel(token)
            path = PurePosixPath(name)
            if name.startswith("META-INF/") or any(p.startswith(".") for p in path.parts):
                continue
            if path.name.casefold() in {"nav.xhtml", "nav.html", "toc.xhtml", "toc.html"}:
                navigation.append((name, XHTML))
            elif path.suffix.casefold() == ".ncx":
                navigation.append((name, NCX))
            elif path.suffix.casefold() in {".xhtml", ".htm", ".html"}:
                docs.setdefault(name, name)
    candidates = set(docs.values())
    if len(candidates) > MAX_PAGES:
        raise BookError(_("Too many files in the book archive"))
    if not candidates:
        raise BookError(_("No chapters with text were found in the EPUB file"))
    inferred = not order or bool(lost)
    valid_nav = None
    for name, media in sorted(dict.fromkeys(navigation), key=lambda n: n[1] == NCX):
        check_cancel(token)
        try:
            item = (name, media, "" if media == NCX else "nav")
            links = _epub_navigation(archive, {"nav": item}, ET.Element("spine"))
        except BookError:
            lost.append(name)
            continue
        if links:
            valid_nav = item
            break
    if inferred:
        if valid_nav:
            nav_order = list(dict.fromkeys(link.path for link in links if link.path in candidates))
            if set(order).issubset(nav_order):
                order = nav_order
        order.extend(sorted(candidates.difference(order), key=lambda p: (_natural(p), p)))

    package = ET.Element("package")
    metadata = _child(root, "metadata")
    package.append(metadata if metadata is not None else ET.Element("metadata"))
    listing = ET.SubElement(package, "manifest")
    reading = ET.SubElement(package, "spine")
    # Archive-relative references are written into an in-memory
    # package at the archive root. The reader still enforces local paths.
    if valid_nav:
        path, media, props = valid_nav
        ET.SubElement(listing, "item", id="nav", href=quote(path),
                      properties=props, **{"media-type": media})
    linear = set(order)
    for i, path in enumerate(dict.fromkeys([*order, *docs.values()])):
        check_cancel(token)
        try:
            if not archive.read(path).strip():
                lost.append(path)
                continue
        except BookError:
            lost.append(path)
            continue
        key = f"doc{i}"
        ET.SubElement(listing, "item", id=key, href=quote(path), **{"media-type": XHTML})
        if path in linear:
            ET.SubElement(reading, "itemref", idref=key)
    if not len(reading):
        raise BookError(_("No chapters with text were found in the EPUB file"))
    return package, lost, inferred


def _missing_resources(archive, opf, root, token):
    missing = []
    manifest = _child(root, "manifest")
    if manifest is not None:
        for item in _children(manifest, "item"):
            check_cancel(token)
            href = item.get("href", "")
            if not href:
                continue
            try:
                target = _reference(opf, href)
            except BookError:
                # The reader handles external references. Never fetch them.
                continue
            if target not in archive.names or (
                item.get("media-type") in {XHTML, NCX, "text/html"}
                and archive.getinfo(target).file_size == 0
            ):
                missing.append(target)
    return missing


def open_source(path, token):
    """Try the original package first. Never relax ZIP or XML reader limits."""
    with closing(_Archive(path)) as archive:
        opf, updates = package_location(archive)
        check_cancel(token)
        try:
            root = _xml(archive.read(opf), opf, allow_doctype=True)
        except BookError:
            root = ET.Element("package")

        class View(_Archive):
            def read(self, name, **kwargs):
                if name in updates:
                    return updates[name]
                return super().read(name, **kwargs)

        missing = _missing_resources(archive, opf, root, token)
        try:
            if missing:
                raise BookError(_("The book is missing a file: {name}").format(name=missing[0]))
            spine = _child(root, "spine")
            if _child(root, "manifest") is None or spine is None or not _children(spine, "itemref"):
                raise BookError(_("The EPUB is missing metadata, a file manifest, or the chapter order"))
            book = _epub(path, cancel=token, archive_type=View)
        except BookError:
            package, lost, inferred = _recover_structure(archive, opf, root, token)
            updates[CONTAINER] = b'<container><rootfiles><rootfile full-path="recovered.opf"/></rootfiles></container>'
            updates["recovered.opf"] = ET.tostring(package, encoding="utf-8")
            book = _epub(path, cancel=token, archive_type=View, for_conversion=True)
            book.cover = epub_cover(archive, root, posixpath.dirname(opf)) or book.cover
            book.conversion_report["rebuilt"] = True
            book.conversion_warnings.insert(0, _("EPUB rebuilt from available content. Check completeness and formatting."))
            if inferred:
                book.conversion_warnings.append(_("Check the recovered chapter order."))
            for name in dict.fromkeys(missing + lost):
                book.conversion_warnings.append(_("The book is missing a file: {name}").format(name=name[:200]))
                if len(book.conversion_warnings) >= 9:
                    break
        else:
            try:
                correct_mime = archive.read("mimetype", limit=32) == b"application/epub+zip"
            except BookError:
                correct_mime = False
            if updates or not correct_mime:
                book.conversion_warnings.append(_("EPUB container repaired."))
        return book
