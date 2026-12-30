'use strict';
function makePlanner({save,openGame,displayTab,setMonth}){
  let chosen='', selectedDate='', last='', latest, catalog, offset=0, weekIndex=-1;
  const main=$('cp-main'),rest=$('ga-rest');
  const pct=(a,b)=>b?Math.round(a*100/b):0;
  const duration=s=>s>59?Math.ceil(s/60)+' 分钟':s+' 秒';
  const palette=['#5359dc','#008873','#a151b9','#b76712','#2771b8'];
  function logo(i){
    const paths=[
      '<path d="M4 20h32M20 4v32M4 20l10-10 6 10 6-10 10 10M4 20l10 10 6-10 6 10 10-10"/>',
      '<circle cx="20" cy="20" r="12"/><circle cx="20" cy="20" r="4" fill="currentColor"/><path d="M20 2v10m0 16v10M2 20h10m16 0h10"/>',
      '<path d="M6 26l10-12 9 13 10-19" stroke-dasharray="3 4"/><circle cx="6" cy="26" r="4"/><circle cx="16" cy="14" r="4"/><circle cx="25" cy="27" r="4"/><circle cx="35" cy="8" r="4"/>',
      '<path d="M2 20q18-24 36 0-18 24-36 0Z"/><circle cx="20" cy="20" r="7"/><circle cx="20" cy="20" r="2" fill="currentColor"/>',
      '<path d="M5 9h4c12 0 10 22 22 22h5m-6-6 6 6-6 6M5 31h4c12 0 10-22 22-22h5m-6-6 6 6-6 6"/>'
    ];
    return '<svg width="34" height="34" viewBox="0 0 40 40" stroke="currentColor" fill="none" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+paths[i]+'</svg>';
  }
  const clock=ms=>Math.floor(ms/60000)+':'+String(Math.floor(ms/1000)%60).padStart(2,'0');
  const md=iso=>+iso.slice(5,7)+'/'+ +iso.slice(8);
  function dose(data){
    const {config:c,calendar:cal}=data, day=cal.current;
    const week=day.cycleDay?Math.ceil(day.cycleDay/7):1;
    const finished=cal.weeks.reduce((n,w)=>n+w.done,0);
    return `<article class="cp-dose">
      <div class="ga-line"><div><h2>每日训练量</h2><p>每 5 局一组，每周练 5 天。用时仅供参考，答得快也不会加题。</p></div>
        <div class="freq-select" role="group" aria-label="每天的训练局数">${[15,20,30].map(n=>'<button data-do="rounds" data-key="'+n+'" aria-pressed="'+(c.rounds===n)+'">'+n+' 局'+(n===20?' · 标准':'')+'</button>').join('')}</div>
      </div>
      <div class="cp-cycle">
        <div class="cp-cycle-title"><b>四周进度</b><span>${finished} / 20 天</span><a class="ga-link" href="#games/combo">查看组合方案 ↓</a></div>
        ${cal.weeks.map((w,i)=>`<div class="${i+1===week?'cp-active':''}">
          <div class="ga-line"><b>第 ${i+1} 周</b><span>${w.done} / ${w.days} 天</span></div>
          <div class="cp-base">${w.curve.map(s=>s.level).join(' → ')+' 档'}</div>
          <div class="cp-meter"><i style="width:${pct(w.completedRounds,w.totalRounds)}%"></i></div>
          <div class="ga-line"><small>${md(w.start)} – ${md(w.end)}</small><small>${w.completedRounds} / ${w.totalRounds} 局</small></div>
        </div>`).join('')}
      </div>
      </article>`;
  }
  function segments(row){
    if(!row.rounds||row.rest||!row.total)return '';
    const parts=Math.ceil(row.total/5);
    return '<div class="cp-segments">'+Array.from({length:parts},(_,i)=>{
      const size=Math.min(5,row.total-i*5),amount=Math.min(size,Math.max(0,row.done-i*5));
      return `<div class="${amount===size?'done':''}"><div class="cp-meter"><i style="width:${pct(amount,size)}%"></i></div>
        <small>${row.blocks[i].title}　${amount===size?'✓':amount+'/'+size}</small></div>`;
    }).join('')+'</div>';
  }
  function receipts(row){
    const completed=row.steps.filter(s=>s.done&&s.played);
    if(!completed.length)return '';
    const counts=new Map(),names={...model.bridge.agents,web:'网页'};
    const time=s=>new Date(s.played*1000).toTimeString().slice(0,8);
    const source=s=>Object.hasOwn(names,s.source)?names[s.source]:'其他';
    for(const s of completed)counts.set(source(s),(counts.get(source(s))||0)+1);
    const range=completed.length===1?time(completed[0]):time(completed[0]).slice(0,5)+' – '+time(completed.at(-1)).slice(0,5);
    return `<details class="cp-receipts"><summary>今日记录　${range}</summary>
      <p>${Array.from(counts,([name,n])=>name+' '+n+' 局').join('　·　')}</p>
      <ol>${completed.map(s=>`<li><time>${time(s)}</time><b>${catalog[s.game].name}</b><span>${source(s)}</span></li>`).join('')}</ol></details>`;
  }
  function queue(data){
    const c=data.config,row=data.calendar.current;
    const next=row.steps.find(x=>!x.done),ordered=c.mode==='plan';
    const btn=ordered?(next?(row.done?'继续 · ':'开始 · ')+catalog[next.game].name:data.after==='word'?'继续背词':data.after==='civil'?'去考公刷题':data.after==='topic'?'去领域导学':data.after==='relax'?'去放松':'查看训练记录'):'启用训练计划';
    const extra=next?.plan==='extra';
    const text=!ordered?'启用计划后，按顺序完成的训练会计入进度。':next?
      ('还剩 '+(row.total-row.done)+' 局'+(extra?'加练':'')+(row.seconds?'，约需 '+duration(row.seconds):'')):
      row.rest?'今天休息。想练的话可以随时去自由练习。':'今天的训练做完了';
    const study=model.study;
    const civil=model.civilSummary||{todayDone:0,dailyGoal:0,goalMet:false,activeMistakes:0,hasAvailable:false};
    const topic=model.topicSummary||{todayTotal:0,dailyGoal:0,goalMet:false,due:0,hasAvailable:false};
    const wordStatus=!ordered||!c.wordsAfter?'独立学习'
      :next?'当天训练和加练完成后自动弹词'
      :data.after!=='word'?study.today>=study.dailyGoal?'今日已达标，待接力下一项':'暂无新词或到期复习词'
      :study.today>=study.dailyGoal?'已达标，继续背词':'已进入背词阶段';
    const civilStatus=!ordered||!c.civilAfter?'独立学习'
      :next?'当天训练完成后自动接力刷题'
      :data.after!=='civil'?civil.goalMet?'今日已达标，待接力下一项':'等待前序环节达标'
      :civil.goalMet?'已达标，可继续刷题':'已进入考公刷题阶段';
    const topicStatus=!ordered||!c.topicAfter?'独立学习'
      :next?'当天训练完成后自动接力导学'
      :data.after!=='topic'?topic.goalMet?'今日已达标，待接力下一项':'等待前序环节达标'
      :topic.goalMet?'已达标，可继续导学':'已进入领域导学阶段';
    const route=(c.wordsAfter?' → 背单词':'')+(c.civilAfter?' → 考公刷题':'')+(c.topicAfter?' → 领域导学':'')+(c.relaxAfter?' → 放松':'');
    return `<article class="cp-queue">
      <div class="cp-hero"><div class="cp-above">
      <div class="ga-line"><h2>${row.rest?'今日休息':'今日训练'}</h2><span class="cp-route">${ordered?'按序训练'+route:'手动练习'}</span></div>
      <div class="cp-reset"><time datetime="${row.day}">${+row.day.slice(5,7)} 月 ${+row.day.slice(8)} 日</time> · 每天 00:00 按本机时间重置</div>
      ${row.total?`<div class="cp-num"><strong>${row.done}</strong> / ${row.total} 局 ${row.spentMs?'<span>已练 '+clock(row.spentMs)+'</span>':''}</div>`:''}
      ${segments(row)}
      <p>${text}</p>${receipts(row)}<button class="primary compact" data-do="start">${btn}　→</button></div></div>
      <div class="cp-flow">
      ${row.groups.map((p,i)=>{
        const at=c.plans.indexOf(p.id);
        const timing=p.total?p.done+' / '+p.total+' 局':'';
        const label=p.week!=null?'第 '+(p.week+1)+' 周 · 第 '+((p.day-1)%7+1)+' 天 · '+p.variant:'';
        return `<div class="cp-group">
          <div class="ga-line"><div><b>${i+1}　${p.name}</b> <small>${label}</small></div>
          <div class="cp-sort">${at>0?'<button title="上移'+p.name+'" data-do="up" data-key="'+p.id+'">↑</button>':''}${at>=0&&at<c.plans.length-1?'<button title="下移'+p.name+'" data-do="down" data-key="'+p.id+'">↓</button>':''}<small>${p.complete&&p.total?'✓ ':''}${timing}</small></div></div>
        </div>`;
      }).join('')}
      ${row.total?`<div class="cp-blocks">${row.blocks.map((b,i)=>{
        const on=i*5<=row.done&&row.done<(i+1)*5&&row.done<row.total;
        const complete=b.done===b.games.length;
        const items=row.steps.slice(i*5,(i+1)*5);
        return `<div class="cp-stage${on?' current':complete?' completed':''}">
          <div class="cp-stage-label"><b>${i+1}　${b.title}</b><span>${b.hold?'巩固 · ':''}${b.label||b.level} 档</span></div>
          <div class="cp-path">${items.map(x=>`<span class="${x.done?'passed':next===x?'up-next':''}" title="${x.name} · ${x.level} 档">${x.done?'✓ ':next===x?'▶ ':''}${x.plan==='extra'?'加练 · ':''}${catalog[x.game].name}</span>`).join('')}</div>
        </div>`;
      }).join('')}</div>`:''}
      <div class="ga-line cp-word"><div><b>背单词</b>　<small>今日 ${study.today} / ${study.dailyGoal} 词 · ${wordStatus}</small></div><a class="ga-link" href="#today">手动背词 ↗</a></div>
      <div class="ga-line cp-word"><div><b>考公刷题（今日 ${civil.todayDone} / ${civil.dailyGoal} 题）</b>　<small>${civilStatus}${civil.activeMistakes?' · 待巩固错题 '+civil.activeMistakes+' 道':''}</small></div><a class="ga-link" href="#civil">去刷题 ↗</a></div>
      <div class="ga-line cp-word"><div><b>领域导学（今日 ${topic.todayTotal} / ${topic.dailyGoal} 节）</b>　<small>${topicStatus}${topic.due?' · 待复习 '+topic.due+' 节':''}</small></div><a class="ga-link" href="#topics">去导学 ↗</a></div>
      ${c.relaxAfter?'<div class="ga-line cp-word"><b>放松一下</b><small>前面各项达标后接力随机弹出 · '+c.rest.length+' 款可选</small></div>':''}
      </div></article>`;
  }
  function monthCard(cal){
    const day=cal.days.find(x=>x.day===selectedDate)||cal.days.find(x=>x.day===cal.today)||cal.days[0];
    const planned=cal.days.filter(d=>d.total&&!d.rest),done=cal.days.reduce((v,d)=>v+d.done,0);
    const hit=planned.filter(d=>d.complete).length;
    const detail=d=>d.rest?'休息日'+(d.total?' · 加练 '+d.done+' / '+d.total+' 局':''):
      d.done+' / '+d.total+' 局'+(d.total&&d.complete?' · 已完成':'');
    return `<article class="cp-month"><div class="ga-line"><h2>${cal.label.slice(0,4)} 年 ${+cal.label.slice(5)} 月</h2>
      <div class="cp-sort"><button data-do="prev" aria-label="上个月" ${offset<=-60?'disabled':''}>‹</button><button data-do="now">本月</button><button data-do="next" aria-label="下个月" ${offset>=12?'disabled':''}>›</button></div></div>
      <div class="ga-line cp-sum"><b>月计划　${hit} / ${planned.length} 天</b><span>已练 ${done} 局</span></div>
      <div class="cp-meter"><i style="width:${pct(hit,planned.length)}%"></i></div>
      <div class="cp-grid">${[...'一二三四五六日'].map(d=>'<small>'+d+'</small>').join('')}${'<div></div>'.repeat(cal.weekday)}
      ${cal.days.map(d=>`<button data-do="day" data-key="${d.day}" title="${d.day} ${detail(d)}" class="${d.day===day.day?'picked ':''}${d.day===cal.today?'today ':''}${d.rest?'rest ':''}${!d.total?'void':d.complete?'full':d.done?'some':d.day<cal.today?'past':''}">${+d.day.slice(-2)}</button>`).join('')}</div>
      <div class="cp-date"><div class="ga-line"><b>${+day.day.slice(5,7)} 月 ${+day.day.slice(-2)} 日${day.day===cal.today?' · 今天':''}</b><small>${detail(day)}</small></div>
      ${day.groups.filter(g=>g.games.length).map(g=>'<p><strong>'+g.name+(g.variant?' · '+g.variant:'')+' · '+g.done+'/'+g.total+' 局</strong></p>').join('')||'<p>'+(day.rest?'没有安排训练，可以直接背词。':'当天尚未安排训练')+'</p>'}
      ${day.blocks.map(b=>`<p><b>${b.title} · ${b.label||b.level} 档</b>　${b.games.map(id=>catalog[id].name).join('、')}</p>`).join('')}</div>
      <div class="cp-key"><span>已达标</span><span>部分完成</span><span>未完成</span><span>休息</span></div>
    </article>`;
  }
  function schedule(data,p){
    const {config:cfg,calendar:cal}=data;
    const current=Math.floor(((cal.current.cycleDay||1)-1)/7);
    const at=weekIndex===-1?current:weekIndex, week=cal.weeks[at], plan=p.weeks[at];
    const dates=week.schedule;
    const focusDay=Math.max(0,dates.slice(0,5).findIndex(d=>d.day===cal.today));
    const days=plan.sessions.map((session,index)=>{
      const date=dates[index],today=date.day===cal.today;
      const group=date.groups.find(g=>g.id===p.id&&g.total);
      const title=group?group.variant:session.title;
      const status=group?(group.complete?'已完成':group.done?group.done+' / '+group.total+' 局':group.total+' 局'):'预览';
      const blocks=group?date.blocks:week.curve.map((b,i)=>({...b,games:session.blocks[i]}));
      const selected=blocks.map((b,i)=>({...b,index:i,games:b.games.filter((id,k)=>!group||b.plans[k]===p.id)})).filter(b=>b.games.length);
      const total=new Set(selected.flatMap(b=>b.games)).size;
      return `<details class="cp-training-day${today?' is-today':''}" ${index===focusDay?'open':''} ${today?'aria-current="date"':''}>
        <summary><div class="cp-day-name"><time datetime="${date.day}">${today?'今天':md(date.day)}</time><b>${title}</b></div>
        <span class="cp-outline">${total} 款游戏　·　${selected.length} 组</span>
        <span class="cp-load${group?.complete?' complete':''}">${status}</span></summary>
        <div class="cp-drill-list">${selected.map(b=>`<div class="cp-drill-row"><b>第 ${b.index+1} 组　${b.title}</b>
          <span>${b.hold?'巩固 · ':''}${b.label||b.level} 档</span><div class="cp-drills">${b.games.map(id=>`<button data-do="game" data-key="${id}" title="查看玩法或自由练习">${catalog[id].name}</button>`).join('')}</div></div>`).join('')}</div>
      </details>`;
    }).join('');
    return `<div class="cp-schedule">
      <div class="cp-week-select" role="group" aria-label="查看每周安排">
        ${cal.weeks.map((w,i)=>`<button data-do="week" data-key="${i}" aria-pressed="${i===at}"><b>第 ${i+1} 周</b><small>${md(w.start)} – ${md(w.end)}</small></button>`).join('')}
      </div>
      <div class="cp-week-topic"><h3>${plan.title}</h3><span>${week.curve.map(s=>s.level).join(' → ')} 档</span><p>${plan.tip}</p></div>
      <div class="cp-calendar-list">${days}</div>
      <div class="cp-days-off"><b>${md(dates[5].day)} – ${md(dates[6].day)}　休息</b><span>${cfg.extra.length?'只安排自选加练。':'可以直接背词。'}</span></div>
    </div>`;
  }
  function choices(data){
    const cfg=data.config;
    const p=data.courses.find(x=>x.id===chosen)||data.courses[0];
    const i=data.courses.indexOf(p), selected=cfg.plans.includes(p.id);
    const group=data.calendar.current.groups.find(g=>g.id===p.id);
    const stats=data.calendar.days.flatMap(d=>d.groups.filter(s=>s.id===p.id&&s.total));
    const count=stats.reduce((n,g)=>n+g.done,0);
    return `<article class="cp-courses" id="cp-courses">
      <div class="ga-line"><h2>组合训练方案</h2><span class="ga-muted">已选 ${cfg.plans.length} / ${data.courses.length} 套　·　多套共用每天的 ${cfg.rounds} 局</span></div>
      <p class="ga-muted">每周 5 种组合，四周共 20 个训练日。点方案名查看日程，加入后在「今日训练」里调整顺序。</p>
      <div class="cp-pick">${data.courses.map((x,k)=>`<div style="--tone:${palette[k]}" class="${p.id===x.id?'open':''}">
        <button data-do="show" aria-pressed="${p.id===x.id}" data-key="${x.id}">${logo(k)}<b>${x.name}</b><small>${x.focus}</small></button>
        <button class="cp-choose" data-do="toggle" data-key="${x.id}" aria-pressed="${cfg.plans.includes(x.id)}">${cfg.plans.includes(x.id)?'✓ 第 '+(cfg.plans.indexOf(x.id)+1)+' 项':'＋ 加入计划'}</button></div>`).join('')}</div>
      <div class="cp-detail" style="--tone:${palette[i]}">
        <div class="ga-line"><h2>${p.name}</h2><small>${selected&&group?'第 '+group.day+' / 28 天　·　所选月完成 '+count+' 局':'日程预览 · 加入后与其他方案平分剩余局数'}</small></div>
        <p>${p.goal}</p>
        <p><b>相关脑区</b>　${p.region}。点下方游戏名查看玩法和研究出处。</p>
      </div>
      ${schedule(data,p)}
      <p class="ga-note">计划自动安排难度。如果这组的平均正确率低于 75%，下一组就留在当前档位。之后每组最多升一档。手动选档只影响<a class="ga-link" href="#games/play">自由练习</a>。</p>
      <p class="ga-muted">在<a class="ga-link" href="#games/stats">训练记录</a>里对比同款、同难度的成绩。成绩反映练习熟练度，不能据此判断脑区变化。<a class="ga-link" target="_blank" rel="noreferrer" href="https://pubmed.ncbi.nlm.nih.gov/27697851/">研究综述 ↗</a></p>
      <div class="ga-line ga-cut"><h2>自选加练</h2><small>已选 ${cfg.extra.length} / 6</small></div>
      <p class="ga-muted">每款一局，按勾选顺序排在最后，计入每日总局数。今天的名额用完后，新加的项目从明天开始。休息日只保留加练。</p>
      <div class="cp-add">${data.games.map(x=>'<button data-do="extra" data-key="'+x.id+'" aria-pressed="'+cfg.extra.includes(x.id)+'">'+(cfg.extra.includes(x.id)?(cfg.extra.indexOf(x.id)+1)+'　':'＋ ')+x.name+'</button>').join('')}</div>
    </article>`;
  }
  function draw(data,byId,n,tab){
    if(latest&&latest.calendar.today!==data.calendar.today){selectedDate='';weekIndex=-1}
    latest=data;catalog=byId;offset=n;
    const c=data.config;
    if(!chosen)chosen=c.plans[0];
    if(tab==='rest')return drawRest(data);
    if(tab!=='prefs')return;
    const key=JSON.stringify([data.calendar,c,data.difficulty,data.after,model.study.today,model.study.dailyGoal,model.civilSummary,model.topicSummary,chosen,selectedDate,weekIndex]);
    if(key!==last){
      last=key;
      const focus=document.activeElement;
      const attr=focus?.dataset.do, id=focus?.dataset.key;
      const keepOpen=main.querySelector('.cp-receipts[open]')&&main.querySelector('.cp-reset time')?.dateTime===data.calendar.today;
      main.innerHTML=dose(data)+'<div class="cp-board">'+queue(data)+monthCard(data.calendar)+'</div>'+choices(data);
      if(keepOpen)main.querySelector('.cp-receipts')?.setAttribute('open','');
      if(attr)Array.from(main.querySelectorAll('[data-do]')).find(x=>x.dataset.do===attr&&x.dataset.key===id)?.focus({preventScroll:true});
      $('cp-after').hidden=c.mode!=='plan';
      $('cp-after').innerHTML=`<div class="cp-after"><label><input type="checkbox" data-after="wordsAfter" ${c.wordsAfter?'checked':''}> 背单词　当天训练完成后开始，达成今日目标后自动接力下一项</label><a href="#settings" class="ga-link">调整每日目标 ↗</a></div>
      <div class="cp-after"><label><input type="checkbox" data-after="civilAfter" ${c.civilAfter?'checked':''}> 考公刷题　背单词达标后自动接力，达成今日刷题目标后自动接力下一项</label><a href="#civil" class="ga-link">进入考公刷题 ↗</a></div>
      <div class="cp-after"><label><input type="checkbox" data-after="topicAfter" ${c.topicAfter?'checked':''}> 领域导学　考公刷题达标后自动接力，达成今日导学目标后自动接力下一项</label><a href="#topics" class="ga-link">选择学习方向 ↗</a></div>
      <div class="cp-after"><label><input type="checkbox" data-after="relaxAfter" ${c.relaxAfter?'checked':''}> 放松游戏　前面各项达标后接力弹出</label><button class="ga-link" id="cp-to-rest">选择游戏 ›</button></div>`;
      $('cp-to-rest').onclick=()=>displayTab('rest');
      all('[data-after]').forEach(el=>el.onchange=()=>save({[el.dataset.after]:el.checked}));
    }
  }
  function launch(data){
    const c=data.config, step=data.calendar.current.steps.find(s=>!s.done);
    if(c.mode!=='plan')return save({mode:'plan'});
    if(step)openGame(step.game,data.upcoming);
    else if(data.after==='word')location.hash='today';
    else if(data.after==='civil')location.hash='civil';
    else if(data.after==='topic')location.hash='topics';
    else if(data.after==='relax')displayTab('rest');
    else displayTab('stats');
  }
  main.onclick=e=>{
    const btn=e.target.closest('[data-do]');
    if(!btn||btn.disabled)return;
    const {do:act,key:k}=btn.dataset;
    const c=latest.config, plans=c.plans.slice(),idx=plans.indexOf(k);
    if(act==='start')return launch(latest);
    if(act==='rounds')return save({rounds:+k});
    if(act==='week')weekIndex=+k;
    if(act==='game')return openGame(k);
    if(act==='show')chosen=k;
    if(act==='day')selectedDate=k;
    if(act==='toggle'){
      if(idx>=0&&plans.length===1)return toast('请先加入另一套方案，再移除这一套');
      if(idx>=0)plans.splice(idx,1);else plans.push(k);
      chosen=k;
      return save({plans,mode:'plan'});
    }
    if(act==='up'||act==='down'){
      const j=idx+(act==='up'?-1:1);
      [plans[idx],plans[j]]=[plans[j],plans[idx]];
      return save({plans});
    }
    if(act==='extra'){
      if(c.extra.length>=6&&!c.extra.includes(k))return toast('最多加练 6 项');
      return save({extra:c.extra.includes(k)?c.extra.filter(x=>x!==k):[...c.extra,k],mode:'plan'});
    }
    if(['prev','now','next'].includes(act)){
      selectedDate='';
      return setMonth(act==='now'?0:offset+(act==='prev'?-1:1));
    }
    draw(latest,catalog,offset,'prefs');
  };
  function follow(data,byId,dlg){
    const step=data.calendar.current.steps.find(s=>!s.done);
    const button=$('cp-next');
    button.hidden=false;
    $('ga-begin').classList.add('cp-replay');
    const row=data.calendar.current;
    const progress=step?'已练 '+row.done+' / '+row.total+' 局　':'';
    button.textContent=step?progress+row.blocks[Math.floor(row.done/5)].title+' · '+byId[step.game].name+' '+step.level+' 档':data.after==='word'?'训练完成，去背词':data.after==='civil'?'训练完成，去刷题':data.after==='topic'?'训练完成，去领域导学':data.after==='relax'?'训练完成，去放松':'今日训练完成';
    button.onclick=()=>{
      dlg.addEventListener('close',()=>launch(latest),{once:true});
      dlg.close();
    };
  }
  function preview(canvas,id){
    const r=createRest({game:id});
    if(id==='bloom'){
      r.tap(0,128,85);r.tick(260);r.tap(0,262,124);r.tick(540);
    }
    if(id==='cookie')for(let i=0;i<4;i++){r.tap(i*3);r.tick(1000)}
    if(id==='wrap'){[2,10,18,24,25].forEach(i=>r.tap(i));r.tick(600)}
    paintRest(canvas,r.frame());
  }
  function repaintRest(){
    if(!rest)return;
    rest.querySelectorAll('[data-relax]').forEach(btn=>{
      const canvas=btn.querySelector('canvas');
      if(canvas)preview(canvas,btn.dataset.relax);
    });
  }
  function drawRest(data){
    const c=data.config;
    if(!rest.children.length){
      rest.innerHTML=`<div class="ga-line ga-sub"><h2>放松小游戏</h2><button class="ga-btn" id="cp-rand">随机放松 ↝</button></div>
      <div class="cp-rest-grid">${data.relax.map(x=>`<article>
      <button data-relax="${x.id}"><canvas width="800" height="620"></canvas><b>${x.name}</b>
      <p>${x.rule}</p></button>
      <label><input type="checkbox" data-include="${x.id}"> 加入随机放松</label></article>`).join('')}</div>
      <p class="ga-muted" id="cp-rest-count"></p>
      <div class="ga-modes"><button data-rest-mode="plan">完成每日安排后弹出</button><button data-rest-mode="relax">只弹放松游戏</button><button data-rest-mode="off">只手动玩</button></div>`;
      all('[data-relax]').forEach(btn=>{
        preview(btn.querySelector('canvas'),btn.dataset.relax);
        btn.onclick=()=>openGame(btn.dataset.relax);
      });
      $('cp-rand').onclick=()=>{const a=latest.config.rest;openGame(a[Math.floor(Math.random()*a.length)])};
      all('[data-include]').forEach(el=>el.onchange=()=>{
        const ids=all('[data-include]:checked').map(b=>b.dataset.include);
        if(!ids.length){el.checked=true;return toast('至少保留一款随机放松游戏')}
        save({rest:ids});
      });
      all('[data-rest-mode]').forEach(el=>el.onclick=()=>{
        const m=el.dataset.restMode;
        save(m==='off'?{mode:latest.config.mode==='relax'?'plan':latest.config.mode,relaxAfter:false}:
          {mode:m,relaxAfter:m==='plan'});
      });
    }else{
      repaintRest();
    }
    $('cp-rest-count').textContent='今天已放松 '+data.calendar.rests+' 次。放松不计 EXP，不改变难度或训练进度。点游戏名可选择在哪个窗口玩。';
    all('[data-include]').forEach(el=>el.checked=c.rest.includes(el.dataset.include));
    const m=c.mode==='relax'?'relax':c.mode==='plan'&&c.relaxAfter?'plan':'off';
    all('[data-rest-mode]').forEach(el=>el.setAttribute('aria-pressed',el.dataset.restMode===m));
  }
  function paint(board,st,advance,g){
    let canvas=board.firstChild;
    if(!canvas){
      canvas=document.createElement('canvas');
      canvas.width=800;canvas.height=620;
      canvas.setAttribute('aria-label',catalog[g].rule);
      board.append(canvas);
      function tap(e){
        const b=canvas.getBoundingClientRect();
        const x=(e.clientX-b.left)*400/b.width,y=(e.clientY-b.top)*310/b.height;
        const id=hitRest(canvas.restState,x,y);
        if(id>=0)advance(id,x,y);
      }
      canvas.onpointerdown=e=>{if(e.button===0){canvas.setPointerCapture(e.pointerId);tap(e)}};
      canvas.onpointermove=e=>{if((e.buttons&1)&&['wrap','leaves'].includes(g))tap(e)};
    }
    paintRest(canvas,st);
  }
  return {draw,follow,paint,preview,repaintRest};
}
