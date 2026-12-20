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
                    os.environ.update(PYTHONHOME=str(usr), PYTHONPATH=str(script.parent))
                    entry.main()
                    self.assertNotIn("PYTHONHOME", os.environ)
                    self.assertNotIn("PYTHONPATH", os.environ)
                    self.assertEqual(sys.argv, args)
                    helper = usr / "lib" / arch / "gdk-pixbuf-2.0/gdk-pixbuf-query-loaders"
                    self.assertEqual(invoke.call_args.args[0], [helper])
                    self.assertTrue(invoke.call_args.kwargs["check"])
                    launch.assert_called_once_with("malferma_libro", run_name="__main__", alter_sys=True)
                    self.assertFalse(Path(os.environ["GDK_PIXBUF_MODULE_FILE"]).exists())

    def test_document_helpers_use_bundled_binaries_not_host_path(self):
        from malferma_libro import djvu, native_process, pdf

        with tempfile.TemporaryDirectory() as root:
            usr = Path(root) / "Bundle/usr"
            application = usr / "share/malferma-libro"
            package = application / "malferma_libro"
            package.mkdir(parents=True)
            (application / "portable_entry.py").touch()
            bundled = usr / "bin"
            bundled.mkdir()
            for name in ("pdfinfo", "djvused", "mobitool"):
                candidate = bundled / name
                candidate.touch()
                candidate.chmod(0o755)
            with patch.object(native_process, "__file__", str(package / "native_process.py")):
                self.assertEqual(pdf._engine("pdfinfo"), str(bundled / "pdfinfo"))
                self.assertEqual(djvu._engine("djvused"), str(bundled / "djvused"))
                self.assertEqual(native_process.find_native_tool("mobitool"), str(bundled / "mobitool"))
                (bundled / "pdfinfo").unlink()
                with self.assertRaises(pdf.PdfError):
                    pdf._engine("pdfinfo")
