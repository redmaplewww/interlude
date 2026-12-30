"""Popup lifetime regressions. All Agent state is synthetic and in-memory."""
import time
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from bridge import Bridge
from composer import Surface
from desktop import Desktop, gui
from study import Study
from watchers import Submission


class PopupStabilityTests(unittest.TestCase):
    def setUp(self):
        self.study = Study(':memory:')
        self.addCleanup(self.study.db.close)
        self.app = Bridge(self.study, 'http://127.0.0.1')
        self.app.training.configure(dict(self.app.training.config, mode='words',
                                         wordsAfter=True, frequency='once'))
        self.qt = QApplication.instance() or QApplication([])
        self.host = 8117
        self.event = Submission('agy', ('synthetic', str(time.time_ns())),
                                'synthetic', time.time())

    def test_missing_native_poll_and_geometry_do_not_flash(self):
        class ProbeStub:
            caption = 'synthetic'
            def select(self, probe):
                self.job = probe
                if probe:
                    view = Surface((100, 620, 850, 680), (1,), self.caption, True)
                    self.result = probe, view, {j: self.caption for j in probe.jobs}, time.monotonic()
                return probe

        with patch('desktop.Locator', ProbeStub), \
             patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui, 'IsWindow', return_value=True), \
             patch.object(gui, 'GetWindowLong', return_value=0), \
             patch.object(gui, 'GetForegroundWindow', return_value=self.host), \
             patch.object(gui, 'IsIconic', return_value=False), \
             patch.object(gui, 'SetWindowLong'), patch.object(gui, 'GetWindow', return_value=self.host), \
             patch.object(Desktop, 'position', return_value=True):
            d = Desktop(self.app)
            d.timer.stop()
            d.card.move(-8000, -8000)
            self.app.windows = {self.host: 'agy'}
            self.app.sources['agy'] = dict(state='working', count=1, kind='synthetic')
            self.app.turns['agy'] = {self.event.key}
            self.app.offer = self.host, self.event
            d.refresh()
            self.assertTrue(d.card.isVisible())
            entry = d.pending[d.target]
            # One empty read while the source is now idle must not hide a card
            # that has already been shown.
            self.app.sources['agy'] = dict(state='idle', count=0, kind='synthetic')
            self.app.turns['agy'] = set()
            d.refresh()
            self.assertIn(d.target, d.pending)
            self.assertTrue(d.card.isVisible())
            # A failed one-frame reposition also keeps the existing card.
            with patch.object(d, 'position', return_value=False):
                d.animate(.4)
            self.assertIn(d.target, d.pending)
            self.assertTrue(d.card.isVisible())
            # Once the absence is stable, the task really is over.
            entry.missing_since = time.monotonic() - 3.1
            d.touch()
            d.refresh()
            self.assertIn(d.target, d.pending)
            self.assertTrue(d.card.isVisible())
            entry.interacting_until = time.monotonic() - .1
            d.refresh()
            d.refresh()
            self.assertFalse(d.pending)
            self.assertFalse(d.card.isVisible())

    def test_touched_card_survives_uia_miss_stale_poll_and_tab_debounce(self):
        class ProbeStub:
            caption = 'synthetic'
            view_override = ...
            captured_offset = 0.
            def select(self, probe):
                self.job = probe
                if probe:
                    view = (Surface((100, 620, 850, 680), (1,), self.caption, True)
                            if self.view_override is ... else self.view_override)
                    self.result = (probe, view, {j: 'synthetic' for j in probe.jobs},
                                   time.monotonic() + self.captured_offset)
                return probe

        with patch('desktop.Locator', ProbeStub), \
             patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui, 'IsWindow', return_value=True), \
             patch.object(gui, 'GetWindowLong', return_value=0), \
             patch.object(gui, 'GetForegroundWindow', return_value=self.host), \
             patch.object(gui, 'IsIconic', return_value=False), \
             patch.object(gui, 'SetWindowLong'), patch.object(gui, 'GetWindow', return_value=self.host), \
             patch.object(Desktop, 'position', return_value=True):
            d = Desktop(self.app)
            d.timer.stop()
            d.card.move(-8000, -8000)
            self.app.windows = {self.host: 'agy'}
            self.app.sources['agy'] = dict(state='working', count=1, kind='synthetic')
            self.app.turns['agy'] = {self.event.key}
            self.app.offer = self.host, self.event
            d.refresh()
            self.assertTrue(d.card.isVisible())
            target = d.target
            entry = d.pending[target]
            # User clicks "查看释义" (marks touched=True).
            d.card.flip()
            self.assertTrue(entry.touched)
            self.assertTrue(d.card.revealed)
            entry.interacting_until = time.monotonic() - .1
            # 1) Single/repeated None UIA read must keep card visible and alive.
            d.locator.view_override = None
            d.refresh()
            self.assertTrue(d.card.isVisible())
            self.assertIn(target, d.pending)
            # 2) Stale UIA read (>2.5s old) from slow Chromium scan keeps card visible.
            d.locator.view_override = ...
            d.locator.captured_offset = -3.0
            d.refresh()
            self.assertTrue(d.card.isVisible())
            self.assertIn(target, d.pending)
            # 3) Brief caption mismatch (<1.0s) is debounced and does not flicker.
            d.locator.captured_offset = 0.
            d.locator.caption = 'other'
            d.refresh()
            self.assertTrue(d.card.isVisible())
            self.assertIn(target, d.pending)
            # 4) Returning before debounce ends cancels mismatch timer.
            d.locator.caption = 'synthetic'
            d.refresh()
            self.assertEqual(entry.mismatch_since, 0.)
            # 5) Sustained mismatch hides card WITHOUT deleting it, and preserves revealed state.
            d.locator.caption = 'other'
            d.refresh()
            entry.mismatch_since = time.monotonic() - 1.1
            d.refresh()
            self.assertFalse(d.card.isVisible())
            self.assertIn(target, d.pending)
            # Returning to the original chat resumes with revealed=True intact.
            d.locator.caption = 'synthetic'
            d.refresh()
            self.assertTrue(d.card.isVisible())
            self.assertTrue(d.card.revealed)
            # 6) Explicit close button still dismisses permanently.
            d.dismiss()
            self.assertFalse(d.card.isVisible())
            self.assertNotIn(target, d.pending)

    def test_reader_find_keeps_previous_composer_when_focus_is_outside(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from composer import Probe, Reader, Target

        reader = Reader.__new__(Reader)
        reader.header = None
        reader.last = 0
        reader.ui, reader.u = Mock(), Mock()
        reader.ui.CreatePropertyConditionEx.side_effect = lambda prop, cls, flags: (cls,)
        reader.ui.CreateOrCondition.side_effect = lambda a, b: a + b
        reader.ui.RawViewWalker.GetParentElement.side_effect = lambda n: n.parent

        def node(cls, box, rid, parent=None):
            n = SimpleNamespace(CurrentClassName=cls, CurrentIsOffscreen=False,
                                CurrentName='', parent=parent, GetRuntimeId=Mock(return_value=rid))
            n.CurrentBoundingRectangle = SimpleNamespace(left=box[0], top=box[1], right=box[2], bottom=box[3])
            return n

        area_a = node('surface-composer a', (100, 700, 700, 780), [1, 1])
        area_b = node('surface-composer b', (800, 700, 1400, 780), [2, 2])
        reader.body = area_a
        reader.ui.GetFocusedElement.return_value = None
        hits = [area_a, area_b]
        reader.ui.ElementFromHandle.return_value.FindAll.return_value = SimpleNamespace(
            Length=len(hits), GetElement=hits.__getitem__)
        job = Target(self.host, 'agy', self.event, time.monotonic())
        self.assertTrue(reader.find(Probe(self.host, 'agy', (job,))))
        self.assertIs(reader.body, area_a)


if __name__ == '__main__':
    unittest.main()
