"""Recognize simple displayed mathematics and rectangular data, offline."""

import re


_RELATION = re.compile(r"[=≈≠≤≥≡]")
_SYMBOLS = re.compile(r"[\w\s.,()\[\]{}+*/^=<>%×÷−±·√π∫∑∞≈≠≤≥≡⁰-⁹₀-₉°-]+")
_WORD = re.compile(r"[^\W\d_⁰¹²³⁴⁵⁶⁷⁸⁹₀-₉]{3,}")


def formula(text):
    """Require a complete relation or an arithmetic expression, never prose."""
    if not 3 <= len(text) <= 256 or "\n" in text or "\t" in text or not _SYMBOLS.fullmatch(text):
        return False
    if not re.search(r"[=≈≠≤≥≡√∫∑+×÷±^]", text):
        return False
    if any(w.lower() not in {"sin", "cos", "tan", "log", "lim", "exp", "sqrt"}
           for w in _WORD.findall(text)):
        return False
    if not any(c.isalnum() for c in text) or text.count("(") != text.count(")"):
        return False
    match = _RELATION.search(text)
    if match:
        return bool(text[:match.start()].strip() and text[match.end():].strip())
    return bool(re.search(r"[√∫∑]|[\w)]\s*[+×÷±^]\s*[\w(]", text))


def table(text):
    if "\t" not in text or "\n" not in text:
        return False
    rows = text.split("\n")
    width = rows[0].count("\t")
    return 1 <= width < 24 and all(row.count("\t") == width for row in rows)


def isolate_formulas(text):
    if "\n" not in text or not re.search(r"[=≈≠≤≥≡√∫∑+×÷±^]", text):
        return text
    result = []
    previous_formula = False
    for line in text.split("\n"):
        current = formula(line)
        if line and result and result[-1] and (previous_formula or current):
            result.append("")
        result.append(line)
        previous_formula = current
    return "\n".join(result)


def in_formula(text, offset):
    """Check only the line containing a potential reference, even on large pages."""
    start = text.rfind("\n", max(0, offset - 257), offset) + 1
    end = text.find("\n", offset, offset + 257)
    if end == -1:
        end = len(text)
    return end - start <= 256 and formula(text[start:end])
