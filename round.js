/* Shared by the browser and Qt's QJSEngine. Coordinates are in a 400 x 310 board.
   Call tick with active time only. Items also serve as the native hit map. */
function createRound(spec) {
  if(spec.relax) return createRest(spec);
  const rule=spec.rules;
  if(!rule.boards||rule.boards===1)return createBoard(spec);
  let board, number=0, elapsed=0, correct=0, missed=0, transition=0;
  function nextBoard(){
    const part=Object.assign({},spec,{rules:Object.assign({},rule,{count:rule.perBoard})});
    if(spec.pairs)part.pairs=spec.pairs.slice(number*rule.perBoard,(number+1)*rule.perBoard);
    board=createBoard(part);
    number++;
  }
  nextBoard();
  function tick(dt){
    if(transition>0){
      transition=Math.max(0,transition-dt);
      return;
    }
    board.tick(dt);
  }
  function tap(i){
    if(!transition)board.tap(i);
  }
  function frame(paused=false){
    let state=board.frame(paused);
    if(state.done&&!state.summary&&number<rule.boards){
      elapsed+=state.ms;
      correct+=state.hits;
      missed+=state.misses;
      nextBoard();
      state=board.frame();
      // A brief boundary absorbs the last tap; the next memory cue starts
      // only after the transition. The boundary never enters the score.
      transition=260;
    }
    if(transition){
      state.items=[{x:10,y:60,w:380,h:190,text:'第 '+number+' / '+rule.boards+' 题',
        bg:'#f1f3ff',fg:'#505bde',size:25,id:-1,r:18}];
      state.animated=true;
    }
    state.hits+=correct;
    state.misses+=missed;
    state.ms+=elapsed;
    state.part=number;
    state.parts=rule.boards;
    return state;
  }
  return {tick:tick,tap:tap,frame:frame};
}

function createBoard(spec) {
  const g=spec.game, l=spec.level, rule=spec.rules;
  const ink='#243052', soft='#eef1fa', blue='#505bde', mint='#d4f4e9', green='#146551';
  const red='#c73550', pink='#ffe4eb', purple='#8557d5';
  const rand=n=>Math.floor(Math.random()*n);
  const seq=n=>Array.from({length:n},(_,i)=>i);
  function shuffle(a) {
    for(let i=a.length-1;i>0;i--){const k=rand(i+1),x=a[i];a[i]=a[k];a[k]=x}
    return a;
  }
  let items=[], title='', elapsed=0, hits=0, misses=0, done=false, step=0, until=0, wrong=-1;
  let nums=[], path=[], used=[], answers=[], dots=[], chosen=-1, question=0, answer=0, cue='', tone=ink;
  let freeze=0, mark=-1, good=false, summary='', feedback='';
  const colors=['红','蓝','绿','紫','橙'], paints=[red,'#245de6','#03865a',purple,'#d3660a'];
  const n=rule.side, count=rule.count, black=rule.black, side=n;
  const gap=rule.gap, preview=1200, travel=rule.travel;
  const test=['stroop','flank','missing','odd','back','compare','route','sort'].indexOf(g)>=0;
  let sample,category=0,startCell=0,way=[];
  const lag=rule.lag||0, past=seq(lag).map(()=>rand(8)+1);
  if(g==='back')until=lag*gap;
  const trials=count;
  const cells=[];
  function item(x,y,w,h,text,bg,fg,size,id,radius) {
    items.push({x,y,w,h,text:String(text),bg,fg,size,id:id===undefined?-1:id,r:radius===undefined?9:radius});
  }
  function grid(rows,cols,emit,height) {
    const space=height||268, edge=Math.min(78,space/rows,390/cols);
    for(let i=0;i<rows*cols;i++) {
      emit(i,200-edge*cols/2+(i%cols)*edge+2,40+(space-edge*rows)/2+Math.floor(i/cols)*edge+2,edge-4);
    }
  }
  // Partition once so every target has its own rectangular hit area and never
  // moves after the first tap. Split the longer side, roughly by target count.
  function tile(x,y,w,h,k){
    if(k===1){cells.push([x+2,y+2,w-4,h-4]);return}
    const left=Math.max(1,Math.min(k-1,Math.round(k*(.38+.24*Math.random()))));
    const fraction=left/k+(Math.random()-.5)*.038;
    if(w>=h){
      const cut=w*fraction;
      tile(x,y,cut,h,left);tile(x+cut,y,w-cut,h,k-left);
    }else{
      const cut=h*fraction;
      tile(x,y,w,cut,left);tile(x,y+cut,w,h-cut,k-left);
    }
  }
  function nextQuestion() {
    if(g==='compare'){
      const expression=()=>{
        const a=l===1?rand(9)+1:l<=3?rand(17)+3:rand(78)+12;
        const plus=l===1||rand(2)===0;
        const b=l===1?rand(11-a):rand((plus?(l<=3?20-a:99-a):a)||1)+1;
        const text=a+(plus?' + ':' − ')+b,value=plus?a+b:a-b;
        if(l>=5&&rand(2)){
          const x=rand(8)+2,y=rand(8)+2;
          return [x+' × '+y,x*y];
        }
        return [text,value];
      };
      const extra=(pair)=>{
        if(l<6)return pair;
        const z=rand(14)+1;
        return [pair[0]+' + '+z,pair[1]+z];
      };
      const a=extra(expression());
      const d=rand(6)===0?0:(rand(2)?1:-1)*(rand(l<3?4:6)+1);
      const bound=l===1?10:l<=3?20:120;
      const v=(a[1]+d<0||a[1]+d>bound)?a[1]-d:a[1]+d;
      let b=[String(v),v];
      if(l>=3){
          let z=l===6?rand(Math.max(1,Math.min(9,v)))+1:0;
        const x=rand(8)+2;
        if(l>=5&&v-z>0&&(v-z)%x===0&&(v-z)/x<=12){
          b=[x+' × '+((v-z)/x)+(z?' + '+z:''),v];
        }else{
          const m=l===3&&v===20?0:rand(l===3?Math.max(1,20-v):19)+1;
          b=[(v-z+m)+' − '+m+(z?' + '+z:''),v];
        }
      }
      nums=shuffle([a,b]);
      answer=nums[0][1]===nums[1][1]?1:nums[0][1]>nums[1][1]?0:2;
    }else if(g==='sort'){
      const k=rule.cards;
      if(l<=2)category=Math.floor(question/2)%2;
      else if(question===0||Math.random()<.58)category=1-category;
      const palette=shuffle(seq(4)).slice(0,k),forms=shuffle(seq(4)).slice(0,k);
      sample=[palette[0],forms[1]];
      answers=seq(k).map(i=>[palette[i],forms[i]]);
      if(l>4)answers=shuffle(answers);
      else answers.sort((a,b)=>a[0]-b[0]);
      answer=answers.findIndex(pair=>pair[category]===sample[category]);
    }else if(g==='route'){
      const snake=from=>{
        if(way.length>rule.hops)return true;
        const x=from%n,y=Math.floor(from/n);
        const choices=[x?from-1:-1,x<n-1?from+1:-1,y?from-n:-1,y<n-1?from+n:-1];
        for(const dir of shuffle([0,1,2,3])){
          const to=choices[dir];
          if(to<0||way.indexOf(to)>=0)continue;
          way.push(to);if(snake(to))return true;way.pop();
        }
        return false;
      };
      startCell=rand(n*n);way=[startCell];snake(startCell);
      answer=way[way.length-1];
      cue=way.slice(1).map((p,i)=>'←→↑↓'[[-1,1,-n,n].indexOf(p-way[i])]).join('  ');
    }else if(g==='odd'){
      const pairs=l<3?['PQ','EF','UV','69','bd']:l<5?['OC','MN','日目','己已','未末']:['土士','干千','白自','己已','未末','日曰'];
      const pair=pairs[rand(pairs.length)];
      const j=rand(2);
      cue=pair[j]+pair[1-j];answer=rand(n*n);
    }else if(g==='back'){
      const before=past[past.length-lag];
      answer=rand(2);answers=[1,0];
      cue=answer?before:(before+rand(7))%8+1;
      past.push(cue);
    }else if(g==='stroop'){
      const k=rule.colors;
      answer=rand(k);tone=paints[answer];
      cue=colors[!rule.conflict&&Math.random()<.2?answer:(answer+1+rand(k-1))%k];
      answers=rule.shuffle?shuffle(seq(k)):seq(k);
    }else if(g==='flank'){
      const k=rule.directions;
      answers=rule.shuffle?shuffle(seq(k)):seq(k);
      answer=rand(k);
      const other=(answer+1+rand(k-1))%k;
      const half=rule.half;
      cue=seq(half*2+1).map(i=>'←→↑↓'[i===half?answer:(rule.mixed?rand(k):other)]).join(' ');
    }else{
      const len=n*n+1;
      answer=rand(len)+1;
      nums=shuffle(seq(len).map(i=>i+1).filter(i=>i!==answer));
      answers=shuffle(nums.slice(0,3).concat(answer));
    }
  }
  function seedDots() {
    const pos=shuffle(seq(15)).slice(0,rule.dots);
    dots=pos.map(p=>{
      const a=Math.random()*Math.PI*2;
      return {x:49+p%5*75,y:89+Math.floor(p/5)*82,vx:Math.cos(a),vy:Math.sin(a)};
    });
    path=shuffle(seq(dots.length)).slice(0,count);
  }
  function move(dt){
    for(let t=0;t<dt;t+=12){
      const speed=Math.min(12,dt-t)*rule.speed/1000;
      for(const a of dots){
        a.x+=a.vx*speed;a.y+=a.vy*speed;
        if(a.x<25||a.x>375){a.vx=-a.vx;a.x=Math.max(25,Math.min(375,a.x))}
        if(a.y<64||a.y>282){a.vy=-a.vy;a.y=Math.max(64,Math.min(282,a.y))}
      }
      for(let i=0;i<dots.length;i++)for(let j=0;j<i;j++){
        const a=dots[i],b=dots[j],dx=b.x-a.x,dy=b.y-a.y;
        const d2=dx*dx+dy*dy;
        const f=((a.vx-b.vx)*dx+(a.vy-b.vy)*dy)/(d2||1);
        if(d2<36*36&&f>0){
          a.vx-=f*dx;a.vy-=f*dy;b.vx+=f*dx;b.vy+=f*dy;
        }
      }
    }
  }
  if(g==='grid')nums=shuffle(seq(rule.cells||count).map(i=>i+1));
  if(g==='dual')nums=shuffle(seq(black).map(i=>i+1).concat(seq(black-1).map(i=>-i-1)));
  if(g==='grid'||g==='dual'){
    if(rule.layout==='irregular')tile(5,40,390,268,nums.length);
    else grid(n,n,(i,x,y,w)=>{if(i<nums.length)cells.push([x,y,w,w])});
  }
  if(g==='chimp')path=shuffle(seq(side*side)).slice(0,count);
  if(g==='flash'){path=shuffle(seq(side*side)).slice(0,count);until=rule.show}
  if(g==='corsi'){path=shuffle(seq(side*side)).slice(0,count);until=count*gap}
  if(g==='track'){seedDots();until=preview+travel}
  if(g==='pairs')answers=shuffle(seq(l+1));
  if(g==='reverse'){
    path=seq(count).map(()=>rand(10));
    until=gap*count;
  }
  if(g==='mirror'){
    category=l>2?rand(2):0;
    nums=shuffle(seq(n*n)).slice(0,count);
    path=nums.map(i=>category?(n-1-Math.floor(i/n))*n+i%n:i+n-1-2*(i%n));
  }
  if(test)nextQuestion();

  function target(){
    return g==='dual'&&step%2?-(black-1-Math.floor(step/2)):g==='dual'?1+step/2:step+1;
  }
  function frame(paused=false){
    items=[];
    if(done)return {done:true,hits,misses,ms:Math.max(1,Math.round(elapsed)),summary};
    if(g==='grid'||g==='dual'){
      const m=target();
      title=g==='grid'?'依次找数   ·   下一格 '+m:'轮到'+(m<0?'红色  ':'黑色  ')+Math.abs(m);
      if(count<nums.length) title+='   ·   '+step+' / '+count;
      cells.forEach(([x,y,w,h],i)=>{
        const v=nums[i],marked=used[i]&&rule.mark==='tint';
        item(x,y,w,h,Math.abs(v),i===wrong?pink:marked?mint:v<0?'#fff0f2':soft,
             v<0?red:'#172033',Math.min(25,w*.57,h*.62),i,Math.min(7,w*.2,h*.2));
      });
    }else if(g==='chimp'||g==='flash'||g==='corsi'){
      const shown=elapsed<until;
      const idx=Math.floor(elapsed/gap);
      const hidden=g==='chimp'&&(step>0||(rule.hide>0&&elapsed>=rule.hide));
      title=g==='chimp'?(hidden?'凭记忆点 '+(step+1):rule.hide?'记住位置 · '+Math.ceil((rule.hide-elapsed)/1000)+' 秒后隐藏':'先记位置，点 1 隐藏数字'):
        shown?(g==='flash'?'记住这 '+count+' 个亮格':'记住顺序   ·   '+(idx+1)+' / '+count):
        (g==='flash'?'找回亮格':'按原顺序点')+'   ·   '+step+' / '+count;
      grid(side,side,(i,x,y,w)=>{
        const p=path.indexOf(i),off=used[i];
        if(g==='chimp'&&p===-1)return;
        const lit=shown&&p>=0&&(g==='flash'||(p===idx&&(paused||elapsed%gap<gap*.78)));
        let label=g==='chimp'&&!hidden?p+1:lit?'●':'';
        if(off)label=off===1?'✓':'×';
        item(x,y,w,w,label,off===1?mint:off===2?pink:lit?blue:hidden?'#dce2ff':soft,
             lit?'white':off===1?green:off?red:ink,24,shown||off?-1:i);
      });
    }else if(g==='track'){
      title=elapsed<preview?'记住 '+count+' 个亮点':elapsed<until?'跟住刚才的亮点':'找回目标   ·   '+step+' / '+count;
      item(4,41,392,265,'','#f2f5fc',ink,1,-1,16);
      dots.forEach((p,i)=>{
        const bright=elapsed<preview&&path.indexOf(i)>=0;
        item(p.x-17,p.y-17,34,34,used[i]?(used[i]===1?'✓':'×'):'',
          used[i]?(used[i]===1?green:red):bright?'#0cba90':'#6374ba','white',18,
          elapsed>=until&&!used[i]?i:-1,17);
      });
    }else if(g==='pairs'){
      title='外语和中文配对   ·   '+step+' / '+(l+1);
      const h=Math.min(72,268/(l+1));
      for(let i=0;i<(l+1)*2;i++){
        const right=i>l,j=right?answers[i-l-1]:i,s=spec.pairs[j][right?1:0];
        const wide=s.replace(/[^\x00-\x7F]/g,'xx').length;
        const wrap=wide>20;
        const size=wrap?13:right?16:s.length>13?15:17;
        const label=wrap?s.slice(0,Math.ceil(s.length/2))+'\n'+s.slice(Math.ceil(s.length/2)):s;
        item(right?195:2,41+(266-h*(l+1))/2+(right?i-l-1:i)*h, right?203:187,h-5,
          used[j]?'✓':label,used[j]?mint:i===wrong?pink:i===chosen?blue:soft,
          i===chosen?'white':used[j]?green:ink,size,used[j]?-1:i);
      }
    }else if(g==='reverse'){
      const showing=elapsed<until,idx=Math.floor(elapsed/gap);
      title=showing?'记住这些数字   ·   '+(idx+1)+' / '+count:'从最后一个往前点   ·   '+step+' / '+count;
      if(showing){
        item(14,53,372,186,(paused||elapsed%gap<gap*.8)?path[count-1-idx]:'','#eff1ff',blue,82,-1,22);
        const w=340/count;
        seq(count).forEach(i=>item(30+i*w,259,w-5,7,'',i<idx?blue:i===idx?'#8c99ec':soft,ink,0,-1,3));
      }else{
        const w=Math.min(52,366/count);
        seq(count).forEach(i=>item(200-w*count/2+i*w+2,62,w-4,48,i<step?path[i]:'',
          i===step?blue:i<step?(used[i]===1?mint:pink):soft,used[i]===2?red:green,21));
        seq(10).forEach(i=>item(10+i%5*77,144+Math.floor(i/5)*76,70,66,(i+1)%10,soft,ink,25,(i+1)%10));
      }
    }else if(g==='mirror'){
      title=(category?'上下翻转':'左右翻转')+'   ·   还原 '+step+' / '+count+' 格';
      const e=178/n;
      for(let k=0;k<2;k++){
        const x0=10+k*202;
        item(x0,48,178,28,k?'点这里':'原图','',k?blue:ink,15);
        seq(n*n).forEach(i=>{
          const highlighted=nums.indexOf(i)>=0;
          const state=k?used[i]:0;
          item(x0+i%n*e+2,85+Math.floor(i/n)*e+2,e-4,e-4,
            state?(state===1?'●':'×'):!k&&highlighted?'●':'',
            state?(state===1?mint:pink):!k&&highlighted?blue:soft,
            state?(state===1?green:red):'white',18,k&&!state?i:-1,6);
        });
      }
      item(188,153,24,35,category?'↕':'↔','',blue,19);
    }else if(g==='sort'){
      const shapes=['●','▲','■','◆'];
      title=(category?'选相同形状':'选相同颜色')+'   ·   '+(question+1)+' / '+trials;
      item(81,45,238,111,shapes[sample[1]],'#f3f5fc',paints[sample[0]],62,-1,20);
      item(37,162,326,33,category?'忽略颜色':'忽略形状','',blue,15);
      const w=390/answers.length;
      answers.forEach((pair,i)=>item(8+i*w,204,w-6,85,shapes[pair[1]],
        freeze&&i===answer?mint:freeze&&i===mark?pink:soft,paints[pair[0]],43,i,13));
    }else if(g==='compare'){
      title='选更大的一边，相等点 =   ·   '+(question+1)+' / '+trials;
      nums.forEach((p,i)=>{
        const a=i*2,x=4+i*228,show=freeze&&answer===a;
        item(x,72,164,134,p[0],show?green:freeze&&mark===a?red:soft,show||freeze&&mark===a?'white':ink,
          p[0].length>9?18:p[0].length>6?23:30,a,17);
        if(freeze)item(x,210,164,57,p[1],'',blue,23);
      });
      item(175,106,50,67,'=',freeze&&answer===1?green:freeze&&mark===1?red:blue,'white',27,1,13);
    }else if(g==='route'){
      title='从蓝点出发，点终点   ·   '+(question+1)+' / '+trials;
      item(5,39,390,47,cue,'#f1f3ff',blue,23,-1,12);
      grid(n,n,(i,x,y,w)=>{
        const on=freeze&&way.indexOf(i)>=0;
        item(x,y+48,w,w,i===startCell?'●':on?way.indexOf(i):'',
          freeze&&i===answer?green:freeze&&i===mark?red:on?mint:soft,
          freeze&&(i===answer||i===mark)?'white':i===startCell?blue:green,21,i,7);
      },219);
    }else if(g==='odd'){
      title='找出不同的字   ·   '+(question+1)+' / '+trials;
      grid(n,n,(i,x,y,w)=>item(x,y,w,w,cue[i===answer?1:0],
           freeze&&i===answer?green:freeze&&mark===i?red:soft,
           freeze&&(i===answer||mark===i)?'white':ink,Math.min(26,w*.6),i,6));
    }else if(g==='back'){
      const prep=elapsed<until,idx=Math.floor(elapsed/gap);
      title=prep?'依次记住   ·   '+(idx+1)+' / '+lag:'和 '+lag+' 步前相同吗？   ·   '+(question+1)+' / '+trials;
      item(0,45,400,170,prep?((paused||elapsed%gap<gap*.82)?past[idx]:''):cue,'#f4f5fe',blue,72);
      if(!prep)answers.forEach((a,i)=>item(i*202+2,244,194,56,a?'相同':'不同',
        freeze?(a===answer?green:red):soft,freeze?'white':ink,20,a));
    }else if(test){
      title=(g==='missing'?'1 到 '+(nums.length+1)+' 缺哪个数？':g==='flank'?'只看中间箭头':'选字体颜色')+'   ·   '+(question+1)+' / '+trials;
      if(g==='missing'){
        grid(n,n,(i,x,y,w)=>item(x,y,w,w,nums[i],soft,ink,Math.min(w*.63,22),-1,4),198);
      }else item(0,52,400,156,cue,'#f6f8fe',tone,g==='flank'?Math.min(38,310/cue.length):68);
      const w=400/answers.length;
      answers.forEach((a,i)=>{
        const text=g==='missing'?a:g==='flank'?'←→↑↓'[a]:colors[a];
        item(i*w+3,247,w-6,54,text,freeze&&a===answer?green:freeze&&mark===a?red:
          g==='stroop'&&!rule.mono?paints[a]:soft,(g==='stroop'&&!rule.mono)||freeze&&(a===answer||mark===a)?'white':ink,22,a);
      });
    }
    if(feedback&&freeze)title=feedback;
    if(paused&&!done&&title.indexOf('已暂停')<0)title+='（已暂停）';
    item(0,0,400,33,title,'',ink,16);
    return {items,hits,misses,ms:elapsed,animated:!!(elapsed<until||freeze||wrong>=0||(g==='chimp'&&rule.hide&&!step&&elapsed<=rule.hide))};
  }

  function tick(dt){
    if(done)return;
    const last=elapsed;
    elapsed+=Math.max(0,dt);
    if(elapsed>=86400000){done=true;summary='超时';return}
    if(g==='track'&&last<until&&elapsed>preview)
      move(Math.max(0,Math.min(elapsed,until)-Math.max(preview,last)));
    if(freeze&&elapsed>=freeze){
      freeze=0;wrong=-1;feedback='';
      if(test){
        question++;
        if(question>=trials)done=true;
        else nextQuestion();
      }else if(g==='pairs')chosen=-1;
      else if(step===path.length&&path.length)done=true;
    }
  }
  function tap(i){
    if(done||freeze||elapsed<until||i<0||!frame().items.some(a=>a.id===i))return;
    if(test){
      // Qt delivers button ids as numbers and some QJS builds expose them as
      // doubles. Normalize the missing-number answer before comparing so a
      // wrong choice always enters the same timed feedback path as the web UI.
      good=g==='missing'?Number(i)===Number(answer):i===answer;mark=i;
      if(good)hits++;else misses++;
      feedback=good?'正确':'正确选项已标绿';
      if(g==='back')feedback=(good?'正确':'再留意')+'   ·   '+lag+' 步前是 '+past[past.length-1-lag];
      freeze=elapsed+(good?240:580);
    }else if(g==='grid'||g==='dual'){
      if(nums[i]===target()){
        used[i]=1;hits++;step++;
        if(step===count)done=true;
      }else{misses++;wrong=i;freeze=elapsed+200}
    }else if(g==='pairs'){
      if(chosen<0||(i>l)===(chosen>l)){chosen=chosen===i?-1:i;return}
      const left=i>l?chosen:i, right=i>l?i:chosen;
      if(answers[right-l-1]===left){
        used[left]=1;hits++;step++;chosen=-1;
        if(step===l+1)done=true;
      }else{wrong=i;misses++;freeze=elapsed+350}
    }else{
      good=(g==='flash'||g==='track'||g==='mirror')?path.indexOf(i)>=0:i===path[step];
      if(good)hits++;else misses++;
      used[g==='reverse'?step:i]=good?1:2;
      step++;
      if(step===path.length)freeze=elapsed+410;
    }
  }
  return {tick,tap,frame};
}

