"""Local file chooser and background library transfer actions."""

from datetime import datetime
from pathlib import Path

from gi.repository import Gtk

from .library_backup import export_library, restore_library
from .live_i18n import localized as _
from .tasks import OperationToken


class LibraryBackupMixin:
    def choose_backup_destination(self, *_args):
        self.choose_library_backup(restore=False)

    def choose_backup_source(self, *_args):
        self.choose_library_backup(restore=True)

    def choose_library_backup(self, *, restore):
        from .app import translated

        if (self._closing or self._native_chooser is not None
                or (self._portal_chooser is not None and self._portal_chooser.active)):
            return
        title = _("Restore library from backup") if restore else _("Back up library")
        if restore and self.library.books:
            self.show_error(title, _("Restore is only available in an empty library."))
            return
        chooser = translated(Gtk.FileChooserNative, title=title, transient_for=self, modal=True,
                             action=Gtk.FileChooserAction.OPEN if restore else Gtk.FileChooserAction.SAVE,
                             accept_label=_("Open") if restore else _("Save"), cancel_label=_("Cancel"))
        self._native_chooser = chooser
        archive_filter = Gtk.FileFilter()
        archive_filter.set_name("ZIP / TAR" if restore else "ZIP")
        archive_filter.add_suffix("zip")
        if restore:
            archive_filter.add_suffix("tar")
        chooser.add_filter(archive_filter)
        if not restore:
            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            chooser.set_current_name(f"malferma-libro-{stamp}.zip")

        def selected(dialog, response):
            file = dialog.get_file() if response == Gtk.ResponseType.ACCEPT else None
            self._native_chooser = None
            dialog.destroy()
            if file is None or self._closing:
                return
            path = file.get_path()
            if not path:
                self.show_error(title, _("Invalid library file."))
                return
            self.transfer_library_backup(Path(path), restore=restore)

        chooser.connect("response", selected)
        chooser.show()

    def transfer_library_backup(self, path, *, restore):
        token = OperationToken()
        title = _("Restore library from backup") if restore else _("Back up library")
        operation = restore_library if restore else export_library
        if not restore:
            if not self.flush_statistics():
                return
            self.save_progress()
            if path.suffix.casefold() != ".zip":
                path = path.with_name(path.name + ".zip")

        def done(_count):
            if restore:
                self.refresh_library()
                self.navigate_section("library")
                self.set_status(_("Library restored."))
            else:
                self.set_status(_("Library backup saved."))

        return self.run_task(lambda: operation(self.library, path, cancel=token), done, title,
                             token=token, on_stale=self.refresh_library if restore else None)
