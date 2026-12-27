"""Private, resource-limited Poppler process for PDF conversion outlines.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import json
import sys
from pathlib import Path


def main():
    import gi

    gi.require_version("Poppler", "0.18")
    from gi.repository import Poppler

    doc = Poppler.Document.new_from_file(Path(sys.argv[1]).as_uri(), None)
    root = Poppler.IndexIter.new(doc)
    rows = []

    def visit(iterator, depth):
        if iterator is None or depth > 12:
            return
        while len(rows) < 2048:
            # Retain boxed action and destination objects until all values have
            # been copied. Some GI releases free temporaries immediately.
            action = iterator.get_action()
            added = False
            if action is not None and action.type == Poppler.ActionType.GOTO_DEST:
                destination = action.goto_dest.dest
                if (
                    destination is not None
                    and destination.type == Poppler.DestType.NAMED
                ):
                    destination = (
                        doc.find_dest(destination.named_dest)
                        if destination.named_dest
                        else None
                    )
                title = action.goto_dest.title or ""
                if (
                    destination is not None
                    and 1 <= destination.page_num <= doc.get_n_pages()
                    and title.strip()
                ):
                    rows.append([title[:1024], destination.page_num - 1, depth])
                    added = True
            child = iterator.get_child()
            if child is not None:
                visit(child, depth + int(added))
            if not iterator.next():
                break

    visit(root, 0)
    json.dump(rows, sys.stdout, ensure_ascii=True)


if __name__ == "__main__":
    main()
