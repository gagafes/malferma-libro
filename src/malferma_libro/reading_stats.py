"""Local, anonymous daily totals. No book contents or identifiers on disk."""
from datetime import date, timedelta
import re

DEFAULT_GOAL = 60
IDLE_SECONDS = 180
_WORDS = re.compile(r"[\u3400-\u9fff\u3040-\u30ff]|[^\W_\u3400-\u9fff\u3040-\u30ff]+", re.UNICODE)


def valid_stats(data):
    if not isinstance(data, dict) or data.keys() - {"days", "goal"}:
        return False
    goal = data.get("goal", DEFAULT_GOAL)
    days = data.get("days", {})
    if type(goal) is not int or not 1 <= goal <= 1440 or not isinstance(days, dict):
        return False
    for key, row in days.items():
        try:
            if date.fromisoformat(key).isoformat() != key:
                return False
        except (TypeError, ValueError):
            return False
        if not isinstance(row, list) or len(row) != 3 or any(type(n) is not int for n in row):
            return False
        seconds, words, measured = row
        if not (0 <= measured <= seconds <= 100800 and 0 <= words <= measured * 15):
            return False
    return True


def summary(data, today):
    days = data.get("days", {})
    starts = [today, today-timedelta(days=today.weekday()), today.replace(day=1), today.replace(month=1, day=1)]
    totals = [0]*4
    words = measured = 0
    for key, (seconds, count, duration) in days.items():
        day = date.fromisoformat(key)
        if day > today:
            continue
        words += count
        measured += duration
        for i, start in enumerate(starts):
            if day >= start:
                totals[i] += seconds
    # Keep yesterday's streak until the current day has elapsed.
    cursor = today if totals[0] else today-timedelta(days=1)
    streak = 0
    while days.get(cursor.isoformat(), [0])[0]:
        streak += 1
        if cursor == date.min:
            break
        cursor -= timedelta(days=1)
    return totals, streak, round(60*words/measured) if measured else None


class ReadingMeter:
    def __init__(self):
        self.pending = {}
        self.pause()

    def pause(self):
        self.last = self.anchor = self.context = None
        self.fraction = 0

    def sample(self, now, local, context, position, text=None, automatic=False):
        """Use monotonic elapsed time. Reject suspension and layout stalls."""
        if context != self.context or self.last is None or not 0 <= now-self.last <= 8:
            self.context = context
            self.last = self.moved = now
            self.position = position
            self.anchor = (now, position)
            return
        delta = now-self.last
        self.last = now
        if position < self.position:
            self.anchor = (now, position)
        if automatic or position != self.position:
            if now-self.moved > IDLE_SECONDS:
                self.anchor = (now, position)
                delta = 0
            self.moved = now
        self.position = position
        if now-self.moved > IDLE_SECONDS:
            return
        self.fraction += delta
        seconds = int(self.fraction)
        self.fraction -= seconds
        key = local.date().isoformat()
        row = self.pending.setdefault(key, [0, 0, 0])
        since_midnight = local.hour*3600 + local.minute*60 + local.second
        previous = max(0, seconds-since_midnight)
        if previous:
            prior = (local.date()-timedelta(days=1)).isoformat()
            self.pending.setdefault(prior, [0, 0, 0])[0] += previous
        row[0] += seconds-previous
        start, offset = self.anchor
        span = int(now-start)
        if previous or text is None or automatic or position < offset or position-offset > 12000:
            self.anchor = (now, position)
        elif position > offset and span >= 10:
            words = len(_WORDS.findall(text[offset:position]))
            if 0 < words <= 15*span:
                row[1] += words
                row[2] += span
            self.anchor = (now, position)

    def merged(self, saved):
        days = dict(saved.get("days", {}))
        for key, additions in self.pending.items():
            seconds, words, measured = [a+b for a,b in zip(days.get(key, (0,0,0)), additions)]
            if seconds:
                seconds = min(seconds, 100800)
                measured = min(measured, seconds)
                days[key] = [seconds, min(words, measured*15), measured]
        return dict(saved, days=days)
