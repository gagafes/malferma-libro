"""Edit a per-book outline without modifying the source or importing a preview."""

from gi.repository import Gtk, Pango

from .converter_toc import inspect_contents
from .live_i18n import localized as _
from .shelf_ui import dialog
from .tasks import OperationToken


def show_contents_editor(owner, parent, source, options, apply):
    from .app import accessible_label, button, label

    title = _("Edit contents")
    window, box = dialog(parent, title, "preview")
    token = OperationToken()
    language = owner.library.settings.get("interface_language", "en")
    status = label(_("Preparing contents…"), "dim-label", True)
    spinner = Gtk.Spinner(spinning=True)
    box.append(spinner)
    box.append(status)

    def failed(error):
        spinner.stop()
        status.set_text(str(error))
        return True

    def show(data):
        spinner.set_visible(False)
        status.set_visible(False)
        saved = source.toc
        if saved and saved["signature"] != data["signature"]:
            status.set_text(_("The book layout changed. Review the new contents."))
            status.set_visible(True)
            saved = None
        rows = [r.copy() for r in (saved or data)["rows"]]
        names = Gtk.StringList.new([])
        selection = Gtk.SingleSelection.new(names)
        factory = Gtk.SignalListItemFactory()

        def setup(_factory, item):
            item.set_child(
                Gtk.Label(
                    xalign=0,
                    ellipsize=Pango.EllipsizeMode.END,
                    max_width_chars=42,
                    margin_top=6,
                    margin_bottom=6,
                    margin_start=8,
                    margin_end=8,
                )
            )

        def bind(_factory, item):
            name = item.get_item().get_string()
            item.get_child().set_text(name)
            item.get_child().set_tooltip_text(name)

        factory.connect("setup", setup)
        factory.connect("bind", bind)
        view = Gtk.ListView(model=selection, factory=factory)
        accessible_label(view, _("Contents"))
        scroll = Gtk.ScrolledWindow(
            vexpand=True,
            min_content_height=90,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            child=view,
        )
        box.append(scroll)
        fields = Gtk.Box(spacing=8)
        entry = Gtk.Entry(hexpand=True, max_length=1024, placeholder_text=_("Title"))
        accessible_label(entry, _("Title"))
        level = Gtk.SpinButton.new_with_range(1, 9, 1)
        level.set_numeric(True)
        accessible_label(level, _("Level"))
        for widget in (entry, label(_("Level")), level):
            fields.append(widget)
        box.append(fields)
        box.append(label(_("Link to paragraph or section"), "dim-label"))
        targets = Gtk.DropDown(
            model=Gtk.StringList.new(data["labels"]),
            enable_search=True,
            factory=factory,
            list_factory=factory,
        )
        accessible_label(targets, _("Link to paragraph or section"))
        box.append(targets)
        actions = Gtk.Box(spacing=6)
        box.append(actions)
        busy = False

        def caption(row):
            return "    " * row[2] + row[0]

        def select(*_args):
            nonlocal busy
            pos = selection.get_selected()
            if busy or pos >= len(rows):
                return
            busy = True
            name, target, depth = rows[pos]
            entry.set_text(name)
            targets.set_selected(target)
            level.set_range(
                1,
                rows[pos - 1][2] + 2
                if pos and rows[pos - 1][2] < 8
                else (9 if pos else 1),
            )
            level.set_value(depth + 1)
            remove.set_sensitive(len(rows) > 1)
            busy = False

        def refresh(pos):
            nonlocal busy
            busy = True
            for i, row in enumerate(rows):
                row[2] = min(row[2], rows[i - 1][2] + 1 if i else 0)
            names.splice(0, names.get_n_items(), [caption(r) for r in rows])
            selection.set_selected(pos)
            save.set_sensitive(all(r[0].strip() for r in rows))
            busy = False
            select()

        def change(*_args):
            nonlocal busy
            pos = selection.get_selected()
            if busy or pos >= len(rows):
                return
            old = rows[pos][2]
            rows[pos] = [
                entry.get_text(),
                targets.get_selected(),
                level.get_value_as_int() - 1,
            ]
            if old != rows[pos][2]:
                refresh(pos)
            else:
                busy = True
                names.splice(pos, 1, [caption(rows[pos])])
                selection.set_selected(pos)
                save.set_sensitive(all(r[0].strip() for r in rows))
                busy = False

        def add(*_args):
            pos = selection.get_selected()
            rows.insert(pos + 1, ["", rows[pos][1], rows[pos][2]])
            refresh(pos + 1)
            entry.grab_focus()

        def delete(*_args):
            pos = selection.get_selected()
            if len(rows) > 1:
                rows.pop(pos)
                refresh(min(pos, len(rows) - 1))

        def reset(*_args):
            rows[:] = [r.copy() for r in data["rows"]]
            refresh(0)

        def finish(*_args):
            edits = (
                None
                if rows == data["rows"]
                else {"signature": data["signature"], "rows": rows}
            )
            apply(edits)
            window.close()

        remove = button(_("Remove"), delete, compact=True, icon="list-remove-symbolic")
        save = button(_("Apply"), finish)
        save.add_css_class("suggested-action")
        for child in (
            button(_("Add"), add, compact=True, icon="list-add-symbolic"),
            remove,
            button(_("Reset"), reset, compact=True, icon="edit-undo-symbolic"),
            Gtk.Box(hexpand=True),
            save,
        ):
            actions.append(child)
        selection.connect("notify::selected", select)
        entry.connect("changed", change)
        level.connect("value-changed", change)
        targets.connect("notify::selected", change)
        refresh(0)

    window.connect("hide", lambda *_: token.cancel())
    owner.present_owned_dialog(window, source=parent)
    owner.run_task(
        lambda: inspect_contents(source, options, token, language),
        show,
        title,
        token=token,
        relevant=window.get_visible,
        on_error=failed,
        on_cancel=lambda: window.close() if window.get_visible() else None,
    )
