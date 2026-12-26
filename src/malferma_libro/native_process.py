"""Bounded, cancellable document helpers without a dependency on GTK.

An operation scope follows the current worker thread, so lazy document metadata,
text and raster calls observe the same cancellation as their owning task. No
signal handler or process wait runs in the thread which requests cancellation.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
import time

from .tasks import check_cancel


_CURRENT_CANCELLATION = ContextVar("document_process_cancellation", default=None)
_POLL_SECONDS = 0.05


def check_native_cancel():
    check_cancel(_CURRENT_CANCELLATION.get())


def find_native_tool(name: str) -> str | None:
    """Keep portable decoder binaries and their bundled libraries together."""
    application = Path(__file__).resolve().parents[1]
    if (application / "portable_entry.py").is_file() and application.parent.name == "share":
        program = application.parents[1] / "bin" / name
        # A partial bundle must not substitute a host binary that may have
        # different security patches or an incompatible shared-library ABI.
        return str(program) if program.is_file() and os.access(program, os.X_OK) else None
    packaged = Path("/usr/bin") / name
    if packaged.is_file() and os.access(packaged, os.X_OK):
        return str(packaged)
    return shutil.which(name)


@contextmanager
def native_process_cancellation(cancel):
    """Apply a task's cancellation to native helpers in this worker only."""
    previous = _CURRENT_CANCELLATION.set(cancel)
    try:
        check_cancel(cancel)
        yield
    finally:
        _CURRENT_CANCELLATION.reset(previous)


def _stop_process_group(process):
    # Helpers are isolated in their own session. Kill descendants too: waiting
    # on only the leader can leave a decoder running after the window closes.
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except ProcessLookupError:
        pass
    finally:
        process.wait()


def run_native_command(command, *, timeout, **kwargs):
    """Run a file-backed document helper, stopping it when its task is cancelled.

    Callers must direct stdout/stderr to files or DEVNULL rather than PIPE;
    polling a process with unread pipes could deadlock on a full pipe buffer.
    POSIX helpers run with inherited file-size/address-space limits. A private
    launcher applies those limits without unsafe preexec_fn calls in GTK.
    Calls outside an operation scope keep subprocess.run's usual contract.
    """
    cancel = _CURRENT_CANCELLATION.get()
    if kwargs.get("shell"):
        raise ValueError("Document helpers must run without a shell")
    original_command = command
    if os.name == "posix":
        command = [sys.executable, "-IS", str(Path(__file__).with_name("native_limits.py")),
                   *command]
    if cancel is None:
        try:
            result = subprocess.run(command, timeout=timeout, **kwargs)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            error.cmd = original_command
            raise
        return subprocess.CompletedProcess(original_command, result.returncode,
                                           result.stdout, result.stderr)
    check_cancel(cancel)
    if any(kwargs.get(name) == subprocess.PIPE for name in ("stdin", "stdout", "stderr")):
        raise ValueError("Document helper streams must be file-backed")
    check = kwargs.pop("check", False)
    kwargs["start_new_session"] = True
    process = subprocess.Popen(command, **kwargs)
    deadline = time.monotonic() + timeout
    pidfd = None
    try:
        # On Linux wake immediately on pdfinfo/pdftotext exit, without
        # subprocess.wait's exponential backoff. Retain cancellation polling.
        if hasattr(os, "pidfd_open"):
            try:
                pidfd = os.pidfd_open(process.pid)
            except OSError:
                pass
            else:
                poller = select.poll()
                poller.register(pidfd, select.POLLIN)
        while True:
            check_cancel(cancel)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(original_command, timeout)
            interval = min(_POLL_SECONDS, remaining)
            if pidfd is not None and not poller.poll(interval * 1000):
                continue
            try:
                result = process.wait(timeout=interval)
            except subprocess.TimeoutExpired:
                continue
            check_cancel(cancel)
            if check and result:
                raise subprocess.CalledProcessError(result, original_command)
            return subprocess.CompletedProcess(original_command, result)
    except BaseException:
        _stop_process_group(process)
        raise
    finally:
        if pidfd is not None:
            os.close(pidfd)
