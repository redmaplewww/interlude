"""Training calendar. Local days, dated revisions, immutable completed steps."""
from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import median
import json
from difficulty import BASES, options, rules
from daily_plan import DAILY
from block_plan import BLOCK, sequence, stages

# Retain the two old lists for reconstructing dates before the rounds-based plan.
def course(key, name, focus, region, goal, weeks):
    return dict(id=key, name=name, focus=focus, region=region, goal=goal,
                weeks=[dict(title=title, tip=tip, a=a.split(), b=b.split()) for title,tip,a,b in weeks])

COURSES = [
    course('balance','均衡起步','找数字、记位置、辨方向','顶叶注意网络、前额叶和前扣带皮层',
           '第一次练可以选这套。做完一周，看看自己是找数字花的时间多，还是记位置时漏得多。',[
        ('找数和记位置','第一遍慢一点，试试能不能一次点对。','grid flash','grid flank'),
        ('记住顺序','先记哪几格亮了，再试着按亮起的顺序点回来。','odd chimp corsi','grid flash track'),
        ('忽略干扰','做箭头题只看正中间。做颜色题只看字的颜色。','flank stroop dual','track corsi stroop'),
        ('再做第一周的题','到训练记录里选相同的难度，比较两次的用时和失误。','grid flash','grid flank')]),
    course('focus','专注抗干扰','忽略两侧箭头和文字含义','前扣带皮层、背外侧前额叶和顶叶注意网络',
           '如果两边的箭头很容易带偏你的判断，可以练这套。先看误点有没有减少，再看速度。',[
        ('看中间的箭头','两侧箭头朝哪边都不用管，只按中间的方向选。','flank grid','flank odd'),
        ('看颜色','碰到蓝色的“红”字，要选蓝色。','flank stroop','stroop flank stroop'),
        ('盯住移动的点','记住最先亮起的几个点。它们变成同色后，继续看它们往哪儿走。','track flank stroop','flank track flank'),
        ('再做一遍','回看第一周的箭头题，同样的难度下，这次少点错了几次？','flank grid','flank odd stroop')]),
    course('memory','空间工作记忆','记位置、顺序和最近几项','额顶工作记忆网络，包括前额叶和后顶叶',
           '有时记得哪几个格子亮过，却想不起先后顺序。这套把两件事分开练，第三周再加数字比较。',[
        ('记形状','把亮起的格子连成一个图案，等它消失后再找回来。','flash chimp','flash corsi'),
        ('记路线','按格子亮起的顺序，在心里画一条线。','corsi chimp corsi','flash corsi chimp'),
        ('记最近几个数','先看题目要求回看几步。每出现一个新数字，就忘掉用不着的那个。','back corsi back','chimp flash back'),
        ('比较两种记法','看看自己更容易漏掉某一格，还是把顺序记反。','flash chimp','flash corsi back')]),
    course('vision','视觉搜索与追踪','找不同、查缺号、跟踪移动目标','顶内沟、额眼区和运动视觉区',
           '先在静止的数字和符号中找目标，再跟踪移动的点。找不全时，试试每次只看一小块。',[
        ('分区找','把画面分成四块，按固定顺序找，减少重复检查。','grid odd','odd missing'),
        ('找缺号','先核对小的数字，再检查后半段。','grid missing grid','odd grid missing'),
        ('跟着亮点走','几个点散开时，视线尽量留在它们中间。停下来再点选。','track grid track','track odd missing'),
        ('对照记录','找数题比较用时，追踪题比较漏选次数。','grid odd','odd missing track')]),
    course('switch','规则切换','交替使用两条规则','额下交界区、后顶叶和认知控制网络',
           '红黑舒尔特里，黑数从小到大，红数从大到小。每点一次就换颜色，看自己能否接着上次数到的位置往下点。',[
        ('红黑交替','先找黑色 1，再找最大的红数。两种颜色各记一个进度。','grid dual','flank dual'),
        ('换题时停一下','从颜色题换到数字题时，先看清这次要按什么顺序点。','stroop dual','dual flank dual'),
        ('换规则后接着记','数字比较要回看前几步，红黑题要分别记住两个数。','back dual stroop','dual back flank'),
        ('重做红黑题','跟第一周同档的记录比一比，看看漏点和误点有没有减少。','grid dual','flank dual')]),
]
INDEX = {p['id']:p for p in COURSES}
RELAX = {
    'cookie': ('抠巧克力豆','点下饼干里的巧克力，让它们弹进小碗。',13),
    'wrap': ('捏泡泡纸','轻点或按住划过泡泡，捏完这张气泡纸。',35),
    'pond': ('雨落荷塘','在水面点出涟漪，让小鱼游向落雨的地方。',12),
    'bloom': ('掌心烟花','在夜空任意位置轻点，放出一束烟花。',8),
    'leaves': ('扫落叶','轻点或按住划过落叶，让它们打着旋飘走。',18),
}
REST = [dict(id=k,name=n,rule=r,count=c,relax=True) for k,(n,r,c) in RELAX.items()]
DEFAULT_ROUTE = dict(plans=['balance'], extra=[], wordsAfter=True, civilAfter=False, topicAfter=False, relaxAfter=False, rest=list(RELAX), rounds=20)
ROUND_CHOICES = (15,20,30)
# Only used for the former timed program and older client versions.
SUPPORT = {
    'balance': ['odd corsi', 'flank', 'odd', 'odd corsi'],
    'focus':   ['stroop', 'odd grid', 'odd', ''],
    'memory':  ['track', 'track', '', ''],
    'vision':  ['track', 'track', '', ''],
    'switch':  ['stroop', 'grid', '', 'stroop'],
}
for plan in COURSES:
    for i,part in enumerate(plan['weeks']):
        part['support']=SUPPORT[plan['id']][i].split()
        part['sessions']=DAILY[plan['id']][i]
        for day,session in enumerate(part['sessions']):
            series=sequence(plan['id'],i*7+day,(),30,())
            session['blocks']=[series[j:j+BLOCK] for j in range(0,30,BLOCK)]
SECONDS = dict(grid=14, chimp=13, stroop=13, flash=12, track=12, flank=12, corsi=12,
               pairs=14, missing=15, dual=16, odd=12, back=14,
               reverse=12, mirror=12, sort=13, compare=13, route=13)

def validate(c, games):
    if type(c['rounds']) is not int or c['rounds'] not in ROUND_CHOICES:
        raise ValueError('每天可选 15、20 或 30 局')
    for k, allowed, lo, hi in [('plans',INDEX,1,len(INDEX)),('extra',games,0,6),('rest',RELAX,1,len(RELAX))]:
        v=c[k]
        if (type(v) is not list or not lo<=len(v)<=hi or
            any(type(i) is not str or i not in allowed for i in v) or len(set(v))!=len(v)):
            raise ValueError('请至少选一套计划和一种放松游戏，额外练习最多选 6 项')
    if 'civilAfter' not in c:
        c['civilAfter'] = False
    if any(type(c[k]) is not bool for k in ('wordsAfter','civilAfter','topicAfter','relaxAfter')):
        raise ValueError('请检查训练后的安排')

def schedule(plan, day):
    """Reconstruct the original short queues on days before the upgrade."""
    week=(day//7)%4
    part=plan['weeks'][week]
    if day%7==6:
        return week,'复盘',part['a'][:1]
    name='a' if day%2==0 else 'b'
    return week, name.upper(),part[name]

def legacy_rotation(key,age):
    """Historical timed program."""
    week,dow=divmod(age%28,7)
    w=INDEX[key]['weeks'][week]
    if dow>=5:
        return week,'休息',[]
    a,b=w['a'],w['b']
    if dow==4:
        # Repeat the anchor, then cover the two sets in interleaved order.
        order=[g for pair in zip(a,b) for g in pair]+a+b
        label='复盘'
    else:
        order=a+b if dow%2==0 else b+a
        label='A' if dow%2==0 else 'B'
    return week,label,list(dict.fromkeys(order+SUPPORT[key][week].split()))

def rotation(key,age):
    """One prescribed selection per practice day, shared by calendar and cards."""
    week,dow=divmod(age%28,7)
    if dow>=5:
        return week,'休息',[]
    session=DAILY[key][week][dow]
    return week,session['title'],session['games'][:]

class Calendar:
    def __init__(self,db,config):
        self.db=db
        db.executescript("""
            CREATE TABLE IF NOT EXISTS course_settings(day TEXT PRIMARY KEY, content TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS course_routine(day TEXT PRIMARY KEY, minutes INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS course_limits(day TEXT PRIMARY KEY, rounds INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS course_steps(day TEXT NOT NULL, slot TEXT NOT NULL,
                token TEXT UNIQUE NOT NULL, PRIMARY KEY(day,slot));
            CREATE TABLE IF NOT EXISTS rest_rounds(token TEXT PRIMARY KEY, day TEXT NOT NULL,
                game TEXT NOT NULL, source TEXT NOT NULL, ms INTEGER NOT NULL);
        """)
        if not db.execute('SELECT 1 FROM course_settings LIMIT 1').fetchone():
            with db:self.save(config)
        # The earlier installer deferred the first full day when any old
        # exercise had been played. Apply the configured allowance now instead.
        # Existing course_steps are credited by _allocate; no scores are copied.
        today=date.today().isoformat()
        first=db.execute('SELECT min(day) FROM course_limits').fetchone()[0]
        if not first or first>today:
            with db:
                self.set_rounds(config['rounds'])

    def origin(self):
        return self.db.execute('SELECT min(day) FROM (SELECT day FROM course_limits UNION ALL SELECT day FROM course_routine)').fetchone()[0]

    def set_rounds(self,rounds):
        today=date.today().isoformat()
        first=self.db.execute('SELECT min(day) FROM course_limits').fetchone()[0]
        if first and first>today:
            self.db.execute('UPDATE course_limits SET day=?,rounds=? WHERE day=?',(today,rounds,first))
        else:
            self.db.execute('INSERT OR REPLACE INTO course_limits VALUES(?,?)',(today,rounds))

    def save(self,c):
        today=date.today().isoformat()
        prev=self.db.execute('SELECT content FROM course_settings ORDER BY day DESC LIMIT 1').fetchone()
        starts=json.loads(prev[0])['starts'] if prev else {}
        record=dict(starts={k:starts.get(k,today) for k in c['plans']},extra=c['extra'])
        self.db.execute('INSERT OR REPLACE INTO course_settings VALUES(?,?)',(today,json.dumps(record)))

    def _pace(self):
        # Only projections use pace. A changed estimate cannot complete a step.
        pace={k:s*1000 for k,s in SECONDS.items()}
        recent=defaultdict(list)
        for game,lv,ms,hits,errors in self.db.execute("""SELECT game,level,ms,hits,misses FROM game_rounds r
                JOIN course_steps USING(token) ORDER BY r.rowid DESC LIMIT 240"""):
            played=hits if game in ('grid','dual','pairs') else hits+errors
            if len(recent[game])<9 and played==rules(game,lv,options(game,0),planned=True)['count']:
                recent[game].append(ms)
        for game,samples in recent.items():
            if len(samples)>=3:
                pace[game]=max(3000,min(60000,int(median(samples))))
        return pace

    @staticmethod
    def _allocate(groups,credits,extra,limit,rest):
        """Reserve extras, then share the remaining slots in plan order.

        Existing credit is immutable, even when reordering, lowering the limit
        or dropping a plan. The next work item always has a unique slot.
        """
        used=sum(len(rows) for rows in credits.values())
        completed_extra={r[1] for r in credits.get('extra',())}
        pending_extra=[g for g in extra if g not in completed_extra][:max(0,limit-used)]
        left=0 if rest else max(0,limit-used-len(pending_extra))
        sizes={g['id']:len(credits.get(g['id'],())) for g in groups}
        # Give each round to the least represented plan. Ties follow the UI order.
        for _ in range(left):
            sizes[min(sizes,key=sizes.get)]+=1
        history=[r[1] for r in sorted((r for bag in credits.values() for r in bag),key=lambda r:r[4])]
        for group in groups:
            k=group['id']
            n=sizes[k]-len(credits.get(k,()))
            if n:
                gap=max(0,limit-len(history)-n-len(pending_extra))
                tail=(None,)*gap+tuple(pending_extra) if pending_extra else ()
                group['pending']=list(sequence(k,group['day']-1,tuple(history),n,tail))
                history.extend(group['pending'])
        for k in credits:
            if k!='extra' and k not in sizes:
                groups.append(dict(id=k,name=INDEX[k]['name']+'（已练）',games=[]))
        if completed_extra or pending_extra:
            groups.append(dict(id='extra',name='自选加练',games=[],pending=pending_extra))

    @staticmethod
    def _legacy(group,credits,minutes,plan_count):
        """Reconstruct historical schedules without adding work to any new day."""
        games=group['games']
        done=Counter(r[1] for r in credits)
        if not minutes or not games or group['id']=='extra':
            pending=[]
            for game in games:
                if done[game]:
                    done[game]-=1
                else:
                    pending.append(game)
            return pending
        # Old timed days are closed. Represent unfinished work by the drills
        # still missing, keeping the original completion status and all scores.
        missing=[g for g in games if not done[g]]
        spent=sum(min(90000,r[3]) for r in credits)
        if not missing and spent<minutes*60000//plan_count:
            missing.append(games[len(credits)%len(games)])
        return missing

    @staticmethod
    def _summarize(group,completed,pace,steps):
        k=group['id']
        pending=group.pop('pending',[])
        games=[r[1] for r in completed]+pending
        group.update(games=list(dict.fromkeys(games)),counts=dict(Counter(games)),
                     done=len(completed),total=len(games),complete=not pending,
                     spentMs=sum(r[3] for r in completed),remainingMs=sum(pace[g] for g in pending))
        if steps is None:
            return
        seen=Counter()
        for slot,game,exp,_,order,level,accuracy,played,source in completed:
            seen[game]=max(seen[game],int(slot.rsplit('.',1)[1]))
            steps.append(dict(slot=slot,game=game,plan=k,name=group['name'],done=True,exp=exp,
                              order=order,level=level,accuracy=accuracy,played=played,source=source))
        for game in pending:
            seen[game]+=1
            steps.append(dict(slot=f'{k}.{game}.{seen[game]}',game=game,plan=k,name=group['name'],done=False,exp=None))

    def days(self,first,last,pace=None):
        before=first.isoformat()
        revisions=[(r[0],json.loads(r[1])) for r in self.db.execute(
            'SELECT day,content FROM course_settings WHERE day>=(SELECT coalesce(max(day),?) FROM course_settings WHERE day<=?) AND day<=? ORDER BY day',
            (before,before,last.isoformat()))]
        routine=list(self.db.execute('SELECT day,minutes FROM course_routine WHERE day<=? ORDER BY day',(last.isoformat(),)))
        quotas=list(self.db.execute('SELECT day,rounds FROM course_limits WHERE day<=? ORDER BY day',(last.isoformat(),)))
        start=self.origin()
        origin=date.fromisoformat(start) if start else None
        done=defaultdict(lambda:defaultdict(list))
        for day,slot,game,exp,ms,order,level,hits,misses,played,source in self.db.execute(
            'SELECT s.day,s.slot,r.game,g.exp,r.ms,s.rowid,r.level,r.hits,r.misses,r.played,r.source FROM course_steps s JOIN training_xp g USING(token) '
            'JOIN game_rounds r USING(token) WHERE s.day BETWEEN ? AND ? ORDER BY s.rowid',
            (before,last.isoformat())):
            done[day][slot.split('.')[0]].append((slot,game,exp,ms,order,level,hits/max(hits+misses,1),played,source))
        if pace is None:
            pace=self._pace()
        result=[]
        cfg=None
        minutes=limit=0
        today=date.today()
        for n in range((last-first).days+1):
            dt=first+timedelta(days=n)
            day=dt.isoformat()
            while revisions and revisions[0][0]<=day:
                cfg=revisions.pop(0)[1]
            while routine and routine[0][0]<=day:
                minutes=routine.pop(0)[1]
            while quotas and quotas[0][0]<=day:
                limit=quotas.pop(0)[1]
            age=(dt-origin).days%28 if minutes or limit else None
            rest=age is not None and age%7>=5
            groups=[]
            steps=[]
            if cfg:
                for key,when in cfg['starts'].items():
                    plan=INDEX[key]
                    if age is not None:
                        phase=age
                        week,variant,ids=(rotation if limit else legacy_rotation)(key,age)
                    else:
                        phase=(dt-date.fromisoformat(when)).days%28
                        week,variant,ids=schedule(plan,phase)
                    groups.append(dict(id=key,name=plan['name'],week=week,day=phase+1,
                                       variant=variant,games=ids))
                credits=done[day]
                if limit:
                    self._allocate(groups,credits,cfg['extra'],limit,rest)
                else:
                    if cfg['extra']:
                        groups.append(dict(id='extra',name='自选加练',games=cfg['extra']))
                    for g in groups:
                        g['pending']=self._legacy(g,credits.get(g['id'],()),minutes,len(cfg['starts']))
                for g in groups:
                    self._summarize(g,credits.get(g['id'],()),pace,steps)
            total=sum(g['total'] for g in groups)
            count=sum(g['done'] for g in groups)
            steps.sort(key=lambda s:(not s['done'],s.get('order',0)))
            accuracy=[s['accuracy'] for s in steps if s['done']]
            levels=stages((age or 0)//7,total,accuracy,rest)
            blocks=[]
            for i in range(0,total,BLOCK):
                portion=steps[i:i+BLOCK]
                stage=levels[min(i//BLOCK,len(levels)-1)]
                for step in portion:
                    step.setdefault('level',stage['level'])
                    step.pop('order',None)
                    step.pop('accuracy',None)
                actual=[s['level'] for s in portion]
                label=str(min(actual)) if len(set(actual))==1 else f'{min(actual)}–{max(actual)}'
                blocks.append(dict(**stage,label=label,games=[s['game'] for s in portion],
                                   plans=[s['plan'] for s in portion],done=sum(s['done'] for s in portion)))
            remaining=sum(g['remainingMs'] for g in groups)
            result.append(dict(day=day,groups=groups,steps=steps if dt==today or first==last else [],
                               blocks=blocks,total=total,done=count,
                               seconds=(remaining+999)//1000,rounds=limit,rest=rest,
                               cycleDay=age+1 if age is not None else None,
                               spentMs=sum(g['spentMs'] for g in groups),complete=count==total))
        return result

    def current(self):
        today=date.today()
        row=self.days(today,today)[0]
        step=next((s for s in row['steps'] if not s['done']),None)
        if step:
            group=next(g for g in row['groups'] if g['id']==step['plan'])
            block=row['blocks'][row['done']//BLOCK]
            return dict(day=row['day'],slot=step['slot'],name=step['name'],game=step['game'],
                        session=group.get('variant','自选加练'),cycleDay=row['cycleDay'],
                        base=block['base'],stage=block['title'],level=block['level'],hold=block['hold'],
                        position=row['done']+1,total=row['total'],section=row['done']//BLOCK+1,
                        sections=(row['total']+BLOCK-1)//BLOCK)

    def credit(self,entry):
        task=entry.get('task')
        if not task:
            return
        current=self.current()
        # A stale tab or another window must not advance the same slot twice.
        if current and all(task[k]==current[k] for k in ('day','slot','game')):
            self.db.execute('INSERT OR IGNORE INTO course_steps VALUES(?,?,?)',
                            (task['day'],task['slot'],entry['token']))

    def month(self,offset):
        if type(offset) is not int or not -60<=offset<=12:
            raise ValueError('无效月份')
        t=date.today()
        y,m=divmod(t.year*12+t.month-1+offset,12)
        first=date(y,m+1,1)
        pace=self._pace()
        rows=self.days(first,first.replace(day=monthrange(y,m+1)[1]),pace)
        current=rows[t.day-1] if offset==0 else self.days(t,t,pace)[0]
        start=self.origin()
        # Show the whole four-week cycle independently from the calendar month.
        origin=date.fromisoformat(start)
        cycle=origin+timedelta(days=28*max(0,(t-origin).days//28))
        period=self.days(cycle,cycle+timedelta(days=27),pace)
        weeks=[]
        for n in range(4):
            week=period[n*7:n*7+7]
            active=[d for d in week if d['total'] and not d['rest']]
            weeks.append(dict(start=week[0]['day'],end=week[-1]['day'],base=BASES[n],
                              curve=stages(n,current['rounds'] or 20),
                              schedule=[dict(day=d['day'],rest=d['rest'],total=d['total'],done=d['done'],
                                             groups=d['groups'],blocks=d['blocks']) for d in week],
                              done=sum(d['complete'] for d in active),days=len(active),
                              completedRounds=sum(d['done'] for d in active),
                              totalRounds=sum(d['total'] for d in active)))
        return dict(label=first.strftime('%Y-%m'),weekday=first.weekday(),days=rows,
                    today=t.isoformat(),current=current,start=start,weeks=weeks,
                    preview=period[0] if t<origin else None,
                    rests=self.db.execute('SELECT count(*) FROM rest_rounds WHERE day=?',(t.isoformat(),)).fetchone()[0])

