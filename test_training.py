"""All fixtures use in-memory SQLite and synthetic windows. No real Agent submissions."""
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import date

from PySide6.QtWidgets import QApplication
from PySide6.QtQml import QJSEngine
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from bridge import Bridge
from study import Study
from training import Training, DEFAULT, GAMES

class GameTests(unittest.TestCase):
    def setUp(self):
        self.study=Study(':memory:')
        self.t=Training(self.study)
        self.addCleanup(self.study.db.close)

    def test_modes(self):
        self.t.configure(dict(DEFAULT,mode='mix',pool=['grid']))
        self.assertEqual(self.t.pick('agy',True)['game'],'grid')
        self.assertEqual(self.t.pick('zcode',True)['game'],'grid')
        self.assertEqual(self.t.config['mode'],'plan')
        self.assertEqual(self.t.pick('zcode',True)['game'],'grid')
        self.assertEqual(self.t.pick('agy',True)['game'],'grid')
        self.assertEqual(self.t.pick('zcode',False)['game'],'grid')
        self.t.configure(dict(DEFAULT,mode='words'))
        self.assertIsNone(self.t.pick('agy',False))
        self.t.configure(dict(DEFAULT,mode='games',pool=['track','dual']))
        ids=[self.t.pick('zcode',True)['game'] for _ in range(12)]
        self.assertEqual(set(ids),{'track','dual'})
        self.assertTrue(all(x!=y for x,y in zip(ids,ids[1:])))
        self.assertEqual(Training(self.study).config,self.t.config)
        for bad in [dict(pool=[]),dict(pool=['fake']),dict(level=0),dict(mode='bad')]:
            with self.assertRaises(ValueError):
                self.t.configure(dict(DEFAULT,**bad))

    def test_history_and_difficulty(self):
        self.t.configure(dict(DEFAULT,mode='games'))
        word=self.study.snapshot()['next']
        for expected in (2,3):
            s=self.t.start('grid')
            args=dict(token=s['token'],hits=32,misses=0,ms=16000)
            r=self.t.submit(args)
            self.assertEqual(r['nextLevel'],expected)
            self.assertEqual(self.t.submit(args),r)
        self.assertEqual(self.t.start('flank')['level'],2)
        self.assertEqual(Training(self.study).start('grid',free=True)['level'],3)
        s=self.t.start('grid','agy')
        self.assertEqual(self.t.finish(s,dict(hits=25,misses=50,ms=40000))['nextLevel'],2)
        self.t.configure(dict(DEFAULT,mode='games',adaptive=False,level=1))
        for i in range(9):
            s=self.t.start('grid','zcode')
            self.assertEqual(self.t.finish(s,dict(hits=27,misses=0,ms=27000))['nextLevel'],1)
        self.t.configure(dict(DEFAULT,mode='games'))
        self.assertEqual(self.t.start('grid')['level'],2)
        self.assertEqual(self.t.stats('flank')['total'],0)
        stats=self.t.stats('grid',1)
        self.assertEqual(len(stats['history']),2)
        self.assertEqual(stats['days'][-1],dict(day=date.today().isoformat(),count=12))
        self.assertEqual(stats['bestExp'],30)
        self.assertEqual(stats['earned'],stats['profile']['total'])
        self.assertEqual(word['id'],self.study.snapshot()['next']['id'])
        with self.assertRaises(ValueError):
            self.t.submit(dict(token='fake',hits=16,misses=0,ms=15000))
        with self.assertRaises(ValueError):
            self.t.finish(self.t.start('grid'),dict(hits=1,misses=0,ms=15000))

    def test_qt_engine_every_game_and_level(self):
        qt=QApplication.instance() or QApplication([])
        engine=QJSEngine()
        src=Path(__file__).with_name('round.js').read_text(encoding='utf-8')
        # Expose the next correct answer ONLY in this isolated engine.
        test=src.replace('return {tick,tap,frame};', '''return {tick,tap,frame, solve(){
          if(test)return answer;
          if(g==='grid'||g==='dual')return nums.indexOf(target());
          if(g==='pairs')return chosen<0?step:l+1+answers.indexOf(step);
          return path[step];
        }};''')
        test=test.replace('return {tick:tick,tap:tap,frame:frame};',
                          'return {tick,tap,frame,solve(){return board.solve();}};')
        factory=engine.evaluate(test+'\ncreateRound;')
        self.assertTrue(factory.isCallable(),factory.toString())
        for g in GAMES:
            for level in range(1,7):
                with self.subTest(g=g,level=level):
                    self.t.configure(dict(DEFAULT,adaptive=False,level=level))
                    s=self.t.start(g,free=True)
                    self.assertEqual(s['level'],level)
                    run=factory.call([engine.toScriptValue(s)])
                    def call(k,*args):
                        val=run.property(k).call([engine.toScriptValue(a) for a in args])
                        self.assertFalse(val.isError(),val.toString())
                        return val.toVariant()
                    if g in ('corsi','flash','track','back','reverse'):
                        self.assertFalse(any(x['id']>=0 for x in call('frame')['items']))
                        call('tick',6000)
                    for _ in range(100):
                        st=call('frame')
                        if st.get('done'):break
                        if not any(x['id']>=0 for x in st['items']):
                            call('tick',6000)
                            continue
                        answer=call('solve')
                        self.assertIn(answer,[x['id'] for x in st['items']])
                        call('tap',answer)
                        call('tick',630.25)
                    self.assertTrue(st.get('done'))
                    self.assertEqual(st['misses'],0)
                    self.assertEqual(st['hits'],s['rules']['count'])
                    self.t.finish(s,st)
        self.assertEqual(self.t.stats()['total'],len(GAMES)*6)

    def test_native_popup_lifecycle(self):
        from desktop import Desktop,gui
        from composer import Surface
        from watchers import Submission
        qt=QApplication.instance() or QApplication([])
        app=Bridge(self.study,'http://127.0.0.1')
        app.training.configure(dict(DEFAULT,mode='games',pool=['grid']))
        app.study.configure(dict(auto=True,motion=False,agy=True,zcode=True))
        host=8111
        class ProbeStub:
            caption='session'
            def select(self,probe):
                self.job=probe
                if probe:
                    v=Surface((100,620,850,680),(1,),self.caption,True)
                    self.result=probe,v,{j:'session' for j in probe.jobs},time.monotonic()
                return probe
        with patch('desktop.Locator',ProbeStub),patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui,'IsWindow',return_value=True),patch.object(gui,'GetWindowLong',return_value=0), \
             patch.object(gui,'GetForegroundWindow',return_value=host) as fg, \
             patch.object(gui,'IsIconic',return_value=False),patch.object(gui,'SetWindowLong'), \
             patch.object(gui,'GetWindow',return_value=host),patch.object(Desktop,'position',return_value=True):
            d=Desktop(app)
            d.timer.stop()
            d.card.move(-8000,-8000)
            for source in ('agy','zcode'):
                app.windows={host:source}
                ev=Submission(source,('s','t'),'s',time.time())
                app.turns[source]={ev.key}
                app.offer=host,ev
                d.refresh()
                self.assertEqual(app.popup_game,'grid')
                panel=d.card.game_panel
                self.assertTrue(panel.isVisible())
                panel.start.click()
                self.assertTrue(panel.board.isVisible())
                self.assertTrue(panel.board.items)
                def click(label):
                    item=next(a for a in panel.board.items if a['text']==str(label))
                    QTest.mouseClick(panel.board,Qt.LeftButton,pos=QPoint(round(item['x']+10),round(item['y']+10)))
                click(1)
                fg.return_value=9999
                d.refresh()
                self.assertTrue(d.card.isVisible())
                fg.return_value=host
                d.locator.caption='other'
                d.refresh()
                self.assertTrue(d.card.isVisible())
                entry=d.pending[d.target]
                entry.mismatch_since=time.monotonic()-1.1
                entry.interacting_until=time.monotonic()-.1
                d.refresh()
                self.assertFalse(d.card.isVisible())
                d.locator.caption='session'
                d.refresh()
                self.assertEqual(panel.entry['run'].property('frame').call().toVariant()['hits'],1)
                for i in range(2,17):click(i)
                self.assertNotIn('result',panel.entry)
                panel.entry['run'].property('tick').call([panel.engine.toScriptValue(350)])
                panel.advance()
                for i in range(1,17):click(i)
                self.assertIn('result',panel.entry)
                self.assertEqual(app.training.stats()['history'][0]['source'],source)
                panel.start.click()
                app.turns[source]=set()
                d.refresh()
                self.assertFalse(d.card.isVisible())
                self.assertFalse(d.pending)
            self.assertEqual(app.training.stats()['total'],2)
            d.card.load(app.study.snapshot()['next'],'agy',False)
            self.assertFalse(d.card.word_panel.isHidden())
            self.assertTrue(d.card.game_panel.isHidden())
            d.dismiss()

    def test_calendar_and_relax_isolation(self):
        self.t.configure(dict(DEFAULT,mode='plan',plans=['focus','memory'],extra=['odd'],
                              rest=['cookie','wrap'],wordsAfter=True,relaxAfter=True))
        row=self.t.stats()['calendar']['current']
        self.assertEqual(row['steps'][0]['game'],'flank')
        spec=self.t.pick('agy',True)
        self.assertEqual(spec['task']['position'],1)
        # One finished planned game advances the immutable step, without touching SRS.
        r=self.t.finish(spec,dict(hits=8,misses=0,ms=1000))
        self.assertEqual(self.t.stats()['calendar']['current']['steps'][0]['done'],True)
        self.assertEqual(self.t.start('cookie')['relax'],True)
        self.assertEqual(self.t.stats()['calendar']['rests'],0)

    def test_next_game_clears_previous_board_and_runs_when_host_unfocused(self):
        from desktop import Desktop, Card, gui
        from composer import Surface
        from watchers import Submission
        qt = QApplication.instance() or QApplication([])
        app = Bridge(self.study, 'http://127.0.0.1')
        app.training.configure(dict(DEFAULT, mode='relax', rest=['cookie']))
        app.study.configure(dict(auto=True, motion=False, agy=True))
        host = 8112

        class ProbeStub:
            caption = 'session'
            def select(self, probe):
                self.job = probe
                if probe:
                    v = Surface((100, 620, 850, 680), (1,), self.caption, True)
                    self.result = probe, v, {j: 'session' for j in probe.jobs}, time.monotonic()
                return probe

        with patch('desktop.Locator', ProbeStub), patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui, 'IsWindow', return_value=True), patch.object(gui, 'GetWindowLong', return_value=0), \
             patch.object(gui, 'GetForegroundWindow', return_value=host) as fg, \
             patch.object(gui, 'IsIconic', return_value=False), patch.object(gui, 'SetWindowLong'), \
             patch.object(gui, 'GetWindow', return_value=host), patch.object(Desktop, 'position', return_value=True):
            d = Desktop(app)
            d.timer.stop()
            d.card.move(-8000, -8000)
            app.windows = {host: 'agy'}

            def submit(tag):
                ev = Submission('agy', ('s', tag), 's', time.time())
                app.turns['agy'] = {ev.key}
                app.offer = host, ev
                d.refresh()

            # 1) Finish a relax game (populates board.layers, ends with empty clickable items).
            submit('t1')
            panel = d.card.game_panel
            panel.start.click()
            self.assertTrue(panel.board.layers)
            for i in range(13):
                panel.advance(i)
            panel.entry['run'].property('tick').call([panel.engine.toScriptValue(1500)])
            panel.advance()
            self.assertIn('result', panel.entry)
            self.assertEqual(panel.board.layers, [])
            self.assertEqual(panel.board.items, [])
            panel.start.click()

            # 2) Next game pops up, then an unrelated window takes focus while popup stays visible.
            app.training.configure(dict(DEFAULT, mode='games', pool=['stroop'], adaptive=False, level=2))
            submit('t2')
            self.assertEqual(panel.entry['spec']['game'], 'stroop')
            fg.return_value = 9999
            d.refresh()
            self.assertIsNone(app.foreground)
            self.assertTrue(d.card.isVisible())

            # 3) Clicking Start must immediately render stroop (not cookie) and advance after tapping.
            panel.start.click()
            self.assertTrue(panel.board.isVisible())
            self.assertEqual(panel.board.layers, [])
            title = next(a['text'] for a in panel.board.items if a['y'] == 0)
            self.assertIn('选字体颜色', title)
            self.assertIn('1 / 7', title)
            choice = next(a for a in panel.board.items if a['id'] >= 0)
            QTest.mouseClick(panel.board, Qt.LeftButton, pos=QPoint(round(choice['x'] + 10), round(choice['y'] + 10)))
            QTest.qWait(700)
            QApplication.processEvents()
            next_title = next(a['text'] for a in panel.board.items if a['y'] == 0)
            self.assertIn('2 / 7', next_title)

            # 4) Switching to another window mid-game still pauses the game clock cleanly.
            fg.return_value = 7777
            panel.advance()
            self.assertIsNone(panel.stamp)

            # 5) Recreating Card on the same controller reuses QJSEngine/factory without SyntaxError.
            rebuilt = Card(d)
            rebuilt.move(-8000, -8000)
            rebuilt.load(d.game_card(app.training.start('grid', 'agy', free=True)), 'agy', False)
            self.assertIs(rebuilt.game_panel.factory, panel.factory)
            d.dismiss()


