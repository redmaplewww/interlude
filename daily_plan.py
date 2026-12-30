"""The five scheduled training days of each week, in presentation and play order.

Each line is one real session. Its first drills get priority if a player splits
the daily allowance between several plans. Day 5 revisits the week's anchor.
"""
def sessions(rows):
    result=[]
    for row in rows.strip().splitlines():
        title,*games=row.split()
        result.append(dict(title=title,games=games))
    return [result[i:i+5] for i in range(0,len(result),5)]


DAILY = {
    'balance':sessions("""
        找数与定位 grid flash flank odd corsi
        短时记忆 flash chimp grid track flank
        分辨方向 flank odd grid stroop flash
        追踪与回忆 track corsi odd chimp grid
        找数复盘 grid flash missing corsi flank
        数字顺序 chimp grid flash corsi odd
        路线记忆 corsi flash chimp track flank
        回看数字 back chimp corsi grid flash
        移动目标 track odd flash back grid
        顺序复盘 chimp corsi back track odd
        过滤干扰 flank stroop dual track corsi
        字义与颜色 stroop flank odd grid flash
        交替找数 dual grid missing stroop back
        跟踪与判断 track flank back odd corsi
        干扰复盘 flank stroop dual chimp flash
        对照第一周 grid flash flank odd corsi
        对照第二周 chimp corsi back grid odd
        对照第三周 flank stroop dual track flash
        记忆与切换 back dual chimp corsi stroop
        综合复盘 grid flash track flank dual
    """),
    'focus':sessions("""
        只看中间 flank grid odd stroop flash
        忽略相似字符 odd flank missing grid track
        颜色与方向 stroop flank odd corsi grid
        移动中的干扰 track flank flash odd stroop
        箭头复盘 flank grid stroop missing track
        忽略字义 stroop flank odd grid flash
        颜色与记忆 stroop flash corsi flank track
        区分相近符号 odd stroop missing chimp grid
        换规则再判断 dual flank stroop odd back
        颜色复盘 stroop flank dual track grid
        锁定目标 track flank stroop odd flash
        记住起点 flash track corsi chimp flank
        找回移动目标 track odd missing grid flank
        动静切换 flank track dual back stroop
        追踪复盘 track stroop grid corsi odd
        方向对照 flank grid odd stroop flash
        颜色对照 stroop back dual track flash
        追踪对照 track flank chimp corsi grid
        快速辨别 odd flank dual missing stroop
        综合复盘 flank stroop track grid odd
    """),
    'memory':sessions("""
        记住形状 flash chimp corsi track odd
        回忆位置 chimp flash grid corsi flank
        连点成线 corsi flash track chimp grid
        找回亮点 track flash odd corsi flank
        图案复盘 flash chimp corsi missing grid
        跟着顺序点 corsi chimp flash track flank
        数字与位置 chimp grid corsi flash odd
        先后顺序 corsi back chimp track grid
        路线与图案 flash corsi missing odd chimp
        路线复盘 corsi chimp back flash flank
        记最近几项 back corsi chimp flash odd
        数字更新 back grid dual flash chimp
        位置更新 track flash back corsi flank
        带干扰回忆 chimp back stroop odd corsi
        回看复盘 back corsi chimp track flash
        形状对照 flash chimp corsi track odd
        路线对照 corsi back grid chimp flank
        回看对照 back flash chimp odd stroop
        交替记忆 dual corsi flash back track
        综合复盘 flash corsi chimp back grid
    """),
    'vision':sessions("""
        分区找数 grid odd missing track flash
        区分字形 odd grid flank flash missing
        查漏补缺 missing grid odd corsi chimp
        跟住亮点 track odd flash flank grid
        搜索复盘 grid odd track missing dual
        核对顺序 grid missing odd track chimp
        缺号定位 missing odd grid flash flank
        查找两种颜色 dual missing grid odd stroop
        记住搜过的区域 flash grid missing track corsi
        缺号复盘 grid missing dual chimp track
        跟住移动点 track grid odd missing flash
        静止与移动 grid track corsi flank odd
        记住目标 flash track chimp odd grid
        排除干扰 odd track flank missing stroop
        追踪复盘 track grid dual flash flank
        找数对照 grid odd missing track flash
        缺号对照 missing dual grid corsi odd
        追踪对照 track flash grid chimp flank
        限定目标 dual track odd grid stroop
        综合复盘 grid missing track flank odd
    """),
    'switch':sessions("""
        红黑交替 grid dual flank stroop odd
        顺序与倒序 dual grid missing corsi flash
        颜色与方向 stroop flank dual odd track
        记住两组数 dual chimp back grid flank
        红黑复盘 grid dual stroop missing track
        读色与找数 stroop dual flank grid flash
        符号与方向 flank odd dual stroop corsi
        红黑与缺号 dual missing grid flank odd
        排除字义 stroop back dual track chimp
        换题复盘 stroop dual grid odd missing
        交替回忆 back dual stroop flank flash
        记住上一步 corsi back dual grid chimp
        保留两条线索 dual track back flash odd
        回看与判断 back flank stroop missing grid
        规则复盘 back dual stroop corsi track
        红黑对照 grid dual flank stroop odd
        颜色对照 stroop dual track flank flash
        数字对照 back dual corsi grid missing
        方向切换 flank stroop dual odd chimp
        综合复盘 grid dual back stroop track
    """),
}
