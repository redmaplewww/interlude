"""Cumulative training experience. One immutable award per completed round."""
from math import isqrt

AXES = ['专注','记忆','空间','搜索','应变','比对']
# Primary and secondary practice categories, not a cognitive assessment.
WEIGHTS = dict(grid=(3,0),chimp=(1,2),stroop=(0,4),flash=(2,1),
               track=(2,0),flank=(0,3),corsi=(1,2),pairs=(5,1),
               missing=(5,3),dual=(4,3),odd=(3,5),back=(1,4),
               reverse=(1,0),mirror=(2,5),route=(2,1),compare=(5,0),sort=(4,5))
TITLES = ['新手','入门','进阶','熟练','精通','高手','专家','大师']

def reward(level, quality):
    return 8 + round((14+4*level)*quality)

def profile(axes):
    total=sum(axes)
    # Level 1 needs 80 EXP, then each successive level costs 20 more.
    n=(isqrt(49+4*(total//10))-7)//2
    return dict(total=total,level=n+1,title=TITLES[min(n//3,len(TITLES)-1)],
                progress=total-10*n*(n+7),need=80+20*n,axes=axes,labels=AXES)

def split(game,xp):
    main,side=WEIGHTS[game]
    points=[0]*len(AXES)
    points[side]=(xp+2)//4
    points[main]=xp-points[side]
    return points

class Growth:
    def __init__(self,db):
        self.db=db
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS training_xp(
                token TEXT PRIMARY KEY REFERENCES game_rounds(token),
                exp INTEGER NOT NULL, quality REAL NOT NULL)""")
            # Legacy results are converted once. Never overwrite existing awards.
            db.executemany('INSERT INTO training_xp VALUES(?,?,?)',
                [(token,reward(lv,score/1000),score/1000) for token,lv,score in db.execute(
                'SELECT token,level,score FROM game_rounds LEFT JOIN training_xp USING(token) WHERE exp IS NULL')])

    def read(self,until=None):
        sql="""SELECT game,sum(exp),sum((exp+2)/4) FROM game_rounds r
               JOIN training_xp USING(token)"""
        if until is not None:
            sql+=' WHERE r.rowid<=?'
        axes=[0]*len(AXES)
        for game,total,side in self.db.execute(sql+' GROUP BY game',() if until is None else (until,)):
            i,j=WEIGHTS[game]
            axes[i]+=total-side
            axes[j]+=side
        return profile(axes)

    def result(self,token):
        row=self.db.execute("""SELECT r.rowid,game,exp,next_level FROM game_rounds r
                          JOIN training_xp USING(token) WHERE token=?""",(token,)).fetchone()
        if row:
            rid,game,xp,difficulty=row
            after=self.read(rid)
            delta=split(game,xp)
            before=profile([v-d for v,d in zip(after['axes'],delta)])
            return dict(exp=xp,nextLevel=difficulty,before=before,profile=after,delta=delta,
                        levelUp=after['level']>before['level'])

