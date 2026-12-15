"""Compact, cancellable background operations for the GTK application window."""

from __future__ import annotations

from concurrent.futures import CancelledError, Future
from dataclasses import dataclass, field
import logging
from threading import Lock

from gi.repository import GLib, Gtk, Pango

from .live_i18n import TranslationBindings, localized as _, localized_join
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
    cancel_button: object = None
    cancel_handler: int | None = None
    unsubscribe: list = field(default_factory=list)
    queue_lock: Lock = field(default_factory=Lock)
    ui_queued: bool = False
    cancel_announced: bool = False
    on_cancel: object = None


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
        self.operation_popover = Gtk.Popover(child=content)
        self.operation_count = Gtk.Label(max_width_chars=2, ellipsize=Pango.EllipsizeMode.END)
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
        self.utility_controls.append(self.operation_button)
        self._refresh_tasks()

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
        task.cancel_button = Gtk.Button(icon_name="process-stop-symbolic")
        self._task_bindings.bind(task.cancel_button, tooltip_text=_("Cancel operation"))
        self._bind_task_accessible_label(task.cancel_button, _("Cancel operation"))
        task.cancel_handler = task.cancel_button.connect(
            "clicked", lambda _button: self.cancel_task(task.token),
        )
        heading.append(task.cancel_button)
        task.row.append(heading)
        task.progress = Gtk.ProgressBar(visible=False)
        task.row.append(task.progress)
        task.detail = Gtk.Label(xalign=0, wrap=True, max_width_chars=38)
        task.detail.add_css_class("dim-label")
        self._task_bindings.leading_label(task.detail)
        self._task_bindings.bind(task.detail, label=_("Waiting for data…"))
        task.row.append(task.detail)
        self.operation_rows.append(task.row)

    def _refresh_tasks(self):
        self._busy_count = sum(not task.token.cancelled for task in self._tasks.values())
        if self._busy_count:
            self.spinner.start()
        else:
            self.spinner.stop()
        if hasattr(self, "operation_activity"):
            self.operation_activity.set_visible_child_name("busy" if self._busy_count else "idle")
        self.operation_count.set_text(str(len(self._tasks)))
        self.operation_button.set_sensitive(bool(self._tasks))
        self.operation_button.set_visible(bool(self._tasks))

    def _update_task_row(self, task):
        if task.token.cancelled:
            task.spinner.stop()
            task.progress.set_visible(False)
            task.cancel_button.set_sensitive(False)
            self._task_bindings.bind(task.detail, label=_("Cancellation requested"))
            if not task.cancel_announced:
                task.cancel_announced = True
                self.set_status(_("Action cancelled: {action}. Changes already made are preserved.").format(action=task.description))
                if task.on_cancel is not None:
                    try:
                        task.on_cancel()
                    except Exception:
                        LOG.exception("Could not apply cancellation UI state")
        else:
            done, total = task.token.progress_value
            determinate = total is not None and total > 0
            task.progress.set_visible(determinate)
            if determinate:
                task.spinner.stop()
                fraction = max(0, min(1, done / total))
                task.progress.set_fraction(fraction)
                self._task_bindings.bind(task.detail, label=_("Completed: {percent}%").format(percent=round(fraction * 100)))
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
            self.operation_rows.remove(task.row)
        task.row = task.spinner = task.progress = task.detail = task.cancel_button = None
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
                 completion_priority=GLib.PRIORITY_DEFAULT_IDLE):
        token = token if token is not None else OperationToken()
        self._task_serial += 1
        task = _Task(self._task_serial, description, token, on_cancel=on_cancel)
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
