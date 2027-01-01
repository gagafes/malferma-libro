"""Resource-limited conversion process. JSON metadata, no executable IPC.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import hashlib
import json
import resource
import signal
import sys
import time
from pathlib import Path


def apply_resource_limits():
    for kind, maximum in (
        (resource.RLIMIT_FSIZE, 512 * 1024 * 1024),
        (resource.RLIMIT_AS, 2 * 1024 * 1024 * 1024),
        (resource.RLIMIT_CORE, 0),
    ):
        soft, hard = resource.getrlimit(kind)
        limits = [value for value in (soft, hard) if value != resource.RLIM_INFINITY]
        bound = min([maximum, *limits])
        resource.setrlimit(kind, (bound, bound))


def _worker_token():
    from malferma_libro.tasks import OperationToken

    class WorkerToken(OperationToken):
        terminating = False

        def request_stop(self, _signum, _frame):
            # SIGTERM can interrupt progress() while its non-reentrant lock
            # is held. Only set a flag here and exit at a normal checkpoint.
            self.terminating = True

        @property
        def cancelled(self):
            return self.terminating or super().cancelled

    return WorkerToken()


def main():
    apply_resource_limits()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from malferma_libro.epub_converter import ConversionOptions, convert_epub
    from malferma_libro.i18n import configure_language
    from malferma_libro.reading_state import ReadingProgressIndex
    from malferma_libro.tasks import TaskCancelled

    root = Path(sys.argv[1]).resolve()
    request = json.loads((root / "request.json").read_text(encoding="utf-8"))
    configure_language(request.get("interface_language", "en"))
    token = _worker_token()
    signal.signal(signal.SIGTERM, token.request_stop)
    last = 0.0

    def progress(done, total):
        nonlocal last
        now = time.monotonic()
        if now - last < 0.15 and done != total:
            return
        last = now
        staged = root / "progress.tmp"
        staged.write_text(json.dumps([done, total]), encoding="utf-8")
        staged.replace(root / "progress.json")

    token.add_progress_callback(progress)
    if request.get("show_cover"):
        def publish(cover):
            from malferma_libro.covers import load_thumbnail

            if cover is None:
                return
            try:
                image = load_thumbnail(cover, 288, 432)
                if image is None:
                    return
                if not image.get_has_alpha():
                    image = image.add_alpha(False, 0, 0, 0)
                header = image.get_width().to_bytes(2, "big") + image.get_height().to_bytes(2, "big")
                staged = root / "cover.tmp"
                staged.write_bytes(header + image.get_pixels())
                staged.replace(root / "cover.rgba")
                token.publish_cover = None
            except (OSError, ValueError, RuntimeError):
                pass  # A missing thumbnail must not interrupt conversion.

        token.publish_cover = publish

    def reply(result):
        (root / "result.json").write_text(
            json.dumps(result, ensure_ascii=True), encoding="utf-8"
        )

    def summarize(out, book):
        digest = hashlib.sha256()
        with out.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                token.check()
                digest.update(chunk)
        return {
            "title": book.title,
            "author": book.author,
            "pages": ReadingProgressIndex.from_book(book).reference_pages[-1],
            "sha256": digest.hexdigest(),
            "warnings": book.conversion_warnings[:10],
            "quality": book.conversion_report,
            "source_pdf_id": book.source_pdf_id,
        }

    try:
        if "volumes" in request:
            from malferma_libro.converter_volumes import write_volumes

            reply(write_volumes(request["source"], root, request["volumes"],
                                ConversionOptions(**request["options"]), token, summarize))
            return 0
        if "preview_start" in request:
            from malferma_libro.converter_preview import build_preview

            reply(build_preview(root, request, token))
            return 0
        from malferma_libro.converter_toc import Contents

        toc = Contents(request.get("toc")) if request.get("inspect_toc") or request.get("toc") else None
        out = root / "converted.epub"
        if "collection" in request:
            from malferma_libro.converter_collection import assemble

            book = assemble(request["collection"], out, ConversionOptions(**request["options"]), token)
        else:
            book = convert_epub(
                request["source"],
                out,
                ConversionOptions(**request["options"]),
                cancel=token,
                source_name=request.get("source_name"),
                toc=toc,
                snapshot_dir=root / "input" if request.get("retain_input") else None,
            )
        if request.get("inspect_toc"):
            reply(toc.result())
            return 0
        reply(summarize(out, book))
        return 0
    except TaskCancelled:
        return 2
    except Exception as error:  # noqa: BLE001 - report failure over the process boundary.
        reply({"error": str(error)[:4096]})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
