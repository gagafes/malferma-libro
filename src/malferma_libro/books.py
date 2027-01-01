"""Small, bounded ebook readers with no network access or executable content.

EPUB, MOBI, FB2, HTML and Markdown are converted to plain text. PDF, DjVu and CBZ pages retain their
original layout and are rendered lazily, without executable content.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
import base64
import binascii
from bisect import bisect_left
from dataclasses import dataclass, field
import hashlib
from html.parser import HTMLParser
import os
from pathlib import Path
import posixpath
import re
import stat
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlsplit
# ElementTree is used for types/traversal; untrusted input uses xmlutil.parse_xml.
import xml.etree.ElementTree as ET  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml
import zipfile
import zlib

from .i18n import _
from .cbz import _directory_preflight
from .illustrations import (
    ImageData, InlineImage, validate_illustration,
    MAX_IMAGE_BYTES as MAX_ILLUSTRATION_BYTES,
    MAX_TOTAL_IMAGE_BYTES as MAX_ILLUSTRATION_TOTAL,
    MAX_IMAGES as MAX_ILLUSTRATIONS,
    MAX_IMAGE_REFERENCES,
)
from .tasks import check_cancel
from .epub_notes import add_printed_notes
from .xmlutil import XMLLimitError, parse_xml

if TYPE_CHECKING:
    from .covers import CoverData
    from .cbz import CbzDocument
    from .djvu import DjvuDocument
    from .pdf import PdfDocument


MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_CBZ_FILE_BYTES = 512 * 1024 * 1024
MAX_ZIP_BYTES = 128 * 1024 * 1024
MAX_ENTRY_BYTES = 32 * 1024 * 1024
MAX_ZIP_ENTRIES = 10_000
MAX_ZIP_DIRECTORY_BYTES = 8 * 1024 * 1024
MAX_XML_DEPTH = 128
MAX_XML_NODES = 200_000
MAX_LITERARY_BLOCKS = 4096
MAX_TEXT_CHARS = 32 * 1024 * 1024
MAX_IMAGE_REFERENCE_CHARS = 4096
_XML_TOKENS = re.compile(
    br"<!--|<!\[CDATA\[|<!\s*(?P<kind>ENTITY|DOCTYPE)\b", re.I,
)
_SAFE_DOCTYPE = re.compile(
    br'''<!DOCTYPE\s+[A-Za-z_:][A-Za-z0-9_.:-]*'''
    br'''(?:\s+(?:SYSTEM\s+(?:"[^"\[\]]*"|'[^'\[\]]*')'''
    br'''|PUBLIC\s+(?:"[^"\[\]]*"|'[^'\[\]]*')'''
    br'''\s+(?:"[^"\[\]]*"|'[^'\[\]]*')))?\s*>''', re.I,
)


class BookError(ValueError):
    """A book is unsupported, malformed, unsafe or exceeds a resource limit."""


@dataclass(frozen=True)
class Footnote:
    start: int
    end: int
    text: str
    styles: tuple[tuple[int, int, str], ...] = ()


@dataclass(frozen=True)
class BookLink:
    start: int
    end: int
    chapter: int | None = None
    offset: int = 0
    url: str = ""
    show_contents: bool = False


def web_link(href: str) -> bool:
    if len(href) > 8192 or any(c.isspace() or ord(c) < 32 for c in href):
        return False
    try:
        parts = urlsplit(href)
        return (parts.scheme in ("https", "http") and bool(parts.hostname)
                and parts.username is None and "\\" not in parts.netloc)
    except ValueError:
        return False


@dataclass
class Chapter:
    title: str
    text: str
    kind: str = "chapter"
    level: int = 0
    anchors: dict[str, int] = field(default_factory=dict)
    images: list[InlineImage] = field(default_factory=list)
    footnotes: list[Footnote] = field(default_factory=list)
    links: list[BookLink] = field(default_factory=list)
    headings: list[tuple[int, int, int]] = field(default_factory=list)
    display_title: str = ""
    literary_blocks: list[tuple[int, int, str]] = field(default_factory=list)
    code_ranges: list[tuple[int, int]] = field(default_factory=list)
    display_inserts: list[tuple[int, str]] = field(default_factory=list)
    conversion_styles: list[tuple[int, int, str]] = field(default_factory=list)
    # Text offset and original one-based page number for EPUB conversion.
    source_pages: list[tuple[int, int]] = field(default_factory=list)


@dataclass
class NavigationEntry:
    title: str
    chapter: int
    offset: int = 0
    level: int = 0
    kind: str = "chapter"


@dataclass
class Book:
    title: str
    author: str
    chapters: list[Chapter]
    format: str
    pdf_document: PdfDocument | None = None
    djvu_document: DjvuDocument | None = None
    outline: list[NavigationEntry] = field(default_factory=list)
    cover: CoverData | None = None
    cbz_document: CbzDocument | None = None
    language: str = ""

    conversion_warnings: list[str] = field(default_factory=list)
    compact_paragraphs: bool = False
    conversion_report: dict = field(default_factory=dict)
    source_pdf_id: str = ""
    linked_position: tuple | None = None
    publication: dict[str, str] = field(default_factory=dict)

    @property
    def page_document(self) -> PdfDocument | DjvuDocument | CbzDocument | None:
        """Return the lazy backend for a document with fixed page layout."""
        return self.pdf_document or self.djvu_document or self.cbz_document


def _merge_image_only_chapters(chapters: list[Chapter], outline: list[NavigationEntry]) -> tuple[list[Chapter], list[NavigationEntry]]:
    """Keep existing text chapter indices while retaining adjacent artwork.

    Older versions omitted empty-text documents and sections entirely. Their
    artwork belongs before the next text chapter, or after the final one;
    image-only books retain their own reading documents instead.
    """
    reading = [index for index, chapter in enumerate(chapters) if chapter.text]
    if not reading or len(reading) == len(chapters):
        return chapters, outline
    targets: list[int] = [0] * len(chapters)
    following = reading[-1]
    for index in range(len(chapters) - 1, -1, -1):
        if chapters[index].text:
            following = index
        targets[index] = following
    new_indices = {index: number for number, index in enumerate(reading)}
    image_groups: list[list[InlineImage]] = [[] for _index in reading]
    deltas = [0] * len(chapters)
    for index, chapter in enumerate(chapters):
        target = targets[index]
        delta = len(chapters[target].text) if target < index else 0
        deltas[index] = delta
        image_groups[new_indices[target]].extend(
            InlineImage(image.offset + delta, image.image, image.alt,
                        tuple(position + delta for position in image.caption) if image.caption else None,
                        image.caption_text)
            for image in chapter.images)
        if target != index:
            for anchor, offset in chapter.anchors.items():
                chapters[target].anchors.setdefault(anchor, offset + delta)
    kept = [chapters[index] for index in reading]
    for chapter, images in zip(kept, image_groups):
        chapter.images = images
        chapter.links = [
            link if link.chapter is None else BookLink(
                link.start, link.end, new_indices[targets[link.chapter]], link.offset + deltas[link.chapter])
            for link in chapter.links
        ]
    navigation = [NavigationEntry(entry.title, new_indices[targets[entry.chapter]],
                                  entry.offset + deltas[entry.chapter], entry.level, entry.kind)
                  for entry in outline]
    return kept, navigation


def file_size_limit(path: Path | str) -> int:
    """Comic archives have a separate bounded budget; text limits stay unchanged."""
    return MAX_CBZ_FILE_BYTES if Path(path).suffix.casefold() == ".cbz" else MAX_FILE_BYTES


def file_size_error(path: Path | str) -> str:
    return (_("The CBZ archive exceeds the permitted size (512 MiB)") if Path(path).suffix.casefold() == ".cbz"
            else _("The book exceeds the size limit (64 MiB)"))


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _inline(element: ET.Element | None) -> str:
    return " ".join("".join(element.itertext()).split()) if element is not None else ""


def _children(element: ET.Element, tag: str) -> list[ET.Element]:
    return [child for child in element if _local(child.tag) == tag]


def _child(element: ET.Element, tag: str) -> ET.Element | None:
    return next((child for child in element if _local(child.tag) == tag), None)


def _xml_declarations(data: bytes) -> Iterator[tuple[re.Match[bytes], int]]:
    """Scan each byte once, leaving comment/CDATA contents uninterpreted.

    Matching whole comments with a regular expression retries every opener
    when a damaged file contains many openers without a closing delimiter.
    An unfinished literal or declaration instead consumes the remaining input;
    the actual XML/HTML parser decides whether that input is well formed.
    """
    position = 0
    while token := _XML_TOKENS.search(data, position):
        kind = token.group("kind")
        if kind is None:
            closing = b"-->" if token.group() == b"<!--" else b"]]>"
            end = data.find(closing, token.end())
            if end < 0:
                return
            position = end + len(closing)
        else:
            end = data.find(b">", token.end())
            yield token, len(data) if end < 0 else end
            if end < 0:
                return
            position = end + 1


def _xml(data: bytes, label: str, *, allow_doctype: bool = False) -> ET.Element:
    if len(data) > MAX_ENTRY_BYTES:
        raise BookError(_("{label}: the XML exceeds the size limit").format(label=label))
    # Removing NULs also detects declarations in UTF-16/UTF-32 documents.
    declarations = data.replace(b"\x00", b"")
    for declaration, _end in _xml_declarations(declarations):
        kind = declaration.group("kind")
        if kind.upper() == b"ENTITY":
            raise BookError(_("{label}: DTD and XML entity declarations are not allowed").format(label=label))
        # Older EPUBs commonly declare an OPF, XHTML or NCX external DTD.
        # ElementTree does not fetch it. Permit only the declaration itself,
        # never an internal subset or an entity definition.
        safe_doctype = _SAFE_DOCTYPE.match(declarations, declaration.start())
        if not allow_doctype or safe_doctype is None:
            raise BookError(_("{label}: DTD and XML entity declarations are not allowed").format(label=label))
    try:
        root = parse_xml(data, max_nodes=MAX_XML_NODES, max_depth=MAX_XML_DEPTH)
    except XMLLimitError as exc:
        raise BookError(f"{label}: {exc}") from exc
    except (ET.ParseError, LookupError, ValueError) as exc:
        raise BookError(_("{label}: malformed XML").format(label=label)) from exc
    return root


def _clean_text(text: str) -> str:
    lines = [re.sub(r"[^\S\n]+", " ", line).strip() for line in text.replace("\xa0", " ").splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _clean_positions(text: str, positions: dict[object, int]) -> tuple[str, dict[object, int]]:
    """Apply the text whitespace rules while mapping raw boundaries to Unicode offsets.

    Each pass walks the matches and sorted anchors once. Mapping complete
    prefixes separately would take quadratic time for a book with many IDs.
    """
    if not positions:
        return _clean_text(text), {}
    # Single ASCII spaces and bare newlines already have their final
    # representation. Avoid allocating a slice and a mapping step per word.
    ordered = sorted(positions.items(), key=lambda item: item[1])
    for expression, replacement in (
        (r"\r\n|[\r\v\f\x1c-\x1e\x85\u2028\u2029]", "\n"),
        (r"[^\S\n ][^\S\n]*| [^\S\n]+", " "),
        (r" \n ?|\n ", "\n"),
        (r"\n{3,}", "\n\n"),
        (r"^\s+|\s+$", ""),
    ):
        pattern = re.compile(expression)
        if not pattern.search(text):
            continue
        mapped: dict[object, int] = {}
        parts: list[str] = []
        index = cursor = length = 0
        for match in pattern.finditer(text):
            while index < len(ordered) and ordered[index][1] < match.start():
                key, offset = ordered[index]
                mapped[key] = length + offset - cursor
                index += 1
            prefix = text[cursor:match.start()]
            parts.extend((prefix, replacement))
            length += len(prefix) + len(replacement)
            while index < len(ordered) and ordered[index][1] < match.end():
                # A boundary before a whitespace run stays before its
                # replacement; a boundary inside it targets the next text.
                mapped[ordered[index][0]] = length - len(replacement) if ordered[index][1] == match.start() else length
                index += 1
            cursor = match.end()
        while index < len(ordered):
            key, offset = ordered[index]
            mapped[key] = length + offset - cursor
            index += 1
        parts.append(text[cursor:])
        text, positions = "".join(parts), mapped
        # The transformation is monotone, so insertion order remains sorted.
        ordered = list(mapped.items())
    return text, {key: min(len(text), max(0, offset)) for key, offset in positions.items()}


def _semantic_kind(values: str) -> str:
    tokens = set(values.lower().split())
    if tokens & {"notes", "comments", "commentary", "footnote", "endnote", "footnotes", "endnotes", "rearnotes", "doc-footnote", "doc-endnote", "doc-endnotes"}:
        return "notes"
    if tokens & {"appendix", "appendices", "doc-appendix"}:
        return "appendix"
    if tokens & {"frontmatter", "preface", "foreword", "introduction", "doc-preface", "doc-foreword", "doc-introduction"}:
        return "frontmatter"
    if tokens & {"bodymatter", "chapter", "part", "doc-chapter", "doc-part"}:
        return "chapter"
    return ""


def _title_kind(title: str) -> str:
    # Exact section labels are useful in older books without semantic markup;
    # ordinary chapter titles mentioning notes must remain ordinary chapters.
    label = title.casefold().strip(" \t\r\n.:;—–-[]()")
    if label in {"примечания", "примѣчанія", "сноски", "комментарии", "примітки", "виноски",
                 "notes", "endnotes", "footnotes", "commentary", "anmerkungen", "fußnoten"}:
        return "notes"
    if label in {"приложение", "приложения", "appendix", "appendices"}:
        return "appendix"
    return ""


def _element_kind(element: ET.Element) -> str:
    return _semantic_kind(" ".join(element.get(key, "") for key in (
        "{http://www.idpf.org/2007/ops}type", "epub:type", "type", "role", "name",
    )))


class _IllustrationStore:
    """A book-wide budget and cache; optional artwork never replaces its text."""

    def __init__(self, cancel=None) -> None:
        self.references = 0
        self.total_bytes = 0
        self.assets: dict[bytes, ImageData] = {}
        self.cache: dict[str, ImageData | None] = {}
        self.invalid: set[bytes] = set()
        self.cancel = cancel
        self.missing = 0

    @property
    def remaining_references(self) -> int:
        return max(0, MAX_IMAGE_REFERENCES - self.references)

    def load(self, key: str, read: Callable[[], bytes | None]) -> ImageData | None:
        image = self._load(key, read)
        if image is None:
            self.missing += 1
        return image

    def _load(self, key: str, read: Callable[[], bytes | None]) -> ImageData | None:
        check_cancel(self.cancel)
        if not self.remaining_references:
            return None
        self.references += 1
        if key in self.cache:
            return self.cache[key]
        self.cache[key] = None
        data = read()
        if not data or len(data) > MAX_ILLUSTRATION_BYTES:
            return None
        digest = hashlib.sha256(data).digest()
        if digest in self.invalid:
            return None
        image = self.assets.get(digest)
        if image is not None:
            self.cache[key] = image
            return image
        if len(self.assets) >= MAX_ILLUSTRATIONS or self.total_bytes + len(data) > MAX_ILLUSTRATION_TOTAL:
            return None
        image = validate_illustration(data)
        check_cancel(self.cancel)
        if image is not None:
            self.assets[digest] = image
            self.cache[key] = image
            self.total_bytes += len(data)
        else:
            self.invalid.add(digest)
        return image


@dataclass
class _ImageReference:
    offset: int
    path: str
    alt: str = ""
    caption: tuple[int, int] | None = None


@dataclass
class _Figure:
    depth: int
    images: list[int] = field(default_factory=list)
    caption: int | None = None
    ambiguous: bool = False


def _image_reference(base: str | None, value: str) -> str | None:
    """Bound optional URI expansion before joining inherited xml:base values."""
    if base is None or len(base) > MAX_IMAGE_REFERENCE_CHARS or len(value) > MAX_IMAGE_REFERENCE_CHARS:
        return None
    try:
        path = _reference(base, value)
    except BookError:
        return None
    return path if len(path) <= MAX_IMAGE_REFERENCE_CHARS else None


class _TextHTML(HTMLParser):
    _blocks = {
        "address", "article", "aside", "blockquote", "dd", "div", "dl", "dt",
        "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6",
        "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table",
        "tr", "ul",
    }
    _hidden = {"head", "script", "style", "template", "svg", "math"}
    _void = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self, *, image_base: str | None = None, image_limit: int = 0, for_conversion: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden: list[str] = []
        self.heading_parts: list[str] = []
        self.heading_levels: list[int] = []
        self.literary_kinds: list[str] = []
        self.conversion_kinds: list[str] | None = [] if for_conversion else None
        self.heading = ""
        self.heading_tag: str | None = None
        self.pre_depth = 0
        self.length = 0
        self.anchors: dict[str, int] = {}
        self.anchor_kinds: dict[str, str] = {}
        self.elements: list[tuple[str, str]] = []
        self.root_kind = ""
        self.main_text = False
        self.note_text = False
        self.image_base = image_base
        self.image_limit = image_limit
        self.omitted_images = 0
        self.images: list[_ImageReference] = []
        self.image_contexts: list[tuple[str, str | None]] = []
        self.figures: list[_Figure] = []
        self.caption_count = 0
        self.image_captions: dict[int, int] = {}
        self.element_count = 0
        self.note_positions: dict[object, int] = {}
        self.note_frames: dict[int, list[object]] = {}
        self.note_links: list[tuple[str, bool]] = []
        self.css_note_refs: set[int] = set()
        self.backlink_indices: set[int] = set()
        self._legacy_note_anchor: str | None = None
        self._last_text_end = 0

    def _image_start(self, tag: str, attributes: dict[str, str | None]) -> None:
        if not self.image_limit:
            if self.conversion_kinds is not None and tag in {"img", "image"} and not self.hidden:
                self.omitted_images += 1
            return
        base = self.image_contexts[-1][1] if self.image_contexts else self.image_base
        if base is not None and len(base) > MAX_IMAGE_REFERENCE_CHARS:
            base = None
        if "xml:base" in attributes and base is not None:
            value = attributes["xml:base"] or ""
            base = _image_reference(base, value)
            if base is not None and urlsplit(value).path.endswith("/"):
                base = base + "/" if len(base) < MAX_IMAGE_REFERENCE_CHARS else None
        # Keep SVG wrappers invisible to the text converter, but retain their
        # embedded raster image references. Script/head/template content stays hidden.
        allowed = not self.hidden or all(item == "svg" for item in self.hidden)
        source = None
        if tag == "img" and not self.hidden:
            source = attributes.get("src")
        elif tag == "image" and allowed:
            source = attributes.get("href") or attributes.get("xlink:href")
        if source and allowed and base is not None and len(self.images) < self.image_limit:
            path = _image_reference(base, source)
            if path is not None:
                if self.figures:
                    self.figures[-1].images.append(len(self.images))
                self.images.append(_ImageReference(self.length, path, (attributes.get("alt") or "")[:4096]))
            elif self.conversion_kinds is not None:
                self.omitted_images += 1
        elif source and allowed and self.conversion_kinds is not None:
            self.omitted_images += 1
        # The optional resolver stays bounded even inside ignored SVG markup.
        if tag not in self._void and len(self.image_contexts) < MAX_XML_DEPTH:
            self.image_contexts.append((tag, base))

    def _append(self, value: str) -> None:
        self.parts.append(value)
        self.length += len(value)
        if self.conversion_kinds is not None and value.strip():
            self._last_text_end = self.length

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.element_count += 1
        # EPUB text uses the same depth bound as its XML metadata. Without it,
        # mismatched closing tags repeatedly scan an unbounded element stack.
        if self.element_count > MAX_XML_NODES or len(self.elements) + len(self.hidden) >= MAX_XML_DEPTH:
            raise BookError(_("The markup file is too complex."))
        attributes = dict(attrs)
        self._image_start(tag, attributes)
        if self.hidden:
            if tag in self._hidden:
                self.hidden.append(tag)
            return
        if tag in self._hidden:
            self.hidden.append(tag)
            return
        inherited = self.elements[-1][1] if self.elements else ""
        explicit = _semantic_kind(" ".join(attributes.get(key) or "" for key in ("epub:type", "role")))
        # Gutenberg marks the note body with a CSS class instead of epub:type.
        # Never infer a note from a generic internal link or its number alone.
        classes = (attributes.get("class") or "").split()
        if not explicit and tag in {"p", "div", "aside", "li"} and "footnote" in classes:
            explicit = "notes"
        legacy_note = None
        if self.conversion_kinds is not None and tag in {"p", "div", "aside", "li"} and "foot" in classes:
            anchor = self._legacy_note_anchor
            if anchor and self._last_text_end <= self.anchors[anchor] and self.length - self.anchors[anchor] <= 256:
                legacy_note = anchor
                self._legacy_note_anchor = None
                explicit = "notes"
        kind = explicit or inherited
        if tag in {"html", "body"} and explicit:
            self.root_kind = explicit
        if tag not in self._void:
            self.elements.append((tag, kind))
        if tag == "pre":
            self.pre_depth += 1
        if tag in self._blocks:
            self._append("\n\n")
        elif tag == "br":
            self._append("\n")
        elif tag in {"td", "th"}:
            self._append(" | ")
        if legacy_note:
            self.anchors[legacy_note] = self.length
            self.anchor_kinds[legacy_note] = "notes"
            self.note_frames.setdefault(len(self.elements), []).append(("target", legacy_note))
        if self.image_limit:
            if tag == "figure":
                self.figures.append(_Figure(len(self.elements)))
            elif tag == "figcaption" and self.figures and self.figures[-1].depth + 1 == len(self.elements):
                figure = self.figures[-1]
                if figure.caption is not None:
                    figure.ambiguous = True
                else:
                    index = self.caption_count
                    self.caption_count += 1
                    figure.caption = index
                    self.note_positions[("caption-start", index)] = self.length
                    self.note_frames.setdefault(len(self.elements), []).append(("caption-end", index))
        # Some editions put fn-N on the return link itself. Its closing
        # tag ends only the label, while the parent contains the explanation.
        return_number = None
        if tag == "a" and inherited == "notes":
            return_number = re.fullmatch(r"fnref-([0-9]+)", (attributes.get("href") or "").partition("#")[2])
        for anchor in (attributes.get("id"), attributes.get("name") if tag == "a" else None):
            if anchor and anchor not in self.anchors:
                self.anchors[anchor] = self.length
                self.anchor_kinds[anchor] = kind
                if self.conversion_kinds is not None and tag == "a" and re.fullmatch(r"linknote-[0-9.]+[a-zA-Z]?", anchor):
                    self._legacy_note_anchor = anchor
                if tag not in self._void:
                    depth = len(self.elements)
                    # Some EPUBs link to a numbered heading, with the note in
                    # the rest of its section and a return link outside it.
                    if (depth > 1 and self.elements[-2][0] == "section"
                            and tag in {"h1", "h2", "h3", "h4", "h5", "h6"}):
                        self.note_frames.setdefault(depth - 1, []).append(("section-end", anchor))
                    if return_number and anchor == "fn-" + return_number[1]:
                        depth -= 1
                    self.note_frames.setdefault(depth, []).append(("target", anchor))
        if tag == "a" and (href := attributes.get("href")):
            tokens = (attributes.get("epub:type") or "").split() + (attributes.get("role") or "").split()
            index = len(self.note_links)
            if "note-ref" in classes:
                self.css_note_refs.add(index)
            legacy_ref = False
            if self.conversion_kinds is not None:
                marker = re.fullmatch(r"linknoteref-([0-9.]+[a-zA-Z]?)", attributes.get("id") or "")
                legacy_ref = bool(marker and href.partition("#")[2] == "linknote-" + marker[1])
            self.note_links.append((href, legacy_ref or bool({"noteref", "doc-noteref"}.intersection(tokens))))
            if return_number or {"backlink", "doc-backlink", "footnote-backref",
                                 "footnote-backlink"}.intersection(tokens + classes):
                self.backlink_indices.add(index)
            self.note_positions[("start", index)] = self.length
            self.note_frames.setdefault(len(self.elements), []).append(("end", index))
        level = tag[1:] if tag in {"h1", "h2", "h3", "h4", "h5", "h6"} else None
        if not level and attributes.get("role") == "heading":
            level = attributes.get("aria-level") or "2"
        if not level and tag in {"p", "div"}:
            style = re.search(r"(?:^|\s)(?:h|heading)[_-]?([1-6])(?=\s|$)",
                              attributes.get("class") or "", re.IGNORECASE)
            if style:
                level = style.group(1)
            elif tag == "p" and "title" in (attributes.get("epub:type") or "").split():
                level = "2"
        if level and tag not in self._void:
            index = len(self.heading_levels)
            self.heading_levels.append(int(level) if level in {"1", "2", "3", "4", "5", "6"} else 2)
            self.note_positions[("heading-start", index)] = self.length
            self.note_frames.setdefault(len(self.elements), []).append(("heading-end", index))
        if tag in {"article", "aside", "blockquote", "div", "p", "section"}:
            roles = set((attributes.get("role") or "").split())
            types = set((attributes.get("epub:type") or "").split())
            literary = (
                "epigraph" if "doc-epigraph" in roles or types & {"epigraph", "z3998:epigraph"}
                else "verse" if types & {"poem", "verse", "stanza", "z3998:poem", "z3998:verse", "z3998:stanza"}
                else "sidebar" if tag == "aside" and "sidebar" in types
                else "quote" if tag == "blockquote" else ""
            )
            if literary and len(self.literary_kinds) < MAX_LITERARY_BLOCKS:
                index = len(self.literary_kinds)
                self.literary_kinds.append(literary)
                self.note_positions[("literary-start", index)] = self.length
                self.note_frames.setdefault(len(self.elements), []).append(("literary-end", index))
        if self.conversion_kinds is not None:
            conversion_tag = {"b": "strong", "strong": "strong", "i": "em", "em": "em",
                              "s": "s", "strike": "s", "del": "s", "sub": "sub",
                              "sup": "sup", "code": "code"}.get(tag)
            if conversion_tag:
                index = len(self.conversion_kinds)
                self.conversion_kinds.append(conversion_tag)
                self.note_positions[("conversion-start", index)] = self.length
                self.note_frames.setdefault(len(self.elements), []).append(("conversion-end", index))
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"} and not self.heading:
            self.heading_tag = tag
            self.heading_parts = []

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.image_contexts) - 1, -1, -1):
            if self.image_contexts[index][0] == tag:
                del self.image_contexts[index:]
                break
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
            return
        if self.heading_tag == tag:
            self.heading = " ".join("".join(self.heading_parts).split())
            self.heading_tag = None
        if tag == "pre" and self.pre_depth:
            self.pre_depth -= 1
        if tag in self._blocks:
            self._append("\n\n")
        for index in range(len(self.elements) - 1, -1, -1):
            if self.elements[index][0] == tag:
                for depth in range(index + 1, len(self.elements) + 1):
                    for key in self.note_frames.pop(depth, ()):
                        self.note_positions[key] = self.length
                while self.figures and self.figures[-1].depth > index:
                    figure = self.figures.pop()
                    caption = figure.caption
                    if caption is None or figure.ambiguous or not figure.images:
                        continue
                    start = self.note_positions[("caption-start", caption)]
                    end = self.note_positions.get(("caption-end", caption), start)
                    # A caption belongs to its own figure, not to an image in a
                    # nested figure or to an icon inside the caption itself.
                    before = [i for i in figure.images if self.images[i].offset < start]
                    after = [i for i in figure.images if self.images[i].offset >= end]
                    if before or after:
                        self.image_captions[before[-1] if before else after[0]] = caption
                del self.elements[index:]
                break

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            value = data if self.pre_depth else re.sub(r"\s+", " ", data)
            self._append(value)
            if value.strip():
                kind = self.elements[-1][1] if self.elements else ""
                if kind == "notes":
                    self.note_text = True
                else:
                    self.main_text = True
            if self.heading_tag:
                self.heading_parts.append(value)

    def popup_backlinks(self, text, positions):
        return _popup_backlinks(text, (
            (positions[("start", i)], positions.get(("end", i), positions[("start", i)]),
             href, i in self.backlink_indices)
            for i, (href, _explicit) in enumerate(self.note_links)
        ))

    def unknown_decl(self, data: str) -> None:
        if data.startswith("CDATA["):
            # HTMLParser reports XML CDATA through this callback rather than
            # handle_data. Its contents stay literal, including angle brackets.
            self.handle_data(data[6:])


@dataclass
class _HTMLContent:
    text: str
    heading: str
    anchors: dict[str, int]
    anchor_kinds: dict[str, str]
    kind: str
    images: list[_ImageReference] = field(default_factory=list)
    note_links: list[tuple[int, int, str, bool, bool]] = field(default_factory=list)
    note_ends: dict[str, int] = field(default_factory=dict)
    section_notes: dict[str, tuple[str, str]] = field(default_factory=dict)
    headings: list[tuple[int, int, int]] = field(default_factory=list)
    literary_blocks: list[tuple[int, int, str]] = field(default_factory=list)
    backlinks: list[tuple[int, int]] = field(default_factory=list)
    conversion_styles: list[tuple[int, int, str]] = field(default_factory=list)
    omitted_images: int = 0


def _styled_ranges(text, positions, kinds, prefix):
    result = []
    for index, kind in enumerate(kinds):
        start = positions[(prefix + "-start", index)]
        end = positions.get((prefix + "-end", index), start)
        while end > start and text[end - 1].isspace():
            end -= 1
        if start < end:
            result.append((start, end, kind))
    return result


def heading_ranges(text, positions, levels):
    return _styled_ranges(text, positions, levels, "heading")


def _numbered_sections(text, positions, anchors, ends, headings):
    """Match only a numbered heading followed by prose in its own section."""
    sections = {}
    starts = [start for start, _, _ in headings]
    for key, right in positions.items():
        if not isinstance(key, tuple) or key[0] != "section-end":
            continue
        anchor = key[1]
        left, body = anchors[anchor], ends[anchor]
        if not (0 < body - left <= 32 and 0 < right - body <= 32768):
            continue
        number = text[left:body].strip()
        if not number.isdecimal():
            continue
        # A section containing several headings may combine unrelated notes.
        next_heading = bisect_left(starts, body)
        if next_heading < len(starts) and starts[next_heading] < right:
            continue
        if note := text[body:right].strip():
            sections[anchor] = (number, note)
    return sections


def _html_details(data: bytes, label: str, *, image_limit: int = 0, for_conversion: bool = False) -> _HTMLContent:
    declarations = data.replace(b"\x00", b"")
    for declaration, end in _xml_declarations(declarations):
        kind = declaration.group("kind")
        if kind.upper() == b"ENTITY":
            raise BookError(_("{label}: entity declarations are not allowed").format(label=label))
        # HTML's ordinary <!DOCTYPE html> is harmless; internal subsets are not.
        if declarations.find(b"[", declaration.end(), end) >= 0:
            raise BookError(_("{label}: DTD declarations are not allowed").format(label=label))
    try:
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            value = data.decode("utf-16")
        else:
            encoding = re.search(br"<\?xml[^>]*encoding\s*=\s*['\"]([^'\"]+)", data[:512], re.I)
            value = data.decode(encoding.group(1).decode("ascii") if encoding else "utf-8-sig")
        parser = _TextHTML(image_base=label, image_limit=image_limit, for_conversion=for_conversion)
        parser.feed(value)
        parser.close()
    except (UnicodeError, LookupError, ValueError) as exc:
        raise BookError(_("{label}: could not read the EPUB text").format(label=label)) from exc
    positions: dict[object, int] = dict(parser.anchors)
    positions.update(parser.note_positions)
    positions.update({("image", index): image.offset for index, image in enumerate(parser.images)})
    text, mapped = _clean_positions("".join(parser.parts), positions)
    captions = {}
    for image_index, caption in parser.image_captions.items():
        start = mapped[("caption-start", caption)]
        end = mapped[("caption-end", caption)]
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if start < end:
            captions[image_index] = start, end
    images = [_ImageReference(mapped[("image", index)], image.path, image.alt, captions.get(index))
              for index, image in enumerate(parser.images)]
    anchors = {key: offset for key, offset in mapped.items() if isinstance(key, str)}
    kind = parser.root_kind or ("notes" if parser.note_text and not parser.main_text else "")
    links = [(mapped[("start", i)], mapped[("end", i)], href, explicit, i in parser.css_note_refs)
             for i, (href, explicit) in enumerate(parser.note_links) if ("end", i) in mapped]
    ends = {key[1]: offset for key, offset in mapped.items()
            if isinstance(key, tuple) and key[0] == "target"}
    headings = heading_ranges(text, mapped, parser.heading_levels)
    sections = _numbered_sections(text, mapped, anchors, ends, headings)
    return _HTMLContent(text, parser.heading, anchors, parser.anchor_kinds, kind, images, links, ends, sections,
                        headings,
                        _styled_ranges(text, mapped, parser.literary_kinds, "literary"),
                        parser.popup_backlinks(text, mapped),
                        _styled_ranges(text, mapped, parser.conversion_kinds or (), "conversion"),
                        parser.omitted_images)


def _html(data: bytes, label: str) -> tuple[str, str]:
    """Compatibility helper for existing callers that only need text and title."""
    content = _html_details(data, label)
    return content.text, content.heading


_RETURN_LABELS = frozenset({
    "вернуться", "вернуться к тексту", "вернуться к чтению", "вернуться назад",
    "повернутися", "повернутися до тексту", "back", "return", "back to text",
    "return to text", "back to reference", "return to reference", "zurück",
    "zurück zum text", "↩", "↵", "↑", "⏎",
})


def _return_label(label):
    label = " ".join(label.casefold().split()).strip(" []().\ufe0e\ufe0f")
    return label in _RETURN_LABELS or label.strip(" ←↩↵↑⏎") in _RETURN_LABELS


def _popup_backlinks(text, links):
    return sorted((start, end) for start, end, href, explicit in links if start < end and (
        explicit or (end - start <= 100 and "#" in href and not web_link(href)
                     and _return_label(text[start:end]))
    ))


def _footnote_text(text: str, start: int, end: int, backlinks=()) -> str:
    if end <= start:
        end = text.find("\n\n", start)
        if end == -1:
            end = len(text)
    # Backlinks remain navigable in the source chapter. Only the detached
    # note text omits them, so saved offsets and ordinary prose do not change.
    parts = []
    cursor = start
    for index in range(bisect_left(backlinks, (start, -1)), len(backlinks)):
        left, right = backlinks[index]
        if left >= end:
            break
        if right > end:
            continue
        if left >= cursor:
            parts.append(text[cursor:left])
            cursor = right
    parts.append(text[cursor:end])
    return "".join(parts).strip()


class _Archive:
    def __init__(self, path: Path) -> None:
        self._stream = None
        try:
            # ZipFile constructs every ZipInfo before infolist() can enforce a
            # count. Check the bounded directory on this same open file first.
            # A path swapped for a pipe must not block before fstat rejects it.
            source_path = path.resolve(strict=True)
            self._stream = os.fdopen(os.open(source_path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb")
            details = os.fstat(self._stream.fileno())
            if not stat.S_ISREG(details.st_mode) or not 0 < details.st_size <= MAX_FILE_BYTES:
                raise ValueError("Invalid ebook archive")
            _directory_preflight(self._stream, details.st_size, max_entries=MAX_ZIP_ENTRIES,
                                 max_directory_bytes=MAX_ZIP_DIRECTORY_BYTES)
            self.zip = zipfile.ZipFile(self._stream)
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
            if self._stream is not None:
                self._stream.close()
            raise BookError(_("Damaged ZIP book archive")) from exc
        self.names: set[str] = set()
        self._members: dict[str, zipfile.ZipInfo] = {}
        try:
            entries = self.zip.infolist()
            if len(entries) > MAX_ZIP_ENTRIES:
                raise BookError(_("Too many files in the book archive"))
            total = 0
            for entry in entries:
                # EPUB archives are read by member, never unpacked to disk.
                # Canonicalize harmless legacy separators and dot components
                # before lookup; keep all traversal/absolute-path checks.
                raw_name = entry.orig_filename
                separators = raw_name.replace("\\", "/")
                parts = separators.split("/")
                name = "/".join(part for part in parts if part not in {"", "."})
                if (
                    not raw_name or "\x00" in raw_name or separators.startswith("/")
                    or ".." in parts or re.match(r"^[A-Za-z]:", name)
                    or (not name and not separators.endswith("/"))
                    or (path.suffix.casefold() != ".epub" and
                        ("\\" in raw_name or "." in parts))
                ):
                    raise BookError(_("Invalid path in the book archive"))
                if path.suffix.casefold() != ".epub":
                    name = raw_name
                elif separators.endswith("/"):
                    name = (name or ".") + "/"
                if name in self.names:
                    raise BookError(_("Duplicate filenames in the book archive"))
                self.names.add(name)
                self._members[name] = entry
                if entry.flag_bits & 1:
                    raise BookError(_("Encrypted book archives are not supported"))
                if entry.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
                    raise BookError(_("Damaged ZIP book archive"))
                if stat.S_ISLNK(entry.external_attr >> 16):
                    raise BookError(_("Symbolic links are not allowed in book archives"))
                if entry.file_size > MAX_ENTRY_BYTES:
                    raise BookError(_("A file inside the book exceeds the size limit"))
                total += entry.file_size
                if total > MAX_ZIP_BYTES:
                    raise BookError(_("The uncompressed book exceeds the size limit"))
        except Exception:
            self.close()
            raise

    def getinfo(self, name: str) -> zipfile.ZipInfo:
        return self._members[name]

    def read(self, name: str, *, limit=MAX_ENTRY_BYTES) -> bytes:
        if name not in self.names or name.endswith("/"):
            raise BookError(_("The book is missing a file: {name}").format(name=name))
        try:
            with self.zip.open(self.getinfo(name)) as stream:
                data = stream.read(limit + 1)
        except (OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError, zlib.error) as exc:
            raise BookError(_("Could not extract a file from the book: {name}").format(name=name)) from exc
        if len(data) > limit:
            raise BookError(_("A file inside the book exceeds the size limit"))
        return data

    def close(self) -> None:
        self.zip.close()
        self._stream.close()


def _reference(base: str, href: str) -> str:
    try:
        url = urlsplit(href)
        if url.scheme or url.netloc:
            raise BookError(_("An internal EPUB link points outside the book"))
        path = unquote(url.path, errors="strict")
    except (UnicodeError, ValueError) as exc:
        raise BookError(_("Malformed internal EPUB link")) from exc
    if "\\" in path or "\x00" in path or path.startswith("/"):
        raise BookError(_("Invalid path in an internal EPUB link"))
    result = posixpath.normpath(posixpath.join(posixpath.dirname(base), path)) if path else base
    if result == ".." or result.startswith("../") or result.startswith("/"):
        raise BookError(_("An internal EPUB link points outside the archive"))
    return result


@dataclass
class _NavLink:
    title: str
    path: str
    fragment: str = ""
    level: int = 0
    kind: str = ""


def _nav_link(base: str, href: str, title: str, level: int, kind: str = "") -> _NavLink:
    path = _reference(base, href)
    try:
        fragment = unquote(urlsplit(href).fragment, errors="strict")
    except (UnicodeError, ValueError) as exc:
        raise BookError(_("Malformed internal EPUB link")) from exc
    return _NavLink(title, path, fragment, level, kind or _title_kind(title))


def _epub_navigation(archive: _Archive, manifest: dict[str, tuple[str, str, str]], spine: ET.Element) -> list[_NavLink]:
    links: list[_NavLink] = []
    for path, _media, properties in manifest.values():
        if "nav" not in properties.split():
            continue
        root = _xml(archive.read(path), path, allow_doctype=True)
        navs = [node for node in root.iter() if _local(node.tag) == "nav"]
        toc = next((node for node in navs if "toc" in node.attrib.get("{http://www.idpf.org/2007/ops}type", "").split()), None)
        for nav in ([toc] if toc is not None else navs[:1]):
            def walk_list(node: ET.Element, level: int, inherited: str = "") -> None:
                for item in node:
                    if _local(item.tag) not in {"li", "ol", "ul"}:
                        continue
                    if _local(item.tag) in {"ol", "ul"}:
                        walk_list(item, level, inherited)
                        continue
                    label = next((child for child in item if _local(child.tag) in {"a", "span"}), None)
                    kind = _element_kind(item) or (_element_kind(label) if label is not None else "") or inherited
                    title = _inline(label)
                    target = label if label is not None and label.get("href") else next(
                        (child for child in item.iter() if _local(child.tag) == "a" and child.get("href")), None)
                    if target is not None and title:
                        link = _nav_link(path, target.attrib["href"], title, level, kind)
                        links.append(link)
                        kind = link.kind or kind
                    for child in item:
                        if _local(child.tag) in {"ol", "ul"}:
                            walk_list(child, level + 1, kind)
            walk_list(nav, 0, _element_kind(nav))
    # EPUB 3 navigation is authoritative. Do not read an unused legacy NCX:
    # a stale/missing compatibility document must not break the working TOC.
    if links:
        return links
    ncx = manifest.get(spine.get("toc", ""))
    if ncx is None:
        ncx = next((item for item in manifest.values() if item[1] == "application/x-dtbncx+xml"), None)
    if ncx:
        root = _xml(archive.read(ncx[0]), ncx[0], allow_doctype=True)
        ncx_links: list[_NavLink] = []
        def walk_points(node: ET.Element, level: int, inherited: str = "") -> None:
            for point in _children(node, "navPoint"):
                label, content = _child(point, "navLabel"), _child(point, "content")
                title = _inline(label)
                kind = _element_kind(point) or _title_kind(title) or inherited
                if content is not None and content.get("src") and title:
                    ncx_links.append(_nav_link(ncx[0], content.attrib["src"], title, level, kind))
                walk_points(point, level + 1, kind)
        navmap = next((node for node in root.iter() if _local(node.tag) == "navMap"), None)
        if navmap is not None:
            walk_points(navmap, 0)
        links = ncx_links
    return links


def _epub_titles(archive: _Archive, manifest: dict[str, tuple[str, str, str]], spine: ET.Element) -> dict[str, str]:
    """Legacy flat title lookup, retained for callers outside the reader."""
    titles: dict[str, str] = {}
    for link in _epub_navigation(archive, manifest, spine):
        titles.setdefault(link.path, link.title)
    return titles


def _epub(path: Path, *, cancel=None, archive_type=_Archive, for_conversion: bool = False) -> Book:
    archive = archive_type(path)
    try:
        container = _xml(archive.read("META-INF/container.xml"), "container.xml")
        rootfiles = [node for node in container.iter() if _local(node.tag) == "rootfile"]
        if not rootfiles or not rootfiles[0].get("full-path"):
            raise BookError(_("The EPUB contains no book description"))
        package_path = _reference("", rootfiles[0].attrib["full-path"])
        root = _xml(archive.read(package_path), package_path, allow_doctype=True)
        metadata, manifest_node, spine = _child(root, "metadata"), _child(root, "manifest"), _child(root, "spine")
        if metadata is None or manifest_node is None or spine is None:
            raise BookError(_("The EPUB is missing metadata, a file manifest, or the chapter order"))
        title = next((_inline(node) for node in metadata if _local(node.tag) == "title" and _inline(node)), path.stem)
        author = ", ".join(_inline(node) for node in metadata if _local(node.tag) == "creator" and _inline(node))
        language = _inline(_child(metadata, "language"))
        manifest: dict[str, tuple[str, str, str]] = {}
        manifest_ids: set[str] = set()
        for item in manifest_node:
            if _local(item.tag) != "item" or not item.get("id") or not item.get("href"):
                continue
            item_id = item.attrib["id"]
            if item_id in manifest_ids:
                raise BookError(_("Duplicate ID in the EPUB file manifest"))
            manifest_ids.add(item_id)
            media = item.get("media-type", "")
            try:
                item_path = _reference(package_path, item.attrib["href"])
            except BookError:
                if media.startswith("image/"):
                    # An unusable optional manifest image must not invalidate
                    # otherwise local, readable chapter documents.
                    continue
                raise
            manifest[item_id] = (item_path, media, item.get("properties", ""))
        navigation = _epub_navigation(archive, manifest, spine)
        nav_paths = {name for name, media, props in manifest.values()
                     if media == "application/xhtml+xml" and "nav" in props.split()}
        titles: dict[str, str] = {}
        links_by_path: dict[str, list[_NavLink]] = {}
        for link in navigation:
            titles.setdefault(link.path, link.title)
            links_by_path.setdefault(link.path, []).append(link)
        chapters: list[Chapter] = []
        locations: dict[str, int] = {}
        details: dict[str, _HTMLContent] = {}
        processed_spine: set[str] = set()
        text_chars = 0
        text_chapters = 0
        artwork = _IllustrationStore(cancel)

        def image_bytes(name: str) -> bytes | None:
            if name not in archive.names or name.endswith("/"):
                return None
            if archive.getinfo(name).file_size > MAX_ILLUSTRATION_BYTES:
                return None
            try:
                raw = archive.read(name)
                if not for_conversion or not name.casefold().endswith(".svg"):
                    return raw
                # Kindle's generated EPUB sometimes uses a pure SVG raster
                # wrapper for its cover. Extract only a plain local image;
                # never render SVG or load an external resource.
                svg = _xml(raw, name)
                if (svg.tag != "{http://www.w3.org/2000/svg}svg" or len(svg) != 1
                        or (svg.text or "").strip()
                        or set(svg.attrib) - {"width", "height", "viewBox", "preserveAspectRatio", "version", "class", "id"}):
                    return None
                image = svg[0]
                href_key = "{http://www.w3.org/1999/xlink}href"
                if (image.tag != "{http://www.w3.org/2000/svg}image" or len(image)
                        or (image.text or "").strip() or (image.tail or "").strip()
                        or set(image.attrib) - {"x", "y", "width", "height", "href", href_key, "preserveAspectRatio", "id", "class"}):
                    return None
                href = image.get(href_key) or image.get("href") or ""
                parsed = urlsplit(href)
                if not parsed.path or parsed.query or parsed.fragment:
                    return None
                raster = _reference(name, href)
                if (raster not in archive.names or raster.endswith("/")
                        or raster.casefold().endswith(".svg")
                        or archive.getinfo(raster).file_size > MAX_ILLUSTRATION_BYTES):
                    return None
                return archive.read(raster)
            except (BookError, ValueError):
                return None

        def append_document(chapter_path: str, content: _HTMLContent) -> None:
            nonlocal text_chars, text_chapters
            artwork.missing += content.omitted_images
            images = []
            for reference in content.images:
                image = artwork.load(reference.path, lambda name=reference.path: image_bytes(name))
                if image is not None:
                    images.append(InlineImage(reference.offset, image, reference.alt, reference.caption))
            if not content.text and not images:
                return
            text_chars += len(content.text)
            if text_chars > MAX_TEXT_CHARS:
                raise BookError(_("The book text exceeds the size limit"))
            chapter_title = titles.get(chapter_path) or content.heading or _("Chapter {number}").format(
                number=(text_chapters if content.text else len(chapters)) + 1)
            if content.text:
                text_chapters += 1
            document_links = links_by_path.get(chapter_path, [])
            first_link = document_links[0] if document_links else None
            title_kind = _title_kind(chapter_title) if first_link is None or not first_link.fragment or content.anchors.get(first_link.fragment, 0) == 0 else ""
            kind = content.kind or _title_kind(content.heading) or title_kind or "chapter"
            levels = [link.level for link in document_links]
            chapters.append(Chapter(chapter_title, content.text, kind, min(levels, default=0), content.anchors, images,
                                    headings=content.headings, literary_blocks=content.literary_blocks,
                                    conversion_styles=content.conversion_styles))
            locations.setdefault(chapter_path, len(chapters) - 1)
            details[chapter_path] = content

        for itemref in spine:
            check_cancel(cancel)
            if _local(itemref.tag) != "itemref" or itemref.get("linear", "yes") == "no":
                continue
            item = manifest.get(itemref.get("idref", ""))
            if item is None:
                raise BookError(_("The EPUB chapter order refers to a missing file"))
            chapter_path, media, _properties = item
            if media not in {"application/xhtml+xml", "text/html"}:
                raise BookError(_("Unsupported EPUB chapter format: {media}").format(media=media or _("unspecified")))
            if chapter_path in processed_spine:
                continue
            processed_spine.add(chapter_path)
            append_document(chapter_path, _html_details(archive.read(chapter_path), chapter_path,
                                                      image_limit=artwork.remaining_references, for_conversion=for_conversion))

        # A publisher may keep the notes outside the linear spine. Import only
        # local manifest documents explicitly linked by the TOC and identified
        # as notes, not arbitrary links or every nonlinear supplement.
        available = {item[0]: item[1] for item in manifest.values()}
        considered: set[str] = set(locations)
        for link in navigation:
            if link.path in considered or available.get(link.path) not in {"application/xhtml+xml", "text/html"}:
                continue
            considered.add(link.path)
            content = _html_details(archive.read(link.path), link.path, image_limit=artwork.remaining_references, for_conversion=for_conversion)
            supplementary_kind = content.kind or link.kind or _title_kind(content.heading)
            if supplementary_kind == "notes":
                append_document(link.path, content)
                if link.path in locations:
                    chapters[locations[link.path]].kind = "notes"
        if not chapters:
            raise BookError(_("No chapters with text were found in the EPUB file"))
        supplementary: dict[str, _HTMLContent | None] = {}
        resolved_notes: dict[tuple[str, str], str] = {}
        for source_path, content in details.items():
            chapter = chapters[locations[source_path]]
            backlinks = set(content.backlinks)
            for start, end, href, explicit, css_ref in content.note_links:
                if start >= end:
                    continue
                if web_link(href):
                    chapter.links.append(BookLink(start, end, url=href))
                    continue
                try:
                    target_path = _reference(source_path, href)
                    fragment = unquote(urlsplit(href).fragment, errors="strict")
                except (BookError, UnicodeError, ValueError):
                    continue
                if not fragment:
                    if target_path in locations:
                        chapter.links.append(BookLink(start, end, locations[target_path]))
                    elif target_path in nav_paths:
                        chapter.links.append(BookLink(start, end, show_contents=True))
                    continue
                target = details.get(target_path)
                if target is None and explicit and available.get(target_path) in {"application/xhtml+xml", "text/html"}:
                    if target_path not in supplementary and len(supplementary) < 128:
                        check_cancel(cancel)
                        try:
                            auxiliary = _html_details(archive.read(target_path), target_path, for_conversion=for_conversion)
                        except BookError:
                            auxiliary = None
                        supplementary[target_path] = auxiliary
                    target = supplementary.get(target_path)
                if target is None or fragment not in target.anchors:
                    continue
                target_index = locations.get(target_path)
                in_notes_chapter = target_index is not None and chapters[target_index].kind == "notes"
                if css_ref and (start, end) not in backlinks and end - start <= 16:
                    section = target.section_notes.get(fragment)
                    if section and chapter.text[start:end].strip() in (section[0], f"[{section[0]}]"):
                        chapter.footnotes.append(Footnote(start, end, section[1]))
                        continue
                if (start, end) in backlinks or not (
                        explicit or target.kind == "notes" or in_notes_chapter
                        or target.anchor_kinds.get(fragment) == "notes"):
                    if target_index is not None:
                        chapter.links.append(BookLink(start, end, target_index, target.anchors[fragment]))
                    continue
                key = (target_path, fragment)
                if key not in resolved_notes:
                    note_start = target.anchors[fragment]
                    resolved_notes[key] = _footnote_text(
                        target.text, note_start, target.note_ends.get(fragment, note_start), target.backlinks,
                    )
                    if for_conversion and re.fullmatch(r"linknote-[0-9.]+[a-zA-Z]?", fragment):
                        resolved_notes[key] = re.sub(r"^(\d+(?:\.\d+)?[a-zA-Z]?)\s*\(\s*\)\s*", r"\1\n", resolved_notes[key], count=1)
                if note := resolved_notes[key]:
                    chapter.footnotes.append(Footnote(start, end, note))
        add_printed_notes(chapters, cancel)
        outline: list[NavigationEntry] = []
        for link in navigation:
            chapter_index = locations.get(link.path)
            if chapter_index is None:
                continue
            chapter = chapters[chapter_index]
            content = details[link.path]
            offset = chapter.anchors.get(link.fragment, 0) if link.fragment else 0
            kind = content.anchor_kinds.get(link.fragment) or content.kind or link.kind or chapter.kind
            outline.append(NavigationEntry(link.title, chapter_index, offset, link.level, kind))
        covered = {entry.chapter for entry in outline}
        missing = [NavigationEntry(chapter.title, index, level=chapter.level, kind=chapter.kind)
                   for index, chapter in enumerate(chapters) if index not in covered]
        # Merge missing reading documents in one pass while preserving the
        # source TOC's relative order, including non-monotonic fragment links.
        complete: list[NavigationEntry] = []
        cursor = 0
        for entry in outline:
            while cursor < len(missing) and missing[cursor].chapter < entry.chapter:
                complete.append(missing[cursor])
                cursor += 1
            complete.append(entry)
        complete.extend(missing[cursor:])
        outline = complete
        chapters, outline = _merge_image_only_chapters(chapters, outline)
        cover = None
        try:
            from .covers import epub_cover
            cover = epub_cover(archive, root, posixpath.dirname(package_path))
        except Exception:
            # Optional artwork must never prevent opening a readable book.
            pass
        warnings = [_("Illustrations not preserved: {count}").format(count=artwork.missing)] if for_conversion and artwork.missing else []
        # Older Libro exports predate the current stylesheet. Keep the
        # canonical text (including all offsets) intact for existing copies.
        compact = (
            package_path == "EPUB/package.opf" and root.get("unique-identifier") == "bookid"
            and bool(re.fullmatch(r"urn:sha256:[0-9a-f]{64}", _inline(_child(metadata, "identifier"))))
            and "EPUB/nav.xhtml" in nav_paths and "EPUB/chapter-00001.xhtml" in locations
        )
        if compact:
            from .converter_navigation import style_printed_titles
            from .epub_notes import link_text_endnotes

            style_printed_titles(chapters, cancel)
            link_text_endnotes(chapters, cancel)
        from .converter_metadata import epub_publication
        return Book(title, author, chapters, "EPUB", publication=epub_publication(metadata), outline=outline, cover=cover, language=language,
                    conversion_warnings=warnings, compact_paragraphs=compact,
                    conversion_report={"missing": artwork.missing} if artwork.missing else {})
    finally:
        archive.close()


def _fb2_render(element: ET.Element, *, include_sections: bool = False,
                image_loader: Callable[[str], ImageData | None] | None = None,
                images: list[InlineImage] | None = None,
                references: list[tuple[int, int, str]] | None = None,
                note_targets: dict[str, str] | None = None,
                literary_blocks: list[tuple[int, int, str]] | None = None,
                conversion_styles: list[tuple[int, int, str]] | None = None) -> tuple[str, dict[str, int], dict[int, int]]:
    parts: list[str] = []
    positions: dict[object, int] = {}
    length = 0
    artwork: list[tuple[ImageData, str, str]] = []
    links: list[tuple[str, bool]] = []
    kinds: list[str] = []
    conversion_kinds: list[str] = []
    conversion_tags = {"strong":"strong","emphasis":"em","strikethrough":"s","sub":"sub","sup":"sup","code":"code"}
    literary_tags = {"epigraph": "epigraph", "cite": "quote", "stanza": "stanza"}
    blocks = {"p", "title", "subtitle", "v", "stanza", "poem", "cite", "epigraph", "text-author", "annotation", "section"}

    def append(value: str) -> None:
        nonlocal length
        parts.append(value)
        length += len(value)

    def visit(node: ET.Element, *, is_root: bool = False, parent: str = "") -> None:
        tag = _local(node.tag)
        if (tag == "section" and not is_root and not include_sections) or tag == "binary":
            return
        if tag == "image":
            if identifier := node.get("id"):
                positions.setdefault(identifier, length)
            if image_loader is not None and images is not None:
                href = node.get("{http://www.w3.org/1999/xlink}href") or node.get("href", "")
                image = image_loader(href)
                if image is not None:
                    positions[("image", len(artwork))] = length
                    caption = (" ".join(node.get("title", "")[:4096].split())
                               if parent in {"section", "body"} else "")
                    artwork.append((image, node.get("alt", "")[:4096], caption))
            return
        if tag == "empty-line":
            append("\n\n")
            return
        if tag in blocks:
            append("\n\n")
        literary_index = None
        if literary_blocks is not None and tag in literary_tags and len(kinds) < MAX_LITERARY_BLOCKS:
            literary_index = len(kinds)
            kinds.append(literary_tags[tag])
            positions[("literary-start", literary_index)] = length
        if node.get("id"):
            positions.setdefault(node.attrib["id"], length)
        if tag == "section":
            positions[("section", id(node))] = length
        link = None
        if tag == "a" and references is not None:
            href = node.get("{http://www.w3.org/1999/xlink}href") or node.get("href", "")
            if href.startswith("#") or web_link(href):
                link = len(links)
                links.append((href, node.get("type") == "backlink"))
                positions[("link-start", link)] = length
        style_index = None
        if conversion_styles is not None and tag in conversion_tags and len(conversion_kinds)<MAX_XML_NODES:
            style_index=len(conversion_kinds)
            conversion_kinds.append(conversion_tags[tag])
            positions[("conversion-start",style_index)]=length
        if node.text:
            append(node.text)
        previous_image = None
        for child in node:
            child_tag = _local(child.tag)
            # The root title supplies the chapter's navigation label. Nested
            # note/poem titles remain in the reading text exactly once.
            if not (is_root and child_tag == "title"):
                previous_count, start = len(artwork), length
                visit(child, parent=tag)
                if previous_image is not None and child_tag in {"p", "subtitle"}:
                    positions[("caption-start", previous_image)] = start
                    positions[("caption-end", previous_image)] = length
                previous_image = (previous_count if child_tag == "image" and len(artwork) > previous_count
                                  and (artwork[previous_count][2] or (
                                      conversion_styles is not None and tag in {"section", "body"}
                                  )) and not (child.tail or "").strip() else None)
            else:
                previous_image = None
            if child.tail:
                append(child.tail)
        if link is not None:
            positions[("link-end", link)] = length
        if style_index is not None:
            positions[("conversion-end",style_index)]=length
        if literary_index is not None:
            positions[("literary-end", literary_index)] = length
        if note_targets is not None and tag == "section" and node.get("id"):
            positions[("note-end", node.attrib["id"])] = length
        if tag in blocks:
            append("\n\n")

    visit(element, is_root=True)
    text, mapped = _clean_positions("".join(parts), positions)
    if literary_blocks is not None:
        literary_blocks.extend(_styled_ranges(text, mapped, kinds, "literary"))
    if conversion_styles is not None:
        conversion_styles.extend(_styled_ranges(text,mapped,conversion_kinds,"conversion"))
    anchors = {key: offset for key, offset in mapped.items() if isinstance(key, str)}
    sections = {key[1]: offset for key, offset in mapped.items() if isinstance(key, tuple) and key[0] == "section"}
    if images is not None:
        for index, (image, alt, title) in enumerate(artwork):
            caption = None
            if (start := mapped.get(("caption-start", index))) is not None:
                end = mapped[("caption-end", index)]
                while start < end and text[start].isspace():
                    start += 1
                while end > start and text[end - 1].isspace():
                    end -= 1
                from .converter_captions import numbered_caption

                if ((title and end - start == len(title) and text.startswith(title, start))
                        or (not title and end - start <= 600 and numbered_caption(text[start:end]))):
                    caption, title = (start, end), ""
            images.append(InlineImage(mapped[("image", index)], image, alt, caption, title))
    mapped_links = [(mapped[("link-start", i)], mapped[("link-end", i)], href, backlink)
                    for i, (href, backlink) in enumerate(links)]
    if references is not None:
        references.extend((start, end, href) for start, end, href, _backlink in mapped_links)
    if note_targets is not None:
        backlinks = _popup_backlinks(text, mapped_links)
        for identifier, start in anchors.items():
            end = mapped.get(("note-end", identifier))
            if end is not None and end > start:
                note_targets.setdefault(identifier, _footnote_text(text, start, end, backlinks))
    return text, anchors, sections


def _fb2_text(element: ET.Element) -> str:
    return _fb2_render(element)[0]


def _fb2(data: bytes, path: Path, *, cancel=None, for_conversion=False) -> Book:
    root = _xml(data, path.name)
    if _local(root.tag) != "FictionBook":
        raise BookError(_("The file is not an FB2 book"))
    description = _child(root, "description")
    info = _child(description, "title-info") if description is not None else None
    title = _inline(_child(info, "book-title")) if info is not None else ""
    authors = []
    if info is not None:
        for author in _children(info, "author"):
            name = " ".join(filter(None, (_inline(_child(author, part)) for part in ("first-name", "middle-name", "last-name"))))
            authors.append(name or _inline(_child(author, "nickname")))
    bodies = _children(root, "body")
    chapters: list[Chapter] = []
    outline: list[NavigationEntry] = []
    notes: list[tuple[ET.Element, str, int]] = []
    text_chars = 0
    text_chapters = 0
    artwork = _IllustrationStore(cancel)
    binaries: dict[str, ET.Element | None] = {}
    for binary in _children(root, "binary"):
        identifier = binary.get("id", "")
        if identifier:
            binaries[identifier] = None if identifier in binaries else binary

    def binary_bytes(identifier: str) -> bytes | None:
        binary = binaries.get(identifier)
        if binary is None:
            return None
        maximum = ((MAX_ILLUSTRATION_BYTES + 2) // 3) * 4
        parts, count = [], 0
        for part in binary.itertext():
            for start in range(0, len(part), 64 * 1024):
                check_cancel(cancel)
                compact = re.sub(r"\s+", "", part[start:start + 64 * 1024])
                count += len(compact)
                if count > maximum:
                    return None
                parts.append(compact)
        try:
            return base64.b64decode("".join(parts).encode("ascii"), validate=True)
        except (UnicodeError, binascii.Error, ValueError):
            return None

    def load_image(href: str) -> ImageData | None:
        if not href.startswith("#") or len(href) < 2:
            if for_conversion:
                artwork.missing += 1
            return None
        try:
            identifier = unquote(href[1:], errors="strict")
        except UnicodeError:
            return None
        return artwork.load(identifier, lambda: binary_bytes(identifier))

    def append_chapter(chapter: Chapter) -> int:
        nonlocal text_chars, text_chapters
        text_chars += len(chapter.text)
        if text_chars > MAX_TEXT_CHARS:
            raise BookError(_("The book text exceeds the size limit"))
        chapters.append(chapter)
        if chapter.text:
            text_chapters += 1
        return len(chapters) - 1

    pending_links: list[tuple[Chapter, list[tuple[int, int, str]]]] = []
    note_targets: dict[str, str] = {}

    def section(node: ET.Element, default_title: str, level: int, inherited: str = "chapter") -> None:
        title_element = _child(node, "title")
        source_title = _inline(title_element)
        if title_element is not None and _children(title_element, "p"):
            source_title = " ".join(filter(None, map(_inline, _children(title_element, "p"))))
        chapter_title = source_title or default_title
        kind = _element_kind(node) or _title_kind(source_title) or inherited
        if kind == "notes":
            notes.append((node, chapter_title, max(0, level)))
            return
        images: list[InlineImage] = []
        references: list[tuple[int, int, str]] = []
        literary_blocks: list[tuple[int, int, str]] = []
        conversion_styles=[] if for_conversion else None
        text, anchors, _positions = _fb2_render(node, image_loader=load_image, images=images,
                                                references=references, literary_blocks=literary_blocks,
                                                conversion_styles=conversion_styles)
        chapter_index = len(chapters)
        entry = None
        if text or images:
            # Keep titles outside the canonical body: existing FB2 bookmarks,
            # links, narration and reading positions count body characters.
            heading = source_title if source_title != text.partition("\n")[0] else ""
            chapter = Chapter(chapter_title, text, kind, max(0, level), anchors, images,
                              display_title=heading, literary_blocks=literary_blocks,
                              conversion_styles=conversion_styles or [],
                              headings=[(0, len(source_title), min(6, max(1, level + 1)))]
                              if source_title and not heading else [])
            append_chapter(chapter)
            if references:
                pending_links.append((chapter, references))
        if text or images or _local(node.tag) == "section":
            entry = NavigationEntry(chapter_title, chapter_index, level=max(0, level), kind=kind)
            outline.append(entry)
        for child in _children(node, "section"):
            section(child, _("Section {number}").format(number=text_chapters + 1), level + 1, kind)
        if entry is not None and chapter_index == len(chapters):
            outline.remove(entry)
        elif entry is not None and not text and not images:
            first = chapters[chapter_index]
            if node.get("id"):
                first.anchors.setdefault(node.attrib["id"], 0)
            if source_title and source_title != first.display_title:
                first.display_title = (source_title + "\n" + first.display_title).rstrip()

    for body in bodies:
        body_kind = _element_kind(body)
        if body_kind == "notes":
            label = _inline(_child(body, "title")) or (_("Comments") if body.get("name", "").casefold() == "comments" else _("Notes"))
            notes.append((body, label, 0))
        else:
            section(body, title or path.stem.removesuffix(".fb2"), -1, body_kind or "chapter")
    # Appending grouped note bodies keeps all existing main chapter indices
    # stable, including when a note section appears inside a main section.
    for node, note_title, level in notes:
        images = []
        references = []
        text, anchors, positions = _fb2_render(node, include_sections=True, image_loader=load_image,
                                               images=images, note_targets=note_targets, references=references)
        if not text and not images:
            continue
        chapter_index = append_chapter(Chapter(note_title, text, "notes", level, anchors, images))
        pending_links.append((chapters[chapter_index], references))
        outline.append(NavigationEntry(note_title, chapter_index, level=level, kind="notes"))
        number = 0
        def note_entries(parent: ET.Element, depth: int) -> None:
            nonlocal number
            for child in _children(parent, "section"):
                number += 1
                label = _inline(_child(child, "title")) or child.get("id") or _("Note {number}").format(number=number)
                outline.append(NavigationEntry(label, chapter_index, positions.get(id(child), 0), depth, "notes"))
                note_entries(child, depth + 1)
        note_entries(node, level + 1)
    destinations = {}
    for index, chapter in enumerate(chapters):
        for identifier, offset in chapter.anchors.items():
            destinations.setdefault(identifier, (index, offset))
    for chapter, references in pending_links:
        for start, end, href in references:
            if start >= end:
                continue
            if web_link(href):
                chapter.links.append(BookLink(start, end, url=href))
                continue
            try:
                identifier = unquote(href[1:], errors="strict")
            except UnicodeError:
                continue
            if note := note_targets.get(identifier):
                chapter.footnotes.append(Footnote(start, end, note))
            elif identifier in destinations:
                chapter.links.append(BookLink(start, end, *destinations[identifier]))
    if not chapters:
        raise BookError(_("The FB2 contains no readable text"))
    chapters, outline = _merge_image_only_chapters(chapters, outline)
    cover = None
    try:
        from .covers import fb2_cover
        cover = fb2_cover(root)
    except Exception:
        pass
    language = _inline(_child(info, "lang")) if info is not None else ""
    warnings = [_("Illustrations not preserved: {count}").format(count=artwork.missing)] if for_conversion and artwork.missing else []
    from .converter_metadata import fb2_publication
    return Book(title or path.stem.removesuffix(".fb2"), ", ".join(filter(None, authors)), chapters,
                "FB2", outline=outline, cover=cover, language=language, publication=fb2_publication(description), conversion_warnings=warnings,
                conversion_report={"missing": artwork.missing} if artwork.missing else {})


def load_book(path: Path | str, *, cancel=None, source_name: str | None = None, djvu_session=None, for_conversion=False) -> Book:
    """Load supported text books and fixed-layout documents, raising BookError.

    PDF and DjVu loading reads metadata only. Page text and raster images are
    requested from ``page_document`` as the reader visits each page.
    """
    path = Path(path)
    check_cancel(cancel)
    try:
        size = path.stat().st_size
        if not path.is_file():
            raise BookError(_("The specified path is not a file"))
        if size > file_size_limit(path):
            raise BookError(file_size_error(path))
        suffix = path.suffix.lower()
        if suffix in {".djvu", ".djv"}:
            from .djvu import DjvuDocument, DjvuError

            try:
                document = DjvuDocument(path, session=djvu_session)
            except DjvuError as exc:
                raise BookError(str(exc)) from exc
            return Book(
                document.title,
                document.author,
                [Chapter(_("Page {number}").format(number=index + 1), "") for index in range(document.page_count)],
                "DJVU",
                djvu_document=document,
            )
        if suffix == ".pdf":
            from .pdf import PdfDocument, PdfError

            try:
                document = PdfDocument(path)
            except PdfError as exc:
                raise BookError(str(exc)) from exc
            return Book(
                document.title,
                document.author,
                [Chapter(_("Page {number}").format(number=index + 1), "") for index in range(document.page_count)],
                "PDF",
                document,
            )
        if suffix == ".epub":
            return _epub(path, cancel=cancel, for_conversion=for_conversion)
        if suffix == ".mobi":
            from .mobi import load_mobi
            return load_mobi(path, cancel=cancel, for_conversion=for_conversion)
        if suffix in {".html", ".htm", ".xhtml"}:
            from .markup import load_html
            return load_html(path, cancel=cancel, source_name=source_name)
        if suffix in {".md", ".markdown"}:
            from .markup import load_markdown
            return load_markdown(path, cancel=cancel, source_name=source_name)
        if suffix == ".cbz":
            from .cbz import CbzError, load_cbz
            try:
                return load_cbz(path)
            except CbzError as exc:
                raise BookError(str(exc)) from exc
        if suffix == ".zip" and path.name.lower().endswith(".fb2.zip"):
            archive = _Archive(path)
            try:
                names = [name for name in archive.names if name.lower().endswith(".fb2")]
                if len(names) != 1:
                    raise BookError(_("An FB2 archive must contain exactly one .fb2 file"))
                return _fb2(archive.read(names[0]), path, cancel=cancel, for_conversion=for_conversion)
            finally:
                archive.close()
        if suffix not in {".fb2", ".txt"}:
            raise BookError(_("Supported formats: EPUB, MOBI, FB2, FB2.ZIP, TXT, PDF, DjVu, HTML, Markdown, and CBZ"))
        source_path = path.resolve(strict=True)
        with os.fdopen(os.open(source_path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
            details = os.fstat(stream.fileno())
            if not stat.S_ISREG(details.st_mode):
                raise BookError(_("The specified path is not a file"))
            if details.st_size > MAX_FILE_BYTES:
                raise BookError(file_size_error(path))
            data = stream.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise BookError(_("The book exceeds the size limit (64 MiB)"))
        if suffix == ".fb2":
            return _fb2(data, path, cancel=cancel, for_conversion=for_conversion)
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = data.decode("cp1251")
            except UnicodeDecodeError as exc:
                raise BookError(_("TXT files must use UTF-8 or Windows-1251 encoding")) from exc
        if "\x00" in text:
            raise BookError(_("The TXT file contains binary data"))
        text = _clean_text(text)
        if not text:
            raise BookError(_("The text file is empty"))
        return Book(path.stem, "", [Chapter(path.stem, text)], "TXT")
    except BookError:
        raise
    except (OSError, zipfile.BadZipFile) as exc:
        raise BookError(_("Could not read the book: {exc}").format(exc=exc)) from exc
