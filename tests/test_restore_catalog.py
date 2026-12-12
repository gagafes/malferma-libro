import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
import gi
gi.require_version("Gtk","4.0")
gi.require_version("Adw","1")
from malferma_libro.app import ReaderWindow
from malferma_libro.storage import BUILTIN_CATALOGS, Library

class CatalogRestoreTests(unittest.TestCase):
    def test_last_successful_connection_restored_after_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            w = Mock()
            w.library = Library(root)
            a, b = "https://a.example/opds", "https://b.example/opds"
            for url in (a, b):
                w.library.add_catalog(url, url)
            w._catalog_serial = 0
            w.save_settings = w.library.update_settings
            ReaderWindow.open_catalog(w, b, reset_history=True, remember=False)
            w.run_task.call_args.args[1](Mock())
            w.library = Library(root)
            w._catalog_serial = 0
            ReaderWindow.restore_catalog(w)
            w.open_catalog.assert_called_once_with(b, remember=False, reset_history=True)
            index = len(BUILTIN_CATALOGS) + 1
            w.catalog_selector.set_selected.assert_called_with(index)
            w.library.remove_catalog(index)
            self.assertFalse(Library(root).settings["last_catalog_url"])

    def test_empty_or_already_requested(self):
        w = Mock()
        w.library.catalogs = []
        w._catalog_serial = 0
        ReaderWindow.restore_catalog(w)
        w.library.catalogs = [{"name":"A","url":"https://a.example"}]
        w._catalog_serial = 1
        ReaderWindow.restore_catalog(w)
        w.open_catalog.assert_not_called()

    def test_builtins_are_available_without_an_automatic_connection(self):
        with tempfile.TemporaryDirectory() as temp:
            w = Mock()
            w.library = Library(Path(temp))
            w._catalog_serial = 0
            for _marker, name, _url in BUILTIN_CATALOGS:
                self.assertEqual(w.library.catalogs[0]["name"], name)
                w.catalog_selector.set_selected.reset_mock()
                ReaderWindow.restore_catalog(w)
                w.catalog_selector.set_selected.assert_called_once_with(0)
                w.library.remove_catalog(0)
            w.open_catalog.assert_not_called()
