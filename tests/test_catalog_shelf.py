import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import gi
gi.require_version("Gtk","4.0")
gi.require_version("Adw","1")
from malferma_libro import app
from malferma_libro.storage import Library

class CatalogShelfTests(unittest.TestCase):
    def test_sidebar_after_restart_and_failed_connection(self):
        with tempfile.TemporaryDirectory() as temp:
            library = Library(Path(temp))
            for name in ("First", "Second", "Unavailable"):
                library.add_catalog(name, f"https://{name.lower()}.example/opds")
            w = Mock()
            w.library = Library(Path(temp))
            w.catalog_select_source = lambda index: app.ReaderWindow.catalog_select_source(w, index)
            with patch.object(app, "translated_strings"), patch.object(app, "button", side_effect=lambda *a, **k: Mock()) as button:
                app.ReaderWindow.refresh_catalogs(w)
                self.assertEqual([call.args[0] for call in button.call_args_list],
                                 ["Project Gutenberg", "Wikisource (English)", "Unglue.it",
                                  "First", "Second", "Unavailable"])
                button.call_args_list[-1].args[1](None)
                w.open_catalog.assert_called_once_with("https://unavailable.example/opds", remember=False, reset_history=True)
            self.assertEqual(len(Library(Path(temp)).catalogs), 6)
