"""Per-book contents edits. Only the writer supplies link destinations."""

import hashlib
from html import unescape
import json
import re
from tempfile import TemporaryDirectory
from pathlib import Path

from .converter_navigation import outline_tree
from .i18n import _

_BLOCK = re.compile(r"<(?:p|h[1-6])(?: [^>]*)?>")
_LIMIT = 20000


def validate_edits(edits):
    if edits is None:
        return
    if not isinstance(edits, dict) or set(edits) != {"signature", "rows"}:
        raise ValueError
    signature, rows = edits["signature"], edits["rows"]
    if not isinstance(signature, str) or not re.fullmatch("[0-9a-f]{64}", signature):
        raise ValueError
    if not isinstance(rows, list) or not 1 <= len(rows) <= _LIMIT:
        raise ValueError
    depth = -1
    for row in rows:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError
        name, target, level = row
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > 1024
            or re.search(r"[\x00-\x1f\ud800-\udfff]", name)
            or type(target) is not int
            or not 0 <= target < _LIMIT
            or type(level) is not int
            or not 0 <= level <= min(depth + 1, 8)
        ):
            raise ValueError
        depth = level


class Contents:
    def __init__(self, edits=None):
        validate_edits(edits)
        self.edits = edits
        self.selected = {row[1] for row in edits["rows"]} if edits else set()
        self.targets = []
        self.labels = []
        self.rows = []
        self.digest = hashlib.sha256()

    def target(self, href, label):
        from .epub_converter import ConversionError

        if len(self.targets) >= _LIMIT:
            raise ConversionError(_("Too many destinations for the contents editor."))
        index = len(self.targets)
        self.targets.append(href)
        self.labels.append(f"{index + 1} · {label[:72]}")
        return index

    def section(self, filename, body, title):
        """Index only generated block tags, before writing the chapter once."""
        self.digest.update(body.encode("utf-8") + b"\0")
        self.target(filename, title)
        parts = []
        cursor = 0
        for match in _BLOCK.finditer(body):
            start = match.end()
            sample = body[start : start + 320].split("</p>", 1)[0].split("</h", 1)[0]
            text = " ".join(unescape(re.sub("<[^>]*>", "", sample)).split())
            if not text:
                continue
            anchor = f"libro-toc-{len(self.targets)}"
            index = self.target(f"{filename}#{anchor}", text)
            if index in self.selected:
                parts.extend((body[cursor:start], f'<span id="{anchor}"></span>'))
                cursor = start
        parts.append(body[cursor:])
        return "".join(parts)

    def navigation(self, tree):
        from .epub_converter import ConversionError

        def visit(nodes, level):
            for name, href, children in nodes:
                index = self.target(href, name)
                self.rows.append([name, index, level])
                visit(children, level + 1)

        visit(tree, 0)
        self.digest.update(json.dumps(tree, ensure_ascii=False).encode())
        if self.edits is None:
            return tree
        if self.edits["signature"] != self.digest.hexdigest() or any(
            row[1] >= len(self.targets) for row in self.edits["rows"]
        ):
            raise ConversionError(
                _("The book layout changed. Reopen the contents editor.")
            )
        return outline_tree(
            [
                (name.strip(), self.targets[index], level)
                for name, index, level in self.edits["rows"]
            ]
        )

    def result(self):
        return {
            "rows": self.rows,
            "labels": self.labels,
            "signature": self.digest.hexdigest(),
        }


def inspect_contents(source, options, token, language):
    from .converter_process import run_converter

    with TemporaryDirectory(prefix="libro-contents-") as directory:
        return run_converter(
            source.path,
            Path(directory),
            options,
            cancel=token,
            source_name=source.source_name,
            interface_language=language,
            inspect_toc=True,
        )
