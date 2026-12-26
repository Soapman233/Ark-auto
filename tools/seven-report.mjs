// Generate an offline report with no dependency on the model or simulator.
import assert from 'node:assert/strict';
import {existsSync,readFileSync,writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {stackGoal,stackLevel} from '../web/bond-levels.js';

const labels={consecutive:'连续开局',eligible:'四人同池',noCore:'缺人且禁莱塔尼亚',doubleDraw:'缺人且精准、奥术同列禁用',court:'历史四合院',variety:'历史多盟约'};
const splits={test:'独立测试',valid:'历史选型',train:'历史训练'};

function check(groups){
  let count=0;
  for(const key of Object.keys(labels)){
    const rows=groups[key]??[];
    assert.ok(Array.isArray(rows),key+' 缺少对局列表');
    const seen=new Set();
    for(const row of rows){
      const {seed,bans,split}=row;
      assert.ok(Number.isSafeInteger(seed)&&!seen.has(seed),key+' 种子重复或无效 '+seed);
      seen.add(seed);
      assert.ok(Object.hasOwn(splits,split)&&Array.isArray(bans));
      for(const out of [row.base,row.chosen]){
        const entries=Object.entries(out.bonds).filter(([n,v])=>stackLevel(n,v));
        const high=entries.filter(([,v])=>v>stackGoal.highAbove).map(([n])=>n);
        assert.deepEqual([...out.high].sort(),high.sort(),seed+' 高层明细与终局不符');
        assert.equal(out.peak,Math.max(0,...entries.map(([,v])=>v)),seed+' 单盟约峰值与终局不符');
        assert.ok([out.win,out.hidden].every(v=>typeof v==='boolean'));
        assert.ok([out.effective,out.rear,out.streak,out.skill].every(v=>Number.isInteger(v)&&v>=0));
        assert.ok(out.streak<=out.effective);
      }
      count++;
    }
  }
  assert.ok(count,'没有可供复盘的对局');
}

function draw({groups,labels,splits,goal}){
  const $=id=>document.getElementById(id);
  const unique=values=>[...new Set(values)].sort((a,b)=>a.localeCompare(b,'zh-CN'));
  const safe=t=>String(t).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const both=o=>o.win&&o.hidden;
  const high=o=>both(o)&&o.high.length>0;
  const multiple=o=>both(o)&&o.high.length>=2;
  const full=o=>both(o)&&o.effective>0&&o.skill===goal.cap;
  const plans={court:{anchor:'保持站位',guard:'保留控制干员',relay:'保留叠层干员与支援'},
    variety:{guard:'保留叠层干员',push:'补上叠层干员'}};
  const route=r=>plans[r.kind]?.[r.plan]??'沿用对照';
  const filters={
    '全部表现':()=>true,'本轮高层双通':r=>high(r.chosen),'本轮多项高层双通':r=>multiple(r.chosen),
    '新增高层双通':r=>high(r.chosen)&&!high(r.base),'丢失高层双通':r=>!high(r.chosen)&&high(r.base),
    '新增双通':r=>both(r.chosen)&&!both(r.base),'丢失双通':r=>!both(r.chosen)&&both(r.base),
    '本轮未双通':r=>!both(r.chosen),'已选新方案':r=>!!r.plan,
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
  const baseline=()=>group==='court'?'成型后对照':'第六轮';
  const routes=()=>[['base',baseline()],['chosen','第七轮']];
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
      ['成型双通',o=>both(o)&&o.effective>0],['连加 ≥2 轮双通',o=>both(o)&&o.streak>=2],['灵巧满层双通¹',full]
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
    $('legend').textContent=baseline()+' '+a.size+' 种  →  第七轮 '+b.size+' 种';
    const court=routes().map(([k,label])=>{
      const chosen=rows.map(r=>r[k]),active=chosen.filter(o=>both(o)&&o.effective>0);
      const sum=field=>active.reduce((s,o)=>s+o[field],0);
      return [label,active.length,sum('effective'),sum('rear'),Math.max(0,...active.map(o=>o.streak)),
        count(active,o=>both(o)&&o.skill>goal.highAbove)];
    });
    $('chain').innerHTML=table(['策略','有效局','有效轮','实加层','最长连加','灵巧高层双通'],court);
    const gains=count(rows,filters['新增高层双通']),losses=count(rows,filters['丢失高层双通']);
    $('changes').textContent='高层双通新增 '+gains+' 局，丢失 '+losses+' 局。共 '+count(rows,r=>!!r.plan)+' 局选用新方案。';
  }

  function inspect(i){
    if(!rows.length)return;
    index=(i+rows.length)%rows.length;
    const r=rows[index];
    $('seed').value=String(r.seed);
    $('position').textContent=(index+1)+' / '+rows.length;
    $('route').textContent='种子 '+r.seed+'　'+route(r)+(r.target?' · 目标'+r.target:'');
    $('bans').textContent='禁用栏　'+(r.bans.join('、')||'无');
    $('single').innerHTML=table(['策略','结算','单项最高','高层盟约','目标层数','灵巧','有效轮','最长连加','身后实加'],
      routes().map(([k,label])=>{
        const o=r[k];
        return [label,status(o),stack(o.peak),safe(o.high.join('、')||'—'),r.target?stack(o.bonds[r.target]):'—',
          o.skill,o.effective,o.streak,o.rear];
      }));
    const names=unique([...Object.keys(r.chosen.bonds),...Object.keys(r.base.bonds)]).sort((a,b)=>
      (r.chosen.bonds[b]??0)-(r.chosen.bonds[a]??0));
    $('levels').innerHTML=table(['终局生效盟约',baseline(),'第七轮','层数变化'],names.map(n=>{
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
    const first=[r=>r.seed===prev,filters['新增高层双通'],filters['连续实加变长'],r=>r.plan,r=>high(r.chosen)]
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
      noCore:'补充压力测试。四人至少缺一人，莱塔尼亚不可用。策略在测试前已锁定。',
      doubleDraw:'补充压力测试。四人至少缺一人，莱塔尼亚可用，精准和奥术同时列在禁用栏。附属盟约仍可生效。',
      court:'两条路线都先追四合院至首次成型，再比较第六轮和第七轮的后续选择。',
      variety:'从历史开局中选取多盟约决策样本。'}[group];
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

export function sevenReport({groups}){
  check(groups);
  const data=JSON.stringify({groups,labels,splits,goal:stackGoal}).replaceAll('<','\\u003c');
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>第七轮 · 多盟约与四合院复盘</title>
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
#scope{margin:12px 0}.controls{display:grid;grid-template-columns:1.05fr 1.3fr 1fr 1fr 1.3fr .9fr auto;gap:12px;align-items:end}
.controls select,.controls input[type=search]{display:block;width:100%}.controls>*,.panel>*{min-width:0}
.label{display:block;margin-bottom:4px}#split:disabled{opacity:1;color:var(--muted)}
details{position:relative}summary{white-space:nowrap;text-overflow:ellipsis;overflow:hidden;list-style-position:inside}
#banOptions{position:absolute;z-index:2;top:44px;left:0;width:min(352px,80vw);background:white;border:1px solid var(--line);box-shadow:0 6px 16px #0001;border-radius:8px;display:grid;grid-template-columns:repeat(3,1fr);padding:16px;gap:12px 8px;max-height:42vh;overflow:auto}
#banOptions label{cursor:pointer;display:flex;align-items:center;gap:6px;white-space:nowrap}
section{padding:24px;margin-top:16px;background:var(--paper);border-radius:12px}
.heading{margin-bottom:12px}.heading strong{font-size:17px;color:var(--teal)}
.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;text-align:right;white-space:nowrap}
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
<header><p>卫戍协议　/　单人规程 20　/　复奏　/　第七轮</p>
<h1>高层盟约与四合院续层</h1>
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
<small>双通须同时通过主线和隐藏关。高层双通至少有一项盟约超过 500 层，多项高层双通至少有两项。¹ 灵巧满层双通还要求四合院有效且灵巧达到 999 层。</small></section>
<div class="panel">
<section><div class="flex spread heading"><h2>各盟约高层双通</h2><p id="legend"></p></div>
<div id="freq"></div><small>灰色为对照，绿色为本轮。每种盟约分别统计局数，同局可计入多种。</small></section>
<section><h2 class="heading">银灰四合院续层</h2><div id="chain" class="scroll compare"></div>
<small>完整四合院中，银灰位于佩佩身后且灵巧实际增加，才计为有效回合。表中只汇总双通局。实加层为这些对局的身后灵巧增量之和。最长连加取单局最高连续有效回合数。</small></section>
</div>
<section><div class="flex spread"><h2>逐局复盘</h2>
<div class="flex"><button id="prev">上一局</button><select id="seed" aria-label="选择种子"></select><button id="next">下一局</button><span id="position"></span></div></div>
<h3 id="route"></h3><p id="bans"></p><div id="single" class="scroll compare"></div>
<div id="levels" class="scroll"></div><small>横线表示终局未生效或未指定目标，计算层数变化时未生效计 0。高低分档只统计可叠层盟约。</small>
</section></div>
<footer>单盟约 0–199 层为低层，200–500 层为中层，501–999 层为高层。禁用栏按开局记录筛选，附属盟约仍可能通过其他可用干员生效。实际高层筛选按终局层数统计，可叠加对局表现条件。</footer>
</main>
<script>(${draw.toString()})(${data})</script>
</body></html>`;
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
  const root=new URL('../runs/bond-training/court-07/',import.meta.url);
  const input=JSON.parse(readFileSync(new URL('report-data.json',root),'utf8'));
  const extra=new URL('stress-data.json',root);
  if(existsSync(extra))Object.assign(input.groups,JSON.parse(readFileSync(extra,'utf8')).groups);
  writeFileSync(new URL('report.html',root),sevenReport(input));
  console.log('已生成第七轮离线复盘',Object.keys(labels).map(k=>[k,input.groups[k]?.length??0]));
}
