"""Conservative, language-independent checks for damaged scan text layers.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import re
from itertools import islice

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
