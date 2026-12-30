"""Offline, typeset EPUB covers using the existing reader graphics stack."""

from hashlib import sha256
from io import BytesIO
from math import cos, pi, sin, tau

from .covers import validate_cover
from .i18n import _

PALETTES = {
    "night": ("10283e", "fff2d6", "e8bf79", "2e5870", "193d54"),
    "linen": ("f6ecd7", "213f3d", "a3472d", "dd905d", "44746a"),
    "garnet": ("541e32", "fff1dc", "edc789", "a85851", "783147"),
}
STYLES = ("auto", "source", *PALETTES)


def ink(c, color):
    c.set_source_rgb(*(v / 255 for v in bytes.fromhex(color)))


def circle(c, x, y, radius, color, width=0):
    ink(c, color)
    c.arc(x, y, radius, 0, tau)
    if width:
        c.set_line_width(width)
        c.stroke()
    else:
        c.fill()


def star(c, x, y, r, color):
    c.new_path()
    ink(c, color)
    for dx, dy in (
        (0, -1),
        (0.2, -0.2),
        (0.8, 0),
        (0.2, 0.2),
        (0, 1),
        (-0.2, 0.2),
        (-0.8, 0),
        (-0.2, -0.2),
    ):
        c.line_to(x + r * dx, y + r * dy)
    c.close_path()
    c.fill()


def emblem(c, style):
    bg, text, gold, mid, deep = PALETTES[style]
    c.save()
    c.translate(400, 809)
    circle(c, 0, 0, 211, gold, 1.7)
    circle(c, 0, 0, 202, gold, 1)
    if style == "garnet":
        for i in range(12):
            c.rotate(tau / 12)
            circle(c, 0, -94, 94, mid, 2)
            circle(c, 0, -94, 83, gold, 1.6)
            star(c, 0, -185, 10, gold)
        circle(c, 0, 0, 61, bg)
        circle(c, 0, 0, 60, gold, 2)
        circle(c, 0, 0, 52, mid, 2)
        star(c, 0, 0, 44, gold)
    else:
        c.arc(0, 0, 194, 0, tau)
        c.clip()
        if style == "night":
            circle(c, 0, -57, 76, gold)
            circle(c, 26, -76, 68, bg)
            for x, y, r in (
                (-126, -60, 9),
                (-96, -126, 5),
                (132, -65, 11),
                (64, -17, 6),
                (15, -80, 15),
                (105, -122, 5),
                (-150, -14, 4),
            ):
                star(c, x, y, r, text)
            for i in range(3):
                c.save()
                c.rotate(-0.43 + 0.12 * i)
                c.scale(1, 0.31)
                circle(c, 0, 0, 183 + i * 10, gold, 2)
                c.restore()
        else:
            circle(c, 0, -42, 97, mid)
            for i in range(36):
                a = pi + pi * i / 35
                ink(c, gold)
                c.move_to(110 * cos(a), -42 + 110 * sin(a))
                c.line_to(208 * cos(a), -42 + 208 * sin(a))
                c.set_line_width(1.6)
                c.stroke()
        for i, color in enumerate((mid, deep, bg if style == "night" else text)):
            c.save()
            c.scale((-1) ** i, 1)
            for line in range(8):
                dy = 33 + i * 48 + line * 7
                ink(c, color if not line else gold if style == "night" else bg)
                c.move_to(-205, dy - 49)
                c.curve_to(-90, dy - 68, 18, dy + 55, 205, dy - 6)
                if line:
                    c.set_line_width(0.9)
                    c.stroke()
                else:
                    c.line_to(205, 210)
                    c.line_to(-205, 210)
                    c.fill()
            c.restore()
    c.restore()


def lettering(c, value, family, color, center, width, height, maximum, tracking=0):
    from gi.repository import Pango, PangoCairo

    value = " ".join(value[:2048].split())
    if not value:
        return
    layout = PangoCairo.create_layout(c)
    layout.set_text(value, -1)
    layout.set_alignment(Pango.Alignment.CENTER)
    layout.set_width(width * Pango.SCALE)
    layout.set_wrap(Pango.WrapMode.WORD)
    if tracking:
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_letter_spacing_new(tracking * Pango.SCALE))
        layout.set_attributes(attrs)
    font = Pango.FontDescription.from_string(family)
    for size in range(maximum, 17, -2):
        font.set_absolute_size(size * Pango.SCALE)
        layout.set_font_description(font)
        bounds = layout.get_pixel_extents()[0]
        if bounds.height <= height and bounds.width <= width:
            break
    else:
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_height(height * Pango.SCALE)
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        bounds = layout.get_pixel_extents()[0]
    ink(c, color)
    c.move_to((800 - width) / 2, center - bounds.y - bounds.height / 2)
    PangoCairo.show_layout(c, layout)


def generate_cover(title, author, publication, style):
    import cairo
    import gi

    gi.require_version("PangoCairo", "1.0")
    gi.require_version("Pango", "1.0")
    if style == "auto":
        seed = publication.get("series") or title
        style = tuple(PALETTES)[sha256(seed.encode()).digest()[0] % len(PALETTES)]
    bg, text, gold, *rest = PALETTES[style]
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, 1200, 1800)
    c = cairo.Context(surface)
    c.scale(1.5, 1.5)
    ink(c, bg)
    c.paint()
    ink(c, gold)
    c.set_line_width(1.4)
    c.rectangle(34, 34, 732, 1132)
    c.stroke()
    for x in (34, 766):
        for y in (34, 1166):
            star(c, x, y, 10, gold)
    emblem(c, style)
    if author:
        lettering(c, author.upper(), "Sans Medium", gold, 136, 626, 96, 32, 3)
        ink(c, gold)
        c.set_line_width(1.4)
        for x in (274, 422):
            c.move_to(x, 213)
            c.rel_line_to(104, 0)
        c.stroke()
        star(c, 400, 213, 13, gold)
    lettering(
        c,
        title,
        "Serif Bold",
        text,
        400 if author else 330,
        652,
        298 if author else 440,
        100,
    )
    series = "  ·  ".join(
        filter(None, (publication.get("series"), publication.get("volume")))
    )
    footer = series or "  ·  ".join(
        filter(None, (publication.get("publisher"), publication.get("year")))
    )
    if footer:
        lettering(c, footer.upper(), "Sans Medium", gold, 1090, 620, 74, 24, 2)
    else:
        for x, r in ((370, 5), (400, 13), (430, 5)):
            star(c, x, 1090, r, gold)
    stream = BytesIO()
    surface.write_to_png(stream)
    cover = validate_cover(stream.getvalue())
    if cover is None:
        raise ValueError(_("Could not generate the book cover."))
    return cover


def apply_cover(book, options):
    style = options.cover_style
    if (
        options.cover_path
        or style == "source"
        or (style == "auto" and book.cover is not None)
    ):
        return
    book.cover = generate_cover(book.title, book.author, book.publication, style)
