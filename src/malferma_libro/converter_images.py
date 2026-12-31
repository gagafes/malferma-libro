"""Conservative, offline image selection for EPUB resources.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import zlib

from .illustrations import decode_illustration, validate_illustration
from .tasks import check_cancel


def encode_jpeg(pixbuf, quality):
    from gi.repository import GLib

    try:
        ok, data = pixbuf.save_to_bufferv("jpeg", ["quality"], [str(quality)])
    except GLib.Error:
        return None
    return validate_illustration(bytes(data)) if ok else None


def saves_space(original, candidate):
    # The writer deflates both formats. Repeated PNG scanlines can get much
    # smaller inside the ZIP, even when the standalone JPEG looks smaller.
    return (
        len(candidate.data) < len(original.data)
        and len(zlib.compress(candidate.data)) * 100
        <= len(zlib.compress(original.data)) * 85
    )


def _samples(pixbuf):
    """Sample adjacent pixels across the raster, accounting for row padding."""
    data = pixbuf.get_pixels()
    stride = pixbuf.get_rowstride()
    width, height = pixbuf.get_width(), pixbuf.get_height()
    for y in range(0, height, (height + 63) // 64):
        for x in range(0, width - 1, (width + 63) // 64):
            offset = y * stride + x * 3
            yield data[offset : offset + 3]
            yield data[offset + 3 : offset + 6]


def _photographic(samples):
    # Protect illustrations with a small palette, flat fills or hard edges.
    if len(set(samples)) < max(256, len(samples) // 10):
        return False
    flat = edges = 0
    for a, b in zip(samples[::2], samples[1::2]):
        flat += a == b
        edges += any(abs(x - y) > 120 for x, y in zip(a, b))
    return flat * 4 < len(samples) and edges * 50 < len(samples)


def _close_enough(samples, decoded):
    squared = changed = 0
    for a, b in zip(samples, _samples(decoded), strict=True):
        errors = [abs(x - y) for x, y in zip(a, b)]
        if max(errors) > 60:
            return False
        changed += max(errors) > 18
        squared += sum(e * e for e in errors)
    return squared <= 25 * 3 * len(samples) and changed * 100 <= len(samples)


def optimize_png(image, quality=90, cancel=None, *, pixbuf=None):
    """Only replace large 8-bit RGB photos after checking the decoded result."""
    if (
        image.kind != "png"
        or len(image.data) < 65536
        or image.data[24:26] != b"\x08\x02"
        or max(image.width, image.height) > 4096
        or image.width * image.height > 6_000_000
    ):
        return image
    check_cancel(cancel)
    if pixbuf is None:
        pixbuf = decode_illustration(image, image.width, image.height)
    if (
        pixbuf is None
        or pixbuf.get_has_alpha()
        or (pixbuf.get_width(), pixbuf.get_height()) != (image.width, image.height)
    ):
        return image
    samples = list(_samples(pixbuf))
    if not _photographic(samples):
        return image
    for level in dict.fromkeys((quality, 95)):
        check_cancel(cancel)
        jpeg = encode_jpeg(pixbuf, level)
        if jpeg is None or not saves_space(image, jpeg):
            break
        decoded = decode_illustration(jpeg, image.width, image.height)
        if (
            decoded is not None
            and (decoded.get_width(), decoded.get_height())
            == (image.width, image.height)
            and _close_enough(samples, decoded)
        ):
            return jpeg
    return image


def fit_page(image, budget, quality, cancel):
    """Use remaining bytes per page, retaining dimensions and lossless artwork."""
    if image.kind != "jpeg" or len(image.data) <= budget or quality <= 50:
        return image
    pixbuf = decode_illustration(image, image.width, image.height)
    if pixbuf is None:
        return image
    for level in sorted({max(50, quality - 10), max(50, quality - 20), 50}, reverse=True):
        check_cancel(cancel)
        candidate = encode_jpeg(pixbuf, level)
        if candidate and len(candidate.data) < len(image.data):
            image = candidate
        if len(image.data) <= budget:
            break
    return image
