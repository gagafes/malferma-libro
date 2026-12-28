"""Conservative word joins at physical line and page boundaries.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import re

from .converter_navigation import HEADING
from .tasks import check_cancel

_HYPHENS = "-‐‑\u00ad"
_LETTERS = r"[^\W\d_]"
_TOKEN = re.compile(
    rf"(?<![\w‐‑@/-]){_LETTERS}{{2,48}}(?:[-‐‑]{_LETTERS}{{2,48}})?(?![\w‐‑@/\u00ad-])"
)
_LEFT = re.compile(rf"(?<![\w‐‑@./-])({_LETTERS}{{2,48}})-$")
_RIGHT = re.compile(rf"({_LETTERS}{{2,48}})(?![\w‐‑@/-])")
_NORMAL = str.maketrans("‐‑", "--")
# Suspended compounds such as "Kinder- und Jugendbücher".
_CONJUNCTION = re.compile(r"(?:и|или|та|або|і|й|and|or|und|oder|et|ou)\b", re.I)


def spellings(chunks, cancel=None):
    """Use only independent spellings in this book, never the broken lines.

    Cap memory even on dictionaries or noisy OCR. On overflow, fail closed:
    a later conflicting hyphenated spelling might otherwise be missed.
    """
    words = set()
    for i, text in enumerate(chunks):
        if i % 256 == 0:
            check_cancel(cancel)
        for j, match in enumerate(_TOKEN.finditer(text)):
            if j and j % 8192 == 0:
                check_cancel(cancel)
            word = match[0].lower()
            words.add(word.translate(_NORMAL) if "‐" in word or "‑" in word else word)
            if len(words) > 100_000:
                return frozenset()
    return words


def word_break(left, right, words=()):
    """Return characters to remove, zero for a real hyphen, None for no join."""
    if (
        len(left) < 2
        or left[-1] not in _HYPHENS
        or not left[-2].isalnum()
        or not right
        or not right[0].isalnum()
    ):
        return None
    if HEADING.fullmatch(right, 0, right.find("\n") if "\n" in right else len(right)):
        return None
    if left.endswith("\u00ad"):
        return 1
    if _CONJUNCTION.match(right):
        return None
    if not left.endswith("-") or not right[0].islower():
        return 0
    before = _LEFT.search(left, max(0, len(left) - 49))
    after = _RIGHT.match(right)
    if not before or not after:
        return 0
    a, b = before[1].lower(), after[1].lower()
    # A Russian derivational ending can stand on the next line without
    # a second spelling in the book. Never override an explicit compound.
    if len(a) >= 3 and re.fullmatch("[а-яёѣіѳ]+", a) and b in {
        "ние", "ния", "нию", "нием", "ниями", "ности", "ность", "ностью",
        "тельство", "тельства", "ческий", "ческая", "ческое", "ческие",
    } and a + "-" + b not in words:
        return 1
    return int(
        a + b in words and a + "-" + b not in words and not (a in words and b in words)
    )


def likely_verse(lines, words):
    """Retain short lines unless there is evidence of physical word wraps."""
    if len(lines) < 3 or any(len(line) > 42 for line in lines):
        return False
    breaks = 0
    for i in range(1, len(lines)):
        cut = word_break(lines[i - 1], lines[i], words)
        if cut is not None:
            breaks += 1
            if cut or breaks >= 2:
                return False
    return True


def join_lines(lines, words, separator=" "):
    parts = []
    for line in lines:
        if parts:
            cut = word_break(parts[-1], line, words)
            if cut is None:
                parts.append(separator)
            elif cut:
                parts[-1] = parts[-1][:-1]
        parts.append(line)
    return "".join(parts)
