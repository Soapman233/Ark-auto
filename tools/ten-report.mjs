// node tools/ten-report.mjs — render saved paired games without rerunning them.
import assert from 'node:assert/strict';
import {writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {isDeepStrictEqual} from 'node:util';
import {get} from '../lib/ten-archive.mjs';
import {names} from '../lib/ten-choice.mjs';
import {retained} from '../lib/ten-metrics.mjs';
import {outcome8} from '../lib/eight-choice.mjs';
import {summarize} from '../lib/seven-route.mjs';
import {stackGoal,stackLevel} from '../web/bond-levels.js';

const groups={consecutive:'连续开局',eligible:'四人同池',restricted:'禁用压力',noCore:'莱塔尼亚不可用',doubleDraw:'精准、奥术同列禁用栏'};
const branches={buy:'前期买牌',level:'前期升本',delay:'中期补牌',rush:'中期升本',item:'调整道具',
  focus:'调整站位',field:'换人转阵',protect:'关底保牌'};
const rules={key:'关键牌在场',combo:'关键牌与辅助在场',lead:'距其他最高盟约不超过 40 层或已领先',safe:'生命至少 15'};
const arrows={RIGHT:'→',LEFT:'←',UP:'↑',DOWN:'↓'};
const verbs={buy:'买入',level:'升本',bench:'撤回',sell:'卖出',refresh:'刷新',end:'结束',equip:'装备',
  freeze:'锁店',keep:'保留',add:'补牌',hand:'手牌',reward:'奖励',deploy:'上场',move:'移动',link:'链接'};
const action=s=>verbs[s]??s;

function recorded(a){
  const lines=[];
  if(a.buys?.length)lines.push('补牌 '+a.buys.join('、'));
  if(a.rewards?.length)lines.push('奖励 '+a.rewards.join('、'));
  for(const list of [a.picks,a.variety,a.elite,a.sideKeep?[a.sideKeep]:[]]){
    for(const step of list??[])lines.push(step.map(action).join(' · '));
  }
  const t=a.tenTempo,i=a.tenItem;
  if(t)lines.push(action(t.from)+' → '+(t.to==='buy'?'买入 '+t.card+(t.merge?'（可合成）':''):'升本（花费 '+t.cost+'）'));
  if(i)lines.push(i.item+'　'+i.from+' → '+i.to);
  for(const [j,p] of (a.tenProtect??[]).entries()){
    lines.push('保牌 '+(j+1)+' · '+p.card+'　'+(p.lost??[p]).map(x=>x.target+' '+x.layers+' 层').join('、'));
  }
  for(const move of a.moves??[]){
    if(!Array.isArray(move)){
      lines.push(move.name+' → '+move.row+','+move.col+(arrows[move.dir]??''));
      continue;
    }
    const [name,from,to,dir,out]=move;
    lines.push(name+' '+(from===to?'':action(from)+' → ')+to+(arrows[dir]??'')+(out?'（换下 '+out+'）':''));
  }
  return lines;
}

function frames(q){
  return q.alternative.rounds.map(({round,hp,shop,bonds,before})=>{
    const a=q.actions[round];
    assert.ok(a?.field,'缺少开战站位 '+q.seed+' 第 '+round+' 回合');
    const active=Object.fromEntries(Object.entries(bonds).filter(([n,v])=>stackLevel(n,v)));
    return {round,hp,shop,bonds:active,units:before.units,field:a.field,lines:recorded(a),
      rear:a.court?.full&&a.court.behind==='凛御银灰'?q.alternative.gains?.[round]?.rear?.灵巧??0:0};
  });
}

function collect(load,special){
  const near=special==='near';
  const records=near?load('near/summary').records.toSorted((a,b)=>(b.best?.layers??0)-(a.best?.layers??0)):[];
  const ids=near?{examples:records.map(r=>r.seed)}:load(special?'sargon/groups':'groups');
  const {policy,protect}=special?{policy:{},protect:true}:load('policy');
  const main=near?['examples']:special?['test','replay']:['consecutive','eligible','restricted'];
  const labels=near?{examples:'事后复盘'}:special?{test:'萨尔贡专项新开局',replay:'历史诊断（不计入新开局）'}:{all:'全部新开局',...groups};
  const unavailable=new Map();
  if(special===true){
    for(const k of main)for(const row of load('sargon/'+k+'/summary').rows)unavailable.set(row.seed,row.unavailable);
  }else if(!near){
    ids.all=main.flatMap(k=>ids[k]);
    for(const row of Object.values(load('report-data').groups).flat())unavailable.set(row.seed,row.unavailable);
  }
  const seeds=main.flatMap(k=>ids[k]);
  assert.ok(seeds.length&&seeds.every(Number.isSafeInteger)&&new Set(seeds).size===seeds.length,'独立组种子重复或无效');
  if(ids.noCore&&ids.doubleDraw)assert.deepEqual([...ids.noCore,...ids.doubleDraw].sort(),ids.restricted.slice().sort());
  const policies=Object.keys(branches).map(k=>{
    if(near)return [k,'按可用机会回放'];
    const p=policy[k];
    return [k,k==='protect'?(protect?'启用':'关闭'):p?'分数 > '+p.limit+'　'+(rules[p.rule]??p.rule??''):'关闭'];
  });
  const rows=seeds.map(seed=>{
    const dir=near?'near':special?'sargon/'+(ids.test.includes(seed)?'test':'replay'):'holdout';
    const pair=load(dir+'/'+seed).results;
    const record=records.find(r=>r.seed===seed);
    const choice=record?.best?.plan;
    const {base}=pair,model=near?(choice&&choice!=='base'?pair[choice]:null):special?pair.protect:pair.model;
    const q=model??base;
    assert.equal(base.alternative.seed,seed);
    assert.equal(q.alternative.seed,seed);
    assert.deepEqual(base.alternative.bans,q.alternative.bans);
    const events=Object.entries(q.points.ten).map(([key,{state,plan}])=>{
      assert.ok(Object.hasOwn(branches,key)&&(!plan||plan===key));
      return {key,round:state.round,target:state.target,plan};
    });
    assert.equal(events.filter(e=>e.plan).length,model?1:0,'方案与分支记录不符 '+seed);
    const selected=events.find(e=>e.plan);
    const outcome={base:outcome8(base.alternative),chosen:outcome8(q.alternative)};
    return {seed,tracked:record?.target,bans:q.alternative.bans,unavailable:unavailable.get(seed),events,plan:selected?.plan,target:selected?.target,...outcome,
      regression:!retained(outcome),changed:!isDeepStrictEqual(base.alternative.rounds,q.alternative.rounds),
      a:frames(base),b:model?frames(model):null};
  });
  const sets=Object.fromEntries(Object.entries(labels).filter(([k])=>ids[k]?.length).map(([k,title])=>[k,{title,ids:ids[k]}]));
  return {sets,rows,branches:special===true?{...branches,protect:'保留萨尔贡'}:branches,policies,arrows,names,goal:stackGoal};
}

function render({sets,rows,branches,policies,arrows,names,goal},summary){
  const el=id=>document.getElementById(id);
  const esc=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const table=(id,head,body)=>{
    el(id).innerHTML='<table><thead><tr>'+head.map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+
      body.map(row=>'<tr>'+row.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
  };
  const select=(id,options)=>el(id).replaceChildren(...options.map(([v,t])=>new Option(t,v)));
  const pair=(a,b)=>a+' → '+b;
  const delta=(a,b)=>'<b class="'+(b>a?'good':b<a?'bad':'')+'">'+(b>a?'+':'')+(b-a)+'</b>';
  const count=(list,f)=>list.filter(f).length;
  const high=o=>o.hidden&&o.high.length>0;
  const court=o=>o.hidden&&o.effective>0&&o.skill===goal.cap;
  const result=o=>o.hidden?'双通':o.win?'仅主线':'未通关';
  const cap=v=>v==null?'—':v>goal.highAbove?'<b class="good">'+v+'</b>':v;
  const stats=[['主线','wins'],['双通','hidden'],['高层双通','doubleHigh'],['多项高层双通','multi'],
    ['高层种类','kinds'],['满层双通','capped'],['四合院有效','formed'],['四合院高层','courtHigh'],['四合院 999','courtCap']];
  const filters={
    '全部表现':()=>true,'实际改选':r=>r.plan,'回合结果不同':r=>r.changed,'出现退步':r=>r.regression,
    '新增双通':r=>!r.base.hidden&&r.chosen.hidden,
    '丢失双通':r=>r.base.hidden&&!r.chosen.hidden,'高层双通':r=>high(r.chosen),
    '新增高层双通':r=>!high(r.base)&&high(r.chosen),'丢失高层双通':r=>high(r.base)&&!high(r.chosen),
    '多项高层双通':r=>r.chosen.hidden&&r.chosen.high.length>1,'四合院 999 双通':r=>court(r.chosen),
    '丢失四合院 999':r=>court(r.base)&&!court(r.chosen),'本轮未双通':r=>!r.chosen.hidden
  };
  for(const n of names){
    const hits=o=>o.hidden&&o.high.includes(n);
    filters[n+'高层双通']=r=>hits(r.chosen);
    filters[n+'新增高层双通']=r=>hits(r.chosen)&&!hits(r.base);
    filters[n+'丢失高层双通']=r=>!hits(r.chosen)&&hits(r.base);
    filters[n+'层数增加']=r=>(r.chosen.bonds[n]??0)>(r.base.bonds[n]??0);
    filters[n+'层数减少']=r=>(r.chosen.bonds[n]??0)<(r.base.bonds[n]??0);
  }
  const setsWithRows=Object.entries(sets).map(([k,{title,ids}])=>{
    const seeds=new Set(ids);
    return [k,title,rows.filter(r=>seeds.has(r.seed))];
  });
  table('overview',['分组','对局','改选','双通','高层双通','四合院 999',...names],setsWithRows.map(([,title,list])=>{
    const a=summary(list,'base'),b=summary(list,'chosen');
    return [title,list.length,count(list,r=>r.plan),pair(a.hidden,b.hidden),pair(a.doubleHigh,b.doubleHigh),pair(a.courtCap,b.courtCap),
      ...names.map(n=>pair(a.counts[n]??0,b.counts[n]??0))];
  }));
  el('policy').textContent=policies.map(([key,p])=>branches[key]+'　'+p).join('\n');
  select('group',setsWithRows.map(([k,title,list])=>[k,title+' · '+list.length]));
  select('branch',[['','全部方案'],['-','沿用第八轮'],...Object.entries(branches)]);
  select('filter',Object.keys(filters).map(n=>[n,n]));
  select('ban',[['','不限禁用'],...[...new Set(rows.flatMap(r=>r.bans))].sort().map(n=>[n,n])]);
  let current=[],index=0;

  function totals(){
    const a=summary(current,'base'),b=summary(current,'chosen');
    table('totals',['策略',...stats.map(([name])=>name)],[
      ['第八轮',...stats.map(([,k])=>a[k])],['第十轮',...stats.map(([,k])=>b[k])],
      ['变化',...stats.map(([,k])=>delta(a[k],b[k]))]]);
    el('court').textContent='双通局四合院累计有效回合 '+pair(a.effective,b.effective)+'，身后灵巧实加 '+pair(a.rear,b.rear)+
      '，各局最长连加回合之和 '+pair(a.streak,b.streak)+'。';
    const same=current.filter(r=>r.base.hidden&&r.chosen.hidden);
    el('paired').textContent='均层对照只计两版均双通的 '+same.length+' 局，未生效按 0 层计。其他列按各版双通局分别统计。';
    const keys=new Set([...names,...Object.keys(a.counts),...Object.keys(b.counts)]);
    table('special',['盟约','高层双通','净增','新增','丢失','≥200 层局数','≥400 层局数','峰值','总层数','配对均层'],[...keys].map(n=>{
      const hit=o=>o.hidden&&o.high.includes(n),x=a.counts[n]??0,y=b.counts[n]??0;
      const values=['base','chosen'].map(k=>current.filter(r=>r[k].hidden).map(r=>r[k].bonds[n]??0));
      const compare=f=>pair(...values.map(f));
      const sum=v=>v.reduce((s,d)=>s+d,0);
      return [esc(n),pair(x,y),delta(x,y),count(current,r=>!hit(r.base)&&hit(r.chosen)),
        count(current,r=>hit(r.base)&&!hit(r.chosen)),compare(v=>count(v,s=>s>=goal.lowBelow)),
        compare(v=>count(v,s=>s>=400)),compare(v=>Math.max(0,...v)),compare(sum),same.length?
        pair(...['base','chosen'].map(k=>(sum(same.map(r=>r[k].bonds[n]??0))/same.length).toFixed(1))):'—'];
    }));
  }

  function inspect(i){
    index=(i+current.length)%current.length;
    const r=current[index],a=r.a,b=r.b??a;
    el('seed').value=String(r.seed);
    el('position').textContent=(index+1)+' / '+current.length;
    el('route').textContent=(branches[r.plan]??'沿用第八轮')+(r.target?' · '+r.target:'')+'　禁用栏 '+(r.bans.join('、')||'无')+
      (r.unavailable?'　实际不可用 '+(r.unavailable.join('、')||'无'):'');
    el('events').textContent=r.events.map(e=>'第 '+e.round+' 回合 '+branches[e.key]+' · '+e.target+(e.plan?'（选用）':'（未选）')).join('，')||'未触发候选方案';
    table('game',['策略','通关','高层盟约','最高','次高','四合院有效轮','最长连加','身后实加','灵巧',...names],
      [['第八轮',r.base],['第十轮',r.chosen]].map(([label,o])=>[label,result(o),esc(o.high.join('、')||'—'),cap(o.peak),cap(o.second),
        o.effective,o.streak,o.rear,cap(o.skill),...names.map(n=>cap(o.bonds[n]))]));
    const keys=new Set([r.tracked,r.target,...r.chosen.high,...r.base.high,...names,'灵巧',...[...a,...b].flatMap(f=>Object.keys(f.bonds))].filter(Boolean));
    select('bond',[...keys].map(n=>[n,n]));
    function rounds(){
      const key=el('bond').value;
      const show=f=>{
        if(!f)return ['已出局','—','—','—'];
        const roster=f.field.map(([n,cell,dir])=>esc(n)+' '+esc(cell)+(arrows[dir]??''));
        const cards='<details><summary>'+f.field.length+' 人 · 查看</summary>'+esc(f.units.join('、'))+'<hr>'+roster.join('<br>')+'</details>';
        return [cap(f.bonds[key]),f.hp+' / '+f.shop,cards,f.lines.map(esc).join('<br>')||'—'];
      };
      table('rounds',['回合','策略',esc(key),'生命 / 本','开战卡牌与站位','记录动作','身后实加'],
        Array.from({length:Math.max(a.length,b.length)},(_,j)=>[['第八轮',a[j]],['第十轮',b[j]]].map(([label,f])=>
          [j+1,label,...show(f),f?.rear??'—'])).flat());
    }
    el('bond').onchange=rounds;
    rounds();
  }
  function update(){
    const pool=setsWithRows.find(([k])=>k===el('group').value)[2],plan=el('branch').value,ban=el('ban').value;
    const old=current[index]?.seed;
    current=pool.filter(r=>(!plan||(r.plan??'-')===plan)&&(!ban||r.bans.includes(ban))&&
      filters[el('filter').value](r)&&String(r.seed).includes(el('search').value.trim()));
    el('status').textContent=current.length+' / '+pool.length+' 局，实际改选 '+count(current,r=>r.plan)+
      ' 局，回合结果不同 '+count(current,r=>r.changed)+' 局，退步 '+count(current,r=>r.regression)+' 局';
    el('content').hidden=!current.length;
    el('none').hidden=!!current.length;
    if(!current.length)return;
    totals();
    select('seed',current.map(r=>[String(r.seed),r.seed+' · '+result(r.chosen)+' · '+(branches[r.plan]??'沿用第八轮')]));
    const next=current.find(r=>r.seed===old)??current.find(r=>r.plan)??current[0];
    inspect(current.indexOf(next));
  }
  for(const id of ['branch','group','ban','filter'])el(id).onchange=update;
  el('search').oninput=update;
  el('reset').onclick=()=>{
    for(const id of ['branch','ban','filter'])el(id).selectedIndex=0;
    el('search').value='';
    update();
  };
  el('seed').onchange=()=>inspect(el('seed').selectedIndex);
  el('prev').onclick=()=>inspect(index-1);
  el('next').onclick=()=>inspect(index+1);
  update();
}

export function tenReport(load=get,special=false){
  const data=JSON.stringify(collect(load,special)).replaceAll('<','\\u003c');
  return `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>卫戍协议 · 第十轮同种子复盘</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f5f2;color:#1c302e;font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:1280px;padding:28px;margin:auto}section{background:#fff;border:1px solid #dbe5df;margin-top:18px;border-radius:12px;padding:20px}
h1,h2,p{margin:0 0 12px}h1{font-size:clamp(24px,4vw,33px)}h2{font-size:19px}small,p,label{color:#4e6461}
.row{display:flex;align-items:center;flex-wrap:wrap;gap:10px}button,input,select{max-width:100%;font:inherit;color:inherit;background:white;border:1px solid #bbcec8;padding:6px 10px;border-radius:6px}
input{width:9em}button,select,summary{cursor:pointer}summary,button,.good,#status{color:#006d5c}.bad{color:#b34424}
.scroll{overflow:auto;margin:10px 0}table{width:100%;border-collapse:collapse;text-align:right;white-space:nowrap}
th,td{padding:9px;border-bottom:1px solid #e4eae6}th{font-size:13px;color:#50635f;font-weight:500}tr>:first-child{text-align:left}
#overview tr:nth-child(n+4) td:first-child{padding-left:28px}#rounds td{vertical-align:top}#rounds td:nth-child(5),#rounds td:nth-child(6){white-space:normal;min-width:11em;text-align:left}
#rounds tr:nth-child(even),#totals tbody tr:nth-child(2),#game tbody tr:nth-child(2){background:#edf7f3}#policy{white-space:pre-line}
@media(max-width:680px){main,section{padding:12px}.row{gap:6px}table{font-size:14px}label{max-width:100%}}
</style></head><body><main>
<p>卫戍协议　/　第十轮　/　同种子测试</p><h1>${special==='near'?'接近 500 层的事后复盘 · 不计入测试成绩':special?'萨尔贡后期保牌专项':'聚合、助力与萨尔贡叠层复盘'}</h1>
<p>基线锁定第八轮。所有箭头按同一种子从第八轮指向第十轮。主线与隐藏关均通过记为双通。低层为 0–199 层，中层为 200–500 层，高层为 501–999 层。</p>
<section><h2>分组成绩</h2><div id="overview" class="scroll"></div>
<p>右侧三列为各盟约高层双通局数。附属盟约列入禁用栏后仍可能由其他入池干员激活。</p>
<p>${special==='near'?'根据已知结算结果选出 31 局。每局展示第八轮和看过结果后选出的最高目标层数方案，要求双通并保留原有高层和满层。此处的第十轮代表事后挑选，不代表模型可以提前判断。':special?'仅对照第八轮与萨尔贡保牌。第 13 至 15 回合生命至少 10、萨尔贡达到 200 层且撤卖会令其失效时才改选。新开局要求莱塔尼亚不可用、精准在禁用栏且萨尔贡可用。历史诊断单独列出。':'全部新开局含连续、四人同池和禁用压力三组。四人同池指佩佩、凛御银灰、阿米娅和 Mon3tr 均可入池。禁用压力组至少缺一人，最后两行为该组子集。关底保牌仅在第 15 回合撤卖会使已有高层失效时触发。'}</p>
<details><summary>查看本轮策略开关和阈值</summary><p id="policy"></p></details></section>
<section><div class="row">
<label>分组 <select id="group"></select></label><label>实际方案 <select id="branch"></select></label>
<label>禁用栏 <select id="ban"></select></label><label>表现 <select id="filter"></select></label>
<label>种子 <input id="search" type="search" inputmode="numeric"></label><button id="reset">重置筛选</button>
<span id="status" role="status"></span></div>
<small>退步指丢失主线通关、双通，或原双通局中失去任一高层、满层或四合院灵巧高层。</small></section>
<p id="none" hidden>没有符合条件的对局，可重置筛选。</p>
<div id="content"><section><h2>筛选范围内的通关与叠层</h2><div id="totals" class="scroll"></div>
<p id="court"></p><small>高层、满层及四合院统计均要求双通。多项高层至少两条达标。四合院有效要求四人齐备，凛御银灰位于佩佩身后且身后灵巧实际增加。四合院 999 还要求终局灵巧满层。</small></section>
<section><h2>各盟约变化</h2><div id="special" class="scroll"></div>
<small>新增和丢失均以高层双通为准。<span id="paired"></span></small></section>
<section><h2>逐局复盘</h2><div class="row"><button id="prev">上一局</button><select id="seed" aria-label="选择对局"></select>
<button id="next">下一局</button><span id="position"></span><strong id="route"></strong></div><p id="events"></p>
<div id="game" class="scroll"></div><div class="row"><h2>逐回合对照</h2><label>追踪盟约 <select id="bond"></select></label></div>
<small>生命、本数与层数取回合结算，横线表示未生效或无记录。展开卡牌查看开战阵容、行列坐标和朝向。★ 表示精锐。动作仅显示存档中记录的调整，一次保牌可涉及多条盟约。</small>
<div id="rounds" class="scroll"></div></section></div></main>
<script>(${render.toString()})(${data},${summarize.toString()})</script></body></html>`;
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
  const file=new URL('../runs/bond-training/court-10/report.html',import.meta.url);
  writeFileSync(file,tenReport());
  const extra=new URL('sargon/report.html',file);
  writeFileSync(extra,tenReport(get,true));
  const near=new URL('near/report.html',file);
  writeFileSync(near,tenReport(get,'near'));
  console.log('已生成第十轮离线复盘',file.href,extra.href,near.href);
}
