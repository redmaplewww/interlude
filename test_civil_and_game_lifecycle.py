"""Regression tests for game auto-close, anti-freeze switch, and civil exam integration."""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
import unittest
from datetime import date
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSize
from PySide6.QtQml import QJSEngine
from PySide6.QtWidgets import QApplication

from bridge import Bridge, Handler, LocalServer
from civil_store import CivilStore
from composer import Surface
from desktop import (Desktop, STALE_TURN_UNTOUCHED_EXTRA, UNFOCUSED_GAME_TIMEOUT,
                     UNTOUCHED_GAME_TIMEOUT, gui)
from difficulty import options as difficulty_options, rules as difficulty_rules
from study import Study
from watchers import Submission


class _ProbeStub:
    caption = 'synthetic'

    def select(self, probe):
        self.job = probe
        if probe:
            view = Surface((100, 620, 850, 680), (1,), self.caption, True)
            self.result = probe, view, {j: self.caption for j in probe.jobs}, time.monotonic()
        return probe


class GameLifecycleAndCivilDesktopTests(unittest.TestCase):
    def setUp(self):
        self.study = Study(':memory:')
        self.civil = CivilStore(':memory:')
        self.addCleanup(self.study.db.close)
        self.addCleanup(self.civil.close)
        self.app = Bridge(self.study, 'http://127.0.0.1', civil=self.civil)
        self.qt = QApplication.instance() or QApplication([])
        self.host = 9123

    def _make_desktop(self):
        d = Desktop(self.app)
        d.timer.stop()
        d.card.move(-8000, -8000)
        return d

    def test_game_completion_auto_closes_after_3s_and_switches_cleanly(self):
        self.app.training.configure(dict(self.app.training.config, mode='games',
                                         pool=['odd'], frequency='once'))
        with patch('desktop.Locator', _ProbeStub), \
             patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui, 'IsWindow', return_value=True), \
             patch.object(gui, 'GetWindowLong', return_value=0), \
             patch.object(gui, 'GetForegroundWindow', return_value=self.host), \
             patch.object(gui, 'IsIconic', return_value=False), \
             patch.object(gui, 'SetWindowLong'), \
             patch.object(gui, 'GetWindow', return_value=self.host), \
             patch.object(Desktop, 'position', return_value=True):
            d = self._make_desktop()
            ev1 = Submission('agy', ('s1', 't1'), 's1', time.time())
            self.app.windows = {self.host: 'agy'}
            self.app.sources['agy'] = dict(state='working', count=2, kind='synthetic')
            self.app.turns['agy'] = {ev1.key}
            self.app.offer = self.host, ev1
            d.refresh()

            self.assertTrue(d.card.isVisible())
            self.assertIsNotNone(d.card.game_panel)
            self.assertTrue(bool(d.card.game_panel.close_btn.property('wordpauseCloseBtn')))

            # Simulate game completion while AGY still has background tasks running.
            entry = d.pending[d.target]
            spec = entry.card['spec']
            entry.card['result'] = dict(
                label='120 分 · +20 EXP', stats='ok', next='收起', award=None, auto_close=True
            )
            d.card.game_panel.bind(entry.card)
            self.assertTrue(d.card.game_panel.auto_close_timer.isActive())
            self.assertEqual(d.card.game_panel.auto_close_left, 3)

            # 1) Starting next manual game while previous result card is still open
            #    must clear the finished card and open the new game (never old result).
            self.app.apply('/offer', {'source': 'agy', 'game': 'stroop', 'free': True})
            d.refresh()
            self.assertTrue(d.card.isVisible())
            new_entry = d.pending[d.target]
            self.assertNotIn('result', new_entry.card)
            self.assertEqual(new_entry.card['spec']['game'], 'stroop')

            # 2) Finish the new game and let 3-second auto-close dismiss it cleanly.
            new_entry.card['result'] = dict(
                label='130 分 · +22 EXP', stats='ok', next='收起', award=None, auto_close=True
            )
            d.card.game_panel.bind(new_entry.card)
            for _ in range(3):
                d.card.game_panel._tick_auto_close()
            self.assertFalse(d.card.isVisible())
            self.assertFalse(d.pending)

            # 3) Anti-freeze: even if GamePanel entry is stale/desynced from ctrl.target,
            #    clicking begin() on a finished result card must force dismiss instead of hanging.
            d.card.game_panel.entry = {'spec': spec, 'result': {'label': 'stale', 'stats': ''}}
            d.card.game_panel.begin()
            self.assertIsNone(d.card.game_panel.entry)
            self.assertFalse(d.card.isVisible())

    def test_civil_desktop_popup_submit_next_and_auto_close(self):
        self.app.training.configure(dict(self.app.training.config, mode='civil', frequency='once'))
        with patch('desktop.Locator', _ProbeStub), \
             patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui, 'IsWindow', return_value=True), \
             patch.object(gui, 'GetWindowLong', return_value=0), \
             patch.object(gui, 'GetForegroundWindow', return_value=self.host), \
             patch.object(gui, 'IsIconic', return_value=False), \
             patch.object(gui, 'SetWindowLong'), \
             patch.object(gui, 'GetWindow', return_value=self.host), \
             patch.object(Desktop, 'position', return_value=True):
            d = self._make_desktop()
            ev = Submission('agy', ('sc1', 'tc1'), 'sc1', time.time())
            self.app.windows = {self.host: 'agy'}
            self.app.sources['agy'] = dict(state='working', count=1, kind='synthetic')
            self.app.turns['agy'] = {ev.key}
            self.app.offer = self.host, ev
            d.refresh()

            self.assertTrue(d.card.isVisible())
            self.assertIsNotNone(d.card.civil_panel)
            self.assertTrue(d.card.civil_panel.isVisible())
            self.assertLessEqual(d.card.sizeHint().height(), 455)
            self.assertLessEqual(d.card.civil_panel.height(), 424)
            self.assertTrue(self.app.popup_civil)
            first_id = d.card.civil_panel.entry['question']['id']

            # Answer the question -> shows explanation + starts 3s auto-close.
            d.card.civil_panel.choose('A')
            self.assertIn('result', d.card.civil_panel.entry)
            self.assertTrue(d.card.civil_panel.auto_close_timer.isActive())
            self.assertEqual(d.card.civil_panel.auto_close_left, 3)

            # Clicking "下一题" switches cleanly and cancels auto-close.
            d.card.civil_panel.next_question()
            self.assertNotEqual(d.card.civil_panel.entry['question']['id'], first_id)
            self.assertNotIn('result', d.card.civil_panel.entry)
            self.assertFalse(d.card.civil_panel.auto_close_timer.isActive())

            # Answer second question and let 3s timer auto-close.
            d.card.civil_panel.choose('B')
            for _ in range(3):
                d.card.civil_panel._tick_auto_close()
            self.assertFalse(d.card.isVisible())
            self.assertFalse(d.pending)

    # ---------------------------------------------------- blank_game_fix TC
    def _paint_colors(self, image):
        colors = set()
        step_x = max(1, image.width() // 32)
        step_y = max(1, image.height() // 32)
        for y in range(0, image.height(), step_y):
            for x in range(0, image.width(), step_x):
                colors.add(image.pixel(x, y))
        return colors

    def _open_offered_game(self, d, event, game='reverse'):
        self.app.windows = {self.host: 'agy'}
        self.app.sources['agy'] = dict(state='working', count=1, kind='synthetic')
        self.app.turns['agy'] = {event.key}
        self.app.offer = self.host, event
        d.refresh()
        return d.pending[d.target]

    def test_tc01_canvas_repaint_and_image_loader_waiters(self):
        root = Path(__file__).resolve().parent
        relax = (root / 'relax.js').read_text(encoding='utf-8')
        plans = (root / 'plans.js').read_text(encoding='utf-8')
        games = (root / 'games.js').read_text(encoding='utf-8')
        self.assertIn('clearRect', relax)
        self.assertIn('_waiters', relax)
        self.assertIn('image.onload', relax)
        draw_rest = plans[plans.index('function drawRest'):plans.index('function paint(')]
        self.assertIn('repaintRest()', draw_rest)
        self.assertIn('repaintRest', plans[plans.index('return {draw'):])
        self.assertIn('querySelectorAll(\'[data-relax]\')', plans)

        engine = QJSEngine()
        script = r"""
        const _calls={transform:0,clear:0,draw:0};
        const _images=[];
        function Image(){
          this.complete=false;this.naturalWidth=0;this._src='';
          const self=this;
          Object.defineProperty(this,'src',{
            get:function(){return self._src},
            set:function(v){self._src=v;_images.push(self)}
          });
        }
        function Ctx(){
          this.setTransform=function(){_calls.transform++};
          this.clearRect=function(){_calls.clear++};
          this.save=function(){};
          this.restore=function(){};
          this.translate=function(){};
          this.rotate=function(){};
          this.drawImage=function(){_calls.draw++};
        }
        const canvas={width:800,height:620,isConnected:true,getContext:function(){return new Ctx()}};
        """ + relax + r"""
        paintRest(canvas,{layers:[['night',200,155,400,310,0,1]]});
        const first={clear:_calls.clear,draw:_calls.draw,
          waiter:!!(_images[0]&&_images[0]._waiters&&_images[0]._waiters.has(canvas))};
        _images[0].complete=true;_images[0].naturalWidth=10;
        if(_images[0].onload)_images[0].onload();
        ({first:first,second:{clear:_calls.clear,draw:_calls.draw},transform:_calls.transform});
        """
        result = engine.evaluate(script)
        self.assertFalse(result.isError(), result.toString())
        value = result.toVariant()
        self.assertEqual(value['first']['clear'], 1)
        self.assertEqual(value['first']['draw'], 0)
        self.assertTrue(value['first']['waiter'])
        self.assertEqual(value['second']['clear'], 2)
        self.assertEqual(value['second']['draw'], 1)
        self.assertGreaterEqual(value['transform'], 1)

        for marker in ('forceRepaint', "visibilitychange", "'focus'", "'pageshow'",
                       "'cp-preview'", 'planner.repaintRest()'):
            self.assertIn(marker, games)

    def test_tc02_js_paused_frame_keeps_stimulus_and_desktop_clamp_markers(self):
        root = Path(__file__).resolve().parent
        relax = (root / 'relax.js').read_text(encoding='utf-8')
        round_js = (root / 'round.js').read_text(encoding='utf-8')
        games = (root / 'games.js').read_text(encoding='utf-8')
        engine = QJSEngine()
        factory = engine.evaluate(relax + '\n' + round_js + '\ncreateRound;', 'round.js')
        self.assertTrue(factory.isCallable(), factory.toString())
        cases = (
            ('corsi', difficulty_rules('corsi', 2, difficulty_options('corsi', 0))),
            ('reverse', difficulty_rules('reverse', 2, difficulty_options('reverse', 0))),
            ('back', difficulty_rules('back', 2, difficulty_options('back', 0))),
        )
        for game, rules in cases:
            spec = dict(game=game, level=2, rules=rules)
            round_obj = factory.call([engine.toScriptValue(spec)])
            self.assertFalse(round_obj.isError(), round_obj.toString())
            gap = rules['gap']
            round_obj.property('tick').call([engine.toScriptValue(gap * 0.9)])
            base = round_obj.property('frame').call().toVariant()
            paused = round_obj.property('frame').call(
                [engine.toScriptValue(True)]).toVariant()
            base_texts = [item['text'] for item in base['items']]
            paused_texts = [item['text'] for item in paused['items']]
            self.assertFalse(any('已暂停' in text for text in base_texts), game)
            self.assertTrue(any('已暂停' in text for text in paused_texts), game)
            if game == 'corsi':
                self.assertFalse(any(text == '●' for text in base_texts), game)
                self.assertTrue(any(text == '●' for text in paused_texts), game)
            elif game == 'reverse':
                big = [item for item in base['items'] if item['size'] == 82]
                big_paused = [item for item in paused['items'] if item['size'] == 82]
                self.assertTrue(big and big[0]['text'] == '', game)
                self.assertTrue(big_paused and big_paused[0]['text'].isdigit(), game)
            else:
                big = [item for item in base['items'] if item['size'] == 72]
                big_paused = [item for item in paused['items'] if item['size'] == 72]
                self.assertTrue(big and big[0]['text'] == '', game)
                self.assertTrue(big_paused and big_paused[0]['text'].isdigit(), game)

        self.assertIn('let blurred = false', games)
        self.assertIn('blurred = true', games)
        self.assertIn('blurred = false', games)
        self.assertIn('const paused = (document.hidden || blurred) && id < 0', games)
        self.assertIn('Math.min(Math.max(0, now - stamp), 100)', games)

    def test_tc03_close_dialog_and_unified_destroy_round(self):
        root = Path(__file__).resolve().parent
        games = (root / 'games.js').read_text(encoding='utf-8')
        app_js = (root / 'app.js').read_text(encoding='utf-8')
        for marker in ('window.closeGameDialog', 'function destroyRound()',
                       'cancelAnimationFrame(frameId)', 'frameId = 0', 'round = null',
                       'forceRepaint = null', 'clearTimeout(idleDestroyTimer)',
                       'board.replaceChildren()', 'dlg.onclose=()=>destroyRound()'):
            self.assertIn(marker, games)
        navigate = app_js[app_js.index('function navigate()'):app_js.index('function connectivity')]
        self.assertIn('if (currentView !== \'games\') window.closeGameDialog?.();', navigate)
        self.assertLess(navigate.index('window.closeGameDialog?.()'),
                        navigate.index("all('.page').forEach"))

    def test_tc04_desktop_game_resume_forces_repaint(self):
        self.app.training.configure(dict(self.app.training.config, mode='games',
                                         pool=['reverse'], frequency='once'))
        event = Submission('agy', ('tc04', 'round'), 'tc04', time.time())
        with patch('desktop.Locator', _ProbeStub), \
             patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui, 'IsWindow', return_value=True), \
             patch.object(gui, 'GetWindowLong', return_value=0), \
             patch.object(gui, 'GetForegroundWindow', return_value=self.host), \
             patch.object(gui, 'IsIconic', return_value=False), \
             patch.object(gui, 'SetWindowLong'), \
             patch.object(gui, 'GetWindow', return_value=self.host), \
             patch.object(Desktop, 'position', return_value=True):
            d = self._make_desktop()
            entry = self._open_offered_game(d, event)
            card = entry.card
            panel = d.card.game_panel
            self.assertIsNotNone(panel)
            panel.begin()
            self.assertIn('run', card)
            self.assertTrue(panel.timer.isActive())
            self.assertTrue(panel.board.items)

            d.suspend()
            self.assertFalse(d.card.isVisible())
            self.assertIn(entry.job, d.pending)

            d.refresh()
            self.assertTrue(d.card.isVisible())
            self.assertAlmostEqual(d.card.windowOpacity(), 1.0, places=3)
            self.assertTrue(panel.isVisible())
            self.assertTrue(panel.board.items)
            self.assertTrue(panel.timer.isActive())
            card_image = d.card.grab().toImage()
            self.assertFalse(card_image.isNull())
            self.assertGreater(len(self._paint_colors(card_image)), 1)
            board_image = panel.board.grab().toImage()
            self.assertFalse(board_image.isNull())
            self.assertGreater(len(self._paint_colors(board_image)), 1)
            d.dismiss()

    def test_tc05_desktop_fit_board_reset_and_safe_height(self):
        self.app.training.configure(dict(self.app.training.config, mode='games',
                                         pool=['reverse'], frequency='once'))
        event = Submission('agy', ('tc05', 'round'), 'tc05', time.time())
        with patch('desktop.Locator', _ProbeStub), \
             patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui, 'IsWindow', return_value=True), \
             patch.object(gui, 'GetWindowLong', return_value=0), \
             patch.object(gui, 'GetForegroundWindow', return_value=self.host), \
             patch.object(gui, 'IsIconic', return_value=False), \
             patch.object(gui, 'SetWindowLong'), \
             patch.object(gui, 'GetWindow', return_value=self.host), \
             patch.object(Desktop, 'position', return_value=True):
            d = self._make_desktop()
            entry = self._open_offered_game(d, event)
            panel = d.card.game_panel
            panel.begin()
            panel.fit_board(120)
            self.assertEqual(panel.board.height(), 194)
            self.assertEqual(panel.board.size(), QSize(round(194 * 400 / 310), 194))

            panel.bind(entry.card)
            self.assertEqual(panel.board.size(), QSize(400, 310))
            panel.fit_board(1000)
            self.assertEqual(panel.board.size(), QSize(400, 310))
            self.assertEqual(panel.board.height(), 310)

            d.card.hide()
            panel.fit_board(1000)
            self.assertEqual(panel.board.size(), QSize(400, 310))
            self.assertEqual(panel.board.height(), 310)
            d.dismiss()

    def test_tc06_desktop_unfocused_pause_frame_and_dt_clamp(self):
        self.app.training.configure(dict(self.app.training.config, mode='games',
                                         pool=['reverse'], frequency='once'))
        event = Submission('agy', ('tc06', 'round'), 'tc06', time.time())
        with patch('desktop.Locator', _ProbeStub), \
             patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui, 'IsWindow', return_value=True), \
             patch.object(gui, 'GetWindowLong', return_value=0), \
             patch.object(gui, 'GetForegroundWindow', return_value=self.host), \
             patch.object(gui, 'IsIconic', return_value=False), \
             patch.object(gui, 'SetWindowLong'), \
             patch.object(gui, 'GetWindow', return_value=self.host), \
             patch.object(Desktop, 'position', return_value=True):
            d = self._make_desktop()
            entry = self._open_offered_game(d, event)
            card = entry.card
            panel = d.card.game_panel
            panel.begin()
            panel.timer.stop()
            run = card['run']
            gap = card['spec']['rules']['gap']
            run.property('tick').call([panel.engine.toScriptValue(gap * 0.9)])
            blank = run.property('frame').call().toVariant()
            self.assertTrue(any(item['size'] == 82 and item['text'] == ''
                                for item in blank['items']))

            with patch.object(gui, 'GetForegroundWindow', return_value=54321):
                self.app.foreground = None
                panel.advance()
            self.assertIsNone(panel.stamp)
            texts = [item['text'] for item in panel.board.items]
            self.assertTrue(any(text.isdigit() for text in texts), texts)
            self.assertTrue(any('已暂停' in text for text in texts), texts)
            first_ms = run.property('frame').call().toVariant()['ms']
            with patch.object(gui, 'GetForegroundWindow', return_value=54321):
                panel.advance()
            second_ms = run.property('frame').call().toVariant()['ms']
            self.assertEqual(first_ms, second_ms)

            with patch.object(gui, 'GetForegroundWindow', return_value=self.host):
                self.app.foreground = 'agy'
                panel.stamp = time.monotonic() - 5.0
                panel.advance()
            recovered_ms = run.property('frame').call().toVariant()['ms']
            self.assertGreater(recovered_ms, second_ms)
            self.assertLessEqual(recovered_ms - second_ms, 101)
            d.dismiss()

    def test_tc07_desktop_full_destroy_game_and_civil(self):
        self.app.training.configure(dict(self.app.training.config, mode='games',
                                         pool=['reverse'], frequency='once'))
        event = Submission('agy', ('tc07', 'game'), 'tc07g', time.time())
        with patch('desktop.Locator', _ProbeStub), \
             patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui, 'IsWindow', return_value=True), \
             patch.object(gui, 'GetWindowLong', return_value=0), \
             patch.object(gui, 'GetForegroundWindow', return_value=self.host), \
             patch.object(gui, 'IsIconic', return_value=False), \
             patch.object(gui, 'SetWindowLong'), \
             patch.object(gui, 'GetWindow', return_value=self.host), \
             patch.object(Desktop, 'position', return_value=True):
            d = self._make_desktop()
            entry = self._open_offered_game(d, event)
            card = entry.card
            panel = d.card.game_panel
            panel.begin()
            self.assertIn('run', card)
            self.assertTrue(panel.timer.isActive())
            self.assertTrue(panel.board.items)
            panel.tap_watchdog.start(720)
            panel.auto_close_timer.start()

            d.dismiss()
            self.assertNotIn('run', card)
            self.assertIsNone(panel.entry)
            self.assertTrue(panel.isHidden())
            self.assertEqual(panel.board.items, [])
            self.assertEqual(panel.board.size(), QSize(400, 310))
            self.assertFalse(panel.timer.isActive())
            self.assertFalse(panel.tap_watchdog.isActive())
            self.assertFalse(panel.auto_close_timer.isActive())
            self.assertFalse(d.pending)

            self.app.training.configure(dict(self.app.training.config, mode='civil',
                                             frequency='once'))
            civil_event = Submission('agy', ('tc07', 'civil'), 'tc07c', time.time())
            self.app.turns['agy'] = {civil_event.key}
            self.app.sources['agy'] = dict(state='working', count=1, kind='synthetic')
            self.app.offer = self.host, civil_event
            d.refresh()
            civil = d.card.civil_panel
            self.assertIsNotNone(civil)
            self.assertTrue(civil.isVisible())
            self.assertTrue(civil.clock_timer.isActive())
            d.dismiss()
            self.assertIsNone(civil.entry)
            self.assertTrue(civil.isHidden())
            self.assertFalse(civil.clock_timer.isActive())
            self.assertFalse(d.pending)

    def test_tc08_untouched_game_intro_timeout_destroys(self):
        self.app.training.configure(dict(self.app.training.config, mode='games',
                                         pool=['reverse'], frequency='once'))
        event = Submission('agy', ('tc08a', 'intro'), 'tc08a', time.time())
        with patch('desktop.Locator', _ProbeStub), \
             patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui, 'IsWindow', return_value=True), \
             patch.object(gui, 'GetWindowLong', return_value=0), \
             patch.object(gui, 'GetForegroundWindow', return_value=self.host), \
             patch.object(gui, 'IsIconic', return_value=False), \
             patch.object(gui, 'SetWindowLong'), \
             patch.object(gui, 'GetWindow', return_value=self.host), \
             patch.object(Desktop, 'position', return_value=True):
            d = self._make_desktop()
            entry = self._open_offered_game(d, event)
            self.assertFalse(entry.touched)
            self.assertGreater(entry.shown_at, 0.)
            entry.shown_at = time.monotonic() - (UNTOUCHED_GAME_TIMEOUT + 1.0)
            d.refresh()
            self.assertFalse(d.pending)
            self.assertFalse(d.card.isVisible())
            panel = d.card.game_panel
            self.assertIsNotNone(panel)
            self.assertIsNone(panel.entry)
            self.assertTrue(panel.isHidden())

    def test_tc08_touched_or_fresh_card_survives(self):
        self.app.training.configure(dict(self.app.training.config, mode='games',
                                         pool=['reverse'], frequency='once'))
        event = Submission('agy', ('tc08b', 'fresh'), 'tc08b', time.time())
        with patch('desktop.Locator', _ProbeStub), \
             patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui, 'IsWindow', return_value=True), \
             patch.object(gui, 'GetWindowLong', return_value=0), \
             patch.object(gui, 'GetForegroundWindow', return_value=self.host), \
             patch.object(gui, 'IsIconic', return_value=False), \
             patch.object(gui, 'SetWindowLong'), \
             patch.object(gui, 'GetWindow', return_value=self.host), \
             patch.object(Desktop, 'position', return_value=True):
            d = self._make_desktop()
            entry = self._open_offered_game(d, event)
            d.refresh()
            self.assertIn(entry.job, d.pending)
            self.assertTrue(d.card.isVisible())
            d.touch()
            entry.shown_at = time.monotonic() - (UNTOUCHED_GAME_TIMEOUT + 5.0)
            d.refresh()
            self.assertIn(entry.job, d.pending)
            self.assertTrue(d.card.isVisible())
            d.dismiss()

    def test_tc08_unfocused_game_timeout_releases_run(self):
        self.app.training.configure(dict(self.app.training.config, mode='games',
                                         pool=['reverse'], frequency='once'))
        event = Submission('agy', ('tc08c', 'unfocused'), 'tc08c', time.time())
        with patch('desktop.Locator', _ProbeStub), \
             patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui, 'IsWindow', return_value=True), \
             patch.object(gui, 'GetWindowLong', return_value=0), \
             patch.object(gui, 'GetForegroundWindow', return_value=self.host), \
             patch.object(gui, 'IsIconic', return_value=False), \
             patch.object(gui, 'SetWindowLong'), \
             patch.object(gui, 'GetWindow', return_value=self.host), \
             patch.object(Desktop, 'position', return_value=True):
            d = self._make_desktop()
            entry = self._open_offered_game(d, event)
            card = entry.card
            panel = d.card.game_panel
            panel.begin()
            self.assertIn('run', card)
            now = time.monotonic()
            entry.last_activity_at = now - (UNFOCUSED_GAME_TIMEOUT + 1.0)
            entry.interacting_until = now - 0.1
            with patch.object(gui, 'GetForegroundWindow', return_value=54321):
                self.app.foreground = None
                d.refresh()
            self.assertNotIn(entry.job, d.pending)
            self.assertNotIn('run', card)
            self.assertFalse(d.card.isVisible())
            self.assertIsNone(panel.entry)
            self.assertTrue(panel.isHidden())
            self.assertFalse(panel.timer.isActive())

    def test_tc08_stale_turn_working_tab_untouched_destroys(self):
        self.app.training.configure(dict(self.app.training.config, mode='games',
                                         pool=['reverse'], frequency='once'))
        event = Submission('agy', ('tc08d', 'stale'), 'tc08d', time.time())
        with patch('desktop.Locator', _ProbeStub), \
             patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui, 'IsWindow', return_value=True), \
             patch.object(gui, 'GetWindowLong', return_value=0), \
             patch.object(gui, 'GetForegroundWindow', return_value=self.host), \
             patch.object(gui, 'IsIconic', return_value=False), \
             patch.object(gui, 'SetWindowLong'), \
             patch.object(gui, 'GetWindow', return_value=self.host), \
             patch.object(Desktop, 'position', return_value=True):
            d = self._make_desktop()
            entry = self._open_offered_game(d, event)
            stale = 3.0 + STALE_TURN_UNTOUCHED_EXTRA + 1.0
            self.app.turns['agy'] = set()
            self.app.sources['agy'] = dict(state='working', count=1, kind='synthetic')
            entry.touched = True
            entry.missing_since = time.monotonic() - stale
            d.refresh()
            self.assertIn(entry.job, d.pending)

            entry.touched = False
            entry.interacting_until = 0.
            entry.missing_since = time.monotonic() - stale
            d.refresh()
            self.assertNotIn(entry.job, d.pending)
            self.assertFalse(d.card.isVisible())


class CivilHttpAndModularFrontendTests(unittest.TestCase):
    def setUp(self):
        self.study = Study(':memory:')
        self.civil = CivilStore(':memory:')
        self.server = LocalServer(('127.0.0.1', 0), Handler)
        self.port = self.server.server_address[1]
        self.app = Bridge(self.study, f'http://127.0.0.1:{self.port}', civil=self.civil)
        self.server.app = self.app
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.app.topics.close()
        self.civil.close()
        self.study.db.close()

    def _req(self, method, path, body=None):
        conn = HTTPConnection('127.0.0.1', self.port, timeout=5)
        headers = {'Host': f'127.0.0.1:{self.port}'}
        payload = None
        if body is not None:
            headers['Content-Type'] = 'application/json'
            headers['X-Word-Pause'] = '1'
            payload = json.dumps(body).encode('utf-8')
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp.status, raw

    def test_civil_endpoints_and_modular_frontend_assets(self):
        status, html = self._req('GET', '/')
        self.assertEqual(status, 200)
        text = html.decode('utf-8')
        self.assertIn('data-module="vocab"', text)
        self.assertIn('data-module="games"', text)
        self.assertIn('data-module="civil"', text)
        self.assertIn('data-module="settings"', text)
        self.assertIn('id="vocabSubnav"', text)
        self.assertIn('<section id="civil"', text)

        for asset in ('/civil.js', '/civil.css'):
            st, _ = self._req('GET', asset)
            self.assertEqual(st, 200, asset)

        # Stats & next question
        st, raw = self._req('POST', '/civil-stats', {})
        self.assertEqual(st, 200)
        stats = json.loads(raw)
        self.assertEqual(stats['totalQuestions'], 204)
        for key in ('recent50Accuracy', 'trueOverallAccuracy', 'avgSeconds', 'bySubject',
                    'topicsBySubject', 'weakTopics', 'heatmap', 'mockHistory'):
            self.assertIn(key, stats)

        st, raw = self._req('POST', '/civil-next', {'subject': 'all', 'mode': 'smart'})
        self.assertEqual(st, 200)
        q = json.loads(raw)['question']
        self.assertTrue(q and q['id'])

        # Submit answer and verify mistake book flow when wrong
        st, raw = self._req('POST', '/civil-submit', {'questionId': q['id'], 'chosen': 'A', 'elapsedMs': 1500})
        self.assertEqual(st, 200)
        res1 = json.loads(raw)
        correct = res1['correctAnswer']
        wrong = 'B' if correct == 'A' else 'A'
        if res1['isCorrect']:
            st, raw = self._req('POST', '/civil-submit', {'questionId': q['id'], 'chosen': wrong, 'elapsedMs': 1200})
            self.assertEqual(st, 200)
            self.assertFalse(json.loads(raw)['isCorrect'])

        st, raw = self._req('POST', '/civil-mistakes', {'state': 'active'})
        self.assertEqual(st, 200)
        mistakes = json.loads(raw)['items']
        self.assertTrue(any(m['id'] == q['id'] for m in mistakes))

        # Favorite + custom question add & delete + export
        st, raw = self._req('POST', '/civil-favorite', {'questionId': q['id']})
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(raw)['isFavorite'])

        st, raw = self._req('POST', '/civil-add', {
            'subject': 'logic',
            'topic': '回归测试',
            'difficulty': 2,
            'stem': '测试题干：若 A 推出 B，且非 B，则可得？',
            'options': {'A': '非 A', 'B': 'A', 'C': 'B', 'D': '无法判断'},
            'answer': 'A',
            'explanation': '逆否命题等价。',
        })
        self.assertEqual(st, 200)
        new_id = json.loads(raw)['question']['id']

        st, raw = self._req('GET', '/civil-export?source=custom')
        self.assertEqual(st, 200)
        exported = json.loads(raw)
        self.assertTrue(any(item['id'] == new_id for item in exported['items']))

        st, _ = self._req('POST', '/civil-delete', {'questionId': new_id})
        self.assertEqual(st, 200)

        # Negative test: invalid choice rejected with 400
        st, _ = self._req('POST', '/civil-submit', {'questionId': q['id'], 'chosen': 'Z'})
        self.assertEqual(st, 400)

    def _question_answers(self):
        st, raw = self._req('POST', '/civil-questions', {'limit': 500, 'offset': 0})
        self.assertEqual(st, 200)
        payload = json.loads(raw)
        return payload, {item['id']: item['answer'] for item in payload['items']}

    def test_civil_204_material_mock_note_and_feedback(self):
        # 204 built-in questions across five subjects.
        st, raw = self._req('POST', '/civil-stats', {})
        self.assertEqual(st, 200)
        stats = json.loads(raw)
        self.assertEqual(stats['totalQuestions'], 204)
        self.assertEqual(len(stats['bySubject']), 5)
        self.assertEqual(len(stats['heatmap']), 84)
        for key in ('recent50Accuracy', 'trueOverallAccuracy', 'avgSeconds',
                    'topicsBySubject', 'weakTopics', 'mockHistory'):
            self.assertIn(key, stats)

        # One material + four linked questions share the same table and siblings.
        st, raw = self._req('POST', '/civil-next', {
            'subject': 'data', 'mode': 'smart', 'questionId': 'da-001'})
        self.assertEqual(st, 200)
        q = json.loads(raw)['question']
        self.assertEqual(q['id'], 'da-001')
        material = q['material']
        self.assertIsNotNone(material)
        self.assertEqual(material['id'], 'mat-01')
        self.assertTrue(material['title'])
        self.assertTrue(material['text'])
        self.assertEqual(material['table']['headers'], ['指标', '2023年数值', '比上年增长'])
        self.assertEqual(len(material['table']['rows']), 4)
        expected_sibs = ['da-001', 'da-002', 'da-003', 'da-004']
        self.assertEqual([s['id'] for s in q['materialSiblings']], expected_sibs)
        self.assertEqual([s['order'] for s in q['materialSiblings']], [1, 2, 3, 4])
        for sib_id in ('da-002', 'da-003', 'da-004'):
            st, raw = self._req('POST', '/civil-next', {'questionId': sib_id})
            self.assertEqual(st, 200)
            sib = json.loads(raw)['question']
            self.assertEqual(sib['id'], sib_id)
            self.assertEqual(sib['material']['id'], 'mat-01')
            self.assertEqual(sib['material']['title'], material['title'])
            self.assertEqual(sib['material']['table'], material['table'])
            self.assertEqual([s['id'] for s in sib['materialSiblings']], expected_sibs)

        # Submit feedback: keyPoint, recommended time, pace state and note.
        st, raw = self._req('POST', '/civil-submit', {
            'questionId': 'da-001', 'chosen': 'A', 'elapsedMs': 52000, 'mode': 'smart'})
        self.assertEqual(st, 200)
        feedback = json.loads(raw)
        for key in ('keyPoint', 'recommendedSeconds', 'paceState', 'note',
                    'nextReviewSeconds', 'correctAnswer', 'isCorrect', 'explanation'):
            self.assertIn(key, feedback)
        self.assertTrue(feedback['keyPoint'])
        self.assertGreater(feedback['recommendedSeconds'], 0)
        self.assertIn(feedback['paceState'], ('fast', 'normal', 'slow'))

        # Any question can be noted without first getting it wrong.
        st, raw = self._req('POST', '/civil-note', {'questionId': 'cs-010', 'note': '  公式先记牢  '})
        self.assertEqual(st, 200)
        saved_note = json.loads(raw)
        self.assertEqual(saved_note['questionId'], 'cs-010')
        self.assertEqual(saved_note['note'], '公式先记牢')
        st, raw = self._req('POST', '/civil-mistakes', {'scope': 'notes', 'limit': 10})
        self.assertEqual(st, 200)
        notes = json.loads(raw)
        self.assertTrue(any(item['id'] == 'cs-010' and item['note'] == '公式先记牢'
                            for item in notes['items']))
        self.assertGreaterEqual(notes['notedCount'], 1)
        st, raw = self._req('POST', '/civil-next', {'questionId': 'cs-010'})
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)['question']['note'], '公式先记牢')

        # Mock presets and grading.
        questions_payload, answer_map = self._question_answers()
        self.assertEqual(questions_payload['total'], 204)
        self.assertEqual(len(questions_payload['items']), 204)
        self.assertIn('topics', questions_payload)

        st, raw = self._req('POST', '/civil-mock-start', {'preset': 'quick10', 'subject': 'all'})
        self.assertEqual(st, 200)
        quick = json.loads(raw)
        self.assertEqual(quick['preset'], 'quick10')
        self.assertEqual(quick['totalCount'], 10)
        self.assertEqual(quick['durationSec'], 480)
        self.assertEqual(len(quick['questions']), 10)
        quick_answers = {}
        for idx, item in enumerate(quick['questions']):
            self.assertNotIn('answer', item)
            if idx < 6:
                quick_answers[item['id']] = answer_map[item['id']]
            elif idx < 8:
                quick_answers[item['id']] = next(
                    key for key in 'ABCD' if key != answer_map[item['id']])
        flagged_id = quick['questions'][0]['id']
        st, raw = self._req('POST', '/civil-mock-submit', {
            'sessionId': quick['sessionId'], 'answers': quick_answers,
            'elapsedMs': 90000, 'flags': {flagged_id: True}})
        self.assertEqual(st, 200)
        quick_report = json.loads(raw)
        self.assertEqual(quick_report['title'], quick['title'])
        self.assertEqual(quick_report['totalCount'], 10)
        self.assertEqual(quick_report['correctCount'], 6)
        self.assertEqual(quick_report['wrongCount'], 4)
        self.assertEqual(quick_report['answeredCount'], 8)
        self.assertEqual(quick_report['unansweredCount'], 2)
        self.assertEqual(quick_report['score'], 60)
        self.assertEqual(quick_report['accuracy'], 60.0)
        self.assertEqual(quick_report['elapsedSeconds'], 90.0)
        self.assertEqual(quick_report['durationSec'], 480)
        self.assertIn(flagged_id, quick_report['flags'])
        self.assertEqual(len(quick_report['questions']), 10)
        self.assertEqual(sum(1 for item in quick_report['questions'] if item['isUnanswered']), 2)
        for key in ('correctAnswer', 'keyPoint', 'explanation', 'chosen', 'isCorrect',
                    'isUnanswered', 'note', 'isFavorite', 'subject', 'subjectName', 'topic'):
            self.assertIn(key, quick_report['questions'][0])
        self.assertTrue(quick_report['weakTopics'])
        self.assertTrue(quick_report['bySubject'])
        for row in quick_report['bySubject']:
            self.assertIn('avgSeconds', row)
            self.assertIn('recommendedSeconds', row)
            self.assertGreater(row['recommendedSeconds'], 0)

        st, raw = self._req('POST', '/civil-stats', {})
        stats2 = json.loads(raw)
        self.assertTrue(any(item['sessionId'] == quick['sessionId']
                            for item in stats2['mockHistory']))

        st, raw = self._req('POST', '/civil-mock-start', {'preset': 'module15', 'subject': 'logic'})
        self.assertEqual(st, 200)
        module_mock = json.loads(raw)
        self.assertEqual(module_mock['totalCount'], 15)
        self.assertEqual(module_mock['durationSec'], 720)
        self.assertEqual(module_mock['subject'], 'logic')
        self.assertEqual(len(module_mock['questions']), 15)
        self.assertTrue(all(item['subject'] == 'logic' for item in module_mock['questions']))

        st, raw = self._req('POST', '/civil-mock-start', {'preset': 'mini20', 'subject': 'all'})
        self.assertEqual(st, 200)
        mini = json.loads(raw)
        self.assertEqual(mini['totalCount'], 20)
        self.assertEqual(mini['durationSec'], 1080)
        self.assertEqual(len(mini['questions']), 20)
        subject_counts = {}
        for item in mini['questions']:
            subject_counts[item['subject']] = subject_counts.get(item['subject'], 0) + 1
        self.assertEqual(subject_counts, {
            'commonsense': 4, 'verbal': 4, 'quant': 4, 'logic': 4, 'data': 4})
        data_items = [item for item in mini['questions'] if item['subject'] == 'data']
        self.assertTrue(all(item['material'] for item in data_items))
        self.assertEqual(len({item['material']['id'] for item in data_items}), 1)
        self.assertEqual(len(data_items[0]['materialSiblings']), 4)
        mini_answers = {item['id']: answer_map[item['id']] for item in mini['questions']}
        st, raw = self._req('POST', '/civil-mock-submit', {
            'sessionId': mini['sessionId'], 'answers': mini_answers, 'elapsedMs': 600000})
        self.assertEqual(st, 200)
        mini_report = json.loads(raw)
        self.assertEqual(mini_report['score'], 100)
        self.assertEqual(mini_report['accuracy'], 100.0)
        self.assertEqual(mini_report['correctCount'], 20)
        self.assertEqual(mini_report['wrongCount'], 0)
        self.assertEqual(mini_report['weakTopics'], [])
        self.assertEqual(len(mini_report['bySubject']), 5)
        self.assertTrue(all(row['total'] == 4 for row in mini_report['bySubject']))

    def test_civil_paste_parse_import_custom_edit_and_pagination(self):
        pasted = """1. 下列关于行政处罚的说法正确的是（ ）
A. 警告属于申诫罚
B. 罚款属于人身自由罚
C. 行政拘留可由派出所决定
D. 吊销许可证属于财产罚
答案：A
解析：警告是申诫罚，罚款和吊销许可证属于财产罚，行政拘留属于人身自由罚。
切入点：按处罚类型分类直接定位。

2. 根据民法典，下列属于民事法律行为有效要件的是（ ）
A. 行为人具有相应的民事行为能力
B. 意思表示真实
C. 不违反法律、行政法规的强制性规定
D. 以上均是
答案：D
解析：三项均为民事法律行为的有效要件。
"""
        st, raw = self._req('POST', '/civil-parse-text', {
            'text': pasted, 'subject': 'commonsense', 'topic': '真题导入测试'})
        self.assertEqual(st, 200)
        preview = json.loads(raw)
        self.assertEqual(preview['count'], 2)
        self.assertEqual(preview['errors'], [])
        self.assertEqual(len(preview['items']), 2)
        for item in preview['items']:
            self.assertEqual(item['subject'], 'commonsense')
            self.assertEqual(item['topic'], '真题导入测试')
            self.assertEqual(len(item['options']), 4)
            self.assertEqual([opt['key'] for opt in item['options']], ['A', 'B', 'C', 'D'])
        self.assertEqual(preview['items'][0]['answer'], 'A')
        self.assertIn('分类', preview['items'][0]['keyPoint'])
        self.assertEqual(preview['items'][1]['answer'], 'D')

        st, raw = self._req('POST', '/civil-import', {'items': preview['items']})
        self.assertEqual(st, 200)
        imported = json.loads(raw)
        self.assertEqual(imported['imported'], 2)
        self.assertEqual(imported['skipped'], 0)
        self.assertEqual(imported['errors'], [])
        self.assertEqual(imported['totalQuestions'], 206)

        st, raw = self._req('POST', '/civil-questions', {'source': 'custom', 'limit': 10})
        self.assertEqual(st, 200)
        custom_bank = json.loads(raw)
        self.assertEqual(custom_bank['total'], 2)
        self.assertTrue(all(item['source'] == 'custom' for item in custom_bank['items']))
        matching = [item for item in custom_bank['items'] if '行政处罚' in item['stem']]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0]['answer'], 'A')
        self.assertTrue(matching[0]['keyPoint'])

        # Pagination limits and offsets.
        st, raw = self._req('POST', '/civil-questions', {'limit': 10, 'offset': 10})
        self.assertEqual(st, 200)
        page = json.loads(raw)
        self.assertEqual(page['total'], 206)
        self.assertEqual(len(page['items']), 10)
        st, raw = self._req('POST', '/civil-questions', {'limit': 10, 'offset': 200})
        self.assertEqual(st, 200)
        tail = json.loads(raw)
        self.assertEqual(len(tail['items']), 6)

        # Custom add, edit and delete.
        st, raw = self._req('POST', '/civil-add', {
            'subject': 'verbal',
            'topic': '编辑测试',
            'difficulty': 2,
            'stem': '编辑测试原始题干：这段文字意在说明（ ）。',
            'options': {'A': '甲', 'B': '乙', 'C': '丙', 'D': '丁'},
            'answer': 'B',
            'explanation': '原始解析。',
            'keyPoint': '原始切入点。',
            'recommendedSeconds': 60,
        })
        self.assertEqual(st, 200)
        added = json.loads(raw)['question']
        custom_id = added['id']
        self.assertEqual(added['source'], 'custom')
        self.assertEqual(json.loads(raw)['totalQuestions'], 207)

        st, raw = self._req('POST', '/civil-update', {
            'questionId': custom_id,
            'stem': '编辑测试更新题干：这段文字意在强调（ ）。',
            'options': {'A': '甲', 'B': '乙', 'C': '丙', 'D': '丁'},
            'answer': 'C',
            'explanation': '更新后的解析。',
            'topic': '编辑测试考点',
            'difficulty': 3,
            'keyPoint': '更新后的切入点。',
            'recommendedSeconds': 75,
        })
        self.assertEqual(st, 200)
        updated = json.loads(raw)['question']
        self.assertEqual(updated['id'], custom_id)
        self.assertEqual(updated['stem'], '编辑测试更新题干：这段文字意在强调（ ）。')
        self.assertEqual(updated['answer'], 'C')
        self.assertEqual(updated['explanation'], '更新后的解析。')
        self.assertEqual(updated['topic'], '编辑测试考点')
        self.assertEqual(updated['difficulty'], 3)
        self.assertEqual(updated['keyPoint'], '更新后的切入点。')
        self.assertEqual(updated['recommendedSeconds'], 75)

        st, raw = self._req('POST', '/civil-questions', {'search': '编辑测试更新题干'})
        self.assertEqual(st, 200)
        found = json.loads(raw)
        self.assertTrue(any(item['id'] == custom_id for item in found['items']))

        st, raw = self._req('POST', '/civil-update', {'questionId': 'cs-001', 'stem': '改写'})
        self.assertEqual(st, 400)
        self.assertIn('内置题目不可修改', json.loads(raw)['error'])

        st, raw = self._req('POST', '/civil-delete', {'questionId': custom_id})
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(raw)['ok'])
        self.assertEqual(json.loads(raw)['totalQuestions'], 206)

    def test_civil_after_relay_end_to_end(self):
        cfg = dict(self.app.training.config, mode='plan', frequency='once',
                   wordsAfter=True, civilAfter=True, topicAfter=True, relaxAfter=False)
        st, raw = self._req('POST', '/game-config', cfg)
        self.assertEqual(st, 200)
        self.assertTrue(self.app.training.config['civilAfter'])

        today = date.today().isoformat()
        with self.study.db:
            self.study.db.execute(
                'INSERT OR REPLACE INTO course_settings VALUES(?,?)',
                (today, json.dumps({'starts': {}, 'extra': []})))
            self.study.db.execute('UPDATE course_limits SET rounds=0 WHERE day=?', (today,))
        self.assertIsNone(self.app.training.calendar.current())
        self.study.configure({'daily_goal': 1})
        st, raw = self._req('POST', '/civil-prefs', {'dailyGoal': 5})
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)['prefs']['dailyGoal'], 5)

        def game_stats():
            status_code, body = self._req('POST', '/game-stats', {})
            self.assertEqual(status_code, 200)
            return json.loads(body)

        self.assertEqual(game_stats()['after'], 'word')

        st, raw = self._req('GET', '/status')
        status = json.loads(raw)
        self.assertTrue(status['bridge']['training']['civilAfter'])
        self.assertEqual(set(status['civilSummary']), {
            'todayDone', 'dailyGoal', 'goalMet', 'activeMistakes', 'hasAvailable'})
        self.assertEqual(set(status['topicSummary']), {
            'todayTotal', 'dailyGoal', 'goalMet', 'due', 'hasAvailable'})
        self.assertEqual(status['civilSummary']['todayDone'], 0)
        self.assertEqual(status['civilSummary']['dailyGoal'], 5)
        self.assertFalse(status['civilSummary']['goalMet'])

        # Meeting the word goal hands over to civil practice.
        card = self.study.next_card()
        self.study.rate(card['word'], card['version'], 'known')
        self.assertEqual(game_stats()['after'], 'civil')

        # Civil stays active until its daily goal is met, then hands over to topic.
        st, raw = self._req('POST', '/civil-questions', {'limit': 10, 'offset': 0})
        self.assertEqual(st, 200)
        targets = json.loads(raw)['items'][:5]
        self.assertEqual(len(targets), 5)
        for index, item in enumerate(targets):
            st, raw = self._req('POST', '/civil-submit', {
                'questionId': item['id'], 'chosen': item['answer'], 'elapsedMs': 1500})
            self.assertEqual(st, 200)
            self.assertTrue(json.loads(raw)['isCorrect'])
            if index < 4:
                self.assertEqual(game_stats()['after'], 'civil')
        self.assertEqual(game_stats()['after'], 'topic')
        st, raw = self._req('GET', '/status')
        status2 = json.loads(raw)
        self.assertEqual(status2['civilSummary']['todayDone'], 5)
        self.assertTrue(status2['civilSummary']['goalMet'])
        self.assertTrue(status2['topicSummary']['hasAvailable'])

    def test_civil_frontend_five_views_syntax_and_markers(self):
        root = Path(__file__).resolve().parent
        script = (root / 'civil.js').read_text(encoding='utf-8')
        markers = (
            "const TABS = ['practice', 'mock', 'mistakes', 'bank', 'stats'];",
            'data-cv-tab="practice"', 'data-cv-tab="mock"', 'data-cv-tab="mistakes"',
            'data-cv-tab="bank"', 'data-cv-tab="stats"',
            '<table class="cv-data-table">', 'materialSiblings', 'data-cv-sibling',
            'data-mock-sibling', 'civil-mock-start', 'civil-mock-submit',
            'data-cv-scope', 'data-m-redo', '原地重做', '展开解析',
            'civil-parse-text', 'civil-import', 'civil-update', 'civil-note',
            'data-cv-attack-subject', '去突击', '近 12 周刷题热力图',
            'civil-export', 'cv-mock-grid', '/civil-export?scope=',
        )
        for marker in markers:
            self.assertIn(marker, script, marker)
        self.assertNotIn('A卷', script)
        self.assertNotIn('B卷', script)
        node = shutil.which('node')
        self.assertIsNotNone(node, 'node is required for --check')
        result = subprocess.run([node, '--check', 'civil.js'], cwd=str(root),
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
