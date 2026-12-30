"""Training time, progress, calendar and upgrades, in memory only."""
from datetime import date, timedelta
from unittest import TestCase
from unittest.mock import patch

from course import INDEX, Calendar, rotation
from scoring import trials
from training import Training
from study import Study


class RoutineTests(TestCase):
    def setUp(self):
        self.study=Study(':memory:')
        self.addCleanup(self.study.db.close)
        self.t=Training(self.study)
        self.today=date.today()

    def finish(self,ms=15000,spec=None):
        t=self.t
        spec=spec or t.pick('wb',True)
        t.finish(spec,dict(hits=trials(spec['game'],spec['level'],True)[0],misses=0,ms=ms))

    def row(self):
        return self.t.stats()['calendar']['current']

    def day(self,n):
        dt=self.today+timedelta(days=n)
        class Simulated(date):
            @classmethod
            def today(cls):
                return dt
        return patch('course.date',Simulated)

    def test_four_weeks_for_every_course(self):
        t=self.t
        self.assertEqual(t.config['rounds'],20)
        self.assertEqual(len(self.row()['blocks']),4)
        self.assertGreaterEqual(len(self.row()['groups'][0]['counts']),11)
        for key in INDEX:
            t.configure(dict(t.config,plans=[key]))
            rows=t.calendar.days(self.today,self.today+timedelta(days=28))
            self.assertEqual(sum(r['total'] for r in rows[:28]),400)
            self.assertEqual(sum(r['rest'] for r in rows[:28]),8)
            for n,row in enumerate(rows):
                g=row['groups'][0]
                self.assertEqual((g['week'],g['variant'],g['games'][:5]),rotation(key,n))
                self.assertEqual(g['week'],(n//7)%4)
                self.assertEqual(g['variant']=='休息',n%7>=5)
                self.assertNotIn(g['variant'],('A','B'))
                if n%7>=5:
                    self.assertEqual(row['total'],0)
                    self.assertTrue(row['complete'])
                else:
                    self.assertEqual(row['total'],20)
                    self.assertFalse(row['complete'])
                    self.assertGreaterEqual(len(g['games']),11)
                    self.assertLessEqual(max(g['counts'].values()),3)
            self.assertEqual(rows[0]['groups'],rows[-1]['groups'])
        for offset in [-1,0,1]:
            cal=t.stats(offset=offset)['calendar']
            self.assertEqual(len(cal['weeks']),4)
            self.assertEqual(sum(w['days'] for w in cal['weeks']),20)
            self.assertEqual(sum(w['totalRounds'] for w in cal['weeks']),400)
            self.assertEqual(cal['current']['day'],self.today.isoformat())

    def test_five_distinct_sessions_every_week_and_same_popup(self):
        t=self.t
        for course in t.stats()['courses']:
            key=course['id']
            t.configure(dict(t.config,plans=[key]))
            weeks=t.stats()['calendar']['weeks']
            for i,part in enumerate(course['weeks']):
                sessions=part['sessions']
                self.assertEqual(len(sessions),5)
                self.assertEqual(len({s['title'] for s in sessions}),5)
                self.assertEqual(len({frozenset(s['games']) for s in sessions}),5)
                days=weeks[i]['schedule']
                self.assertEqual([d['rest'] for d in days],[False]*5+[True]*2)
                for j,s in enumerate(sessions):
                    self.assertEqual(len(set(s['games'])),5)
                    g=days[j]['groups'][0]
                    self.assertEqual(g['variant'],s['title'])
                    self.assertEqual(g['games'][:5],s['games'])
                    self.assertEqual(sum(g['counts'].values()),20)
                    self.assertEqual([b['games'] for b in days[j]['blocks']],[list(a) for a in s['blocks'][:4]])
                    with self.day(7*i+j):
                        spec=t.pick('wb',True)
                        self.assertEqual(spec['game'],s['games'][0])
                        self.assertEqual(spec['task']['day'],days[j]['day'])
                        self.assertEqual(spec['task']['session'],s['title'])
                        self.assertEqual(spec['task']['base'],weeks[i]['curve'][0]['base'])
                        row=t.calendar.days(date.fromisoformat(days[j]['day']),date.fromisoformat(days[j]['day']))[0]
                        self.assertEqual([item['game'] for item in row['steps']],[g for b in s['blocks'][:4] for g in b])

    def test_web_schedule_matches_multi_plan_allocation(self):
        t=self.t
        self.finish(2040)
        self.finish(3020)
        t.configure(dict(t.config,plans=['balance','focus'],extra=['odd','back']))
        cal=t.stats(offset=1)['calendar']
        live=cal['current']
        self.assertEqual(live['total'],20)
        self.assertEqual(live['done'],2)
        self.assertEqual(cal['weeks'][0]['schedule'][0]['groups'],live['groups'])
        self.assertEqual([g['total'] for g in live['groups']],[9,9,2])
        for step in live['steps'][2:]:
            spec=t.pick('zcode',True)
            self.assertEqual(t.after(True),'train')
            self.assertEqual(spec['task']['slot'],step['slot'])
            self.finish(3110,spec=spec)
        self.assertEqual(t.after(True),'word')
        self.assertEqual(t.stats()['calendar']['weeks'][0]['schedule'][0]['done'],20)

    def test_no_time_gate_for_fast_or_slow_players(self):
        t=self.t
        for n in range(20):
            s=t.pick('wb',True)
            self.assertEqual(s['task']['section'],n//5+1)
            self.assertEqual(s['task']['sections'],4)
            self.assertEqual(s['task']['position'],n+1)
            self.assertEqual(s['task']['total'],20)
            self.assertEqual(t.after(True),'train')
            self.finish(1500,spec=s)
        self.assertIsNone(t.pick('wb',True))
        self.assertEqual(t.after(True),'word')
        self.assertEqual(self.row()['spentMs'],30000)
        self.assertEqual(self.row()['done'],20)
        self.assertEqual(t.stats()['calendar']['weeks'][0]['done'],1)
        self.assertEqual(t.stats()['calendar']['weeks'][0]['completedRounds'],20)
        self.assertEqual(Training(self.study).after(True),'word')
        with self.day(1):
            self.assertEqual(self.row()['done'],0)
            for n in range(20):
                self.assertEqual(t.after(True),'train')
                self.finish(125000)
            self.assertEqual(t.after(True),'word')

    def test_stale_tab_and_midnight_do_not_duplicate_steps(self):
        t=self.t
        pending=t.pick('agy',True)
        twin=t.pick('wb',True)
        self.assertEqual(self.row()['done'],0)
        self.finish(900000,spec=pending)
        self.finish(900000,spec=twin)
        self.finish(900000,spec=pending)
        self.assertEqual(self.row()['spentMs'],900000)
        self.assertEqual(self.row()['done'],1)
        self.assertEqual(t.stats()['total'],2)
        stale=t.pick('agy',True)
        with self.day(1):
            self.finish(spec=stale)
            self.assertEqual(self.row()['done'],0)

    def test_all_plans_plus_six_extras_stay_under_limit(self):
        t=self.t
        extra=['back','flank','stroop','corsi','pairs','grid']
        for limit in (15,20,30):
            for n in range(1,6):
                t.configure(dict(t.config,rounds=limit,plans=list(INDEX)[:n],extra=extra))
                row=self.row()
                self.assertEqual(row['total'],limit)
                self.assertEqual(len(set(s['slot'] for s in row['steps'])),limit)
                self.assertEqual([s['game'] for s in row['steps'][-6:]],extra)
                sizes=[g['total'] for g in row['groups'][:-1]]
                self.assertGreaterEqual(min(sizes),1)
                self.assertLessEqual(max(sizes)-min(sizes),1)
                self.assertEqual(sum(sizes),limit-6)
        slots=[s['slot'] for s in self.row()['steps']]
        for n in range(30):
            spec=t.pick('cc',True)
            self.assertEqual(spec['task']['slot'],slots[n])
            self.finish(1000,spec)
            self.assertEqual(self.row()['total'],30)
        self.assertEqual(t.after(True),'word')
        self.assertEqual(self.row()['done'],30)

    def test_switch_and_shrink_preserve_credit_and_future_limits(self):
        t=self.t
        for _ in range(12):self.finish(1000)
        t.configure(dict(t.config,plans=['focus','balance'],extra=['odd','corsi']))
        self.assertEqual([g['total'] for g in self.row()['groups']],[6,12,2])
        t.configure(dict(t.config,plans=['memory'],rounds=15))
        self.assertEqual(self.row()['done'],12)
        self.assertEqual(self.row()['total'],15)
        for game in ['back','odd','corsi']:
            self.assertEqual(t.calendar.current()['game'],game)
            self.finish(1000)
        self.assertEqual(t.after(True),'word')
        t.configure(dict(t.config,plans=['balance'],extra=['flash']))
        self.assertEqual(t.after(True),'word')
        self.assertEqual(Training(self.study).config['rounds'],15)
        with self.day(2):
            t.configure(dict(t.config,rounds=30))
            days=t.calendar.days(self.today,self.today+timedelta(days=2))
            self.assertEqual([r['rounds'] for r in days],[15,15,30])
            self.assertEqual([r['cycleDay'] for r in days],[1,2,3])
            self.assertEqual(self.row()['groups'][-1]['games'],['flash'])
        for bad in (None,True,0,14,31,66,'20',20.0):
            with self.assertRaises(ValueError):
                t.configure(dict(t.config,rounds=bad))

    def test_rest_days_with_and_without_extras(self):
        t=self.t
        with self.day(5):
            self.assertTrue(self.row()['rest'])
            self.assertIsNone(t.pick('wb',True))
            t.configure(dict(t.config,extra=['corsi','odd']))
            self.assertEqual(self.row()['total'],2)
            for game in ('corsi','odd'):
                self.assertEqual(t.calendar.current()['game'],game)
                self.finish()
            self.assertIsNone(t.pick('agy',True))
            self.assertEqual(self.row()['done'],2)
            self.assertEqual(t.stats()['calendar']['weeks'][0]['done'],0)
        with self.day(7):
            self.assertEqual(self.row()['cycleDay'],8)
            self.assertFalse(self.row()['rest'])
            self.assertEqual(self.row()['done'],0)

    def test_upgrade_keeps_played_rounds_and_uses_full_allowance_today(self):
        t=self.t
        with t.db:
            t.db.execute('DELETE FROM course_limits')
        self.finish(7900)
        self.finish(3000)
        self.assertEqual(t.after(True),'word')
        tomorrow=(self.today+timedelta(days=1)).isoformat()
        with t.db:
            t.db.execute('INSERT INTO course_routine VALUES(?,15)',(tomorrow,))
            t.db.execute('INSERT INTO course_limits VALUES(?,20)',(tomorrow,))
        initial=t.stats()
        t=Training(self.study)
        self.assertEqual(t.stats()['calendar']['start'],self.today.isoformat())
        row=t.stats()['calendar']['current']
        self.assertEqual(row['done'],2)
        self.assertEqual(row['total'],20)
        self.assertEqual(row['spentMs'],10900)
        self.assertEqual(t.calendar.current()['game'],'flank')
        self.assertEqual(t.calendar.current()['position'],3)
        self.assertEqual(t.calendar.current()['session'],'找数与定位')
        self.assertEqual(t.after(True),'train')
        self.assertEqual(t.stats()['profile'],initial['profile'])
        self.assertEqual(t.stats()['total'],2)
        restart=Training(self.study)
        self.assertIsNone(restart.stats()['calendar']['preview'])
        self.assertEqual(restart.calendar.current(),t.calendar.current())
        for i in range(3,21):
            spec=restart.pick('wb',True)
            self.assertEqual(spec['task']['position'],i)
            self.assertEqual(restart.after(True),'train')
            restart.finish(spec,dict(hits=trials(spec['game'],spec['level'],True)[0],misses=0,ms=3500))
        self.assertEqual(restart.after(True),'word')
        self.assertEqual(restart.stats()['total'],20)
        self.assertEqual(restart.stats()['calendar']['current']['done'],20)
        t.configure(dict(t.config,rounds=30))
        with self.day(1):
            self.assertEqual(t.stats()['calendar']['current']['cycleDay'],2)
            self.assertEqual(t.calendar.current()['total'],30)
            self.assertEqual(t.calendar.current()['session'],'短时记忆')
