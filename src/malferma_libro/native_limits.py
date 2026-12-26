"""Private POSIX launcher for bounded document decoders.

Limits are applied in a fresh interpreter, before loading the worker or executing
a native helper. This avoids preexec_fn, which is unsafe in a multithreaded GTK process.
The limits also apply to decoder descendants and redirected diagnostic files.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import os
import resource
import sys


MAX_OUTPUT_FILE_BYTES = 64 * 1024 * 1024
MAX_ADDRESS_SPACE_BYTES = 2 * 1024 * 1024 * 1024


def _limit(kind, maximum):
    soft, hard = resource.getrlimit(kind)
    finite = [value for value in (soft, hard) if value != resource.RLIM_INFINITY]
    bound = min(maximum, *finite) if finite else maximum
    resource.setrlimit(kind, (bound, bound))


def main(arguments=None):
    command = list(sys.argv[1:] if arguments is None else arguments)
    if not command:
        return 2
    _limit(resource.RLIMIT_FSIZE, MAX_OUTPUT_FILE_BYTES)
    _limit(resource.RLIMIT_AS, MAX_ADDRESS_SPACE_BYTES)
    _limit(resource.RLIMIT_CORE, 0)
    if command in (["--worker", "djvu_worker.py"], ["--worker", "pdf_links_worker.py"]):
        # Both modules are shipped alongside this launcher. Apply the same
        # resource limits before they import any native decoding libraries.
        from importlib.util import module_from_spec, spec_from_file_location
        script = os.path.join(os.path.dirname(__file__), command[1])
        spec = spec_from_file_location("document_worker", script)
        worker = module_from_spec(spec)
        spec.loader.exec_module(worker)
        if command[1] == "djvu_worker.py":
            worker.main()
        else:
            worker.screen()
        return 0
    try:
        os.execvp(command[0], command)
    except OSError:
        # Do not disclose document paths or helper diagnostics on the console.
        return 127


if __name__ == "__main__":
    raise SystemExit(main())
