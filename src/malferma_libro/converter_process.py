"""Run full conversion outside the GTK process; cancel cooperatively.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

from .epub_converter import ConversionError
from .i18n import _
from .tasks import TaskCancelled, check_cancel, report_progress


def _read_cover(path, callback):
    # Raw RGBA only. Never decode source images in the UI process.
    try:
        with path.open("rb") as stream:
            data = stream.read(4 + 288 * 432 * 4 + 1)
    except OSError:
        return
    w, h = int.from_bytes(data[:2], "big"), int.from_bytes(data[2:4], "big")
    if 0 < w <= 288 and 0 < h <= 432 and len(data) == 4 + w * h * 4:
        callback(w, h, data[4:])


def run_converter(
    source, root, options, *, cancel=None, source_name=None, interface_language="en",
    preview_start=None, toc=None, inspect_toc=False, preview_cache=None, retain_input=False, collection=None, volumes=None,
):
    root = Path(root).resolve()
    request = {
        "source": str(Path(source).resolve()),
        "options": asdict(options),
        "source_name": source_name,
        "interface_language": interface_language,
    }
    if volumes is not None:
        request["volumes"] = volumes
    if collection is not None:
        request["collection"] = collection
    if retain_input:
        request["retain_input"] = True
    callback = getattr(cancel, "on_cover", None)
    if callback:
        request["show_cover"] = True
    if inspect_toc or toc is not None:
        request.update(inspect_toc=inspect_toc, toc=toc)
    if preview_start is not None:
        request["preview_start"] = preview_start
        if preview_cache is not None:
            request["preview_cache"] = preview_cache
    (root / "request.json").write_text(json.dumps(request), encoding="utf-8")
    here = Path(__file__).resolve().parent
    command = [
        sys.executable,
        "-I",
        str(here / "converter_worker.py"),
        str(root),
    ]
    check_cancel(cancel)
    with (root / "worker.log").open("wb") as log:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
        deadline = time.monotonic() + 3600
        try:
            while True:
                finished = process.poll() is not None
                check_cancel(cancel)
                if callback and (root / "cover.rgba").is_file():
                    _read_cover(root / "cover.rgba", callback)
                    callback = None
                if finished:
                    break
                if time.monotonic() > deadline:
                    raise ConversionError(
                        _("Conversion timed out. Use a smaller page range.")
                    )
                try:
                    done, total = json.loads(
                        (root / "progress.json").read_text(encoding="utf-8")
                    )
                    report_progress(cancel, done, total)
                except (OSError, ValueError, TypeError):
                    pass
                try:
                    process.wait(timeout=0.08)
                except subprocess.TimeoutExpired:
                    pass
            check_cancel(cancel)
        except BaseException:
            # SIGTERM lets the worker cancel its own bounded decoder/helper.
            # If it is stuck in a native or Python operation, kill the isolated
            # process group after a brief grace period.
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            raise
    if process.returncode == 2:
        raise TaskCancelled()
    try:
        limit = 2 * 1024 * 1024 if preview_start is not None else 65536
        if inspect_toc or preview_cache is not None or volumes is not None:
            limit = 16 * 1024 * 1024
        with (root / "result.json").open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError("metadata")
        result = json.loads(data)
    except (OSError, ValueError, TypeError) as error:
        raise ConversionError(_("The conversion process could not finish.")) from error
    if not isinstance(result, dict):
        raise ConversionError(_("The conversion process could not finish."))
    if process.returncode != 0:
        raise ConversionError(
            str(result.get("error") or _("The conversion process could not finish."))
        )
    return result
