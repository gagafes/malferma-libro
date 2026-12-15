import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZipFile

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GLib

from malferma_libro.app import ReaderWindow
from malferma_libro.books import load_book
from malferma_libro.storage import Library
from malferma_libro.tray import ReaderTray, MENU


class ReaderTests(unittest.TestCase):
    def test_epub_note_outside_spine_and_external_link(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, "book.epub")
            with ZipFile(path, "w") as archive:
                archive.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="p/book.opf"/></rootfiles></container>')
                archive.writestr("p/book.opf", """<package><metadata><title>Test</title></metadata>
                <manifest><item id="c" href="chapter.xhtml" media-type="application/xhtml+xml"/>
                <item id="n" href="notes.xhtml" media-type="application/xhtml+xml"/></manifest>
                <spine><itemref idref="c"/><itemref idref="n" linear="no"/></spine></package>""")
                archive.writestr("p/chapter.xhtml", """<html xmlns:epub="http://www.idpf.org/2007/ops"><body>
                <p>Text <a id="ref" epub:type="noteref" href="notes.xhtml#n">[1]</a>
                <a epub:type="noteref" href="https://example.org/#n">[2]</a></p></body></html>""")
                archive.writestr("p/notes.xhtml", """<html xmlns:epub="http://www.idpf.org/2007/ops"><body>
                <aside epub:type="footnote" id="n"><p>Target note.</p>
                <p><a href="chapter.xhtml#ref">Вернуться</a></p></aside><p>Unrelated text.</p>
                </body></html>""")
            book = load_book(path)
            self.assertEqual(len(book.chapters), 1)
            chapter = book.chapters[0]
            note, = chapter.footnotes
            self.assertEqual(chapter.text[note.start:note.end], "[1]")
            self.assertEqual(note.text, "Target note.")

    def test_speed_changes_apply_once(self):
        window = SimpleNamespace(_syncing_preferences=False, _speech_rate_source=0,
                                 speech_rate=Mock(), library=SimpleNamespace(settings={"speech_rate": 180}),
                                 save_settings=Mock(return_value=True), apply_narration_options=Mock())
        window.speech_rate.get_value.return_value = 120
        window.flush_speech_rate_change = lambda: ReaderWindow.flush_speech_rate_change(window)
        with patch.object(GLib, "timeout_add", side_effect=[41, 42, 43]), patch.object(GLib, "source_remove") as remove:
            for _ in range(3):
                ReaderWindow.queue_speech_rate_change(window)
            window.save_settings.assert_not_called()
            self.assertFalse(window.flush_speech_rate_change())
            self.assertFalse(window.flush_speech_rate_change())
            self.assertEqual([call.args[0] for call in remove.call_args_list], [41, 42, 43])
        window.save_settings.assert_called_once_with({"speech_rate": 216})
        window.apply_narration_options.assert_called_once_with()

    def test_tray_menu_actions(self):
        window = Mock()
        window.get_application.return_value.get_dbus_connection.return_value = None
        tray = ReaderTray(window, "Reader", "icon", "Open", "Quit")
        invocation = Mock()
        tray.method(None, None, None, MENU, "GetLayout", GLib.Variant("(iias)", (0, 1, [])), invocation)
        revision, (_root, _props, children) = invocation.return_value.call_args.args[0].unpack()
        self.assertEqual(revision, 1)
        self.assertEqual([child[1]["label"] for child in children], ["Open", "Quit"])
        for item, action in [(1, window.present), (2, window.exit_from_tray)]:
            parameters = GLib.Variant("(isvu)", (item, "clicked", GLib.Variant("s", ""), 0))
            tray.method(None, None, None, MENU, "Event", parameters, invocation)
            action.assert_called_once_with()

    def test_old_library_tray_is_opt_in(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            library = Library(root)
            self.assertFalse(library.settings["close_to_tray"])
            library.update_settings({"close_to_tray": True})
            self.assertTrue(Library(root).settings["close_to_tray"])


if __name__ == "__main__":
    unittest.main()
