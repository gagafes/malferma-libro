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
            if restore:
                self.confirm_library_restore(Path(path))
            else:
                self.transfer_library_backup(Path(path), restore=False)

        chooser.connect("response", selected)
        chooser.show()

    def confirm_library_restore(self, path):
        from .app import translated, translated_dialog_button
        from .dialog_ui import style_dialog

        merge = bool(self.library.books)
        detail = (_("Add missing books from this backup? Existing books, bookmarks, reading positions and statistics will be kept.")
                  if merge else _("Restore books, bookmarks, shelves and reading statistics from this backup?"))
        prompt = translated(Gtk.MessageDialog, transient_for=self, modal=True, destroy_with_parent=True,
                            message_type=Gtk.MessageType.QUESTION, text=_("Restore library from backup"),
                            secondary_text=f"{path.name}\n\n{detail}")
        style_dialog(prompt, "compact")
        translated_dialog_button(prompt, _("Cancel"), Gtk.ResponseType.CANCEL)
        accept = translated_dialog_button(prompt, _("Add missing books") if merge else _("Restore"),
                                          Gtk.ResponseType.ACCEPT)
        accept.add_css_class("suggested-action")
        prompt.set_default_response(Gtk.ResponseType.CANCEL)

        def respond(dialog, response):
            dialog.destroy()
            if response == Gtk.ResponseType.ACCEPT and not self._closing:
                self.transfer_library_backup(path, restore=True, merge=merge)

        prompt.connect("response", respond)
        self.present_owned_dialog(prompt)

    def transfer_library_backup(self, path, *, restore, merge=False):
        token = OperationToken()
        title = _("Restore library from backup") if restore else _("Back up library")

        def operation():
            if restore:
                return restore_library(self.library, path, cancel=token, merge=merge)
            return export_library(self.library, path, cancel=token)

        if not restore:
            if not self.flush_statistics():
                return
            self.save_progress()
            if path.suffix.casefold() != ".zip":
                path = path.with_name(path.name + ".zip")

        def done(count):
            if restore:
                self.reveal_library_books()
                self.navigate_section("library")
                message = _("Library restored.")
                if merge:
                    message = (_("Books restored: {count}").format(count=count) if count
                               else _("All books from this backup are already in the library."))
                self.set_status(message)
            else:
                self.set_status(_("Library backup saved."))

        return self.run_task(operation, done, title,
                             token=token, on_stale=self.refresh_library if restore else None)
