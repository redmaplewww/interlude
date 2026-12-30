'use strict';
(() => {
  const root = $('games');
  const link = pmid => 'https://pubmed.ncbi.nlm.nih.gov/' + pmid + '/';
  const modes = {plan:'按计划执行',games:'自由练习',words:'只背单词',civil:'只刷考公题',topic:'领域导学',relax:'只玩放松游戏'};
  const sources = {...labels,web:'网页'};
  let data, byId, tab='prefs', game='', page=0, seq=0, active='', saving=false, month=0;
  let trendLevel=0,trendPage=0,openedLevel=0,route='';
  const icons = {
    mirror:['●','','●','','●','','●','','●'],compare:['6','+','3','','>','','5','+','2'],
    reverse:['7','2','4','','←','','4','2','7'],sort:['●','▲','■','◆','▲','●','▲','■','◆'],
    route:['','→','↓','','↑','●','●','↑',''],
    odd:['P','P','P','P','P','P','P','Q','P'],back:['3','5','3','7','5','6','8','2','8'],
    grid:['1','7','3','9','2','6','5','4','8'], chimp:['1','·','3','·','2','·','4','·','5'],
    stroop:['红'], flash:['','','','','','','','',''], track:['●','●','●','●','●','●','●','●','●'],
    flank:['→','←','→'], corsi:['','','2','1','','','','3',''],
    pairs:['A','文'], missing:['5','8','9','3','?','7','2','4','1'],
    dual:['1','2','4','3','1','5','3','4','2']
  };
  function art(id){
    const hot = {mirror:[0,2,4,6,8],compare:[4],reverse:[4,6,7,8],sort:[1,3,8],route:[5,6],grid:[0],chimp:[0,2,4,6,8],flash:[0,2,4,5,7],track:[1,5,6],flank:[1],corsi:[2,3,7],missing:[4],dual:[1,3,4,7]};
    return '<div aria-hidden="true" class="ga-art ga-'+id+'">'+icons[id].map((v,i)=>
      '<i class="'+(hot[id]?.includes(i)?'hot':'')+'">'+v+'</i>').join('')+'</div>';
  }
  root.innerHTML = `
    <div class="ga-line ga-tools">
      <div class="ga-tabs"><button data-gt="prefs" aria-pressed="true">训练计划</button><button data-gt="play">游戏库</button><button data-gt="rest">放松一下</button><button data-gt="stats">训练记录</button></div>
      <button id="ga-summary" class="ga-link"></button>
    </div>
    <div id="xp-profile"></div>
    <div id="ga-rest" hidden></div>
    <div id="ga-play" hidden>
      <div class="ga-line ga-sub"><div><h2>选一款练习</h2><p class="ga-muted">点开即可自由练习。这里的选档只影响自由练习，按计划训练时会自动安排。</p></div><button class="ga-btn" id="ga-shuffle">随机来一局 ↝</button></div>
      <div id="ga-list"></div>
      <p class="ga-note">点击游戏查看玩法、练习目标和相关脑区。相关脑区指参与同类任务的脑区，训练经验记录练习投入，不能据此推断脑区增强或日常能力提高。 <a target="_blank" rel="noopener noreferrer" href="${link(27697851)}">研究综述 ↗</a></p>
    </div>
    <div id="ga-prefs">
      <div id="cp-main"></div>
      <article class="cp-frequency" data-frequency-panel></article>
      <article id="cp-settings">
        <div class="ga-line"><h2>自动弹窗顺序</h2><a href="#settings" class="ga-link">管理 Agent 开关 ↗</a></div>
        <p class="ga-muted" id="ga-state"></p>
        <div class="ga-modes">${Object.entries(modes).map(([k,v])=>'<button data-gm="'+k+'">'+v+'</button>').join('')}</div>
        <p class="ga-muted" id="ga-rule"></p>
        <div id="cp-after"></div>
        <div id="cp-free">
        <div class="ga-line ga-cut"><h2>自由练习范围</h2><button class="ga-link" id="ga-all">全选</button></div>
        <p class="ga-muted">只勾选一款就固定弹它。勾选多款时随机抽取，尽量避免连续重复。</p>
        <div id="ga-pool"></div>
        <div class="ga-line ga-cut"><h2>自由练习难度</h2><label class="toggle">自动调整<input type="checkbox" id="ga-auto"><i></i></label></div>
        <p class="ga-muted" id="ga-description"></p>
        <div id="ga-levels" class="ga-modes">${[1,2,3,4,5,6].map(n=>'<button data-gl="'+n+'">难度 '+n+'</button>').join('')}</div>
        <p id="ga-personal" class="ga-muted"></p>
        </div>
        <p class="ga-note">修改后自动保存在本机，从下一局生效。未完成的游戏不计 EXP，也不会改变难度。</p>
      </article>
    </div>
    <div id="ga-stats" hidden>
      <div class="ga-line ga-sub"><h2>训练成绩</h2><select class="ga-btn" id="ga-filter" aria-label="筛选游戏"></select></div>
      <article id="ga-trend">
        <div class="ga-line"><h2 id="score-name">分数走势</h2>
          <select class="ga-btn" id="score-level" aria-label="走势难度"></select>
        </div>
        <div id="score-content"></div>
        <div class="ga-line" id="score-pages">
          <button class="ga-link" id="score-older">← 更早的记录</button><span id="score-range"></span>
          <button class="ga-link" id="score-newer">较新的记录 →</button>
        </div>
        <p class="ga-muted">按题量、难度、正确率和用时计分。折线对比同款、同难度的表现，EXP 另行累积。</p>
      </article>
      <div id="ga-totals"></div>
      <div class="ga-reports">
        <article><h2>训练热力图</h2><p class="ga-muted" id="ga-days"></p>
          <div class="ga-week"><div class="ga-axis">一<br>二<br>三<br>四<br>五<br>六<br>日</div><div id="ga-heat"></div></div>
          <div class="ga-scale">每日局数 ${['0','1','10','20','30+'].map((n,i)=>'<i data-gc="'+i+'"></i>'+n).join('')}</div>
          <div id="ga-inspect" class="ga-muted" aria-live="polite"></div>
        </article>
        <article><h2>每局明细</h2><div id="ga-history"></div>
          <div class="ga-line" id="ga-pager"><button class="ga-link" id="ga-prev">上一页</button><span id="ga-count"></span><button class="ga-link" id="ga-next">下一页</button></div>
        </article>
      </div>
      <p class="ga-note">完成一局获得 8 EXP，再按难度、正确率和用时增加经验。约四分之三计入主要维度，其余计入辅助维度。首次升级需要 80 EXP，此后每级多需 20 EXP。每升 3 级解锁新称号，共 8 款。图中数字是累计经验。背词与放松单独记录。</p>
    </div>
    <dialog id="ga-dialog" aria-labelledby="ga-name">
      <div class="ga-line"><b id="ga-type"></b><button class="ga-link" id="ga-break">玩小游戏</button><button id="ga-x" aria-label="关闭游戏">×</button></div>
      <h2 id="ga-name"></h2>
      <div id="ga-intro">
        <p id="ga-how"></p>
        <div id="ga-tuning">
          <div class="ga-line"><b id="ga-difficulty-title">本款难度</b><span id="ga-source"></span></div>
          <div class="ga-tiers" role="group" aria-label="本款难度">
            ${[0,1,2,3,4,5,6].map(n=>'<button data-tier="'+n+'">'+(n||'默认')+'</button>').join('')}
          </div>
          <div id="ga-rules-box">
            <svg id="ga-sample" viewBox="0 38 400 272" aria-label="布局示意"></svg>
            <div class="ga-details">
              <b id="ga-info" aria-live="polite"></b>
              <div id="ga-schulte">
                <label>布局<select id="ga-layout"><option value="auto">随难度</option><option value="regular">规则方格</option><option value="irregular">不规则</option></select></label>
                <label>点过后<select id="ga-mark"><option value="auto">随难度</option><option value="tint">浅色标记</option><option value="plain">原样保留</option></select></label>
              </div>
            </div>
          </div>
          <small>只调整这款游戏的自由练习难度。计划内按组自动决定。</small>
        </div>
        <details class="ga-brain"><summary>练习目标和相关脑区</summary><div id="ga-goal"></div><b>相关脑区</b><div id="ga-region"></div>
        <a id="ga-paper" target="_blank" rel="noopener noreferrer">同类任务研究 ↗</a>
        <p class="ga-disclaimer">脑区参与任务不等于训练能强化该脑区。</p></details>
      </div>
      <div id="ga-board" hidden></div>
      <div id="ga-result" hidden></div>
      <div id="ga-clock" hidden></div>
      <button id="ga-begin" class="primary">开始游戏</button>
      <button id="cp-next" class="primary" hidden></button>
      <div class="ga-line" id="ga-actions"><button class="ga-link" id="ga-fix">固定弹这款</button><button class="ga-link" id="ga-adjust" hidden>调整难度</button><button class="ga-link" id="ga-record">查看成绩</button></div>
      <div id="ga-offer">在对话框旁打开 <span id="host-choices"></span></div>
      <div id="ga-msg" role="status"></div>
    </dialog>`;
  const dlg=$('ga-dialog');
  let revealCourses=false;
  function setRoute(){
    route=tab==='prefs'?'#games':'#games/'+tab;
    if(tab==='stats'&&game)route+='/'+game+(trendLevel?'/'+trendLevel:'');
    if(location.hash!==route)history.replaceState(null,'',route);
  }
  function displayTab(name){
    tab=name;
    setRoute();
    for(const el of all('[data-gt]')) el.setAttribute('aria-pressed',el.dataset.gt===name);
    for(const k of ['play','prefs','stats','rest']) $('ga-'+k).hidden=name!==k;
    if(model)reload();
  }
  for(const el of all('[data-gt]')) el.onclick=()=>displayTab(el.dataset.gt);
  $('ga-summary').onclick=()=>{displayTab('prefs');$('cp-settings').scrollIntoView({block:'center'})};
  const planner=makePlanner({save,openGame,displayTab,setMonth:n=>{month=n;reload()}});
  function init(){
    byId=Object.fromEntries([...data.games,...data.relax].map(g=>[g.id,g]));
    for(const g of data.games){
      const card=element('button','','ga-tile');
      card.innerHTML=art(g.id)+'<div><strong>'+g.name+'</strong><small>'+g.skill+'</small></div><span></span>';
      card.dataset.gid=g.id;
      card.onclick=()=>openGame(g.id);
      $('ga-list').append(card);
      const label=element('label');
      const input=element('input');
      input.type='checkbox';
      input.value=g.id;
      input.onchange=()=>{
        const pool=all('#ga-pool input:checked').map(x=>x.value);
        if(!pool.length){input.checked=true;toast('请至少保留一款游戏');return}
        save({pool});
      };
      label.append(input,g.name);
      $('ga-pool').append(label);
    }
    $('ga-filter').add(new Option('全部游戏',''));
    for(const g of data.games) $('ga-filter').add(new Option(g.name,g.id));
  }
  async function reload(){
    if(view()==='games'&&tab==='stats')setRoute();
    const ticket=++seq;
    try{
      const fresh=await post('game-stats',{game,page,offset:month,trendLevel,trendPage});
      if(ticket!==seq)return;
      data=fresh;
      if(!byId)init();
      draw();
    }catch(e){if(ticket===seq)toast('读取训练记录失败 · '+e.message)}
  }
  window.refreshGames=()=>{
    if(route===location.hash)return reload();
    const [,section,id,level]=location.hash.split('/');
    revealCourses=section==='combo';
    if(section==='stats'){
      game=Object.hasOwn(icons,id)?id:'';page=trendPage=0;
      trendLevel=/^[1-6]$/.test(level)?+level:0;
    }
    displayTab(['stats','play','rest'].includes(section)?section:'prefs');
  };
  async function save(change){
    if(saving)return;
    saving=true;
    const controls=all('#ga-prefs button,#ga-prefs input,#ga-fix');
    controls.forEach(x=>x.disabled=true);
    try{
      const {frequency,perTask,gapSeconds,...course}=data.config;
      await post('game-config',{...course,...change});
      await reload();
      if(dlg.open)$('ga-msg').textContent=change.extra?'已更新自选加练':'已固定这款游戏，弹窗模式为「'+modes[data.config.mode]+'」。';
      else toast('已保存，下局生效');
    }catch(e){draw();if(dlg.open)$('ga-msg').textContent=e.message;else toast(e.message)}
    finally{saving=false;controls.forEach(x=>x.disabled=false)}
  }
  for(const el of all('[data-gm]')) el.onclick=()=>save({mode:el.dataset.gm});
  for(const el of all('[data-gl]')) el.onclick=()=>save({level:+el.dataset.gl});
  $('ga-all').onclick=()=>save({pool:data.games.map(g=>g.id)});
  $('ga-auto').onchange=e=>save({adaptive:e.target.checked});
  function draw(){
    const c=data.config;
    const p=model?.study.settings||{};
    Object.assign(sources,model.bridge.agents);
    const hosts=Object.keys(labels).filter(k=>p[k]);
    const enabled=p.auto&&hosts.length&&model.bridge.popupOwner;
    const scope=c.pool.length===1?byId[c.pool[0]].name:c.pool.length+' 款随机';
    $('ga-summary').textContent=(enabled?'':'自动弹窗已暂停 · ')+modes[c.mode]+(c.mode==='games'?' · '+scope:'')+'　›';
    $('ga-state').textContent=enabled?'已开启 '+hosts.length+' 个客户端。发送任务后弹出，任务结束时收起。':'自动弹窗未启用，仍可在本页开始游戏。';
    $('ga-rule').textContent={plan:'先完成当天所有方案和自选加练，再按下方设置背词、考公刷题、领域导学或放松，各项达成每日目标后依次接力。各个窗口和网页共用今天的进度。',games:'只从自由练习范围抽取。自由练习不推进训练计划。',words:'只自动弹出词卡，按原复习规则安排。',civil:'在 Agent 思考间隙自动弹出考公行测题卡。',topic:'在 Agent 思考间隙自动弹出领域导学卡：新卡先读导学再做场景题，到期按记忆间隔换题复习。',relax:'从「放松一下」勾选的项目中抽取，不计 EXP。'}[c.mode];
    $('cp-free').hidden=c.mode!=='games';
    $('xp-profile').hidden=tab==='rest'||tab==='play';
    if(!$('xp-profile').hidden)renderGrowth($('xp-profile'),data.profile);
    planner.draw(data,byId,month,tab);
    if(revealCourses&&tab==='prefs'){
      revealCourses=false;
      $('cp-courses').scrollIntoView({block:'start'});
    }
    all('[data-gm]').forEach(el=>el.setAttribute('aria-pressed',el.dataset.gm===c.mode));
    all('#ga-pool input').forEach(el=>el.checked=c.pool.includes(el.value));
    $('ga-auto').checked=c.adaptive;
    $('ga-levels').hidden=c.adaptive;
    $('ga-description').textContent=c.adaptive?'自由练习会按每款游戏的表现自动升降档。计划内按组调难度。':'未单独固定的游戏，自由练习时使用下方档位。';
    const pinned=data.games.filter(g=>data.difficulty[g.id].choice.level);
    $('ga-personal').textContent=pinned.length?'已单独固定　'+pinned.map(g=>g.name+' '+data.levels[g.id]+' 档').join('、'):'在游戏库里可以给每款游戏单独选难度。';
    all('[data-gl]').forEach(el=>el.setAttribute('aria-pressed',+el.dataset.gl===c.level));
    all('[data-gid]').forEach(el=>{
      const d=data.difficulty[el.dataset.gid];
      el.querySelector('span').textContent=(d.choice.level?'固定 ': '难度 ')+d.level+' ›';
      el.title=d.rules.info+'，点击调整难度';
      el.classList.toggle('ga-picked',c.mode==='games'&&c.pool.includes(el.dataset.gid));
    });
    if(tab==='stats') report();
    if(dlg.open){
      offers();
      if(!$('ga-intro').hidden&&!byId[active].relax)drawDifficulty();
      if(followKey===generation&&data.config.mode==='plan')planner.follow(data,byId,dlg);
    }
  }
  function drawTrend(t){
    const rows=t.rounds,host=$('score-content'),level=$('score-level');
    trendPage=t.page;
    $('score-name').textContent='分数走势'+(t.total?'　·　'+byId[t.game].name:'');
    level.hidden=!t.total;
    level.replaceChildren(...t.levels.map(n=>new Option('难度 '+n,n)));
    level.value=String(t.level);
    $('score-pages').hidden=t.total<=20;
    $('score-older').disabled=(t.page+1)*20>=t.total;
    $('score-newer').disabled=!t.page;
    if(!rows.length){
      host.replaceChildren(element('p','完成第一局训练后，就能在这里看到分数和变化。','ga-empty'));
      return;
    }
    $('score-range').textContent='第 '+rows[0].number+'–'+rows.at(-1).number+' 局，共 '+t.total+' 局';
    const values=rows.map(r=>r.score);
    const lo=Math.min(...values),hi=Math.max(...values),pad=Math.max(6,Math.ceil((hi-lo)*.18));
    const bottom=Math.max(0,lo-pad),top=hi+pad;
    const xy=rows.map((r,i)=>[rows.length===1?50:i*100/(rows.length-1),(top-r.score)*100/(top-bottom)]);
    const points=xy.map(v=>v.join(',')).join(' ');
    host.innerHTML='<div class="score-overview"><div><span>'+(t.page?'本页末局':'最近一局')+'</span><b>'+rows.at(-1).score+' 分</b></div>'+
      '<div><span>同档最高</span><b>'+t.best+' 分</b></div><div><span>同档平均</span><b>'+t.average+' 分</b></div>'+
      '<div><span>同档局数</span><b>'+t.total+'</b></div></div>'+
      '<div class="score-chart"><svg aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none">'+
      '<defs><linearGradient id="score-gradient" x2="0" y2="1"><stop stop-color="#6370ee" stop-opacity=".25"/><stop offset="1" stop-color="#6370ee" stop-opacity=".01"/></linearGradient></defs>'+
      (rows.length>1?'<polygon points="0,100 '+points+' 100,100" fill="url(#score-gradient)"/><polyline fill="none" stroke="#5362df" stroke-width="2.5" vector-effect="non-scaling-stroke" points="'+points+'"/>':'')+
      '</svg></div><div class="score-dates"></div><div class="score-detail" aria-live="polite"></div>';
    const chart=host.querySelector('.score-chart'),details=host.querySelector('.score-detail');
    [top,Math.round((top+bottom)/2),bottom].forEach((n,i)=>{
      const label=element('small',String(n));label.style.top=i*50+'%';chart.append(label);
    });
    const dates=host.querySelector('.score-dates');
    if(rows.length>1)dates.append(element('span','第 '+rows[0].number+' 局'),element('span','第 '+rows.at(-1).number+' 局'));
    else dates.append(element('span','下一局同档训练后会连成折线'));
    rows.forEach((r,i)=>{
      const label='第 '+r.number+' 局 · '+new Date(r.played*1000).getFullYear()+' 年 '+dateText(r.played)+' · '+sources[r.source];
      const point=element('button','','score-point');
      point.style.cssText='left:'+xy[i][0]+'%;top:'+xy[i][1]+'%';
      point.setAttribute('aria-label',label+'，'+r.score+' 分，'+changeLabel(r.scoreDiff));
      const show=()=>{
        for(const b of chart.querySelectorAll('button'))b.setAttribute('aria-pressed',String(b===point));
        details.replaceChildren(element('b',r.score+' 分'),element('span',changeLabel(r.scoreDiff)),
          element('span',label),element('span',(r.ms/1000).toFixed(1)+' 秒 · 正确 '+r.hits+' · 失误 '+r.misses));
        if(r.detail)details.append(element('span',r.detail));
      };
      point.onclick=point.onfocus=point.onmouseenter=show;
      chart.append(point);
      if(i===rows.length-1)show();
    });
  }
  function report(){
    const {total,bestExp,earned,spent,days,history}=data;
    $('ga-filter').value=game;
    drawTrend(data.trend);
    $('ga-totals').replaceChildren(...[['完成局数',total],['获得 EXP',earned],['单局最高 EXP',bestExp??'—'],['训练时长',spent>=60000?(spent/60000).toFixed(1)+' 分钟':(spent/1000).toFixed(1)+' 秒']].map(([label,v])=>{
      const box=element('article');box.append(element('small',label),element('strong',v));return box;
    }));
    $('ga-days').textContent='近 12 周　·　练习了 '+days.filter(d=>d.count).length+' 天';
    $('ga-heat').replaceChildren(...days.map(d=>{
      const el=element('button');
      el.dataset.gc=[1,10,20,30].filter(n=>d.count>=n).length;
      el.title=d.day+'　'+d.count+' 局';
      el.setAttribute('aria-label',el.title);
      el.onclick=el.onfocus=el.onmouseenter=()=>$('ga-inspect').textContent=el.title;
      return el;
    }));
    $('ga-inspect').textContent='今天完成 '+days.at(-1).count+' 局';
    $('ga-history').replaceChildren(...history.map(r=>{
      const row=element('div','','ga-entry');
      const left=element('div'),right=element('div');
      left.append(element('b',byId[r.game].name+' · 难度 '+r.level),element('small',dateText(r.played)+'　'+sources[r.source]));
      if(r.detail&&['grid','dual'].includes(r.game))left.append(element('small',r.detail));
      const score=element('button',r.score+' 分','ga-link');
      score.title='查看'+byId[r.game].name+' · 难度 '+r.level+' 的走势';
      score.onclick=()=>{
        game=r.game;trendLevel=r.level;page=trendPage=0;reload();
        $('ga-trend').scrollIntoView({block:'center'});
      };
      right.append(score,element('span',changeLabel(r.scoreDiff),'score-delta'),element('small','+'+r.exp+' EXP · '+(r.ms/1000).toFixed(1)+' 秒 · 对 '+r.hits+' / 错 '+r.misses));
      row.append(left,right);return row;
    }));
    if(!total)$('ga-history').append(element('p','完成一局后，这里会显示成绩、用时和正确次数。','ga-empty'));
    $('ga-count').textContent=(page+1)+' / '+Math.ceil(total/10);
    $('ga-pager').hidden=total<=10;
    $('ga-prev').disabled=!page;
    $('ga-next').disabled=(page+1)*10>=total;
  }
  $('ga-filter').onchange=e=>{game=e.target.value;page=trendPage=trendLevel=0;reload()};
  $('score-level').onchange=e=>{trendLevel=+e.target.value;trendPage=0;reload()};
  $('score-older').onclick=()=>{trendPage++;reload()};
  $('score-newer').onclick=()=>{trendPage=Math.max(0,trendPage-1);reload()};
  $('ga-prev').onclick=()=>{page--;reload()};
  $('ga-next').onclick=()=>{page++;reload()};
  $('ga-shuffle').onclick=()=>{
    if(!data)return;
    const pool=data.config.pool;
    openGame(pool[Math.floor(Math.random()*pool.length)]);
  };
  $('ga-record').onclick=()=>{game=active;page=trendPage=0;trendLevel=openedLevel;dlg.close();displayTab('stats')};
  $('ga-break').onclick=()=>{dlg.close();displayTab('rest')};
  $('ga-fix').onclick=()=>{
    const c=data.config;
    if(byId[active].relax)save({rest:[active],mode:'relax'});
    else if(c.mode==='plan')save({extra:c.extra.includes(active)?c.extra.filter(k=>k!==active):[...c.extra,active]});
    else save({pool:[active],mode:'games'});
  };
  function offers(){
    const available=Object.keys(labels).filter(k=>model.sources[k]?.state!=='offline'||model.bridge.request===k);
    const host=$('host-choices');
    if(host.dataset.list!==available.join(',')){
      host.dataset.list=available.join(',');
      host.replaceChildren(...available.map(k=>{const b=element('button',labels[k]);b.dataset.go=k;return b}));
      if(!available.length)host.textContent='请先打开客户端';
    }
    for(const el of all('[data-go]')){
      const key=el.dataset.go;
      const pending=model.bridge.request===key;
      el.textContent=(pending?'取消 ':'')+labels[key];
      el.disabled=!model.bridge.popupOwner||model.sources[key].state==='offline';
      el.title=el.disabled?'请先打开对应 Agent 并确认桌面桥接已启动':'两分钟内切回 '+labels[key];
      el.onclick=async()=>{
        try{
          await post('offer',{source:pending?null:key,game:active,free:!planned});
          $('ga-msg').textContent=pending?'已取消':'请在 2 分钟内切回 '+labels[key]+' 对话窗口。';
          await refresh();
        }catch(e){$('ga-msg').textContent=e.message}
      };
    }
  }
  let planned=null;
  let round=null, frameId, stamp, generation=0, followKey=-1;
  let forceRepaint = null;
  let blurred = false;
  let idleDestroyTimer = 0;
  const board=$('ga-board');
  function cancelIdleDestroy(){
    if(idleDestroyTimer){clearTimeout(idleDestroyTimer);idleDestroyTimer=0}
  }
  function scheduleIdleDestroy(){
    cancelIdleDestroy();
    if(!dlg.open||!(document.hidden||blurred))return;
    const intro=!$('ga-intro').hidden, playing=!$('ga-board').hidden;
    if(!intro&&!playing)return;
    idleDestroyTimer=setTimeout(()=>{
      idleDestroyTimer=0;
      if(dlg.open&&(document.hidden||blurred))dlg.close();
    },intro?120000:300000);
  }
  function refreshVisiblePaint(){
    const preview=$('cp-preview');
    if(dlg.open&&preview&&!preview.hidden&&active&&byId&&byId[active]?.relax)planner.preview(preview,active);
    if(view()==='games')planner.repaintRest();
  }
  function destroyRound(){
    generation++;
    cancelAnimationFrame(frameId);
    frameId = 0;
    round = null;
    forceRepaint = null;
    stamp = null;
    planned = null;
    followKey = -1;
    clearTimeout(idleDestroyTimer);
    idleDestroyTimer = 0;
    if(board.firstChild&&board.firstChild.tagName==='CANVAS'){
      board.firstChild.onpointerdown=null;
      board.firstChild.onpointermove=null;
      board.firstChild.restState=null;
    }
    board.replaceChildren();
  }
  function mode(name){
    $('cp-next').hidden=true;
    $('ga-adjust').hidden=name!=='result'||!!byId[active].relax||!!planned;
    $('ga-begin').classList.remove('cp-replay');
    for(const k of ['intro','result','board']) $('ga-'+k).hidden=k!==name;
    $('ga-clock').hidden=name==='intro';
    for(const k of ['begin','actions','offer']) $('ga-'+k).hidden=name==='board';
  }
  function drawDifficulty(){
    const d=planned||data.difficulty[active],c=d.choice,sample=$('ga-sample'),grid=!!d.rules.layout;
    $('ga-difficulty-title').textContent=planned?'计划已安排':'自由练习难度';
    $('ga-tuning').querySelector('.ga-tiers').hidden=!!planned;
    $('ga-tuning').querySelector('small').hidden=!!planned;
    $('ga-type').textContent=byId[active].skill+'　/　难度 '+d.level;
    $('ga-source').textContent=planned?'第 '+planned.task.section+' 组 · '+planned.task.stage+' · '+d.level+' 档'+(planned.task.hold?' · 巩固':''):c.level?'已单独固定':d.adaptive?'自动调整 · '+d.level+' 档':'默认固定 · '+d.level+' 档';
    $('ga-info').textContent=d.rules.info;
    if(!planned)all('[data-tier]').forEach(b=>{
      const n=+b.dataset.tier;
      b.setAttribute('aria-pressed',n===c.level);
      b.title=n?d.tiers[n-1]:'跟随自由练习设置';
      b.setAttribute('aria-label',n?'难度 '+n+'，'+b.title:'默认难度');
    });
    $('ga-schulte').hidden=!grid||!!planned;
    $('ga-rules-box').classList.toggle('with-grid',grid);
    if(!grid)return;
    $('ga-layout').value=c.layout;
    $('ga-mark').value=c.mark;
    const key=active+'-'+d.rules.info;
    if(sample.dataset.key===key)return;
    sample.dataset.key=key;
    const demo=createRound({game:active,level:d.level,rules:d.rules});
    const one=demo.frame().items.find(i=>i.text==='1'&&i.fg!=='#c73550');
    if(one)demo.tap(one.id);
    sample.innerHTML=demo.frame().items.filter(i=>i.id>=0).map(i=>
      `<rect x="${i.x}" y="${i.y}" width="${i.w}" height="${i.h}" rx="${i.r}" fill="${i.bg}"/><text x="${i.x+i.w/2}" y="${i.y+i.h/2}" fill="${i.fg}" font-size="${i.size}" dy=".35em" text-anchor="middle">${i.text}</text>`).join('');
  }
  async function setDifficulty(change){
    const game=active;
    const controls=all('#ga-tuning button,#ga-tuning select,#ga-begin,#ga-fix,#host-choices button');
    controls.forEach(b=>b.disabled=true);
    $('ga-msg').textContent='';
    try{
      const d=await post('game-difficulty',{game,...change});
      data.difficulty[game]=d;
      data.levels[game]=d.level;
      if(active===game&&dlg.open)drawDifficulty();
      await reload();
    }catch(e){
      if(active===game&&dlg.open){drawDifficulty();$('ga-msg').textContent=e.message}
    }finally{
      controls.forEach(b=>b.disabled=false);
      if(dlg.open)offers();
    }
  }
  all('[data-tier]').forEach(b=>b.onclick=()=>setDifficulty({level:+b.dataset.tier}));
  $('ga-layout').onchange=e=>setDifficulty({layout:e.target.value});
  $('ga-mark').onchange=e=>setDifficulty({mark:e.target.value});
  $('ga-adjust').onclick=()=>openGame(active);
  function openGame(id,scheduled=null){
    destroyRound();
    blurred = false;
    planned=scheduled;
    active=id;
    followKey=-1;
    openedLevel=0;
    const g=byId[id];
    $('ga-break').hidden=!!g.relax;
    mode('intro');
    const c=data.config;
    $('ga-type').textContent=g.relax?'放松一下　/　不计 EXP':g.skill+'　/　难度 '+data.levels[id];
    $('ga-fix').hidden=!!planned;
    $('ga-fix').textContent=g.relax?'只弹这款放松游戏':c.mode==='plan'?(c.extra.includes(id)?'移出每日加练':'加入每日加练'):'固定弹这款';
    $('ga-tuning').hidden=!!g.relax;
    if(!g.relax)drawDifficulty();
    $('ga-intro').querySelector('.ga-brain').open=false;
    $('ga-record').hidden=!!g.relax;
    $('ga-intro').querySelector('.ga-brain').hidden=!!g.relax;
    $('ga-intro').querySelector('.ga-disclaimer').hidden=!!g.relax;
    $('cp-preview').hidden=!g.relax;
    if(g.relax)planner.preview($('cp-preview'),g.id);
    $('ga-name').textContent=g.name;
    $('ga-how').textContent=g.rule+(id==='pairs'?' 先从优先词书和当前学习范围选词，词对不足时补充开发英语。':'');
    $('ga-goal').textContent=g.axes?g.practice+'。经验增长　'+g.axes.join(' + '):g.rule;
    $('ga-region').textContent=g.region||'放松小游戏不计入脑区训练成绩';
    if(g.pmid)$('ga-paper').href=link(g.pmid);
    $('ga-msg').textContent='';
    $('ga-begin').disabled=false;
    $('ga-begin').textContent=g.relax?'放松一下':'开始游戏';
    offers();
    if(!dlg.open)dlg.showModal();
  }
  dlg.onclose=()=>destroyRound();
  $('ga-x').onclick=()=>dlg.close();
  window.closeGameDialog = () => { if (dlg.open) dlg.close(); };
  window.addEventListener('hashchange',()=>{if(view()!=='games'&&dlg.open)dlg.close()});
  window.addEventListener('blur',()=>{
    blurred = true;
    stamp = null;
    forceRepaint?.();
    scheduleIdleDestroy();
  });
  window.addEventListener('focus',()=>{
    blurred = false;
    cancelIdleDestroy();
    forceRepaint?.();
    refreshVisiblePaint();
  });
  window.addEventListener('pageshow',()=>{
    cancelIdleDestroy();
    forceRepaint?.();
    refreshVisiblePaint();
  });
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden){
      stamp=null;
      forceRepaint?.();
      scheduleIdleDestroy();
    }else{
      cancelIdleDestroy();
      forceRepaint?.();
      refreshVisiblePaint();
    }
  });
  document.addEventListener('pointerdown',()=>{
    const was=blurred;
    blurred = false;
    cancelIdleDestroy();
    if(was)forceRepaint?.();
  });
  $('ga-begin').onclick=async()=>{
    blurred=false;
    cancelIdleDestroy();
    const key=++generation;
    $('ga-begin').disabled=true;
    $('ga-msg').textContent='';
    try{
      const spec=await post('game-start',{game:active,free:!planned,expected:planned?[planned.task.day,planned.task.slot]:null});
      if(key!==generation||!dlg.open)return;
      if(spec.relax&&matchMedia('(prefers-reduced-motion: reduce)').matches)spec.reduce=true;
      openedLevel=spec.level;
      round=createRound(spec);
      const task=spec.task;
      const progress=task?'第 '+task.section+' 组 · '+task.position+' / '+task.total+' 局':'';
      $('ga-type').textContent=spec.relax?'放松一下　/　不计 EXP':(task?task.stage+'　'+progress:byId[active].skill)+'　·　难度 '+spec.level;
      mode('board');
      stamp=performance.now();
      board.replaceChildren();
      let dirty=true, pausedDrawn=false;
      const syncClock=st=>{
        const part=st.parts?'第 '+st.part+'/'+st.parts+' 题　·　':'';
        $('ga-clock').textContent=spec.relax?'已完成　'+st.hits+' / '+st.total:part+(st.ms/1000).toFixed(1)+' 秒　·　正确 '+st.hits+'　·　失误 '+st.misses;
      };
      const paintState=st=>{
        if(spec.relax)planner.paint(board,st,advance,spec.game);
        else paint(st.items,advance);
      };
      const advance=(id=-1,x,y)=>{
        if(!round||key!==generation)return;
        cancelAnimationFrame(frameId);
        const now=performance.now();
        if(id>=0)blurred = false;
        const paused = (document.hidden || blurred) && id < 0;
        if(paused){
          stamp=null;
          const st=round.frame(true);
          syncClock(st);
          if(st.done){
            pausedDrawn=false;
            round=null;
            finish(spec,st,key);
            return;
          }
          if(!pausedDrawn||dirty){
            paintState(st);
            pausedDrawn=true;
            dirty=false;
          }
          frameId=0;
          scheduleIdleDestroy();
          return;
        }
        pausedDrawn=false;
        if(stamp!==null){
          const dt = Math.min(Math.max(0, now - stamp), 100);
          round.tick(dt);
        }
        stamp=now;
        if(id>=0){round.tap(id,x,y);dirty=true}
        const st=round.frame();
        syncClock(st);
        if(st.done){
          round=null;
          finish(spec,st,key);
          return;
        }
        if(dirty||st.animated){
          paintState(st);
        }
        dirty=st.animated;
        frameId=requestAnimationFrame(()=>advance());
      };
      forceRepaint=()=>{
        if(round&&key===generation){
          dirty=true;
          stamp=null;
          advance();
        }
      };
      advance();
    }catch(e){if(key===generation){$('ga-msg').textContent=e.message;$('ga-begin').disabled=false}}
  };
  function paint(items,advance){
    while(board.childElementCount>items.length)board.lastChild.remove();
    items.forEach((a,i)=>{
      const kind=a.id<0?'DIV':'BUTTON';
      let el=board.children[i];
      if(el?.tagName!==kind){
        const node=element(kind);
        if(el)el.replaceWith(node);else board.append(node);
        el=node;
      }
      if(a.id>=0)el.onclick=()=>advance(a.id);
      if(el.textContent!==a.text)el.textContent=a.text;
      el.style.cssText='left:'+a.x/4+'%;top:'+a.y/3.1+'%;width:'+a.w/4+'%;height:'+a.h/3.1+
        '%;background:'+(a.bg||'transparent')+';color:'+a.fg+';font-size:'+a.size/4+'cqw;border-radius:'+a.r/4+'cqw';
    });
  }
  async function finish(spec,st,key){
    mode('result');
    $('ga-result').textContent='正在保存…';
    try{
      if(st.summary)throw Error('已超时');
      const r=await post('game-finish',{token:spec.token,hits:st.hits,misses:st.misses,ms:st.ms});
      if(key!==generation)return;
      if(spec.relax)$('ga-result').replaceChildren(element('strong','完成啦'),element('div','休息一下眼睛吧'));
      else {
        renderGrowth($('ga-result'),r.profile,r);
        $('ga-type').textContent='难度 '+spec.level+'　·　'+(spec.task||r.nextLevel===spec.level?'本局完成':'本款下次 '+r.nextLevel+' 档');
      }
      if(spec.task)followKey=key;
      await reload();
    }catch(e){if(key===generation)$('ga-result').textContent='本局未保存 · '+e.message}
    if(key===generation){
      $('ga-begin').disabled=false;
      planned=null;
      $('ga-begin').textContent=spec.task?'再练这款（自由练习）':'再来一局';
    }
  }
  $('ga-intro').insertAdjacentHTML('afterbegin','<canvas id="cp-preview" width="800" height="620" hidden></canvas>');
  initFrequencyPanels();
  if(model&&view()==='games')window.refreshGames();
})();
