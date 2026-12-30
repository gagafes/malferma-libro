"""Compact, cancellable background operations for the GTK application window."""

from __future__ import annotations

from concurrent.futures import CancelledError, Future
from dataclasses import dataclass, field
import logging
from threading import Lock

from gi.repository import GLib, Gtk, Pango

from .live_i18n import TranslationBindings, localized as _, localized_join
from .dialog_ui import style_dialog
from .converter_batch import BatchToken
from .tasks import OperationToken, TaskCancelled, error_category
from .books import BookError
from .native_process import native_process_cancellation


LOG = logging.getLogger(__name__)


@dataclass
class _Task:
    identifier: int
    description: str
    token: OperationToken
    future: Future | None = None
    row: object = None
    spinner: object = None
    progress: object = None
    detail: object = None
    pause_button: object = None
    cancel_button: object = None
    cancel_handler: int | None = None
    unsubscribe: list = field(default_factory=list)
    queue_lock: Lock = field(default_factory=Lock)
    ui_queued: bool = False
    cancel_announced: bool = False
    on_cancel: object = None
    host: object = None


class TaskMixin:
    def init_tasks(self):
        self._tasks = {}
        self._task_serial = 0
        self._tasks_closed = False
        self._busy_count = 0
        self._task_bindings = TranslationBindings()
        self.operation_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                          margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        title = Gtk.Label(xalign=0)
        title.add_css_class("heading")
        self._task_bindings.leading_label(title)
        self._task_bindings.bind(title, label=_("Background operations"))
        content.append(title)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                   propagate_natural_height=True, max_content_height=320,
                                   min_content_width=260)
        scroll.set_child(self.operation_rows)
        content.append(scroll)
        # Automatic progress has no pointer grab after the editor closes.
        # Like the speed panel, it must work without a Wayland input serial.
        self.operation_popover = Gtk.Popover(has_arrow=False, child=content, autohide=False)
        outside = Gtk.GestureClick(button=0, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        outside.connect("pressed", self.dismiss_operations_outside)
        self.add_controller(outside)
        self.operation_count = Gtk.Label(width_chars=2, max_width_chars=2,
                                         ellipsize=Pango.EllipsizeMode.END)
        self.operation_count.add_css_class("header-operation-count")
        icon = Gtk.Image.new_from_icon_name("view-list-symbolic")
        self.operation_activity = Gtk.Stack()
        self.operation_activity.add_css_class("header-operation-activity")
        self.operation_activity.add_named(icon, "idle")
        self.operation_activity.add_named(self.spinner, "busy")
        button_content = Gtk.Box(spacing=1)
        button_content.append(self.operation_activity)
        button_content.append(self.operation_count)
        self.operation_button = Gtk.MenuButton(child=button_content)
        self.operation_button.set_popover(self.operation_popover)
        self._task_bindings.bind(self.operation_button, tooltip_text=_("Background operations"))
        self._bind_task_accessible_label(self.operation_button, _("Background operations"))
        # Paint the native toggle button's background, not its contents. A
        # widget-local provider cannot recolor other toolbar/menu buttons, and
        # changing a gradient never changes the button's measured size.
        self._operation_fill_css = Gtk.CssProvider()
        self.operation_button.get_first_child().get_style_context().add_provider(
            self._operation_fill_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1,
        )
        self._operation_fill_key = None
        self.operation_button.connect("direction-changed", lambda *_args: self._refresh_tasks())
        # Reserve the task button's allocation even when there are no tasks.
        # A page render must not move any neighbouring header button. The
        # homogeneous stack measures both children but maps only the active one.
        self.operation_slot = Gtk.Stack(hhomogeneous=True, vhomogeneous=True)
        self.operation_slot.add_named(Gtk.Box(), "idle")
        self.operation_slot.add_named(self.operation_button, "active")
        self.utility_controls.append(self.operation_slot)
        self._refresh_tasks()

    def dismiss_operations_outside(self, gesture, _presses, x, y):
        if not self.operation_popover.get_mapped():
            return
        event = gesture.get_current_event()
        if event is None or event.get_surface() != self.get_surface():
            return
        target = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        if target is self.operation_button or (target is not None and target.is_ancestor(self.operation_button)):
            return
        self.operation_button.popdown()

    def refresh_task_translations(self):
        self._task_bindings.refresh(rtl=self.get_direction() == Gtk.TextDirection.RTL)

    def _bind_task_accessible_label(self, widget, text):
        self._task_bindings.bind_value(
            widget, "accessible-label", text,
            lambda item, value: item.update_property([Gtk.AccessibleProperty.LABEL], [value]),
        )

    def _create_task_row(self, task):
        task.row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        heading = Gtk.Box(spacing=8)
        task.spinner = Gtk.Spinner()
        task.spinner.start()
        heading.append(task.spinner)
        title = Gtk.Label(xalign=0, hexpand=True, wrap=True, max_width_chars=32,
                          ellipsize=Pango.EllipsizeMode.END)
        self._task_bindings.leading_label(title)
        self._task_bindings.bind(title, label=task.description)
        heading.append(title)
        if isinstance(task.token, BatchToken):
            task.pause_button = Gtk.Button(icon_name="media-playback-pause-symbolic")
            self._task_bindings.bind(task.pause_button, tooltip_text=_("Pause"))
            self._bind_task_accessible_label(task.pause_button, _("Pause"))
            def toggle(_button):
                task.token.toggle_pause()
                self._update_task_row(task)
            handler = task.pause_button.connect("clicked", toggle)
            task.unsubscribe.append(lambda: task.pause_button.disconnect(handler))
            heading.append(task.pause_button)
        task.cancel_button = Gtk.Button(icon_name="process-stop-symbolic")
        self._task_bindings.bind(task.cancel_button, tooltip_text=_("Cancel operation"))
        self._bind_task_accessible_label(task.cancel_button, _("Cancel operation"))
        task.cancel_handler = task.cancel_button.connect(
            "clicked", lambda _button: self.cancel_task(task.token),
        )
        heading.append(task.cancel_button)
        task.row.append(heading)
        task.progress = Gtk.ProgressBar(visible=False)
        if getattr(task.host, "bar_first", False):
            task.row.prepend(task.progress)
        else:
            task.row.append(task.progress)
        task.detail = Gtk.Label(xalign=0, wrap=True, max_width_chars=38)
        task.detail.add_css_class("dim-label")
        self._task_bindings.leading_label(task.detail)
        self._task_bindings.bind(task.detail, label=_("Waiting for data…"))
        task.row.append(task.detail)
        (self.operation_rows if task.host is None else task.host).append(task.row)

    def _refresh_tasks(self):
        visible = [task for task in self._tasks.values() if task.host is None]
        active = [task.token for task in visible if not task.token.cancelled]
        self._busy_count = len(active)
        # Work units may be bytes, pages or books, so aggregate normalized
        # completion fractions, not raw totals. Unknown totals stay indeterminate.
        fractions = []
        for token in active:
            done, total = token.progress_value
            if total is not None and total > 0:
                fractions.append(max(0, min(1, done / total)))
        indeterminate = len(fractions) < len(active)
        percent = round(100 * sum(fractions) / len(fractions)) if fractions else 0
        if indeterminate:
            self.spinner.start()
        else:
            self.spinner.stop()
        self.operation_activity.set_visible_child_name("busy" if indeterminate else "idle")
        self._refresh_operation_fill(percent)
        details = []
        if fractions:
            details.append(_("Completed: {percent}%").format(percent=percent))
        if indeterminate:
            details.append(_("Waiting for data…"))
        if visible and not active:
            details.append(_("Cancellation requested"))
        tooltip = localized_join("\n", (_("Background operations"), *details))
        self._task_bindings.bind(self.operation_button, tooltip_text=tooltip)
        self._task_bindings.bind_value(
            self.operation_button, "accessible-description", localized_join("\n", details),
            lambda item, value: item.update_property([Gtk.AccessibleProperty.DESCRIPTION], [value]),
        )
        self.operation_count.set_text(str(len(visible)))
        has_tasks = bool(visible)
        self.operation_button.set_sensitive(has_tasks)
        if not has_tasks:
            self.operation_popover.popdown()
        self.operation_slot.set_visible_child_name("active" if has_tasks else "idle")

    def _refresh_operation_fill(self, percent):
        direction = "left" if Gtk.Widget.get_direction(self.operation_button) == Gtk.TextDirection.RTL else "right"
        key = (percent, direction)
        if self._operation_fill_key == key:
            return
        self._operation_fill_key = key
        css = ""
        if percent:
            accent = "alpha(@accent_bg_color, 0.38)"
            css = (
                f"button {{ background-image: linear-gradient(to {direction}, "
                f"{accent} 0%, {accent} {percent}%, transparent {percent}%, transparent 100%); }}"
            )
        self._operation_fill_css.load_from_data(css.encode())

    def _update_task_row(self, task):
        if task.token.cancelled:
            task.spinner.stop()
            task.progress.set_visible(False)
            task.cancel_button.set_sensitive(False)
            if task.pause_button is not None:
                task.pause_button.set_sensitive(False)
            self._task_bindings.bind(task.detail, label=_("Cancellation requested"))
            if not task.cancel_announced:
                task.cancel_announced = True
                if task.host is None:
                    self.set_status(_("Action cancelled: {action}. Changes already made are preserved.").format(action=task.description))
                if task.on_cancel is not None:
                    try:
                        task.on_cancel()
                    except Exception:
                        LOG.exception("Could not apply cancellation UI state")
        else:
            done, total = task.token.progress_value
            if task.host is not None and hasattr(task.host, "progress_changed"):
                task.host.progress_changed(done, total)
            determinate = total is not None and total > 0
            task.progress.set_visible(determinate)
            if determinate:
                task.spinner.stop()
                fraction = max(0, min(1, done / total))
                task.progress.set_fraction(fraction)
                percent = round(fraction * 100)
                if task.pause_button is not None and done < total:
                    percent = min(99, percent)
                detail = _("Completed: {percent}%").format(percent=percent)
                if task.pause_button is not None:
                    requested, waiting, finished, remaining = task.token.status(done, total)
                    task.pause_button.set_sensitive(requested or finished + 1 < total)
                    action = _("Resume") if requested else _("Pause")
                    task.pause_button.set_icon_name("media-playback-start-symbolic" if requested
                                                    else "media-playback-pause-symbolic")
                    self._task_bindings.bind(task.pause_button, tooltip_text=action)
                    self._bind_task_accessible_label(task.pause_button, action)
                    detail = f"{finished} / {total} · " + detail
                    if requested:
                        detail += " · " + (_("Paused") if waiting else _("Pausing after this book"))
                    elif remaining:
                        hours, seconds = divmod(remaining, 3600)
                        minutes, seconds = divmod(seconds, 60)
                        detail += " · " + _("About {time} left").format(time=f"{hours:02}:{minutes:02}:{seconds:02}")
                self._task_bindings.bind(task.detail, label=detail)
            else:
                task.spinner.start()
                self._task_bindings.bind(task.detail, label=_("Waiting for data…"))
        self._refresh_tasks()

    def _queue_task_update(self, task):
        if self._tasks_closed:
            return
        with task.queue_lock:
            if task.ui_queued:
                return
            task.ui_queued = True
        def update():
            with task.queue_lock:
                task.ui_queued = False
            if not self._tasks_closed and self._tasks.get(task.identifier) is task:
                self._update_task_row(task)
            return GLib.SOURCE_REMOVE
        GLib.idle_add(update)

    def cancel_task(self, operation):
        token = getattr(operation, "operation_token", operation)
        for task in tuple(self._tasks.values()):
            if task.token is token:
                token.cancel()
                if task.future is not None:
                    task.future.cancel()
                self._update_task_row(task)
                return True
        return False

    def _detach_task(self, task):
        # Break the GTK button -> task -> widget cycle and release the result
        # and cancellation closures, which may own a page image or whole book.
        future, task.future = task.future, None
        task.on_cancel = None
        for unsubscribe in task.unsubscribe:
            unsubscribe()
        task.unsubscribe.clear()
        if task.cancel_handler is not None:
            task.cancel_button.disconnect(task.cancel_handler)
            task.cancel_handler = None
        if task.row is not None:
            task.spinner.stop()
            parent = task.row.get_parent()
            if parent is not None:
                parent.remove(task.row)
            task.host = None
        task.row = task.spinner = task.progress = task.detail = task.pause_button = task.cancel_button = None
        return future

    def _remove_task(self, task):
        self._tasks.pop(task.identifier, None)
        self._detach_task(task)
        self._refresh_tasks()

    def _show_task_error(self, description, error, retry=None, *, alternatives=()):
        if self._closing or self._tasks_closed:
            return
        category = error_category(error)
        if category == "missing":
            instruction = _("File not found. Choose the book again or check whether the drive is available.")
        elif category == "permission":
            instruction = _("Access denied. Check file permissions or choose another folder.")
        elif category == "network":
            instruction = _("Could not retrieve data. Check the connection and catalog address, then try again.")
        else:
            instruction = _("Check access to the file or folder and try again.")
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, destroy_with_parent=True,
                                   message_type=Gtk.MessageType.ERROR, buttons=Gtk.ButtonsType.NONE)
        style_dialog(dialog, "compact")
        self._task_bindings.bind(dialog, text=description,
                                 secondary_text=localized_join("\n\n", (str(error), instruction)))
        self._task_bindings.bind(dialog.add_button(str(_("Close")), Gtk.ResponseType.CLOSE), label=_("Close"))
        if retry is not None:
            self._task_bindings.bind(dialog.add_button(str(_("Retry")), Gtk.ResponseType.APPLY), label=_("Retry"))
        format_choice = None
        if alternatives:
            from .app import accessible_label

            alternatives = tuple(alternatives)
            format_choice = Gtk.DropDown.new_from_strings([name for name, _action in alternatives])
            format_choice.set_margin_start(18)
            format_choice.set_margin_end(18)
            format_choice.set_margin_bottom(12)
            format_choice.set_selected(0)
            accessible_label(format_choice, _("File format"))
            dialog.get_content_area().append(format_choice)
            action = _("Try another format")
            self._task_bindings.bind(dialog.add_button(str(action), Gtk.ResponseType.YES), label=action)
        choose_file = (not alternatives and (category in {"missing", "permission"} or isinstance(error, BookError))
                       and callable(getattr(self, "choose_files", None)))
        if choose_file:
            self._task_bindings.bind(dialog.add_button(str(_("Choose a book…")), Gtk.ResponseType.ACCEPT), label=_("Choose a book…"))
        def response(item, answer):
            selected = format_choice.get_selected() if format_choice is not None else -1
            item.destroy()
            if self._closing or self._tasks_closed:
                return
            if answer == Gtk.ResponseType.APPLY and retry is not None:
                retry()
            elif answer == Gtk.ResponseType.YES and 0 <= selected < len(alternatives):
                alternatives[selected][1]()
            elif answer == Gtk.ResponseType.ACCEPT and choose_file:
                self.choose_files()
        dialog.connect("response", response)
        self.set_status(description)
        dialog.present()

    def run_task(self, operation, done, description, relevant=None, on_stale=None, on_error=None,
                 *, retry=None, token=None, on_cancel=None, executor=None,
                 completion_priority=GLib.PRIORITY_DEFAULT_IDLE, task_box=None):
        token = token if token is not None else OperationToken()
        self._task_serial += 1
        task = _Task(self._task_serial, description, token, on_cancel=on_cancel, host=task_box)
        if self._tasks_closed or self._closing:
            token.cancel()
            future = Future()
            future.operation_token = token
            future.cancel()
            return future
        self._tasks[task.identifier] = task
        self._create_task_row(task)
        task.unsubscribe.append(token.add_progress_callback(lambda *_progress: self._queue_task_update(task)))
        task.unsubscribe.append(token.add_cancel_callback(lambda: self._queue_task_update(task)))
        self._refresh_tasks()
        if task_box is None:
            self.set_status(description, announce=False)
        def work():
            token.check()
            with native_process_cancellation(token):
                return operation()
        try:
            future = (executor if executor is not None else self.executor).submit(work)
        except Exception as error:
            future = Future()
            future.set_exception(error)
        task.future = future
        future.operation_token = token

        def finish(completed):
            def deliver():
                result, error = None, None
                try:
                    result = completed.result()
                except Exception as failure:
                    error = failure
                if self._tasks_closed or self._closing:
                    return GLib.SOURCE_REMOVE
                cancelled = token.cancelled or isinstance(error, (TaskCancelled, CancelledError))
                if cancelled:
                    token.cancel()
                    self._update_task_row(task)
                self._remove_task(task)
                try:
                    stale = relevant is not None and not relevant()
                    if cancelled or stale:
                        # Imports can commit before cancellation is observed.
                        # Refresh those changes, without opening a stale book.
                        if on_stale is not None:
                            on_stale()
                    elif error is not None:
                        # A handler that presents its own recovery UI can
                        # explicitly suppress the generic dialog.
                        if on_error is None or on_error(error) is not True:
                            self._show_task_error(description, error, retry)
                    else:
                        done(result)
                except Exception as failure:
                    LOG.exception("Could not apply background-operation result")
                    self._show_task_error(description, failure, retry)
                return GLib.SOURCE_REMOVE
            GLib.idle_add(deliver, priority=completion_priority)

        future.add_done_callback(finish)
        return future

    def close_tasks(self):
        self._tasks_closed = True
        for task in tuple(self._tasks.values()):
            future = self._detach_task(task)
            task.token.cancel()
            if future is not None:
                future.cancel()
        self._tasks.clear()
        self._busy_count = 0
        self.spinner.stop()
        self.operation_popover.popdown()
        self.operation_button.set_sensitive(False)
