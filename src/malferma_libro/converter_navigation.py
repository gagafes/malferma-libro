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


def outline_depths(ranks):
    """Attach to the nearest preceding smaller rank, even after skipped levels."""
    parents = []
    for rank in ranks:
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


# Only explicit numbered markers. Do not treat bare years or list items as chapters.
_MARKERS = (
    "book книга livre buch libro",
    "part часть частина teil partie parte",
    "chapter глава розділ kapitel chapitre capitulo capítulo",
    "section раздел секция підрозділ подглава subchapter abschnitt sous-chapitre sección",
    "subsection подраздел unterabschnitt",
)
_RANK = {word: rank for rank, words in enumerate(_MARKERS) for word in words.split()}
_ORDINAL = (
    "первая|вторая|третья|четв[её]ртая|пятая|шестая|седьмая|восьмая|девятая|десятая|"
    "одиннадцатая|двенадцатая|тринадцатая|четырнадцатая|пятнадцатая|шестнадцатая|"
    "семнадцатая|восемнадцатая|девятнадцатая|двадцатая|one|two|three|four|five|six|"
    "seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
    "eighteen|nineteen|twenty"
)
NUMBERED_HEADING = (
    r"(?P<marker>" + "|".join(map(re.escape, _RANK)) + r")[ \t]+"
    r"(?P<number>[0-9]{1,4}(?:\.[0-9]{1,4}){0,3}|[IVXLCDM]{1,12}|" + _ORDINAL + r")"
    r"(?:[ \t]*[:.\-–—][^\n]{0,180})?"
)
HEADING = re.compile(NUMBERED_HEADING, re.IGNORECASE)


def heading_rank(match):
    return _RANK.get(match["marker"].lower(), 2)


# A short book may have just one heading. Styling a standalone title does
# not require splitting the book or inventing a table of contents.
_PRINTED_TITLE = re.compile(
    r"(?im)^[ \t]*(?:(?P<part>книга|часть|book|part)|глава|chapter|раздел|section)"
    r"[ \t]+(?:[0-9]{1,4}|[IVXLCDM]{1,12}|первая|вторая|третья|четв[её]ртая|"
    r"пятая|шестая|седьмая|восьмая|девятая|десятая|одиннадцатая|двенадцатая|"
    r"тринадцатая|четырнадцатая|пятнадцатая|шестнадцатая|семнадцатая|"
    r"восемнадцатая|девятнадцатая|двадцатая)"
    r"(?:[.:–—-][ \t]*[^\n]{0,80}|[ \t]+[–—-][ \t]+[^\n]{1,80})?[ \t]*$"
    r"|^[ \t]*(?:предисловие|введение|пролог|эпилог|заключение|примечания|сноски|"
    r"preface|prologue|epilogue|footnotes|endnotes|notes)[.:]?[ \t]*$"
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
            chapter.headings.append((start, end, 1 if match["part"] else 2))
        chapter.headings.sort()
