"""Initialize the relocatable GdkPixbuf loader cache before GTK starts."""

import os
from pathlib import Path
import runpy
import subprocess
import tempfile


def main():
    # AppRun has already initialized this interpreter. An external Piper
    # environment may use a different Python minor version on the host.
    os.environ.pop("PYTHONHOME", None)
    os.environ.pop("PYTHONPATH", None)
    # Resolve the packaged helper independently of reader arguments and PATH.
    usr = Path(__file__).resolve().parents[2]
    query = usr / "lib" / "@MULTIARCH@" / "gdk-pixbuf-2.0" / "gdk-pixbuf-query-loaders"
    with tempfile.TemporaryDirectory(prefix="malferma-loaders-") as directory:
        cache = Path(directory) / "loaders.cache"
        with cache.open("wb") as stream:
            subprocess.run([query], stdout=stream, timeout=30, check=True)
        os.environ["GDK_PIXBUF_MODULE_FILE"] = str(cache)
        runpy.run_module("malferma_libro", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
