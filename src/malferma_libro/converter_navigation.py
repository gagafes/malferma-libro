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
