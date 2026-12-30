"""Profile picker and explicit save, rename and delete actions."""

from gi.repository import Gtk

from .converter_profiles import DEFAULT
from .live_i18n import localized as _
from .shelf_ui import dialog, finish_editor


def profile_picker(owner, parent, profiles, read, apply, restored):
    from .app import accessible_label, button, label, translated_strings

    panel = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=6,
        css_classes=["card", "epub-card"],
    )
    actions = Gtk.Box(spacing=2)
    heading = label(_("Conversion profile"), "heading", True)
    heading.set_hexpand(True)
    panel.append(heading)
    actions.set_halign(Gtk.Align.CENTER)
    picker = Gtk.DropDown()
    owner._fit_preference_dropdown(picker)
    accessible_label(picker, _("Conversion profile"))
    panel.append(picker)
    panel.append(actions)
    names = []
    current = None if restored else profiles.selected
    updating = False

    def refresh():
        nonlocal updating
        updating = True
        names[:] = ["", *sorted(profiles.items, key=str.casefold)]
        labels = [_("Default"), *names[1:]]
        if restored:
            names.append(None)
            labels.append(_("Restored queue"))
        if picker.get_model() is None or list(labels) != [
            item.get_string() for item in picker.get_model()
        ]:
            picker.set_model(translated_strings(labels))
        picker.set_selected(names.index(current))
        for control in (save, rename, delete):
            control.set_sensitive(bool(current))
        updating = False

    def perform(action, *, load=False):
        nonlocal current
        try:
            action()
        except (ValueError, OSError) as exc:
            owner.show_error(_("Conversion profile"), exc)
            return False
        current = profiles.selected
        refresh()
        if load:
            apply(profiles.items.get(current, DEFAULT))
        return True

    def choose(_picker, _param):
        nonlocal current
        index = picker.get_selected()
        if updating or index >= len(names) or names[index] == current:
            return
        if names[index] is None:
            current = None
            refresh()
            apply(restored)
            return
        if not perform(lambda: profiles.select(names[index]), load=True):
            refresh()

    def edit(renaming):
        title = _("Rename profile") if renaming else _("Save as new profile")
        window, box = dialog(parent, title, "compact")
        entry = Gtk.Entry(max_length=80, text=current if renaming else "")
        accessible_label(entry, _("Profile name"))
        box.append(label(_("Profile name")))
        box.append(entry)
        problem = label("", "warning", True)
        box.append(problem)

        def submit():
            nonlocal current
            try:
                opts = profiles.items[current] if renaming else read()
                profiles.save(
                    entry.get_text(), opts, previous=current if renaming else None
                )
            except (ValueError, OSError) as exc:
                problem.set_text(str(exc))
                return
            current = profiles.selected
            refresh()
            window.close()

        finish_editor(window, box, submit, entry)

    def confirm():
        window, box = dialog(parent, _("Delete profile"), "compact")
        box.append(
            label(_("Delete the profile “{name}”?").format(name=current), wrap=True)
        )
        bar = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        box.append(bar)
        bar.append(button(_("Cancel"), lambda _: window.close()))

        def remove(_button):
            if perform(lambda: profiles.delete(current), load=True):
                window.close()

        accept = button(_("Delete profile"), remove)
        accept.add_css_class("destructive-action")
        bar.append(accept)
        owner.present_owned_dialog(window, source=parent)

    def tool(title, icon, callback):
        widget = button(title, lambda _: callback(), compact=True, icon=icon)
        widget.add_css_class("flat")
        actions.append(widget)
        return widget

    tool(_("Save as new profile"), "list-add-symbolic", lambda: edit(False))
    save = tool(
        _("Update profile"),
        "document-save-symbolic",
        lambda: perform(lambda: profiles.save(current, read(), previous=current)),
    )
    rename = tool(_("Rename profile"), "document-edit-symbolic", lambda: edit(True))
    delete = tool(_("Delete profile"), "user-trash-symbolic", confirm)
    tool(
        _("Restore defaults"),
        "edit-undo-symbolic",
        lambda: perform(lambda: profiles.select(""), load=True),
    )
    refresh()
    picker.connect("notify::selected", choose)
    return panel
