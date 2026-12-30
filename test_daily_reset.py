"""The plan quota is keyed by the local calendar date."""
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

from training import Training
from study import Study
from scoring import trials


class ClockDate(date):
    current = date.today()

    @classmethod
    def today(cls):
        return cls.current


class DailyResetTests(unittest.TestCase):
    def test_completed_day_unlocks_words_then_midnight_returns_to_training(self):
        before = datetime(2026, 12, 31, 23, 59, 59)
        with patch('course.date', ClockDate), patch('training.date', ClockDate), \
             patch.object(ClockDate, 'current', before.date()), \
             patch('training.time.time', return_value=before.timestamp()) as clock:
            study = Study(':memory:')
            self.addCleanup(study.db.close)
            training = Training(study)
            for _ in range(20):
                entry = training.pick('agy', True)
                training.finish(entry, dict(hits=entry['rules']['count'], misses=0, ms=3000))
            stats = training.stats()
            self.assertEqual(stats['after'], 'word')
            row = stats['calendar']['current']
            self.assertEqual(row['done'], 20)
            self.assertEqual(row['steps'][-1]['played'], int(before.timestamp()))
            self.assertEqual(row['steps'][-1]['source'], 'agy')
            ClockDate.current = (before + timedelta(seconds=1)).date()
            clock.return_value += 1
            stats = training.stats()
            self.assertEqual(stats['after'], 'train')
            self.assertEqual(stats['calendar']['today'], '2027-01-01')
            self.assertEqual(stats['calendar']['current']['done'], 0)
            self.assertEqual(training.pick('agy', True)['task']['position'], 1)
            self.assertEqual(training.calendar.month(-1)['days'][-1]['done'], 20)

    def test_next_calendar_day_starts_a_new_quota(self):
        study = Study(':memory:')
        self.addCleanup(study.db.close)
        training = Training(study)
        today = ClockDate.current
        tomorrow = today + timedelta(days=1)
        with patch('course.date', ClockDate), patch('training.date', ClockDate):
            ClockDate.current = today
            task = training.pick('agy', True)
            self.assertEqual(task['task']['day'], today.isoformat())
            training.finish(task, dict(hits=trials(task['game'], task['level'], True)[0], misses=0, ms=2000))
            self.assertEqual(training.calendar.current()['day'], today.isoformat())
            self.assertEqual(training.stats()['calendar']['current']['done'], 1)
            ClockDate.current = tomorrow
            fresh = training.calendar.current()
            self.assertEqual(fresh['day'], tomorrow.isoformat())
            self.assertEqual(training.stats()['calendar']['current']['done'], 0)
            self.assertEqual(training.stats()['calendar']['current']['rounds'], 20)
            self.assertEqual(training.after(True), 'train')
        ClockDate.current = today


if __name__ == '__main__':
    unittest.main()
