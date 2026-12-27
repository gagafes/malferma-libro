"""Bounded local HTML/XHTML and CommonMark reading without a web engine.

HTML is parsed as inert text: scripts, styles and embedded documents are not
executed or fetched. CommonMark uses markdown-it-py with raw HTML disabled;
the generated markup goes through the same inert text reader. No
external resource loader is enabled; pipe tables are supported.
"""

from __future__ import annotations

import codecs
from dataclasses import dataclass
from html import escape
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import stat
import unicodedata
import uuid
from urllib.parse import unquote, urlsplit

from .books import (
    Book, BookError, BookLink, Chapter, Footnote, NavigationEntry, web_link, MAX_FILE_BYTES, MAX_TEXT_CHARS,
    MAX_XML_DEPTH, MAX_XML_NODES, _IllustrationStore, _TextHTML, _clean_positions,
    _title_kind, _SAFE_DOCTYPE, heading_ranges, _styled_ranges, _footnote_text,
)
from .illustrations import InlineImage, embedded_image_bytes
from .i18n import _
from .tasks import check_cancel


MAX_HEADINGS = 10000
MAX_METADATA_CHARS = 4096
_VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"})
_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_AUTOCLOSE = frozenset({"p", "li", "dt", "dd", "tr", "td", "th", "option"})
_DECLARATION = re.compile(r"<!--|<!\[CDATA\[|<!\s*(?P<kind>ENTITY|DOCTYPE)\b", re.I)
_SAFE_TEXT_DOCTYPE = re.compile(_SAFE_DOCTYPE.pattern.decode("ascii"), re.I)
_ENCODING = re.compile(br"<\?xml[^>]{0,256}?encoding\s*=\s*['\"]([^'\"]{1,40})", re.I)
_TEXT_ENCODINGS = frozenset({"utf-8", "utf-16", "utf-16-le", "utf-16-be", "utf-32", "utf-32-le", "utf-32-be", "cp1251", "cp1252", "iso8859-1", "koi8-r"})


def _too_complex():
    raise BookError(_("The markup file is too complex."))


class _CharsetHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.charset = ""

    def handle_starttag(self, tag, attrs):
        if tag != "meta" or self.charset:
            return
        attributes = dict(attrs)
        self.charset = attributes.get("charset") or ""
        if not self.charset and (attributes.get("http-equiv") or "").casefold() == "content-type":
            match = re.search(r"charset\s*=\s*['\"]?\s*([A-Za-z0-9_-]{1,40})", attributes.get("content") or "", re.I)
            if match:
                self.charset = match[1]


def _read(path: Path, *, cancel=None) -> bytes:
    check_cancel(cancel)
    try:
        # Resolve an explicitly selected symlink, then validate the actual
        # opened file. A replacement FIFO must not block between stat/open.
        source = path.resolve(strict=True)
        descriptor = os.open(source, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "rb") as stream:
            details = os.fstat(stream.fileno())
            if not stat.S_ISREG(details.st_mode):
                raise OSError("Not a regular file")
            if details.st_size > MAX_FILE_BYTES:
                raise BookError(_("The book exceeds the size limit (64 MiB)"))
            data = stream.read(MAX_FILE_BYTES + 1)
        check_cancel(cancel)
        if len(data) > MAX_FILE_BYTES:
            raise BookError(_("The book exceeds the size limit (64 MiB)"))
        return data
    except OSError as error:
        raise BookError(_("Could not read the book: {exc}").format(exc=error)) from error


def _decode(data: bytes, label: str, *, html: bool) -> str:
    try:
        if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
            text = data.decode("utf-32")
        elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            text = data.decode("utf-16")
        elif data.startswith(codecs.BOM_UTF8):
            text = data.decode("utf-8-sig")
        elif data.startswith(b"<\0"):
            text = data.decode("utf-16-le")
        elif data.startswith(b"\0<"):
            text = data.decode("utf-16-be")
        else:
            declared = ""
            if html:
                xml = _ENCODING.match(data.lstrip()[:1024])
                if xml:
                    declared = xml[1].decode("ascii")
                else:
                    sniffer = _CharsetHTML()
                    sniffer.feed(data[:8192].decode("ascii", errors="ignore"))
                    declared = sniffer.charset
            if declared:
                encoding = codecs.lookup(declared).name
                if encoding not in _TEXT_ENCODINGS:
                    raise LookupError("Not a supported text encoding")
                text = data.decode(encoding)
            else:
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    text = data.decode("cp1251")
    except (UnicodeError, LookupError, AssertionError, ValueError) as error:
        raise BookError(_("{label}: could not read the text.").format(label=label)) from error
    if "\0" in text:
        raise BookError(_("The markup file contains binary data."))
    if len(text) > MAX_TEXT_CHARS:
        raise BookError(_("The book text exceeds the size limit"))
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _check_declarations(text: str, label: str, *, cancel=None) -> None:
    position = 0
    while declaration := _DECLARATION.search(text, position):
        check_cancel(cancel)
        kind = declaration.group("kind")
        if kind is None:
            closing = "-->" if declaration.group() == "<!--" else "]]>"
            end = text.find(closing, declaration.end())
            if end < 0:
                return
            position = end + len(closing)
            continue
        if kind.upper() == "ENTITY" or (safe := _SAFE_TEXT_DOCTYPE.match(text, declaration.start())) is None:
            raise BookError(_("{label}: DTD and XML entity declarations are not allowed").format(label=label))
        position = safe.end()


def _clean_protected(text: str, positions: dict[object, int], spans: list[tuple[int, int]]):
    """Normalize prose while retaining preformatted text and its exact anchors."""
    if not spans:
        return _clean_positions(text, positions)
    for _attempt in range(8):
        prefix = "\ufdd0" + uuid.uuid4().hex + ":"
        if prefix not in text:
            break
    else:
        _too_complex()
    ordered = sorted(positions.items(), key=lambda item: item[1])
    mapped, inside, parts, markers = {}, {}, [], []
    cursor = length = index = 0
    for number, (start, end) in enumerate(spans):
        if end <= start:
            continue
        while index < len(ordered) and ordered[index][1] < start:
            key, offset = ordered[index]
            mapped[key] = length + offset - cursor
            index += 1
        before = text[cursor:start]
        parts.append(before)
        length += len(before)
        marker = prefix + str(number) + "\ufdd1"
        while index < len(ordered) and ordered[index][1] < end:
            key, offset = ordered[index]
            mapped[key] = length
            inside[key] = (number, offset - start)
            index += 1
        parts.append(marker)
        markers.append((number, marker, text[start:end]))
        length += len(marker)
        cursor = end
    while index < len(ordered):
        key, offset = ordered[index]
        mapped[key] = length + offset - cursor
        index += 1
    parts.append(text[cursor:])
    cleaned, mapped = _clean_positions("".join(parts), mapped)
    ordered = sorted(mapped.items(), key=lambda item: item[1])
    parts, result = [], {}
    cursor = length = index = 0
    for number, marker, content in markers:
        start = cleaned.find(marker, cursor)
        if start < 0:
            _too_complex()
        end = start + len(marker)
        while index < len(ordered) and ordered[index][1] < start:
            key, offset = ordered[index]
            result[key] = length + offset - cursor
            index += 1
        before = cleaned[cursor:start]
        parts.append(before)
        length += len(before)
        while index < len(ordered) and ordered[index][1] < end:
            key = ordered[index][0]
            relative = inside[key][1] if key in inside and inside[key][0] == number else 0
            result[key] = length + relative
            index += 1
        parts.append(content)
        length += len(content)
        cursor = end
    while index < len(ordered):
        key, offset = ordered[index]
        result[key] = length + offset - cursor
        index += 1
    parts.append(cleaned[cursor:])
    return "".join(parts), result


@dataclass
class _Heading:
    title: str
    position: object
    level: int
    kind: str


class _MarkupHTML(_TextHTML):
    _hidden = _TextHTML._hidden | {"iframe", "object", "canvas"}

    def __init__(self, *, cancel=None, markdown=False):
        super().__init__()
        self.cancel = cancel
        self.artwork = _IllustrationStore(cancel)
        self.embedded = []
        self.markdown = markdown
        self.markdown_lists = []
        self.list_frames = []
        self.list_markers = []
        self.code_spans = []
        self.inline_code = None
        self.nodes = 0
        self.nesting: list[str] = []
        self.suppressed: list[str] = []
        self.headings: list[_Heading] = []
        self.positions: dict[object, int] = {}
        self.capture = None
        self.pre_start = None
        self.pre_spans = []
        self.title_parts = []
        self.in_title = False
        self.authors = []
        self.slug_counts = {}
        self.heading_aliases: dict[str, tuple[str, str]] = {}
        self.generated_heading_families: dict[str, str] = {}

    def _append(self, value):
        super()._append(value)
        if self.length > MAX_TEXT_CHARS:
            raise BookError(_("The book text exceeds the size limit"))

    def _finish_heading(self):
        if self.capture is None:
            return
        tag, position, parts, kind, anchor = self.capture
        title = " ".join("".join(parts).split())[:MAX_METADATA_CHARS]
        if title:
            if len(self.headings) >= MAX_HEADINGS:
                _too_complex()
            self.headings.append(_Heading(title, position, int(tag[1]) - 1, kind or _title_kind(title) or "chapter"))
            if not anchor:
                slug = re.sub(r"[^\w\s-]", "", unicodedata.normalize("NFKC", title).casefold())
                slug = re.sub(r"\s+", "-", slug).strip("-") or "section"
                base, number = slug, self.slug_counts.get(slug, 0)
                while slug in self.anchors:
                    number += 1
                    slug = base + "-" + str(number)
                self.slug_counts[base] = number
                if number:
                    # Older Malferma Libro based its suffixes on the heading's
                    # ordinal (second = -2). Fall back only if the conventional
                    # anchor does not already resolve to a real destination.
                    self.heading_aliases[f"{base}-{number + 1}"] = base, slug
                self.generated_heading_families[slug] = base
                self.anchors[slug] = self.positions[position]
                self.anchor_kinds[slug] = kind
        self.capture = None

    def handle_starttag(self, tag, attrs):
        check_cancel(self.cancel)
        # HTML permits an omitted head wrapper and an omitted </head> before
        # body content. Finish metadata without unhiding script/template data.
        if tag == "title" and "head" not in self.nesting and "body" not in self.nesting and not self.hidden and not self.main_text:
            self.handle_starttag("head", [])
        head_content = {"html", "head", "base", "link", "meta", "title", "style", "script", "noscript", "template"}
        if self.hidden == ["head"] and tag not in head_content:
            if self.in_title:
                self.handle_endtag("title")
            self.handle_endtag("head")
        if self.nesting and ((tag in _AUTOCLOSE and self.nesting[-1] == tag)
                             or (tag in _HEADING_TAGS and self.nesting[-1] in _HEADING_TAGS)):
            self.handle_endtag(self.nesting[-1])
        self.nodes += 1
        if self.nodes > MAX_XML_NODES:
            _too_complex()
        if tag not in _VOID:
            self.nesting.append(tag)
            if len(self.nesting) > MAX_XML_DEPTH:
                _too_complex()
        attributes = dict(attrs)
        if tag == "title" and "head" in self.nesting:
            self.in_title = True
        if tag == "meta":
            name = (attributes.get("name") or attributes.get("property") or "").casefold()
            author = attributes.get("content") or ""
            if name in {"author", "dc.creator", "dcterms.creator", "article:author"} and author.strip():
                value = " ".join(author.split())[:MAX_METADATA_CHARS]
                if value not in self.authors and len(self.authors) < 32:
                    self.authors.append(value)
        if self.suppressed:
            if tag not in _VOID:
                self.suppressed.append(tag)
            return
        style = (attributes.get("style") or "").replace(" ", "").casefold()
        if "hidden" in attributes or (attributes.get("aria-hidden") or "").casefold() == "true" or "display:none" in style or "visibility:hidden" in style:
            if tag not in _VOID:
                self.suppressed.append(tag)
            return
        was_hidden = bool(self.hidden)
        if tag in _HEADING_TAGS and not was_hidden:
            self._finish_heading()
        super().handle_starttag(tag, attrs)
        if self.hidden:
            return
        if tag == "pre" and self.pre_depth == 1:
            self.pre_start = self.length
        if tag in _HEADING_TAGS:
            position = ("heading", self.nodes)
            self.positions[position] = self.length
            kind = self.elements[-1][1] if self.elements else ""
            self.capture = (tag, position, [], kind, attributes.get("id"))
        if self.markdown:
            self._markdown_start(tag, attributes)
        if tag == "img":
            src = attributes.get("src") or ""
            alt = attributes.get("alt") or ""
            if src[:5].lower() == "data:" and self.artwork.remaining_references:
                image = self.artwork.load(str(self.nodes), lambda: embedded_image_bytes(src))
                if image is not None:
                    key = ("embedded", self.nodes)
                    self.positions[key] = self.length
                    self.embedded.append((key, image, alt))
            # Retain canonical text and offsets in existing libraries.
            if alt:
                self.handle_data(alt)

    def _markdown_start(self, tag, attributes):
        if tag in {"ol", "ul"}:
            self.markdown_lists.append(int(attributes.get("start") or "1") if tag == "ol" else None)
        elif tag == "li" and self.markdown_lists:
            index = len(self.list_markers)
            number = self.markdown_lists[-1]
            prefix = "  " * (len(self.markdown_lists) - 1)
            self.list_markers.append(prefix + (f"{number}. " if number is not None else "• "))
            self.list_frames.append(index)
            self.positions[("md-item-start", index)] = self.length
            if number is not None:
                self.markdown_lists[-1] += 1
        elif tag == "pre" or (tag == "code" and not self.pre_depth):
            index = len(self.code_spans)
            self.code_spans.append(None if tag == "pre" else [])
            self.positions[("md-code-start", index)] = self.length
            if tag == "code":
                self.inline_code = index

    def _markdown_end(self, tag):
        if tag in {"ol", "ul"} and self.markdown_lists:
            self.markdown_lists.pop()
        elif tag == "li" and self.list_frames:
            self.positions[("md-item-end", self.list_frames.pop())] = self.length
        elif tag == "code" and self.inline_code is not None:
            self.positions[("md-code-end", self.inline_code)] = self.length
            self.inline_code = None
        elif tag == "pre" and self.pre_depth == 1 and self.code_spans:
            self.positions[("md-code-end", len(self.code_spans) - 1)] = self.length

    def handle_endtag(self, tag):
        check_cancel(self.cancel)
        if self.suppressed:
            if tag in self.suppressed:
                index = len(self.suppressed) - 1 - self.suppressed[::-1].index(tag)
                del self.suppressed[index:]
        else:
            if self.markdown and not self.hidden:
                self._markdown_end(tag)
            if self.capture is not None and self.capture[0] == tag:
                self._finish_heading()
            if tag == "pre" and self.pre_depth == 1 and self.pre_start is not None:
                self.pre_spans.append((self.pre_start, self.length))
                self.pre_start = None
            super().handle_endtag(tag)
        if tag == "title":
            self.in_title = False
        if tag in self.nesting:
            index = len(self.nesting) - 1 - self.nesting[::-1].index(tag)
            del self.nesting[index:]

    def handle_data(self, data):
        check_cancel(self.cancel)
        if self.in_title:
            self.title_parts.append(data)
        if self.suppressed:
            return
        if self.capture is not None and not self.hidden:
            self.capture[2].append(data)
        if self.inline_code is not None and not self.hidden:
            self.code_spans[self.inline_code].append(data)
        super().handle_data(data)

    def finish(self):
        self._finish_heading()
        if self.pre_start is not None:
            self.pre_spans.append((self.pre_start, self.length))
        positions = self.positions | self.anchors | self.note_positions
        return _clean_protected("".join(self.parts), positions, self.pre_spans)


def _decorate_markdown(chapter, positions, parser):
    """Style the view without changing the saved text's Unicode offsets."""
    text = chapter.text
    # Retain exact canonical text. Insert prefixes in the display buffer only;
    # if an otherwise empty parent contains only a sublist, prefer the child.
    markers = {}
    remaining = 128 * 1024
    for i, marker in enumerate(parser.list_markers[:8192]):
        start = positions[("md-item-start", i)]
        end = positions.get(("md-item-end", i), start)
        while start < end and text[start].isspace():
            start += 1
        if start < end:
            if len(marker) > remaining:
                break
            markers[start] = marker
            remaining -= len(marker)
    inserts = list(markers.items())
    # Bound presentation insertions independently of the size of the source.
    for i, pieces in enumerate(parser.code_spans[:8192]):
        start = positions[("md-code-start", i)]
        end = positions.get(("md-code-end", i), start)
        if start >= end:
            continue
        chapter.code_ranges.append((start, end))
        if not pieces or remaining <= 0 or len(inserts) >= 8192:
            continue
        raw = "".join(pieces)
        if text[start:end] != re.sub(r"\s+", " ", raw):
            continue
        removed = 0
        for match in re.finditer(r"\s+", raw):
            count = match.end() - match.start() - 1
            if count > 0 and match.group() == " " * (count + 1):
                extra = min(count, remaining)
                if extra == 0 or len(inserts) >= 8192:
                    break
                inserts.append((start + match.start() + 1 - removed, " " * extra))
                remaining -= extra
            removed += count
    chapter.display_inserts = sorted(inserts)
    chapter.literary_blocks = _styled_ranges(text, positions, parser.literary_kinds, "literary")


def _local_link_fragment(href: str, self_name: str | None = None) -> str | None:
    try:
        parts = urlsplit(href)
        if parts.scheme or parts.netloc or parts.query:
            return None
        name = unquote(parts.path, errors="strict")
        if name and (self_name is None or name not in {self_name, "./" + self_name}):
            return None
        if not name and not href.startswith("#"):
            return None
        return unquote(parts.fragment, errors="strict")
    except (UnicodeError, ValueError):
        return None


def _book_from_html(text: str, path: Path, format_name: str, *, cancel=None, contents_target=None,
                    source_name: str | None = None) -> Book:
    check_cancel(cancel)
    _check_declarations(text, path.name, cancel=cancel)
    parser = _MarkupHTML(cancel=cancel, markdown=format_name == "Markdown")
    try:
        parser.feed(text)
        parser.close()
        check_cancel(cancel)
        rendered, positions = parser.finish()
        check_cancel(cancel)
    except BookError:
        raise
    except (ValueError, RecursionError, AssertionError) as error:
        raise BookError(_("{label}: could not read the text.").format(label=path.name)) from error
    if not rendered.strip() and not parser.embedded:
        raise BookError(_("The file contains no readable text."))
    title = " ".join("".join(parser.title_parts).split())[:MAX_METADATA_CHARS]
    title = title or (parser.headings[0].title if parser.headings else path.stem)
    chapter_title = parser.headings[0].title if parser.headings else title
    kind = parser.root_kind or ("notes" if parser.note_text and not parser.main_text else "chapter")
    anchors = {key: offset for key, offset in positions.items() if isinstance(key, str)}
    images = [InlineImage(positions[key], image, alt) for key, image, alt in parser.embedded]
    chapter = Chapter(chapter_title, rendered, kind=kind, anchors=anchors, images=images,
                      headings=heading_ranges(rendered, positions, parser.heading_levels))
    if format_name == "Markdown":
        _decorate_markdown(chapter, positions, parser)

    def normalize_target(target):
        if format_name == "Markdown" and target not in anchors:
            return unicodedata.normalize("NFKC", target).casefold().replace(" ", "-")
        return target

    # A missing old terminal suffix is evidence of a published link family
    # using the former ordinal convention. Merely seeing an overlapping suffix
    # is not enough: #topic-2 could mean either the second or the third heading.
    self_name = source_name or path.name
    legacy_families = set()
    if format_name == "Markdown" and parser.heading_aliases:
        targets = {normalize_target(target) for href, _explicit in parser.note_links
                   if (target := _local_link_fragment(href, self_name))}
        legacy_families = {base for target in targets - anchors.keys()
                           if target in parser.heading_aliases
                           for base, _slug in (parser.heading_aliases[target],)
                           if base not in targets}

    resolved_notes = {}
    backlinks = None
    for index, (href, explicit) in enumerate(parser.note_links):
        start = positions[("start", index)]
        end = positions.get(("end", index), start)
        if start >= end:
            continue
        if href == contents_target and parser.headings:
            chapter.links.append(BookLink(start, end, show_contents=True))
        elif web_link(href):
            chapter.links.append(BookLink(start, end, url=href))
        else:
            target = _local_link_fragment(href, self_name)
            if target is None:
                continue
            if not target:
                chapter.links.append(BookLink(start, end, 0, 0))
                continue
            target = normalize_target(target)
            if alias := parser.heading_aliases.get(target):
                base, slug = alias
                if target not in anchors or (
                        base in legacy_families and parser.generated_heading_families.get(target) == base):
                    target = slug
            if target in anchors:
                anchor = anchors[target]
                if explicit:
                    if target not in resolved_notes:
                        if backlinks is None:
                            backlinks = parser.popup_backlinks(rendered, positions)
                        resolved_notes[target] = _footnote_text(
                            rendered, anchor, positions.get(("target", target), anchor), backlinks,
                        )
                    if note := resolved_notes[target]:
                        chapter.footnotes.append(Footnote(start, end, note))
                        continue
                chapter.links.append(BookLink(start, end, 0, anchor))
    outline = [NavigationEntry(heading.title, 0, positions[heading.position], heading.level, heading.kind)
               for heading in parser.headings]
    if not outline:
        outline = [NavigationEntry(chapter_title, 0, kind=kind)]
    return Book(title, ", ".join(parser.authors), [chapter], format_name, outline=outline)


def load_html(path: Path | str, *, cancel=None, source_name: str | None = None) -> Book:
    """Load HTML/HTM/XHTML as text; no web engine or external resource access."""
    path = Path(path)
    text = _decode(_read(path, cancel=cancel), path.name, html=True)
    return _book_from_html(text, path, "HTML", cancel=cancel, source_name=source_name)


def _markdown_footnote_reference(tokens, index, _options, env):
    meta = tokens[index].meta
    note_id = f"-{env['docId']}-{meta['id'] + 1}"
    number = meta.get("subId", 0)
    ref_id = f"{note_id}:{number}" if number > 0 else note_id
    marker = escape(f"[^{meta['label']}]")
    return f'<a role="doc-noteref" href="#fn{note_id}" id="fnref{ref_id}">{marker}</a>'


def load_markdown(path: Path | str, *, cancel=None, source_name: str | None = None) -> Book:
    """Read CommonMark and pipe tables, with raw HTML disabled."""
    path = Path(path)
    text = _decode(_read(path, cancel=cancel), path.name, html=False)
    check_cancel(cancel)
    escaped_size = len(text) + 4 * text.count("&") + 3 * (text.count("<") + text.count(">")) + 5 * text.count('"')
    if escaped_size > MAX_TEXT_CHARS:
        raise BookError(_("The book text exceeds the size limit"))
    if text.count("\n") > MAX_XML_NODES:
        _too_complex()
    try:
        from markdown_it import MarkdownIt
        from markdown_it.token import Token
    except ImportError as error:
        raise BookError(_("To read Markdown, install the python3-markdown-it package.")) from error
    parser = MarkdownIt("commonmark", {"html": False, "maxNesting": MAX_XML_DEPTH}).enable("table")
    try:
        from mdit_py_plugins.footnote import footnote_plugin
    except ImportError:
        pass  # A manually run source tree may have only the CommonMark parser.
    else:
        parser.use(footnote_plugin).disable("footnote_inline")
        parser.renderer.rules["footnote_ref"] = _markdown_footnote_reference
    # Keep one text line per row while preserving inline rendering and cell separators.
    parser.renderer.rules["tr_open"] = lambda *_args: ""
    parser.renderer.rules["tr_close"] = lambda *_args: "<br>"
    # Each parser instance has its own token sink and budget. Enforce it at
    # append time, including inline/image subparsers, before an adversarial
    # single paragraph can materialize millions of tokens or delimiter records.
    remaining = [MAX_XML_NODES]

    class BudgetTokens(list):
        def append(self, token):
            check_cancel(cancel)
            if remaining[0] <= 0:
                _too_complex()
            remaining[0] -= 1
            super().append(token)

        def extend(self, tokens):
            for token in tokens:
                self.append(token)

    block_parse, inline_parse = parser.block.parse, parser.inline.parse

    def bounded_block(source, markdown, environment, out_tokens):
        check_cancel(cancel)
        bounded = BudgetTokens()
        result = block_parse(source, markdown, environment, bounded)
        out_tokens.extend(bounded)
        return out_tokens if result is not None else None

    def bounded_inline(source, markdown, environment, out_tokens):
        check_cancel(cancel)
        bounded = BudgetTokens()
        inline_parse(source, markdown, environment, bounded)
        out_tokens.extend(bounded)
        return out_tokens

    parser.block.parse, parser.inline.parse = bounded_block, bounded_inline
    try:
        env = {"docId": uuid.uuid4().hex}
        tokens = parser.parse(text, env)
        check_cancel(cancel)
        # Mark only real top-level paragraphs, not quoted, escaped or literal
        # copies of the directive. Keep canonical text and offsets identical.
        contents_target = "#malferma-toc-" + uuid.uuid4().hex
        for index, token in enumerate(tokens[:-1]):
            if token.type != "paragraph_open" or token.level != 0:
                continue
            check_cancel(cancel)
            body = tokens[index + 1]
            if (body.type == "inline" and body.content.casefold() == "[toc]" and body.children
                    and len(body.children) == 1 and body.children[0].type == "text"):
                opener = Token("link_open", "a", 1)
                opener.attrSet("href", contents_target)
                body.children = [opener, *body.children, Token("link_close", "a", -1)]
        rendered = parser.renderer.render(tokens, parser.options, env)
        check_cancel(cancel)
    except (RecursionError, ValueError) as error:
        if isinstance(error, BookError):
            raise
        raise BookError(_("{label}: could not read the text.").format(label=path.name)) from error
    if len(rendered) > MAX_TEXT_CHARS:
        raise BookError(_("The book text exceeds the size limit"))
    return _book_from_html(rendered, path, "Markdown", cancel=cancel, contents_target=contents_target,
                           source_name=source_name)
