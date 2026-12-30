"""Cross-check generated days, presented boards, and scoring with no live data."""
from pathlib import Path
from unittest import TestCase
from PySide6.QtQml import QJSEngine
from PySide6.QtWidgets import QApplication
from block_plan import POOLS, sequence, stages
from training import Training, GAMES
from study import Study

class BlockTests(TestCase):
    def test_no_repeated_group_or_adjacent_repetition(self):
        for plan in POOLS:
            for day in range(28):
                if day%7>=5:continue
                for n in (15,20,30):
                    row=sequence(plan,day,(),n,())
                    chunks=[frozenset(row[i:i+5]) for i in range(0,n,5)]
                    self.assertTrue(set(row)<=GAMES.keys())
                    self.assertEqual(len(set(chunks)),n//5)
                    self.assertTrue(all(len(g)==5 for g in chunks))
                    self.assertTrue(all(len(a&b)<=2 for a,b in zip(chunks,chunks[1:])))
                    self.assertTrue(all(a!=b for a,b in zip(row,row[1:])))
                    levels=[stage['level'] for stage in stages(day//7,n)]
                    self.assertEqual(len(levels),n//5)
                    self.assertLess(levels[0],levels[-1])
                    self.assertTrue(all(0<=b-a<=1 for a,b in zip(levels,levels[1:])))

    def test_reserved_extras_do_not_duplicate_main_games(self):
        db=Study(':memory:')
        self.addCleanup(db.db.close)
        t=Training(db)
        for count in range(1,7):
            extras=['grid','flash','flank','corsi','odd','sort'][:count]
            t.configure(dict(t.config,plans=list(POOLS),extra=extras))
            for w in t.stats()['calendar']['weeks']:
                for day in w['schedule'][:5]:
                    b=[part['games'] for part in day['blocks']]
                    self.assertEqual(sum(b,[])[-count:],extras)
                    self.assertTrue(all(len(set(row))==5 for row in b))
                    self.assertTrue(all(len(set(x)&set(y))<=2 for x,y in zip(b,b[1:])))

    def test_explicit_free_game_and_stale_plan(self):
        db=Study(':memory:')
        self.addCleanup(db.db.close)
        t=Training(db)
        t.set_difficulty(dict(game='grid',level=6))
        d=t.stats()['upcoming']
        expected=[d['task']['day'],d['task']['slot']]
        free=t.start('grid',free=True)
        self.assertEqual(free['level'],6)
        self.assertNotIn('task',free)
        t.finish(free,dict(hits=64,misses=0,ms=12000))
        self.assertEqual(t.stats()['calendar']['current']['done'],0)
        actual=t.start('grid',expected=expected)
        self.assertEqual(actual['level'],1)
        t.finish(actual,dict(hits=27,misses=0,ms=15000))
        with self.assertRaises(ValueError):t.start('grid',expected=expected)
        self.assertEqual(t.stats()['calendar']['current']['done'],1)

    def test_new_rounds_can_be_solved_from_visible_prompts(self):
        db=Study(':memory:')
        self.addCleanup(db.db.close)
        t=Training(db)
        qt=QApplication.instance() or QApplication([])
        engine=QJSEngine()
        factory=engine.evaluate(Path(__file__).with_name('round.js').read_text(encoding='utf8')+'\ncreateRound;')
        def calc(txt):
            parts=txt.split()
            value=int(parts[0])
            for i in range(1,len(parts),2):
                op,x=parts[i],int(parts[i+1])
                value=value+x if op=='+' else value-x if op=='−' else value*x
            return value
        for lv in range(1,7):
            for game in ('mirror','route','compare','sort','reverse'):
                t.set_difficulty(dict(game=game,level=lv))
                spec=t.start(game,free=True)
                rules=spec['rules']
                n=rules.get('side')
                count=rules['count']
                obj=factory.call([engine.toScriptValue(spec)])
                def call(fn,*args):
                    val=obj.property(fn).call([engine.toScriptValue(v) for v in args])
                    self.assertFalse(val.isError(),val.toString())
                    return val.toVariant()
                count=rules['perBoard']
                for k in range(rules['boards']):
                    if k:
                        transition=call('frame')
                        self.assertEqual(transition['part'],k+1)
                        self.assertFalse(any(a['id']>=0 for a in transition['items']))
                        call('tick',300)
                    if game=='reverse':
                        digits=[]
                        for k in range(count):
                            frame=call('frame')['items']
                            self.assertFalse(any(a['id']>=0 for a in frame))
                            digits.append(int(frame[0]['text']))
                            call('tick',rules['gap'])
                    for j in range(count):
                        frame=call('frame')['items']
                        choices=[a for a in frame if a['id']>=0]
                        title=frame[-1]['text']
                        if game=='mirror':
                            lit=[i for i,a in enumerate(frame[1:n*n+1]) if a['text']=='●']
                            self.assertEqual(len(lit),count)
                            y,x=divmod(lit[j],n)
                            pick=(n-1-y)*n+x if '上下' in title else y*n+n-1-x
                        elif game=='reverse':pick=digits.pop()
                        elif game=='sort':
                            field='text' if '形状' in title else 'fg'
                            found=[a['id'] for a in choices if a[field]==frame[0][field]]
                            self.assertEqual(len(found),1)
                            pick=found[0]
                        elif game=='compare':
                            left,right=[calc(a['text']) for a in choices if a['text']!='=']
                            pick=0 if left>right else 1 if left==right else 2
                        else:
                            pick=next(a['id'] for a in choices if a['text']=='●')
                            x,y=pick%n,pick//n
                            directions=frame[0]['text'].split()
                            self.assertEqual(len(directions),rules['hops'])
                            for ch in directions:
                                x+=int(ch=='→')-int(ch=='←')
                                y+=int(ch=='↓')-int(ch=='↑')
                                self.assertTrue(0<=x<n and 0<=y<n)
                            pick=y*n+x
                        self.assertIn(pick,[a['id'] for a in choices])
                        call('tap',pick)
                        call('tick',630)
                result=call('frame')
                self.assertTrue(result['done'])
                self.assertEqual((result['hits'],result['misses']),(rules['count'],0))
                self.assertGreater(t.finish(spec,result)['score'],0)
        self.assertEqual(t.stats()['total'],30)
        self.assertEqual(t.stats()['calendar']['current']['done'],0)
