"""Build a single reflowable EPUB from isolated, verified conversions."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from .books import (
    MAX_TEXT_CHARS,
    MAX_ZIP_BYTES,
    MAX_ZIP_ENTRIES,
    Book,
    NavigationEntry,
    load_book,
)
from .converter_cover import apply_cover
from .epub_converter import ConversionError, _Phase, _publish_cover, write_epub
from .i18n import _
from .tasks import check_cancel, report_progress


def assemble(paths, destination, options, cancel):
    """Run in the converter worker. Book-local chapter numbers never cross books."""
    if len(paths) < 2:
        raise ConversionError(_("Invalid conversion options."))
    book = Book(options.title or _("Collection"), "", [], "EPUB")
    authors = {}
    languages = set()
    length = 0
    for index, path in enumerate(paths):
        check_cancel(cancel)
        part = load_book(path, cancel=cancel, for_conversion=True)
        if not part.chapters or part.format != "EPUB":
            raise ConversionError(_("Invalid conversion options."))
        length += sum(len(ch.text) for ch in part.chapters)
        if length > MAX_TEXT_CHARS or len(book.chapters) + len(part.chapters) > MAX_ZIP_ENTRIES:
            raise ConversionError(_("The converted EPUB exceeds the reader's archive limits."))
        if part.author:
            authors[part.author] = None
        if part.language and part.language != "und":
            languages.add(part.language)
        if book.cover is None:
            book.cover = part.cover
        title = part.title.strip() or _("Book") + f" {index + 1}"
        base = len(book.chapters)
        book.outline.append(NavigationEntry(title, base))
        entries = part.outline or [
            NavigationEntry(ch.title, i, level=ch.level) for i, ch in enumerate(part.chapters)
        ]
        for entry in entries:
            if not 0 <= entry.chapter < len(part.chapters):
                raise ConversionError(_("Invalid conversion options."))
            if entry.chapter == 0 and entry.offset == 0 and entry.title.strip() == title:
                continue  # The book heading already links to this exact title.
            book.outline.append(replace(entry, chapter=base + entry.chapter, level=entry.level + 1))
        for chapter in part.chapters:
            check_cancel(cancel)
            links = []
            for link in chapter.links:
                if link.chapter is not None:
                    if not 0 <= link.chapter < len(part.chapters):
                        raise ConversionError(_("Invalid conversion options."))
                    link = replace(link, chapter=base + link.chapter)
                links.append(link)
            book.chapters.append(replace(chapter, links=links))
        book.conversion_warnings.extend(f"{title} · {w}" for w in part.conversion_warnings[:10])
        report_progress(cancel, index + 1, 2 * len(paths))
    book.author = options.author or ", ".join(authors)
    book.language = options.language or (next(iter(languages)) if len(languages) == 1 else "und")
    apply_cover(book, options)
    _publish_cover(cancel, book.cover)
    result = write_epub(book, destination, cancel=_Phase(cancel, 0.5, 0.5), css_template=options.css_template)
    result.conversion_warnings.extend(book.conversion_warnings)
    return result


def convert_collection(library, sources, options, *, cancel, folder=None):
    """Only publish the completed collection. Intermediate files stay private."""
    from .converter_batch import (
        BatchToken,
        ConversionBatch,
        _BookProgress,
        _save_unique,
        source_options,
    )
    from .converter_process import run_converter

    if len(sources) < 2:
        raise ConversionError(_("Invalid conversion options."))
    result = ConversionBatch([], [])
    language = library.settings.get("interface_language", "en")
    total = len(sources) + 1
    cancel.progress(0, total)
    with TemporaryDirectory(prefix="libro-collection-") as directory:
        root = Path(directory)
        paths = []
        staged_bytes = 0
        for index, source in enumerate(sources):
            check_cancel(cancel)
            if isinstance(cancel, BatchToken):
                cancel.begin_book(index, total)
            stage = root / str(index)
            stage.mkdir()
            local = source_options(source, options, single=False)
            try:
                summary = run_converter(
                    source.path, stage, local, cancel=_BookProgress(cancel, index, total),
                    source_name=source.source_name, toc=source.toc, interface_language=language,
                )
            except (OSError, ValueError, RuntimeError) as error:
                raise ConversionError(f"{source.title or source.path.name} · {error}") from error
            part = stage / "converted.epub"
            staged_bytes += part.stat().st_size
            if staged_bytes > MAX_ZIP_BYTES:
                raise ConversionError(_("The converted EPUB exceeds the reader's archive limits."))
            paths.append(str(part))
            for warning in summary.get("warnings", [])[:10]:
                result.warnings.append((source.title or source.path.name, warning))
            if isinstance(cancel, BatchToken):
                cancel.end_book()
            cancel.progress(index + 1, total)
        if isinstance(cancel, BatchToken):
            cancel.begin_book(len(sources), total)
        summary = run_converter(
            paths[0], root, options, cancel=_BookProgress(cancel, len(sources), total),
            collection=paths, interface_language=language,
        )
        check_cancel(cancel)
        title = summary["title"]
        output = root / "converted.epub"
        if folder is not None:
            path = _save_unique(output, title, Path(folder).absolute(), cancel, {})
            result.exported.append(path)
            key = str(path)
        else:
            previous = library.find(summary["sha256"])
            record = library.import_verified_epub(output, summary, cancel=cancel)
            result.imported.append(record)
            result.duplicates = int(previous is record)
            key = record["id"]
        result.reports.append((key, title, summary["quality"]))
        result.warnings.extend((title, w) for w in summary.get("warnings", [])[:10])
        if isinstance(cancel, BatchToken):
            cancel.end_book()
        cancel.progress(total, total)
    return result
