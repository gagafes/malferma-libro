"""Repackage readable EPUB 2/3 books while retaining the original spine and assets."""

from contextlib import closing
from datetime import UTC, datetime
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from defusedxml.minidom import parseString

from .books import _Archive, _reference, _xml
from .converter_css import MARKER, compile_css, style_document, stylesheet
from .converter_metadata import clean, isbn_number
from .converter_recovery import package_location
from .converter_report import finish_report, source_counts
from .covers import load_thumbnail, validate_cover
from .i18n import _
from .tasks import check_cancel, report_progress

DC = "http://purl.org/dc/elements/1.1/"


def _children(parent, name):
    return [n for n in parent.childNodes if n.localName == name]


def _text(node):
    return "".join(n.data for n in node.childNodes if n.nodeType in (n.TEXT_NODE, n.CDATA_SECTION_NODE))


def _set(node, value):
    for child in list(node.childNodes):
        node.removeChild(child)
    node.appendChild(node.ownerDocument.createTextNode(value))


def _add(parent, tag, **attrs):
    prefix = parent.prefix + ":" if parent.prefix else ""
    node = parent.ownerDocument.createElementNS(parent.namespaceURI, prefix + tag)
    for key, value in attrs.items():
        node.setAttribute(key, value)
    parent.appendChild(node)
    return node


def _unique(root, stem):
    ids = {n.getAttribute("id") for n in root.getElementsByTagName("*")}
    while stem in ids:
        stem += "x"
    return stem


def _metadata(root, meta, book, opts, modern):
    changes = clean(vars(opts))
    changes.update({k: getattr(opts, k) for k in ("title", "author", "language") if getattr(opts, k)})

    def dc(name, value):
        nodes = _children(meta, name)
        if name == "identifier":
            nodes = [n for n in nodes if isbn_number(_text(n))]
        if nodes:
            node = nodes[0]
            if name == "creator":
                for extra in nodes[1:]:
                    key = extra.getAttribute("id")
                    for ref in _children(meta, "meta"):
                        if key and ref.getAttribute("refines") == "#" + key:
                            meta.removeChild(ref)
                    meta.removeChild(extra)
        else:
            node = root.ownerDocument.createElementNS(DC, "dc:" + name)
            node.setAttribute("xmlns:dc", DC)
            meta.appendChild(node)
        _set(node, value)

    for key, name in (("title", "title"), ("author", "creator"), ("language", "language"),
                      ("publisher", "publisher"), ("description", "description"),
                      ("genre", "subject"), ("year", "date")):
        if value := changes.get(key):
            dc(name, value)
    if "isbn" in changes:
        dc("identifier", "urn:isbn:" + changes["isbn"])

    def prop(name, value, ref=""):
        node = next((m for m in _children(meta, "meta")
                     if m.getAttribute("property") == name and m.getAttribute("refines") == ref), None)
        if node is None:
            node = _add(meta, "meta", property=name)
            if ref:
                node.setAttribute("refines", ref)
        _set(node, value)

    if modern:
        prop("dcterms:modified", datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
    if not ("series" in changes or "volume" in changes):
        return
    if not modern:
        for key, name in (("series", "calibre:series"), ("volume", "calibre:series_index")):
            for node in _children(meta, "meta"):
                if node.getAttribute("name") == name:
                    meta.removeChild(node)
            if key in book.publication:
                _add(meta, "meta", name=name, content=book.publication[key])
        return
    nodes = _children(meta, "meta")
    series_refs = {m.getAttribute("refines") for m in nodes
                   if m.getAttribute("property") == "collection-type" and _text(m).strip() == "series"}
    series = next((m for m in nodes if m.getAttribute("property") == "belongs-to-collection"
                   and "#" + m.getAttribute("id") in series_refs), None)
    if series is None:
        series = _add(meta, "meta", property="belongs-to-collection", id=_unique(root, "libro-series"))
    _set(series, book.publication["series"])
    ref = "#" + series.getAttribute("id")
    prop("collection-type", "series", ref)
    if "volume" in book.publication:
        prop("group-position", book.publication["volume"], ref)
    else:
        for node in nodes:
            if node.getAttribute("refines") == ref and node.getAttribute("property") == "group-position":
                meta.removeChild(node)


def _cover(root, meta, manifest, archive, opf, cover, modern):
    """Reuse a raster cover path so existing XHTML and CSS continue to point to it."""
    from .epub_converter import ConversionError

    tags = [m for m in _children(meta, "meta") if m.getAttribute("name").lower() == "cover"]
    items = _children(manifest, "item")
    item = next((n for n in items if "cover-image" in n.getAttribute("properties").split()), None)
    if item is None and tags:
        item = next((n for n in items if n.getAttribute("id") == tags[0].getAttribute("content")), None)
    if item is not None:
        path = _reference(opf, item.getAttribute("href"))
        mime = item.getAttribute("media-type")
        if mime not in ("image/png", "image/jpeg") or not validate_cover(archive.read(path), mime):
            raise ConversionError(_("Could not generate the book cover."))
        data = cover.data
        if cover.mime_type != mime:
            image = load_thumbnail(cover, 1024, 1024)
            if image is None:
                raise ConversionError(_("Could not generate the book cover."))
            ok, data = image.save_to_bufferv(mime.split("/")[1], [], [])
            if not ok or not validate_cover(bytes(data), mime):
                raise ConversionError(_("Could not generate the book cover."))
        return path, bytes(data)
    key = _unique(root, "libro-cover")
    ext = ".png" if cover.mime_type == "image/png" else ".jpg"
    href = key + ext
    while _reference(opf, href) in archive.names:
        href = "new-" + href
    item = _add(manifest, "item", id=key, href=href, **{"media-type": cover.mime_type})
    if modern:
        item.setAttribute("properties", "cover-image")
    else:
        _add(meta, "meta", name="cover", content=key)
    return _reference(opf, href), cover.data


def _style_targets(root, archive, opf, book, css, updates):
    from .epub_converter import _STYLE

    meta = _children(root, "metadata")[0]
    if any(n.getAttribute("property") == "rendition:layout" and _text(n).strip() == "pre-paginated"
           for n in _children(meta, "meta")):
        return set()
    spine = _children(root, "spine")[0]
    refs = _children(spine, "itemref")
    fixed = {n.getAttribute("idref") for n in refs
             if "rendition:layout-pre-paginated" in n.getAttribute("properties").split()}
    sheet = "EPUB/style.css"
    if book.compact_paragraphs and not fixed and sheet in archive.names:
        raw = archive.read(sheet)
        if raw == _STYLE.encode() or raw.startswith((_STYLE + "\n" + MARKER + "\n").encode()):
            updates[sheet] = stylesheet(_STYLE, css).encode()
            return set()
    ids = {n.getAttribute("idref") for n in refs} - fixed
    return {_reference(opf, n.getAttribute("href"))
            for n in _children(_children(root, "manifest")[0], "item")
            if n.getAttribute("id") in ids and n.getAttribute("media-type") == "application/xhtml+xml"
            and "nav" not in n.getAttribute("properties").split()}


def repackage(snapshot, destination, book, options, cover, token):
    from .epub_converter import ConversionError, _atomic_output

    def build(staged):
        with closing(_Archive(snapshot)) as archive:
            opf, updates = package_location(archive)
            css = compile_css(options.css_template)
            targets = set()
            metadata_changed = options.title or options.author or options.language or clean(vars(options)) or cover
            if metadata_changed or css:
                data = archive.read(opf)
                _xml(data, opf, allow_doctype=True)
                with parseString(data) as document:
                    root = document.documentElement
                    modern = root.getAttribute("version").startswith("3")
                    meta = _children(root, "metadata")[0]
                    manifest = _children(root, "manifest")[0]
                    if css:
                        targets = _style_targets(root, archive, opf, book, css, updates)
                    if metadata_changed or targets or "EPUB/style.css" in updates:
                        _metadata(root, meta, book, options, modern)
                        if cover:
                            path, image = _cover(root, meta, manifest, archive, opf, cover, modern)
                            updates[path] = image
                        updates[opf] = document.toxml(encoding="utf-8")
            members = sorted((archive.names | updates.keys()) - {"mimetype"})
            with ZipFile(staged, "w", compression=ZIP_DEFLATED) as out:
                out.writestr("mimetype", b"application/epub+zip", compress_type=ZIP_STORED)
                for index, name in enumerate(members, 1):
                    check_cancel(token)
                    if not name.endswith("/"):
                        data = updates[name] if name in updates else archive.read(name)
                        if name in targets:
                            data = style_document(data, name, css)
                        out.writestr(name, data)
                    report_progress(token, index, len(members))

    def verify(opened):
        if len(opened.chapters) != len(book.chapters) or opened.outline != book.outline:
            raise ConversionError(_("Invalid EPUB link."))
        for old, new in zip(book.chapters, opened.chapters, strict=True):
            check_cancel(token)
            if old.text != new.text:
                raise ConversionError(_("Text was lost during paragraph reconstruction."))
            if old.links != new.links or old.footnotes != new.footnotes:
                raise ConversionError(_("Invalid EPUB link."))
        if cover and not opened.cover:
            raise ConversionError(_("Could not generate the book cover."))

    result = _atomic_output(destination, build, token, verify=verify)
    result.conversion_report.update(toc=len(result.outline or result.chapters),
                                    links=sum(len(c.links) for c in result.chapters),
                                    text_sections=len(result.chapters))
    return finish_report(result, book, source_counts(book))
