'use strict';
function changeLabel(diff){
  if(diff==null)return '同档首局';
  if(!diff)return '与上次持平';
  return '较上次 '+(diff>0?'+':'')+diff+' 分';
}
function renderGrowth(host,p,award){
  const before=award?.before||p, delta=award?.delta||[];
  const key=JSON.stringify([p,award]);
  if(host.firstElementChild&&host.dataset.growth===key)return;
  host.dataset.growth=key;
  const fmt=n=>n.toLocaleString('zh-CN');
  const coord=(i,d)=>[165+Math.sin(i*Math.PI/3)*d,112-Math.cos(i*Math.PI/3)*d];
  const point=(i,v)=>coord(i,67*Math.sqrt(v/(v+100)));
  const axis=(d)=>p.labels.map((_,i)=>coord(i,d)).join(' ');
  const shape=values=>values.map((v,i)=>point(i,v)).join(' ');
  const info=p.labels.map((name,i)=>name+' '+p.axes[i]+' EXP').join('，');
  const badge='<svg class="xp-badge" viewBox="0 0 142 142" aria-hidden="true">'+
    '<g fill="none" stroke="#a4b7ff"><circle cx="71" cy="71" r="62" stroke-dasharray="2 6"/><circle cx="71" cy="71" r="53" opacity=".45"/>'+
    '<path d="M71 12 122 41V100L71 130 20 100V41Z" fill="#4859ad" stroke-width="2"/>'+
    '<path d="M71 22 114 46V95L71 120 28 95V46Z" fill="#212d61"/>'+
    '<path d="m8 86 21 11 8 17-18-10ZM134 86 113 97l-8 17 18-10Z" fill="#66eddb" stroke="none"/>'+
    '<path d="m71 8 5 11 11 4-11 4-5 12-5-12-11-4 11-4Z" fill="#ffe099" stroke="none"/></g>'+
    '<text x="71" y="58" text-anchor="middle" fill="#b8c9ff" font-size="12" letter-spacing="2">LV</text>'+
    '<text x="71" y="97" text-anchor="middle" fill="white" font-size="39" font-weight="700">'+p.level+'</text></svg>';
  const radar='<svg class="xp-radar" viewBox="0 0 330 224" role="img" aria-label="训练经验雷达图，'+info+'">'+
    '<g fill="#acbcff" fill-opacity=".035" stroke="#a5bfff" stroke-opacity=".32">'+
    [67,50,33,16].map(d=>'<polygon points="'+axis(d)+'"/>').join('')+
    p.labels.map((_,i)=>'<path d="M165 112 L'+coord(i,67)+'"/>').join('')+'</g>'+
    (award?'<polygon fill="none" stroke="#b2bdff" stroke-dasharray="3 3" points="'+shape(before.axes)+'"/>':'')+
    '<polygon class="xp-shape" fill="#60f4de" fill-opacity=".32" stroke="#81fae4" stroke-width="2.3"/>'+
    p.labels.map((v,i)=>{
      const [x,y]=coord(i,i%3===0?94:109);
      return '<circle class="xp-dot" r="'+(delta[i]?4.4:3)+'" fill="'+(delta[i]?'#ffe698':'#89f9e6')+'"/>'+
        '<text text-anchor="middle" x="'+x+'" y="'+(y-2)+'" font-size="13" fill="'+(delta[i]?'#ffe698':'#d1dbff')+'">'+v+'</text>'+
        '<text text-anchor="middle" x="'+x+'" y="'+(y+14)+'" font-size="14" fill="white" font-weight="650" class="xp-number"></text>';
    }).join('')+'</svg>';
  const plus=delta.map((d,i)=>d?p.labels[i]+' +'+d:'').filter(Boolean).join('　');
  const headline=award?(award.levelUp?'✦ 升级　':'')+'Lv. '+p.level+'　'+p.title:'训练经验';
  host.innerHTML='<div class="xp-shell '+(award?'xp-receipt':'')+(award?.levelUp?' xp-levelup':'')+'">'+
    (award?'<div class="score-banner"><b>'+award.score+' 分</b><span>'+changeLabel(award.scoreDiff)+'</span></div>':badge)+'<div class="xp-main"><div class="xp-kicker">'+headline+'</div>'+
    '<div class="xp-title">'+(award?'<b class="xp-gain"></b> EXP':p.title+' <span>累计 '+fmt(p.total)+' EXP</span>')+'</div>'+
    (award?'<div class="xp-plus">'+plus+'</div>':'')+
    '<div class="xp-meter"><i></i></div><div class="xp-caption"><span class="xp-fraction"></span><span>距 Lv. '+(p.level+1)+' 还差 '+(p.need-p.progress)+'</span></div>'+
    (award?'':'<div class="xp-help">每局的经验分到两项练习中。图上数字是累计 EXP。</div>')+
    '</div>'+radar+'</div>';
  const bar=host.querySelector('.xp-meter i'), poly=host.querySelector('.xp-shape');
  const dots=host.querySelectorAll('.xp-dot'),numbers=host.querySelectorAll('.xp-number');
  const gain=host.querySelector('.xp-gain'),fraction=host.querySelector('.xp-fraction');
  const motion=award&&model.study.settings.motion&&!matchMedia('(prefers-reduced-motion: reduce)').matches;
  if(!motion)host.firstElementChild.classList.add('still');
  const start=performance.now();
  function tick(now){
    if(!poly.isConnected)return;
    const t=motion?1-Math.pow(1-Math.min(1,(now-start)/1050),3):1;
    const values=p.axes.map((v,i)=>before.axes[i]+t*(v-before.axes[i]));
    poly.setAttribute('points',shape(values));
    values.forEach((v,i)=>{
      const [x,y]=point(i,v);
      dots[i].setAttribute('cx',x);dots[i].setAttribute('cy',y);
      numbers[i].textContent=fmt(Math.round(v));
    });
    const earned=Math.round((p.total-before.total)*t);
    if(gain)gain.textContent='+'+earned;
    let n=before.progress+earned, goal=before.need;
    if(n>=goal){n-=goal;goal=p.need}
    bar.style.width=(n/goal*100)+'%';
    fraction.textContent=n+' / '+goal+' EXP';
    if(t<1)requestAnimationFrame(tick);
  }
  tick(start);
}
