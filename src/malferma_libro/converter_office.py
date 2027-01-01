"""Offline DOCX and ODT structural import into the existing safe EPUB writer.

Only bounded XML and validated in-archive raster images are read. The original
document, styles, external resources and executable objects are never opened
by an office suite. SPDX-License-Identifier: GPL-3.0-or-later
"""

import re
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from .books import Book, Chapter, _Archive, _local, _reference, _xml, web_link
from .converter_captions import office_caption
from .i18n import _
from .illustrations import (
    MAX_IMAGE_BYTES,
    MAX_IMAGES,
    MAX_TOTAL_IMAGE_BYTES,
    validate_illustration,
)
from .tasks import check_cancel


def _attr(node, name, default=""):
    if node is None:
        return default
    return next((v for k, v in node.attrib.items() if _local(k) == name), default)


def _child(node, name):
    return (
        next((n for n in node if _local(n.tag) == name), None)
        if node is not None
        else None
    )


def _tag(node):
    return _local(node.tag)


def _wrap(tag, text, attrs=""):
    return f"<{tag}{attrs}>{text}</{tag}>"


class OfficeDocument:
    def __init__(self, path, archive, directory, cancel):
        self.path, self.archive, self.directory, self.cancel = (
            path,
            archive,
            directory,
            cancel,
        )
        self.images = {}
        self.image_bytes = 0
        self.notes = {}
        self.references = {}
        self.styles = {}
        self.list_styles = {}
        self.numbering = {}
        self.relationships = {}
        self.footnote_order = []

    def xml(self, name, optional=False):
        if optional and name not in self.archive.names:
            return None
        check_cancel(self.cancel)
        return _xml(self.archive.read(name), name)

    def metadata(self, member):
        root = self.xml(member, optional=True)
        if root is None:
            return {}
        result = {}
        for node in root.iter():
            if (
                _tag(node) in {"title", "creator", "language", "initial-creator"}
                and node.text
            ):
                result.setdefault(_tag(node), node.text.strip()[:1024])
        return result

    def image(self, member, alt=""):
        if member not in self.images:
            data = self.archive.read(member, limit=MAX_IMAGE_BYTES)
            return self.image_data(member, data, alt)
        return f'<img src="{self.images[member]}" alt="{escape(alt, quote=True)}"/>'

    def image_data(self, key, data, alt=""):
        if key not in self.images:
            image = validate_illustration(data)
            if image is None:
                raise ValueError(
                    _("An Office document image is unsupported or invalid.")
                )
            if (
                len(self.images) >= MAX_IMAGES
                or self.image_bytes + len(data) > MAX_TOTAL_IMAGE_BYTES
            ):
                raise ValueError(_("The Office document exceeds the image limit."))
            extension = {"jpeg": "jpg", "png": "png", "webp": "webp"}.get(
                image.kind, image.kind
            )
            name = f"picture-{len(self.images) + 1}.{extension}"
            (self.directory / name).write_bytes(data)
            self.images[key] = name
            self.image_bytes += len(data)
        return f'<img src="{self.images[key]}" alt="{escape(alt, quote=True)}"/>'

    def relationships_for(self, member):
        path = Path(member)
        rel_path = str(path.parent / "_rels" / (path.name + ".rels"))
        root = self.xml(rel_path, optional=True)
        result = {}
        if root is not None:
            for node in root:
                identifier, target = node.get("Id"), node.get("Target") or ""
                relationship = (node.get("Type") or "").rsplit("/", 1)[-1]
                if not identifier or identifier in result:
                    continue
                if (node.get("TargetMode") or "").casefold() == "external":
                    if relationship == "hyperlink" and web_link(target):
                        result[identifier] = (relationship, target)
                    elif relationship in {
                        "image",
                        "oleObject",
                        "package",
                        "altChunk",
                        "attachedTemplate",
                    }:
                        raise ValueError(
                            _("External Office document resources are not supported.")
                        )
                    continue
                if relationship == "hyperlink":
                    continue
                if target.startswith("/") and not target.startswith("//"):
                    target = target[1:]
                    result[identifier] = (relationship, _reference("", target))
                else:
                    result[identifier] = (relationship, _reference(member, target))
        return result

    def word_styles(self):
        root = self.xml("word/styles.xml", optional=True)
        if root is not None:
            for style in root:
                if _tag(style) == "style":
                    self.styles[_attr(style, "styleId")] = style
        numbering = self.xml("word/numbering.xml", optional=True)
        if numbering is not None:
            abstracts = {}
            for item in numbering:
                if _tag(item) == "abstractNum":
                    formats = {}
                    for level in item:
                        if _tag(level) == "lvl":
                            formats[_attr(level, "ilvl")] = _attr(
                                _child(level, "numFmt"), "val"
                            )
                    abstracts[_attr(item, "abstractNumId")] = formats
            for item in numbering:
                if _tag(item) == "num":
                    self.numbering[_attr(item, "numId")] = abstracts.get(
                        _attr(_child(item, "abstractNumId"), "val"), {}
                    )

    def word_format(self, properties, body):
        if properties is None:
            return body
        for key, tag in (("b", "strong"), ("i", "em"), ("strike", "s"), ("u", "u")):
            child = _child(properties, key)
            if child is not None and _attr(child, "val", "true") not in {
                "0",
                "false",
                "off",
                "none",
            }:
                body = _wrap(tag, body)
        align = _attr(_child(properties, "vertAlign"), "val")
        if align in {"superscript", "subscript"}:
            body = _wrap("sup" if align == "superscript" else "sub", body)
        return body

    def note_ref(self, kind, identifier):
        key = (kind, identifier)
        if key not in self.notes:
            return ""
        if key not in self.footnote_order:
            self.footnote_order.append(key)
        number = self.footnote_order.index(key) + 1
        return f'<a epub:type="noteref" href="#office-note-{number}">[{number}]</a>'

    def word_inline(self, node, rels):
        tag = _tag(node)
        if tag in {
            "rPr",
            "pPr",
            "del",
            "delText",
            "instrText",
            "commentRangeStart",
            "commentRangeEnd",
            "proofErr",
            "fldChar",
        }:
            return ""
        if tag == "t":
            return escape(node.text or "")
        if tag in {"br", "cr"}:
            return "<br/>"
        if tag == "tab":
            return "&#160;&#160;&#160;"
        if tag == "noBreakHyphen":
            return "&#8209;"
        if tag == "softHyphen":
            return "&#173;"
        if tag in {"footnoteReference", "endnoteReference"}:
            return self.note_ref(tag.removesuffix("Reference"), _attr(node, "id"))
        if tag == "bookmarkStart":
            return f'<span id="{escape(_attr(node, "name"), quote=True)}"></span>'
        if tag in {"drawing", "pict"}:
            results = []
            alt = next(
                (
                    _attr(x, "descr") or _attr(x, "title")
                    for x in node.iter()
                    if _tag(x) == "docPr"
                ),
                "",
            )
            for child in node.iter():
                if _tag(child) in {"blip", "imagedata"}:
                    ref = (
                        _attr(child, "embed")
                        or _attr(child, "id")
                        or _attr(child, "link")
                    )
                    relationship = rels.get(ref)
                    if relationship and relationship[0] == "image":
                        results.append(self.image(relationship[1], alt))
            return "".join(results)
        if tag in {"object", "altChunk"}:
            raise ValueError(_("Embedded Office document objects are not supported."))
        body = "".join(self.word_inline(child, rels) for child in node)
        if tag == "r":
            properties = _child(node, "rPr")
            style = self.styles.get(_attr(_child(properties, "rStyle"), "val"))
            return self.word_format(
                properties, self.word_format(_child(style, "rPr"), body)
            )
        if tag == "hyperlink":
            relationship = rels.get(_attr(node, "id"))
            anchor = _attr(node, "anchor")
            href = (
                "#" + anchor
                if anchor
                else relationship[1]
                if relationship and relationship[0] == "hyperlink"
                else ""
            )
            if href:
                return _wrap("a", body, f' href="{escape(href, quote=True)}"')
        return body

    def word_paragraph(self, node, rels):
        props = _child(node, "pPr")
        style_id = _attr(_child(props, "pStyle"), "val")
        style = self.styles.get(style_id)
        style_name = _attr(_child(style, "name"), "val", style_id)
        outline = _attr(_child(props, "outlineLvl"), "val") or _attr(
            _child(_child(style, "pPr"), "outlineLvl"), "val"
        )
        match = re.search(
            r"(?:heading|überschrift|заголовок)\s*([1-6])$", style_name, re.IGNORECASE
        )
        level = (
            int(outline) + 1
            if outline in {"0", "1", "2", "3", "4", "5"}
            else int(match[1])
            if match
            else 0
        )
        body = "".join(self.word_inline(n, rels) for n in node)
        if not body:
            return ""
        if level:
            return _wrap(f"h{level}", body)
        if office_caption(style_name) or office_caption(style_id):
            return _wrap("p", body, ' class="caption"')
        return _wrap("p", body)

    def word_number(self, node):
        props = _child(node, "pPr")
        number = _child(props, "numPr")
        if number is not None:
            return number
        style_id = _attr(_child(props, "pStyle"), "val")
        seen = set()
        while style_id and style_id not in seen and len(seen) < 32:
            seen.add(style_id)
            style = self.styles.get(style_id)
            number = _child(_child(style, "pPr"), "numPr")
            if number is not None:
                return number
            style_id = _attr(_child(style, "basedOn"), "val")
        return None

    def word_blocks(self, nodes, rels):
        result = []
        stack = []

        def close(to=0):
            while len(stack) > to:
                kind, _num = stack.pop()
                result.append(f"</li></{kind}>")

        for node in nodes:
            check_cancel(self.cancel)
            tag = _tag(node)
            if tag == "p":
                num = self.word_number(node)
                number = _attr(_child(num, "numId"), "val")
                level = _attr(_child(num, "ilvl"), "val", "0")
                paragraph = self.word_paragraph(node, rels)
                if number and number != "0" and paragraph:
                    kind = (
                        "ul"
                        if self.numbering.get(number, {}).get(level) == "bullet"
                        else "ol"
                    )
                    depth = min(
                        int(level) + 1 if level.isdigit() and len(level) < 3 else 1,
                        len(stack) + 1,
                        9,
                    )
                    close(depth)
                    if len(stack) == depth:
                        if stack[-1] == (kind, number):
                            result.append("</li><li>" + paragraph)
                            continue
                        close(depth - 1)
                    result.append(f"<{kind}><li>" + paragraph)
                    stack.append((kind, number))
                else:
                    close()
                    result.append(paragraph)
            elif tag == "tbl":
                close()
                rows = []
                for row in node:
                    if _tag(row) != "tr":
                        continue
                    cells = []
                    for cell in row:
                        if _tag(cell) == "tc":
                            span = _attr(
                                _child(_child(cell, "tcPr"), "gridSpan"), "val"
                            )
                            attrs = (
                                f' colspan="{span}"'
                                if re.fullmatch(r"[1-9][0-9]{0,2}", span)
                                else ""
                            )
                            cells.append(
                                _wrap("td", self.word_blocks(cell, rels), attrs)
                            )
                    if cells:
                        rows.append(_wrap("tr", "".join(cells)))
                if rows:
                    result.append(_wrap("table", "".join(rows)))
            elif tag in {"sdt", "sdtContent", "customXml", "ins"}:
                close()
                result.append(self.word_blocks(node, rels))
            elif tag in {"altChunk", "object"}:
                raise ValueError(
                    _("Embedded Office document objects are not supported.")
                )
        close()
        return "".join(result)

    def docx(self):
        root = self.xml("word/document.xml")
        self.word_styles()
        rels = self.relationships_for("word/document.xml")
        for kind in ("footnote", "endnote"):
            member = f"word/{kind}s.xml"
            notes = self.xml(member, optional=True)
            if notes is not None:
                relationships = self.relationships_for(member)
                for note in notes:
                    identifier = _attr(note, "id")
                    if (
                        _tag(note) == kind
                        and identifier
                        and not identifier.startswith("-")
                        and _attr(note, "type", "normal") == "normal"
                    ):
                        self.notes[(kind, identifier)] = (note, relationships)
        body_node = _child(root, "body")
        body = self.word_blocks(body_node if body_node is not None else [], rels)
        # Explicit note anchors and content, never include Word's separator records.
        notes = []
        for number, key in enumerate(self.footnote_order, 1):
            node, relationships = self.notes[key]
            notes.append(
                _wrap(
                    "aside",
                    self.word_blocks(node, relationships),
                    f' epub:type="footnote" id="office-note-{number}"',
                )
            )
        return body + "".join(notes), self.metadata("docProps/core.xml")

    def odt_styles(self, root):
        if root is None:
            return
        for node in root.iter():
            if _tag(node) == "list-style":
                self.list_styles[_attr(node, "name")] = {
                    _attr(level, "level", "1"): (
                        "ol" if _tag(level) == "list-level-style-number" else "ul",
                        _attr(level, "start-value"),
                    )
                    for level in node
                    if _tag(level).startswith("list-level-style-")
                }
            elif _tag(node) == "style":
                props = _child(node, "text-properties")
                tags = []
                if _attr(props, "font-weight") == "bold":
                    tags.append("strong")
                if _attr(props, "font-style") == "italic":
                    tags.append("em")
                if _attr(props, "text-position").startswith("super"):
                    tags.append("sup")
                if _attr(props, "text-position").startswith("sub"):
                    tags.append("sub")
                self.styles[_attr(node, "name")] = tags

    def odt_node(self, node, list_style="", depth=0):
        check_cancel(self.cancel)
        tag = _tag(node)
        if tag in {
            "tracked-changes",
            "change-start",
            "change-end",
            "annotation",
            "annotation-end",
            "scripts",
            "forms",
            "sequence-decls",
            "soft-page-break",
        }:
            return ""
        if tag == "s":
            count = _attr(node, "c", "1")
            return (
                " " * min(100, int(count))
                if count.isdigit() and len(count) < 5
                else " "
            )
        if tag == "tab":
            return "&#160;&#160;&#160;"
        if tag == "line-break":
            return "<br/>"
        if tag == "image":
            href = _attr(node, "href")
            if not href:
                binary = _child(node, "binary-data")
                if binary is None:
                    return ""
                import base64
                import hashlib

                encoded = re.sub(r"\s+", "", "".join(binary.itertext()))
                if len(encoded) > ((MAX_IMAGE_BYTES + 2) // 3) * 4:
                    raise ValueError(_("The Office document exceeds the image limit."))
                try:
                    data = base64.b64decode(encoded, validate=True)
                except ValueError as error:
                    raise ValueError(
                        _("An Office document image is unsupported or invalid.")
                    ) from error
                return self.image_data(
                    "inline:" + hashlib.sha256(data).hexdigest(), data
                )
            if urlsplit(href).scheme or href.startswith(("/", "\\")):
                raise ValueError(
                    _("External Office document resources are not supported.")
                )
            return self.image(_reference("", href))
        if tag in {"object", "object-ole", "plugin"}:
            raise ValueError(_("Embedded Office document objects are not supported."))
        if tag in {
            "bookmark",
            "bookmark-start",
            "reference-mark",
            "reference-mark-start",
        }:
            return f'<span id="{escape(_attr(node, "name"), quote=True)}"></span>'
        if tag == "note":
            citation = _child(node, "note-citation")
            body = _child(node, "note-body")
            number = len(self.footnote_order) + 1
            self.footnote_order.append(number)
            identifier = f"office-note-{number}"
            content = self.odt_node(body) if body is not None else ""
            self.references[identifier] = _wrap(
                "aside", content, f' epub:type="footnote" id="{identifier}"'
            )
            label = (
                "".join(citation.itertext()) if citation is not None else str(number)
            )
            return _wrap(
                "a", escape(label), f' epub:type="noteref" href="#{identifier}"'
            )
        if tag == "list":
            list_style = _attr(node, "style-name") or list_style
            depth = min(9, depth + 1)
        body = escape(node.text or "") + "".join(
            self.odt_node(n, list_style, depth) + escape(n.tail or "") for n in node
        )
        if tag == "list":
            kind, start = self.list_styles.get(list_style, {}).get(
                str(depth), ("ul", "")
            )
            attrs = (
                f' start="{start}"'
                if kind == "ol" and re.fullmatch(r"[1-9][0-9]{0,2}", start)
                else ""
            )
            return _wrap(kind, body, attrs)
        for style in self.styles.get(_attr(node, "style-name"), []):
            body = _wrap(style, body)
        if tag == "h":
            level = _attr(node, "outline-level", "1")
            return _wrap(
                f"h{level if level in '123456' and len(level) == 1 else '1'}", body
            )
        if tag == "a":
            href = _attr(node, "href")
            return (
                _wrap("a", body, f' href="{escape(href, quote=True)}"')
                if web_link(href) or href.startswith("#")
                else body
            )
        tags = {
            "p": "p",
            "list-item": "li",
            "table": "table",
            "table-row": "tr",
            "table-cell": "td",
            "table-header-rows": "thead",
            "frame": "span",
        }
        if tag == "p" and office_caption(_attr(node, "style-name")):
            return _wrap("p", body, ' class="caption"')
        if tag in tags:
            if tag in {"table-cell", "table-row"}:
                attrs = ""
                if tag == "table-cell":
                    for key, label in (
                        ("number-columns-spanned", "colspan"),
                        ("number-rows-spanned", "rowspan"),
                    ):
                        value = _attr(node, key)
                        if re.fullmatch(r"[1-9][0-9]{0,2}", value) and value != "1":
                            attrs += f' {label}="{value}"'
                repeated = _attr(
                    node,
                    "number-columns-repeated"
                    if tag == "table-cell"
                    else "number-rows-repeated",
                    "1",
                )
                if (
                    not re.fullmatch(r"[1-9][0-9]{0,3}", repeated)
                    or int(repeated) > 1000
                    or len(body) * int(repeated) > 16 * 1024 * 1024
                ):
                    raise ValueError(
                        _("The Office document exceeds the structure limit.")
                    )
                return _wrap(tags[tag], body, attrs) * int(repeated)
            return _wrap(tags[tag], body)
        return body

    def odt(self):
        root = self.xml("content.xml")
        self.odt_styles(self.xml("styles.xml", optional=True))
        self.odt_styles(root)
        body = _child(_child(root, "body"), "text")
        if body is None:
            raise ValueError(_("The ODT document has no text body."))
        content = self.odt_node(body)
        return content + "".join(self.references.values()), self.metadata("meta.xml")


def load_office(path, directory, cancel):
    """Return generated local HTML and metadata; safe EPUB output is shared."""
    archive = _Archive(path)
    try:
        document = OfficeDocument(path, archive, directory, cancel)
        content, meta = (
            document.docx() if path.suffix.casefold() == ".docx" else document.odt()
        )
    finally:
        archive.close()
    if not content.strip():
        raise ValueError(_("The Office document has no readable content."))
    language = meta.get("language", "")
    title = meta.get("title") or path.stem
    author = meta.get("creator") or meta.get("initial-creator", "")
    html = directory / "document.html"
    html.write_text(
        f'<html lang="{escape(language, quote=True)}"><head><title>{escape(title)}</title></head><body>{content}</body></html>',
        encoding="utf-8",
    )
    return Book(title, author, [Chapter(title, "")], "OFFICE", language=language), html
