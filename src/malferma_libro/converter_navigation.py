"""One ordered outline for EPUB 3 navigation and legacy NCX readers.

SPDX-License-Identifier: GPL-3.0-or-later
"""

from html import escape
import re

_XML_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def xml_text(value):
    return escape(_XML_INVALID.sub("\ufffd", str(value)), quote=True)


def right_to_left(language):
    parts = language.lower().split("-")
    if len(parts) > 1 and len(parts[1]) == 4 and parts[1].isalpha():
        return parts[1] in {"arab", "hebr", "thaa", "syrc", "adlm", "nkoo"}
    return parts[0] in {"ar", "he", "fa", "ur", "ps", "yi", "dv", "ug", "sd"}


def page_marker(number):
    number = xml_text(number)
    return (f'<span id="page-{number}" epub:type="pagebreak" role="doc-pagebreak" '
            f'aria-label="{number}" title="{number}"></span>')


def navigation_html(tree, pages, start, translate):
    def listing(nodes):
        return "<ol>" + "".join(
            f'<li><a href="{xml_text(href)}">{xml_text(title)}</a>'
            + (listing(children) if children else "") + "</li>"
            for title, href, children in nodes
        ) + "</ol>"

    contents = xml_text(translate("Contents"))
    nav = f'<nav epub:type="toc" id="toc"><h1>{contents}</h1>{listing(tree)}</nav>'
    if pages:
        nav += (f'<nav epub:type="page-list" hidden="hidden"><h2>{xml_text(translate("Pages"))}</h2>'
                + listing(pages) + "</nav>")
    return nav + (
        '<nav epub:type="landmarks" hidden="hidden"><ol>'
        f'<li><a epub:type="bodymatter" href="{xml_text(start)}">{xml_text(translate("Start of book"))}</a></li>'
        '</ol></nav>'
    )


def legacy_ncx(tree, uid, title, language):
    depth = count = 0
    order = {}

    def points(nodes, level):
        nonlocal depth, count
        depth = max(depth, level)
        rows = []
        for label, href, children in nodes:
            count += 1
            # Distinct headings can point to the same location.
            position = order.setdefault(href, len(order) + 1)
            rows.append(f'<navPoint id="nav-{count}" playOrder="{position}">'
                        f'<navLabel><text>{xml_text(label)}</text></navLabel>'
                        f'<content src="{xml_text(href)}"/>')
            if children:
                rows.append(points(children, level + 1))
            rows.append("</navPoint>")
        return "".join(rows)

    outline = points(tree, 1)
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1" '
        f'xml:lang="{xml_text(language)}"><head>'
        f'<meta name="dtb:uid" content="{uid}"/><meta name="dtb:depth" content="{depth}"/>'
        '<meta name="dtb:totalPageCount" content="0"/><meta name="dtb:maxPageNumber" content="0"/>'
        f'</head><docTitle><text>{xml_text(title)}</text></docTitle><navMap>{outline}</navMap></ncx>'
    )


# Front and back matter close the previous part without becoming a
# container for subsequent chapters. Never written as a navigation level.
STANDALONE = -1


def outline_depths(ranks):
    """Attach to the nearest preceding smaller rank, even after skipped levels."""
    parents = []
    for rank in ranks:
        if rank == STANDALONE:
            parents.clear()
            yield 0
            continue
        while parents and parents[-1] >= rank:
            parents.pop()
        yield min(len(parents), 8)
        parents.append(rank)


def outline_tree(rows):
    """Build the same nested tree for both EPUB navigation formats."""
    roots = []
    lists = [roots]
    depths = outline_depths(rank for _, _, rank in rows)
    for (title, href, _), depth in zip(rows, depths):
        del lists[depth + 1:]
        if depth == len(lists):
            lists.append(lists[-1][-1][2])
        lists[-1].append((title, href, []))
    return roots


# Do not treat bare years or list items as chapters.
_MARKERS = (
    "book книга livre buch libro",
    "part часть частина teil partie parte",
    "chapter глава розділ kapitel chapitre capitulo capítulo",
    "section раздел секция підрозділ подглава subchapter abschnitt sous-chapitre sección",
    "subsection подраздел unterabschnitt",
)
_RANK = {word: rank for rank, words in enumerate(_MARKERS) for word in words.split()}
_RU = ("первая вторая третья четвертая пятая шестая седьмая восьмая девятая "
       "десятая одиннадцатая двенадцатая тринадцатая четырнадцатая пятнадцатая "
       "шестнадцатая семнадцатая восемнадцатая девятнадцатая двадцатая").split()
_EN = ("one two three four five six seven eight nine ten eleven twelve thirteen "
       "fourteen fifteen sixteen seventeen eighteen nineteen twenty").split()
_ORDINALS = {word: str(i) for words in (_RU, _EN) for i, word in enumerate(words, 1)}
_ORDINALS.update({word: str(i * 10) for i, word in enumerate(
    "тридцатая сороковая пятидесятая шестидесятая семидесятая восьмидесятая девяностая сотая".split(), 3
)})
for _i, _tens in enumerate("двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто".split(), 2):
    for _j, _unit in enumerate(_RU[:9], 1):
        _ORDINALS[f"{_tens} {_unit}"] = str(10 * _i + _j)
_ORDINAL = "|".join(_ORDINALS).replace("четвертая", "четв[её]ртая").replace(" ", r"[ \t]+")
_ROMAN = r"(?a:(?=[IVXLCDM])M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3}))"
_SUFFIX = r"(?:[ \t]*[:.\-–—][^\n]{0,180})?"
NUMBERED_HEADING = (
    r"(?:(?P<marker>" + "|".join(map(re.escape, _RANK)) + r")[ \t]+"
    r"(?P<number>[0-9]{1,4}(?:\.[0-9]{1,4}){0,3}|" + _ROMAN + "|" + _ORDINAL + r")"
    r"|(?P<ordinal>" + _ORDINAL + r")[ \t]+(?P<reverse>книга|часть|глава)"
    r"|(?P<paragraph>§[ \t]*[0-9]{1,4})(?:[ \t]+[^\W\d_][^\n]{0,100})?)" + _SUFFIX
)
NAMED_HEADING = (
    r"(?P<named>предисловие|введение|пролог|эпилог|заключение|послесловие|"
    r"передмова|вступ|епілог|післямова|preface|introduction|prologue|epilogue|"
    r"afterword|conclusion|vorwort|einleitung|prolog|epilog|nachwort)[.:]?"
)
DECIMAL_HEADING = r"(?P<section>[0-9]{1,4}(?:\.[0-9]{1,4}){1,3})\.?[ \t]+[^\W\d_][^\n]{0,149}"
HEADING = re.compile(NUMBERED_HEADING + "|" + NAMED_HEADING, re.IGNORECASE)
STRUCTURAL = re.compile(HEADING.pattern + "|" + DECIMAL_HEADING, re.IGNORECASE)
_ROMAN_VALUES = dict(i=1, v=5, x=10, l=50, c=100, d=500, m=1000)
_LEADER = re.compile(r"(?:\.{2,}|…+|·{3,})\s*\d+\s*$")


def _heading_rank(match):
    if match["named"]:
        return STANDALONE
    if match["paragraph"]:
        return 3
    return _RANK[(match["marker"] or match["reverse"]).lower()]


def _chapter_number(match):
    value = " ".join((match["number"] or match["ordinal"]).lower().split()).replace("ё", "е")
    if value.isdecimal():
        return str(int(value))
    if value in _ORDINALS:
        return _ORDINALS[value]
    if not all(letter in _ROMAN_VALUES for letter in value):
        return value
    total = last = 0
    for letter in reversed(value):
        digit = _ROMAN_VALUES[letter]
        total += -digit if digit < last else digit
        last = digit
    return str(total)


class HeadingContext:
    """Track numbering across physical pages, resetting at each major heading."""

    def __init__(self):
        self.path = []

    def rank(self, match):
        if _LEADER.search(match[0]):
            return None
        if match["section"]:
            parts = match["section"].split(".")
            if self.path[:len(parts) - 1] != parts[:-1]:
                return None
            self.path = parts
            return len(parts) + 1
        rank = _heading_rank(match)
        if rank <= 2:
            self.path = _chapter_number(match).split(".") if rank == 2 else []
        else:
            self.path = self.path[:1]
        return rank


_PRINTED_TITLE = re.compile(
    r"(?im)^[ \t]*(?:" + HEADING.pattern +
    r"|примечания|сноски|footnotes|endnotes|notes)[.:]?[ \t]*$"
)


def style_printed_titles(chapters, cancel):
    from .tasks import check_cancel

    for chapter in chapters:
        check_cancel(cancel)
        occupied = sorted((a, b) for a, b, *_ in (
            *chapter.headings, *chapter.code_ranges, *chapter.literary_blocks))
        cursor = 0
        for match in _PRINTED_TITLE.finditer(chapter.text):
            start, end = match.span()
            while cursor < len(occupied) and occupied[cursor][1] <= start:
                cursor += 1
            if cursor < len(occupied) and occupied[cursor][0] < end:
                continue
            if len(chapter.headings) >= 10000:
                break
            if _LEADER.search(match[0]):
                continue
            major = (match["marker"] or match["reverse"] or "").lower()
            chapter.headings.append((start, end, 1 if _RANK.get(major, 2) < 2 else 2))
        chapter.headings.sort()
