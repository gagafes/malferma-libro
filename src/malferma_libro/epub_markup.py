"""Offline, allowlisted HTML/Markdown to EPUB markup preservation.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import os
import re
import stat
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

from .books import MAX_XML_DEPTH, MAX_XML_NODES, web_link
from .converter_captions import numbered_caption
from .converter_navigation import outline_tree
from .illustrations import MAX_IMAGE_BYTES, embedded_image_bytes, validate_illustration
from .markup import _decode, _read
from .tasks import check_cancel

_ALLOWED = frozenset(
    [
        "p",
        "div",
        "section",
        "article",
        "aside",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "blockquote",
        "pre",
        "code",
        "em",
        "strong",
        "b",
        "i",
        "u",
        "s",
        "del",
        "ins",
        "sub",
        "sup",
        "kbd",
        "samp",
        "var",
        "mark",
        "small",
        "span",
        "a",
        "img",
        "br",
        "hr",
        "ul",
        "ol",
        "li",
        "dl",
        "dt",
        "dd",
        "table",
        "caption",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "th",
        "td",
        "figure",
        "figcaption",
        "abbr",
        "q",
        "cite",
    ]
)
_VOID = frozenset({"img", "br", "hr"})
_BLOCK = frozenset(
    [
        "p",
        "div",
        "section",
        "article",
        "aside",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "blockquote",
        "pre",
        "ul",
        "ol",
        "li",
        "dl",
        "dt",
        "dd",
        "table",
        "caption",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "th",
        "td",
        "figure",
        "figcaption",
        "hr",
    ]
)
_SKIP = frozenset(
    {
        "head",
        "script",
        "style",
        "iframe",
        "object",
        "embed",
        "svg",
        "math",
        "template",
        "form",
        "audio",
        "video",
        "canvas",
        "noscript",
    }
)
_CONTAINERS = frozenset({"html", "body", "main", "header", "footer", "nav"})
_HTML_VOID = frozenset(
    [
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    ]
)


@dataclass
class Node:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)


class SafeMarkup(HTMLParser):
    def __init__(self, cancel):
        super().__init__(convert_charrefs=True)
        self.root = Node("div")
        self.stack = [self.root]
        self.skip = []
        self.count = 0
        self.cancel = cancel
        self.language = ""
        self.direction = ""
        self.cover_reference = ""
        self.metadata = {}

    def handle_starttag(self, tag, attrs):
        self.count += 1
        if self.count % 128 == 0:
            check_cancel(self.cancel)
        if (
            self.count > MAX_XML_NODES
            or len(self.stack) + len(self.skip) > MAX_XML_DEPTH
        ):
            from .epub_converter import ConversionError
            from .i18n import _

            raise ConversionError(_("The markup file is too complex."))
        if tag == "meta" and self.skip == ["head"]:
            attributes = dict(attrs)
            key = (
                attributes.get("name") or attributes.get("property") or ""
            ).casefold()
            value = " ".join((attributes.get("content") or "").split())[:1024]
            if value and key in {
                "dc.publisher", "dc.date", "dc.subject", "dc.identifier", "dc.description",
                "dcterms.publisher", "dcterms.date", "dcterms.subject", "dcterms.identifier", "dcterms.description",
                "description", "isbn", "genre", "year", "publisher", "series", "volume",
                "dc.title",
                "dc.creator",
                "dc.language",
                "dcterms.title",
                "dcterms.creator",
                "dcterms.language",
                "author",
                "og:title",
            }:
                self.metadata.setdefault(key, []).append(value)
        if tag == "link" and self.skip == ["head"]:
            attributes = dict(attrs)
            if (attributes.get("type") or "").casefold() == "image/x-cover":
                self.cover_reference = (attributes.get("href") or "")[:16384]
        if self.skip:
            if tag not in _HTML_VOID:
                self.skip.append(tag)
            return
        if tag in _SKIP:
            if tag not in _HTML_VOID:
                self.skip.append(tag)
            return
        if tag == "html":
            a = dict(attrs)
            language = a.get("lang") or a.get("xml:lang") or ""
            if re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", language):
                self.language = language
        if tag in {"html", "body"}:
            direction = dict(attrs).get("dir")
            if direction in {"ltr", "rtl", "auto"}:
                self.direction = direction
        if tag in _CONTAINERS or tag not in _ALLOWED:
            return
        # Common HTML omitted-end-tag cases. In particular no block inside a
        # paragraph and no nested anchor, even for malformed publisher markup.
        if tag in _BLOCK:
            # Transparent anchors may wrap flow paragraphs, but an anchor
            # inside a paragraph cannot contain a block.
            for index in range(len(self.stack) - 1, 0, -1):
                if self.stack[index].tag == "p":
                    del self.stack[index:]
                    break
                if self.stack[index].tag not in {
                    "a",
                    "span",
                    "em",
                    "strong",
                    "b",
                    "i",
                    "small",
                    "sup",
                    "sub",
                }:
                    break
            while len(self.stack) > 1 and self.stack[-1].tag in (
                {"p", "span", "em", "strong", "b", "i", "small", "sup", "sub"}
            ):
                self.stack.pop()
        if tag in {"li", "dt", "dd", "tr", "td", "th"}:
            close = {
                "li": {"li"},
                "dt": {"dt", "dd"},
                "dd": {"dt", "dd"},
                "tr": {"tr", "td", "th"},
                "td": {"td", "th"},
                "th": {"td", "th"},
            }[tag]
            while len(self.stack) > 1 and self.stack[-1].tag in close:
                self.stack.pop()
        if tag == "a" and any(n.tag == "a" for n in self.stack):
            self.handle_endtag("a")
        safe = dict(attrs)
        node = Node(
            tag,
            {
                key: (safe[key] or "")[:16384]
                for key in (
                    "id",
                    "name",
                    "href",
                    "src",
                    "alt",
                    "title",
                    "class",
                    "role",
                    "aria-level",
                    "data-summary",
                    "summary",
                    "epub:type",
                    "lang",
                    "dir",
                    "start",
                    "value",
                    "colspan",
                    "rowspan",
                    "scope",
                )
                if key in safe
            },
        )
        # Keep a complete bounded data URI; not a silently truncated image.
        if tag == "img" and (safe.get("src") or "").startswith("data:"):
            value = safe["src"]
            node.attrs["src"] = (
                value if len(value) <= (MAX_IMAGE_BYTES * 4 // 3 + 128) else ""
            )
        self.stack[-1].children.append(node)
        if tag not in _VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.skip:
            if tag in self.skip:
                index = len(self.skip) - 1 - self.skip[::-1].index(tag)
                del self.skip[index:]
            return
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        if not self.skip and data:
            self.stack[-1].children.append(data)


def _picture_only(node):
    """Recognize a standalone image, possibly linked or wrapped in Office spans."""
    while isinstance(node, Node) and node.tag in {"p", "div", "a", "span", "em", "strong"}:
        items = [c for c in node.children if isinstance(c, Node) or c.strip()]
        if len(items) != 1:
            return False
        node = items[0]
    return isinstance(node, Node) and node.tag == "img"


def _caption_block(node):
    if not isinstance(node, Node) or node.tag not in {"p", "div"}:
        return False
    if node.attrs.get("role") == "heading" or node.attrs.get("epub:type"):
        return False
    classes = set(node.attrs.get("class", "").casefold().split())
    explicit = classes & {
        "caption", "figcaption", "figure-caption", "wp-caption-text", "image-caption"
    }
    for child in _nodes(node):
        if child is node or (explicit and child.tag == "p"):
            continue
        if child.tag in _BLOCK or child.tag == "img":
            return False
    text = _plain(node).strip()
    return bool(text and (explicit or numbered_caption(text)))


def _group_pictures(children):
    # Work on the actual nodes before chapter splitting and ID resolution.
    # Preserve anchors, links and marked-up text instead of copying a label.
    result = []
    i = 0
    while i < len(children):
        item = children[i]
        i += 1
        if _picture_only(item):
            j = i
            while j < len(children) and isinstance(children[j], str) and not children[j].strip():
                j += 1
            if j < len(children) and _caption_block(children[j]):
                caption = children[j]
                caption.tag = "figcaption"
                item = Node("figure", children=[item, caption])
                i = j + 1
        result.append(item)
    return result


def _normalize(node):
    """Repair common broken HTML structures before producing EPUB XHTML."""
    for child in node.children:
        if isinstance(child, Node):
            _normalize(child)
    phrasing = {
        "p",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "pre",
        "code",
        "em",
        "strong",
        "b",
        "i",
        "u",
        "s",
        "del",
        "ins",
        "sub",
        "sup",
        "kbd",
        "samp",
        "var",
        "mark",
        "small",
        "span",
        "abbr",
        "q",
        "cite",
    }
    if node.tag in phrasing and any(
        isinstance(c, Node) and c.tag in _BLOCK for c in node.children
    ):
        # Publisher HTML occasionally puts block elements into a paragraph or
        # styled span. A flow container is valid and keeps all readable content.
        node.tag = "div"
    table_groups = {"thead", "tbody", "tfoot"}
    result = []
    caption_seen = False
    for child in node.children:
        tag = child.tag if isinstance(child, Node) else ""
        whitespace = isinstance(child, str) and not child.strip()
        if whitespace and node.tag in {"ol", "ul", "dl", "table", "tr", *table_groups}:
            result.append(child)
            continue
        if node.tag in {"ol", "ul"} and tag != "li":
            child = Node("li", children=[child])
        elif node.tag == "dl" and tag not in {"dt", "dd"}:
            child = Node("dd", children=[child])
        elif (
            node.tag == "table"
            and tag not in {"caption", "tr", *table_groups}
            or node.tag in table_groups
            and tag != "tr"
        ):
            child = Node(
                "tr",
                children=[
                    child if tag in {"td", "th"} else Node("td", children=[child])
                ],
            )
        elif node.tag == "tr" and tag not in {"td", "th"}:
            child = Node("td", children=[child])
        elif node.tag not in {"ul", "ol"} and tag == "li":
            child = Node("ul", children=[child])
        elif node.tag != "dl" and tag in {"dt", "dd"}:
            child = Node("dl", children=[child])
        elif node.tag not in {"table", *table_groups} and tag == "tr":
            child = Node("table", children=[child])
        elif node.tag != "tr" and tag in {"td", "th"}:
            child = Node("table", children=[Node("tr", children=[child])])
        elif node.tag != "table" and tag in table_groups:
            child = Node("table", children=[child])
        elif node.tag != "table" and tag == "caption":
            child.tag = "p"
        elif tag == "figcaption":
            if node.tag != "figure" or caption_seen:
                child.tag = "p"
            else:
                caption_seen = True
        result.append(child)
    if node.tag == "dl":
        tags = [child.tag for child in result if isinstance(child, Node)]
        if tags and (tags[0] != "dt" or tags[-1] != "dd"):
            node.tag = "div"
            for child in result:
                if isinstance(child, Node) and child.tag in {"dt", "dd"}:
                    child.tag = "div"
    if node.tag == "figure":
        # XHTML permits a single figcaption only at either edge.
        elements = [c for c in result if isinstance(c, Node)]
        if len(elements) == 2 and not caption_seen:
            for image, label in (elements, reversed(elements)):
                if _picture_only(image) and _caption_block(label):
                    label.tag = "figcaption"
                    break
        for index, child in enumerate(elements):
            if child.tag == "figcaption" and index not in (0, len(elements) - 1):
                child.tag = "p"
                child.attrs["output-caption"] = "1"
    if node.tag == "table":
        # Normalize the allowed caption, header, body and footer sequence.
        # Keep all cell data, including duplicate captions in malformed HTML.
        caption = None
        header = None
        body = []
        footer = None
        pending = []
        for child in result:
            if not isinstance(child, Node):
                continue
            if child.tag == "caption":
                if caption is None:
                    caption = child
                else:
                    # Keep extra captions as rows rather than discard IDs.
                    pending.append(
                        Node(
                            "tr",
                            children=[
                                Node(
                                    "td",
                                    children=[Node("p", child.attrs, child.children)],
                                )
                            ],
                        )
                    )
            elif child.tag == "thead":
                if header is None:
                    header = child
                else:
                    header.children.extend(child.children)
            elif child.tag == "tfoot":
                if footer is None:
                    footer = child
                else:
                    footer.children.extend(child.children)
            elif child.tag == "tr":
                pending.append(child)
            elif child.tag == "tbody":
                if pending:
                    body.append(Node("tbody", children=pending))
                    pending = []
                body.append(child)
        if pending:
            body.append(Node("tbody", children=pending))
        result = (
            ([caption] if caption else [])
            + ([header] if header else [])
            + body
            + ([footer] if footer else [])
        )
    if node.tag in {"div", "section", "article", "main", "blockquote", "li", "td"}:
        result = _group_pictures(result)
    node.children = result


def _legacy_note_label(node):
    """A numbered return and an empty destination in the first span of a note."""
    if node.tag != "p" or node.attrs.get("id") or node.attrs.get("name"):
        return
    labels = ((i, c) for i, c in enumerate(node.children) if isinstance(c, Node) or c.strip())
    pos, label = next(labels, (0, None))
    folio = (isinstance(label, Node) and label.tag == "span"
             and "pagenum" in label.attrs.get("class", "").split()
             and re.fullmatch(r"\[?\d{1,5}\]?", _plain(label).strip()))
    if folio:
        pos, label = next(labels, (0, None))
    if (not isinstance(label, Node) or label.tag != "span"
            or "footnote" not in label.attrs.get("class", "").split()):
        return
    links = [c for c in label.children if isinstance(c, Node)]
    if len(links) != 2 or any(c.tag != "a" for c in links):
        return
    target, back = links
    if (target.attrs.get("id") and not _plain(target).strip()
            and back.attrs.get("href", "").startswith("#")
            and re.fullmatch(r"\[?\d{1,5}\]?", _plain(back).strip())):
        # A leading page number belongs to the source, not the popup.
        if folio:
            paragraph = Node("p", children=node.children[pos:])
            node.tag = "div"
            node.children[pos:] = [paragraph]
            node = paragraph
        node.attrs["id"] = target.attrs.pop("id")
        node.attrs["epub:type"] = "footnote"
        back.attrs["epub:type"] = "backlink"
        back.attrs["numeric-return"] = True


def _reciprocal_notes(root):
    """Recognize numbered paragraphs with a reciprocal superscript callout."""
    origins = {}
    for parent in _nodes(root):
        for link in parent.children:
            if not isinstance(link, Node) or link.tag != "a" or not link.attrs.get("id"):
                continue
            if parent.tag != "sup" and not any(
                isinstance(c, Node) and c.tag == "sup" for c in link.children
            ):
                continue
            label = _plain(link).strip()
            if re.fullmatch(r"\[\d{1,5}\]", label):
                origins["#" + link.attrs["id"]] = (link.attrs.get("href"), label)
    if not origins:
        return
    for paragraph in _nodes(root):
        if paragraph.tag != "p" or paragraph.attrs.get("name"):
            continue
        first = next((c for c in paragraph.children if isinstance(c, Node) or c.strip()), None)
        if not isinstance(first, Node) or first.tag != "a":
            continue
        origin = origins.get(first.attrs.get("href"))
        destination = paragraph.attrs.get("id") or first.attrs.get("id")
        if not destination or origin != ("#" + destination, _plain(first).strip()):
            continue
        if not paragraph.attrs.get("id"):
            paragraph.attrs["id"] = first.attrs.pop("id")
        paragraph.attrs["epub:type"] = "footnote"
        first.attrs.update({"epub:type": "backlink", "numeric-return": True})


def _normalize_notes(root):
    """Recognize legacy notes, including an empty anchor immediately before
    a note paragraph (used by many Project Gutenberg notes).
    """
    _reciprocal_notes(root)
    for parent in list(_nodes(root)):
        previous = None
        for child in parent.children:
            if not isinstance(child, Node):
                if child.strip():
                    previous = None
                continue
            _legacy_note_label(child)
            classes = set(child.attrs.get("class", "").casefold().split())
            semantics = set(
                child.attrs.get("epub:type", "").split()
                + child.attrs.get("role", "").split()
            )
            is_note = child.tag in {"p", "div", "aside", "li"} and bool(
                classes & {"foot", "footnote", "footnote-item", "endnote"}
                or semantics & {"footnote", "endnote", "doc-footnote", "doc-endnote"}
            )
            if is_note:
                child.attrs["epub:type"] = "footnote"
                if (
                    not (child.attrs.get("id") or child.attrs.get("name"))
                    and previous is not None
                    and not _plain(previous).strip()
                ):
                    anchors = [
                        n
                        for n in _nodes(previous)
                        if n.attrs.get("id") or n.attrs.get("name")
                    ]
                    if len(anchors) == 1:
                        anchor = anchors[0]
                        identifier = anchor.attrs.get("id") or anchor.attrs.get("name")
                        child.attrs["id"] = identifier
                        anchor.attrs.pop("id", None)
                        anchor.attrs.pop("name", None)
                for node in _nodes(child):
                    if node.tag == "a" and (
                        node.attrs.get("role") == "doc-backlink"
                        or set(node.attrs.get("class", "").split())
                        & {"footnote-backref", "footnote-backlink", "backlink"}
                        or (
                            _plain(node).strip().casefold()
                            in {
                                "return",
                                "back",
                                "вернуться",
                                "назад",
                                "zurück",
                                "повернутися",
                                "↩",
                                "↵",
                            }
                            and node.attrs.get("href", "").startswith("#")
                        )
                    ):
                        node.attrs["epub:type"] = "backlink"
                # A legacy “(return)” hyperlink is useful to other EPUB
                # readers, but empty parentheses in the note popup are not.
                for container in _nodes(child):
                    for i, node in enumerate(container.children):
                        if (
                            not isinstance(node, Node)
                            or node.attrs.get("epub:type") != "backlink"
                        ):
                            continue
                        before = container.children[i - 1] if i > 0 else None
                        after = (
                            container.children[i + 1]
                            if i + 1 < len(container.children)
                            else None
                        )
                        if (
                            isinstance(before, str)
                            and isinstance(after, str)
                            and re.search(r"\(\s*$", before)
                            and re.match(r"^\s*\)", after)
                        ):
                            container.children[i - 1] = re.sub(r"\(\s*$", "", before)
                            container.children[i + 1] = re.sub(
                                r"^\s*\)", "", after, count=1
                            )
                        if not node.attrs.get("numeric-return"):
                            node.children = ["↩"]
            previous = child


def _nodes(root):
    yield root
    for child in root.children:
        if isinstance(child, Node):
            yield from _nodes(child)


def _plain(node):
    return "".join(_plain(c) if isinstance(c, Node) else c for c in node.children)


def _slug(title):
    value = re.sub(r"[^\w\s-]", "", unicodedata.normalize("NFKC", title).casefold())
    return re.sub(r"\s+", "-", value).strip("-") or "section"


def _asset(source, reference, allow_local):
    """Read only bounded raster data, never URLs, symlinks or parent paths."""
    if reference[:5].lower() == "data:":
        return embedded_image_bytes(reference)
    if not allow_local:
        return None
    try:
        parts = urlsplit(reference)
        if parts.scheme or parts.netloc or parts.query or parts.fragment:
            return None
        name = unquote(parts.path, errors="strict")
        if (
            "\\" in name
            or "\x00" in name
            or name.startswith("/")
            or re.match(r"^[A-Za-z]:", name)
        ):
            return None
        segments = [x for x in name.split("/") if x not in {"", "."}]
        if not segments or ".." in segments:
            return None
        descriptor = os.open(
            source.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        )
        try:
            for segment in segments[:-1]:
                child = os.open(
                    segment,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=descriptor,
                )
                os.close(descriptor)
                descriptor = child
            fd = os.open(
                segments[-1],
                os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW,
                dir_fd=descriptor,
            )
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(info.st_mode)
                    or not 0 < info.st_size <= MAX_IMAGE_BYTES
                ):
                    return None
                data = stream.read(MAX_IMAGE_BYTES + 1)
                return data if len(data) <= MAX_IMAGE_BYTES else None
        finally:
            os.close(descriptor)
    except (OSError, ValueError, UnicodeError):
        return None


class MarkupDocument:
    def __init__(self, path, source_name, cancel, asset_path=None):
        self.path = path
        self.asset_path = asset_path or path
        self.source_name = source_name
        markdown = path.suffix.casefold() in {".md", ".markdown"}
        raw = _decode(_read(path, cancel=cancel), path.name, html=not markdown)
        if markdown:
            from markdown_it import MarkdownIt

            renderer = MarkdownIt(
                "commonmark", {"html": False, "maxNesting": MAX_XML_DEPTH}
            ).enable("table")
            try:
                from mdit_py_plugins.footnote import footnote_plugin

                renderer.use(footnote_plugin).disable("footnote_inline")
            except ImportError:
                pass
            raw = renderer.render(raw)
        parser = SafeMarkup(cancel)
        parser.feed(raw)
        parser.close()
        self.root = parser.root
        _normalize(self.root)
        _normalize_notes(self.root)
        self.language = parser.language
        self.direction = parser.direction
        self.cover_reference = parser.cover_reference
        self.metadata = parser.metadata
        # Older Gutenberg HTML keeps explicit publication metadata inside
        # the initial preformatted license header, not in HTML meta tags.
        # Read only that recognized header; retain the text and all credits.
        if not markdown:
            for index, node in enumerate(_nodes(self.root)):
                if index > 8:
                    break
                if node.tag != "pre":
                    continue
                prefix = _plain(node)[:4096]
                if not re.match(r"(?is)^\s*Project Gutenberg(?:'s|\s)", prefix):
                    continue
                marker = re.search(
                    r"(?im)^\*{3}\s*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK[^\n]*\*{3}",
                    prefix,
                )
                if not marker:
                    continue
                header = prefix[:marker.start()]
                for label, names in (
                    ("Title", ("dc.title", "dcterms.title", "og:title")),
                    ("Author", ("dc.creator", "dcterms.creator", "author")),
                ):
                    if not any(self.metadata.get(name) for name in names):
                        match = re.search(rf"(?im)^{label}:[ \t]*(.{{1,300}})$", header)
                        if match and match[1].strip():
                            self.metadata[names[0]] = [match[1].strip()]
                break
        self.ids = {}
        self.note_ids = set()
        slug_counts = {}
        self.headings = []
        self.image_count = 0
        self.note_references = 0
        self.unresolved = 0
        self.missing_images = 0
        for index, node in enumerate(_nodes(self.root)):
            if node.tag in {"p", "div"} and not any(
                isinstance(child, Node) and child.tag in _BLOCK
                for child in node.children
            ):
                label = " ".join(_plain(node).split())
                classes = node.attrs.get("class", "")
                style = re.search(
                    r"(?:^|\s)(?:h|heading)[_-]?([1-6])(?=\s|$)", classes, re.IGNORECASE
                )
                level = None
                if node.attrs.get("role") == "heading":
                    level = node.attrs.get("aria-level", "2")
                elif style:
                    level = style.group(1)
                elif "chapter" in classes.split() and re.fullmatch(
                    r"(?:chapter|глава|розділ|kapitel|chapitre|cap[ií]tulo) +(?:[0-9]{1,4}|[IVXLCDM]{1,12})[.:]?",
                    label,
                    re.IGNORECASE,
                ):
                    level = "2"
                if level in {"1", "2", "3", "4", "5", "6"} and 0 < len(label) <= 300:
                    node.tag = "h" + level
            if index % 128 == 0:
                check_cancel(cancel)
            original = node.attrs.get("id") or node.attrs.get("name")
            heading = (
                len(node.tag) == 2 and node.tag[0] == "h" and node.tag[1].isdigit()
            )
            if heading and not original:
                base = _slug(_plain(node))
                original = base
                suffix = slug_counts.get(base, 1)
                if suffix > 1:
                    original = f"{base}-{suffix}"
                while original in self.ids:
                    suffix += 1
                    original = f"{base}-{suffix}"
                slug_counts[base] = suffix + 1
            if original:
                identifier = f"anchor-{index}"
                self.ids.setdefault(original, identifier)
                node.attrs["output-id"] = identifier
                if node.attrs.get("epub:type") in {"footnote", "endnote"}:
                    self.note_ids.add(identifier)
            if heading:
                self.headings.append(
                    (
                        _plain(node).strip() or "Section",
                        node.attrs["output-id"],
                        int(node.tag[1]),
                    )
                )

        self.sections = [self.root.children]
        self.section_ids = {}
        self.section_titles = []
        self._split_sections()
        self._return_links(cancel)

    def _return_links(self, cancel):
        """Complete two-way navigation after splitting, preserving author links."""
        if not self.note_ids:
            return
        targets = {}
        references = {}
        # A generated ID belongs to the source file of the callout, even
        # when the note itself lives in a separate spine document.
        counter = 0
        for section, group in enumerate(self.sections):
            for node in _nodes(Node("div", children=group)):
                counter += 1
                if counter % 512 == 0:
                    check_cancel(cancel)
                attrs = node.attrs
                if attrs.get("output-id") in self.note_ids:
                    targets[attrs["output-id"]] = node
                if node.tag != "a" or attrs.get("epub:type") == "backlink":
                    continue
                link = self._href(attrs.get("href", ""))
                if not link.startswith("#") or link[1:] not in self.note_ids:
                    continue
                if not attrs.get("output-id"):
                    origin = f"ref-{counter}"
                    attrs["output-id"] = origin
                    self.section_ids[origin] = section
                references.setdefault(link[1:], []).append(attrs["output-id"])
        for key, refs in references.items():
            target = targets.get(key)
            if target is None or target.tag not in {"aside", "p", "div", "li", "section"}:
                continue
            # Some editions put an empty return anchor after the number.
            # Make the printed note number point at the actual callout.
            if len(refs) == 1:
                for n in _nodes(target):
                    if n.attrs.get("numeric-return"):
                        n.attrs["return-id"] = refs[0]
            existing = {
                "#" + n.attrs["return-id"] if "return-id" in n.attrs else self._href(n.attrs.get("href", ""))
                for n in _nodes(target)
                if n.tag == "a" and n.attrs.get("epub:type") == "backlink"
            }
            for i, origin in enumerate(refs, 1):
                if "#" + origin in existing:
                    continue
                label = "↩" if len(refs) == 1 else f"↩{i}"
                target.children.extend([" ", Node("a", {
                    "epub:type": "backlink", "return-id": origin,
                }, [label])])

    def _split_sections(self):
        """Use meaningful high-level headings; preserve anchors across files.

        Small documents and complex nested layouts retain their original
        single XHTML, rather than manufacturing dozens of tiny chapters.
        """
        from collections import Counter

        levels = Counter(level for _, _, level in self.headings if level <= 3)
        minimum = min(
            (level for level, count in levels.items() if count >= 2),
            default=min(levels, default=1),
        )

        def length(group):
            return sum(
                len(_plain(item)) if isinstance(item, Node) else len(item)
                for item in group
            )

        def partition(items, level):
            groups, current = [], []
            heading_tags = {f"h{n}" for n in range(1, level + 1)}
            for node in items:
                lead = node
                while isinstance(lead, Node) and lead.tag in {
                    "div",
                    "section",
                    "article",
                }:
                    first = next(
                        (
                            child
                            for child in lead.children
                            if (
                                isinstance(child, Node)
                                and (_plain(child).strip() or child.tag == "img")
                            )
                            or (isinstance(child, str) and child.strip())
                        ),
                        None,
                    )
                    if first is None or first is lead:
                        break
                    lead = first
                split = isinstance(lead, Node) and lead.tag in heading_tags
                if (
                    isinstance(node, Node)
                    and "chapter" in node.attrs.get("class", "").split()
                    and any(candidate.tag in heading_tags for candidate in _nodes(node))
                ):
                    split = True
                if (
                    split
                    and current
                    and any(isinstance(c, Node) or c.strip() for c in current)
                ):
                    groups.append(current)
                    current = []
                current.append(node)
            if current:
                groups.append(current)
            return groups

        if length(self.root.children) >= 16384:
            groups = partition(self.root.children, minimum)
            # A large part containing a series of authored subchapters is
            # split at those headings, not at arbitrary character positions.
            for level in range(minimum + 1, 5):
                refined = []
                for group in groups:
                    if length(group) > 100000:
                        refined.extend(partition(group, level))
                    else:
                        refined.append(group)
                if len(refined) > 4000:
                    break
                groups = refined
                if all(length(group) <= 100000 for group in groups):
                    break
            if 1 < len(groups) <= 4000:
                self.sections = groups
        for number, group in enumerate(self.sections):
            title = ""
            for item in group:
                if isinstance(item, Node):
                    for node in _nodes(item):
                        identifier = node.attrs.get("output-id")
                        if identifier:
                            self.section_ids[identifier] = number
                        if not title and node.tag in {
                            "h1",
                            "h2",
                            "h3",
                            "h4",
                            "h5",
                            "h6",
                        }:
                            title = " ".join(_plain(node).split())[:300]
            self.section_titles.append(title)

    def cover(self):
        """Use an explicitly identified local cover, not an arbitrary illustration."""
        from pathlib import PurePosixPath

        from .covers import validate_cover

        candidates = [self.cover_reference] if self.cover_reference else []
        for node in _nodes(self.root):
            if node.tag != "img":
                continue
            reference = node.attrs.get("src", "")
            try:
                stem = PurePosixPath(urlsplit(reference).path).stem.casefold()
            except ValueError:
                continue
            if stem in {"cover", "frontcover", "front-cover"}:
                candidates.append(reference)
            if len(candidates) >= 8:
                break
        for reference in dict.fromkeys(candidates):
            data = _asset(self.asset_path, reference, self.source_name is None)
            if data and (cover := validate_cover(data)):
                return cover
        return None

    def _href(self, value, section=None):
        if web_link(value):
            return value
        try:
            p = urlsplit(value)
            if p.scheme or p.netloc or p.query:
                return ""
            path = unquote(p.path, errors="strict")
            if path and path not in {
                self.source_name or self.path.name,
                "./" + (self.source_name or self.path.name),
            }:
                return ""
            anchor = unquote(p.fragment, errors="strict")
            if anchor not in self.ids:
                return ""
            identifier = self.ids[anchor]
            target = self.section_ids.get(identifier, 0)
            if section is not None and target != section:
                from .epub_converter import _page_name

                return _page_name(target) + "#" + identifier
            return "#" + identifier
        except (ValueError, UnicodeError):
            return ""

    def serialize(self, writer, archive, section=0):
        from .converter_typography import typography
        from .epub_converter import _text

        def emit(node, literal=False):
            if isinstance(node, str):
                return _text(node if literal else typography(node, writer.language))
            literal = literal or node.tag in {"code", "pre", "kbd", "samp", "math"}
            check_cancel(writer.cancel)
            a = node.attrs
            tag = node.tag
            if tag == "img":
                data = _asset(
                    self.asset_path, a.get("src", ""), self.source_name is None
                )
                if data and validate_illustration(data) is not None:
                    name = writer.image(archive, data)
                    self.image_count += 1
                    anchor = (
                        (' id="' + a["output-id"] + '"') if a.get("output-id") else ""
                    )
                    return (
                        "<img"
                        + anchor
                        + ' src="'
                        + name
                        + '" alt="'
                        + _text(a.get("alt", ""))
                        + '"/>'
                    )
                from .epub_converter import ConversionError
                from .i18n import _

                reference = a.get("src", "")
                # Managed HTML/Markdown imports contain the document, not
                # companion files; never present a knowingly incomplete
                # conversion as a success. The explicit original file can
                # supply the local image directory.
                if (
                    self.source_name is not None
                    and reference
                    and not reference.startswith("data:")
                ):
                    try:
                        parsed = urlsplit(reference)
                        local = (
                            not parsed.scheme
                            and not parsed.netloc
                            and not parsed.path.startswith("/")
                            and ".." not in unquote(parsed.path).split("/")
                        )
                    except ValueError:
                        local = False
                    if local:
                        raise ConversionError(
                            _(
                                "Select the original HTML or Markdown file with its illustration folder."
                            )
                        )
                self.missing_images += 1
                anchor = (' id="' + a["output-id"] + '"') if a.get("output-id") else ""
                return (
                    '<span class="caption"'
                    + anchor
                    + ">"
                    + _text(
                        _("Image unavailable: {name}").format(
                            name=a.get("alt") or "image"
                        )
                    )
                    + "</span>"
                )
            attrs = []
            if a.get("output-caption"):
                attrs.append('class="caption"')
            if a.get("output-id"):
                attrs.append('id="' + a["output-id"] + '"')
            if a.get("dir") in {"ltr", "rtl", "auto"}:
                attrs.append('dir="' + a["dir"] + '"')
            if re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", a.get("lang", "")):
                attrs.append('lang="' + _text(a["lang"]) + '"')
            if a.get("title"):
                attrs.append('title="' + _text(a["title"]) + '"')
            if tag == "a":
                link = self._href(a.get("href", ""), section)
                if "return-id" in a:
                    from .epub_converter import _page_name

                    origin = a["return-id"]
                    source = self.section_ids[origin]
                    link = ("" if source == section else _page_name(source)) + "#" + origin
                if link:
                    attrs.append('href="' + _text(link) + '"')
                else:
                    tag = "span"
                    if a.get("href", "").startswith("#") and len(a["href"]) > 1:
                        self.unresolved += 1
                        if a.get("role") == "doc-noteref" or a.get("epub:type") == "noteref":
                            self.note_references += 1
                if "#" in link and (
                    "footnote-ref" in a.get("class", "").split()
                    or a.get("role") == "doc-noteref"
                    or a.get("epub:type") == "noteref"
                    or link.rsplit("#", 1)[-1] in self.note_ids
                ):
                    self.note_references += 1
                    attrs.append('epub:type="noteref"')
                elif link and a.get("epub:type") == "backlink":
                    attrs.append('epub:type="backlink"')
            if (
                "footnote-item" in a.get("class", "").split()
                or a.get("epub:type") == "footnote"
            ):
                attrs.append('epub:type="footnote"')
            for name in ("start", "value", "colspan", "rowspan"):
                if re.fullmatch(r"[1-9][0-9]{0,2}", a.get(name, "")) and (
                    (name == "start" and tag == "ol")
                    or (name == "value" and tag == "li")
                    or (name in {"colspan", "rowspan"} and tag in {"td", "th"})
                ):
                    attrs.append(f'{name}="{a[name]}"')
            if tag == "th" and a.get("scope") in {"row", "col", "rowgroup", "colgroup"}:
                attrs.append('scope="' + a["scope"] + '"')
            prefix = "<" + tag + (" " + " ".join(attrs) if attrs else "")
            if tag in _VOID:
                return prefix + "/>"
            return (
                prefix
                + ">"
                + "".join(emit(c, literal) for c in node.children)
                + "</"
                + tag
                + ">"
            )

        # Include explicit top for navigation fallback.
        return (
            '<div id="top"'
            + (f' dir="{self.direction}"' if self.direction else "")
            + ">"
            + "".join(emit(c) for c in self.sections[section])
            + "</div>"
        )

    def explicit_contents(self):
        """Use a publisher's explicitly labelled linked contents table."""
        names = {
            "contents",
            "table of contents",
            "оглавление",
            "содержание",
            "зміст",
            "inhaltsverzeichnis",
            "table des matières",
            "índice",
        }
        for table in _nodes(self.root):
            if table.tag != "table":
                continue
            summary = (
                (table.attrs.get("data-summary") or table.attrs.get("summary") or "")
                .strip()
                .casefold()
            )
            caption = next(
                (
                    c
                    for c in table.children
                    if isinstance(c, Node) and c.tag == "caption"
                ),
                None,
            )
            if summary not in names and (
                caption is None or _plain(caption).strip().casefold() not in names
            ):
                continue
            entries = []
            seen = set()
            for row in _nodes(table):
                if row.tag != "tr":
                    continue
                anchors = [
                    (node, self._href(node.attrs.get("href", "")))
                    for node in _nodes(row)
                    if node.tag == "a"
                ]
                targets = [
                    (node, href) for node, href in anchors if href.startswith("#")
                ]
                if len(targets) != 1:
                    continue
                link, href = targets[0]
                if href in seen:
                    continue
                label = " ".join(
                    " ".join(_plain(cell).split())
                    for cell in row.children
                    if isinstance(cell, Node)
                    and cell.tag in {"td", "th"}
                    and _plain(cell).strip()
                )
                page = " ".join(_plain(link).split())
                if re.fullmatch(r"[0-9IVXLCDMivxlcdm]+", page) and label.endswith(page):
                    label = label[: -len(page)].rstrip()
                if not label:
                    continue
                seen.add(href)
                entries.append((label, href[1:], []))
            if len(entries) >= 2:
                return entries
        return []

    def navigation(self, title):
        from .epub_converter import _page_name

        rows = self.headings
        publisher = self.explicit_contents()
        if publisher:
            # Preserve the publisher's labels and order. Infer hierarchy only
            # when all links resolve to headings with known source ranks.
            ranks = {identifier: rank for _, identifier, rank in rows}
            known = all(identifier in ranks for _, identifier, _ in publisher)
            rows = [(label, identifier, ranks[identifier] if known else 0)
                    for label, identifier, _ in publisher]
        roots = outline_tree(rows)
        if not roots:
            roots = [(title, "top", [])]

        def resolve(items):
            return [
                (label, f"{_page_name(self.section_ids.get(identifier, 0))}#{identifier}", resolve(children))
                for label, identifier, children in items
            ]

        return resolve(roots)
