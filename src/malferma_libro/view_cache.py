"""Small, memory-aware working sets for fixed-layout viewing."""
from collections import OrderedDict
from pathlib import Path
from threading import Lock
from time import monotonic

MIB = 1024 * 1024
_sample_lock = Lock()
_sample = 0
_budget = 16 * MIB


def raster_budget():
    """Sample available RAM at most once per two seconds on decoder threads."""
    global _budget, _sample
    # Both standby jobs can start together. Publish budget and expiry together.
    with _sample_lock:
        now = monotonic()
        if now >= _sample:
            _budget = 16 * MIB
            try:
                for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
                    if line.startswith("MemAvailable:"):
                        mib = int(line.split()[1]) // 1024
                        _budget = (8 if mib < 512 else 16 if mib < 1536 else 32) * MIB
                        break
            except (OSError, ValueError, IndexError):
                pass
            _sample = now + 2
        return _budget


class Frames:
    """GTK-thread only. Retain at most the last, current and predicted spread."""
    def __init__(self):
        self.items = OrderedDict()
        self.geometry = None
        self.index = None
        self.direction = 1

    def select(self, geometry, index):
        if geometry != self.geometry:
            self.items.clear()
            self.geometry = geometry
            self.index = None
            self.direction = 1
        if self.index is not None and index != self.index:
            self.direction = 1 if index > self.index else -1
        self.index = index
        if index in self.items:
            self.items.move_to_end(index)
            return self.items[index][0]

    def remember(self, index, result, budget):
        pages, text, warning = result
        if warning or text is None:
            return
        cost = sum(texture.get_width() * texture.get_height() * 4 for texture, _, _ in pages)
        cost += len(text) * 4
        if cost <= budget:
            self.items[index] = result, cost
            self.items.move_to_end(index)
        while len(self.items) > 3 or sum(size for _, size in self.items.values()) > budget:
            self.items.popitem(last=False)
