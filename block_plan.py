"""Daily groups for the four-week courses. Stable across restarts and clients."""
from functools import lru_cache
from daily_plan import DAILY

BLOCK=5
# The day's five focal activities start the session. Later groups revisit
# individual skills between different exercises, including transfer tasks.
POOLS={
    'balance':'grid flash flank odd corsi compare reverse mirror track sort route chimp stroop missing back dual',
    'focus':'flank stroop odd track sort grid mirror route flash dual compare back corsi chimp',
    'memory':'flash corsi chimp reverse back route mirror track grid sort odd flank compare missing stroop dual',
    'vision':'grid odd missing track mirror route flash dual sort corsi flank compare chimp stroop',
    'switch':'dual stroop sort flank back compare route mirror grid reverse odd corsi track chimp flash',
}
FOCUS={
    'balance':'grid flash flank sort compare route mirror reverse',
    'focus':'flank stroop sort odd track',
    'memory':'flash corsi reverse chimp back route',
    'vision':'grid track mirror missing odd route',
    'switch':'dual sort stroop back compare flank',
}
NAMES={3:('热身','主练','挑战'),4:('热身','主练','交叉练习','挑战'),
       6:('热身','主练','巩固','交叉练习','进阶','挑战')}
# Nominal group difficulty, indexed by weekly base and chosen number of rounds.
CURVES={
    3:((1,2,3),(2,3,4),(3,4,5),(4,5,6)),
    4:((1,2,3,4),(2,3,4,4),(2,3,4,5),(3,4,5,6)),
    6:((1,1,2,2,3,4),(1,2,2,3,4,4),(2,2,3,4,4,5),(3,3,4,5,5,6)),
}

def stages(week,total,accuracy=(),rest=False):
    """A low-accuracy group gives a consolidation group, never a bigger jump."""
    if rest:
        return [dict(title='自选加练',base=week+2,level=week+2,hold=False) for _ in range((total+4)//5)]
    size=3 if total<=15 else 4 if total<=20 else 6
    curve=CURVES[size][week]
    result=[]
    for i,base in enumerate(curve):
        prev=result[-1]['level'] if i else base
        complete=i>0 and len(accuracy)>=BLOCK*i
        hold=complete and sum(accuracy[BLOCK*(i-1):BLOCK*i])/BLOCK<.75 and base>prev
        level=prev if hold else min(base,prev+1)
        result.append(dict(title=NAMES[size][i],base=base,level=level,hold=hold))
    return result

@lru_cache(maxsize=256)
def preferred(key,age,section):
    """Start with the day's theme, then rotate through related drills."""
    session=DAILY[key][age//7][age%7]
    anchor=session['games']
    pool=POOLS[key].split()
    focus=FOCUS[key].split()
    def rotate(items,at):
        j=at%len(items)
        return items[j:]+items[:j]
    if not section:
        return tuple(dict.fromkeys(anchor+pool))
    # Each subsequent group starts with a complementary skill. Mix in two
    # anchors in different positions so that practice of the theme is spaced.
    other=rotate([g for g in pool if g not in anchor],age*3+(section-1)*4)
    core=rotate(anchor,section*2+age)
    related=rotate([g for g in focus if g not in anchor] or other,section-1+age)
    order=[related[0],core[0],other[0],other[1],core[1],other[2]]
    return tuple(dict.fromkeys(order+other+core+related))

def choose(key,age,history,avoid):
    """Compose across plan boundaries, preserving already credited slots."""
    section,pos=divmod(len(history),BLOCK)
    order=preferred(key,age,section)
    current=history[section*BLOCK:]
    previous=history[max(0,(section-1)*BLOCK):section*BLOCK]
    common=len(set(previous)&set(current))
    # Distinct sets also matter when a day has six groups.
    earlier=[set(history[j:j+BLOCK]) for j in range(0,section*BLOCK,BLOCK)] if pos==4 else []
    candidates=[g for g in order if g not in current and g not in avoid]
    if not candidates:  # Includes custom extras, which always have priority.
        candidates=[g for g in order if g not in current]
    def rank(g):
        repeat=any(set(current+[g])==old for old in earlier)
        return (repeat, g in history[-3:], g in previous and common>=2,
                history.count(g)>=3, g in previous and pos<2)
    return min(candidates,key=rank)

@lru_cache(maxsize=256)
def sequence(key,age,history,amount,tail):
    """An immutable prefix keeps remaining cards stable after a restart."""
    picks=list(history)
    for _ in range(amount):
        start=len(picks)//BLOCK*BLOCK
        boundary=start+BLOCK-len(history)-amount
        # Do not spend one of the user's chosen extras in this or the
        # immediately preceding group. Padding represents later plans.
        avoid=tail[:max(0,boundary+BLOCK)]
        picks.append(choose(key,age,picks,avoid))
    return tuple(picks[len(history):])
