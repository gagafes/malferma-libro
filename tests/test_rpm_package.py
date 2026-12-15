"""Artifact-level checks for the Fedora-oriented RPM builder."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOLS = shutil.which("rpmbuild") and shutil.which("rpm")


@unittest.skipUnless(TOOLS, "RPM artifact checks require rpmbuild and rpm")
class RpmPackageTests(unittest.TestCase):
    def test_build_inspect_and_reproduce_noarch_package(self):
        def build(folder):
            output = subprocess.check_output(
                [sys.executable, "-B", str(ROOT / "packaging/build_rpm.py"),
                 "--output", str(folder)], text=True,
            )
            return Path(output.strip().splitlines()[-1])

        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            package = build(base / "one")
            second = build(base / "two")
            self.assertTrue(package.name.endswith(".noarch.rpm"))
            self.assertEqual(hashlib.sha256(package.read_bytes()).digest(),
                             hashlib.sha256(second.read_bytes()).digest())
            info = subprocess.check_output(
                ["rpm", "-qp", "--qf", "%{NAME} %{ARCH}\n", str(package)], text=True,
            )
            self.assertEqual(info, "malferma-libro noarch\n")
            files = subprocess.check_output(["rpm", "-qpl", str(package)], text=True).splitlines()
            for path in (
                "/usr/bin/malferma-libro",
                "/usr/share/malferma-libro/malferma_libro/__main__.py",
                "/usr/share/malferma-libro/malferma_libro/locale/ru/LC_MESSAGES/malferma-libro.mo",
                "/usr/share/applications/io.github.malferma_libro.Reader.desktop",
                "/usr/share/metainfo/io.github.malferma_libro.Reader.metainfo.xml",
                "/usr/share/icons/hicolor/scalable/apps/io.github.malferma_libro.Reader.svg",
                "/usr/share/man/man1/malferma-libro.1.gz",
                "/usr/share/man/uk/man1/malferma-libro.1.gz",
                "/usr/share/licenses/malferma-libro/LICENSE",
            ):
                self.assertIn(path, files)
            self.assertFalse(any("__pycache__" in path or path.startswith("/home/") for path in files))
            requires = subprocess.check_output(
                ["rpm", "-qp", "--requires", str(package)], text=True,
            )
            self.assertIn("python3-mdit-py-plugins", requires)
            self.assertIn("djvulibre", requires)
            self.assertNotIn("mobitool", requires)
            recommends = subprocess.check_output(
                ["rpm", "-qp", "--recommends", str(package)], text=True,
            )
            self.assertIn("/usr/bin/mobitool", recommends)
