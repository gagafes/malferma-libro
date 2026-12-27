"""Page-relative selections. All positions are fractions before viewer rotation."""
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .document_links import rotate_point
from .native_process import find_native_tool, run_native_command


def rotate_box(box, angle):
    x, y, u, v = box
    x, y = rotate_point(x, y, angle % 360)
    u, v = rotate_point(u, v, angle % 360)
    return [min(x, u), min(y, v), max(x, u), max(y, v)]


def valid_box(box):
    return (isinstance(box, list) and len(box) == 4
            and all(type(n) in (float, int) and 0 <= n <= 1 for n in box)
            and box[0] < box[2] and box[1] < box[3])


MAX_TEXT_QUOTE_BOXES = 2048


def fixed_quote_bounds(quote):
    if "box" in quote:
        return quote["box"]
    boxes = quote.get("text_boxes")
    if boxes:
        return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes))
    return None


def pixel_box(box, width, height):
    x, y, u, v = box
    left, top = min(width-1, round(width*x)), min(height-1, round(height*y))
    return left, top, max(1, round(width*u)-left), max(1, round(height*v)-top)


def extract_region(document, index, box):
    from . import djvu, pdf
    if isinstance(document, pdf.PdfDocument):
        width, height = document.page_size(index)
        x, y, w, h = pixel_box(box, max(1, round(width)), max(1, round(height)))
        page = str(index+1)
        data = pdf._run("pdftotext", ["-f", page, "-l", page, "-cropbox", "-r", "72",
                        "-x", str(x), "-y", str(y), "-W", str(w), "-H", str(h),
                        "-enc", "UTF-8", "-nopgbrk", *document._password_arguments(),
                        str(document.path), "-"], limit=pdf.MAX_TEXT_BYTES)
        return data.decode("utf-8", "replace").strip()[:16000]
    if isinstance(document, djvu.DjvuDocument):
        width, height = document.page_size(index)
        data = djvu._run(document.path, "djvutxt", [f"--page={index+1}", "--detail=word"],
                         limit=djvu.MAX_TEXT_BYTES).decode("utf-8", "replace")
        words = []
        pattern = r'\((?:word|line)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+("(?:[^"\\]|\\.)*")'
        for match in re.finditer(pattern, data):
            x, y, u, v = map(int, match.groups()[:4])
            if box[0] <= (x+u)/(2*width) <= box[2] and box[1] <= 1-(y+v)/(2*height) <= box[3]:
                words.append(json.loads(match[5]))
        return " ".join(words)[:16000]
    return ""


def _tesseract(args, timeout):
    engine = find_native_tool("tesseract")
    if not engine:
        raise FileNotFoundError("tesseract-ocr")
    with tempfile.TemporaryFile() as output:
        run_native_command([engine, *args], timeout=timeout, check=True, stdout=output,
                           env=dict(os.environ, OMP_THREAD_LIMIT="2"),
                           stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        output.seek(0)
        return output.read(128000).decode("utf-8", "replace").strip()


def languages():
    if not find_native_tool("tesseract"):
        return []
    return [s for s in _tesseract(["--list-langs"], 6).splitlines()
            if s not in ("osd", "equ") and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_/-]{1,60}", s)]


def recognize(png, language):
    with tempfile.TemporaryDirectory(prefix="libro-ocr-") as directory:
        path = Path(directory) / "region.png"
        path.write_bytes(png)
        return _tesseract([str(path), "stdout", "-l", language, "--psm", "6"], 45)[:16000]
