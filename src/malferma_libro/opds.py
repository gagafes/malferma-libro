"""Read public OPDS 1.x/2.0 catalogs and download supported ebook files.

Only HTTP(S) URLs without embedded credentials are accepted, including after
redirects. HTTP remains available for local catalogs such as Calibre.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, replace
from threading import Lock
from time import monotonic
from http.client import IncompleteRead
from html.parser import HTMLParser
from pathlib import Path
import json
import os
import re
import tempfile
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request
# ElementTree is used for types/traversal; untrusted input uses xmlutil.parse_xml.
import xml.etree.ElementTree as ET  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from .i18n import _
from . import __version__
from .covers import CoverData, MAX_COVER_BYTES, validate_cover
from .network import fetch_response
from .tasks import check_cancel, report_progress
from .xmlutil import XMLLimitError, parse_xml


DEFAULT_TIMEOUT = 20
COVER_TIMEOUT = 8
CATALOG_TRANSFER_TIMEOUT = 30
COVER_TRANSFER_TIMEOUT = 15
BOOK_TRANSFER_TIMEOUT = 300
MAX_CATALOG_BYTES = 5 * 1024 * 1024
MAX_BOOK_BYTES = 64 * 1024 * 1024
MAX_CBZ_DOWNLOAD_BYTES = 512 * 1024 * 1024
MAX_XML_DEPTH = 128
MAX_XML_NODES = 200_000
MAX_JSON_DEPTH = 128
MAX_JSON_TOKENS = 200_000
MAX_URL_CHARS = 8192
MAX_CATALOG_ENTRIES = 2048
MAX_ENTRY_LINKS = 128
MAX_CATALOG_REFERENCES = 8192
MAX_CATALOG_URL_CHARS = 2 * 1024 * 1024
MAX_FILENAME_BYTES = 255
_COLLISION_SUFFIX = " (9999)"
USER_AGENT = f"MalfermaLibro/{__version__} (+https://github.com/gagafes/malferma-libro)"
_XML_BASE = "{http://www.w3.org/XML/1998/namespace}base"
# The advertised Project Gutenberg descriptor currently returns HTTP 404.
# The built-in root itself accepts a keyword query and returns Atom.
_GUTENBERG_ROOT = "https://www.gutenberg.org/ebooks/search.opds/"
_ATOM_TYPES = {"application/atom+xml", "application/xml", "text/xml"}
_OPDS_JSON = "application/opds+json"
_CATALOG_ACCEPT = "application/atom+xml, application/opds+json;q=0.95, application/xml;q=0.9"
_JSON_CATALOG_TYPES = _ATOM_TYPES | {_OPDS_JSON, "application/json", ""}
_JSON_STRUCTURE = re.compile(rb'["\\{}\[\],:]')
_JSON_SEARCH_EXPR = re.compile(r"\{([?&]?)([A-Za-z0-9_,]+)\}")
_JSON_TEXT_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")
_CATALOG_RELS = {
    "subsection", "alternate", "http://opds-spec.org/subsection",
    "http://opds-spec.org/sort/popular", "http://opds-spec.org/sort/new",
}
_ACQUISITION_RELS = {
    "http://opds-spec.org/acquisition",
    "http://opds-spec.org/acquisition/open-access",
    "https://opds-spec.org/acquisition",
    "https://opds-spec.org/acquisition/open-access",
}
_COVER_RELS = {
    "http://opds-spec.org/image", "https://opds-spec.org/image",
    "http://opds-spec.org/cover", "https://opds-spec.org/cover",
    "cover", "x-stanza-cover-image",
}
_THUMBNAIL_RELS = {
    "http://opds-spec.org/image/thumbnail", "https://opds-spec.org/image/thumbnail",
    "http://opds-spec.org/thumbnail", "https://opds-spec.org/thumbnail",
    "thumbnail", "x-stanza-cover-image-thumbnail",
}
_COVER_MIMES = {
    "image/png": "image/png", "image/x-png": "image/png",
    "image/jpeg": "image/jpeg", "image/jpg": "image/jpeg", "image/pjpeg": "image/jpeg",
}
_OPAQUE_MIMES = {"", "application/octet-stream", "binary/octet-stream"}
_MIME_EXTENSIONS = {
    "application/epub+zip": ".epub",
    "application/x-mobipocket-ebook": ".mobi",
    "application/vnd.amazon.mobi8-ebook": ".mobi",
    "application/x-fictionbook+xml": ".fb2",
    "application/fb2+xml": ".fb2",
    "text/fb2+xml": ".fb2",
    "application/x-fictionbook+zip": ".fb2.zip",
    "application/fb2+zip": ".fb2.zip",
    "application/x-fb2+zip": ".fb2.zip",
    "text/plain": ".txt",
    "text/html": ".html",
    "application/xhtml+xml": ".xhtml",
    "text/markdown": ".md",
    "text/x-markdown": ".md",
    "application/vnd.comicbook+zip": ".cbz",
    "application/x-cbz": ".cbz",
    "application/pdf": ".pdf",
    "image/vnd.djvu": ".djvu",
    "image/x-djvu": ".djvu",
    "application/vnd.djvu": ".djvu",
    "application/x-djvu": ".djvu",
}


class OPDSError(ValueError):
    """A catalog or download could not be read safely."""


@dataclass(frozen=True)
class Acquisition:
    url: str
    mime_type: str
    label: str


@dataclass(frozen=True)
class CatalogEntry:
    title: str
    author: str
    summary: str
    catalog_url: str | None
    downloads: list[Acquisition]
    cover_url: str | None = None


@dataclass(frozen=True)
class CatalogPage:
    title: str
    entries: list[CatalogEntry]
    next_url: str | None
    search_url: str | None
    search_description: str | None = None


def _validate_url(url: str) -> str:
    if not isinstance(url, str) or not url:
        raise OPDSError(_("No catalog address was provided."))
    if len(url) > MAX_URL_CHARS:
        raise OPDSError(_("Invalid server address."))
    url = url.strip()
    if any(ord(char) < 32 or ord(char) == 127 for char in url):
        raise OPDSError(_("The address contains invalid characters."))
    try:
        parts = urlsplit(url)
        if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
            raise OPDSError(_("Only HTTP and HTTPS addresses are allowed."))
        if parts.username is not None or parts.password is not None:
            raise OPDSError(_("Addresses containing a username or password are not supported."))
        if "\\" in parts.netloc or " " in parts.netloc:
            raise OPDSError(_("Invalid server address."))
        port = parts.port  # Validate malformed or out-of-range ports before urllib.
        host = parts.hostname.encode("idna").decode("ascii")
        if any(character.isspace() for character in host):
            raise OPDSError(_("Invalid server address."))
        if ":" in host:
            host = "[" + host + "]"
        netloc = host + (f":{port}" if port is not None else "")
        # Feeds often contain human-readable Unicode IRIs. urllib needs an
        # ASCII host and request target; retain existing escapes and direct
        # OPDS search placeholders while encoding book names and queries.
        parts = parts._replace(
            netloc=netloc,
            path=quote(parts.path, safe="/%:@!$&'()*+,;=-._~{}"),
            query=quote(parts.query, safe="/?%:@!$&'()*+,;=-._~{}"),
            fragment="",
        )
    except ValueError as exc:
        if isinstance(exc, OPDSError):
            raise
        raise OPDSError(_("Invalid server address.")) from exc
    result = urlunsplit(parts)
    if len(result) > MAX_URL_CHARS:
        raise OPDSError(_("Invalid server address."))
    return result


def _resolve_url(href: str, base: str) -> str | None:
    if len(href) > MAX_URL_CHARS or len(base) > MAX_URL_CHARS:
        return None
    if not href.strip():
        return None
    try:
        return _validate_url(urljoin(base, href.strip()))
    except (OPDSError, ValueError):
        return None


class _CatalogURLs:
    """Budget resolution work and retained URLs, including duplicate links."""

    def __init__(self, cancel):
        self.cancel = cancel
        self.references = self.characters = 0

    def resolve(self, href, base):
        check_cancel(self.cancel)
        self.references += 1
        if self.references > MAX_CATALOG_REFERENCES:
            raise OPDSError(_("The catalog is too large."))
        url = _resolve_url(href, base)
        self.characters += len(url) if url else 0
        if self.characters > MAX_CATALOG_URL_CHARS:
            raise OPDSError(_("The catalog is too large."))
        return url

    def base(self, element, parent):
        value = element.get(_XML_BASE)
        return (self.resolve(value, parent) or parent) if value else parent

    def links(self, element):
        links = _children(element, "link")
        if len(links) > MAX_ENTRY_LINKS:
            raise OPDSError(_("The catalog is too large."))
        return links


class _SafeRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            redirect = super().redirect_request(
                req, fp, code, msg, headers, _validate_url(newurl)
            )
        except Exception:
            # Rejected redirects also own an open server response. Do not
            # leak its socket, or drain an attacker-controlled response body.
            fp.close()
            raise
        if redirect is not None:
            # urllib otherwise reads the entire redirect body without a limit
            # before closing it. Its HTTPResponse.read() returns b"" once closed.
            fp.close()
        return redirect


def _open_url(url: str, accept: str, *, timeout=None, limit=MAX_CATALOG_BYTES,
              cancel=None, total_timeout=CATALOG_TRANSFER_TIMEOUT, policy="opds"):
    request = Request(
        _validate_url(url), headers={"User-Agent": USER_AGENT, "Accept": accept}
    )
    return fetch_response(request, policy=policy, limit=limit, cancel=cancel,
                          socket_timeout=DEFAULT_TIMEOUT if timeout is None else timeout,
                          total_timeout=total_timeout)


def _check_length(response, limit: int) -> int | None:
    value = response.headers.get("Content-Length")
    if value:
        try:
            length = int(value)
        except ValueError:
            return None
        if length > limit:
            raise OPDSError(_("The response exceeds the size limit."))
        return length if length >= 0 else None
    return None


def _read_bounded(response, limit: int, *, cancel=None) -> bytes:
    expected = _check_length(response, limit)
    chunks = []
    total = 0
    report_progress(cancel, 0, expected)
    while True:
        check_cancel(cancel)
        chunk = response.read(min(64 * 1024, limit - total + 1))
        check_cancel(cancel)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise OPDSError(_("The response exceeds the size limit."))
        chunks.append(chunk)
        report_progress(cancel, total, expected)
    if expected is not None and total != expected:
        raise OPDSError(_("The server sent an incomplete file."))
    return b"".join(chunks)


def _network_error(exc: Exception) -> OPDSError:
    if isinstance(exc, HTTPError):
        # urllib exposes an error response as a readable exception. It is not
        # entered by the caller's response context manager when open() fails.
        exc.close()
        return OPDSError(_("The server returned HTTP error {code}.").format(code=exc.code))
    return OPDSError(_("Could not retrieve data: {exc}").format(exc=exc))


def fetch_catalog(url: str, *, cancel=None) -> CatalogPage:
    """Fetch an Atom or OPDS JSON feed with bounded transfer and parsing."""
    try:
        check_cancel(cancel)
        with _open_url(url, _CATALOG_ACCEPT, cancel=cancel) as response:
            check_cancel(cancel)
            final_url = _validate_url(response.geturl())
            data = _read_bounded(response, MAX_CATALOG_BYTES, cancel=cancel)
        check_cancel(cancel)
        page = parse_catalog(data, final_url, cancel=cancel)
        check_cancel(cancel)
        return page
    except IncompleteRead as exc:
        check_cancel(cancel)
        raise OPDSError(_("The server sent an incomplete file.")) from exc
    except (URLError, OSError, TimeoutError) as exc:
        check_cancel(cancel)
        raise _network_error(exc) from exc


def download_cover(url: str, *, token=None) -> CoverData | None:
    """Explicitly fetch one bounded PNG/JPEG; malformed images have no cover.

    Feed parsing never calls this function. The application decides whether a
    supplied catalog image should be requested. Raster validation is shared
    with embedded local covers; active image formats are not accepted.
    """
    check_cancel(token)
    url = _validate_url(url)
    try:
        with _open_url(url, "image/png, image/jpeg", timeout=COVER_TIMEOUT,
                       limit=MAX_COVER_BYTES, cancel=token,
                       total_timeout=COVER_TRANSFER_TIMEOUT, policy="opds-cover") as response:
            check_cancel(token)
            _validate_url(response.geturl())
            content_type = _mime(response.headers.get("Content-Type", ""))
            if content_type not in _COVER_MIMES and content_type not in _OPAQUE_MIMES:
                raise OPDSError(_("The server returned an unsupported file type."))
            data = _read_bounded(response, MAX_COVER_BYTES, cancel=token)
        check_cancel(token)
        cover = validate_cover(data, content_type)
        check_cancel(token)
        if cover is not None and content_type in _COVER_MIMES:
            if cover.mime_type != _COVER_MIMES[content_type]:
                raise OPDSError(_("The server returned an unsupported file type."))
        return cover
    except IncompleteRead as exc:
        check_cancel(token)
        raise OPDSError(_("The server sent an incomplete file.")) from exc
    except (URLError, OSError, TimeoutError) as exc:
        check_cancel(token)
        raise _network_error(exc) from exc


def _local_name(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _children(element: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in element if _local_name(child) == name]


def _content(element: ET.Element) -> str:
    return " ".join(" ".join(element.itertext()).split())


def _child_text(element: ET.Element, name: str) -> str:
    children = _children(element, name)
    return _content(children[0]) if children else ""


class _HTMLText(HTMLParser):
    _BREAKS = {"p", "div", "br", "li", "blockquote", "pre", "hr", "tr", "td", "th",
               "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        if tag in self._BREAKS:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.hidden:
            self.hidden -= 1
        if tag in self._BREAKS:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

    def append_xhtml(self, element: ET.Element):
        tag = _local_name(element)
        self.handle_starttag(tag, element.attrib.items())
        if element.text:
            self.handle_data(element.text)
        for child in element:
            self.append_xhtml(child)
            if child.tail:
                self.handle_data(child.tail)
        self.handle_endtag(tag)


def _summary(entry: ET.Element) -> str:
    candidates = _children(entry, "summary") or _children(entry, "content")
    if not candidates:
        return ""
    element = candidates[0]
    content_type = element.get("type", "text").lower()
    if content_type not in {"html", "xhtml", "text/html"}:
        return _content(element)
    parser = _HTMLText()
    if content_type == "xhtml":
        # XML has already decoded text entities. Passing that text through an
        # HTML parser again would interpret literal <...> as markup and expose
        # text from script/style elements after their tags had been discarded.
        parser.append_xhtml(element)
    else:
        parser.feed(_content(element))
    return " ".join("".join(parser.parts).split())


def _mime(value: str) -> str:
    return value.split(";", 1)[0].strip().lower()


def _book_extension(mime_type: str, url: str) -> str | None:
    mime_type = _mime(mime_type)
    if mime_type in _MIME_EXTENSIONS:
        return _MIME_EXTENSIONS[mime_type]
    if mime_type not in {"", "application/octet-stream", "binary/octet-stream", "application/zip"}:
        return None
    path = unquote(urlsplit(url).path).lower()
    extensions = ((".fb2.zip", ".cbz") if mime_type == "application/zip" else
                  (".fb2.zip", ".epub", ".mobi", ".fb2", ".txt", ".pdf", ".djvu", ".djv",
                   ".html", ".htm", ".xhtml", ".md", ".markdown", ".cbz"))
    extension = next((extension for extension in extensions if path.endswith(extension)), None)
    # Both suffixes denote the same format. Use one canonical suffix so a
    # redirect or a MIME alias does not produce a false format mismatch.
    return {".djv": ".djvu", ".htm": ".html", ".markdown": ".md"}.get(extension, extension)


def _book_format(extension: str) -> str:
    """Compare format families while retaining useful HTML/Markdown suffixes."""
    return {".htm": ".html", ".xhtml": ".html", ".markdown": ".md"}.get(extension, extension)


def parse_catalog(data: bytes, base_url: str, *, cancel=None) -> CatalogPage:
    """Parse OPDS Atom or JSON; unsafe links and unsupported flows are omitted.

    A direct search template must contain a required or optional searchTerms variable.
    OpenSearch description documents are not fetched automatically.
    """
    check_cancel(cancel)
    base_url = _validate_url(base_url)
    if len(data) > MAX_CATALOG_BYTES:
        raise OPDSError(_("The catalog is too large."))
    if data.removeprefix(b"\xef\xbb\xbf").lstrip().startswith(b"{"):
        return _parse_json_catalog(data, base_url, cancel)
    # Removing NULs also detects declarations in UTF-16 and UTF-32 XML.
    if re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", data.replace(b"\x00", b""), re.I):
        raise OPDSError(_("Catalogs with DTDs or XML entities are not supported."))
    try:
        try:
            root = parse_xml(data, max_nodes=MAX_XML_NODES, max_depth=MAX_XML_DEPTH)
        except ET.ParseError:
            # Some feeds use the HTML nonbreaking space in otherwise valid Atom.
            if b"&nbsp;" not in data:
                raise
            root = parse_xml(data.replace(b"&nbsp;", b"&#160;"),
                             max_nodes=MAX_XML_NODES, max_depth=MAX_XML_DEPTH)
    except XMLLimitError as exc:
        raise OPDSError(_("Catalog: {exc}.").format(exc=exc)) from exc
    except (ET.ParseError, LookupError, ValueError) as exc:
        raise OPDSError(_("The server returned a malformed XML catalog.")) from exc
    check_cancel(cancel)
    if _local_name(root) != "feed":
        raise OPDSError(_("An OPDS catalog in Atom format was expected."))
    urls = _CatalogURLs(cancel)
    feed_base = urls.base(root, base_url)
    next_url = None
    search_url = None
    search_description = None
    for link in urls.links(root):
        rels = set(link.get("rel", "").split())
        url = urls.resolve(link.get("href", ""), urls.base(link, feed_base))
        if "next" in rels and url:
            next_url = url
        if ("search" in rels and url and ("{searchTerms}" in url or "{searchTerms?}" in url)
                and _mime(link.get("type", "")) in _ATOM_TYPES | {""}):
            search_url = url
        if "search" in rels and url and _mime(link.get("type", "")) == "application/opensearchdescription+xml":
            search_description = url
    entries = []
    elements = _children(root, "entry")
    if len(elements) > MAX_CATALOG_ENTRIES:
        raise OPDSError(_("The catalog is too large."))
    for element in elements:
        check_cancel(cancel)
        entry_base = urls.base(element, feed_base)
        downloads = []
        catalog_url = None
        cover_url = None
        cover_rank = 2
        seen = set()
        for link in urls.links(element):
            url = urls.resolve(link.get("href", ""), urls.base(link, entry_base))
            if not url:
                continue
            rels = set(link.get("rel", "").split())
            mime_type = _mime(link.get("type", ""))
            if rels & (_COVER_RELS | _THUMBNAIL_RELS):
                rank = 0 if rels & _THUMBNAIL_RELS else 1
                if rank < cover_rank and mime_type in _COVER_MIMES.keys() | _OPAQUE_MIMES:
                    cover_url, cover_rank = url, rank
            if rels & _ACQUISITION_RELS:
                extension = _book_extension(mime_type, url)
                if extension and url not in seen:
                    label = link.get("title", "").strip() or extension.lstrip(".").upper()
                    downloads.append(Acquisition(url, mime_type, label))
                    seen.add(url)
            elif mime_type in _ATOM_TYPES and (not rels or rels & _CATALOG_RELS):
                catalog_url = catalog_url or url
        authors = [_child_text(author, "name") for author in _children(element, "author")]
        entries.append(CatalogEntry(
            title=_child_text(element, "title") or _("Untitled"),
            author=", ".join(author for author in authors if author),
            summary=_summary(element),
            catalog_url=catalog_url,
            downloads=downloads,
            cover_url=cover_url,
        ))
    return CatalogPage(_child_text(root, "title") or _("Catalog"), entries, next_url, search_url, search_description)


def _parse_bounded_json(data, cancel):
    # Bound depth and container work before allocating the decoded tree.
    # A match immediately following an unescaped backslash is literal text.
    in_string, escaped, depth, tokens = False, -1, 0, 0
    for index, match in enumerate(_JSON_STRUCTURE.finditer(data)):
        if index % 512 == 0:
            check_cancel(cancel)
        position = match.start()
        character = data[position]
        if position == escaped:
            continue
        if character == 34:  # '"'
            in_string = not in_string
        elif in_string:
            if character == 92:  # '\\'
                escaped = position + 1
        else:
            tokens += 1
            if character in (123, 91):  # '{', '['
                depth += 1
            elif character in (125, 93):  # '}', ']'
                depth -= 1
            if tokens > MAX_JSON_TOKENS or depth > MAX_JSON_DEPTH:
                raise OPDSError(_("The catalog is too large."))

    def invalid_constant(_value):
        raise ValueError("Nonstandard JSON constant")

    check_cancel(cancel)
    try:
        feed = json.loads(data.decode("utf-8-sig"), parse_constant=invalid_constant)
    except (ValueError, RecursionError) as error:
        raise OPDSError(_("Invalid catalog.")) from error
    if not isinstance(feed, dict) or not any(
            isinstance(feed.get(role), list) for role in ("navigation", "publications", "groups")):
        raise OPDSError(_("Invalid catalog."))
    return feed


def _json_text(value, limit=1024):
    if isinstance(value, dict):
        # Readium supports language maps. Select a deterministic readable
        # fallback when the map does not provide an untagged/English value.
        preferred = (value.get("und"), value.get("en"))
        # Avoid materializing a tuple of all translations supplied by a feed.
        value = next((item for item in preferred if isinstance(item, str) and item), None) or next(
            (item for item in value.values() if isinstance(item, str) and item), "")
    if not isinstance(value, str):
        return ""
    return " ".join(_JSON_TEXT_CONTROLS.sub("", value[:limit]).split())


def _json_link_type(link):
    value = link.get("type")
    return _mime(value) if isinstance(value, str) else ""


def _json_objects(value, limit):
    if not isinstance(value, list):
        return ()
    if len(value) > limit:
        raise OPDSError(_("The catalog is too large."))
    return (entry for entry in value if isinstance(entry, dict))


def _json_rels(link):
    value = link.get("rel")
    if isinstance(value, str):
        return set(value.split())
    return {entry for entry in value if isinstance(entry, str)} if isinstance(value, list) else set()


def _json_search_template(href):
    # Normalize basic RFC 6570 keyword templates to the internal token
    # already used by the session cache and OPDS 1.x. Advanced variables are
    # omitted only in query expansions; required path expressions stay invalid.
    if len(href) > MAX_URL_CHARS:
        return None

    def keyword(match):
        operator, variables = match.groups()
        if operator:
            return operator + "query={searchTerms}" if "query" in variables.split(",") else ""
        return "{searchTerms}" if variables == "query" else match.group()

    template = _JSON_SEARCH_EXPR.sub(keyword, href)
    remainder = template.replace("{searchTerms}", "")
    if remainder == template or "{" in remainder or "}" in remainder:
        return None
    try:
        if "{searchTerms}" in urlsplit(template).netloc:
            return None
    except ValueError:
        return None
    return template


def _json_publication(publication, base, urls):
    metadata = publication.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    people = metadata.get("author")
    people = people if isinstance(people, list) else [people]
    if len(people) > MAX_ENTRY_LINKS:
        raise OPDSError(_("The catalog is too large."))
    authors = [_json_text(person.get("name") if isinstance(person, dict) and "name" in person
                          else person) for person in people]
    summary = _HTMLText()
    summary.feed(_json_text(metadata.get("description"), limit=16_384))
    downloads, seen = [], set()
    for link in _json_objects(publication.get("links"), MAX_ENTRY_LINKS):
        href = link.get("href")
        if not isinstance(href, str):
            continue
        url = urls.resolve(href, base)
        rels = _json_rels(link)
        if not url or url in seen or link.get("templated") or not rels & (_ACQUISITION_RELS | {"download", "acquisition"}):
            continue
        properties = link.get("properties")
        if isinstance(properties, dict) and ("price" in properties or "indirectAcquisition" in properties):
            continue
        if rels & {"buy", "borrow", "preview", "subscribe"} or any(
                rel.startswith(("http://opds-spec.org/acquisition/", "https://opds-spec.org/acquisition/"))
                and rel not in _ACQUISITION_RELS for rel in rels):
            continue
        mime = _json_link_type(link)
        if extension := _book_extension(mime, url):
            downloads.append(Acquisition(url, mime, _json_text(link.get("title")) or extension[1:].upper()))
            seen.add(url)

    cover_url = None
    cover_width = float("inf")
    for image in _json_objects(publication.get("images"), MAX_ENTRY_LINKS):
        href = image.get("href")
        if not isinstance(href, str):
            continue
        url = urls.resolve(href, base)
        if not url or _json_link_type(image) not in _COVER_MIMES.keys() | _OPAQUE_MIMES:
            continue
        width = image.get("width")
        width = width if type(width) is int and width > 0 else float("inf")
        if cover_url is None or width < cover_width:
            cover_url, cover_width = url, width
    return CatalogEntry(_json_text(metadata.get("title")) or _("Untitled"),
                        ", ".join(filter(None, authors)), " ".join("".join(summary.parts).split()),
                        None, downloads, cover_url)


def _parse_json_catalog(data, base, cancel):
    feed = _parse_bounded_json(data, cancel)
    urls = _CatalogURLs(cancel)
    next_url = search_url = None
    for link in _json_objects(feed.get("links"), MAX_ENTRY_LINKS):
        href = link.get("href")
        if not isinstance(href, str) or _json_link_type(link) not in _JSON_CATALOG_TYPES:
            continue
        rels = _json_rels(link)
        if "next" in rels and not next_url and not link.get("templated"):
            next_url = urls.resolve(href, base)
        if "search" in rels and not search_url and (template := _json_search_template(href)):
            search_url = urls.resolve(template, base)

    entries = []
    remaining = MAX_CATALOG_ENTRIES

    def visit(collection):
        nonlocal remaining
        for role in ("navigation", "publications", "groups"):
            for item in _json_objects(collection.get(role), MAX_CATALOG_ENTRIES):
                check_cancel(cancel)
                remaining -= 1
                if remaining < 0:
                    raise OPDSError(_("The catalog is too large."))
                if role == "groups":
                    visit(item)
                elif role == "publications":
                    entries.append(_json_publication(item, base, urls))
                else:
                    href = item.get("href")
                    if not isinstance(href, str) or item.get("templated"):
                        continue
                    url = urls.resolve(href, base)
                    if url and _json_link_type(item) in _JSON_CATALOG_TYPES:
                        title = _json_text(item.get("title")) or _("Untitled")
                        entries.append(CatalogEntry(title, "", "", url, []))

    visit(feed)
    metadata = feed.get("metadata")
    title = _json_text(metadata.get("title")) if isinstance(metadata, dict) else ""
    return CatalogPage(title or _("Catalog"), entries, next_url, search_url)


def _same_origin_https(root_url, url):
    root, target = urlsplit(root_url), urlsplit(url)
    if (root.scheme == "https" and target.scheme == "http"
            and root.hostname == target.hostname and root.port in (None, 443)
            and target.port is None):
        return target._replace(scheme="https").geturl()
    return url


def _keyword_template(root_url, template, defaults=None):
    if not template or not re.search(r"\{searchTerms\??\}", template):
        return None
    values = {
        "count": "100", "startIndex": "0", "startPage": "0",
        "language": "*", "inputEncoding": "UTF-8", "outputEncoding": "UTF-8",
    }
    values.update(defaults or {})
    template = template.replace("{searchTerms?}", "{searchTerms}")
    for key, value in values.items():
        encoded = quote(value, safe="")
        template = template.replace("{" + key + "}", encoded).replace("{" + key + "?}", encoded)
    parts = urlsplit(template)
    # OPDS 1.2 explicitly allows keyword-only search with Atom metadata
    # fields omitted. Do not remove arbitrary required extensions or path parts.
    query = "&".join(pair for pair in parts.query.split("&") if not re.fullmatch(
        r"[^=]*=\{atom:(?:author|contributor|title)\??\}", pair))
    template = parts._replace(query=query).geturl()
    template = re.sub(r"\{[A-Za-z0-9_:.-]+\?\}", "", template)
    remaining = template.replace("{searchTerms}", "")
    if "{" in remaining or "}" in remaining:
        return None
    return _same_origin_https(root_url, template)


def _search_template(root_url, root, cancel):
    template = _keyword_template(root_url, root.search_url)
    if template:
        return template
    if root.search_description:
        limit = 128 * 1024
        try:
            with _open_url(_same_origin_https(root_url, root.search_description),
                           "application/opensearchdescription+xml",
                           cancel=cancel, limit=limit) as response:
                base = _validate_url(response.geturl())
                raw = _read_bounded(response, limit, cancel=cancel)
            check_cancel(cancel)
            description = parse_xml(raw, max_nodes=1024, max_depth=32)
        except (URLError, OSError, TimeoutError) as exc:
            check_cancel(cancel)
            raise _network_error(exc) from exc
        except OPDSError:
            raise
        except (ET.ParseError, LookupError, ValueError) as exc:
            raise OPDSError(_("The server returned a malformed XML catalog.")) from exc
        if _local_name(description) == "OpenSearchDescription":
            urls = _CatalogURLs(cancel)
            base = urls.base(description, base)
            for node in _children(description, "Url"):
                check_cancel(cancel)
                if _mime(node.get("type", "")) not in _ATOM_TYPES or node.get("method", "GET").upper() != "GET":
                    continue
                candidate = urls.resolve(node.get("template", ""), urls.base(node, base))
                defaults = {}
                for key, attr in (("startIndex", "indexOffset"), ("startPage", "pageOffset")):
                    value = node.get(attr, "")
                    if re.fullmatch(r"[0-9]{1,9}", value):
                        defaults[key] = value
                template = _keyword_template(root_url, candidate, defaults)
                if template:
                    return template
    if root.search_url or root.search_description:
        raise OPDSError(_("The catalogue requires additional search parameters."))
    raise OPDSError(_("This catalogue does not offer OPDS search."))


def _flat_book_feed(page):
    return bool(page.entries and not page.next_url and not page.search_url and not page.search_description
                and all(entry.downloads for entry in page.entries))


def _filter_book_feed(page, query, cancel):
    def normalized(text):
        return unicodedata.normalize("NFC", text).casefold()

    tokens = normalized(query).split()
    matches = []
    for entry in page.entries:
        check_cancel(cancel)
        text = normalized(f"{entry.title} {entry.author}")
        if tokens and all(token in text for token in tokens):
            matches.append(entry)
    return replace(page, entries=matches)


class CatalogSession:
    """Short-lived per-window cache. Never retain failed or cancelled searches."""

    def __init__(self):
        self._lock = Lock()
        self._templates = OrderedDict()
        self._pages = OrderedDict()
        self._flat_feeds = OrderedDict()

    def _get(self, cache, key):
        with self._lock:
            item = cache.get(key)
            if item is None:
                return None
            if monotonic() >= item[0]:
                del cache[key]
                return None
            cache.move_to_end(key)
            return item[1]

    def _put(self, cache, key, value, lifetime, capacity):
        with self._lock:
            cache[key] = (monotonic() + lifetime, value)
            cache.move_to_end(key)
            if len(cache) > capacity:
                cache.popitem(last=False)

    def forget(self, root_url):
        with self._lock:
            self._templates.pop(root_url, None)
            self._flat_feeds.pop(root_url, None)
            for key in list(self._pages):
                if key[0] == root_url:
                    del self._pages[key]

    def load(self, root_url, url, *, cancel=None):
        check_cancel(cancel)
        key = (root_url, url)
        is_root = root_url == url
        page = self._get(self._pages, key)
        if page is None and is_root:
            page = self._get(self._flat_feeds, root_url)
        if page is None:
            page = fetch_catalog(url, cancel=cancel)
            check_cancel(cancel)
            if is_root and (template := _keyword_template(root_url, page.search_url)):
                self._put(self._templates, root_url, template, 600, 64)
            # Retain small pages for revisits. A few complete book roots can
            # also be reused as bounded local indexes until their short TTL.
            if len(page.entries) <= 100 and sum(len(e.summary) for e in page.entries) <= 100_000:
                self._put(self._pages, key, page, 60, 16)
            elif is_root and _flat_book_feed(page):
                self._put(self._flat_feeds, root_url, page, 120, 3)
        return page

    def search(self, root_url, query, *, cancel=None):
        check_cancel(cancel)
        if root_url == _GUTENBERG_ROOT:
            url = root_url + "?query=" + quote(query, safe="")
            return self.load(root_url, url, cancel=cancel), url
        template = self._get(self._templates, root_url)
        if template is None:
            root = self.load(root_url, root_url, cancel=cancel)
            if _flat_book_feed(root):
                return _filter_book_feed(root, query, cancel), root_url
            template = self._get(self._templates, root_url)
            if template is None:
                template = _search_template(root_url, root, cancel)
                check_cancel(cancel)
                self._put(self._templates, root_url, template, 600, 64)
        url = template.replace("{searchTerms}", quote(query, safe=""))
        return self.load(root_url, url, cancel=cancel), url


def search_source(root_url, query, *, cancel=None):
    return CatalogSession().search(root_url, query, cancel=cancel)


def _safe_filename(url: str, label: str, extension: str) -> str:
    name = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    html_endpoint = (name.lower().endswith((".html", ".htm", ".xhtml"))
                     and _book_format(extension) != ".html")
    if not name or name.lower().endswith((".php", ".asp", ".aspx")) or html_endpoint:
        name = label or _("Book")
    # Never allow paths, invisible controls, or shell/Windows-special filenames.
    name = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]', "_", name).strip(" .")
    # An actual HTML or Markdown filename is a document, not a generic server
    # endpoint. Preserve its spelling, suffix alias and case instead of
    # replacing it with the acquisition label or appending a second suffix.
    aliases = {".html": (".html", ".htm", ".xhtml"), ".md": (".md", ".markdown")}
    alias = next((value for value in aliases.get(_book_format(extension), ())
                  if name.lower().endswith(value)), None)
    if alias:
        extension = name[-len(alias):]
        name = name[:-len(alias)]
    elif name.lower().endswith(extension):
        name = name[:-len(extension)]
    elif extension == ".djvu" and name.lower().endswith(".djv"):
        name = name[:-4]
    name = name[:120].strip(" .") or _("Book")
    # Linux limits a filename in bytes. Leave room for the extension and the
    # largest suffix used by _commit_download, and only cut whole characters.
    budget = MAX_FILENAME_BYTES - len(os.fsencode(extension + _COLLISION_SUFFIX))
    while len(os.fsencode(name)) > budget:
        name = name[:-1]
    name = name.strip(" .") or _("Book")
    return name + extension


def _commit_download(temporary: Path, directory: Path, filename: str) -> Path:
    original = Path(filename)
    suffix = ".fb2.zip" if filename.lower().endswith(".fb2.zip") else original.suffix
    stem = filename[:-len(suffix)] if suffix else filename
    for number in range(10000):
        name = filename if number == 0 else f"{stem} ({number}){suffix}"
        destination = directory / name
        try:
            # Link creation is atomic and does not overwrite an existing book.
            os.link(temporary, destination)
            return destination
        except FileExistsError:
            continue
    raise OPDSError(_("Could not find an available filename."))


def download_book(acquisition: Acquisition, destination_dir: Path, *, cancel=None) -> Path:
    """Download a supported ebook atomically, without replacing existing files."""
    check_cancel(cancel)
    url = _validate_url(acquisition.url)
    extension = _book_extension(acquisition.mime_type, url)
    if not extension:
        raise OPDSError(_("This book format is not supported."))
    limit = MAX_CBZ_DOWNLOAD_BYTES if extension == ".cbz" else MAX_BOOK_BYTES
    directory = Path(destination_dir)
    temporary = None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        check_cancel(cancel)
        with _open_url(url, acquisition.mime_type or "application/octet-stream",
                       limit=limit, cancel=cancel, total_timeout=BOOK_TRANSFER_TIMEOUT) as response:
            check_cancel(cancel)
            final_url = _validate_url(response.geturl())
            content_type = _mime(response.headers.get("Content-Type", ""))
            if content_type and content_type not in {"application/octet-stream", "binary/octet-stream"}:
                actual_extension = _book_extension(content_type, final_url)
                # Plain text is valid Markdown. Raw-file hosts commonly send
                # it for a Markdown acquisition or a known .md URL; keep the
                # requested interpretation without reclassifying ordinary TXT.
                if content_type == "text/plain" and _book_format(extension) == ".md":
                    actual_extension = extension
                if (content_type == "application/zip" and actual_extension is None
                        and extension in {".epub", ".fb2.zip", ".cbz"}):
                    actual_extension = extension
                if not actual_extension:
                    raise OPDSError(_("The server returned an unsupported file type."))
                if _book_format(actual_extension) != _book_format(extension):
                    raise OPDSError(_("The response format does not match the book format."))
            expected = _check_length(response, limit)
            with tempfile.NamedTemporaryFile(prefix=".download-", dir=directory, delete=False) as handle:
                temporary = Path(handle.name)
                total = 0
                report_progress(cancel, 0, expected)
                while True:
                    check_cancel(cancel)
                    chunk = response.read(min(64 * 1024, limit - total + 1))
                    check_cancel(cancel)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > limit:
                        raise OPDSError(_("The book exceeds the size limit."))
                    handle.write(chunk)
                    report_progress(cancel, total, expected)
                check_cancel(cancel)
                handle.flush()
                os.fsync(handle.fileno())
                check_cancel(cancel)
        if expected is not None and total != expected:
            raise OPDSError(_("The server sent an incomplete file."))
        if not total:
            raise OPDSError(_("The server returned an empty file."))
        filename = _safe_filename(final_url, acquisition.label, extension)
        check_cancel(cancel)
        return _commit_download(temporary, directory, filename)
    except IncompleteRead as exc:
        check_cancel(cancel)
        raise OPDSError(_("The server sent an incomplete file.")) from exc
    except (URLError, OSError, TimeoutError) as exc:
        check_cancel(cancel)
        raise _network_error(exc) from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
