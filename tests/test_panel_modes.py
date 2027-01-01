"""Reader toolbar state and GTK styling independent of a window server."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

from malferma_libro.appearance import QUICK_THEMES, theme_settings
from malferma_libro.storage import Library, _normalize_settings


class PanelPreferencesTests(unittest.TestCase):
    def test_quick_modes_never_overwrite_user_colors(self):
        custom = {"theme": "sepia", "interface_theme": "dark", "reader_page_color": "#abcabc",
                  "reader_texture": "canvas", "reader_surround_color": "#345678", "brightness": 0.6,
                  "reader_heading_color": "#556677", "page_contrast": 80}
        with TemporaryDirectory() as tmp:
            lib = Library(Path(tmp))
            lib.update_settings(custom)
            for mode in ("light", "dark", "default", "user"):
                lib.update_settings({"quick_theme": mode})
                saved = Library(lib.root).settings
                self.assertEqual({key: saved[key] for key in custom}, custom)
                view = theme_settings(saved)
                self.assertEqual(view["reader_surround_color"], custom["reader_surround_color"])
                if mode == "user":
                    self.assertEqual(view, saved)
                else:
                    self.assertEqual(view["theme"], mode)
                    self.assertEqual(view["interface_theme"], "system" if mode == "default" else mode)
                    self.assertEqual(view["reader_texture"], "none")
                    self.assertFalse(view["reader_page_color"])
            self.assertEqual(_normalize_settings({"quick_theme": []})["quick_theme"], "user")

    def test_panel_keys_are_independent(self):
        keys = ["appearance", "converter", "auto_scroll", "notes", "note_previous", "note_next",
                "link_back", "link_forward", "accessibility"]
        settings = _normalize_settings({"hidden_reader_elements": [*keys, "invalid"]})
        self.assertCountEqual(settings["hidden_reader_elements"], keys)


class ToolbarLogicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            gi.require_version("Gdk", "4.0")
            from gi.repository import Gtk

            from malferma_libro.app import ReaderWindow
        except (ValueError, ImportError) as error:
            raise unittest.SkipTest(str(error)) from error
        cls.Window = ReaderWindow
        cls.Gtk = Gtk

    def test_css_for_all_modes_and_bar_sizes(self):
        w = MagicMock(_closing=False, record=None, css=self.Gtk.CssProvider())
        errors = []
        w.css.connect("parsing-error", lambda _p, _s, error: errors.append(str(error)))
        w.is_paged.return_value = False
        w.style_manager.get_high_contrast.return_value = False
        w.panel_button_sizes.side_effect = lambda: self.Window.panel_button_sizes(w)
        for mode in QUICK_THEMES:
            for top, bottom in ((18, 20), (32, 36), (80, 80)):
                w._compact_header = top == 18
                w.library.settings = _normalize_settings({"quick_theme": mode, "reader_texture": "canvas",
                                                        "reader_header_height": top, "reader_footer_height": bottom})
                w._resolved_reader_theme.return_value = theme_settings(w.library.settings)["theme"]
                w.style_manager.get_dark.return_value = mode == "dark"
                self.Window.refresh_reader_style(w)
        self.assertEqual(errors, [])

    def test_footnote_stays_on_triggering_page(self):
        from malferma_libro.books import Footnote

        w = Mock(chapter_index=0, _restoring=False)
        w.is_paged.return_value = False
        w.buffer = self.Gtk.TextBuffer()
        w.buffer.set_text("Text[1]")
        w.footnote_tag = w.buffer.create_tag("footnote")
        w.buffer.apply_tag(w.footnote_tag, w.buffer.get_iter_at_offset(4), w.buffer.get_end_iter())
        w.reader_text_offset.side_effect = lambda it: it.get_offset()
        w.book.chapters = [SimpleNamespace(footnotes=[Footnote(4, 7, "Note")])]
        w.show_footnote_at.side_effect = lambda it, view: self.Window.show_footnote_at(w, it, view)
        for view in (w.text_view, w.right_column):
            gesture = Mock()
            gesture.get_widget.return_value = view
            it = w.buffer.get_iter_at_offset(5)
            w.link_iterator.return_value = it
            self.Window.footnote_clicked(w, gesture, 1, 25, 30)
            w.popup_footnote.assert_called_once_with(view, it, "Note")
            w.popup_footnote.reset_mock()
        w.buffer.select_range(w.buffer.get_start_iter(), w.buffer.get_end_iter())
        self.Window.footnote_clicked(w, gesture, 1, 25, 30)
        w.popup_footnote.assert_not_called()
        w.jump_to_link.assert_not_called()
        w.display_chapter.assert_not_called()

    def test_popup_pauses_motion_and_escape_dismisses(self):
        from gi.repository import Gdk

        w = Mock()
        clock = Mock()
        self.Window.advance_auto_scroll(w, None, clock)
        w.reset_auto_scroll_motion.assert_called_once()
        clock.get_frame_time.assert_not_called()
        self.assertTrue(self.Window.on_key(w, None, Gdk.KEY_Escape, 0, 0))
        w.note_popup.popdown.assert_called_once()

    def test_notes_follow_cursor_then_restart_at_new_position(self):
        w = Mock(_restoring=False, chapter_index=0, _note_cursor=None)
        w.is_paged.return_value = False
        w.visible_offset.return_value = 0
        notes = [SimpleNamespace(start=i, end=i+1, text=str(i)) for i in (10, 40, 100)]
        w.book.chapters = [SimpleNamespace(footnotes=notes)]
        for direction, expected in (("following", "10"), ("following", "40"), ("previous", "10")):
            self.Window.browse_notes(w, **{direction: True})
            self.assertEqual(w.show_footnote.call_args.args[0], expected)
        w.visible_offset.return_value = 80
        self.Window.browse_notes(w)
        self.assertEqual(w.show_footnote.call_args.args[0], "100")

    def test_shortcut_cycles_five_modes_at_same_offset(self):
        w = Mock()
        w.library.settings = _normalize_settings({"quick_theme": "light"})
        w.current_offset.return_value = 73
        w.save_settings.side_effect = lambda changes: w.library.settings.update(changes) or True
        w.select_theme.side_effect = lambda mode: self.Window.select_theme(w, mode)
        for expected in ("evening", "dark", "user", "default", "light"):
            self.Window.toggle_day_night(w)
            self.assertEqual(w.library.settings["quick_theme"], expected)
            w.restore_position.assert_called_with(73)

    def test_save_errors_do_not_interrupt_close(self):
        w = MagicMock(_closing=False, _save_source=None, _progress_future=None, _last_page="reader", record={"id": "removed"},
                      _document_ready=False)
        w.library.save.side_effect = ValueError("unsupported schema")
        self.Window.safe_save(w)
        w.show_error.assert_called_once()
        for error in (KeyError("removed"), ValueError("unsupported schema"), OSError("disk")):
            w.show_error.reset_mock()
            w.library.update_reading_progress.side_effect = error
            self.assertFalse(self.Window.save_progress(w))
            w.show_error.assert_called_once()

    def progress_window(self):
        w = MagicMock(_closing=False, _save_source=None, _progress_future=None, _last_page="reader",
                      record={"id": "a"}, _document_ready=False, chapter_index=3)
        w.is_paged.return_value = False
        w.current_offset.return_value = 10
        w._reading_progress_index.percent.return_value = 12
        w._finish_progress_save.side_effect = lambda future: self.Window._finish_progress_save(w, future)
        w.save_progress.side_effect = lambda **kw: self.Window.save_progress(w, **kw)
        return w

    def test_slow_save_does_not_block_or_queue_stale_positions(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event, get_ident

        w = self.progress_window()
        entered, release = Event(), Event()
        saved = []
        ui_thread = get_ident()

        def write(book, chapter, offset, percent, **options):
            if not saved:
                entered.set()
                if not release.wait(5):
                    raise AssertionError("UI was blocked while saving")
            saved.append((book, offset, get_ident()))

        w.library.update_reading_progress.side_effect = write
        with ThreadPoolExecutor(1) as w.executor:
            try:
                self.Window._auto_save_progress(w)
                self.assertTrue(entered.wait(2))
                pending = w._progress_future
                w.current_offset.return_value = 20
                self.Window._auto_save_progress(w)
                w.queue_progress_save.assert_called_once()
                self.assertIs(w._progress_future, pending)
            finally:
                release.set()
            w.current_offset.return_value = 30
            w.save_progress()
            self.assertIsNone(w._progress_future)
            self.assertEqual([(key, pos) for key, pos, _ in saved], [("a", 10), ("a", 30)])
            self.assertNotEqual(saved[0][2], ui_thread)
            self.Window._finish_progress_save(w, pending)
            w.show_error.assert_not_called()

    def test_pending_autosave_is_superseded_on_close(self):
        from concurrent.futures import Future

        w = self.progress_window()
        queued = w.executor.submit.return_value = Future()
        self.Window._auto_save_progress(w)
        w.current_offset.return_value = 40
        w.save_progress()
        self.assertTrue(queued.cancelled())
        w.library.update_reading_progress.assert_called_once_with("a", 3, 40, 12, scan_half=None, continuous=None,
                                                               history={"past": (), "future": ()})
        self.Window._finish_progress_save(w, queued)
        w.show_error.assert_not_called()

    def test_background_save_error_reported_once_and_retry_possible(self):
        from concurrent.futures import Future

        w = self.progress_window()
        failed = w.executor.submit.return_value = Future()
        self.Window._auto_save_progress(w)
        failed.set_exception(OSError("disk full"))
        self.Window._finish_progress_save(w, failed)
        self.Window._finish_progress_save(w, failed)
        w.show_error.assert_called_once()
        w.save_progress()
        w.library.update_reading_progress.assert_called_once()

    def test_continuous_scroll_keeps_a_periodic_checkpoint(self):
        from unittest.mock import patch

        w = self.progress_window()
        with patch("malferma_libro.app.GLib") as glib:
            glib.timeout_add.return_value = 5
            glib.get_monotonic_time.side_effect = [0, 100_000, 9_200_000, 9_400_000, 9_800_000]
            for _ in range(5):
                self.Window.queue_progress_save(w)
            self.assertEqual(glib.timeout_add.call_count, 3)
            self.assertEqual(glib.source_remove.call_count, 2)
            self.assertEqual(w._save_source, 5)
