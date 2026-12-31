"""Audit generated EPUB bodies during the existing XML validation pass."""

import hashlib
import re

from .i18n import _

_PUNCTUATION = str.maketrans('«»„“”‐‑–—', '"""""----')


def _content(text):
    # Normalize typographic variants without losing quotes, ranges or signs.
    text = re.sub(r"(?<!\S)—(?=\s+[^\d\s])", "", text)
    text = text.translate(_PUNCTUATION)
    text = re.sub(r"(?<=[^\W\d_])-[ \t]*\n[ \t]*(?=[^\W\d_])", "", text)
    text = re.sub(r"[\s\u00ad\u200b]+", "", text)
    return text


def flow_signature(chapters, cancel):
    """Compare the complete flow, including punctuation across chunk boundaries."""
    from .tasks import check_cancel

    signature = hashlib.sha256()
    carry = ""
    for chapter in chapters:
        for i in range(0, len(chapter.text), 65536):
            check_cancel(cancel)
            chunk = re.sub(r"[\s\u00ad\u200b]+", "", chapter.text[i:i + 65536])
            # Dehyphenation may span a page or a chunk. Wait for the next
            # character before deciding whether a trailing dash is a sign.
            chunk = re.sub(r"(?<=[^\W\d_])[-‐‑](?=[^\W\d_])", "", carry + chunk)
            keep = 2 if chunk.endswith(("-", "‐", "‑")) else 1
            signature.update(chunk[:-keep].encode("utf-8"))
            carry = chunk[-keep:]
    signature.update(carry.encode("utf-8"))
    return signature.digest()


def retained(source, output):
    """Allow inserted page labels and backlinks, but require order and multiplicity."""
    expected = _content(source)
    actual = _content(output)
    if expected == actual:
        return True
    if len(expected) >= len(actual):
        return False
    # Extra labels are allowed, but a number must match as a whole.
    # Character subsequences would accept -142 in place of -42.
    def tokens(text):
        for match in re.finditer(r"[+−-]?\d+(?:[.,]\d+)*|.", text):
            yield match[0]

    remaining = tokens(actual)
    return all(token in remaining for token in tokens(expected))


class TextCheck:
    def __init__(self, book, document=None):
        self.book = book
        self.document = document
        self.pending = set(range(1, len(book.chapters) + 1))
        self.failed = set()
        self.checked = 0
        self.notes = {}
        if document is None:
            for chapter in book.chapters:
                for note in chapter.footnotes:
                    if (
                        0 <= note.start < note.end <= len(chapter.text)
                        and note.text.strip()
                    ):
                        self.notes.setdefault(
                            (note.text, note.styles), len(self.notes) + 1
                        )
        self.bad_notes = len(self.notes)

    def inspect(self, member, root):
        if member == "EPUB/notes.xhtml":
            bodies = {n.get("id"): n for n in root.findall(".//{*}aside")}
            for (text, _styles), index in self.notes.items():
                note = bodies.get(f"note-{index}")
                if note is not None and retained(text, "".join(note.itertext())):
                    self.bad_notes -= 1
            return
        match = re.fullmatch(r"EPUB/chapter-(\d+)\.xhtml", member)
        if not match or (number := int(match[1])) not in self.pending:
            return
        self.pending.remove(number)
        if self.document is None:
            source = self.book.chapters[number - 1].text
        else:
            from .epub_markup import Node, _plain

            source = _plain(Node("div", children=self.document.sections[number - 1]))
        if not source.strip():
            return
        self.checked += 1
        body = root.find("{*}body")
        if body is None or not retained(source, "".join(body.itertext())):
            self.failed.add(number)

    def finish(self, opened):
        self.failed.update(self.pending)
        if self.checked or self.notes:
            opened.conversion_report["text_sections"] = self.checked
        if self.failed:
            from .converter_report import page_ranges

            sections = page_ranges(sorted(self.failed)[:30])
            opened.conversion_warnings.append(
                _("Possible text loss in EPUB sections: {sections}.").format(
                    sections=sections + ("…" if len(self.failed) > 30 else "")
                )
            )
        if self.bad_notes:
            opened.conversion_warnings.append(
                _("Footnotes with possible text loss: {count}.").format(
                    count=self.bad_notes
                )
            )
