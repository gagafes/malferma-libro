"""OPDS failure and explicit alternative through native GTK controls."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
from threading import Event, Thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from test_gui_ui import descendants


class CatalogAlternativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("RUN_GUI_TESTS") != "1":
            raise unittest.SkipTest("Set RUN_GUI_TESTS=1 to exercise native GTK")
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Adw, GLib, Gtk
        except (ImportError, ValueError) as error:
            raise unittest.SkipTest(f"Native GTK unavailable: {error}") from error
        if not Gtk.init_check():
            raise unittest.SkipTest("Native GTK requires a graphical display")
        Adw.init()
        cls.Gtk, cls.GLib = Gtk, GLib

    def setUp(self):
        from malferma_libro.app import ReaderApplication, ReaderWindow
        from malferma_libro.storage import Library
        self.application = ReaderApplication()
        self.application.register(None)
        profile = tempfile.TemporaryDirectory()
        self.addCleanup(profile.cleanup)
        self.library = Library(Path(profile.name) / "library")
        with patch("malferma_libro.app.Library", return_value=self.library):
            self.window = ReaderWindow(self.application)
        self.addCleanup(self.application.quit)
        self.addCleanup(self.window.close)
        self.window.present()
        with patch.object(self.window, "restore_catalog"):
            self.window.navigate_section("catalogs")

    def wait_for(self, predicate, timeout=6):
        end = monotonic() + timeout
        context = self.GLib.MainContext.default()
        while monotonic() < end:
            while context.pending():
                context.iteration(False)
            if result := predicate():
                return result
            sleep(0.01)
        self.fail("Native GTK condition not reached")

    def button(self, container, text):
        return next((widget for widget in descendants(container)
                     if isinstance(widget, self.Gtk.Button) and any(
                         isinstance(child, self.Gtk.Label) and child.get_text() == text
                         for child in descendants(widget))), None)

    def dialog(self):
        return next((widget for widget in self.Gtk.Window.list_toplevels()
                     if isinstance(widget, self.Gtk.MessageDialog)
                     and widget.get_transient_for() is self.window and widget.get_visible()), None)

    def publication(self, *, block=False, single_format=False):
        from malferma_libro.opds import Acquisition, CatalogEntry, CatalogPage

        calls = []
        arrived, release = Event(), Event()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(handler):
                calls.append(handler.path)
                if handler.path == "/wrong.epub":
                    arrived.set()
                    if block:
                        release.wait(5)
                    kind, body = "text/html", b"<html>not an ebook</html>"
                else:
                    kind, body = "text/plain", b"The alternate download is the book."
                handler.send_response(200)
                handler.send_header("Content-Type", kind)
                handler.send_header("Content-Length", str(len(body)))
                handler.end_headers()
                try:
                    handler.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        fixture = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(fixture.server_close)
        self.addCleanup(fixture.shutdown)
        self.addCleanup(release.set)
        Thread(target=fixture.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{fixture.server_port}"
        downloads = [Acquisition(base + "/wrong.epub", "application/epub+zip", "EPUB")]
        if not single_format:
            downloads += [Acquisition(base + "/mirror.epub", "application/epub+zip", "EPUB mirror"),
                          Acquisition(base + "/good.txt", "text/plain", "TXT")]
        self.window.render_catalog(CatalogPage("Catalog", [
            CatalogEntry("Fixture publication", "", "", None, downloads),
        ], None, None))
        return calls, arrived, release

    def test_bad_epub_requires_explicit_choice_and_reads_the_selected_format(self):
        calls, __, _ = self.publication()
        self.button(self.window.catalog_list, "Download and read").emit("clicked")
        dialog = self.wait_for(self.dialog)
        self.assertIn("does not match the book format", dialog.get_property("secondary-text"))
        self.assertEqual(calls, ["/wrong.epub"])
        self.assertFalse(self.library.books)
        self.assertIsNotNone(self.button(dialog, "Retry"))
        alternate = next((child for child in descendants(dialog) if isinstance(child, self.Gtk.DropDown)), None)
        self.assertIsNotNone(alternate)
        self.assertEqual(alternate.get_model().get_n_items(), 1)
        self.assertEqual(alternate.get_model().get_string(0), "TXT")
        self.button(dialog, "Try another format").emit("clicked")
        self.wait_for(lambda: self.window.stack.get_visible_child_name() == "reader")
        self.assertEqual(calls, ["/wrong.epub", "/good.txt"])
        self.assertIn("alternate download is the book", self.window.book.chapters[0].text)

    def test_retry_uses_the_original_format_and_alternate_add_does_not_open(self):
        calls, __, _ = self.publication()
        self.button(self.window.catalog_list, "Add to My Books").emit("clicked")
        self.button(self.wait_for(self.dialog), "Retry").emit("clicked")
        self.wait_for(lambda: len(calls) == 2)
        self.button(self.wait_for(self.dialog), "Try another format").emit("clicked")
        self.wait_for(lambda: len(self.library.books) == 1 and not self.window._tasks)
        self.assertEqual(calls, ["/wrong.epub", "/wrong.epub", "/good.txt"])
        self.assertEqual(self.window.stack.get_visible_child_name(), "catalogs")
        self.assertIsNone(self.library.last_opened_book())

    def test_failed_download_does_not_prompt_after_leaving_catalog(self):
        calls, arrived, release = self.publication(block=True)
        self.button(self.window.catalog_list, "Download and read").emit("clicked")
        self.wait_for(arrived.is_set)
        self.window.navigate_section("library")
        release.set()
        self.wait_for(lambda: not self.window._tasks)
        self.assertEqual(calls, ["/wrong.epub"])
        self.assertIsNone(self.dialog())
        self.assertIsNone(self.window.book)
