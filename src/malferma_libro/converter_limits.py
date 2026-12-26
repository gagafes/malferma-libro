"""Private converter launcher: bound a source snapshot and child address space.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import os
import resource
import sys


def main():
    if len(sys.argv) < 2:
        return 2
    for kind, maximum in (
        (resource.RLIMIT_FSIZE, 512 * 1024 * 1024),
        (resource.RLIMIT_AS, 2 * 1024 * 1024 * 1024),
        (resource.RLIMIT_CORE, 0),
    ):
        soft, hard = resource.getrlimit(kind)
        limits = [v for v in (soft, hard) if v != resource.RLIM_INFINITY]
        bound = min([maximum, *limits])
        resource.setrlimit(kind, (bound, bound))
    os.execv(sys.argv[1], sys.argv[1:])


if __name__ == "__main__":
    main()
