"""Native GTK toolbar progress regression.

Run with RUN_GUI_TESTS=1 under a graphical display.
SPDX-License-Identifier: GPL-3.0-or-later
"""

import os
import tempfile
import time
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch


class ToolbarProgressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("RUN_GUI_TESTS") != "1":
            raise unittest.SkipTest("Set RUN_GUI_TESTS=1 for native GTK tests")
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Adw, Gio, GLib, Gtk
        except (ImportError, ValueError) as error:
            raise unittest.SkipTest(f"GTK/libadwaita unavailable: {error}") from error
        if not Gtk.init_check():
            raise unittest.SkipTest("Native GTK requires a graphical display")
        Adw.init()
        cls.GLib, cls.Gtk = GLib, Gtk
        from malferma_libro.app import ReaderApplication, ReaderWindow
        cls.ReaderWindow = ReaderWindow
        cls.application = ReaderApplication()
        cls.application.set_flags(cls.application.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        cls.application.register(None)

    @classmethod
    def tearDownClass(cls):
        cls.application.quit()

    def setUp(self):
        from malferma_libro.storage import Library
        temporary = tempfile.TemporaryDirectory(prefix="libro-task-ui-")
        self.addCleanup(temporary.cleanup)
        library = Library(Path(temporary.name) / "library")
        library.update_settings({"interface_language": "en", "reopen_last_book": False})
        with patch("malferma_libro.app.Library", return_value=library):
            self.window = self.ReaderWindow(self.application)
        self.window.set_default_size(1100, 760)
        self.window.present()
        self.gate = Event()
        self.addCleanup(self.close_window)
        self.pump()

    def close_window(self):
        self.gate.set()
        self.window.close()
        self.pump(0.05)

    def pump(self, duration=0.15):
        deadline = time.monotonic() + duration
        context = self.GLib.MainContext.default()
        while time.monotonic() < deadline:
            while context.pending():
                context.iteration(False)
            time.sleep(0.005)

    def wait_for(self, condition, duration=4):
        deadline = time.monotonic() + duration
        while not condition() and time.monotonic() < deadline:
            self.pump(0.02)
        self.assertTrue(condition())

    def bounds(self, widget):
        valid, rect = widget.compute_bounds(self.window)
        self.assertTrue(valid)
        return rect.get_x(), rect.get_y(), rect.get_width(), rect.get_height()

    def start_operation(self, description):
        from malferma_libro.tasks import OperationToken
        token = OperationToken()

        def run():
            self.gate.wait(15)
            token.check()
        self.window.run_task(run, lambda _result: None, description, token=token)
        self.pump()
        return token

    def test_converter_keeps_progress_and_report_in_own_window(self):
        from malferma_libro.converter_batch import ConversionBatch, ConversionSource
        from test_gui_ui import descendants
        window, Gtk = self.window, self.Gtk

        def convert(*args, cancel, **kwargs):
            cancel.progress(1, 4)
            self.gate.wait(15)
            return ConversionBatch([], [("broken.txt","Read failure")], warnings=[("a","Check pages")])

        with patch("malferma_libro.converter_ui.convert_into_library", side_effect=convert):
            window.show_epub_converter()
            editor = window._converter_window
            self.assertIsNone(editor.get_transient_for())
            self.assertFalse(editor.get_modal())
            job = window.start_epub_conversion([ConversionSource(Path("broken.txt"))], None)
            task = next(t for t in window._tasks.values() if t.future is job)
            self.wait_for(lambda: task.progress.get_fraction() == .25)
            self.assertIs(task.progress.get_root(),editor)
            self.assertIs(task.row.get_first_child(), task.progress)
            job.operation_token.on_cover(0, 1, 1, bytes([10, 20, 30, 255]))
            self.wait_for(lambda: any(isinstance(v, Gtk.Picture) and v.get_mapped()
                                      and v.get_paintable() for v in descendants(task.host.get_parent())))
            self.assertFalse(window.operation_button.get_mapped())
            self.assertFalse(window.operation_popover.get_visible())
            editor.close()
            self.pump()
            self.assertFalse(job.operation_token.cancelled)
            window.show_epub_converter()
            self.assertIs(editor,window._converter_window)
            job.operation_token.progress(3, 4)
            self.wait_for(lambda: task.progress.get_fraction() == .75)
            self.gate.set()
            self.wait_for(lambda: job.done() and not editor.busy)
            self.pump()
            self.assertIs(window._converter_window,editor)
            labels = [v.get_text() for v in descendants(editor) if isinstance(v,Gtk.Label) and v.get_mapped()]
            self.assertIn("Read failure",labels)
            self.assertIn("Check pages",labels)
            editor.show_editor()
            self.assertEqual(editor.pages.get_visible_child_name(),"editor")
            editor.close()

    def test_converter_cancel_and_error_stay_local(self):
        from malferma_libro.converter_batch import ConversionSource
        window = self.window
        def convert(*args, cancel, **kwargs):
            cancel.progress(1, 3)
            self.gate.wait(15)
            cancel.check()

        sources = [ConversionSource(Path("A.txt")), ConversionSource(Path("B.txt"))]
        with patch("malferma_libro.converter_ui.convert_into_library", side_effect=convert):
            job = window.start_epub_conversion(sources,None)
            editor = window._converter_window
            task = next(t for t in window._tasks.values() if t.future is job)
            self.wait_for(lambda: task.progress.get_visible())
            task.pause_button.emit("clicked")
            self.assertTrue(job.operation_token.status(1,3)[0])
            task.cancel_button.emit("clicked")
            self.gate.set()
            self.wait_for(lambda: not editor.busy)
            self.assertTrue(job.operation_token.cancelled)
            self.assertIn("cancelled",editor.job_status.get_text())
        with patch("malferma_libro.converter_ui.convert_into_library",side_effect=OSError("disk full")):
            window.start_epub_conversion(sources,None)
            self.wait_for(lambda: not editor.busy)
            from test_gui_ui import descendants
            self.assertTrue(any(isinstance(w, self.Gtk.Label) and w.get_text() == "disk full"
                                for w in descendants(editor)))
            self.assertFalse(window.operation_button.get_mapped())
            self.assertIs(editor,window._converter_window)
            editor.close()

    def test_fill_tracks_real_progress_without_toolbar_jitter(self):
        window = self.window
        before = self.bounds(window.main_menu_button)
        slot = self.bounds(window.operation_slot)
        token = self.start_operation("Convert book")
        self.assertEqual(window.operation_activity.get_visible_child_name(), "busy")
        for percent in (0, 25, 50, 75, 100):
            token.progress(percent, 100)
            self.pump()
            self.assertEqual(window._operation_fill_key, (percent, "right"))
            self.assertEqual(window.operation_activity.get_visible_child_name(), "idle")
            self.assertIn(f"{percent}%", window.operation_button.get_tooltip_text())
            css = window._operation_fill_css.to_string()
            if percent:
                self.assertIn("linear-gradient", css)
                self.assertIn(f"{percent}%", css)
            else:
                self.assertNotIn("linear-gradient", css)
            self.assertEqual(self.bounds(window.main_menu_button), before)
            self.assertEqual(self.bounds(window.operation_slot), slot)
        window.operation_button.popup()
        self.pump()
        self.assertTrue(window.operation_popover.get_visible())
        task = next(iter(window._tasks.values()))
        self.assertEqual(task.progress.get_fraction(), 1)
        self.assertTrue(task.cancel_button.get_sensitive())
        window.operation_button.popdown()
        self.gate.set()
        self.wait_for(lambda: not window._tasks)
        self.assertEqual(window.operation_slot.get_visible_child_name(), "idle")
        self.assertEqual(window._operation_fill_key, (0, "right"))
        self.assertEqual(self.bounds(window.main_menu_button), before)

    def test_mix_unknown_and_known_totals_and_cancellation(self):
        window = self.window
        first = self.start_operation("Convert books")
        second = self.start_operation("Read data")
        first.progress(3, 4)
        self.pump()
        self.assertEqual(window._operation_fill_key, (75, "right"))
        self.assertEqual(window.operation_activity.get_visible_child_name(), "busy")
        self.assertIn("Waiting for data", window.operation_button.get_tooltip_text())
        # Different units are deliberately not summed directly.
        second.progress(250, 1000)
        self.pump()
        self.assertEqual(window._operation_fill_key, (50, "right"))
        self.assertEqual(window.operation_activity.get_visible_child_name(), "idle")
        window.cancel_task(second)
        self.pump()
        self.assertEqual(window._operation_fill_key, (75, "right"))
        # A cancelled task must no longer contribute to the total.
        window.cancel_task(first)
        self.pump()
        self.assertEqual(window._operation_fill_key, (0, "right"))
        self.assertIn("Cancellation requested", window.operation_button.get_tooltip_text())

    def test_fill_direction_follows_rtl_interface(self):
        window = self.window
        token = self.start_operation("Read data")
        previous = self.Gtk.Widget.get_default_direction()
        try:
            self.Gtk.Widget.set_default_direction(self.Gtk.TextDirection.RTL)
            token.progress(1, 4)
            self.pump()
            self.assertEqual(window._operation_fill_key, (25, "left"))
            self.assertIn("to left", window._operation_fill_css.to_string())
        finally:
            self.Gtk.Widget.set_default_direction(previous)
