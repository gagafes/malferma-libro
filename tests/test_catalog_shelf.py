import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace
import gi
gi.require_version("Gtk","4.0")
gi.require_version("Adw","1")
from malferma_libro import app
from malferma_libro.storage import BUILTIN_CATALOGS, Library

class CatalogShelfTests(unittest.TestCase):
    def test_sidebar_after_restart_and_failed_connection(self):
        with tempfile.TemporaryDirectory() as temp:
            library = Library(Path(temp))
            custom_names = ("First", "Second", "Unavailable")
            for name in custom_names:
                library.add_catalog(name, f"https://{name.lower()}.example/opds")
            w = Mock()
            w.library = Library(Path(temp))
            w._catalog_scope_urls = (None,)
            w.catalog_search_scope.get_selected.return_value = 0
            w.catalog_select_source = lambda index: app.ReaderWindow.catalog_select_source(w, index)
            w.catalog_split.get_collapsed.return_value = False
            with (
                patch.object(app, "translated_strings"),
                patch.object(app.Gtk, "ListBoxRow", side_effect=lambda **_kwargs: Mock()),
                patch.object(app, "label", side_effect=lambda _text: Mock()) as label,
            ):
                app.ReaderWindow.refresh_catalogs(w)
                self.assertEqual([call.args[0] for call in label.call_args_list],
                                 [*(name for _key, name, _url in BUILTIN_CATALOGS), *custom_names])
                w.catalog_select_source(len(w.library.catalogs) - 1)
                w.open_catalog.assert_called_once_with("https://unavailable.example/opds", remember=False, reset_history=True)
            self.assertEqual(len(Library(Path(temp)).catalogs), len(BUILTIN_CATALOGS) + len(custom_names))

    def test_search_dispatches_only_the_selected_catalogue(self):
        sources = [{"name": "First", "url": "https://first.example/opds"},
                   {"name": "Second", "url": "https://second.example/opds"}]
        window = Mock()
        window.library = SimpleNamespace(catalogs=sources)
        window._catalog_serial = 4
        window.catalog_search.get_text.return_value = "Kafka"
        window.catalog_search_scope.get_selected.return_value = 2
        with patch.object(app, "bind"):
            app.ReaderWindow.search_catalog(window, None)
        window.search_one_catalog.assert_called_once_with("Second", sources[1]["url"], "Kafka", 5)

    def test_removing_active_catalogue_cancels_stale_results_and_persists(self):
        with tempfile.TemporaryDirectory() as temp:
            library = Library(Path(temp))
            url = library.catalogs[0]["url"]
            library.update_settings({"last_catalog_url": url})
            window = Mock()
            window.library = library
            window._catalog_source_url = url
            window._catalog_search_sources = set()
            window._catalog_serial = 4
            window.catalog_history = [url]
            with patch.object(app, "bind"):
                app.ReaderWindow.delete_catalog_url(window, url)
            window._catalog_token.cancel.assert_called_once()
            self.assertEqual(window._catalog_serial, 5)
            self.assertIsNone(window.catalog_page)
            self.assertFalse(window.catalog_history)
            reopened = Library(Path(temp))
            self.assertNotIn(url, {source["url"] for source in reopened.catalogs})
            self.assertEqual(reopened.settings["last_catalog_url"], "")
