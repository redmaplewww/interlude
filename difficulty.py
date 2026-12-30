"""Rules for one immutable round, shared by the native and web boards."""
LEVELS = 6
BASES = (2,3,4,5)
SCHULTE = ('grid','dual')
LAYOUTS = ('auto','regular','irregular')
MARKS = ('auto','tint','plain')


def options(game,level,layout='auto',mark='auto'):
    if type(level) is not int or not 0<=level<=LEVELS or layout not in LAYOUTS or mark not in MARKS:
        raise ValueError('请选择跟随默认或 1–6 档难度，以及有效的布局和提示')
    if game not in SCHULTE and (layout!='auto' or mark!='auto'):
        raise ValueError('只有舒尔特练习可以单独调整布局和数字提示')
    return dict(level=level,layout=layout,mark=mark)


def base_rules(game,lv,choice):
    """All visible level descriptions are derived from the actual parameters."""
    n=lv+2
    side=(lv+1)//2+2
    trials=lv+5
    if game=='reverse':
        gap=930-65*lv
        return dict(count=n,gap=gap,info=f'{n} 个数字 · 每个 {gap} 毫秒 · 倒序输入')
    if game=='mirror':
        axis='左右' if lv<=2 else '左右或上下'
        return dict(side=side,count=n,axis=axis,info=f'{side}×{side} · {axis}镜像 · 还原 {n} 格')
    if game=='route':
        return dict(side=side,hops=lv+1,count=3+lv//2,info=f'{side}×{side} · 每题走 {lv+1} 步 · {3+lv//2} 题')
    if game=='compare':
        kind=('10 以内加法','20 以内加减','两边都算加减','两位数加减','加入乘法','两边各算两步')[lv-1]
        return dict(count=trials,info=f'{kind} · {trials} 题')
    if game=='sort':
        cards=2+(lv-1)//2
        mode='每两题换规则' if lv<=2 else '随机换规则' if lv<=4 else '随机换规则和位置'
        return dict(count=trials,cards=cards,info=f'{cards} 选 1 · {mode} · {trials} 题')
    if game in SCHULTE:
        layout=choice['layout']
        mark=choice['mark']
        if layout=='auto':
            layout='irregular' if lv>=4 else 'regular'
        if mark=='auto':
            mark='plain' if lv>=3 else 'tint'
        black=(5,8,13,18,25,32)[lv-1]
        count=n*n if game=='grid' else black*2-1
        shape=f'{n}×{n}' if layout=='regular' else '不规则'
        tip='浅色标记' if mark=='tint' else '无标记'
        return dict(side=n,layout=layout,mark=mark,black=black,count=count,
                    info=f'{shape} · {count} 格 · {tip}')
    if game=='chimp':
        hide=(0,0,0,4500,3400,2500)[lv-1]
        prompt=f'{hide/1000:g} 秒后自动隐藏' if hide else '点 1 后隐藏'
        return dict(side=side,count=lv+3,hide=hide,info=f'{lv+3} 个数字 · {prompt}')
    if game=='flash':
        show=1800-150*lv
        return dict(side=side,count=n,show=show,info=f'{side}×{side} · 记 {n} 格 · 显示 {show/1000:g} 秒')
    if game=='corsi':
        gap=760-65*lv
        return dict(side=side,count=n,gap=gap,info=f'{side}×{side} · {n} 步 · 每步 {gap} 毫秒')
    if game=='track':
        count=(2,2,3,3,4,5)[lv-1]
        travel=2300+lv*340
        return dict(count=count,dots=trials,travel=travel,speed=68+21*lv,
                    info=f'{trials} 个点中追踪 {count} 个 · 移动 {travel/1000:g} 秒')
    if game=='pairs':
        return dict(count=lv+1,info=f'{lv+1} 组词义配对 · 共 {2*(lv+1)} 张卡')
    if game=='missing':
        return dict(side=n,count=3,info=f'{n}×{n} · 在 1–{n*n+1} 中找缺号 · 3 题')
    if game=='odd':
        return dict(side=n,count=trials,info=f'{n}×{n} · 从 {n*n} 个字符中找不同 · {trials} 题')
    if game=='stroop':
        k=min(5,n)
        hint=('彩色选项' if lv<=3 else '单色选项' if lv==4 else '单色乱序' if lv==5 else '单色乱序，全部冲突')
        return dict(colors=k,mono=lv>=4,shuffle=lv>=5,conflict=lv==6,count=trials,
                    info=f'{k} 色 · {hint} · {trials} 题')
    if game=='flank':
        half=1+(lv+1)//2
        k=4 if lv>=4 else 2
        return dict(half=half,directions=k,mixed=lv>2,shuffle=lv==6,count=trials,
                    info=f'{2*half+1} 支箭头 · {k} 个方向 · {trials} 题'+(' · 乱序' if lv==6 else ''))
    if game=='back':
        lag=(lv+1)//2
        gap=1200-75*lv
        return dict(lag=lag,gap=gap,count=trials,info=f'回看 {lag} 步 · 起始间隔 {gap} 毫秒 · {trials} 题')
    raise ValueError('未知训练项目')


# One reminder and one award per round. Short tasks use several independent
# prompts. These counts are fixed at launch, never a time gate.
BOARDS = {
    'grid':    (3,2,1,1,1,1),
    'dual':    (2,1,1,1,1,1),
    'flash':   (4,4,3,3,3,3),
    'chimp':   (3,3,2,2,2,2),
    'corsi':   (3,3,3,2,2,2),
    'track':   (2,2,2,2,2,2),
    'pairs':   (3,2,2,1,1,1),
    'reverse': (3,2,2,2,2,2),
    'mirror':  (4,3,3,3,2,2),
}
QUESTIONS = {
    'odd':     (7,7,7,6,6,6),
    'flank':   (8,9,9,8,8,8),
    'stroop':  (7,7,7,7,7,8),
    'compare': (6,6,6,5,5,4),
    'back':    (7,8,8,8,8,9),
    'sort':    (8,9,9,10,10,11),
    'route':   (5,5,5,5,5,6),
    'missing': (3,3,2,2,1,1),
}

def rules(game,lv,choice,planned=False):
    r=base_rules(game,lv,choice)
    if game in QUESTIONS:
        # Leave board geometry, exposure intervals and distractors unchanged.
        number=QUESTIONS[game][lv-1]
        r['info']=r['info'].replace(f"· {r['count']} 题", f"· {number} 题")
        r['count']=number
    if game in SCHULTE:
        r['cells']=r['count']
        if planned:
            cap=20 if game=='grid' else 16
            if r['cells']>cap:
                r['count']=cap
                r['info']+=f' · 找前 {cap} 个'
    r['boards']=BOARDS[game][lv-1] if game in BOARDS else 1
    r['perBoard']=r['count']
    if r['boards']>1:
        unit='盘' if game in SCHULTE or game=='pairs' else '题'
        r['info']=f"本局 {r['boards']} {unit} · 每{unit} "+r['info']
        r['count']*=r['boards']
    return r
