"""Conservative, language-independent checks for damaged scan text layers.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import re
from dataclasses import replace
from itertools import islice
from statistics import median

from .converter_science import in_formula

# Signs of missing glyphs, broken font maps or UTF-8 decoded as single-byte
# text. Do not rely on a dictionary, script, word lengths or modern spelling.
_DEFECT = re.compile(
    r"(?P<cid>\(cid:\d{1,7}\)|\(gid:\d{1,7}\))"
    r"|[\ufffd\ufffe\uffff\ue000-\uf8ff\U000f0000-\U000ffffd\U00100000-\U0010fffd"
    r"\x00-\x08\x0e-\x1f\x7f-\x9f]"
    r"|[?]{4,}|[#]{5,}|[|]{5,}"
    r"|(?P<letter>[^\W\d_])(?P=letter){11,}"
    r"|(?:[ÐÑÃÂ][\x80-\xbf€‚ƒ„…†‡ˆ‰Š‹ŒŽ‘’“”•–—˜™š›œžŸ]){2,}"
    r"|(?:[РС][\u0400-\u045f\u0080-\u00bf€‚„…†‡‰‹‘’“”•–—™›]){4,}"
)


def retry_minimum(text):
    """Return the minimum useful OCR output size, or zero to keep this layer."""
    # Tesseract output is capped at one MiB per page. Never replace a
    # larger, potentially valid layer with an inevitably truncated copy.
    if len(text) > 1024 * 1024:
        return 0
    damaged = placeholders = suspect_letters = 0
    for match in _DEFECT.finditer(text):
        value = match[0]
        damaged += len(value)
        suspect_letters += sum(c.isalnum() for c in value)
        placeholders += 1 if match["cid"] else len(value)
    if damaged < 4 or placeholders < 3:
        return 0
    visible = sum(not c.isspace() for c in text)
    if damaged * 12 < visible:
        return 0
    # Preserve substantive surviving text. A partly readable scan must
    # not be replaced by a confident recognition of only its page number.
    intact = sum(c.isalnum() for c in text) - suspect_letters
    return max(6, (intact * 4 + 4) // 5, placeholders // 5)


_WORD = re.compile(r"\b[^\W\d_]{4,}\b")


def usable_retry(original, candidate, minimum):
    """Require coverage of surviving words after Tesseract's confidence gate."""
    if sum(c.isalnum() for c in candidate) < minimum or retry_minimum(candidate):
        return False

    # A wrong language model can confidently return unrelated text. Check
    # a bounded sample where the original still contains readable words.
    words = _WORD.finditer(_DEFECT.sub(" ", original))
    anchors = {m[0].casefold() for m in islice(words, 64)}
    if len(anchors) < 4:
        return True
    matched = anchors.intersection(m[0].casefold() for m in _WORD.finditer(candidate))
    return len(matched) * 2 >= len(anchors)


# Tesseract can leave a callout attached to a word or separate the brackets.
# Never infer a callout from an ordinary digit on the text baseline.
_CALLOUT = re.compile(
    r"\[ *([1-9][0-9]{0,3}) *\](?!\*)"
    r"|(?<![0-9⁰¹²³⁴⁵⁶⁷⁸⁹])([¹²³⁴⁵⁶⁷⁸⁹][⁰¹²³⁴⁵⁶⁷⁸⁹]{0,3})(?![⁰¹²³⁴⁵⁶⁷⁸⁹])"
    r"|(?<![\]*∗†‡])([*∗†‡])(?![*∗†‡])"
)


def callouts(text):
    from .converter_reflow import _marker

    for match in _CALLOUT.finditer(text):
        # Keep mathematical exponents, square units and multiplication
        # signs unlinked even when the page also has matching footnotes.
        if not match[1] and in_formula(text, match.start()):
            continue
        before = text[max(0, match.start() - 6):match.start()].rstrip()
        after = text[match.end():match.end() + 6].lstrip()
        if match[2] and re.search(r"(?i)\b(?:[^\W\d_]|[cкkсmм][mм])$", before):
            continue
        if (match[3] in ("*", "∗") and before[-1:].isdigit()
                and after[:1].isdigit()):
            continue
        key = _marker(next(value for value in match.groups() if value))
        yield match, key


def match_notes(offsets, definitions, ranges):
    """Match only on the current scan, excluding printed definitions and sidebars."""
    from .books import Footnote

    if not ranges:
        return []
    cutoff = ranges[0][0]
    notes = []
    for line, offset in offsets:
        if offset >= cutoff:
            break
        for match, key in callouts(line.text):
            if len(notes) >= 1000:
                return []
            body = definitions.get(key)
            if body and len(body) <= 32768:
                notes.append(Footnote(offset + match.start(), offset + match.end(), body))
        # A standalone digit needs independent evidence of a raised baseline.
        if in_formula(line.text, 0):
            continue
        letters = [(y, bottom) for w, _, y, _, bottom in line.words if any(c.isalpha() for c in w)]
        if not letters:
            continue
        size = median(b - y for y, b in letters)
        baseline = median(b for _, b in letters)
        local = 0
        for word, _, top, _, bottom in line.words:
            if (word in definitions and word.isdecimal() and definitions[word]
                    and len(definitions[word]) <= 32768 and bottom - top <= size * .8
                    and bottom <= baseline - size * .18 and local
                    and line.text[local - 2:local] != "[ "):
                if len(notes) >= 1000:
                    return []
                notes.append(Footnote(offset + local, offset + local + len(word), definitions[word]))
            local += len(word) + 1
    return sorted(notes, key=lambda n: n.start)


def remap_notes(original, text, notes):
    """Reflow changes spaces and line-end hyphens, never silently move a link."""
    if not notes:
        return []
    positions = {pos for note in notes for pos in (note.start, note.end - 1)}
    mapped = {}
    visible = re.compile(r"[^\s‐‑\u00ad-]")
    target = visible.finditer(text)
    for source in visible.finditer(original):
        dest = next(target, None)
        if dest is None or source[0] != dest[0]:
            return []
        if source.start() in positions:
            mapped[source.start()] = dest.start()
    if next(target, None) is not None:
        return []
    return [replace(n, start=mapped[n.start], end=mapped[n.end - 1] + 1)
            for n in notes if n.start in mapped and n.end - 1 in mapped]


_LOOKALIKES = str.maketrans("aceopxy03", "асеорхуоз")
_DAMAGED_WORD = re.compile(r"[а-яё]+[aceopxy03][а-яё]*")


def confirmed_words(rows):
    confirmed = set()
    for row in rows:
        fields = row.split("\t", 11)
        if len(fields) != 12 or fields[0] != "5" or not re.fullmatch(r"[а-яё]{5,64}[.,;:!?]*", fields[11]):
            continue
        try:
            if 90 <= float(fields[10]) <= 100:
                confirmed.add(fields[11].rstrip(".,;:!?"))
        except ValueError:
            continue
    return confirmed


def correct_word(word, score, confirmed):
    """Only repair a single noninitial glyph with independent page evidence."""
    if score >= 85 or not 5 <= len(word) <= 64:
        return word
    raw = word.rstrip(".,;:!?")
    if _DAMAGED_WORD.fullmatch(raw):
        candidate = raw.translate(_LOOKALIKES)
        if candidate in confirmed:
            return candidate + word[len(raw):]
    return word
