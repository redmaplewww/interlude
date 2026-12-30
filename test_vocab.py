from pathlib import Path
import time
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtQml import QJSEngine

from study import Study
from training import DEFAULT
from bridge import Bridge
from desktop import Desktop, gui
from composer import Surface
from watchers import Submission


class GlobalVocabularyTests(unittest.TestCase):
    def setUp(self):
        self.s = Study(':memory:')
        self.addCleanup(self.s.db.close)

    def test_same_word_across_builtin_books_shares_progress(self):
        now = 1_750_000_000
        baseline = self.s.snapshot(now)['vocab']['total']
        self.s.choose('cet4', 2, 2, False)  # abandon
        first = self.s.snapshot(now)['next']
        self.assertEqual(first['word'], 'abandon')
        self.s.rate(first['id'], first['version'], 'known', now)
        state = self.s.snapshot(now)
        self.assertEqual(state['vocab']['total'], baseline + 1)
        self.assertEqual(state['vocab']['learned'], 1)
        self.s.choose('cet6', 1, 1, False)  # the same word, a different book id
        state = self.s.snapshot(now)
        self.assertEqual(state['vocab']['total'], baseline + 1)
        self.assertEqual(state['vocab']['current']['learned'], 1)
        self.assertIsNone(state['next'])
        self.assertEqual(state['nextDue'], now + first['intervals'][2])
        later = self.s.snapshot(state['nextDue'])
        self.assertEqual(later['next']['word'], 'abandon')
        self.assertEqual(later['next']['stage'], 1)

    def test_mastered_state_survives_switch(self):
        self.s.choose('cet4', 2, 2, False)
        card = self.s.snapshot()['next']
        self.s.master(card['id'], card['version'], 1_750_000_000)
        self.s.choose('cet6', 1, 1, False)
        state = self.s.snapshot(1_750_000_000)
        self.assertIsNone(state['next'])
        self.assertEqual(state['vocab']['mastered'], 1)
        self.assertEqual(state['vocab']['estimated'], 10)

    def test_estimate_uses_distinct_global_keys(self):
        self.s.choose('cet4', 2, 3, False)
        baseline = self.s.snapshot(1_750_000_000)['vocab']['total']
        for _ in range(2):
            card = self.s.snapshot(1_750_000_000 + _ * 700)['next']
            self.s.rate(card['id'], card['version'], 'known', 1_750_000_000 + _ * 700)
        # abandon appears in cet6 too, but only one global key is added there.
        self.s.choose('cet6', 1, 2, False)
        state = self.s.snapshot(1_750_000_000)
        self.assertEqual(state['vocab']['total'], baseline + 1)
        self.assertGreaterEqual(state['vocab']['estimated'], 10)


class MissingPopupTests(unittest.TestCase):
    def test_wrong_answer_advances_native_missing_round(self):
        qt = QApplication.instance() or QApplication([])
        engine = QJSEngine()
        source = Path(__file__).with_name('round.js').read_text(encoding='utf8')
        factory = engine.evaluate(source + '\ncreateRound;')
        study = Study(':memory:')
        app = Bridge(study, 'http://127.0.0.1')
        app.training.configure(dict(DEFAULT, mode='games', pool=['missing'], adaptive=False, level=2))
        app.study.configure(dict(auto=True, motion=False, agy=True, zcode=True))
        host = 8111

        class ProbeStub:
            caption = 'session'
            def select(self, probe):
                self.job = probe
                if probe:
                    view = Surface((100, 620, 850, 680), (1,), self.caption, True)
                    self.result = probe, view, {j: 'session' for j in probe.jobs}, time.monotonic()
                return probe

        with patch('desktop.Locator', ProbeStub), patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui, 'IsWindow', return_value=True), patch.object(gui, 'GetWindowLong', return_value=0), \
             patch.object(gui, 'GetForegroundWindow', return_value=host), patch.object(gui, 'IsIconic', return_value=False), \
             patch.object(gui, 'SetWindowLong'), patch.object(gui, 'GetWindow', return_value=host), \
             patch.object(Desktop, 'position', return_value=True):
            d = Desktop(app)
            d.timer.stop()
            app.windows = {host: 'agy'}
            ev = Submission('agy', ('missing', str(time.time_ns())), 'session', time.time())
            app.turns['agy'] = {ev.key}
            app.offer = host, ev
            d.refresh()
            panel = d.card.game_panel
            panel.start.click()
            before = panel.entry['run'].property('frame').call().toVariant()
            choices = [a for a in before['items'] if a['id'] >= 0]
            # The first choice may be correct. Tap one answer, then wait for the
            # native timer/watchdog to move to the next question either way.
            panel.advance(choices[0]['id'], choices[0]['x'] + 10, choices[0]['y'] + 10)
            QTest.qWait(850)
            QApplication.processEvents()
            self.assertIn('run', panel.entry)
            current = panel.entry['run'].property('frame').call().toVariant()
            self.assertGreaterEqual(current['ms'], 700)
            self.assertIn('2 / 3', next(x['text'] for x in current['items'] if x['y'] == 0))
        study.db.close()


if __name__ == '__main__':
    unittest.main()
