// Generate an offline report with no dependency on the model or simulator.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync,existsSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {stackGoal,stackLevel} from '../web/bond-levels.js';

const labels={consecutive:'连续开局',eligible:'四人同池',restricted:'缺人与禁用',extra:'四人同池补测',
  elite:'历史精锐化',escape:'历史保命',side:'历史次高与稀有'};
const uncommon=['聚合','萨尔贡','助力'];
const splits={test:'独立测试',valid:'历史选型',train:'历史训练'};

function check(groups){
  let count=0;
  const testSeeds=new Set(),past=new Set();
  for(const key of Object.keys(labels)){
    const rows=groups[key]??[];
    assert.ok(Array.isArray(rows),key+' 缺少对局列表');
    const seen=new Set();
    for(const row of rows){
      const {seed,bans,split}=row;
      assert.ok(Number.isSafeInteger(seed)&&!seen.has(seed),key+' 种子重复或无效 '+seed);
      seen.add(seed);
      assert.ok(Object.hasOwn(splits,split)&&Array.isArray(bans));
      assert.equal(['consecutive','eligible','restricted','extra'].includes(key),split==='test','样本用途不匹配 '+key);
      if(split==='test'){
        assert.ok(!testSeeds.has(seed),'测试开局重复 '+seed);
        testSeeds.add(seed);
      }else past.add(seed);
      for(const out of [row.base,row.chosen]){
        const entries=Object.entries(out.bonds).filter(([n,v])=>stackLevel(n,v));
        const high=entries.filter(([,v])=>v>stackGoal.highAbove).map(([n])=>n);
        assert.deepEqual([...out.high].sort(),high.sort(),seed+' 高层明细与终局不符');
        assert.equal(out.peak,Math.max(0,...entries.map(([,v])=>v)),seed+' 单盟约峰值与终局不符');
        const values=entries.map(([,v])=>v).sort((a,b)=>b-a);
        assert.equal(out.second,values[1]??0,seed+' 次高层数与终局不符');
        assert.equal(out.rare,Math.max(...uncommon.map(n=>out.bonds[n]??0)),seed+' 稀有盟约与终局不符');
        assert.ok(!out.hidden||out.win);
        assert.ok([out.win,out.hidden,out.elite].every(v=>typeof v==='boolean'));
        assert.ok([out.effective,out.rear,out.streak,out.skill].every(v=>Number.isInteger(v)&&v>=0));
        assert.ok(out.streak<=out.effective);
      }
      count++;
    }
  }
  assert.ok(count,'没有可供复盘的对局');
  for(const seed of testSeeds)assert.ok(!past.has(seed),'测试开局与历史重叠 '+seed);
}

function draw({groups,labels,splits,uncommon,goal}){
  const $=id=>document.getElementById(id);
  const unique=values=>[...new Set(values)].sort((a,b)=>a.localeCompare(b,'zh-CN'));
  const safe=t=>String(t).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const both=o=>o.win&&o.hidden;
  const high=o=>both(o)&&o.high.length>0;
  const multiple=o=>both(o)&&o.high.length>=2;
  const full=o=>both(o)&&o.effective>0&&o.skill===goal.cap;
  const plans={merge:'优先合成佩佩',invest:'提前留佩佩',guard:'保留控制与支援',
    exit:'提前换阵',feed:'支援追叠目标',pair:'兼顾第二条盟约'};
  const selected=r=>String(r.plan??'').split(/[+,、→\s]+/).filter(Boolean);
  const route=r=>selected(r).map(p=>plans[p]??p).join(' → ')||'沿用对照';
  const rareHigh=o=>both(o)&&o.rare>goal.highAbove;
  const filters={
    '全部表现':()=>true,'本轮高层双通':r=>high(r.chosen),'本轮多项高层双通':r=>multiple(r.chosen),
    '新增多项高层双通':r=>multiple(r.chosen)&&!multiple(r.base),
    '丢失多项高层双通':r=>!multiple(r.chosen)&&multiple(r.base),
    '次高层数提升':r=>r.chosen.second>r.base.second,
    '次高层数下降':r=>r.chosen.second<r.base.second,
    '次高 400–500 层':r=>r.chosen.second>=400&&r.chosen.second<=goal.highAbove,
    '佩佩精锐登场':r=>r.chosen.elite,
    '佩佩新增精锐':r=>r.chosen.elite&&!r.base.elite,
    '佩佩失去精锐':r=>!r.chosen.elite&&r.base.elite,
    '精锐佩佩双通':r=>r.chosen.elite&&both(r.chosen),
    '稀有盟约双通且 ≥200 层':r=>both(r.chosen)&&r.chosen.rare>=goal.lowBelow,
    '稀有盟约高层双通':r=>rareHigh(r.chosen),
    '新增稀有高层双通':r=>rareHigh(r.chosen)&&!rareHigh(r.base),
    '稀有盟约峰值提升':r=>r.chosen.rare>r.base.rare,
    '稀有盟约峰值下降':r=>r.chosen.rare<r.base.rare,
    ...Object.fromEntries(uncommon.map(n=>[n+'双通且 ≥200 层',r=>both(r.chosen)&&r.chosen.bonds[n]>=goal.lowBelow])),
    '新增高层双通':r=>high(r.chosen)&&!high(r.base),'丢失高层双通':r=>!high(r.chosen)&&high(r.base),
    '新增双通':r=>both(r.chosen)&&!both(r.base),'丢失双通':r=>!both(r.chosen)&&both(r.base),
    '本轮未双通':r=>!both(r.chosen),'已选新方案':r=>selected(r).length>0,
    ...Object.fromEntries(Object.entries(plans).map(([plan,name])=>[name,r=>selected(r).includes(plan)])),
    '目标超过 500 层':r=>r.target&&r.chosen.high.includes(r.target),
    '本轮四合院有效':r=>r.chosen.effective>0,'至少连续两轮实加':r=>r.chosen.streak>=2,
    '连续实加变长':r=>r.chosen.streak>r.base.streak,'连续实加变短':r=>r.chosen.streak<r.base.streak,
    '四合院灵巧满层双通':r=>full(r.chosen)};
  const options=(id,entries)=>$(id).replaceChildren(...entries.map(([v,t])=>new Option(t,v)));
  const choices=(id,values,all,none)=>options(id,[['',all],[null,none],...unique(values).map(v=>[v,v])]
    .map(([v,t])=>[v??'-',t]));
  const table=(headers,body)=>'<table><thead><tr>'+headers.map(t=>'<th scope="col">'+t+'</th>').join('')+
    '</tr></thead><tbody>'+body.map(cells=>'<tr>'+cells.map((c,i)=>i?'<td>'+c+'</td>':'<th scope="row">'+c+'</th>').join('')+'</tr>').join('')+'</tbody></table>';
  const keyOrder=Object.keys(labels).filter(k=>groups[k]?.length);
  const baseline=()=>['elite','escape'].includes(group)?'第七轮对照':'第七轮';
  const routes=()=>[['base',baseline()],['chosen','第八轮']];
  let group,pool=[],rows=[],index=0;
  const banned=new Set();
  const tier=v=>v===goal.cap?'满层':v>goal.highAbove?'高层':v<goal.lowBelow?'低层':'中层';
  const stack=v=>v==null?'—':'<span class="'+(v>goal.highAbove?'high':'')+'">'+v+' · '+tier(v)+'</span>';
  const status=o=>both(o)?'双通':o.win?'仅主线':'未通关';
  const count=(list,f)=>list.filter(f).length;
  const delta=(a,b)=>'<span class="'+(b>a?'up':b<a?'down':'same')+'">'+(b>a?'+':'')+(b-a)+'</span>';
  function summarize(){
    const metrics=[
      ['主线',o=>o.win],['双通',both],['高层双通',high],['多项高层双通',multiple],
      ['稀有高层双通',rareHigh],['精锐佩佩登场',o=>o.elite],['精锐佩佩双通',o=>o.elite&&both(o)],
      ['成型双通',o=>both(o)&&o.effective>0],['成型满层双通',full]
    ];
    const by=routes().map(([k,label])=>[label,...metrics.map(([,f])=>count(rows,r=>f(r[k])))]);
    by.push(['局数变化',...metrics.map((_,i)=>delta(by[0][i+1],by[1][i+1]))]);
    $('totals').innerHTML=table(['策略',...metrics.map(([t])=>t)],by);
    const freq=k=>{
      const hits=new Map();
      for(const r of rows)if(both(r[k]))for(const n of r[k].high)hits.set(n,(hits.get(n)??0)+1);
      return hits;
    };
    const a=freq('base'),b=freq('chosen');
    const names=unique([...a.keys(),...b.keys()]).map(n=>[n,a.get(n)??0,b.get(n)??0])
      .sort((x,y)=>y[2]-x[2]||y[1]-x[1]);
    const max=Math.max(1,...a.values(),...b.values());
    const bar=n=>'<i style="width:'+100*n/max+'%"></i>';
    $('freq').innerHTML=names.map(([n,x,y])=>'<div class="pair"><b>'+safe(n)+'</b><div aria-hidden="true">'+bar(x)+bar(y)+
      '</div><span>'+x+' → <strong>'+y+'</strong></span>'+delta(x,y)+'</div>').join('')||'<p>暂无高层双通记录。</p>';
    $('legend').textContent=baseline()+' '+a.size+' 种  →  第八轮 '+b.size+' 种';
    const court=routes().map(([k,label])=>{
      const chosen=rows.map(r=>r[k]),active=chosen.filter(o=>both(o)&&o.effective>0);
      const sum=field=>active.reduce((s,o)=>s+o[field],0);
      return [label,active.length,sum('effective'),sum('rear'),Math.max(0,...active.map(o=>o.streak)),
        count(active,o=>both(o)&&o.skill>goal.highAbove)];
    });
    $('chain').innerHTML=table(['策略','有效局','有效轮','实加层','最长连加','灵巧高层双通'],court);
    // Head-to-head layer comparisons use exactly the same cleared seeds.
    const matched=rows.filter(r=>both(r.base)&&both(r.chosen));
    $('sample').textContent='两轮均双通 '+matched.length+' 局';
    const values=(f,k)=>matched.map(r=>f(r[k]));
    const mean=ns=>ns.length?(ns.reduce((a,b)=>a+b,0)/ns.length).toFixed(1):'—';
    const versus=(a,b)=>a+' → '+b;
    const compare=(label,f)=>{
      const a=values(f,'base'),b=values(f,'chosen');
      const above=(ns,limit)=>count(ns,n=>n>=limit);
      const hits=limit=>versus(above(a,limit),above(b,limit));
      return [label,versus(mean(a),mean(b)),versus(Math.max(0,...a),Math.max(0,...b)),
        hits(goal.lowBelow),hits(goal.highAbove+1),
        count(matched,r=>f(r.chosen)>f(r.base)),count(matched,r=>f(r.chosen)<f(r.base))];
    };
    $('secondary').innerHTML=matched.length?table(
      ['盟约','平均层数','最高层数','≥200 局数','>500 局数','提升局数','下降局数'],
      [compare('次高盟约',o=>o.second),compare('稀有最高',o=>o.rare),
        ...uncommon.map(n=>compare(n,o=>o.bonds[n]??0))]):
      '<p>筛选范围内没有两轮都双通的对局。</p>';
    const gains=count(rows,filters['新增高层双通']),losses=count(rows,filters['丢失高层双通']);
    $('changes').textContent='高层双通新增 '+gains+' 局，丢失 '+losses+' 局。多项高层双通新增 '+
      count(rows,filters['新增多项高层双通'])+' 局，丢失 '+count(rows,filters['丢失多项高层双通'])+
      ' 局。共 '+count(rows,filters['已选新方案'])+' 局选用新方案。';
  }

  function inspect(i){
    if(!rows.length)return;
    index=(i+rows.length)%rows.length;
    const r=rows[index];
    $('seed').value=String(r.seed);
    $('position').textContent=(index+1)+' / '+rows.length;
    $('route').textContent='种子 '+r.seed+'　'+route(r)+(r.target?' · 目标'+r.target:'');
    $('bans').textContent='禁用栏　'+(r.bans.join('、')||'无');
    $('single').innerHTML=table(['策略','结算','精锐佩佩','单项最高','次高','稀有最高','高层盟约','目标层数','灵巧','有效轮','最长连加','身后实加'],
      routes().map(([k,label])=>{
        const o=r[k];
        return [label,status(o),o.elite?'已登场':'未登场',stack(o.peak),o.second, o.rare,safe(o.high.join('、')||'—'),r.target?stack(o.bonds[r.target]):'—',
          o.skill,o.effective,o.streak,o.rear];
      }));
    const names=unique([...Object.keys(r.chosen.bonds),...Object.keys(r.base.bonds)]).sort((a,b)=>
      (r.chosen.bonds[b]??0)-(r.chosen.bonds[a]??0));
    $('levels').innerHTML=table(['终局生效盟约',baseline(),'第八轮','层数变化'],names.map(n=>{
      const a=r.base.bonds[n],b=r.chosen.bonds[n];
      return [safe(n)+(n===r.target?' · 目标':''),a??'—',b??'—',delta(a??0,b??0)];
    }));
  }

  function apply(){
    const match=filters[$('outcome').value],target=$('target').value,actual=$('actual').value;
    const find=$('find').value.trim(),prev=rows[index]?.seed;
    $('restrictions').textContent=banned.size?[...banned].join('、'):'不限禁用';
    rows=pool.filter(r=>[...banned].every(n=>r.bans.includes(n))&&(!target||(target==='-'?!r.target:r.target===target))&&
      (!actual||(actual==='-'?!r.chosen.high.length:r.chosen.high.includes(actual)))&&
      match(r)&&String(r.seed).includes(find));
    $('hit').textContent=rows.length+' / '+pool.length+' 局';
    $('result').hidden=!rows.length;
    $('none').hidden=!!rows.length;
    options('seed',rows.map(r=>[String(r.seed),r.seed+' · '+status(r.chosen)+' · '+r.chosen.peak+' 层']));
    if(!rows.length)return;
    summarize();
    const first=[r=>r.seed===prev,filters['新增多项高层双通'],filters['新增高层双通'],
      filters['新增双通'],filters['佩佩新增精锐'],filters['稀有盟约峰值提升'],
      filters['连续实加变长'],r=>r.plan,r=>high(r.chosen)]
      .map(f=>rows.findIndex(f)).find(i=>i>=0);
    inspect(first??0);
  }

  function reset(){
    banned.clear();
    rows=[];
    pool=groups[group].filter(r=>r.split===$('split').value);
    $('find').value='';
    $('outcome').value='全部表现';
    $('banPanel').open=false;
    $('banOptions').replaceChildren(...unique(pool.flatMap(r=>r.bans)).map(n=>{
      const label=document.createElement('label'),box=document.createElement('input');
      box.type='checkbox';box.onchange=()=>{if(box.checked)banned.add(n);else banned.delete(n);apply();};
      label.append(box,document.createTextNode(n));return label;
    }));
    choices('target',pool.map(r=>r.target).filter(Boolean),'全部目标','无目标');
    choices('actual',pool.flatMap(r=>r.chosen.high),'全部结果','无高层');
    const note={consecutive:'保留全部连续开局。',eligible:'只含四名核心都能入池的开局，不能代表随机开局。',
      restricted:'缺人和禁用条件下的测试开局，单独报告。',
      extra:'首批测试后追加的四人同池开局，使用相同的锁定策略，单独统计。',
      elite:'历史追阵中佩佩精锐化的对照样本。部分开局统一先追阵，不能估计自然成型率。',
      escape:'历史四合院成型和低血保命样本。部分开局统一先追阵，不能估计自然成型率。',
      side:'历史次高和稀有盟约样本，按可追叠条件入选。'}[group];
    $('scope').textContent=note+({test:'',valid:'本组参与策略选型。',train:'本组用于模型训练。'})[$('split').value];
    apply();
  }
  function open(key){
    group=key;
    $('tabs').replaceChildren(...keyOrder.map(k=>{
      const btn=document.createElement('button');
      btn.textContent=labels[k]+' · '+groups[k].length;
      btn.setAttribute('aria-pressed',String(key===k));
      btn.onclick=()=>open(k);return btn;
    }));
    const types=Object.entries(splits).filter(([k])=>groups[key].some(r=>r.split===k));
    options('split',types.map(([v,t])=>[v,t+' · '+count(groups[key],r=>r.split===v)]));
    $('split').disabled=types.length===1;
    reset();
  }
  options('outcome',Object.keys(filters).map(t=>[t,t]));
  $('split').onchange=reset;
  $('target').onchange=$('actual').onchange=$('outcome').onchange=$('find').oninput=apply;
  $('reset').onclick=reset;
  $('seed').onchange=()=>inspect($('seed').selectedIndex);
  $('prev').onclick=()=>inspect(index-1);
  $('next').onclick=()=>inspect(index+1);
  document.addEventListener('click',e=>{if(!$('banPanel').contains(e.target))$('banPanel').open=false;});
  document.addEventListener('keydown',e=>{if(e.key==='Escape')$('banPanel').open=false;});
  open(keyOrder[0]);
}

export function eightReport({groups}){
  check(groups);
  const data=JSON.stringify({groups,labels,splits,uncommon,goal:stackGoal}).replaceAll('<','\\u003c');
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>第八轮 · 精锐佩佩与多盟约复盘</title>
<style>
:root{--ink:#212121;--muted:#616161;--teal:#0c655c;--line:#e6e6e6;--paper:#fff}
*{box-sizing:border-box}body{margin:0;background:#f6f6f6;color:var(--ink);font:14px/1.6 Inter,"Segoe UI","MiSans","PingFang SC","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1248px;margin:auto;padding:32px 24px 64px}h1,h2,h3,p{margin:0}h1{font-size:clamp(24px,3vw,34px);line-height:1.35;margin:8px 0 16px;letter-spacing:-.02em}h2{font-size:18px;line-height:1.5}
h3{font-size:16px}p,.label,footer,small{color:var(--muted);font-size:13px}small{display:block;margin-top:12px}
.flex,nav{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.spread{justify-content:space-between}
nav{border-bottom:1px solid #d8d8d8;gap:24px}nav button{padding:8px 0;border:0;border-radius:0;border-bottom:3px solid transparent;background:transparent;color:var(--muted)}
nav button[aria-pressed=true]{border-color:var(--teal);font-weight:650;color:var(--teal)}
button,select,input,summary{font:inherit;color:inherit;background:#fff;border:1px solid #d7d7d7;padding:6px 10px;border-radius:6px;min-width:0;max-width:100%;height:38px}
button,summary,select{cursor:pointer}button:hover,summary:hover,select:hover{color:var(--teal);border-color:var(--teal)}
:focus-visible{outline:2px solid var(--teal);outline-offset:2px}input[type=checkbox]{accent-color:var(--teal);width:16px;height:16px;margin:0}
#scope{margin:12px 0}.controls{display:grid;grid-template-columns:1.05fr 1.25fr 1fr 1fr 1.65fr .8fr auto;gap:12px;align-items:end}
.controls select,.controls input[type=search]{display:block;width:100%}.controls>*,.panel>*{min-width:0}
.label{display:block;margin-bottom:4px}#split:disabled{opacity:1;color:var(--muted)}
details{position:relative}summary{white-space:nowrap;text-overflow:ellipsis;overflow:hidden;list-style-position:inside}
#banOptions{position:absolute;z-index:2;top:44px;left:0;width:min(352px,80vw);background:white;border:1px solid var(--line);box-shadow:0 6px 16px #0001;border-radius:8px;display:grid;grid-template-columns:repeat(3,1fr);padding:16px;gap:12px 8px;max-height:42vh;overflow:auto}
#banOptions label{cursor:pointer;display:flex;align-items:center;gap:6px;white-space:nowrap}
section{padding:24px;margin-top:16px;background:var(--paper);border-radius:12px}
.heading{margin-bottom:12px}.heading strong{font-size:17px;color:var(--teal)}
.scroll{overflow-x:auto}.scroll tr>:first-child{position:sticky;left:0;background:white;padding-right:10px}table{width:100%;border-collapse:collapse;text-align:right;white-space:nowrap}
td,th{padding:8px;border-bottom:1px solid var(--line);font-weight:450}thead th{color:var(--muted);font-size:12px}
tr>:first-child{text-align:left;padding-left:0}tr>:last-child{padding-right:0}tbody tr:last-child>*{border-bottom:0}
.compare tbody tr:nth-child(2)>*{color:var(--teal);font-weight:650}
.up,.high{color:var(--teal);font-weight:650}.down{color:#a34222;font-weight:650}.same{color:var(--muted)}
.panel{display:grid;grid-template-columns:1fr 1fr;gap:16px}.pair{display:grid;grid-template-columns:6em 1fr 6em 3em;align-items:center;gap:8px;margin:12px 0}
.pair b{font-weight:500}.pair span{text-align:right}.pair i{display:block;height:6px;background:#bfc3c2;border-radius:4px}.pair i+i{margin-top:4px;background:var(--teal)}.pair strong{color:var(--teal)}
#route{margin:16px 0 4px}#bans{margin-bottom:12px}#levels{margin-top:12px}#position{min-width:60px;text-align:right;color:var(--muted)}
#none{padding:32px;text-align:center}footer{margin-top:16px}#changes{margin-bottom:8px}
@media(max-width:980px){.controls{grid-template-columns:repeat(4,minmax(0,1fr))}.panel{grid-template-columns:1fr;gap:0}}
@media(max-width:640px){main{padding:16px}section{padding:16px}nav{display:grid;grid-template-columns:1fr 1fr;gap:4px 12px}nav button{text-align:left}.controls{grid-template-columns:1fr 1fr;gap:8px}#banOptions{right:0;left:auto;padding:12px;grid-template-columns:1fr 1fr}.pair{grid-template-columns:5em 1fr 5em 2.5em;gap:4px}#seed{max-width:44vw}#position{font-size:12px}}
@media print{body{background:white}main{padding:0}button,#banOptions{display:none}nav button[aria-pressed=true]{display:block}.panel{display:block}section{break-inside:avoid;padding:8px 0}.scroll{overflow:visible}td,th{font-size:11px}}
</style>
</head>
<body>
<main>
<header><p>卫戍协议　/　单人规程 20　/　复奏　/　第八轮</p>
<h1>佩佩精锐化、四合院保命与多盟约叠层</h1>
<nav id="tabs" aria-label="开局分组"></nav><p id="scope"></p></header>
<div class="controls">
<label><span class="label">样本用途</span><select id="split"></select></label>
<div><span class="label">禁用栏同时包含</span><details id="banPanel"><summary id="restrictions"></summary><div id="banOptions"></div></details></div>
<label><span class="label">追叠目标</span><select id="target"></select></label>
<label><span class="label">本轮实际高层</span><select id="actual"></select></label>
<label><span class="label">对局表现</span><select id="outcome"></select></label>
<label><span class="label">查找种子</span><input id="find" type="search" inputmode="numeric" placeholder="输入数字"></label>
<button id="reset">重置筛选</button>
</div>
<p id="none" hidden role="status">当前条件没有匹配的开局。请更换筛选条件或重置筛选。</p>
<div id="result">
<section><div class="flex spread heading"><h2>同开局对照</h2><strong id="hit" aria-live="polite"></strong></div>
<p id="changes"></p><div id="totals" class="scroll compare"></div>
<small>双通须同时通过主线和隐藏关。高层双通至少有一项盟约超过 500 层，多项高层双通至少有两项。精锐佩佩须在第 1–12 回合至少一次出现在开战阵容。成型满层双通要求四合院有效且灵巧达到 999 层。</small></section>
<section><div class="flex spread heading"><h2>次高与稀有盟约</h2><p id="sample"></p></div>
<div id="secondary" class="scroll"></div>
<small>箭头从第七轮指向第八轮。本表仅对比两轮都双通的同一批开局，未生效按 0 层计。次高取每局第二高的生效可叠层盟约。稀有最高取每局聚合、萨尔贡、助力三者的最高值。</small>
</section>
<div class="panel">
<section><div class="flex spread heading"><h2>各盟约高层双通</h2><p id="legend"></p></div>
<div id="freq"></div><small>灰色为对照，绿色为本轮。每种盟约分别统计局数，同局可计入多种。</small></section>
<section><h2 class="heading">银灰四合院续层</h2><div id="chain" class="scroll compare"></div>
<small>完整四合院中，银灰位于佩佩身后且灵巧实际增加，才计为有效回合。表中只汇总双通局。实加层为这些对局的身后灵巧增量之和。最长连加取单局最高连续有效回合数。</small></section>
</div>
<section><div class="flex spread"><h2>逐局复盘</h2>
<div class="flex"><button id="prev">上一局</button><select id="seed" aria-label="选择种子"></select><button id="next">下一局</button><span id="position"></span></div></div>
<h3 id="route"></h3><p id="bans"></p><div id="single" class="scroll compare"></div>
<div id="levels" class="scroll"></div><small>测试组目标取首次选用的方案，未选时显示最早备选目标。横线表示终局未生效或未指定目标，计算层数变化时未生效计 0。高低分档只统计可叠层盟约。</small>
</section></div>
<footer>单盟约 0–199 层为低层，200–500 层为中层，501–999 层为高层。禁用栏按开局记录筛选，附属盟约仍可能通过其他可用干员生效。实际高层筛选按终局层数统计，可叠加对局表现条件。</footer>
</main>
<script>(${draw.toString()})(${data})</script>
</body></html>`;
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
  const root=new URL('../runs/bond-training/court-08/',import.meta.url);
  const input=JSON.parse(readFileSync(new URL('report-data.json',root),'utf8'));
  const extra=new URL('extra-data.json',root);
  if(existsSync(extra))input.groups.extra=JSON.parse(readFileSync(extra,'utf8')).groups.extra;
  writeFileSync(new URL('report.html',root),eightReport(input));
  console.log('已生成第八轮离线复盘',Object.keys(labels).map(k=>[k,input.groups[k]?.length??0]));
}
