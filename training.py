"""Game preferences and results share Study's transaction lock, never its SRS queue."""
import json
import random
import time
import uuid
from collections import OrderedDict
from datetime import date, timedelta

from study import DECK, passes_difficulty
from scoring import Scores, trials
from growth import Growth, reward, WEIGHTS, AXES
from course import Calendar, COURSES, DEFAULT_ROUTE, RELAX, REST, validate
from difficulty import LEVELS, options, rules

# PMID links cover the corresponding cognitive tasks, not claims of neuroplasticity.
CATALOG = [
    ('grid', '舒尔特方格', '视觉搜索', '从 1 开始依次点数。点过的数字留在原位，重复点击算失误。', '在杂乱数字中定位下一个目标', '后顶叶皮层、顶内沟', 14625458),
    ('chimp', '黑猩猩记忆', '位置记忆', '记住数字位置。点 1 后数字隐藏，继续按顺序点。', '短时保持数字与位置的对应关系', '额叶与顶叶的工作记忆网络', 35427771),
    ('stroop', '色词冲突', '抑制干扰', '只看字的颜色，忽略字义，点对应的颜色按钮。', '压住自动读字的反应，选择正确颜色', '前扣带皮层、背外侧前额叶', 17598730),
    ('flash', '图案闪记', '视觉记忆', '记住同时亮起的格子，熄灭后全部找回，顺序不限。', '短暂保留一组位置的整体图案', '额叶、顶叶与颞叶相关网络', 35427771),
    ('track', '多目标追踪', '动态注意', '记住亮点。变成同色后跟踪它们，停下再点出目标。', '同时跟住多个移动目标，排除干扰点', '顶内沟、额眼区与运动视觉区', 19757919),
    ('flank', '侧翼箭头', '选择注意', '只看正中间的箭头，点它指向的方向。', '从干扰箭头中提取中央方向并作答', '前扣带皮层、前额叶与顶叶网络', 17598730),
    ('corsi', '空间方块', '顺序记忆', '看方块依次亮起，播放结束后按原顺序点击。', '记住一段空间路径及先后顺序', '额叶与顶叶的工作记忆网络', 35427771),
    ('pairs', '双语消消乐', '词义检索', '各选一个外语词和中文释义，配对后消除。', '从相似选项中提取并选择词义', '左额下回等语言网络', 25576690),
    ('missing', '缺号侦探', '数字扫描', '找出指定范围中未出现的数，在下方选择答案。', '比对数字序列，发现遗漏的序号', '双侧顶内沟等数字加工区域', 35276305),
    ('dual', '红黑舒尔特', '规则切换', '黑数从 1 递增，红数从最大值递减，先黑后红，交替点完。', '交替执行两条排序规则并记住当前进度', '额顶任务切换网络', 21391260),
    ('odd','异形侦察','特征搜索','在一组相似字符中点出唯一不同的那个。','分辨相似图形，定位视觉差异','顶内沟与后顶叶注意网络',14625458),
    ('back','回看一步','记忆更新','记住开头的数字。判断当前数字与指定步数之前的数字是否相同，每次都要记住新数字。','更新短时记忆，按间隔比对数字','背外侧前额叶与后顶叶',15846822),
    ('mirror','镜像拼图','空间转换','看左边亮起的格子，在右边点出镜像位置。先看提示是左右翻转还是上下翻转。','对照两块方格，判断翻转后的位置','顶叶与额叶的空间加工网络',35427771),
    ('compare','心算比大小','数量比较','算出两边的结果，点较大的一边。结果一样就点中间的等号。','心算后比较两个数的大小','顶叶与额叶的数字加工网络',39098250),
    ('reverse','数字倒放','倒序记忆','记住依次出现的数字。播放完后从最后一个开始，倒着点回去。','记住数字，并把顺序反过来','额叶和顶叶的工作记忆网络',35427771),
    ('sort','变换分拣','规则切换','先看上方提示，再选和样本同色或同形的图案。留意规则变化。','在颜色和形状两条规则间切换','额叶、顶叶和扣带皮层',39467932),
    ('route','箭头寻路','空间更新','从蓝点出发，依次按箭头在格子里移动。每个箭头走一格，只点最后到达的位置。','在脑中逐步更新位置，找出终点','额叶与后顶叶的工作记忆网络',35427771),
]
GAMES = {g: dict(id=g, name=n, skill=s, rule=r, practice=p, region=b, pmid=m, axes=[AXES[i] for i in WEIGHTS[g]])
         for g,n,s,r,p,b,m in CATALOG}
ACTIVITIES = {**GAMES, **{r['id']:r for r in REST}}
FREQUENCY = dict(frequency='once', perTask=3, gapSeconds=2)
DEFAULT = dict(mode='plan', pool=list(GAMES), adaptive=True, level=2, **DEFAULT_ROUTE, **FREQUENCY)


class Training:
    def __init__(self, study):
        self.study = study
        self.db = study.db
        self.lock = study.lock
        self.web = OrderedDict()
        self.last = ''
        with self.lock:
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS game_difficulty(
              game TEXT PRIMARY KEY, choice INTEGER NOT NULL, layout TEXT NOT NULL, mark TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS round_rules(
              token TEXT PRIMARY KEY REFERENCES game_rounds(token), base INTEGER NOT NULL, detail TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS game_config (id INTEGER PRIMARY KEY, config TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS game_rounds (
              token TEXT PRIMARY KEY, game TEXT NOT NULL, source TEXT NOT NULL,
              level INTEGER NOT NULL, hits INTEGER NOT NULL, misses INTEGER NOT NULL,
              ms INTEGER NOT NULL, score INTEGER NOT NULL, played INTEGER NOT NULL,
              day TEXT NOT NULL, adaptive INTEGER NOT NULL, next_level INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS games_by_day ON game_rounds(day);
            CREATE INDEX IF NOT EXISTS games_by_game ON game_rounds(game,played);
            """)
            row = self.db.execute('SELECT config FROM game_config WHERE id=1').fetchone()
            self.config = dict(DEFAULT, **json.loads(row[0])) if row else dict(DEFAULT,mode='plan')
            self.config.pop('minutes',None)
            if self.config['mode']=='mix':
                self.config['mode']='plan'
            self.scores = Scores(self.db)
            self.growth = Growth(self.db)
            self.calendar = Calendar(self.db,self.config)

    def set_frequency(self,data):
        with self.lock:
            values={k:data.get(k,self.config[k]) for k in FREQUENCY}
            self.configure(dict(self.config,**values))
            return values

    def configure(self, data):
        pool = data.get('pool')
        if (data.get('mode') not in ('mix','words','games','plan','relax','civil','topic') or type(pool) is not list
                or not 1 <= len(pool) <= len(GAMES)
                or any(type(x) is not str or x not in GAMES for x in pool)
                or len(set(pool)) != len(pool) or type(data.get('adaptive')) is not bool
                or type(data.get('level')) is not int or not 1 <= data['level'] <= LEVELS):
            raise ValueError('请选择弹窗模式、至少一款游戏和有效难度')
        with self.lock:
            config = {k:data.get(k,self.config[k]) for k in DEFAULT}
            if config['mode']=='mix': config['mode']='plan'
            validate(config,GAMES)
            if (config['frequency'] not in ('once','count','continuous')
                    or type(config['perTask']) is not int or not 2<=config['perTask']<=999
                    or type(config['gapSeconds']) is not int or not 1<=config['gapSeconds']<=60):
                raise ValueError('请选择有效频率，次数为 2–999，间隔为 1–60 秒')
            with self.db:
                if any(config[k]!=self.config[k] for k in ('plans','extra')):
                    self.calendar.save(config)
                if config['rounds']!=self.config['rounds']:
                    self.calendar.set_rounds(config['rounds'])
                self.db.execute('INSERT OR REPLACE INTO game_config VALUES(1,?)', (json.dumps(config),))
            self.config = config

    def more(self,shown):
        c=self.config
        return c['frequency']=='continuous' or shown < (c['perTask'] if c['frequency']=='count' else 1)

    def goal_status(self):
        """Today's word goal state without building the full dashboard."""
        today = date.today().isoformat()
        with self.lock:
            done = self.db.execute(
                'SELECT count(distinct word) FROM answers WHERE day=?', (today,)).fetchone()[0] or 0
            goal = max(1, int(self.study.daily_goal))
        return dict(today=done, dailyGoal=goal, goalMet=done >= goal)

    def after(self, has_word, has_topic=False, *, has_civil=False,
              word_goal_met=False, civil_goal_met=False, topic_goal_met=False):
        # Always check the complete ordered queue, including every extra slot.
        with self.lock:
            if self.calendar.current():
                return 'train'
            return self._after_training(has_word, has_topic, has_civil=has_civil,
                                        word_goal_met=word_goal_met,
                                        civil_goal_met=civil_goal_met,
                                        topic_goal_met=topic_goal_met)

    def _after_training(self, has_word, has_topic=False, *, has_civil=False,
                        word_goal_met=False, civil_goal_met=False, topic_goal_met=False):
        c=self.config
        # Enabled modules that still have content and have not met today's
        # goal take priority in the fixed order word -> civil -> topic.
        if c['wordsAfter'] and has_word and not word_goal_met:
            return 'word'
        if c.get('civilAfter', False) and has_civil and not civil_goal_met:
            return 'civil'
        if c.get('topicAfter', False) and has_topic and not topic_goal_met:
            return 'topic'
        # With no pending goal left, keep serving any remaining learnable
        # content. The daily goal must never hide eligible words on its own.
        if c['wordsAfter'] and has_word:
            return 'word'
        if c.get('civilAfter', False) and has_civil:
            return 'civil'
        if c.get('topicAfter', False) and has_topic:
            return 'topic'
        return 'relax' if c['relaxAfter'] else 'end'

    def pick(self, source, has_word, has_topic=False, *, has_civil=False,
             word_goal_met=False, civil_goal_met=False, topic_goal_met=False):
        with self.lock:
            mode = self.config['mode']
            if mode=='plan':
                task=self.calendar.current()
                if task:
                    return self.start(task['game'],source)
                mode=self._after_training(has_word, has_topic, has_civil=has_civil,
                                          word_goal_met=word_goal_met,
                                          civil_goal_met=civil_goal_met,
                                          topic_goal_met=topic_goal_met)
                if mode=='word':
                    return None
                if mode in ('civil','topic','end'):
                    return False
            if mode=='relax':
                pool=self.config['rest']
                self.last=random.choice([g for g in pool if g!=self.last] or pool)
                return self.start(self.last,source)
            if mode == 'words':
                return None
            if mode in ('civil','topic'):
                return False
            pool = self.config['pool']
            self.last = random.choice([g for g in pool if g != self.last] or pool)
            return self.start(self.last, source)

    def _choice(self,game):
        row=self.db.execute('SELECT choice,layout,mark FROM game_difficulty WHERE game=?',(game,)).fetchone()
        return options(game,*row) if row else options(game,0)

    def set_difficulty(self,data):
        game=data.get('game')
        if type(game) is not str or game not in GAMES:
            raise ValueError('请选择训练游戏')
        if set(data)-{'game','level','layout','mark'} or len(data)<2:
            raise ValueError('请检查难度设置')
        with self.lock,self.db:
            choice=self._choice(game)
            choice=options(game,*(data.get(k,choice[k]) for k in ('level','layout','mark')))
            if choice==options(game,0):
                self.db.execute('DELETE FROM game_difficulty WHERE game=?',(game,))
            else:
                self.db.execute('INSERT OR REPLACE INTO game_difficulty VALUES(?,?,?,?)',
                                (game,choice['level'],choice['layout'],choice['mark']))
            return self._difficulty(game,None,True)

    def _last_auto(self,game):
        return self.db.execute("""SELECT level,quality,next_level,coalesce(base,0) AS base
                FROM game_rounds r JOIN training_xp USING(token) LEFT JOIN round_rules USING(token)
                WHERE game=? AND adaptive=1 AND coalesce(base,0)=0 ORDER BY r.rowid DESC LIMIT 1""",(game,)).fetchone()

    @staticmethod
    def _recommend(prev):
        return prev['next_level'] if prev else 2

    def _difficulty(self,game,task,details=False):
        if task and task['game']==game and self.config['mode']=='plan':
            choice=options(game,0)
            return dict(level=task['level'],choice=choice,adaptive=True,base=task['base'],
                        rules=rules(game,task['level'],choice,planned=True))
        choice=self._choice(game)
        auto=self.config['adaptive'] and not choice['level']
        level=self._recommend(self._last_auto(game)) if auto else choice['level'] or self.config['level']
        d=dict(level=level,choice=choice,adaptive=auto,base=0,rules=rules(game,level,choice))
        if details:
            d['tiers']=[rules(game,i,choice)['info'] for i in range(1,LEVELS+1)]
        return d

    def _pairs(self, count):
        pairs, seen = [], set()
        # Prefer the user's current material. Avoid ambiguous duplicate labels.
        for group in (self.study.priority_cards.values(), self.study.current.values(), DECK):
            cards = list(group)
            for card in random.sample(cards, min(150, len(cards))):
                if group is DECK and not passes_difficulty(card, self.study.skip_below):
                    continue
                word = card['word'].strip()
                meaning = card['meaning'].strip()
                if (not word or not meaning or len(word)>16 or len(meaning)>18
                        or word.casefold() in seen or meaning in seen or word == meaning):
                    continue
                seen.update((word.casefold(),meaning))
                pairs.append([word,meaning])
                if len(pairs) == count:
                    return pairs
        raise ValueError('可配对的词不足')

    def start(self, game, source='web',free=False,expected=None):
        if type(game) is not str or game not in ACTIVITIES:
            raise ValueError('未知游戏')
        with self.lock:
            token = uuid.uuid4().hex
            entry = dict(game=game, source=source, token=token)
            if game in RELAX:
                entry.update(relax=True,adaptive=False,level=1,reduce=not self.study.settings['motion'])
            else:
                task=None if free else self.calendar.current()
                if expected is not None and (not task or task['game']!=game or
                    expected!=[task['day'],task['slot']] or self.config['mode']!='plan'):
                    raise ValueError('计划已更新，请返回「今日训练」继续')
                entry.update(self._difficulty(game,task))
                if task and task['game']==game and self.config['mode']=='plan':
                    entry['task']=task
            if game == 'pairs':
                entry['pairs'] = self._pairs(entry['rules']['count'])
            if source == 'web':
                self.web[token] = entry
                while len(self.web)>64:
                    self.web.popitem(last=False)
            return entry

    def submit(self, data):
        token = data.get('token')
        with self.lock:
            if type(token) is not str or token not in self.web:
                raise ValueError('本局已失效，请重新开始')
            return self.finish(self.web[token], data)

    def finish(self, entry, result):
        g, lv, auto = entry['game'], entry['level'], entry['adaptive']
        hits, errors, ms = (result.get(k) for k in ('hits','misses','ms'))
        if (any(type(i) is not int for i in (hits,errors,ms))
                or not 0 <= hits <= 64 or not 0 <= errors <= 99999 or not 1 <= ms <= 86400000
                or not hits + errors):
            raise ValueError('无效的本局成绩')
        if g in RELAX:
            if hits!=RELAX[g][2] or errors:
                raise ValueError('本局尚未完成')
            with self.lock,self.db:
                self.db.execute('INSERT OR IGNORE INTO rest_rounds VALUES(?,?,?,?,?)',
                    (entry['token'],date.today().isoformat(),g,entry['source'],ms))
            return dict(relax=True)
        count, pace = entry['rules']['count'],trials(g,lv)[1]
        # Ordered searches allow corrections. Other tasks have a fixed trial count.
        if (hits if g in ('grid','pairs','dual') else hits+errors) != count:
            raise ValueError('本局尚未完成')
        acc = hits/(hits+errors)
        budget = pace * count
        quality = acc * (.7 + .3 * min(1, budget/ms))
        with self.lock, self.db:
            old = self.growth.result(entry['token'])
            if old:
                return dict(old,**self.scores.compare(entry['token']))
            next_lv = lv
            base=entry.get('base',0)
            if auto and not base:
                prev=self._last_auto(g)
                current=self._recommend(prev)
                next_lv = current
                if lv == current:
                    if quality < .65:
                        next_lv = max(1,lv-1)
                    elif quality >= .9 and prev and prev[0]==lv and prev[1]>=.9:
                        next_lv = min(LEVELS,lv+1)
            now = int(time.time())
            self.db.execute('INSERT INTO game_rounds VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                            (entry['token'],g,entry['source'],lv,hits,errors,ms,0,now,
                             date.fromtimestamp(now).isoformat(),int(auto),next_lv))
            self.db.execute('INSERT INTO training_xp VALUES(?,?,?)',
                            (entry['token'],reward(lv,quality),quality))
            self.db.execute('INSERT INTO round_rules VALUES(?,?,?)',
                            (entry['token'],base,entry['rules']['info']))
            self.scores.record(entry['token'],g,lv,hits,errors,ms)
            self.calendar.credit(entry)
            if entry.get('task'):
                following=self.calendar.current()
                if following:
                    self.db.execute('UPDATE game_rounds SET next_level=? WHERE token=?',
                                    (following['level'],entry['token']))
            return dict(self.growth.result(entry['token']),**self.scores.compare(entry['token']))

    def stats(self, game='', page=0, offset=0, trend_level=0, trend_page=0, has_topic=False,
              has_civil=False, word_goal_met=False, civil_goal_met=False, topic_goal_met=False):
        if type(game) is not str or (game and game not in GAMES) or type(page) is not int or not 0<=page<=100000:
            raise ValueError('无效筛选')
        with self.lock:
            where = ' WHERE game=?' if game else ''
            params = (game,) if game else ()
            today = date.today()
            start = today - timedelta(days=77+today.weekday())
            daily = dict(self.db.execute('SELECT day,count(*) FROM game_rounds'+where+
                         (' AND' if where else ' WHERE')+' day>=? GROUP BY day',params+(start.isoformat(),)))
            total, earned, best, spent = self.db.execute(
                'SELECT count(*),sum(exp),max(exp),sum(ms) FROM game_rounds JOIN training_xp USING(token)'+where,params).fetchone()
            history = [dict(r) for r in self.db.execute(
                """SELECT game,source,level,hits,misses,ms,exp,played,points AS score,detail,
                points-(SELECT p.points FROM game_rounds a JOIN game_points p USING(token)
                        WHERE a.game=r.game AND a.level=r.level AND a.rowid<r.rowid
                        ORDER BY a.rowid DESC LIMIT 1) AS scoreDiff
                FROM game_rounds r JOIN training_xp USING(token) JOIN game_points USING(token)
                LEFT JOIN round_rules USING(token)"""+where+
                ' ORDER BY r.rowid DESC LIMIT 10 OFFSET ?',params+(page*10,))]
            task=self.calendar.current()
            difficulty={k:self._difficulty(k,None,True) for k in GAMES}
            upcoming=None
            if task and self.config['mode']=='plan':
                upcoming=dict(task=task,**self._difficulty(task['game'],task))
            return dict(total=total,bestExp=best,earned=earned or 0,trend=self.scores.trend(game,trend_level,trend_page),profile=self.growth.read(),spent=spent or 0,history=history,
                        days=[dict(day=d.isoformat(),count=daily.get(d.isoformat(),0))
                              for d in (start+timedelta(days=i) for i in range((today-start).days+1))],
                        levels={k:d['level'] for k,d in difficulty.items()},difficulty=difficulty,config=self.config,
                        games=list(GAMES.values()),courses=COURSES,relax=REST,upcoming=upcoming,
                        calendar=self.calendar.month(offset),after=self.after(
                            bool(self.study.next_card()), has_topic, has_civil=has_civil,
                            word_goal_met=word_goal_met, civil_goal_met=civil_goal_met,
                            topic_goal_met=topic_goal_met))

