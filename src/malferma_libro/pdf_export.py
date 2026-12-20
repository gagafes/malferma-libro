"""Direct local PDF export. Publish only a fully written file."""
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from gi.repository import Gio, Gtk

from .i18n import _
from .tasks import OperationToken, check_cancel, report_progress


def suggested_name(title):
    stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", title).strip(" .")
    stem = re.sub(r"(?i)\.pdf$", "", stem).encode("utf-8")[:235].decode("utf-8", "ignore")
    return (stem.strip(" .") or "Malferma Libro") + ".pdf"


def _render(output, book, document, settings, token, prepared):
    import cairo
    from .printing import Sheets

    sheets = prepared or Sheets(book, document, settings, token)
    with cairo.PDFSurface(output, sheets.width, sheets.height) as surface:
        surface.set_metadata(cairo.PDF_METADATA_TITLE, book.title)
        surface.set_metadata(cairo.PDF_METADATA_AUTHOR, book.author or "")
        context = cairo.Context(surface)
        for index in range(sheets.count):
            check_cancel(token)
            if prepared is None and document is not None:
                # The quick export preserves the original aspect of scanned pages.
                w, h = document.page_size(index)
                scale = 842 / max(w, h)
                sheets.width = sheets.body = sheets.leaf = w * scale
                sheets.height = sheets.bottom = h * scale
                surface.set_size(sheets.width, sheets.height)
            sheets.draw(context, index, sheets.width, sheets.height)
            context.show_page()
            report_progress(token, index + 1, sheets.count)


def export_pdf(book, document, settings, source, destination, token=None, *, replace=False, prepared=None):
    check_cancel(token)
    target = Path(destination)
    if target.suffix.casefold() != ".pdf":
        target = target.with_name(target.name + ".pdf")
        # The chooser has not requested overwrite approval for this name.
        replace = False
    if source is not None and (target.resolve() == source.resolve() or (target.exists() and target.samefile(source))):
        raise ValueError(_("Choose a different file name."))
    if target.is_symlink() or (target.exists() and not replace):
        raise FileExistsError(_("Choose a different file name."))
    temporary = None
    try:
        with NamedTemporaryFile(dir=target.parent, prefix=".libro-", delete=False) as output:
            temporary = Path(output.name)
            if prepared is None and book.pdf_document is not None:
                # A copy retains the original PDF's vector graphics and permissions.
                with source.open("rb") as original:
                    size = os.fstat(original.fileno()).st_size
                    while chunk := original.read(1024 * 1024):
                        check_cancel(token)
                        output.write(chunk)
                        report_progress(token, output.tell(), size)
            else:
                _render(output, book, document, settings, token, prepared)
            output.flush()
            os.fsync(output.fileno())
        check_cancel(token)
        if replace:
            os.replace(temporary, target)
        else:
            # Same directory, no overwrite and no copy fallback on removable media.
            Gio.File.new_for_path(str(temporary)).move(
                Gio.File.new_for_path(str(target)), Gio.FileCopyFlags.NO_FALLBACK_FOR_MOVE, None, None)
        return target
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def choose_pdf(owner, *, parent=None, prepared=None, content=None):
    if content is None and (not owner.book or not owner.record or owner.stack.get_visible_child_name() != "reader"):
        owner.set_status(_("Open a book first."))
        return
    if (owner._closing or owner._native_chooser is not None
            or (owner._portal_chooser is not None and owner._portal_chooser.active)):
        return
    book, document = (content, None) if content else (owner.book, owner.page_document)
    source = Path(owner.record["path"]) if owner.record else None
    settings = dict(owner.library.settings)
    title = _("Save as PDF…")
    chooser = Gtk.FileChooserNative(title=title, transient_for=parent or owner, modal=True,
                                    action=Gtk.FileChooserAction.SAVE,
                                    accept_label=_("Save"), cancel_label=_("Cancel"))
    owner._native_chooser = chooser
    file_filter = Gtk.FileFilter()
    file_filter.set_name("PDF")
    file_filter.add_suffix("pdf")
    chooser.add_filter(file_filter)
    chooser.set_current_name(suggested_name(book.title))

    def selected(dialog, response):
        file = dialog.get_file() if response == Gtk.ResponseType.ACCEPT else None
        owner._native_chooser = None
        dialog.destroy()
        if owner._closing or file is None:
            return
        path = file.get_path()
        if not path:
            owner.show_error(title, _("Check access to the file or folder and try again."))
            return
        target = Path(path)
        if target.resolve().is_relative_to(owner.library.books_dir.resolve()):
            owner.show_error(title, _("Choose a different file name."))
            return
        replace = target.is_file()
        token = OperationToken()
        owner.run_task(lambda: export_pdf(book, document, settings, source, target, token, replace=replace, prepared=prepared),
                       lambda saved: owner.set_status(_("PDF saved.") + " " + saved.name),
                       title, token=token)

    chooser.connect("response", selected)
    chooser.show()
