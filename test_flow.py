"""End-to-end scheduling and award tests with isolated, synthetic submissions."""
import json
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from bridge import Bridge
from study import Study
from training import Training
from growth import profile
from scoring import trials

class FlowTests(unittest.TestCase):
    def setUp(self):
        self.study=Study(':memory:')
        self.addCleanup(self.study.db.close)
        self.app=Bridge(self.study,'http://127.0.0.1')
        self.t=self.app.training

    def complete_plan(self):
        t=self.t
        t.configure(dict(t.config,adaptive=False))
        for i in range(t.config['rounds']):
            spec=t.pick('wb',True)
            t.finish(spec,dict(hits=trials(spec['game'],spec['level'],True)[0],misses=0,ms=15000))
        self.assertIsNone(t.calendar.current())

    def test_full_day_before_any_words(self):
        t=self.t
        t.configure(dict(t.config,plans=['balance','focus'],extra=['odd'],adaptive=False,rounds=15))
        first=['grid','flash','flank','odd','corsi','sort','compare']
        second=['track','stroop','mirror','flash','dual','track','compare']
        for i,game in enumerate(first+second+['odd']):
            n=trials(game,i//5+1,True)[0]
            self.assertEqual(t.after(True),'train')
            spec=t.pick(('agy','zcode')[i%2],True)
            self.assertEqual(spec['game'],game)
            self.assertEqual(spec['task']['position'],i+1)
            r=t.finish(spec,dict(hits=n,misses=0,ms=30000))
            self.assertEqual(sum(r['delta']),r['exp'])
            self.assertEqual(sum(r['profile']['axes']),r['profile']['total'])
            self.assertEqual(r['levelUp'],r['profile']['level']>r['before']['level'])
            self.assertEqual(t.stats()['calendar']['current']['steps'][i]['exp'],r['exp'])
        self.assertEqual(t.after(True),'word')
        self.assertIsNone(t.pick('agy',True))
        self.assertIsNone(t.pick('zcode',True))
        t.configure(dict(t.config,extra=['odd','back']))
        self.assertEqual(t.stats()['calendar']['current']['total'],15)
        self.assertEqual(t.after(True),'word')
        self.assertIs(t.pick('agy',False),False)
        self.study.configure(dict(daily_goal=2))
        for today in (1,2,3):
            word=self.study.snapshot()['next']
            self.study.rate(word['id'],word['version'],'known')
            self.assertEqual(self.study.snapshot()['today'],today)
            self.assertEqual(t.after(True),'word')
            self.assertIsNone(t.pick('wb',True))
        t.configure(dict(t.config,relaxAfter=True,rest=['wrap']))
        self.assertIsNone(t.pick('agy',True))
        self.assertEqual(t.pick('agy',False)['game'],'wrap')
        class Tomorrow(date):
            @classmethod
            def today(cls):return date.today()+timedelta(days=1)
        with patch('course.date',Tomorrow):
            self.assertEqual(t.after(True),'train')
            self.assertEqual([s['game'] for s in t.stats()['calendar']['current']['steps'][-2:]],['odd','back'])

    def test_goal_never_overrides_extra_or_exhaustion(self):
        t=self.t
        self.study.configure(dict(daily_goal=1))
        self.study.choose(self.study.snapshot()['active'],1,2,False)
        t.configure(dict(t.config,relaxAfter=True,rest=['wrap'],adaptive=False))
        for _ in range(19):
            spec=t.pick('wb',True)
            t.finish(spec,dict(hits=trials(spec['game'],spec['level'],True)[0],misses=0,ms=5000))
        def grade():
            card=self.study.snapshot()['next']
            self.study.rate(card['id'],card['version'],'known')
        grade()
        self.assertEqual(t.stats()['after'],'train')
        t.configure(dict(t.config,extra=['odd']))
        self.assertEqual(t.stats()['after'],'train')
        final=t.pick('wb',True)
        self.assertEqual(final['game'],'odd')
        t.finish(final,dict(hits=final['rules']['count'],misses=0,ms=3000))
        self.assertEqual(t.stats()['after'],'word')
        t.configure(dict(t.config,wordsAfter=False))
        self.assertEqual(t.stats()['after'],'relax')
        t.configure(dict(t.config,wordsAfter=True))
        grade()
        self.assertIsNone(self.study.snapshot()['next'])
        self.assertEqual(t.stats()['after'],'relax')
        t.configure(dict(t.config,relaxAfter=False))
        self.assertEqual(t.stats()['after'],'end')

    def test_workbuddy_card_at_and_beyond_twenty_words(self):
        # Replay WorkBuddy lifecycle lines with no accessible editor. Go through
        # the real queue and Qt card without touching the user's Agent or data.
        from adapters import Adapters
        from desktop import Desktop,gui
        from runtime_events import RuntimeEvents
        qt=QApplication.instance() or QApplication([])
        app,t=self.app,self.t
        self.study.configure(dict(auto=True,wb=True,motion=False,daily_goal=20))
        self.complete_plan()
        for _ in range(20):
            card=self.study.snapshot()['next']
            self.study.rate(card['id'],card['version'],'known')
        self.assertEqual(self.study.snapshot()['today'],20)
        self.assertEqual(app.apply('/game-stats',{})['after'],'word')
        h=8111
        sid='12345678-1234-5678-90ab-abcdef123456'
        with tempfile.TemporaryDirectory() as folder, \
             patch('adapters.Observer',return_value=SimpleNamespace(samples={})), \
             patch('adapters.is_terminal',return_value=False),patch('runtime_events.cc_sessions',return_value={}), \
             patch('agent_windows.bounds',return_value=(50,50,1490,950)), \
             patch('desktop.Locator',return_value=SimpleNamespace(job=None,select=lambda _:None)), \
             patch('desktop.QSystemTrayIcon.show'),patch.object(gui,'IsWindow',return_value=True), \
             patch.object(gui,'GetWindowLong',return_value=0),patch.object(gui,'GetForegroundWindow',return_value=h), \
             patch.object(gui,'IsIconic',return_value=False),patch.object(gui,'SetWindowLong'), \
             patch.object(gui,'GetWindow',return_value=h),patch.object(Desktop,'position',return_value=True):
            adapter=Adapters(app)
            runtime=adapter.runtime=RuntimeEvents(wb=Path(folder)/'wb.db',roots=[],started=time.time()-1)
            runtime.wb_log=Path(folder)/'renderer.log'
            d=Desktop(app)
            d.timer.stop()
            d.card.move(-8000,-8000)
            def event(busy):
                msg=(f'[cl-cloud-guard] guard set convId={sid} status=working' if busy else
                     f'[cl-status-sync] id={sid} prevStatus=working nextStatus=completed')
                with runtime.wb_log.open('a',encoding='utf8') as log:
                    print(json.dumps(dict(timestamp=datetime.now(timezone.utc).isoformat(),message=[msg])),file=log)
                adapter.publish({h:('wb',app.started)},h)
                d.refresh()
            event(True)
            self.assertEqual(app.popup,'wb')
            self.assertTrue(d.card.word_panel.isVisible())
            self.assertIn('WorkBuddy',d.card.byline.text())
            d.card.grade('known')
            self.assertEqual(self.study.snapshot()['today'],21)
            self.assertFalse(d.pending)  # One card per task still applies.
            event(False)
            t.set_frequency(dict(frequency='continuous'))
            event(True)
            self.assertTrue(d.card.word_panel.isVisible())
            entry=d.pending[d.target]
            previous=entry.card['id']
            d.card.grade('known')
            self.assertTrue(entry.due)
            entry.due=time.monotonic()-.1
            d.refresh()
            self.assertTrue(d.card.word_panel.isVisible())
            self.assertNotEqual(entry.card['id'],previous)
            self.assertEqual(entry.shown,2)
            self.assertEqual(self.study.snapshot()['today'],22)
            event(False)
            # Completion is closed after the stable-idle grace period.
            entry.missing_since = time.monotonic() - 3.1
            d.refresh()
            self.assertFalse(d.card.isVisible())
            self.assertFalse(d.pending)

    def test_award_replay_migration(self):
        t=self.t
        args=dict(hits=27,misses=0,ms=1000)
        a=t.pick('agy',True)
        b=t.pick('zcode',True)
        award=t.finish(a,args)
        t.finish(b,args)
        self.assertEqual(t.stats()['calendar']['current']['done'],1)
        self.assertEqual(t.finish(a,args),award)
        self.assertEqual(t.stats()['profile']['total'],52)
        t.finish(t.start('cookie'),dict(hits=13,misses=0,ms=8000))
        with t.db:
            t.db.execute("DELETE FROM training_xp WHERE token=?",(a['token'],))
            t.db.execute("UPDATE game_rounds SET score=1000 WHERE token=?",(a['token'],))
        for _ in range(2):
            fresh=Training(self.study)
            self.assertEqual(fresh.stats()['profile']['total'],52)
            self.assertEqual(fresh.stats()['total'],2)
            self.assertEqual(fresh.stats()['calendar']['current']['steps'][0]['exp'],26)
        for n in range(100):
            goal=10*n*(n+7)
            self.assertEqual(profile([goal])['level'],n+1)
            if n:self.assertEqual(profile([goal-1])['level'],n)

    def test_frequency(self):
        t=self.t
        self.assertFalse(t.more(1))
        t.set_frequency(dict(frequency='count',perTask=4,gapSeconds=10))
        self.assertTrue(t.more(3))
        self.assertFalse(t.more(4))
        self.assertEqual(Training(self.study).config,t.config)
        for args in [dict(frequency='bad'),dict(perTask=1),dict(perTask=1000),dict(gapSeconds=0),dict(gapSeconds=61)]:
            with self.assertRaises(ValueError):t.set_frequency(args)
        t.set_frequency(dict(frequency='continuous'))
        self.assertTrue(t.more(1000))

    def test_points_by_game_and_difficulty(self):
        t=self.t
        t.configure(dict(t.config,mode='games',level=2,adaptive=False))
        def finish(game,hits,ms,misses=0):
            return t.finish(t.start(game),dict(hits=hits,misses=misses,ms=ms))
        first=finish('grid',32,40000)
        self.assertEqual(first['score'],192)
        self.assertIsNone(first['scoreDiff'])
        self.assertIsNone(finish('flank',9,12000)['scoreDiff'])
        t.configure(dict(t.config,level=3))
        self.assertIsNone(finish('grid',25,11000)['scoreDiff'])
        t.configure(dict(t.config,level=2))
        second=finish('grid',32,28000)
        self.assertGreater(second['score'],first['score'])
        self.assertEqual(second['scoreDiff'],second['score']-first['score'])
        self.assertEqual(second['exp'],first['exp'])
        third=finish('grid',32,28000,6)
        self.assertLess(third['scoreDiff'],0)
        self.assertEqual(third['recent'],[first['score'],second['score'],third['score']])
        self.assertEqual(t.stats()['history'][0]['scoreDiff'],third['scoreDiff'])
        for i in range(20):finish('grid',32,20000+i*600)
        trend=t.stats('grid',trend_level=2)['trend']
        self.assertEqual(trend['total'],23)
        self.assertEqual(trend['levels'],[2,3])
        self.assertEqual(len(trend['rounds']),20)
        earlier=t.stats('grid',trend_level=2,trend_page=1)['trend']
        self.assertEqual(len(earlier['rounds']),3)
        self.assertEqual(trend['rounds'][0]['scoreDiff'],trend['rounds'][0]['score']-third['score'])
        # Existing EXP-only records were saved with zero in the legacy score field.
        with t.db:t.db.execute('DELETE FROM game_points')
        self.assertEqual(Training(self.study).stats('grid',trend_level=2)['trend'],trend)
        self.assertEqual(Training(self.study).stats()['profile'],t.stats()['profile'])
        with self.assertRaises(ValueError):t.stats(trend_level=7)
        with self.assertRaises(ValueError):t.stats(trend_page=-1)

    def test_native_chain(self):
        from desktop import Desktop,gui
        from composer import Surface
        from watchers import Submission
        qt=QApplication.instance() or QApplication([])
        app,t=self.app,self.t
        app.study.configure(dict(auto=True,motion=False,agy=True,zcode=True,daily_goal=1))
        host=8111
        class ProbeStub:
            caption='session'
            def select(self,probe):
                self.job=probe
                if probe:
                    view=Surface((100,620,850,680),(1,),self.caption,True)
                    self.result=probe,view,{j:'session' for j in probe.jobs},time.monotonic()
                return probe
        with patch('desktop.Locator',ProbeStub),patch('desktop.QSystemTrayIcon.show'), \
             patch.object(gui,'IsWindow',return_value=True),patch.object(gui,'GetWindowLong',return_value=0), \
             patch.object(gui,'GetForegroundWindow',return_value=host), \
             patch.object(gui,'IsIconic',return_value=False),patch.object(gui,'SetWindowLong'), \
             patch.object(gui,'GetWindow',return_value=host),patch.object(Desktop,'position',return_value=True):
            d=Desktop(app)
            d.timer.stop()
            d.card.move(-8000,-8000)
            def task(source):
                app.windows={host:source}
                ev=Submission(source,('s',str(time.time_ns())),'s',time.time())
                app.turns[source]={ev.key}
                app.offer=host,ev
                d.refresh()
                return d.pending[d.target]
            t.set_frequency(dict(frequency='count',perTask=4))
            # Finish the day's 15th round (a chosen extra) in AGY.
            t.configure(dict(t.config,rounds=15,adaptive=False,extra=['flash']))
            for _ in range(14):
                game=t.calendar.current()['game']
                spec=t.start(game)
                t.finish(spec,dict(hits=spec['rules']['count'],misses=0,ms=3000))
            entry=task('agy')
            panel=d.card.game_panel
            self.assertEqual(entry.shown,1)
            panel.break_btn.click()
            self.assertTrue(d.card.picker.isVisible())
            d.card.picker.options['wrap'].click()
            self.assertTrue(panel.board.isVisible())
            self.assertEqual(panel.entry['spec']['game'],'wrap')
            rest_run=panel.entry['run']
            panel.advance(0)
            panel.back.click()
            self.assertEqual(panel.entry['spec']['game'],'flash')
            self.assertEqual(entry.shown,1)
            panel.start.click()
            run=panel.entry['run']
            panel.break_btn.click()
            self.assertIs(rest_run,panel.entry['run'])
            for i in range(1,35):panel.advance(i)
            panel.entry['run'].property('tick').call([panel.engine.toScriptValue(1200)])
            panel.advance()
            self.assertIn('result',panel.entry)
            self.assertTrue(entry.due)
            self.assertEqual(t.stats()['total'],14)
            self.assertEqual(t.stats()['calendar']['current']['done'],14)
            self.assertEqual(t.stats()['calendar']['current']['spentMs'],42000)
            self.assertEqual(t.stats()['calendar']['rests'],1)
            self.assertFalse(panel.back.isVisible())
            self.assertFalse(panel.break_btn.isVisible())
            panel.back.click()
            self.assertIn('result',panel.entry)
            panel.start.click()
            d.refresh()
            self.assertEqual(entry.shown,2)
            self.assertIs(run,panel.entry['run'])
            rules=panel.entry['spec']['rules']
            for i in range(rules['boards']):
                if i:
                    run.property('tick').call([panel.engine.toScriptValue(400)])
                run.property('tick').call([panel.engine.toScriptValue(6000)])
                panel.advance()
                for item in [a for a in panel.board.items if a['id']>=0][:rules['perBoard']]:
                    panel.advance(item['id'])
                run.property('tick').call([panel.engine.toScriptValue(800)])
                panel.advance()
            self.assertTrue(panel.receipt.isVisible())
            self.assertFalse(panel.receipt.grab().isNull())
            self.assertTrue(entry.due)
            self.assertIn('score',panel.receipt.award)
            panel.break_btn.click()
            self.assertFalse(d.card.picker.isVisible())
            self.assertTrue(entry.due)
            panel.start.click()
            d.refresh()
            self.assertTrue(d.card.word_panel.isVisible())
            self.assertEqual(entry.shown,3)
            d.locator.caption='other'
            d.refresh()
            d.locator.caption='session'
            d.refresh()
            self.assertEqual(entry.shown,3)
            d.card.grade('known')
            self.assertTrue(entry.due)
            d.refresh()
            self.assertFalse(d.card.isVisible())
            entry.due=time.monotonic()-.1
            d.refresh()
            self.assertEqual(entry.shown,4)
            d.card.master()
            self.assertFalse(d.pending)
            # A capped receipt cannot create another game in-place.
            t.configure(dict(t.config,rounds=20,frequency='once',extra=['flash','flank','odd']))
            for _ in range(3):
                game=t.calendar.current()['game']
                spec=t.start(game)
                t.finish(spec,dict(hits=spec['rules']['count'],misses=0,ms=4000))
            entry=task('agy')
            self.assertEqual(entry.shown,1)
            self.assertEqual(panel.entry['spec']['game'],'flank')
            self.assertIn('19/20',panel.level.text())
            self.assertIn('第 4 / 4 组',panel.info.text())
            panel.start.click()
            run=panel.entry['run']
            for _ in range(panel.entry['spec']['rules']['count']):
                panel.advance(next(item['id'] for item in panel.board.items if item['id']>=0))
                run.property('tick').call([panel.engine.toScriptValue(800)])
                panel.advance()
            self.assertIn('收起',panel.start.text())
            self.assertTrue(panel.break_btn.isHidden())
            self.assertFalse(entry.due)
            last_event=d.target.event
            d.choose_rest()
            self.assertIn('result',entry.card)
            panel.start.click()
            self.assertFalse(d.pending)
            self.assertFalse(d.card.isVisible())
            app.offer=host,last_event
            d.refresh()
            self.assertFalse(d.pending)
            self.assertEqual(t.calendar.current()['game'],'odd')
            self.assertEqual(entry.shown,1)
            self.assertFalse(entry.due)
            task('agy')
            self.assertEqual(panel.entry['spec']['game'],'odd')
            self.assertTrue(panel.start.isVisible())
            app.turns['agy']=set()
            app.sources['agy']=dict(state='idle',count=0,kind='synthetic')
            d.refresh()
            d.pending[d.target].missing_since = time.monotonic() - 3.1
            d.refresh()
            self.assertFalse(d.card.isVisible())
            self.assertFalse(d.pending)
            t.configure(dict(t.config,mode='words',frequency='once'))
            entry=task('zcode')
            self.assertEqual(entry.shown,1)
            word=entry.card
            today=self.study.snapshot()['today']
            d.card.flip()
            d.card.break_btn.click()
            d.refresh()
            d.card.picker.options['random'].click()
            self.assertTrue(panel.entry['spec']['relax'])
            d.locator.caption='other'
            d.refresh()
            d.locator.caption='session'
            d.refresh()
            panel.back.click()
            self.assertIs(entry.card,word)
            self.assertTrue(d.card.revealed)
            self.assertEqual(self.study.snapshot()['today'],today)
            self.assertEqual(entry.shown,1)
            d.card.grade('known')
            self.assertFalse(d.pending)
            t.set_frequency(dict(frequency='continuous'))
            entry=task('zcode')
            for n in range(1,5):
                d.refresh()
                self.assertEqual(entry.shown,n)
                d.card.grade('known')
                self.assertTrue(entry.due)
                entry.due=time.monotonic()-.1
            app.turns['zcode']=set()
            app.sources['zcode']=dict(state='idle',count=0,kind='synthetic')
            d.refresh()
            d.pending[d.target].missing_since = time.monotonic() - 3.1
            d.refresh()
            self.assertFalse(d.pending)
            self.assertFalse(d.card.isVisible())
            task('agy')
            d.dismiss()
            d.refresh()
            self.assertFalse(d.pending)
            app.request='agy'
            app.request_until=time.monotonic()+30
            d.refresh()
            self.assertTrue(d.manual)
            self.assertEqual(d.pending[d.target].shown,0)
            d.card.grade('known')
            self.assertFalse(d.pending)

