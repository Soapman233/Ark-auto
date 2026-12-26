// Offline court-mumu-01 report. No device imports, shell commands, OCR or screenshot copies.
import {readFileSync,writeFileSync,existsSync,renameSync,mkdirSync,lstatSync} from 'node:fs';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {join} from 'node:path';

const root=fileURLToPath(new URL('../',import.meta.url));
const source=join(root,'.runtime/court-mumu-01'),dest=join(root,'runs/court-mumu-01');
const read=path=>readFileSync(path,'utf8').replace(/^\uFEFF/,'');
const db=name=>Object.values(JSON.parse(read(join(root,'.runtime/engine/data/versions/act3autochess-v3_1_1',name+'.json'))));
const roster=new Map(db('chess').filter(c=>!c.isGolden&&!c.isDiy&&!c.isHidden).map(c=>[c.name,c]));
const bonds=new Map(db('bonds').map(b=>[b.bondId??b.id,b]));
const bondNames=new Set([...bonds.values()].map(b=>b.name));
const items=new Set(db('items').map(c=>c.name));
const byName=n=>typeof n==='string'&&roster.has(n.replace(/^★/,''))?n:null;
const validTile=k=>/^(?:9|10|11|12)\/[2-9]$/.test(k);
const validFrame=k=>typeof k==='string'&&/^\d{13}$/.test(k);
const safeInt=(x,max,min=0)=>Number.isSafeInteger(x)&&x>=min&&x<=max?x:null;
const rnd=n=>safeInt(n,15,1);
const dirs={R:[0,1],L:[0,-1],U:[1,0],D:[-1,0]};
const safeBonds=o=>Object.fromEntries(Object.entries(o.visibleBonds??{}).filter(([name,n])=>
  bondNames.has(name)&&safeInt(n,999)!=null));
const keyOf=(pos,face,factor=1)=>{
  if(!Object.hasOwn(dirs,face))return null;
  const [r,c]=pos.split('/').map(Number),[dr,dc]=dirs[face];
  return (r+factor*dr)+'/'+(c+factor*dc);
};
function picture(frame){
  if(!validFrame(frame))return null;
  const meta=lstatSync(join(source,frame+'.png'),{throwIfNoEntry:false});
  if(!meta?.isFile()||meta.nlink!==1)return null;
  return '../../.runtime/court-mumu-01/'+frame+'.png';
}
function sample(row){
  const o=row.observation,visibleBonds=safeBonds(o);
  return {frame:row.frame,scene:o.scene,round:rnd(o.round),hp:safeInt(o.hp,99),gold:safeInt(o.gold,999),
    shop:safeInt(o.shop,6,1),slots:safeInt(o.slots,16),visibleBonds,skill:visibleBonds.灵巧??null,
    image:['shop','battle'].includes(o.scene)?picture(row.frame):null,
    ...(o.scene==='shop'?{cards:(o.cards??[]).map(c=>({name:byName(c.name)??(items.has(c.name)?c.name:null),
      cost:safeInt(c.cost,99)}))}:{})};
}
function result(row,afterRound){
  const o=row.observation,passed=safeInt(o.round,15);
  const confirmed=o.confirmed===true&&(o.round==null||passed!==null)&&(o.level==null||o.level===15)&&
    (o.outcome==='main'&&(passed==null?afterRound===14:passed===14)||
     o.outcome==='hidden'&&(passed==null?afterRound===15:passed===15)||
     o.outcome==='loss'&&(passed==null||passed<14));
  return {frame:validFrame(row.frame)?row.frame:null,confirmed,outcome:confirmed?o.outcome:null,
    passed:confirmed?passed:null,observedAfter:afterRound,
    hp:safeInt(o.hp,99),layers:safeInt(o.layers,99999),visibleBonds:safeBonds(o)};
}

// Geometry matches court-layout.mjs. Require a visibly active stackable bond for
// the rear operator. A missing OCR label cannot by itself disprove activation.
export function inspectFormation(board,visible){
  if(!board)return {full:null,reason:'阵容记录不完整'};
  const positions=n=>board.filter(u=>u.name.replace(/^★/,'')===n);
  const lack=['佩佩','阿米娅','Mon3tr'].filter(n=>!positions(n).length);
  if(lack.length)return {full:false,reason:'缺少'+lack.join('、')};
  let incomplete=false;
  for(const center of positions('佩佩')){
    if(!center.face){incomplete=true;continue;}
    const rear=board.find(u=>u.tile===keyOf(center.tile,center.face,-1));
    if(!rear)continue;
    const rabbits=positions('阿米娅').filter(u=>u!==rear);
    if(rabbits.some(u=>!u.face))incomplete=true;
    if(!rabbits.some(u=>keyOf(u.tile,u.face)===center.tile))continue;
    const [r,c]=center.tile.split('/').map(Number);
    const mon=positions('Mon3tr').find(u=>{
      const [a,b]=u.tile.split('/').map(Number);
      return u!==rear&&Math.max(Math.abs(r-a),Math.abs(c-b))===1;
    });
    if(!mon)continue;
    const active=roster.get(rear.name.replace(/^★/,'')).bonds.map(id=>bonds.get(id))
      .filter(b=>b&&!b.noStack&&Object.hasOwn(visible,b.name)&&visible[b.name]>0);
    if(!active.length){incomplete=true;continue;}
    return {full:true,reason:'佩佩身后为'+rear.name,center:center.tile,rear:rear.name,
      visibleRearBonds:active.map(b=>b.name),silver:rear.name.replace(/^★/,'')==='凛御银灰'};
  }
  return incomplete?{full:null,reason:'缺少朝向或身后生效盟约证据'}:{full:false,reason:'相对位置未满足'};
}
function lineup(board,faces,slots){
  const entries=Object.entries(board??{});
  if(slots==null||entries.length+slots!==8||entries.some(([tile,n])=>!validTile(tile)||!byName(n)))return null;
  return entries.map(([tile,name])=>({tile,name,face:Object.hasOwn(dirs,faces?.[tile])?faces[tile]:null}));
}
const offer=o=>o?.cards?.length===3&&o.cards.every(c=>byName(c.name)&&c.cost===0);

// Reconstruct only changes supported by linked input and observation receipts.
// Never apply the latest state.json retroactively to past rounds.
function reconstruct(events){
  const board={},faces={},hand=[];
  const observations=new Map(),gestures=new Map(),done=new Map(),snapshots=new Map(),promotions=[];
  let trusted=false,merged=null;
  for(const e of events){
    if(e.formation){
      const o=observations.get(e.frame),f=e.formation;
      const field=o?.scene==='shop'&&o.round===f.round&&lineup(f.board,f.faces,o.slots);
      if(field){
        for(const k of Object.keys(board)){delete board[k];delete faces[k];}
        for(const u of field){board[u.tile]=u.name;faces[u.tile]=u.face;}
        hand.splice(0,hand.length,...(f.hand??[]).filter(byName));
        trusted=true;merged=null;
        snapshots.set(e.frame,{board:field,promotions:promotions.slice()});
      }
    }
    if(e.before&&e.gesture)gestures.set(e.before,e.reason??'');
    if(e.before&&e.after&&gestures.has(e.before))done.set(e.after,{before:e.before,reason:gestures.get(e.before)});
    if(!e.observation)continue;
    const o=e.observation;
    observations.set(e.frame,o);
    if(o.scene!=='shop')continue;
    if(o.round===1&&o.slots===8&&o.gold===4&&!hand.length&&!Object.keys(board).length)trusted=true;
    const a=done.get(e.frame);
    if(a){
      const prev=observations.get(a.before);
      const [op,raw]=a.reason.split(' ');
      const mimic=op==='装备拟态物质'&&validTile(raw);
      const n=byName(mimic?board[raw]:raw);
      if(op==='朝向'){
        const put=done.get(a.before);
        const [verb,label,from,arrow,to]=(put?.reason??'').split(' ');
        const start=observations.get(put?.before);
        const moving=verb==='移动'||verb==='首领站位';
        const target=moving?to:from;
        if(!byName(label)||!Object.hasOwn(dirs,raw)||!validTile(target)||prev?.scene!=='facing'||
          start?.scene!=='shop'||moving&&(board[from]!==label||arrow!=='→'||board[to])||
          !moving&&verb!=='部署') trusted=false;
        else{
          if(moving){delete board[from];delete faces[from];}
          else{
            // Replacing a merged piece leaves the free-slot count unchanged.
            // Use that receipt to resolve which original tile the elite kept.
            if(merged?.tiles.includes(target)&&start.slots!=null&&o.slots===start.slots&&
               !board[target]&&board[merged.keep]===merged.name){
              board[target]=merged.name;
              delete board[merged.keep];delete faces[merged.keep];
            }
            if(hand.includes(label))hand.splice(hand.indexOf(label),1);
            if(board[target])hand.push(board[target]);
          }
          merged=null;
          board[target]=label;
          faces[target]=raw;
        }
      }else if(op==='换下'&&n&&o.gold>prev?.gold&&hand.includes(n)){
        hand.splice(hand.indexOf(n),1);
      }else if((mimic||['购买','领取精锐奖励'].includes(op))&&n&&prev?.scene==='shop'){
        const paid=safeInt(o.gold,999)!=null&&safeInt(prev.gold,999)!=null&&
          (op==='购买'?o.gold<prev.gold:o.gold===prev.gold);
        const tiles=Object.keys(board).filter(k=>board[k]===n);
        const count=tiles.length+hand.filter(u=>u===n).length;
        if(paid&&offer(o)&&count===2&&roster.get(n)?.upgradeNum===3){
          const keep=tiles.sort((a,b)=>{
            const [r,c]=a.split('/').map(Number),[x,y]=b.split('/').map(Number);
            return c-y||x-r;
          })[0];
          for(const t of tiles)if(t!==keep){delete board[t];delete faces[t];}
          while(hand.includes(n))hand.splice(hand.indexOf(n),1);
          if(keep)board[keep]='★'+n;
          else hand.push('★'+n);
          merged=tiles.length===2?{keep,tiles,name:'★'+n}:null;
          promotions.push({name:n,frame:e.frame});
        }else if(paid&&!mimic)hand.push(n);
      }
      if(o.slots!=null&&Object.keys(board).length+o.slots!==8&&!o.confirm)trusted=false;
    }
    if(o.slots===8&&Object.keys(board).length===0&&o.round===1)trusted=true;
    snapshots.set(e.frame,{board:trusted?lineup(board,faces,o.slots):null,promotions:promotions.slice()});
  }
  return snapshots;
}


function loadEvents(){
  const rows=read(join(source,'log.jsonl')).split('\n'),events=[],seen=new Map();
  let skipped=0;
  for(const line of rows){
    if(!line.trim())continue;
    let e;
    try{e=JSON.parse(line);}catch{skipped++;continue;}
    if(!e||typeof e!=='object')continue;
    if(e.observation){
      if(!validFrame(e.frame))continue;
      if(seen.has(e.frame)){
        if(e.reprocessed)seen.get(e.frame).observation=e.observation;
        continue;
      }
      seen.set(e.frame,e);
    }
    events.push(e);
  }
  return {events,skipped};
}

export function summarize(events,state={},skipped=0){
  const snapshots=reconstruct(events), rounds=new Map(), launches=new Map();
  const acknowledged=new Set(events.filter(e=>e.before&&e.after).map(e=>e.before));
  for(const e of events){
    const m=typeof e.reason==='string'&&e.reason.match(/^开始回合 (1[0-5]|[1-9])$/);
    if(m&&e.gesture&&acknowledged.has(e.before))launches.set(e.before,Number(m[1]));
  }
  // A late shop with an unreadable number can only use the final saved round
  // if its occupied slots agree and it immediately follows the previous battle.
  const finalShop=events.findLast(e=>e.observation?.scene==='shop'&&!e.observation.confirm);
  let active=null,terminal=null;
  const rowFor=r=>{
    if(!rounds.has(r))rounds.set(r,{round:r,startRecorded:false,shop:null,battle:null,lastSkill:null});
    return rounds.get(r);
  };
  for(const event of events){
    const o=event.observation;
    if(!o)continue;
    if(o.scene==='result'){
      const t=result(event,active);
      if(!terminal?.confirmed||t.confirmed)terminal=t;
      continue;
    }
    if(terminal?.confirmed)continue;
    if(o.scene==='shop'&&!o.confirm){
      const launch=launches.get(event.frame);
      const saved=event===finalShop&&state.board&&state.round>=14&&state.round===active+1&&rounds.get(active)?.battle&&
        lineup(state.board,state.faces,o.slots)?rnd(state.round):null;
      const r=launch??rnd(o.round)??saved;
      if(!r||r<active)continue;
      active=r;
      const row=rowFor(r);
      if(!row.startRecorded||launch){
        row.shop=sample(event);
        row.shop.roundSource=launch?'start':rnd(o.round)?'frame':'state';
      }
      if(launch)row.startRecorded=true;
    }else if(o.scene==='battle'){
      const r=rnd(o.round)??active;
      if(!r||r<active)continue;
      active=r;
      const row=rowFor(r);
      row.battle=sample(event);
      row.battle.roundSource=rnd(o.round)?'frame':row.startRecorded?'start':'shop';
      if(row.battle.skill!=null)row.lastSkill={value:row.battle.skill,frame:event.frame,image:row.battle.image};
    }
  }
  const completed=[];
  let prior=0;
  for(const row of rounds.values()){
    const snap=snapshots.get(row.shop?.frame);
    const latest=active===row.round&&state.round===row.round&&state.board&&row.shop;
    const current=latest?lineup(state.board,state.faces,row.shop.slots):null;
    const board=current??snap?.board??null;
    const elites=board?.filter(u=>u.name.startsWith('★')).map(u=>u.name)??null;
    const promotions=snap?.promotions.slice(prior)??[];
    if(snap)prior=snap.promotions.length;
    const visible={...row.shop?.visibleBonds,...row.battle?.visibleBonds};
    const court=inspectFormation(board,visible);
    completed.push({...row,board,elites,promotions,court,boardSource:current?'state':board?'receipts':null});
  }
  return {session:'court-mumu-01',level:15,map:11,boss:'假想敌·茧',strategy:'复奏',
    skipped,rounds:completed,result:terminal};
}

function render(report){
  const {rounds,result:end}=report;
  const out=end?.confirmed?({main:'主关通关',hidden:'隐藏关通关',loss:'未通关'})[end.outcome]:'未确认终局';
  const fmt=n=>n??'—';
  const names=b=>Object.entries(b??{}).map(([k,v])=>k+' '+v).join('、')||'—';
  const link=(k,s)=>s?.image?'['+k+']('+s.image+')':'';
  const lines=['# MuMu 实机四合院试打记录','',
    '独立模拟 · 规程 15 · 地图 #11 · 假想敌·茧 · 复奏','',
    '**'+out+'**'+(end?.confirmed?'　通过回合 '+fmt(end.passed)+'　结算可见盟约 '+names(end.visibleBonds):'　尚不计入胜负。'),''];
  const last=rounds.at(-1);
  if(end?.confirmed&&last?.court.full&&last.court.rear==='仇白'){
    const formed=rounds.find(r=>r.court.full);
    lines.push('本局选择萨尔贡后无法同时选择谢拉格，改用仇白接替训练阵容中的凛御银灰。第 '+formed.round+
      ' 回合凑齐四人。选牌、站位和装备有人工复核与调整，本次只验证这一局的可行性。','');
    if(last.battle?.frame==='1797771600698'&&end.outcome==='hidden')
      lines.push('第 14 回合击败「茧」并'+link('解锁隐秘核心',{image:picture('1797771202500')})+
        '。第 15 回合'+link('完美作战',last.battle)+'，消灭 22/22，剩余生命 '+fmt(last.battle.hp)+'。','');
    const arrows={R:'→',L:'←',D:'↓',U:'↑'};
    const cell=(r,c)=>last.board.find(u=>u.tile===r+'/'+c);
    if(last.board.every(u=>/^(9|10|11)\/[678]$/.test(u.tile))){
      lines.push('## 最后一回合站位','', '首领在右侧，箭头表示干员朝向，★ 表示精锐。','',
        '| 行 | 第 6 列 | 第 7 列 | 第 8 列 |','| --- | --- | --- | --- |',
        ...[11,10,9].map(r=>'| '+r+' | '+[6,7,8].map(c=>{
          const u=cell(r,c);
          return u?u.name+' '+(arrows[u.face]??''):'空';
        }).join(' | ')+' |'),'');
    }
  }
  if(report.skipped)lines.push('日志中有 '+report.skipped+' 行未能解析，相关记录可能不完整。','');
  lines.push('## 每回合观测','',
    '| 回合 | 生命 | 商店等级 | 余金 | 灵巧（整备 → 战斗） | 战斗末帧可见盟约 | 场上精锐 | 四合院 | 本机画面 |',
    '| --- | ---: | ---: | ---: | --- | --- | --- | --- | --- |');
  for(const r of rounds){
    const {shop:s,battle:b,lastSkill:v,court}=r;
    const stage=b?'':r.startRecorded?'（已点开战）':'（整备中）';
    const pics=[link('商店',s),link('战斗',b),v&&v.frame!==b?.frame?link('灵巧',v):''].filter(Boolean).join(' ');
    const status=court.full==null?'未核实':court.full?'已成型':'未成型';
    lines.push('| '+[r.round+stage,fmt(s?.hp),fmt(s?.shop),fmt(s?.gold),
      fmt(s?.skill)+' → '+fmt(v?.value),names(b?.visibleBonds),r.elites?r.elites.join('、')||'无':'未核实',
      status+'（'+court.reason+'）',pics||'—'].join(' | ')+' |');
  }
  lines.push('','## 开战前最后一次商店','',
    '| 回合 | 可见卡片（价格） | 商店可见盟约 | 本回合确认精锐 |',
    '| --- | --- | --- | --- |');
  for(const r of rounds){
    const cards=r.shop?.cards.map(c=>(c.name??'未识别')+'（'+fmt(c.cost)+'）').join('、');
    lines.push('| '+[r.round,cards||'—',names(r.shop?.visibleBonds),r.promotions.map(p=>p.name).join('、')||'—'].join(' | ')+' |');
  }
  if(last?.board){
    const face={R:'右',L:'左',U:'上',D:'下'};
    lines.push('','## 第 '+last.round+' 回合阵容','',
      '取自'+(last.boardSource==='state'?'本局最后保存的阵容记录':'操作回执复原的阵容')+'，朝向缺失时留空。','',
      '| 位置 | 干员 | 朝向 |','| --- | --- | --- |',
      ...last.board.map(u=>'| '+u.tile+' | '+u.name+' | '+fmt(face[u.face])+' |'));
  }
  lines.push('','## 读表说明','',
    '- 生命、商店等级和余金来自开战操作前一帧。尚未开战时显示最新整备帧。战斗灵巧采用该回合最后一次可见读数，缺失用「—」表示。',
    '- 仅记录识别到的盟约，未识别不等于零。可见数字之和不能当作结算层数。第 14、15 回合战斗帧缺少回合号时，沿用最近的开战或整备记录。末次商店也缺少回合号时，仅在上一回合有战斗记录且人数一致时采用已保存的回合号。',
    '- 精锐、阵容按本局操作回执复原，末回合优先使用同回合的保存状态。无法核对人数时标为未核实。四合院要求佩佩身后站有可叠层盟约生效的干员、阿米娅正对佩佩，且 Mon3tr 在相邻八格内，四人互异。',
    '- 仅以明确识别的结算页判定胜负。战斗结束提示不代表整局通关。画面链接仅在本机可用，不收录结算原图。',
    '');
  return lines.join('\n');
}
if(process.argv[1]&&pathToFileURL(process.argv[1]).href===import.meta.url){
  const {events,skipped}=loadEvents();
  const path=join(source,'state.json');
  const state=existsSync(path)?JSON.parse(read(path)):{};
  const report=summarize(events,state,skipped);
  mkdirSync(dest,{recursive:true});
  for(const [file,data] of [['report.md',render(report)],['report.json',JSON.stringify(report,null,2)+'\n']]){
    const path=join(dest,file),tmp=path+'.'+process.pid+'.tmp';
    writeFileSync(tmp,data,{encoding:'utf8',flag:'wx'});
    renameSync(tmp,path);
  }
  console.log('runs/court-mumu-01/report.{md,json}　记录回合 '+report.rounds.length+'　'+(report.result?.outcome??'未确认终局'));
}
