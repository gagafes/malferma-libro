"""Small, offline typography language. Emit only validated CSS declarations."""

import re

from .i18n import _

MAX_CSS = 4096
PRESETS = (
    """body { font-family: serif; line-height: 1.32; }
p { text-indent: 1.3em; margin-top: 0em; margin-bottom: 0em; text-align: justify; }
h1 { font-size: 1.55em; text-align: center; }
h2 { font-size: 1.25em; text-align: center; }
blockquote { font-style: italic; }""",
    """body { line-height: 1.16; }
p { text-indent: 1em; margin-top: 0em; margin-bottom: 0.06em; }
h1 { font-size: 1.28em; margin-top: 0.6em; margin-bottom: 0.35em; }
h2 { font-size: 1.16em; }""",
    """body { font-family: serif; line-height: 1.55; }
p { text-indent: 0em; margin-top: 0em; margin-bottom: 0.65em; }
h1 { font-size: 1.65em; text-align: center; margin-bottom: 0.9em; }
h2 { font-size: 1.35em; }""",
    """body { font-family: sans-serif; line-height: 1.4; }
p { text-indent: 0em; margin-top: 0em; margin-bottom: 0.4em; }
h1 { font-size: 1.6em; font-weight: bold; }
h2 { font-size: 1.3em; }
figcaption { font-size: 0.9em; font-style: italic; }""",
)
_SELECTORS = frozenset(["body", "p", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "figcaption", ".caption", ".stanza", ".epigraph"])
_CHOICES = {
    "font-family": ("serif", "sans-serif", "monospace"),
    "font-style": ("normal", "italic"),
    "font-weight": ("normal", "bold"),
    "text-align": ("left", "right", "center", "justify", "start"),
}
_LENGTHS = {
    "line-height": ("", 1, 2),
    "text-indent": ("em", 0, 3),
    "margin-top": ("em", 0, 3),
    "margin-bottom": ("em", 0, 3),
    "font-size": ("em", 0.8, 2),
}


def _valid(key, value):
    if key in _CHOICES:
        return value in _CHOICES[key]
    if key not in _LENGTHS:
        return False
    unit, low, high = _LENGTHS[key]
    if not low and value == "0":
        return True
    if not re.fullmatch(r"(?:[0-9](?:\.[0-9]{1,3})?|\.[0-9]{1,3})" + unit, value):
        return False
    return low <= float(value.removesuffix(unit)) <= high


def parse_css(css):
    """Parse a bounded subset, rejecting the entire template on any error."""
    if not isinstance(css, str) or len(css) > MAX_CSS:
        raise ValueError(_("Invalid CSS template (maximum {limit} characters).").format(limit=MAX_CSS))
    text = re.sub(r"/\*.*?\*/", lambda m: " " + "\n" * m[0].count("\n"), css, flags=re.DOTALL)
    rules = {}
    pos = 0

    def invalid(offset):
        raise ValueError(_("Unsupported CSS or invalid value on line {line}.").format(
            line=text.count("\n", 0, offset) + 1))

    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
        if match.start() != pos:
            invalid(pos)
        selectors = [s.strip().lower() for s in match[1].split(",")]
        if not all(s in _SELECTORS for s in selectors):
            invalid(pos + len(match[1]) - len(match[1].lstrip()))
        offset = match.start(2)
        props = {}
        for declaration in match[2].split(";"):
            if declaration.strip():
                name, _separator, value = declaration.lower().partition(":")
                name, value = name.strip(), value.strip()
                if not _valid(name, value):
                    invalid(offset + len(declaration) - len(declaration.lstrip()))
                props[name] = value
            offset += len(declaration) + 1
        if not props:
            invalid(match.start(2))
        for selector in selectors:
            rules.setdefault(selector, {}).update(props)
        pos = match.end()
    if text[pos:].strip():
        invalid(pos + len(text[pos:]) - len(text[pos:].lstrip()))
    return rules


def format_rules(rules):
    return "\n".join(selector + " { " + " ".join(
        f"{key}: {value};" for key, value in props.items()) + " }" for selector, props in rules.items())


def compile_css(css):
    rules = parse_css(css)
    if not rules:
        return ""
    # The base sheet indents consecutive paragraphs with a more specific selector.
    prose = rules.get("p", {})
    if "text-indent" in prose:
        rules["section > p + p"] = {"text-indent": prose["text-indent"]}
    if prose:
        rules[".stanza p, .epigraph p, blockquote p, aside p, figure p"] = {
            "text-indent": "0", "text-align": "inherit",
        }
        rules[".stanza p"] = {"margin-top": "0", "margin-bottom": "0"}
    return format_rules(rules)


MARKER = "/* Malferma Libro typography */"


def stylesheet(base, css):
    return base + ("\n" + MARKER + "\n" + css if css else "")


def style_document(data, name, css):
    """Update just our style element. Keep author links and inline styles."""
    from defusedxml.minidom import parseString

    from .books import _xml

    _xml(data, name, allow_doctype=True)
    with parseString(data) as document:
        root = document.documentElement
        prefix = root.prefix + ":" if root.prefix else ""
        head = next((node for node in root.childNodes if node.localName == "head"), None)
        if head is None:
            head = document.createElementNS(root.namespaceURI, prefix + "head")
            root.insertBefore(head, root.firstChild)
        for node in list(head.childNodes):
            if node.localName == "style" and node.firstChild and (
                node.firstChild.nodeValue or ""
            ).startswith(MARKER + "\n"):
                head.removeChild(node)
        style = document.createElementNS(root.namespaceURI, prefix + "style")
        style.setAttribute("type", "text/css")
        style.appendChild(document.createTextNode(MARKER + "\n" + css))
        head.appendChild(style)
        return document.toxml(encoding="utf-8")
