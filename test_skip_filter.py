"""Difficulty is a study-wide inclusion rule, independent of book order."""
from collections import Counter
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bridge import Bridge
from study import BOOKS, Study, classify_card, entries
from training import Training


class DifficultyScope(unittest.TestCase):
    now = 1750000000

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'test.sqlite'
        self.s = Study(self.path)
        self.addCleanup(lambda: self.s.db.close())

    def test_priority_and_fallback_have_no_cet4(self):
        s = self.s
        p = s.import_playlist(dict(name='Exams', language='en',
                              files=[dict(name='test.txt', text='abandon amorphous')]))
        self.assertEqual(s.next_card(self.now)['playlist'], p['id'])
        with patch.object(s, '_playlist_cards', side_effect=AssertionError('playlist reloaded')):
            s.set_playlist_filter(en=1)
            first = s.next_card(self.now)
            snap = s.snapshot(self.now)
        self.assertEqual((first['word'], first['studyNumber'], first['studySize']), ('amorphous', 1, 1))
        self.assertEqual(len(s.playlist_detail(p['id'])['cards']), 2)
        self.assertEqual(snap['playlists'][0]['count'], 2)
        self.assertEqual(snap['vocab']['current']['total'], 1)
        self.assertEqual(snap['eligible'], dict(priority=1, builtIn=34, fallback=34))
        self.assertEqual(snap['total'], 35)
        self.assertEqual(Counter(classify_card(c)['level_rank'] for c in s.current.values())[0], 8)
        seen = set()
        while len(seen) < snap['total']:
            c = s.next_card(self.now, reserved=seen)
            self.assertNotIn('CET-4', c['level_tags'])
            self.assertNotIn(c['id'], seen)
            seen.add(c['id'])
        self.assertEqual(len(seen), 35)

    def test_excluded_due_word_is_not_graded_and_history_is_preserved(self):
        s = self.s
        s.choose('cet6', 1, 1, False)
        word = s.next_card(self.now)
        self.assertIn('CET-4', word['level_tags'])
        self.assertIn('CET-6', word['level_tags'])
        s.rate(word['id'], 0, 'again', self.now)
        later = self.now+601
        old = s.next_card(later)
        before = s.snapshot(later)
        self.assertEqual(before['pending'], 1)
        s.set_playlist_filter(en=1)
        self.assertFalse(s.still_valid(old))
        self.assertIsNone(s.next_card(later))
        for action in (lambda: s.master(old['id'], old['version'], later),
                       lambda: s.rate(old['id'], old['version'], 'known', later)):
            with self.assertRaises(ValueError):
                action()
        state = s.snapshot(later)
        self.assertEqual((state['total'], state['pending'], state['deck'], state['mistakes']), (0, 0, [], []))
        for k in ('total', 'learned', 'mastered', 'estimated'):
            self.assertEqual(state['vocab'][k], before['vocab'][k])
        self.s.db.close()
        self.s = Study(self.path)
        self.assertIsNone(self.s.next_card(later))
        self.assertEqual(self.s.skip_below, dict(ja=0, en=1))
        self.s.set_playlist_filter(en=0)
        new = self.s.next_card(later)
        self.assertEqual((new['id'], new['version'], new['mistakes']), (old['id'], 1, 1))

    def test_builtin_preview_preserves_range_and_languages_are_independent(self):
        s = self.s
        app = Bridge(s, 'http://127.0.0.1', popup_owner=False)
        s.set_playlist_filter(en=1)
        data = dict(book='cet4', start=1, end=BOOKS['cet4']['size'])
        self.assertEqual(app.apply('/preview', data)['eligible'], 0)
        data['book'], data['end'] = 'cet6', BOOKS['cet6']['size']
        result = app.apply('/preview', data)
        self.assertEqual(result['eligible'], result['count'])
        self.assertGreater(result['items'][0]['number'], 1)
        self.assertEqual(app.apply('/preview', dict(data, query='abandon'))['eligible'], result['eligible'])
        s.choose('cet6', 1, data['end'], False)
        self.assertEqual(result['eligible'], s.snapshot()['total'])
        self.assertEqual(result['items'][0]['id'], s.next_card()['id'])
        self.assertEqual(s.next_card()['studyNumber'], 1)
        self.assertNotIn('lang', entries('cet6')[0])
        s.choose('n5', 1, 3, False)
        self.assertEqual(s.snapshot()['total'], 3)
        s.set_playlist_filter(ja=1)
        self.assertEqual(s.snapshot()['total'], 0)
        s.set_playlist_filter(en=0)
        self.assertEqual(s.skip_below, dict(ja=1, en=0))
        s.choose('cet4', 1, 3, False)
        self.assertEqual(s.snapshot()['total'], 3)
        s.choose('n5', 1, 3, True)
        self.assertIsNone(s.next_card())
        s.set_playlist_filter(ja=0)
        self.assertEqual(s.snapshot()['total'], 3)

    def test_pair_fallback_uses_same_rule(self):
        s = self.s
        s.set_playlist_filter(en=3)
        s.choose('cet4', 1, 1, False)
        pairs = Training(s)._pairs(7)
        self.assertEqual(len(pairs), 7)
        for word, _ in pairs:
            self.assertIn(classify_card(dict(word=word))['level_rank'], (0, 4))
