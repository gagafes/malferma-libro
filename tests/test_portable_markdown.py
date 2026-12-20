"""Offline checks for the portable Markdown dependencies."""

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile


class MarkdownWheelTests(unittest.TestCase):
    def setUp(self):
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "packaging"), *sys.path]):
            import build_portable
        self.builder = build_portable

    def test_hash_and_module_layout(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "packaging").mkdir()
            wheel = root / "dependency.whl"
            with zipfile.ZipFile(wheel, "w") as archive:
                archive.writestr("markdown_it/__init__.py", "")
                archive.writestr("markdown_it_py-4.4.0.dist-info/METADATA", "Version: 4.4.0")
                archive.writestr("markdown_it_py-4.4.0.dist-info/licenses/LICENSE", "MIT")
            pin = dict(version="4.4.0", sha256="0" * 64,
                       url="https://files.pythonhosted.org/markdown_it_py-4.4.0-py3-none-any.whl")
            lock = root / "packaging/portable-markdown.json"
            stage = root / "stage"
            with patch.object(self.builder, "ROOT", root), patch.object(self.builder.subprocess, "run"):
                lock.write_text(json.dumps({"markdown-it-py": pin}))
                with self.assertRaisesRegex(ValueError, "checksum"):
                    self.builder.install_markdown(stage, root)
                self.assertFalse(stage.exists())
                pin["sha256"] = hashlib.sha256(wheel.read_bytes()).hexdigest()
                lock.write_text(json.dumps({"markdown-it-py": pin}))
                rows = self.builder.install_markdown(stage, root)
                self.assertIn("markdown-it-py\t4.4.0\t", rows)
                self.assertEqual(next(stage.rglob("LICENSE")).read_text(), "MIT")
