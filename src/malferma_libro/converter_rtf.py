"""Bounded RTF 1.x import for the local HTML-to-EPUB writer.

Only visible text, inert formatting and embedded rasters are exported. No
field is evaluated and no path or external resource from RTF is opened.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import codecs
import locale
import re
from dataclasses import dataclass, replace
from html import escape
from io import StringIO

from .books import MAX_TEXT_CHARS, MAX_XML_DEPTH, MAX_XML_NODES, Book, Chapter, web_link
from .i18n import _
from .illustrations import (
    MAX_IMAGE_BYTES,
    MAX_IMAGES,
    MAX_TOTAL_IMAGE_BYTES,
    validate_illustration,
)
from .tasks import check_cancel

_TOKEN = re.compile(
    rb"([{}])|\\(?:([a-zA-Z]+)(-?\d+)? ?|'([\da-fA-F]{2})|(.))|([^{}\\\r\n]+)|[\r\n]+",
    re.DOTALL,
)
_SKIP = {
    "colortbl",
    "listtable",
    "listoverridetable",
    "revtbl",
    "rsidtbl",
    "generator",
    "filetbl",
    "header",
    "headerl",
    "headerr",
    "headerf",
    "footer",
    "footerl",
    "footerr",
    "footerf",
    "object",
    "objdata",
    "result",
    "annotation",
    "atnauthor",
    "atnid",
    "doccomm",
    "comment",
    "nonshppict",
    "shp",
    "shpinst",
    "shprslt",
    "datafield",
    "datastore",
    "xmlnstbl",
    "themedata",
    "colorschememapping",
    "latentstyles",
    "pn",
    "bkmkstart",
    "bkmkend",
    "xe",
    "tc",
    "fontemb",
    "fontfile",
    "htmltag",
    "private",
    "pictprop",
    "blipuid",
    "background",
}
_CHARSETS = {
    77: 10000,
    128: 932,
    129: 949,
    134: 936,
    136: 950,
    161: 1253,
    162: 1254,
    163: 1258,
    177: 1255,
    178: 1256,
    186: 1257,
    204: 1251,
    222: 874,
    238: 1250,
    255: 437,
}
_CHARACTERS = {
    "emdash": "—",
    "endash": "–",
    "bullet": "•",
    "lquote": "‘",
    "rquote": "’",
    "ldblquote": "“",
    "rdblquote": "”",
    "enspace": "\u2002",
    "emspace": "\u2003",
    "tab": "\t",
    "cell": "\t",
    "~": "\xa0",
    "_": "‑",
    "-": "\xad",
    "{": "{",
    "}": "}",
    "\\": "\\",
}
_STYLES = {
    "b": "strong",
    "i": "em",
    "ul": "u",
    "strike": "s",
    "super": "sup",
    "sub": "sub",
}


def _invalid():
    return ValueError(_("The RTF document is damaged or unsupported."))


def _encoding(number):
    if number == 10000:
        return "mac_roman"
    if number is None or not 1 <= number <= 65535:
        raise _invalid()
    try:
        return codecs.lookup(f"cp{number}").name
    except LookupError as error:
        raise _invalid() from error


@dataclass
class _State:
    mode: str = "body"
    uc: int = 1
    font: int = 0
    styles: tuple = ()
    heading: int = 0
    hidden: bool = False
    capture: StringIO | None = None
    field: list | None = None
    link: str = ""
    style_id: int | None = None
    skip_ansi: bool = False


class _Reader:
    def __init__(self, directory, cancel):
        self.directory = directory
        self.cancel = cancel
        self.state = _State()
        self.default_font = 0
        self.encoding = "cp1252"
        self.fonts = {}
        self.headings = {}
        self.meta = {}
        self.language = ""
        self.raw = bytearray()
        self.run = StringIO()
        self.paragraph = StringIO()
        self.level = 0
        self.body = StringIO()
        self.notes = StringIO()
        self.note_count = self.image_count = self.image_bytes = self.missing = 0
        self.picture = bytearray()
        self.nibble = b""
        self.output_size = self.nodes = 0

    def append(self, text):
        self.output_size += len(text)
        self.nodes += 1
        if self.output_size > MAX_TEXT_CHARS or self.nodes > MAX_XML_NODES:
            raise ValueError(_("The markup file is too complex."))
        if not self.paragraph.tell():
            self.level = self.state.heading
        self.paragraph.write(text)

    def decode(self):
        if self.raw:
            encoding = self.fonts.get(self.state.font, self.encoding)
            self.run.write(self.raw.decode(encoding, errors="replace"))
            self.raw.clear()

    def flush(self):
        self.decode()
        if not self.run.tell():
            return
        text = self.run.getvalue()
        self.run = StringIO()
        # RTF Unicode values are signed UTF-16 code units, including pairs.
        if re.search("[\ud800-\udfff]", text):
            text = text.encode("utf-16-le", "surrogatepass").decode(
                "utf-16-le", "replace"
            )
        s = self.state
        if s.capture is not None:
            s.capture.write(text)
        elif s.mode == "body" and not s.hidden:
            value = escape(text, quote=False)
            for tag in s.styles:
                value = f"<{tag}>{value}</{tag}>"
            if s.link and text.strip():
                value = f'<a href="{escape(s.link, quote=True)}">{value}</a>'
            self.append(value)

    def paragraph_end(self):
        value = self.paragraph.getvalue()
        if value.strip():
            tag = f"h{self.level}" if self.level else "p"
            self.body.write(f"<{tag}>{value}</{tag}>")
        self.paragraph = StringIO()

    def end_group(self, parent):
        self.flush()
        child, self.state = self.state, parent
        if child.mode == "pict" and parent.mode != "pict":
            image = None if self.nibble else validate_illustration(bytes(self.picture))
            self.picture.clear()
            if image is None or image.kind not in {"png", "jpeg"}:
                self.missing += 1
                return
            self.image_bytes += len(image.data)
            self.image_count += 1
            if (
                self.image_count > MAX_IMAGES
                or self.image_bytes > MAX_TOTAL_IMAGE_BYTES
            ):
                raise ValueError(_("The Office document exceeds the image limit."))
            name = f"picture-{self.image_count}.{image.kind}"
            (self.directory / name).write_bytes(image.data)
            self.append(f'<img src="{name}" alt="">')
        if child.capture is None or child.capture is parent.capture:
            return
        text = child.capture.getvalue().strip()
        if child.mode in {"title", "author"} and text:
            self.meta[child.mode] = text[:1024]
        elif child.mode == "stylesheet" and child.style_id is not None:
            match = re.match(
                r"(?:heading|заголовок|überschrift)\s*([1-6])\b", text, re.IGNORECASE
            )
            if child.heading or match:
                self.headings[child.style_id] = child.heading or int(match[1])
        elif child.mode == "fldinst" and parent.field is not None:
            match = re.fullmatch(
                r'HYPERLINK\s+(?:"([^"]+)"|(\S+))', text, re.IGNORECASE
            )
            if match and web_link(url := match[1] or match[2]):
                parent.field.append(url)
        elif child.mode == "footnote" and text:
            self.note_count += 1
            n = self.note_count
            self.append(f'<a epub:type="noteref" href="#note{n}">[{n}]</a>')
            self.notes.write(
                f'<aside epub:type="footnote" id="note{n}"><p>{escape(text)}</p></aside>'
            )

    def control(self, word, number, starred):
        s = self.state
        if s.mode == "skip":
            return
        if word == "u":
            if number is None or not -32768 <= number <= 65535:
                raise _invalid()
            self.decode()
            self.run.write(chr(number & 65535))
            return
        if word in _CHARACTERS:
            self.decode()
            self.run.write(_CHARACTERS[word])
            return
        self.flush()
        if word in _SKIP or (
            starred and word not in {"fldinst", "footnote", "shppict", "ud"}
        ):
            s.mode, s.capture = "skip", None
        elif word == "upr":
            # Paired ANSI/Unicode destinations. Only take the second group.
            s.skip_ansi = True
        elif word == "uc":
            if number is None or not 0 <= number <= 255:
                raise _invalid()
            s.uc = number
        elif word == "ansicpg":
            self.encoding = _encoding(number)
        elif word in {"mac", "pc", "pca"}:
            self.encoding = {"mac": "mac_roman", "pc": "cp437", "pca": "cp850"}[word]
        elif word == "deff" and number is not None:
            s.font = self.default_font = number
        elif word in {"fonttbl", "info", "stylesheet"}:
            s.mode = word
        elif word == "f" and number is not None:
            s.font = number
        elif s.mode == "fonttbl" and word in {"fcharset", "cpg"}:
            code = _CHARSETS.get(number) if word == "fcharset" else number
            if code:
                self.fonts[s.font] = _encoding(code)
        elif s.mode == "info" and word in {"title", "author"}:
            s.mode, s.capture = word, StringIO()
        elif word in {"deflang", "lang"} and not self.language and s.mode == "body":
            self.language = locale.windows_locale.get(number, "").replace("_", "-")
        elif word == "outlinelevel" and number is not None:
            s.heading = number + 1 if 0 <= number < 6 else 0
        elif word == "s" and number is not None:
            if s.mode == "stylesheet":
                s.style_id, s.capture = number, StringIO()
            else:
                s.heading = self.headings.get(number, 0)
        elif word == "pard":
            s.heading = 0
        elif word == "plain":
            s.styles, s.font, s.hidden = (), self.default_font, False
        elif word in {"v", "deleted"}:
            s.hidden = number != 0
        elif word in _STYLES or word in {"ulnone", "nosupersub"}:
            tag = _STYLES.get(word, "u")
            remove = {"sup", "sub"} if word in {"super", "sub", "nosupersub"} else {tag}
            s.styles = tuple(t for t in s.styles if t not in remove)
            if word in _STYLES and number != 0:
                s.styles += (tag,)
        elif s.mode == "body" and not s.hidden:
            if word in {"par", "page", "sect", "row"}:
                self.paragraph_end()
            elif word in {"line", "\r", "\n"}:
                self.append("<br>")
            elif word == "pict":
                s.mode = "pict"
                self.picture.clear()
                self.nibble = b""
            elif word == "field":
                s.field = []
            elif word == "fldrslt":
                s.link = s.field[0] if s.field else ""
            elif word in {"fldinst", "footnote"}:
                s.mode, s.capture = word, StringIO()
        elif s.capture is not None and word in {"line", "par"}:
            s.capture.write("\n")

    def parse(self, data):
        if not re.match(rb"\{\\rtf1(?!\d)", data):
            raise _invalid()
        stack = []
        fallback = position = count = 0
        starred = False
        while position < len(data):
            if count % 2048 == 0:
                check_cancel(self.cancel)
            count += 1
            match = _TOKEN.match(data, position)
            if match is None:
                raise _invalid()
            position = match.end()
            brace, name, digits, octet, symbol, raw = match.groups()
            if brace:
                fallback, starred = 0, False
                if brace == b"{":
                    if len(stack) >= MAX_XML_DEPTH:
                        raise _invalid()
                    self.flush()
                    stack.append(self.state)
                    if self.state.skip_ansi:
                        self.state.skip_ansi = False
                        self.state = _State(mode="skip")
                    else:
                        self.state = replace(self.state)
                else:
                    if not stack:
                        raise _invalid()
                    self.end_group(stack.pop())
                    if not stack:
                        if data[position:].strip(b" \t\r\n\x00"):
                            raise _invalid()
                        break
                continue
            if raw is not None:
                if fallback:
                    raw, fallback = raw[fallback:], max(0, fallback - len(raw))
                if self.state.mode == "pict":
                    compact = self.nibble + raw.translate(None, b" \t")
                    if len(compact) > 2 * (MAX_IMAGE_BYTES - len(self.picture)):
                        raise ValueError(
                            _("The Office document exceeds the image limit.")
                        )
                    # RTF line wrapping can split a hexadecimal byte.
                    end = len(compact) & ~1
                    self.nibble = compact[end:]
                    try:
                        self.picture.extend(
                            bytes.fromhex(compact[:end].decode("ascii"))
                        )
                    except ValueError as error:
                        raise _invalid() from error
                elif self.state.mode != "skip":
                    self.raw.extend(raw)
                continue
            if not (name or symbol or octet):
                continue
            if (digits and len(digits) > 11) or (name and len(name) > 32):
                raise _invalid()
            number = int(digits) if digits else None
            if name == b"bin":
                if number is None or number < 0 or position + number > len(data):
                    raise _invalid()
                if not fallback and self.state.mode == "pict":
                    if len(self.picture) + number > MAX_IMAGE_BYTES:
                        raise ValueError(
                            _("The Office document exceeds the image limit.")
                        )
                    self.picture.extend(data[position : position + number])
                position += number
                fallback = max(0, fallback - 1)
            elif fallback:
                fallback -= 1
            elif octet:
                if self.state.mode != "skip":
                    self.raw.append(int(octet, 16))
            elif symbol == b"*":
                starred = True
            elif symbol == b"'":
                raise _invalid()
            else:
                self.control((name or symbol).decode("latin1"), number, starred)
                starred = False
                if name == b"u":
                    fallback = self.state.uc
        if stack:
            raise _invalid()
        self.paragraph_end()
        if not self.body.tell():
            raise ValueError(_("The Office document has no readable content."))


def load_rtf(path, directory, cancel):
    reader = _Reader(directory, cancel)
    check_cancel(cancel)
    reader.parse(path.read_bytes().removeprefix(codecs.BOM_UTF8).strip(b" \t\r\n"))
    title = reader.meta.get("title") or path.stem
    book = Book(
        title,
        reader.meta.get("author", ""),
        [Chapter(title, "")],
        "RTF",
        language=reader.language,
    )
    if reader.missing:
        book.conversion_report["missing"] = reader.missing
        book.conversion_warnings.append(
            _("Illustrations not preserved: {count}").format(count=reader.missing)
        )
    html = directory / "document.html"
    html.write_text(
        "<html><body>"
        + reader.body.getvalue()
        + reader.notes.getvalue()
        + "</body></html>",
        encoding="utf-8",
    )
    return book, html
