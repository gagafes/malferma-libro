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


def run_converter(
    source, root, options, *, cancel=None, source_name=None, interface_language="en"
):
    root = Path(root).resolve()
    request = {
        "source": str(Path(source).resolve()),
        "options": asdict(options),
        "source_name": source_name,
        "interface_language": interface_language,
    }
    (root / "request.json").write_text(json.dumps(request), encoding="utf-8")
    here = Path(__file__).resolve().parent
    command = [
        sys.executable,
        "-IS",
        str(here / "converter_limits.py"),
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
            while process.poll() is None:
                check_cancel(cancel)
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
        data = (root / "result.json").read_bytes()
        if len(data) > 65536:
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
