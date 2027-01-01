#!/usr/bin/python3
"""Build a noarch Fedora-oriented RPM without root or network access.

The version, package revision and archive timestamp come from the same
source as the DEB. Requires rpmbuild (`rpm-build` on Fedora).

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

from build import (
    DEB_DOCS,
    ROOT,
    _copy_file,
    _copy_tree,
    package_version,
    source_epoch,
    source_files,
    stage_version,
)


def _stage_payload(root: Path, stage: Path) -> None:
    share = stage / "usr/share"
    _copy_tree(root / "src/malferma_libro", share / "malferma-libro/malferma_libro")
    stage_version(share / "malferma-libro/malferma_libro", root)
    _copy_file(root / "packaging/malferma-libro", stage / "usr/bin/malferma-libro", 0o755)
    for name in ("applications", "icons", "metainfo"):
        _copy_tree(root / "data" / name, share / name)

    documentation = share / "doc/malferma-libro"
    for name in ("README.md", *DEB_DOCS):
        path = root / name
        if path.is_file():
            _copy_file(path, documentation / path.name)
    _copy_file(root / "LICENSE", share / "licenses/malferma-libro/LICENSE")
    for path in sorted((root / "data").rglob("malferma-libro.1")):
        language = path.parent.relative_to(root / "data")
        manual = share / "man" / language / "man1/malferma-libro.1.gz"
        manual.parent.mkdir(parents=True, exist_ok=True)
        with manual.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
            compressed.write(path.read_bytes())
        manual.chmod(0o644)


def _archive_payload(stage: Path, output: Path, epoch: int) -> None:
    with output.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=epoch) as compressed:
            with tarfile.open(fileobj=compressed, mode="w") as archive:
                for path in sorted(stage.rglob("*")):
                    info = archive.gettarinfo(str(path), arcname=path.relative_to(stage).as_posix())
                    info.uid = info.gid = 0
                    info.uname = info.gname = "root"
                    info.mtime = epoch
                    if info.isdir():
                        info.mode = 0o755
                        archive.addfile(info)
                    else:
                        with path.open("rb") as stream:
                            archive.addfile(info, stream)


def build_rpm(root: Path, output: Path, epoch: int) -> Path:
    source_files(root)
    rpm_version, separator, revision = package_version(root).partition("-")
    revision = revision if separator else "1"
    if shutil.which("rpmbuild") is None:
        raise RuntimeError("rpmbuild is required; install the rpm-build package on Fedora")

    name = f"malferma-libro-{rpm_version}-{revision}.noarch.rpm"
    output.mkdir(parents=True, exist_ok=True)
    destination = output / name
    if destination.is_symlink():
        raise ValueError(f"RPM output must not be a symlink: {destination}")

    with tempfile.TemporaryDirectory(prefix="ml-rpm-") as workdir:
        top = Path(workdir)
        sources = top / "SOURCES"
        sources.mkdir()
        stage = top / "payload"
        _stage_payload(root, stage)
        _archive_payload(stage, sources / "payload.tar.gz", epoch)
        spec = top / "malferma-libro.spec"
        _copy_file(root / "packaging/malferma-libro.spec", spec)
        environment = dict(os.environ, SOURCE_DATE_EPOCH=str(epoch), TZ="UTC", LC_ALL="C.UTF-8")
        subprocess.run(
            ["rpmbuild", "-bb", "--nodeps", "--define", f"_topdir {top}",
             "--define", f"reader_version {rpm_version}", "--define", f"reader_release {revision}",
             "--define", "_buildhost reproducible", "--define", "use_source_date_epoch_as_buildtime 1",
             "--define", "source_date_epoch_from_changelog 0",
             str(spec)],
            check=True, env=environment, timeout=120,
        )
        built = top / "RPMS/noarch" / name
        with tempfile.TemporaryDirectory(prefix=".rpm-", dir=output) as publish:
            candidate = Path(publish) / name
            shutil.copyfile(built, candidate)
            candidate.replace(destination)
    return destination


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    args = parser.parse_args(argv)
    try:
        print(build_rpm(ROOT, args.output, source_epoch()))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"RPM build failed: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
