"""Small, disposable EPUB samples built by the isolated converter worker.

SPDX-License-Identifier: GPL-3.0-or-later
"""

from dataclasses import replace
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

from .converter_process import run_converter
from .epub_converter import (
    NATIVE_SUFFIXES,
    ConversionError,
    ConversionOptions,
    _native_convert,
    _render_for_conversion,
    source_suffix,
)
from .i18n import _
from .illustrations import decode_illustration
from .native_process import native_process_cancellation
from .tasks import check_cancel

PREVIEW_SUFFIXES = frozenset(NATIVE_SUFFIXES)
SAMPLE_PAGES = 3
_MAX_IMAGES = 18
_MAX_BYTES = 32 * 1024 * 1024


def _text_boundaries(text, notes=()):
    """Use paragraph ends where possible and keep the original text intact."""
    stops = [0]
    refs = iter(sorted((n.start, n.end) for n in notes if 0 <= n.start < n.end <= len(text)))
    ref = next(refs, None)
    while stops[-1] + 3000 < len(text):
        start = stops[-1]
        end = start + 3000
        split = text.rfind("\n\n", start + 1500, end)
        if split < 0:
            split = text.rfind(" ", start + 1500, end)
        cut = split + 1 if split >= 0 else end
        while ref and ref[1] <= cut:
            ref = next(refs, None)
        # Keep the entire clickable span in one sample, even at a hard cut.
        if ref and ref[0] < cut < ref[1]:
            cut = ref[0] if ref[0] > stops[-1] else ref[1]
        if cut == len(text):
            break
        stops.append(cut)
    stops.append(len(text))
    return stops


def _flow_pages(chapters):
    for chapter in chapters:
        bounds = _text_boundaries(chapter.text, chapter.footnotes)
        for a, b in zip(bounds, bounds[1:]):
            yield chapter, a, b


def build_preview(root, request, token):
    """Capture the original and limit conversion inside the same source snapshot."""
    source = Path(request["source"]).resolve(strict=True)
    start = request["preview_start"]
    if source_suffix(source) not in PREVIEW_SUFFIXES or type(start) is not int:
        raise ConversionError(_("Invalid conversion options."))
    result = {"original": [], "chapters": [], "rasters": [], "truncated": False}
    cache = request.get("preview_cache")
    structured = False
    sizes = result["rasters"]
    remaining = _MAX_BYTES

    def raster(pixbuf):
        nonlocal remaining
        token.check()
        if pixbuf is None:
            result["truncated"] = True
            return None
        if not pixbuf.get_has_alpha():
            pixbuf = pixbuf.add_alpha(False, 0, 0, 0)
        data = pixbuf.get_pixels()
        if len(sizes) >= _MAX_IMAGES or len(data) > remaining:
            result["truncated"] = True
            return None
        index = len(sizes)
        (root / f"{index}.rgba").write_bytes(data)
        remaining -= len(data)
        sizes.append([pixbuf.get_width(), pixbuf.get_height(), pixbuf.get_rowstride()])
        return index

    def capture(book, options):
        nonlocal structured
        doc = book.page_document
        if doc is None and (cache or book.format != "TXT"):
            # Keep full context for cross-chapter references. Only the current
            # window of the two text streams is returned to the UI.
            structured = True
            pages = list(_flow_pages(book.chapters))
            if cache:
                from .converter_preview_index import original_start

                lo = original_start(pages, selected, start, result["limit"])
                sample = pages[lo:lo + SAMPLE_PAGES]
            else:
                if not 1 <= start <= len(pages):
                    raise ConversionError(_("Invalid page range."))
                last = min(len(pages), start + SAMPLE_PAGES - 1)
                result.update(first=start, last=last, limit=len(pages))
                sample = pages[start-1:last]
            for ch, a, b in sample:
                item = {"text": ch.text[a:b], "images": []}
                result["original"].append(item)
                for image in ch.images:
                    if a <= image.offset < b or image.offset == b == len(ch.text):
                        if len(sizes) >= _MAX_IMAGES // 2 or remaining < _MAX_BYTES // 2:
                            result["truncated"] = True
                            break
                        key = raster(decode_illustration(image.image, 640, 800))
                        if key is not None:
                            item["images"].append([image.offset - a, key])
            return options
        if doc is None:
            chapter = book.chapters[0]
            stops = _text_boundaries(chapter.text)
            limit = len(stops) - 1
        else:
            limit = options.last_page or doc.page_count
            if limit > doc.page_count:
                raise ConversionError(_("Invalid page range."))
        if not options.first_page <= start <= limit:
            raise ConversionError(_("Invalid page range."))
        last = min(limit, start + SAMPLE_PAGES - 1)
        result.update(first=start, last=last, limit=limit)
        if doc is None:
            chapter.text = chapter.text[stops[start - 1] : stops[last]].strip()
            result["original"].append({"text": chapter.text})
            return options

        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf

        path = root / "original.png"
        for index in range(start - 1, last):
            token.check()
            _render_for_conversion(doc, index, 1000, path)
            info, width, height = GdkPixbuf.Pixbuf.get_file_info(str(path))
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                str(path), min(width, 1000), min(height, 1400), True
            )
            result["original"].append({"number": index + 1, "image": raster(pixbuf)})
        return replace(options, first_page=start, last_page=last)

    with native_process_cancellation(token):
        if cache:
            from .books import load_book
            from .converter_preview_index import indexed_pages
            from .epub_converter import _load_source, _txt_metadata

            opened = load_book(Path(cache["epub"]), cancel=token)
            book, office = _load_source(source, root, token, request.get("source_name"))
            if office:
                book = load_book(office, cancel=token)
            if book.format == "TXT":
                _txt_metadata(book)
            fixed = book.page_document is not None
            try:
                selected, limit, entries, issues = indexed_pages(
                    opened, fixed, start, SAMPLE_PAGES, cache.get("target"), token,
                    include_index=cache["index"],
                )
                result.update(first=start, last=min(limit, start + SAMPLE_PAGES - 1),
                              limit=limit, contents=entries, issues=issues)
                capture(book, ConversionOptions(**request["options"]))
            finally:
                session = getattr(book.page_document, "_session", None)
                if session is not None and hasattr(session, "close"):
                    session.close()
        else:
            opened = _native_convert(
                source,
                root / "sample.epub",
                ConversionOptions(**request["options"]),
                token,
                request.get("source_name"),
                preview=capture,
            )
    # Use the reader's reopened chapters, never the pre-serialization model.
    result["warnings"] = opened.conversion_warnings[:10]
    if structured and not cache:
        # Splitting at headings can change the number of virtual pages. Map
        # the selected interval proportionally so the last page stays reachable.
        pages = list(_flow_pages(opened.chapters))
        limit = result["limit"]
        lo = (start - 1) * len(pages) // limit
        hi = (result["last"] * len(pages) + limit - 1) // limit
        if hi - lo > SAMPLE_PAGES:
            result["truncated"] = True
            if result["last"] == limit:
                lo = hi - SAMPLE_PAGES
            else:
                hi = lo + SAMPLE_PAGES
        selected = pages[lo:hi]
    elif not cache:
        selected = ((ch, 0, len(ch.text)) for ch in opened.chapters)
    note_budget = 64000
    for chapter, base, stop in selected:
        token.check()
        text = chapter.text[base:min(stop, base + 24000)]
        notes = [n for n in chapter.footnotes if base <= n.start < stop]
        if len(text) < stop - base or len(notes) > 64:
            result["truncated"] = True
        item = {"text": text, "images": [], "captions": [], "notes": []}
        if cache:
            item["suspect"] = [i for i, c in enumerate(text) if c == "\ufffd"][:128]
        item["headings"] = [(a-base, b-base) for a, b, _ in chapter.headings if base <= a < b <= stop][:128]
        for note in notes[:64]:
            if base <= note.start < note.end <= base + len(text):
                sample = note.text[:min(2048, note_budget)]
                if sample:
                    item["notes"].append([note.start-base, note.end-base, sample])
                    note_budget -= len(sample)
                if len(sample) < len(note.text):
                    result["truncated"] = True
        for image in chapter.images:
            if image.offset < base or image.offset > stop or (image.offset == stop < len(chapter.text)):
                continue
            if len(sizes) >= _MAX_IMAGES or image.offset > base + len(text):
                result["truncated"] = True
                break
            key = raster(decode_illustration(image.image, 900, 1200))
            if key is not None:
                item["images"].append([image.offset-base, key])
                if image.caption:
                    item["captions"].append([n-base for n in image.caption])
        result["chapters"].append(item)
    if start == request["options"]["first_page"] and opened.cover is not None and (not cache or cache["index"]):
        from .covers import load_thumbnail

        result["cover"] = raster(load_thumbnail(opened.cover, 264, 396))
    return result


def preview_sample(source, options, start, token, language, *, session=None, target=None):
    """Return bounded text and raw pixels, without importing or keeping a file."""
    with TemporaryDirectory(prefix="libro-preview-") as directory:
        root = Path(directory)
        path = source.path
        params = {}
        if session is not None:
            initial = session.summary is None
            path, epub = session.prepare(source, options, token, language)
            params["preview_cache"] = dict(epub=epub, target=target, index=initial)
        result = run_converter(
            path,
            root,
            options,
            cancel=token,
            source_name=source.source_name,
            interface_language=language,
            preview_start=start, **params,
        )
        if session is not None:
            result["warnings"] = session.summary["warnings"]
            result["quality"] = session.summary["quality"]
            if initial:
                result["issues"] = sorted(set(result["issues"]) | set(result["quality"].get("review", [])))
        pixels = []
        remaining = _MAX_BYTES
        for i, (w, h, stride) in enumerate(result["rasters"]):
            check_cancel(token)
            if not (
                i < _MAX_IMAGES
                and 0 < w <= 1000
                and 0 < h <= 1400
                and stride == w * 4
                and stride * h <= remaining
            ):
                raise ConversionError(_("The conversion process could not finish."))
            size = stride * h
            with (root / f"{i}.rgba").open("rb") as stream:
                data = stream.read(size + 1)
            if len(data) != size:
                raise ConversionError(_("The conversion process could not finish."))
            remaining -= size
            pixels.append((w, h, data))
        result["rasters"] = pixels
        return result


def preview_markup(chapter, start, end):
    """Render captions and local footnotes without interpreting book markup."""
    spans = [(a, b, "i", "i") for a, b in chapter["captions"]]
    spans.extend((a, b, "b", "b") for a, b in chapter.get("headings", ()))
    spans.extend(
        (a, b, f'a href="note-{i}"', "a")
        for i, (a, b, _) in enumerate(chapter["notes"])
    )
    spans.extend((pos, pos + 1, 'span background="#ffe29a" foreground="#332300"', "span")
                 for pos in chapter.get("suspect", ()))
    cuts = {start, end}
    for a, b, _tag, _close in spans:
        if start < a < end:
            cuts.add(a)
        if start < b < end:
            cuts.add(b)
    result = []
    pos = start
    for stop in sorted(cuts)[1:]:
        part = escape(chapter["text"][pos:stop])
        for a, b, tag, close in spans:
            if a <= pos < b:
                part = f"<{tag}>{part}</{close}>"
        result.append(part)
        pos = stop
    return "".join(result).strip()
