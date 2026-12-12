"""Portable reader arguments must never select the GdkPixbuf helper."""

import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


class PortableEntryTests(unittest.TestCase):
    def test_book_arguments_are_preserved_and_loader_is_bundled(self):
        template = Path(__file__).resolve().parents[1] / "packaging/portable_entry.py"
        for arch in ("x86_64-linux-gnu", "aarch64-linux-gnu"):
            with self.subTest(arch=arch), tempfile.TemporaryDirectory() as root:
                usr = Path(root).resolve() / "App Dir/usr"
                script = usr / "share/malferma-libro/portable_entry.py"
                script.parent.mkdir(parents=True)
                script.write_text(template.read_text().replace("@MULTIARCH@", arch))
                spec = importlib.util.spec_from_file_location("portable_test", script)
                entry = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(entry)
                args = [str(script), "/tmp/First book.txt", "Second book.epub"]
                with patch.object(sys, "argv", args.copy()), patch.dict(os.environ), \
                        patch.object(entry.subprocess, "run") as invoke, \
                        patch.object(entry.runpy, "run_module") as launch:
                    entry.main()
                    self.assertEqual(sys.argv, args)
                    helper = usr / "lib" / arch / "gdk-pixbuf-2.0/gdk-pixbuf-query-loaders"
                    self.assertEqual(invoke.call_args.args[0], [helper])
                    self.assertTrue(invoke.call_args.kwargs["check"])
                    launch.assert_called_once_with("malferma_libro", run_name="__main__", alter_sys=True)
                    self.assertFalse(Path(os.environ["GDK_PIXBUF_MODULE_FILE"]).exists())
