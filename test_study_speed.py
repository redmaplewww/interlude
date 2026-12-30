"""Regression checks for the grading path. Fixtures never use a live study file."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from bridge import Bridge
from study import Study, BOOKS, PAGE


class StudySpeedTests(unittest.TestCase):
    now = 1750000000

    def setUp(self):
        self.s = Study(':memory:')
        self.addCleanup(self.s.db.close)

    def reads(self, action):
        statements = []
        self.s.db.set_trace_callback(lambda sql: statements.append(sql.split()[0].upper()))
        try:
            action()
        finally:
            self.s.db.set_trace_callback(None)
        self.assertEqual(set(statements), {'SELECT'})
        return len(statements)

    def test_query_count_is_independent_of_book_and_page_size(self):
        s = self.s
        s.snapshot(self.now)
        base = self.reads(lambda: s.snapshot(self.now))
        s.choose('tem8', 1, BOOKS['tem8']['size'], False)
        for i, word in enumerate(list(s.current)[:2*PAGE+2]):
            if i % 2:
                s.master(word, 0, self.now)
            else:
                s.rate(word, 0, 'again', self.now)
        self.assertEqual(s.snapshot(self.now)['masteredCount'], PAGE+1)
        self.assertLessEqual(self.reads(lambda: s.snapshot(self.now)), base+1)
        self.assertLessEqual(base, 8)
        self.assertLessEqual(self.reads(lambda: s.mastered_page(1)), 3)
        self.assertLessEqual(self.reads(lambda: s.next_card(self.now)), 3)

    def test_popup_uses_the_same_queue_without_rebuilding_reports(self):
        s = self.s
        s.choose('cet4', 2, 4, False)
        old = s.next_card(self.now)
        s.rate(old['id'], old['version'], 'again', self.now)
        s.choose('cet6', 1, 3, False)
        s.set_starred('cet6:abandon', True)
        s.set_user_tags('cet6:abandon', ['easy'])
        for delay in (0, 599, 600, 86400):
            for reserved in ((), ('cet6:abandon',), tuple(s.current)):
                now = self.now + delay
                expected = s.snapshot(now, reserved=reserved)['next']
                with patch.object(s, '_vocab_stats', side_effect=AssertionError('full dashboard')):
                    self.assertEqual(s.next_card(now, reserved=reserved), expected)
        card = s.next_card(self.now+600)
        self.assertTrue(card['starred'] and card['trouble'])
        self.assertEqual(card['user_tags'], ['easy'])
        self.assertEqual(s.snapshot(self.now+599)['vocab']['review'], 0)
        self.assertEqual(s.snapshot(self.now+600)['vocab']['review'], 1)

    def test_scope_refreshes_on_priority_filter_and_removal(self):
        s = self.s
        s.choose('dev', 1, 1, False)
        base = s.next_card(self.now)
        self.assertEqual(s.snapshot(self.now)['playlists'], [])
        book = s.import_playlist(dict(name='Extra', language='en',
                                 files=[dict(name='test.txt', text='abandon amorphous')]))
        active = s.snapshot(self.now)
        self.assertEqual(len(active['playlists']), 1)
        self.assertEqual(active['next'], s.next_card(self.now))
        self.assertEqual(active['next']['playlist'], book['id'])
        s.set_playlist_filter(en=3)
        self.assertEqual(s.next_card(self.now), s.snapshot(self.now)['next'])
        s.set_priority(0)
        # The first dev card is rank 3. Removing the playlist keeps the filter.
        self.assertEqual(base['level_rank'], 3)
        self.assertIsNone(s.next_card(self.now))
        s.set_playlist_filter(en=0)
        self.assertEqual(s.next_card(self.now)['id'], base['id'])
        s.set_priority(book['id'])
        self.assertEqual(s.next_card(self.now)['playlist'], book['id'])
        s.delete_playlist(book['id'])
        self.assertEqual(s.next_card(self.now)['id'], base['id'])
        self.assertEqual(s.snapshot(self.now)['playlists'], [])

    def test_concurrent_master_and_rating_only_commit_once(self):
        s = self.s
        app = Bridge(s, 'http://127.0.0.1')
        card = s.next_card()
        barrier = Barrier(2)
        def grade(action):
            barrier.wait(3)
            try:
                app.apply(action, dict(id=card['id'], version=card['version'], grade='known'))
            except ValueError as error:
                self.assertIn('另一处评分', str(error))
                return False
            return True
        with ThreadPoolExecutor(2) as executor:
            self.assertEqual(sum(executor.map(grade, ('/master', '/rate'))), 1)
        self.assertEqual(s.db.execute('SELECT COUNT(*) FROM answers').fetchone()[0], 1)
        state = app.status()
        self.assertEqual(state['change'], 1)
        self.assertEqual(state['study']['vocab']['learned'], 1)
        self.assertNotEqual(state['study']['next']['id'], card['id'])
        self.assertFalse(s.still_valid(card))
