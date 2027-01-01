#!/usr/bin/python3
"""Package the installed Linux build dependencies into a relocatable AppDir.

Build on Ubuntu 24.04 for release compatibility with glibc 2.39 and later.
The host provides glibc, its loader and the desktop session.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from urllib.parse import quote

from build import ROOT, package_version, source_epoch, source_files, stage_version, write_checksums


APP_ID = "io.github.malferma_libro.Reader"
RUNTIME_RELEASE = "20251108"
ARCHITECTURES = {
    "x86_64": ("x86_64-linux-gnu", "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"),
    "aarch64": ("aarch64-linux-gnu", "00cbdfcf917cc6c0ff6d3347d59e0ca1f7f45a6df1a428a0d6d8a78664d87444"),
}
PACKAGES = (
    "python3", "python3-gi", "python3-gi-cairo", "python3-cairo", "python3-defusedxml",
    "gir1.2-gtk-4.0", "gir1.2-adw-1", "gir1.2-pango-1.0", "gir1.2-gdkpixbuf-2.0",
    "librsvg2-common", "poppler-utils", "gir1.2-poppler-0.18", "djvulibre-bin", "libmobi-tools",
    "adwaita-icon-theme", "hicolor-icon-theme", "ca-certificates", "glib-networking",
)
HOST_PACKAGES = {"libc6", "libc-bin"}
NATIVE_TOOLS = {"pdfinfo", "pdftoppm", "pdftotext", "ddjvu", "djvused", "djvutxt", "mobitool"}
DATA_DIRS = (
    "usr/share/icons", "usr/share/glib-2.0/schemas", "usr/share/fonts",
    "usr/share/fontconfig", "usr/share/poppler", "usr/share/mime",
    "usr/share/X11/xkb", "usr/share/djvu", "usr/share/ca-certificates/mozilla",
)


def installed_dependencies():
    import apt

    cache = apt.Cache()
    pending = list(PACKAGES)
    selected = {}
    while pending:
        name = pending.pop()
        if name in HOST_PACKAGES or name in selected:
            continue
        version = cache[name].installed if name in cache else None
        if version is None:
            raise ValueError(f"Install the build dependency {name} before packaging")
        selected[name] = version
        for dependency in version.get_dependencies("Depends", "PreDepends"):
            candidates = [version for alternative in dependency.or_dependencies
                          for version in alternative.installed_target_versions]
            if not candidates:
                raise ValueError(f"{name} has an unsatisfied build dependency: {dependency}")
            pending.append(candidates[0].package.name)
    return selected


def runtime_path(source):
    relative = source.relative_to("/")
    if relative.parts[0] == "lib":
        relative = Path("usr") / relative
    if relative.parts[:2] == ("usr", "lib"):
        return relative
    if relative.parent == Path("usr/bin"):
        if relative.name in NATIVE_TOOLS or relative.name in {"python3", f"python{sys.version_info.major}.{sys.version_info.minor}"}:
            return relative
    if relative.name == "copyright" and relative.parts[:3] == ("usr", "share", "doc"):
        return relative
    if relative.is_relative_to("usr/share/python3") or any(relative.is_relative_to(path) for path in DATA_DIRS):
        return relative
    return None


def copy_dependency(source, stage):
    if not source.is_symlink() and (not source.is_file() or source.suffix == ".pyc"):
        return
    relative = runtime_path(source)
    if relative is None:
        return
    destination = stage / relative
    if destination.exists() or destination.is_symlink():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.is_symlink():
        link = Path(os.readlink(source))
        target = Path(os.path.normpath(source.parent / link))
        included = runtime_path(target)
        if included is not None:
            destination.symlink_to(os.path.relpath(stage / included, destination.parent))
    else:
        shutil.copy(source, destination)


def install_markdown(stage, work):
    """Ship the same hash-checked pure Python wheels on both architectures."""
    pins = json.loads((ROOT / "packaging/portable-markdown.json").read_text(encoding="utf-8"))
    target = stage / "usr/share/malferma-libro"
    rows = []
    for name, pin in sorted(pins.items()):
        version = pin["version"]
        url = pin["url"]
        if not url.startswith("https://files.pythonhosted.org/") or not url.endswith("-py3-none-any.whl"):
            raise ValueError(f"Unexpected portable wheel for {name}")
        wheel = work / "dependency.whl"
        subprocess.run(["curl", "--fail", "--silent", "--show-error", "--retry", "2",
                        "--connect-timeout", "15", "--max-time", "90", "--max-filesize", "2097152",
                        "--output", str(wheel), url], check=True)
        if hashlib.sha256(wheel.read_bytes()).hexdigest() != pin["sha256"]:
            raise ValueError(f"Portable wheel checksum mismatch: {name}")
        # These three wheels contain only their module and dist-info, including
        # license notices. Do not install scripts or copy build-host paths.
        metadata = f"{name.replace('-', '_')}-{version}.dist-info"
        module = "markdown_it" if name == "markdown-it-py" else name.replace("-", "_")
        with zipfile.ZipFile(wheel) as archive:
            for item in archive.infolist():
                path = Path(item.filename)
                if not path.parts or path.parts[0] not in {module, metadata} or ".." in path.parts:
                    raise ValueError(f"Unexpected wheel member in {name}")
                if not item.is_dir():
                    destination = target / path
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(item) as source, destination.open("xb") as output:
                        shutil.copyfileobj(source, output)
        if not (target / metadata / "METADATA").is_file() or not (target / module / "__init__.py").is_file():
            raise ValueError(f"Incomplete portable wheel: {name}")
        rows.append(f"{name}\t{version}\t{name}\t{version}\thttps://pypi.org/project/{name}/{version}/\n")
    return "".join(rows)


def stage_app(stage, triplet):
    packages = installed_dependencies()
    with tempfile.TemporaryDirectory() as work:
        markdown_rows = install_markdown(stage, Path(work))
    for version in packages.values():
        for filename in version.package.installed_files:
            copy_dependency(Path(filename), stage)
    for link in stage.rglob("copyright"):
        if link.is_symlink() and not link.exists():
            original = Path("/") / link.relative_to(stage)
            link.unlink()
            shutil.copyfile(original, link)

    docs = stage / "usr/share/doc/malferma-libro"
    docs.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "LICENSE", docs / "LICENSE")
    distribution = platform.freedesktop_os_release().get("ID")
    source_locations = {
        "ubuntu": "https://launchpad.net/ubuntu/+source/{name}/{version}",
        "debian": "https://sources.debian.org/src/{name}/{version}/",
    }
    if distribution not in source_locations:
        raise ValueError("Build portable packages on Ubuntu or Debian")
    location = source_locations[distribution]
    (docs / "runtime-packages.tsv").write_text(
        "Package\tVersion\tSource\tSource version\tSource URL\n" + "".join(
            f"{name}\t{item.version}\t{item.source_name}\t{item.source_version}\t"
            + location.format(name=quote(item.source_name, safe=""),
                              version=quote(item.source_version, safe="")) + "\n"
            for name, item in sorted(packages.items())
        ) + markdown_rows, encoding="utf-8",
    )
    (docs / "appimage-runtime.txt").write_text(
        f"AppImage type-2 runtime {RUNTIME_RELEASE}\n"
        f"https://github.com/AppImage/type2-runtime/tree/{RUNTIME_RELEASE}\n",
        encoding="utf-8",
    )
    files = source_files()
    source = ROOT / "src/malferma_libro"
    application = stage / "usr/share/malferma-libro/malferma_libro"
    for path in files:
        if path.is_relative_to(source):
            target = application / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    stage_version(application)
    for directory in ("applications", "icons", "metainfo"):
        shutil.copytree(ROOT / "data" / directory, stage / "usr/share" / directory, dirs_exist_ok=True)
    (stage / f"{APP_ID}.desktop").symlink_to(f"usr/share/applications/{APP_ID}.desktop")
    (stage / f"{APP_ID}.png").symlink_to(f"usr/share/icons/hicolor/256x256/apps/{APP_ID}.png")
    (stage / ".DirIcon").symlink_to(f"{APP_ID}.png")
    launch = (ROOT / "packaging/portable-apprun").read_text(encoding="utf-8")
    (stage / "AppRun").write_text(launch.replace("@MULTIARCH@", triplet), encoding="utf-8")
    (stage / "AppRun").chmod(0o755)
    entry = (ROOT / "packaging/portable_entry.py").read_text(encoding="utf-8")
    (stage / "usr/share/malferma-libro/portable_entry.py").write_text(
        entry.replace("@MULTIARCH@", triplet), encoding="utf-8")
    certificates = sorted((stage / "usr/share/ca-certificates/mozilla").glob("*.crt"))
    if not certificates:
        raise ValueError("The installed ca-certificates package supplied no Mozilla certificates")
    (stage / "usr/share/malferma-libro/ca-certificates.crt").write_bytes(
        b"\n".join(path.read_bytes() for path in certificates)
    )
    subprocess.run(["glib-compile-schemas", "--strict", str(stage / "usr/share/glib-2.0/schemas")], check=True)
    modules = stage / "usr/lib" / triplet / "gio/modules"
    subprocess.run(["gio-querymodules", str(modules)], check=True)


def fetch_runtime(path, architecture, digest):
    url = f"https://github.com/AppImage/type2-runtime/releases/download/{RUNTIME_RELEASE}/runtime-{architecture}"
    subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location", "--retry", "2",
                    "--connect-timeout", "15", "--max-time", "120", "--max-filesize", "8388608",
                    "--output", str(path), url], check=True)
    verify_runtime(path, digest)


def verify_runtime(path, digest):
    if path.stat().st_size > 8 * 1024 * 1024 or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("AppImage runtime checksum differs from the pinned upstream release")


def build_run(stage, path, epoch):
    header = (ROOT / "packaging/portable-run").read_text(encoding="utf-8")
    header = header.replace("@PAYLOAD_LINE@", str(header.count("\n") + 1))

    def metadata(entry):
        entry.uid = entry.gid = 0
        entry.uname = entry.gname = "root"
        entry.mtime = epoch
        return entry

    with path.open("wb") as stream:
        stream.write(header.encode("utf-8"))
        with gzip.GzipFile(filename="", fileobj=stream, mode="wb", compresslevel=3, mtime=epoch) as compressed:
            with tarfile.open(fileobj=compressed, mode="w") as archive:
                archive.add(stage, arcname=".", filter=metadata)
    path.chmod(0o755)


def build_appimage(stage, path, runtime, epoch):
    squashfs = stage.parent / "payload.squashfs"
    env = dict(os.environ, SOURCE_DATE_EPOCH=str(epoch))
    subprocess.run(["mksquashfs", str(stage), str(squashfs), "-noappend", "-all-root",
                    "-comp", "zstd", "-processors", "2", "-no-progress"], env=env, check=True)
    with path.open("wb") as result:
        for part in (runtime, squashfs):
            with part.open("rb") as stream:
                shutil.copyfileobj(stream, result)
    path.chmod(0o755)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("--runtime", type=Path, help="Reuse a previously downloaded and checked AppImage runtime")
    args = parser.parse_args()
    try:
        architecture = platform.machine()
        if architecture not in ARCHITECTURES:
            raise ValueError(f"Unsupported packaging architecture: {architecture}")
        triplet, checksum = ARCHITECTURES[architecture]
        epoch = source_epoch()
        output = args.output.resolve()
        output.mkdir(parents=True, exist_ok=True)
        version = package_version()
        prefix = f"malferma-libro_{version}_{architecture}"
        with tempfile.TemporaryDirectory(prefix=".portable-", dir=output) as directory:
            work = Path(directory)
            runtime = args.runtime or work / "runtime"
            if args.runtime is None:
                fetch_runtime(runtime, architecture, checksum)
            else:
                verify_runtime(runtime, checksum)
            stage = work / "Malferma_Libro.AppDir"
            stage_app(stage, triplet)
            run = work / f"{prefix}.run"
            image = work / f"{prefix}.AppImage"
            build_run(stage, run, epoch)
            build_appimage(stage, image, runtime, epoch)
            for artifact in (run, image):
                artifact.replace(output / artifact.name)
                print(output / artifact.name)
            write_checksums(output, version)
    except (OSError, ValueError, ImportError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Portable build failed: {error}\n")


if __name__ == "__main__":
    main()
