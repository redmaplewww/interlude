"""Difficulty follows each game independently. All records are in-memory."""
import unittest
from datetime import date,timedelta
from pathlib import Path
from unittest.mock import patch
from PySide6.QtQml import QJSEngine
from PySide6.QtWidgets import QApplication

from bridge import Bridge
from difficulty import BASES, LEVELS, SCHULTE
from scoring import trials
from study import Study
from training import Training,GAMES


class DifficultyTests(unittest.TestCase):
    def setUp(self):
        self.study=Study(':memory:')
        self.addCleanup(self.study.db.close)
        self.app=Bridge(self.study,'http://127.0.0.1')
        self.t=self.app.training

    def week(self,index):
        dt=date.today()+timedelta(days=7*index)
        class TestDay(date):
            @classmethod
            def today(cls):return dt
        return patch('course.date',TestDay)

    def configure(self,game,**kwargs):
        return self.app.apply('/game-difficulty',dict(game=game,**kwargs))

    def finish(self,s,bad=False):
        g=s['game']
        count=trials(g,s['level'],bool(s.get('task')))[0]
        self.assertEqual(s['rules']['count'],count)
        return self.t.finish(s,dict(hits=count,misses=count if bad else 0,ms=2000))

    def test_weekly_progression_all_courses(self):
        for key in ('balance','focus','memory','vision','switch'):
            self.t.configure(dict(self.t.config,plans=[key]))
            for i,curve in enumerate(((1,2,3,4),(2,3,4,4),(2,3,4,5),(3,4,5,6))):
                with self.week(i):
                    spec=self.t.pick('wb',True)
                    self.assertEqual(spec['level'],curve[0])
                    self.assertEqual(spec['base'],curve[0])
                    self.assertTrue(spec['adaptive'])
                    stats=self.t.stats()
                    self.assertEqual(stats['upcoming']['level'],curve[0])
                    self.assertEqual([b['level'] for b in stats['calendar']['current']['blocks']],list(curve))
                    self.assertEqual(stats['calendar']['weeks'][i]['base'],BASES[i])

    def test_plan_ignores_free_choice_and_holds_after_difficult_block(self):
        t=self.t
        t.configure(dict(t.config,plans=['vision'],adaptive=False,level=5))
        self.configure('grid',level=6,layout='irregular',mark='plain')
        self.assertEqual(t.start('grid',free=True)['level'],6)
        spec=t.pick('agy',True)
        self.assertEqual(spec['level'],1)
        self.assertEqual(spec['rules']['layout'],'regular')
        self.assertEqual(spec['rules']['mark'],'tint')
        for i in range(5):
            spec=t.pick('wb',True)
            count=spec['rules']['count']
            t.finish(spec,dict(hits=count if spec['game'] in ('grid','dual','pairs') else 0,misses=count,ms=3000))
        self.assertTrue(t.calendar.current()['hold'])
        self.assertEqual([b['level'] for b in t.stats()['calendar']['current']['blocks']],[1,1,2,3])
        for i in range(5):
            spec=t.pick('agy',True)
            self.assertEqual(spec['level'],1)
            self.finish(spec)
        self.assertEqual(t.pick('agy',True)['level'],2)
        self.assertEqual(Training(self.study).pick('wb',True)['level'],2)
        self.assertEqual(t.start('grid',free=True)['level'],6)
        self.assertEqual(t.start('flash',free=True)['level'],5)

    def test_good_runs_follow_the_daily_curve(self):
        levels=[]
        while self.t.calendar.current():
            s=self.t.pick('zcode',True)
            levels.append(s['level'])
            result=self.finish(s)
            next_task=self.t.calendar.current()
            if next_task:
                self.assertEqual(result['nextLevel'],next_task['level'])
        self.assertEqual(levels,[1]*5+[2]*5+[3]*5+[4]*5)
        self.assertEqual(self.t.after(True),'word')
        self.assertEqual(self.t.start('grid',free=True)['level'],2)

    def test_all_choices_persist_and_do_not_change_started_round(self):
        old=self.t.start('grid')
        for game in GAMES:
            with self.subTest(game=game):
                self.configure(game,level=6)
                self.assertEqual(self.t.start(game,free=True)['level'],6)
                d=self.t.stats()['difficulty'][game]
                self.assertEqual(len(set(d['tiers'])),LEVELS)
                self.assertEqual(d['tiers'][-1],d['rules']['info'])
        self.assertEqual(old['level'],1)
        self.finish(old)
        self.configure('grid',layout='regular',mark='plain')
        self.configure('dual',layout='irregular',mark='tint')
        fresh=Training(self.study)
        self.assertEqual(fresh.start('grid')['rules']['count'],64)
        self.assertEqual(fresh.start('grid')['rules']['layout'],'regular')
        self.assertEqual(fresh.start('dual')['rules']['count'],63)
        self.assertEqual(fresh.start('dual')['rules']['mark'],'tint')
        spec=self.t.start('grid')
        self.finish(spec)
        history=self.t.stats('grid',trend_level=6)
        self.assertEqual(history['trend']['rounds'][0]['detail'],spec['rules']['info'])
        self.assertEqual(history['history'][1]['level'],1)
        self.assertEqual(history['history'][0]['level'],6)
        self.assertIsNone(history['history'][0]['scoreDiff'])
        self.assertEqual(history['calendar']['current']['done'],1)

    def test_validation_and_no_progress_from_settings(self):
        prior=self.t.stats()
        for bad in (dict(game='unknown',level=1),dict(game='cookie',level=2),
                    dict(game='grid',level=7),dict(game='grid',level=-1),
                    dict(game='grid',level=True),dict(game='grid',level=1.5),
                    dict(game='grid',mark='invalid'),dict(game='grid',layout=None),
                    dict(game='flash',layout='irregular'),dict(game='corsi',mark='plain')):
            with self.assertRaises(ValueError):
                self.app.apply('/game-difficulty',bad)
        self.configure('grid',level=6)
        self.configure('grid',level=0)
        self.assertEqual(self.t.stats()['profile'],prior['profile'])
        self.assertEqual(self.t.stats()['calendar'],prior['calendar'])
        self.assertEqual(self.t.stats()['difficulty'],prior['difficulty'])

    def test_schulte_layout_and_taps_native_js(self):
        qt=QApplication.instance() or QApplication([])
        engine=QJSEngine()
        factory=engine.evaluate(Path(__file__).with_name('round.js').read_text(encoding='utf8')+'\ncreateRound;')
        for game in SCHULTE:
            for level in range(1,LEVELS+1):
                for layout,mark in [('regular','tint'),('irregular','plain')]:
                    self.configure(game,level=level,layout=layout,mark=mark)
                    spec=self.t.start(game,free=True)
                    r=factory.call([engine.toScriptValue(spec)])
                    def call(name,*args):
                        value=r.property(name).call([engine.toScriptValue(a) for a in args])
                        self.assertFalse(value.isError(),value.toString())
                        return value.toVariant()
                    cells=[a for a in call('frame')['items'] if a['id']>=0]
                    self.assertEqual(len(cells),spec['rules']['perBoard'])
                    self.assertEqual(len(cells)*spec['rules']['boards'],trials(game,level)[0])
                    self.assertEqual(len({round(a['w'],3) for a in cells})>1,layout=='irregular')
                    for n,a in enumerate(cells):
                        self.assertTrue(0<=a['x']<a['x']+a['w']<=400)
                        self.assertTrue(35<=a['y']<a['y']+a['h']<=310)
                        for b in cells[:n]:
                            self.assertTrue(a['x']>=b['x']+b['w'] or a['y']>=b['y']+b['h'] or
                                            b['x']>=a['x']+a['w'] or b['y']>=a['y']+a['h'])
                    one=next(a for a in cells if a['text']=='1' and a['fg']!='#c73550')
                    call('tap',one['id'])
                    frame=call('frame')
                    after=next(a for a in frame['items'] if a['id']==one['id'])
                    self.assertEqual(frame['hits'],1)
                    self.assertEqual(after['text'],'1')
                    self.assertEqual(after['bg']==one['bg'],mark=='plain')
                    call('tap',one['id'])
                    call('tick',300)
                    frame=call('frame')
                    self.assertEqual((frame['hits'],frame['misses']),(1,1))
                    self.assertFalse(any(a['text']=='✓' for a in frame['items']))
