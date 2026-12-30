"""Per-game points from persisted trial counts, independent of cumulative EXP."""
from difficulty import LEVELS, options, rules, base_rules
# Points for one correct item at difficulty 1 and the reference pace.
UNIT = dict(grid=10, chimp=35, stroop=20, flash=40, track=75, flank=15,
            corsi=42, pairs=50, missing=65, dual=14, odd=18, back=25,
            reverse=40,mirror=33,route=45,compare=24,sort=21)

def trials(g, lv, planned=False):
    pace=dict(grid=1250,chimp=1650,back=2400,odd=1900,stroop=1400,flash=1600,
              track=3500,flank=1100,corsi=1800,pairs=3900,missing=5000+lv*1400,dual=1700,
              reverse=1570,mirror=1550,route=1350+lv*430,compare=1040+lv*420,sort=1650)
    return rules(g,lv,options(g,0),planned)['count'],pace[g]

def points(game, level, hits, misses, ms):
    # Keep scores comparable with the first release. More prompts have a
    # proportionally larger time allowance, but no extra point multiplier.
    count=base_rules(game,level,options(game,0))['count']
    attempted=hits if game in ('grid','dual','pairs') else hits+misses
    budget=trials(game,level)[1]*attempted
    accuracy=hits/max(1,hits+misses)
    # Continuous speed contribution even for two perfect, fast rounds.
    speed=.7+.6*budget/(budget+ms)
    return round(UNIT[game]*count*(1+.2*(level-1))*accuracy*speed)

class Scores:
    def __init__(self,db):
        self.db=db
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS game_points(
                token TEXT PRIMARY KEY REFERENCES game_rounds(token),
                points INTEGER NOT NULL)""")
            db.execute('CREATE INDEX IF NOT EXISTS games_by_level ON game_rounds(game,level)')
            rows=db.execute("""SELECT token,game,level,hits,misses,ms FROM game_rounds
                          LEFT JOIN game_points USING(token) WHERE points IS NULL""").fetchall()
            db.executemany('INSERT INTO game_points VALUES(?,?)',
                           [(r[0],points(*r[1:])) for r in rows])

    def record(self,token,game,lv,hits,errors,ms):
        self.db.execute('INSERT INTO game_points VALUES(?,?)',
                        (token,points(game,lv,hits,errors,ms)))

    def compare(self,token):
        game,level,idx=self.db.execute(
            'SELECT game,level,rowid FROM game_rounds WHERE token=?',(token,)).fetchone()
        recent=[row[0] for row in self.db.execute(
            """SELECT points FROM game_rounds r JOIN game_points USING(token)
               WHERE game=? AND level=? AND r.rowid<=? ORDER BY r.rowid DESC LIMIT 10""",
            (game,level,idx))]
        return dict(score=recent[0],scoreDiff=recent[0]-recent[1] if len(recent)>1 else None,
                    recent=recent[::-1])

    def trend(self,game,level,page):
        if type(page) is not int or not 0<=page<=100000 or type(level) is not int or not 0<=level<=LEVELS:
            raise ValueError('无效的历史范围')
        if not game:
            last=self.db.execute('SELECT game FROM game_rounds ORDER BY rowid DESC LIMIT 1').fetchone()
            game=last[0] if last else 'grid'
        levels=[row[0] for row in self.db.execute(
            'SELECT level FROM game_rounds WHERE game=? GROUP BY level ORDER BY max(rowid) DESC',(game,))]
        if level not in levels:
            level=levels[0] if levels else 0
        query=' FROM game_rounds r JOIN game_points USING(token) LEFT JOIN round_rules USING(token) WHERE game=? AND level=?'
        args=(game,level)
        total,best,average=self.db.execute(
            'SELECT count(*),max(points),round(avg(points))'+query,args).fetchone()
        page=min(page,max(0,(total-1)//20))
        rows=[dict(r) for r in self.db.execute(
            'SELECT points AS score,played,ms,hits,misses,source,detail'+query+
            ' ORDER BY r.rowid DESC LIMIT 21 OFFSET ?',(*args,page*20))]
        for i,row in enumerate(rows[:20]):
            row['scoreDiff']=row['score']-rows[i+1]['score'] if i+1<len(rows) else None
            row['number']=total-page*20-i
        return dict(game=game,level=level,levels=sorted(levels),total=total,best=best,
                    average=average,page=page,rounds=rows[:20][::-1])

