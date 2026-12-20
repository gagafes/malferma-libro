"""Shared composition and drawing for preview, PDF and the GTK print dialog."""
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re
from threading import local
from tempfile import TemporaryDirectory

import cairo
import gi

gi.require_foreign("cairo")
gi.require_version("PangoCairo", "1.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk, Pango, PangoCairo

from .appearance import FONT_FAMILIES
from .i18n import _
from .illustrations import decode_illustration
from .print_plan import MM, Options, impose, page_range
from .tasks import check_cancel


@dataclass(frozen=True, slots=True)
class Line:
    value: object
    style: str
    height: float
    index: int = 0
    baseline: float = 0
    x: float = 0
    offset: int = 0
    notes: tuple = ()


def blocks(chapter):
    if chapter.display_title:
        yield chapter.display_title, "heading", 0
    styles = [(start, end, "heading") for start, end, _level in chapter.headings]
    styles.extend((*image.caption, "caption") for image in chapter.images if image.caption)
    styles.extend((start, end, "verse") for start, end, kind in chapter.literary_blocks
                  if kind in ("verse", "stanza"))
    styles.sort(reverse=True)
    images = sorted(chapter.images, key=lambda item: item.offset, reverse=True)
    text = chapter.text
    for line in re.finditer(r"[^\r\n]+", text):
        start, end = line.span()
        while styles and styles[-1][1] <= start:
            styles.pop()
        style = styles[-1][2] if styles and styles[-1][0] < end else "body"
        while images and images[-1].offset < end:
            image = images.pop()
            if image.offset > start:
                yield text[start:image.offset], style, start
            yield image.image, "image", image.offset
            if image.caption_text:
                yield image.caption_text, "caption", image.offset
            start = max(start, image.offset)
        if start < end:
            yield text[start:end], style, start
    while images:
        image = images.pop()
        yield image.image, "image", image.offset
        if image.caption_text:
            yield image.caption_text, "caption", image.offset


class Sheets:
    def __init__(self, book, document, settings, token=None, *, options=None, position=None):
        self.document = document
        self.title = book.title
        self.author = book.author
        self.options = opt = options or Options(margin=0 if document else 12.7, dpi=0)
        self.width, self.height = opt.size
        self.leaf = self.width / (2 if opt.booklet else 1)
        self.margin = opt.margin * MM
        self.binding = opt.binding * MM
        self.body = self.leaf - self.margin * 2 - self.binding
        self.top = self.margin + (20 if opt.header else 0)
        self.bottom = self.height - self.margin - (20 if opt.numbers else 0)
        if self.body < 80 or self.bottom-self.top < 90:
            raise ValueError(_("Invalid margins"))
        self.current = 0
        self.note_budget = 8_000_000
        self.pages = []
        self.footers = []
        self._worker = local()
        if document is not None:
            if not getattr(document, "print_allowed", True):
                raise ValueError(_("Printing is not allowed for this document."))
            self.total = 1 if opt.region else document.page_count
            if position:
                self.current = min(position[0], self.total-1)
        else:
            family = settings["font_family"]
            self.family = (family[7:] if family.startswith("family:") else
                           FONT_FAMILIES[family][0] if family != "system" else "serif")
            self.size = settings["font_size"] * .75
            self.spacing = settings["line_spacing"]
            self.bold = settings["bold_text"]
            self.justify = settings["justify_text"]
            self.new_page()
            for index in opt.chapters if opt.chapters is not None else range(len(book.chapters)):
                check_cancel(token)
                chapter = book.chapters[index]
                if opt.chapter_break and self.pages[-1]:
                    self.new_page()
                self.compose(chapter, token, position[1] if position and position[0] == index else None)
            self.total = len(self.pages)
        self.select()

    def select(self, spec=None, current=False):
        pages = [self.current] if current else (page_range(spec, self.total) if spec is not None else range(self.total))
        self.sides = impose(pages, self.options.booklet)
        self.count = len(self.sides)

    def new_page(self):
        self.pages.append([])
        self.footers.append([])
        self.y = self.top
        self.limit = self.bottom

    def layout(self, text, style):
        ctx = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
        layout = PangoCairo.create_layout(ctx)
        font = Pango.FontDescription()
        font.set_family(self.family)
        size = min(10, self.size*.84) if style == "note" else self.size
        font.set_absolute_size(round(size * Pango.SCALE))
        if style == "heading" or self.bold:
            font.set_weight(Pango.Weight.HEAVY if self.bold and style == "heading" else Pango.Weight.BOLD)
        if style == "caption":
            font.set_style(Pango.Style.ITALIC)
        layout.set_font_description(font)
        layout.set_width(round(self.body * Pango.SCALE))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_justify(self.justify and style == "body")
        layout.set_text(text, -1)
        return layout

    def lines(self, text, style, start, notes, token):
        # Pango indices are UTF-8 bytes, while book offsets count characters.
        layout = self.layout(text, style)
        it = layout.get_iter()
        data = text.encode()
        cursor = number = 0
        while True:
            check_cancel(token)
            row = it.get_line_readonly()
            offset = row.start_index
            limit = offset + row.length
            length = len(data[cursor:limit].decode())
            footer = []
            while notes and notes[-1].start < start + length:
                note = notes.pop()
                if note.start >= start:
                    self.note_budget -= len(note.text)
                    if self.note_budget < 0:
                        raise ValueError(_("The book text exceeds the size limit"))
                    label = data[cursor:limit].decode()[note.start-start:note.end-start]
                    if not label:
                        label = "•"
                    note_text = label + "  " + note.text
                    for part in range(0, len(note_text), 4096):
                        footer.extend(self.lines(note_text[part:part+4096], "note", 0, [], token))
            rect = it.get_line_extents()[1]
            gap = 1 if style == "note" else self.size * (self.spacing-1)
            yield Line(text, style, rect.height/Pango.SCALE + gap, number,
                       (it.get_baseline()-rect.y)/Pango.SCALE, rect.x/Pango.SCALE, start, tuple(footer))
            if not it.next_line():
                break
            number += 1
            cursor = it.get_line_readonly().start_index
            start += len(data[offset:cursor].decode())

    def paragraphs(self, chapter, token):
        notes = sorted(chapter.footnotes, key=lambda n: -n.start) if self.options.notes else []
        for value, style, offset in blocks(chapter):
            check_cancel(token)
            if style == "image":
                scale = min(self.body/value.width, (self.bottom-self.top-3*self.size)/value.height)
                yield [Line(value, style, max(1, scale*value.height), offset=offset)]
                continue
            start = 0
            while start < len(value):
                stop = min(start + 4096, len(value))
                if stop < len(value):
                    boundary = value.rfind(" ", start, stop)
                    if boundary > start:
                        stop = boundary + 1
                refs = [] if value is chapter.display_title else notes
                yield list(self.lines(value[start:stop], style, offset+start, refs, token))
                start = stop

    def reserve(self, rows):
        return sum(r.height + sum(n.height for n in r.notes) + (9 if r.notes else 0) for r in rows)

    def compose(self, chapter, token, position):
        paragraphs = iter(self.paragraphs(chapter, token))
        rows = next(paragraphs, None)
        gap = self.size * (.2 if self.options.economy else .45)
        while rows:
            following = next(paragraphs, None)
            style = rows[0].style
            keep = self.reserve(rows if len(rows) == 3 else rows[:2])
            if style == "heading" and following:
                keep = self.reserve(rows) + gap + self.reserve(following[:2])
            if style == "image" and following and following[0].style == "caption":
                caption = self.reserve(following) + gap
                available = self.bottom - self.top - caption
                if available > 20 and rows[0].height > available:
                    rows = [Line(rows[0].value, style, available, offset=rows[0].offset)]
                keep = rows[0].height + caption
            if (self.pages[-1] or self.footers[-1]) and self.limit-self.y < keep <= self.bottom-self.top:
                self.new_page()
            for i, row in enumerate(rows):
                needed = self.reserve([row])
                if i >= 2 and i == len(rows)-2:
                    # Move two lines together rather than leave one on the next leaf.
                    needed = min(self.bottom-self.top, self.reserve(rows[i:]))
                if (self.pages[-1] or self.footers[-1]) and self.y + needed > self.limit:
                    self.new_page()
                if position is not None and row.offset <= position:
                    self.current = len(self.pages)-1
                self.pages[-1].append((self.y, row))
                self.y += row.height
                for note in row.notes:
                    if self.y + note.height + (0 if self.footers[-1] else 9) > self.limit:
                        self.new_page()
                    if not self.footers[-1]:
                        self.limit -= 9
                    self.footers[-1].append(note)
                    self.limit -= note.height
            self.y += gap
            rows = following

    def draw_line(self, cr, row, y, cache):
        if row.style == "image":
            image = decode_illustration(row.value, int(self.body*3), int(row.height*3)+1)
            if image is None:
                raise ValueError(_("Illustration unavailable"))
            factor = min(self.body/image.get_width(), row.height/image.get_height())
            cr.save()
            cr.translate((self.body - image.get_width()*factor)/2, y)
            cr.scale(factor, factor)
            Gdk.cairo_set_source_pixbuf(cr, image, 0, 0)
            cr.paint()
            cr.restore()
            return
        key = row.value, row.style
        if key not in cache:
            cache[key] = self.layout(*key)
        cr.set_source_rgb(0, 0, 0)
        cr.move_to(row.x, y + row.baseline)
        PangoCairo.show_layout_line(cr, cache[key].get_line_readonly(row.index))

    def fixed(self, cr, index, preview):
        height = self.bottom-self.top
        from .pdf import PdfDocument
        if self.options.region:
            index, box, rotation = self.options.region
        if isinstance(self.document, PdfDocument) and self.options.dpi == 0 and not self.options.region:
            gi.require_version("Poppler", "0.18")
            from gi.repository import Poppler
            if not hasattr(self._worker, "pdf"):
                pdf = Poppler.Document.new_from_file(self.document.path.resolve().as_uri(), self.document._password)
                if not pdf.get_permissions() & Poppler.Permissions.OK_TO_PRINT:
                    raise ValueError(_("Printing is not allowed for this document."))
                self._worker.pdf = pdf
            page = self._worker.pdf.get_page(index)
            w, h = page.get_size()
            paint = page.render_for_printing
        else:
            dpi = self.options.dpi or 300
            pixels = max(1, round(self.body*dpi/72))
            if self.options.region:
                pixels = min(6000, round(pixels / max(.05, box[2]-box[0])))
            if preview:
                pixels = min(1600, pixels)
            with TemporaryDirectory(prefix="libro-print-") as folder:
                png = self.document.render_page(index, Path(folder)/"page.png", fit_width=pixels)
                page = cairo.ImageSurface.create_from_png(str(png))
            if self.options.region:
                # Copy only the crop into the PDF, not a clipped full-page image.
                from .regions import pixel_box
                import math
                x, y, w, h = pixel_box(box, page.get_width(), page.get_height())
                crop = cairo.ImageSurface(cairo.FORMAT_RGB24, *((h, w) if rotation % 180 else (w, h)))
                ctx = cairo.Context(crop)
                ctx.translate(crop.get_width()/2, crop.get_height()/2)
                ctx.rotate(math.radians(rotation))
                ctx.set_source_surface(page, -x-w/2, -y-h/2)
                ctx.paint()
                page = crop
            w, h = page.get_width(), page.get_height()
            def paint(context):
                context.set_source_surface(page)
                context.paint()
        scale = min(self.body/w, height/h)
        cr.save()
        cr.translate((self.body-w*scale)/2, self.top+(height-h*scale)/2)
        cr.scale(scale, scale)
        paint(cr)
        cr.restore()

    def leaf_draw(self, cr, index, left, preview):
        opt = self.options
        outer = left if opt.booklet else opt.mirror and index % 2 == 1
        cr.translate(self.margin + (0 if outer else self.binding), 0)
        cr.set_source_rgb(0, 0, 0)
        for enabled, text, y in ((opt.header, "   ·   ".join(filter(None, (self.author, self.title))), self.margin),
                                 (opt.numbers, str(index+1), self.bottom+4)):
            if enabled:
                layout = PangoCairo.create_layout(cr)
                font = Pango.FontDescription("Sans")
                font.set_absolute_size(9 * Pango.SCALE)
                layout.set_font_description(font)
                layout.set_text(text, -1)
                layout.set_width(round(self.body*Pango.SCALE))
                layout.set_ellipsize(Pango.EllipsizeMode.END)
                layout.set_alignment(Pango.Alignment.CENTER)
                cr.move_to(0, y)
                PangoCairo.show_layout(cr, layout)
        if self.document is not None:
            self.fixed(cr, index, preview)
            return
        cache = {}
        for y, line in self.pages[index]:
            self.draw_line(cr, line, y, cache)
        footer = self.footers[index]
        if footer:
            y = self.bottom - sum(row.height for row in footer)
            cr.set_source_rgb(.4, .4, .4)
            cr.set_line_width(.5)
            cr.move_to(0, y-4)
            cr.line_to(self.body*.28, y-4)
            cr.stroke()
            for line in footer:
                self.draw_line(cr, line, y, cache)
                y += line.height

    def draw(self, cr, index, width, height, preview=False):
        cr.save()
        try:
            cr.set_source_rgb(1, 1, 1)
            cr.paint()
            scale = min(width/self.width, height/self.height)
            cr.translate((width-self.width*scale)/2, (height-self.height*scale)/2)
            cr.scale(scale, scale)
            for slot, page in enumerate(self.sides[index]):
                if page is None:
                    continue
                cr.save()
                cr.translate(slot*self.leaf, 0)
                cr.rectangle(0, 0, self.leaf, self.height)
                cr.clip()
                self.leaf_draw(cr, page, slot == 0, preview)
                cr.restore()
        finally:
            cr.restore()

    def preview(self, index):
        scale = 1750/max(self.width, self.height)
        surface = cairo.ImageSurface(cairo.FORMAT_RGB24, round(self.width*scale), round(self.height*scale))
        self.draw(cairo.Context(surface), index, surface.get_width(), surface.get_height(), preview=True)
        output = BytesIO()
        surface.write_to_png(output)
        return output.getvalue()

    def print_dialog(self, parent, index, *, export=None):
        op = Gtk.PrintOperation()
        opt = self.options
        paper = Gtk.PaperSize.new(getattr(Gtk, "PAPER_NAME_" + opt.paper.upper()))
        setup = Gtk.PageSetup()
        setup.set_paper_size(paper)
        if opt.landscape or opt.booklet:
            setup.set_orientation(Gtk.PageOrientation.LANDSCAPE)
        op.set_default_page_setup(setup)
        op.set_use_full_page(True)
        settings = Gtk.PrintSettings()
        settings.set_paper_size(paper)
        settings.set_orientation(setup.get_orientation())
        if opt.duplex:
            settings.set_duplex(Gtk.PrintDuplex.HORIZONTAL if opt.booklet or opt.landscape
                                else Gtk.PrintDuplex.VERTICAL)
        op.set_print_settings(settings)
        op.set_job_name(self.title)
        op.set_unit(Gtk.Unit.POINTS)
        op.set_n_pages(self.count)
        op.set_current_page(index)
        op.set_show_progress(True)
        errors = []

        def draw(operation, context, number):
            try:
                self.draw(context.get_cairo_context(), number, context.get_width(), context.get_height())
            except Exception as error:
                errors.append(error)
                operation.cancel()

        op.connect("draw-page", draw)
        mode = Gtk.PrintOperationAction.PRINT_DIALOG
        if export is not None:
            op.set_export_filename(str(export))
            mode = Gtk.PrintOperationAction.EXPORT
        result = op.run(mode, parent)
        if errors:
            raise errors[0]
        if result == Gtk.PrintOperationResult.ERROR:
            op.get_error()
        return result
