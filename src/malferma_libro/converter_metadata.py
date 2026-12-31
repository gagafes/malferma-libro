"""Small, offline publication metadata model shared by imports and EPUB 3."""

import re

from .converter_navigation import xml_text
from .i18n import _

FIELDS = ("series", "volume", "publisher", "year", "isbn", "description", "genre")
EMPTY = dict.fromkeys(FIELDS, "")


def isbn_number(value):
    number = re.sub(r"[\s‐‑–-]", "", value.upper().removeprefix("URN:ISBN:"))
    if re.fullmatch(r"[0-9]{9}[0-9X]", number):
        if (
            sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(number))
            % 11
            == 0
        ):
            return number
    if re.fullmatch(r"97[89][0-9]{10}", number):
        if sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(number)) % 10 == 0:
            return number
    return ""


def clean(values, *, automatic=False):
    result = {}
    for key in FIELDS:
        value = values.get(key, "")
        if (
            not isinstance(value, str)
            or len(value) > (16000 if key == "description" else 512)
            or re.search(
                r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value
            )
        ):
            if automatic:
                continue
            raise ValueError(_("Invalid conversion options."))
        value = value.strip().replace("\r\n", "\n").replace("\r", "\n")
        if not value:
            continue
        if key == "year":
            if automatic and re.match(r"^[0-9]{4}-", value):
                value = value[:4]
            if not re.fullmatch(r"[0-9]{4}", value) or value == "0000":
                if automatic:
                    continue
                raise ValueError(_("Enter a four-digit publication year."))
        elif key == "volume":
            value = value.replace(",", ".")
            if not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,3})?", value):
                if automatic:
                    continue
                raise ValueError(_("Enter a numeric volume number."))
        elif key == "isbn":
            value = isbn_number(value)
            if not value:
                if automatic:
                    continue
                raise ValueError(_("Enter a valid ISBN-10 or ISBN-13."))
        result[key] = value
    return result


def merge(existing, options):
    values = clean(existing, automatic=True)
    changes = clean(vars(options))
    if "series" in changes and changes["series"] != values.get("series"):
        values.pop("volume", None)
    values.update(changes)
    if "volume" in values and "series" not in values:
        raise ValueError(_("Enter a series name for this volume."))
    return values


def publication_xml(values):
    parts = []
    if "series" in values:
        parts.append(
            f'<meta property="belongs-to-collection" id="series">{xml_text(values["series"])}</meta>'
        )
        parts.append('<meta refines="#series" property="collection-type">series</meta>')
        if "volume" in values:
            parts.append(
                f'<meta refines="#series" property="group-position">{xml_text(values["volume"])}</meta>'
            )
    if "isbn" in values:
        parts.append(
            f'<dc:identifier id="isbn">urn:isbn:{xml_text(values["isbn"])}</dc:identifier>'
        )
    for key, tag in (
        ("publisher", "publisher"),
        ("year", "date"),
        ("description", "description"),
        ("genre", "subject"),
    ):
        if key in values:
            parts.append(f"<dc:{tag}>{xml_text(values[key])}</dc:{tag}>")
    return "".join(parts)


def fb2_publication(description):
    from .books import _child, _children, _inline

    if description is None:
        return {}
    info = _child(description, "title-info")
    edition = _child(description, "publish-info")
    values = {}
    for node in (info, edition):
        if node is None:
            continue
        series = _child(node, "sequence")
        if series is not None and series.get("name"):
            values.update(series=series.get("name"), volume=series.get("number", ""))
    if info is not None:
        annotation = _child(info, "annotation")
        if annotation is not None:
            values["description"] = "\n".join(map(_inline, annotation)) or _inline(
                annotation
            )
        values["genre"] = ", ".join(
            filter(None, map(_inline, _children(info, "genre")))
        )
    if edition is not None:
        for key in ("publisher", "year", "isbn"):
            values[key] = _inline(_child(edition, key))
    return clean(values, automatic=True)


def html_publication(meta):
    values = {}
    for key, tag in (
        ("year", "date"),
        ("genre", "subject"),
        ("publisher", "publisher"),
        ("isbn", "identifier"),
        ("description", "description"),
        ("series", "series"),
        ("volume", "volume"),
    ):
        for name in ("dc." + tag, "dcterms." + tag, key):
            if meta.get(name):
                values[key] = meta[name][0]
                break
    return clean(values, automatic=True)


def epub_publication(metadata):
    from .books import _child, _children, _inline

    values = {}
    for key, tag in (
        ("year", "date"),
        ("genre", "subject"),
        ("publisher", "publisher"),
        ("description", "description"),
    ):
        node = _child(metadata, tag)
        if node is not None:
            values[key] = "".join(node.itertext()).strip()
    for node in _children(metadata, "identifier"):
        number = isbn_number(_inline(node))
        if number:
            values["isbn"] = number
            break
    meta = _children(metadata, "meta")
    for node in meta:
        if node.get("name") == "calibre:series":
            values["series"] = node.get("content", "")
        elif node.get("name") == "calibre:series_index":
            values["volume"] = node.get("content", "")
    props = {(n.get("refines"), n.get("property")): _inline(n) for n in meta}
    for node in meta:
        ref = "#" + node.get("id", "")
        if (
            node.get("property") == "belongs-to-collection"
            and props.get((ref, "collection-type")) == "series"
        ):
            values.update(
                series=_inline(node), volume=props.get((ref, "group-position"), "")
            )
            break
    return clean(values, automatic=True)
