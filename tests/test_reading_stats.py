from datetime import date, datetime, timedelta
import unittest

from malferma_libro.reading_stats import ReadingMeter, summary, valid_stats


class ReadingStatsTests(unittest.TestCase):
    def test_calendar_boundaries_streak_and_weighted_speed(self):
        days = {key: [60, 0, 0] for key in
                ("2025-12-31", "2026-01-31", "2026-03-01", "2026-03-02", "2026-03-03", "2026-03-05")}
        days["2026-03-02"] = [60, 100, 30]
        days["2026-03-03"] = [60, 50, 10]
        self.assertEqual(summary({"days": days}, date(2026, 3, 4)), ([0, 120, 180, 240], 3, 225))
        self.assertEqual(summary({}, date.today()), ([0]*4, 0, None))

    def test_progress_pause_and_jump(self):
        meter = ReadingMeter()
        text = "один два " * 100
        for t in range(21):
            meter.sample(t, datetime(2026, 2, 1, 12), "a", t*9, text)
        meter.pause()
        for t in (21, 100, 101):
            meter.sample(t, datetime(2026, 2, 1, 12), "a", 900, text)
        self.assertEqual(meter.merged({})["days"]["2026-02-01"], [21, 40, 20])

    def test_reversing_direction_resets_speed_sample(self):
        meter = ReadingMeter()
        for now, position in ((0, 0), (5, 100), (10, 70)):
            meter.sample(now, datetime(2026, 2, 1, 12), "a", position, "word " * 30)
        self.assertEqual(meter.pending["2026-02-01"], [10, 0, 0])

    def test_idle_and_automatic(self):
        for automatic, total in ((False, 180), (True, 240)):
            meter = ReadingMeter()
            for t in range(241):
                meter.sample(t, datetime(2026, 2, 1, 12), "a", 0, automatic=automatic)
            self.assertEqual(meter.pending["2026-02-01"], [total, 0, 0])

    def test_midnight_and_validation(self):
        meter = ReadingMeter()
        midnight = datetime(2027, 1, 1)
        meter.sample(0, midnight-timedelta(seconds=2), "a", 0)
        meter.sample(5, midnight+timedelta(seconds=3), "a", 0)
        self.assertEqual(meter.pending, {"2026-12-31": [2, 0, 0], "2027-01-01": [3, 0, 0]})
        self.assertTrue(valid_stats(meter.merged({})))
        for data in ({"goal": True}, {"goal": 0}, {"days": {"2026-02-29": [1, 0, 0]}},
                     {"days": {"2026-02-28": [1, 0, 2]}}):
            self.assertFalse(valid_stats(data))
