#!/usr/bin/python3
"""Build a reproducible Arch Linux package from the checked release DEB.

The DEB provides the shared Python, desktop resources, manuals and licenses.
This builder supplies Arch package metadata and distribution dependencies.
Requires dpkg-deb from dpkg and bsdtar from libarchive.

SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import argparse
import gzip
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

from build import ROOT, arch_version, package_version, source_epoch


DEPENDENCIES = (
    "python>=3.11", "python-gobject", "python-cairo", "python-defusedxml>=0.7.1",
    "python-markdown-it-py>=3", "python-mdit_py_plugins>=0.4",
    "gtk4>=4.8", "libadwaita>=1.4", "fontconfig", "hicolor-icon-theme",
    "librsvg", "poppler", "poppler-glib", "djvulibre",
)
OPTIONAL_DEPENDENCIES = (
    "libmobi: MOBI support via mobitool",
    "tesseract: OCR", "noto-fonts-cjk: CJK fonts",
    "xdg-desktop-portal-gtk: desktop integration",
    "alsa-utils: audio playback", "libpulse: audio playback",
)


def _stage(deb: Path, tree: Path, version: str, epoch: int) -> None:
    for field, expected in (("Package", "malferma-libro"),
                            ("Version", version), ("Architecture", "all")):
        actual = subprocess.check_output(["dpkg-deb", "-f", deb, field], text=True).strip()
        if actual != expected:
            raise ValueError(f"{field} in release DEB is {actual!r}, expected {expected!r}")
    subprocess.run(["dpkg-deb", "-x", deb, tree], check=True)

    # Exclude files outside the expected package layout and ensure data archives
    # are regular files or directories before handing them to the tar tools.
    if {path.name for path in tree.iterdir()} != {"usr"}:
        raise ValueError("Unexpected top-level files in the release DEB")
    payload_size = 0
    for path in (tree / "usr").rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError(f"Unexpected package entry: {path.relative_to(tree)}")
        if path.is_file():
            payload_size += path.stat().st_size
    (tree / ".PKGINFO").write_text(
        "\n".join((
            "pkgname = malferma-libro",
            "pkgbase = malferma-libro",
            f"pkgver = {arch_version(version)}",
            "pkgdesc = GTK ebook reader and OPDS library",
            "url = https://github.com/gagafes/malferma-libro",
            f"builddate = {epoch}",
            "packager = Malferma Libro contributors",
            f"size = {payload_size}",
            "arch = any",
            "license = GPL-3.0-or-later AND CC0-1.0 AND OFL-1.1-RFN AND OFL-1.1-no-RFN",
            *("depend = " + name for name in DEPENDENCIES),
            *("optdepend = " + name for name in OPTIONAL_DEPENDENCIES),
        )) + "\n",
        encoding="utf-8",
    )
    (tree / ".PKGINFO").chmod(0o644)


def _write_payload(tree: Path, output: Path, epoch: int) -> None:
    def normalize(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.uid = info.gid = 0
        info.uname = info.gname = "root"
        info.mtime = epoch
        return info

    with tarfile.open(output, "w", format=tarfile.PAX_FORMAT) as archive:
        for path in sorted(tree.rglob("*")):
            archive.add(path, path.relative_to(tree).as_posix(), recursive=False, filter=normalize)


def build_arch(root: Path, deb: Path, output: Path, epoch: int) -> Path:
    version = package_version(root)
    if "-" not in version:
        raise ValueError("Arch packages require a release revision")
    if deb.is_symlink() or not deb.is_file():
        raise ValueError(f"Release DEB must be a regular file: {deb}")
    if not shutil.which("bsdtar"):
        raise RuntimeError("bsdtar is required from libarchive")
    output.mkdir(parents=True, exist_ok=True)
    name = f"malferma-libro-{arch_version(version)}-any.pkg.tar.zst"
    destination = output / name
    if destination.is_symlink():
        raise ValueError(f"Arch output must not be a symlink: {destination}")

    with tempfile.TemporaryDirectory(prefix=".arch-", dir=output) as temporary:
        work = Path(temporary).resolve()
        tree = work / "package"
        _stage(deb, tree, version, epoch)
        payload = work / "payload.tar"
        _write_payload(tree, payload, epoch)
        mtree = subprocess.check_output([
            "bsdtar", "-cf", "-", "--format=mtree",
            "--options", "!all,use-set,type,uid,gid,mode,time,size,sha256,link",
            "@" + str(payload),
        ])
        with (work / ".MTREE").open("wb") as stream:
            with gzip.GzipFile(filename="", mode="wb", fileobj=stream, mtime=epoch) as compressed:
                compressed.write(mtree)
        (work / ".MTREE").chmod(0o644)
        os.utime(work / ".MTREE", (epoch, epoch))
        subprocess.run(["bsdtar", "--uid", "0", "--gid", "0", "--uname", "root", "--gname", "root",
                        "--zstd", "-cf", name, ".MTREE", "@" + str(payload)], cwd=work, check=True)
        (work / name).chmod(0o644)
        (work / name).replace(destination)
    return destination


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deb", type=Path, help="override the input DEB")
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    args = parser.parse_args(argv)
    try:
        version = package_version(ROOT)
        deb = args.deb or args.output / f"malferma-libro_{version}_all.deb"
        print(build_arch(ROOT, deb, args.output, source_epoch()))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Arch build failed: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
