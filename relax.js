/* Sprite commands are identical on canvas and in the non-activating Qt popover.
   Angles in radians; animation follows active time, not the number of frames. */
function createRest(spec){
  const g=spec.game, still=!!spec.reduce;
  const totals={cookie:13,wrap:35,leaves:18,bloom:8,pond:12};
  const total=totals[g], tau=2*Math.PI, sin=Math.sin, cos=Math.cos;
  const cl=x=>Math.max(0,Math.min(1,x)), ease=t=>1-Math.pow(1-t,3);
  let elapsed=0,hits=0,finish=0,layers=[],items=[],events=[];
  const spots=[];
  if(g==='cookie'){
    [[98,78],[158,66],[205,95],[59,126],[124,120],[173,137],[227,158],
     [91,168],[55,200],[140,186],[191,208],[111,231],[161,244]].forEach((a,i)=>
       spots.push({x:a[0],y:a[1],r:18+i%4,angle:i*2.67}));
  }else if(g==='wrap'){
    for(let i=0;i<35;i++)spots.push({x:37+53*(i%7)+(Math.floor(i/7)%2)*8,y:47+54*Math.floor(i/7),r:26});
  }else if(g==='leaves'){
    for(let i=0;i<18;i++)spots.push({x:42+(i%6)*63+sin(14*i)*13,y:54+Math.floor(i/6)*99+cos(i*7)*23,
      angle:i*3.7,r:32+9*sin(i*12)});
  }
  function draw(name,x,y,w,h,angle,opacity){
    if(w<=0||h<=0||opacity<=0)return;
    layers.push([name,x,y,w,h,angle||0,opacity===undefined?1:cl(opacity)]);
  }
  function hit(i,x,y,r){
    items.push({id:i,x:x-r,y:y-r,w:r*2,h:r*2,r});
  }
  function tick(ms){elapsed+=Math.max(0,ms)}
  function tap(id,x,y){
    if(finish||id<0)return;
    let p=spots[id];
    if(spots.length){
      if(!p||p.used)return;
      p.used=true;p.at=elapsed;p.order=hits;
      x=p.x;y=p.y;
    }else{
      if(id!==0||events.length&&elapsed-events[events.length-1].at<85)return;
      x=x===undefined?200:x;y=y===undefined?140:y;
      if(g==='bloom'){y=Math.max(40,Math.min(210,y));x=Math.max(36,Math.min(364,x))}
      events.push({x,y,at:elapsed,num:hits});
    }
    hits++;
    if(hits===total)finish=elapsed+(still?390:({bloom:1630,cookie:1080,pond:1500,leaves:930,wrap:490})[g]);
  }
  function cookie(){
    draw('shade',144,167,310,294,0,.98);
    draw('biscuit',136,154,274,274);
    draw('shade',340,202,153,144);
    draw('bowl',335,189,122,122);
    const flying=[];
    spots.forEach((p,i)=>{
      const x=p.x,y=p.y,w=p.r*2,age=elapsed-p.at;
      draw('dent',x,y,w*1.26,w*1.26,p.angle);
      if(!p.used){
        hit(i,x,y,p.r+2);
        draw('shade',x+1,y+3,w*1.3,w*1.2);
        draw('choc'+i%5,x,y,w,w,p.angle);
      }else{
        const r=Math.sqrt(p.order)*9, a=p.order*2.41;
        const dx=335+cos(a)*r,dy=189+sin(a)*r;
        const t=still?1:cl((age-95)/590),fall=cl((age-685)/300);
        const k=age<95&&!still?1-.21*sin(age/95*Math.PI):1+.24*sin(t*Math.PI)-t*.22;
        const xx=x+(dx-x)*t, yy=y+(dy-y)*t-4*t*(1-t)*Math.min(86,Math.min(y,dy)*.72)-
          (still?0:Math.abs(sin(fall*tau))*13*(1-fall));
        const chip=()=>{
          draw('shade',xx+1,y+(dy-y)*t+4,w*1.25,w*.95,0,.89-.54*sin(t*Math.PI));
          draw('choc'+i%5,xx,yy,w*k,w*k,p.angle+5.2*t);
        };
        if(t<1)flying.push(chip);else chip();
        if(!still&&age<500)for(let j=0;j<8;j++){
          const b=age/500,ang=j*2.4+i,dist=(16+j*5)*b;
          draw(j%2?'spark0':'choc2',x+cos(ang)*dist,y+sin(ang)*dist+29*b*b,7-b*4,6-b*4,ang+b*8,1-b);
        }
      }
    });
    flying.forEach(f=>f());
  }
  function wrap(){
    spots.forEach((p,i)=>{
      const t=p.used&&!still?(elapsed-p.at)/400:1;
      let press=0;
      if(!still&&!p.used)for(const n of spots){
        if(!n.used||elapsed-n.at>450)continue;
        const dist=Math.hypot(n.x-p.x,n.y-p.y);
        if(dist<89)press=Math.max(press,.065*sin(cl((elapsed-n.at-40)/260)*Math.PI));
      }
      const k=(1-press)*(t<.23?1-.26*sin(t/.46*Math.PI):t<1?.96+.16*sin((t-.23)*12)*Math.exp(-3*(t-.23)):1);
      const x=p.x,y=p.y;
      if(!p.used)hit(i,x,y,26);
      if(!p.used||t<.23)draw('shade',x+2,y+4,60*k,61*k,0,.72);
      draw(p.used&&t>=.23?'popped':'bubble',x,y,55*k,55*k,p.used&&t>=.23?i:0);
      if(t<1&&t>=.23){
        draw('wave',x,y,35+49*t,35+49*t,0,1-t);
        for(let j=0;j<6;j++){
          const a=j*tau/6+i;
          draw('spark3',x+cos(a)*(15+t*23),y+sin(a)*(15+t*23),11,11,0,1-t);
        }
      }
    });
  }
  function sweep(){
    spots.forEach((p,i)=>{
      const t=p.used?(still?1:cl((elapsed-p.at)/865)):0;
      if(t===1)return;
      const w=p.r*2.26,x=p.x+(i%3===0?-1:1)*(t*t*410)-11*sin(t*9),y=p.y-66*sin(t*3.14)+t*t*95;
      if(!p.used)hit(i,x,y,p.r+3);
      draw('shade',x+4,y+9+sin(t*3.14)*35,w,w*.82,p.angle,.52-.35*t);
      draw('leaf'+i%5,x,y,w*(1+.3*sin(t*3.14)),w*(.18+.82*Math.abs(cos(t*9))),p.angle+t*6,1-t*t);
    });
  }
  function pond(){
    const time=still?0:elapsed/1000;
    let last=events[events.length-1];
    for(let i=0;i<4;i++){
      const t=time*.55+i*1.61;
      let x=196+cos(t)*119,y=151+sin(t*1.4)*83,a=Math.atan2(-cos(t*1.4)*116,sin(t)*119);
      if(last&&!still){
        const f=cl((elapsed-last.at)/1800), k=.86*sin(Math.PI*f);
        a+=Math.atan2(sin(Math.atan2(y-last.y,x-last.x)-a),cos(Math.atan2(y-last.y,x-last.x)-a))*k;
        x+=(last.x-x)*k;y+=(last.y-y)*k;
      }
      const w=94+12*sin(i);
      draw('shade',x+5,y+9,w,w*.48,a,.54);
      draw('koi'+i%3,x,y,w,w,a+.13*sin(t*10),.91);
    }
    [[11,9,126],[75,14,63],[379,291,125],[312,285,77],[410,107,76],[-6,200,76]].forEach((p,i)=>{
      draw('shade',p[0]+3,p[1]+6,p[2]*1.15,p[2]*1.15,0,.67);
      draw('leaf5',p[0],p[1],p[2],p[2],i*.71+.08*sin(time+i));
    });
    for(const e of events){
      const t=(elapsed-e.at)/1390;
      if(t>1)continue;
      for(let j=0;j<3;j++){
        const k=cl(t-j*.105),r=still?43:4+ease(k)*158;
        if(k)draw('wave',e.x,e.y,r,r*.78,0,(1-k)*.81);
      }
      draw('spark3',e.x,e.y,30,24,0,1-3*t);
    }
  }
  function bloom(){
    for(const e of events){
      const t=elapsed-e.at;
      if(t>1620)continue;
      const k=still?1:ease(cl(t/410));
      const x=200+(e.x-200)*k,y=314+(e.y-314)*k;
      if(k<1){
        draw('spark0',x,y,33,33);
        for(let i=0;i<10;i++)draw('spark0',x+(200-e.x)*.018*i,y+(314-e.y)*.018*i,13-i,13-i,0,1-i*.094);
      }else{
        const f=still?.44:cl((t-410)/1210);
        draw('spark'+e.num%5,x,y,126,126,0,1-3*f);
        for(let i=0;i<46;i++){
          const a=i*2.39996+e.num,range=49+43*Math.abs(sin(i*5.52));
          const alpha=(1-f*f)*(.8+.2*cos(33*f+i));
          for(let j=0;j<2;j++){
            const s=cl(f-j*.046),dist=(1-Math.pow(1-s,3))*range;
            const xx=x+cos(a)*dist+9*s,yy=y+sin(a)*dist+54*s*s;
            const size=(j?10:17)*(1-.6*s);
            draw('spark'+(i%4?e.num%5:(e.num+2)%5),xx,yy,size,size,0,alpha*(j?.4:1));
          }
        }
      }
    }
  }
  function frame(){
    const base={hits,misses:0,ms:Math.max(1,Math.round(elapsed)),total};
    if(finish&&elapsed>=finish)return Object.assign(base,{done:true});
    layers=[];items=[];
    draw(({cookie:'night',wrap:'paper',leaves:'wood',pond:'water',bloom:'dusk'})[g],200,155,400,310);
    if(!spots.length&&!finish)items.push({id:0,x:0,y:0,w:400,h:310,r:0});
    ({cookie,wrap,leaves:sweep,bloom,pond})[g]();
    const animated=!!finish||g==='pond'&&!still||events.some(e=>elapsed-e.at<1630)||spots.some(p=>p.used&&elapsed-p.at<1060);
    return Object.assign(base,{items,layers,animated});
  }
  return {tick,tap,frame};
}

const restImages={};
function paintRest(canvas,st){
  const ctx=canvas.getContext('2d');
  canvas.restState=st;
  ctx.setTransform(canvas.width/400,0,0,canvas.height/310,0,0);
  ctx.clearRect(0,0,400,310);
  for(const [key,x,y,w,h,a,alpha] of st.layers){
    let image=restImages[key];
    if(!image){
      image=restImages[key]=new Image();
      image._waiters=new Set();
      image.onload=()=>{
        const waiters=Array.from(image._waiters||[]);
        if(image._waiters)image._waiters.clear();
        for(const c of waiters){
          if(c.isConnected&&c.restState)paintRest(c,c.restState);
        }
      };
      image.onerror=()=>{if(image._waiters)image._waiters.clear()};
      image.src='/art/'+key+'.png';
    }
    if(!image.complete){
      if(!image._waiters)image._waiters=new Set();
      image._waiters.add(canvas);
      continue;
    }
    if(!image.naturalWidth)continue;
    ctx.save();ctx.translate(x,y);ctx.rotate(a);ctx.globalAlpha=alpha;
    ctx.drawImage(image,-w/2,-h/2,w,h);ctx.restore();
  }
}
function hitRest(state,x,y){
  for(const p of state.items){
    if(p.r?Math.hypot(p.x+p.r-x,p.y+p.r-y)<=p.r:x>=0&&y>=0&&x<=400&&y<=310)return p.id;
  }
  return -1;
}
