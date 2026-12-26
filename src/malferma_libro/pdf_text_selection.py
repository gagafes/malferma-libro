"""Bounded PDF character geometry, independent of GTK and view rotation.

SPDX-License-Identifier: GPL-3.0-or-later
"""
from dataclasses import dataclass
import math
import unicodedata

MAX_TEXT_CHARACTERS = 16000
MAX_TEXT_LAYOUT_BYTES = 3 * 1024 * 1024


@dataclass(frozen=True)
class TextLayout:
    text: str
    boxes: tuple
    # Reading direction per glyph: 0 horizontal, 1 vertical, sign of advance.
    directions: tuple

    @classmethod
    def from_data(cls, data):
        if not isinstance(data, list) or len(data) != 2:
            return None
        text, boxes = data
        if (not isinstance(text, str) or not text.strip()
                or len(text) > MAX_TEXT_CHARACTERS or not isinstance(boxes, list)
                or len(boxes) != len(text)):
            return None
        normalized = []
        for i, box in enumerate(boxes):
            if box is None or text[i] in "\r\n":
                normalized.append(None)
                continue
            if (not isinstance(box, list) or len(box) != 4
                    or not all(type(v) in (float, int) and math.isfinite(v) and 0 <= v <= 1 for v in box)):
                return None
            x, y, u, v = box
            normalized.append(tuple(box) if x < u and y < v else None)
        if not any(normalized):
            return None
        directions = []
        for i, box in enumerate(normalized):
            direction = (0, -1 if unicodedata.bidirectional(text[i]) in ("R", "AL") else 1)
            if box:
                # Detect writing direction from adjacent glyphs on the same line.
                for j, sign in ((i+1, 1), (i-1, -1)):
                    if not 0 <= j < len(text) or text[j] in "\r\n" or not normalized[j]:
                        continue
                    a, b, c, d = normalized[j]
                    x, y, u, v = box
                    dx, dy = sign*(a+c-x-u)/2, sign*(b+d-y-v)/2
                    if min(v, d) > max(y, b) and abs(dx) > 1e-8:
                        direction = (0, 1 if dx > 0 else -1)
                        break
                    if min(u, c) > max(x, a) and abs(dy) > 1e-8:
                        direction = (1, 1 if dy > 0 else -1)
                        break
            directions.append(direction)
        return cls(text, tuple(normalized), tuple(directions))

    def caret(self, x, y, width, height):
        """Nearest glyph boundary; physical dimensions preserve aspect ratio."""
        if not math.isfinite(x) or not math.isfinite(y) or min(width, height) <= 0:
            return 0
        best = None
        for i, box in enumerate(self.boxes):
            if box is None:
                continue
            a, b, c, d = box
            dx, dy = max(a-x, 0, x-c)*width, max(b-y, 0, y-d)*height
            # Prefer the nearest actual glyph, breaking ties by centre distance.
            score = (dx*dx + dy*dy, ((x-(a+c)/2)*width)**2 + ((y-(b+d)/2)*height)**2)
            if best is None or score < best[0]:
                best = score, i
        if best is None:
            return 0
        i = best[1]
        a, b, c, d = self.boxes[i]
        axis, sign = self.directions[i]
        beyond = ((y-(b+d)/2) if axis else (x-(a+c)/2))*sign >= 0
        return i + int(beyond)

    def select(self, anchor, end):
        start, stop = sorted((max(0, min(len(self.text), anchor)), max(0, min(len(self.text), end))))
        merged = []
        previous_axis = None
        for i in range(start, stop):
            box = self.boxes[i]
            if self.text[i] in "\r\n":
                previous_axis = None
                continue
            if box is None:
                continue
            axis, _ = self.directions[i]
            x, y, u, v = box
            if merged and axis == previous_axis:
                a, b, c, d = merged[-1]
                # Merge only adjacent glyphs on the same line; never bridge columns.
                horizontal = axis == 0 and min(d,v)-max(b,y) > .5*min(d-b,v-y) and max(a,x)-min(c,u) <= .002
                vertical = axis == 1 and min(c,u)-max(a,x) > .5*min(c-a,u-x) and max(b,y)-min(d,v) <= .002
                if horizontal or vertical:
                    merged[-1] = (min(a,x),min(b,y),max(c,u),max(d,v))
                    continue
            merged.append(box)
            previous_axis = axis
        return self.text[start:stop], tuple(merged)
