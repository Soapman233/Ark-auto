// Run `node tools/nine-report.mjs` to generate the standalone paired replay.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {stackGoal,stackLevel} from '../web/bond-levels.js';

const labels={consecutive:'连续开局',eligible:'四人同池',restricted:'禁用压力',valid:'历史选型',train:'历史训练'};
const notes={
  consecutive:'按连续种子取样，保留所有结果。',
  eligible:'佩佩、凛御银灰、阿米娅和 Mon3tr 均能入池，单独统计。',
  restricted:'四人至少缺一人。另须符合以下任一条件，精准与奥术同列禁用，或莱塔尼亚不可用。',
  valid:'历史样本用于选择策略。请另看新开局成绩。',
  train:'历史样本用于拟合模型。请另看新开局成绩。'
};

function validateOutcome(o,seed){
  assert.ok(o&&o.bonds&&Array.isArray(o.high),'缺少终局盟约 '+seed);
  const active=Object.entries(o.bonds);
  for(const [,v] of active)assert.ok(Number.isInteger(v)&&v>=0&&v<=stackGoal.cap,'无效层数 '+seed);
  const stackable=active.filter(([n,v])=>stackLevel(n,v));
  const high=stackable.filter(([,v])=>v>stackGoal.highAbove).map(([n])=>n);
  assert.deepEqual([...o.high].sort(),high.sort(),'高层明细与终局不符 '+seed);
  const layers=stackable.map(([,v])=>v).sort((a,b)=>b-a);
  assert.equal(o.peak,layers[0]??0,'最高层数与终局不符 '+seed);
  assert.equal(o.second,layers[1]??0,'次高层数与终局不符 '+seed);
  assert.equal(o.skill,o.bonds.灵巧??0,'灵巧层数与终局不符 '+seed);
  assert.ok([o.win,o.hidden].every(v=>typeof v==='boolean')&&(!o.hidden||o.win),'通关记录不符 '+seed);
  assert.ok([o.effective,o.streak,o.rear].every(v=>Number.isInteger(v)&&v>=0)&&o.streak<=o.effective,'四合院记录不符 '+seed);
}

// Limit fields carried into the static page. There is no need to load neural
// weights or to initialize the game engine to inspect saved outcomes.
function prepare(groups){
  const data={},seen=new Set(),names=new Set();
  const list=a=>Array.isArray(a)&&a.every(v=>typeof v==='string');
  for(const key of Object.keys(groups))assert.ok(Object.hasOwn(labels,key),'未知分组 '+key);
  for(const key of Object.keys(labels)){
    const rows=groups[key]??[];
    assert.ok(Array.isArray(rows),'无效分组 '+key);
    if(!rows.length)continue;
    data[key]=rows.map(({seed,bans,unavailable,split,target,plan,base,chosen})=>{
      assert.ok(Number.isSafeInteger(seed)&&!seen.has(seed),'开局重复或种子无效 '+seed);
      seen.add(seed);
      assert.equal(split,key==='train'||key==='valid'?key:'test','样本用途不匹配 '+seed);
      assert.ok(list(bans)&&(unavailable==null||list(unavailable)),'禁用记录无效 '+seed);
      assert.ok([target,plan].every(v=>v==null||typeof v==='string'),'目标或方案无效 '+seed);
      if(target&&stackLevel(target,0))names.add(target);
      function compact(o){
        validateOutcome(o,seed);
        const {win,hidden,high,peak,second,skill,effective,rear,streak,elite}=o;
        const bonds=Object.fromEntries(Object.entries(o.bonds).filter(([n,v])=>stackLevel(n,v)));
        for(const n of Object.keys(bonds))names.add(n);
        return {win,hidden,bonds,high,peak,second,skill,effective,rear,streak,elite};
      }
      return {seed,bans,unavailable,target,plan,base:compact(base),chosen:compact(chosen)};
    });
  }
  assert.ok(seen.size,'没有可供复盘的对局');
  return {groups:data,labels,notes,names:[...names],goal:stackGoal};
}

function draw({groups,labels,notes,names,goal,timelines}){
  const $=id=>document.getElementById(id);
  const safe=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const unique=items=>[...new Set(items)].sort((a,b)=>a.localeCompare(b,'zh-CN'));
  const count=(rows,test)=>rows.filter(test).length;
  const sum=xs=>xs.reduce((a,b)=>a+b,0);
  const both=o=>o.win&&o.hidden;
  const high=o=>both(o)&&o.high.length>0;
  const multi=o=>both(o)&&o.high.length>1;
  const different=n=>n!=='精准'&&n!=='灵巧';
  const other=o=>both(o)&&o.high.some(different);
  const onlyOther=o=>high(o)&&o.high.every(different);
  const court=o=>both(o)&&o.effective>0;
  const full=o=>court(o)&&o.skill===goal.cap;
  const result=o=>both(o)?'双通':o.win?'仅主线':'未通关';
  const routes=[['base','第八轮'],['chosen','第九轮']];
  const stage=v=>v===goal.cap?'满层':v>goal.highAbove?'高层':v>=goal.lowBelow?'中层':'低层';
  const layers=v=>v==null?'—':'<span class="'+(v>goal.highAbove?'high':'')+'">'+v+' · '+stage(v)+'</span>';
  const delta=(a,b)=>'<span class="'+(b>a?'up':b<a?'down':'same')+'">'+(b>a?'+':'')+(b-a)+'</span>';
  const fromTo=(a,b)=>a+' → '+b;
  const metrics=[
    ['主线',o=>o.win],['双通',both],['高层双通',high],['其他高层双通',other],
    ['仅其他高层双通',onlyOther],['多项高层双通',multi],['满层双通',o=>both(o)&&o.peak===goal.cap]
  ];
  const filters={
    '全部表现':()=>true,
    '其他高层双通':r=>other(r.chosen),'新增其他高层双通':r=>other(r.chosen)&&!other(r.base),
    '丢失其他高层双通':r=>!other(r.chosen)&&other(r.base),'仅其他高层双通':r=>onlyOther(r.chosen),
    '多项高层双通':r=>multi(r.chosen),'新增多项高层双通':r=>multi(r.chosen)&&!multi(r.base),
    '丢失多项高层双通':r=>!multi(r.chosen)&&multi(r.base),
    '高层双通':r=>high(r.chosen),'新增高层双通':r=>high(r.chosen)&&!high(r.base),
    '丢失高层双通':r=>!high(r.chosen)&&high(r.base),
    '新增双通':r=>both(r.chosen)&&!both(r.base),'丢失双通':r=>!both(r.chosen)&&both(r.base),
    '本轮双通':r=>both(r.chosen),'本轮未双通':r=>!both(r.chosen),
    '目标高层双通':r=>r.target&&both(r.chosen)&&r.chosen.high.includes(r.target),
    '达标盟约与目标不同':r=>r.target&&high(r.chosen)&&!r.chosen.high.includes(r.target),
    '目标层数增加':r=>r.target&&(r.chosen.bonds[r.target]??0)>(r.base.bonds[r.target]??0),
    '目标层数减少':r=>r.target&&(r.chosen.bonds[r.target]??0)<(r.base.bonds[r.target]??0),
    '次高 400–500 层':r=>r.chosen.second>=400&&r.chosen.second<=goal.highAbove,
    '次高层数增加':r=>r.chosen.second>r.base.second,
    '次高层数减少':r=>r.chosen.second<r.base.second,
    '已选新方案':r=>!!r.plan,'精锐佩佩双通':r=>r.chosen.elite&&both(r.chosen),
    '四合院有效':r=>r.chosen.effective>0,'四合院成型双通':r=>court(r.chosen),
    '至少连续两轮实加':r=>r.chosen.streak>=2,'连续实加变长':r=>r.chosen.streak>r.base.streak,
    '四合院灵巧满层双通':r=>full(r.chosen)
  };
  const options=(id,entries)=>$(id).replaceChildren(...entries.map(([v,t])=>new Option(t,v)));
  const choices=(id,values,all,none)=>options(id,[['',all],['-',none],...unique(values.filter(Boolean)).map(v=>[v,v])]);
  const table=(headers,rows)=>'<table><thead><tr>'+headers.map(t=>'<th scope="col">'+t+'</th>').join('')+
    '</tr></thead><tbody>'+rows.map(cells=>'<tr>'+cells.map((c,i)=>i?'<td>'+c+'</td>':'<th scope="row">'+c+'</th>').join('')+'</tr>').join('')+'</tbody></table>';
  let group,pool=[],rows=[],index=0;
  const banned=new Set(),unavailable=new Set();

  function totals(){
    const by=routes.map(([k,label])=>[label,...metrics.map(([,test])=>count(rows,r=>test(r[k])))]);
    by.push(['变化',...metrics.map((_,i)=>delta(by[0][i+1],by[1][i+1]))]);
    $('totals').innerHTML=table(['策略',...metrics.map(([label])=>label)],by);
    $('changes').textContent=['其他高层双通','多项高层双通','双通'].map(k=>
      k+'新增 '+count(rows,filters['新增'+k])+' 局、丢失 '+count(rows,filters['丢失'+k])+' 局').join('。')+'。';
    $('plans').textContent='已选新方案 '+count(rows,filters['已选新方案'])+' 局';
    const courtRows=routes.map(([k,label])=>{
      const active=rows.map(r=>r[k]).filter(court);
      return [label,active.length,sum(active.map(o=>o.effective)),sum(active.map(o=>o.rear)),
        Math.max(0,...active.map(o=>o.streak)),count(active,o=>o.skill>goal.highAbove),count(active,full)];
    });
    $('court').innerHTML=table(['策略','有效局','有效轮','身后实加','最长连加','灵巧高层','灵巧满层'],courtRows);
  }

  function bonds(){
    const pairs=rows.filter(r=>both(r.base)&&both(r.chosen));
    const activeNames=unique(rows.flatMap(r=>[r.target,...Object.keys(r.base.bonds),...Object.keys(r.chosen.bonds)])
      .filter(n=>names.includes(n)));
    const stats=activeNames.map(n=>{
      const hit=o=>both(o)&&o.high.includes(n);
      const a=count(rows,r=>hit(r.base)),b=count(rows,r=>hit(r.chosen));
      const gains=count(rows,r=>!hit(r.base)&&hit(r.chosen)),losses=count(rows,r=>hit(r.base)&&!hit(r.chosen));
      const vals=k=>pairs.map(r=>r[k].bonds[n]??0);
      const from=vals('base'),to=vals('chosen');
      return {n,a,b,gains,losses,from,to};
    }).sort((x,y)=>y.b-x.b||y.a-x.a||sum(y.to)-sum(x.to));
    const hits=stats.filter(s=>s.a+s.b);
    const max=Math.max(1,...hits.flatMap(s=>[s.a,s.b]));
    const bar=n=>'<i style="width:'+100*n/max+'%"></i>';
    $('freq').innerHTML=hits.map(({n,a,b})=>'<div class="pair"><b>'+safe(n)+'</b><div aria-hidden="true">'+bar(a)+bar(b)+
      '</div><span>'+a+' → <strong>'+b+'</strong></span>'+delta(a,b)+'</div>').join('')||'<p>当前范围内没有高层双通。</p>';
    $('legend').textContent=fromTo(count(hits,s=>s.a),count(hits,s=>s.b))+' 种';
    $('sample').textContent='两版都双通 '+pairs.length+' 局';
    const compare=(a,b,f)=>pairs.length?fromTo(f(a),f(b)):'—';
    const mean=vs=>(sum(vs)/vs.length).toFixed(1);
    const mid=vs=>count(vs,v=>v>=goal.lowBelow);
    const peak=vs=>Math.max(...vs);
    const lines=stats.map(({n,a,b,gains,losses,from,to})=>[
      safe(n),fromTo(a,b),delta(a,b),gains,losses,compare(from,to,mean),compare(from,to,peak),compare(from,to,mid)]);
    $('bonds').innerHTML=lines.length?table(
      ['盟约','高层双通','变化','新增','丢失','平均层数','最高层数','≥200 局数'],lines):'<p>当前范围内没有可叠层盟约。</p>';
  }

  function targetStats(){
    const targets=unique(rows.map(r=>r.target).filter(Boolean));
    $('byTarget').hidden=!targets.length;
    if(!targets.length)return;
    const body=targets.map(n=>{
      const subset=rows.filter(r=>r.target===n);
      const compare=test=>fromTo(...routes.map(([k])=>count(subset,r=>test(r[k]))));
      return [safe(n),subset.length,count(subset,r=>r.plan),compare(both),
        compare(o=>both(o)&&o.bonds[n]>=goal.lowBelow),compare(o=>both(o)&&o.high.includes(n))];
    }).sort((x,y)=>y[1]-x[1]);
    $('targets').innerHTML=table(['目标','开局','选用','双通','≥200 层','>500 层'],body);
  }

  const plans={relay:'叠层支援',engine:'补关键牌与转阵',early:'补三人核心',commit:'保护叠层手',core:'持续保阵',keep:'关底保牌'};
  const planName=p=>Object.hasOwn(plans,p)?plans[p]+' · '+p:p||'沿用第八轮';
  function showRounds(r){
    const pair=timelines[r.seed];
    $('rounds').hidden=!pair;
    if(!pair)return;
    const a=pair[0],b=pair[1]??a;
    const all=unique([...a,...b].flatMap(f=>Object.keys(f.bonds)));
    const main=all.sort((n,m)=>Number(m===r.target)-Number(n===r.target)||
      (r.chosen.bonds[m]??0)-(r.chosen.bonds[n]??0));
    options('track',main.map(n=>[n,n]));
    const update=()=>{
      const key=$('track').value;
      const cells=Array.from({length:Math.max(a.length,b.length)},(_,i)=>{
        const p=a[i],q=b[i];
        const z=f=>f==null?'已出局':layers(f.bonds[key]);
        const roster=(f,title)=>f?'<details><summary>'+title+' · '+f.field.length+' 人</summary>'+
          '<div class="lineup">'+f.field.map(([unit,cell,dir])=>safe(unit)+' '+safe(cell)+
          ({UP:'↑',DOWN:'↓',LEFT:'←',RIGHT:'→'}[dir]??'')).join('<br>')+'</div></details>':'—';
        const tag=f=>f?f.hp+' / '+f.shop:'—';
        return [i+1,z(p),z(q),tag(p),tag(q),roster(p,'原阵容'),roster(q,'本轮阵容'),
          safe(q?.action||'—')];
      });
      $('pace').innerHTML=table(['回合','第八轮','第九轮','原生命 / 本','本轮生命 / 本','第八轮站位','第九轮站位','第九轮改选'],cells);
    };
    $('track').onchange=update;update();
  }
  function inspect(i){
    if(!rows.length)return;
    index=(i+rows.length)%rows.length;
    const r=rows[index];
    $('seed').value=String(r.seed);
    showRounds(r);
    $('position').textContent=(index+1)+' / '+rows.length;
    $('route').textContent='种子 '+r.seed+'　'+planName(r.plan)+(r.target?'　目标 '+r.target:'');
    $('bans').textContent='禁用栏　'+(r.bans.join('、')||'无');
    $('missing').textContent='实际不可用　'+(r.unavailable==null?'未记录':r.unavailable.join('、')||'无');
    $('single').innerHTML=table(['策略','结算','实际高层','目标层数','单项最高','次高','灵巧','精锐佩佩','有效轮','最长连加','身后实加'],
      routes.map(([k,label])=>{
        const o=r[k];
        return [label,result(o),safe(o.high.join('、')||'—'),r.target?layers(o.bonds[r.target]):'—',layers(o.peak),o.second,
          o.skill,o.elite?'已登场':'未登场',o.effective,o.streak,o.rear];
      }));
    const list=unique([...Object.keys(r.chosen.bonds),...Object.keys(r.base.bonds),...(r.target?[r.target]:[])])
      .sort((x,y)=>Number(y===r.target)-Number(x===r.target)||(r.chosen.bonds[y]??0)-(r.chosen.bonds[x]??0));
    $('levels').innerHTML=table(['终局盟约','第八轮','第九轮','层数变化'],list.map(n=>{
      const a=r.base.bonds[n],b=r.chosen.bonds[n];
      return [safe(n)+(n===r.target?' · 目标':''),layers(a),layers(b),delta(a??0,b??0)];
    }));
  }

  function apply(){
    const match=filters[$('outcome').value],target=$('target').value,actual=$('actual').value,plan=$('plan').value;
    const find=$('find').value.trim(),prev=rows[index]?.seed;
    $('restrictions').textContent=banned.size?[...banned].join('、'):'不限禁用';
    $('locked').textContent=unavailable.size?[...unavailable].join('、'):'不限可用性';
    const equals=(value,option)=>!option||(option==='-'?!value:value===option);
    rows=pool.filter(r=>[...banned].every(n=>r.bans.includes(n))&&
      [...unavailable].every(n=>r.unavailable?.includes(n))&&equals(r.target,target)&&equals(r.plan,plan)&&
      (!actual||(actual==='-'?!r.chosen.high.length:r.chosen.high.includes(actual)))&&match(r)&&String(r.seed).includes(find));
    $('hit').textContent=rows.length+' / '+pool.length+' 局';
    $('result').hidden=!rows.length;
    $('none').hidden=!!rows.length;
    options('seed',rows.map(r=>[String(r.seed),r.seed+' · '+result(r.chosen)+' · '+r.chosen.peak+' 层']));
    if(!rows.length)return;
    totals();
    bonds();
    targetStats();
    const first=[r=>r.seed===prev,filters['新增其他高层双通'],filters['新增多项高层双通'],
      filters['新增双通'],filters['新增高层双通'],filters['目标层数增加'],filters['连续实加变长'],r=>r.plan,r=>high(r.chosen)]
      .map(f=>rows.findIndex(f)).find(i=>i>=0);
    inspect(first??0);
  }

  function checkboxes(id,values,set){
    set.clear();
    $(id).replaceChildren(...unique(values).map(n=>{
      const label=document.createElement('label'),box=document.createElement('input');
      box.type='checkbox';box.onchange=()=>{if(box.checked)set.add(n);else set.delete(n);apply();};
      label.append(box,document.createTextNode(n));return label;
    }));
  }
  function reset(){
    rows=[];
    pool=groups[group];
    $('find').value='';
    $('outcome').value='全部表现';
    $('banPanel').open=$('lockPanel').open=false;
    checkboxes('banOptions',pool.flatMap(r=>r.bans),banned);
    checkboxes('lockOptions',pool.flatMap(r=>r.unavailable??[]),unavailable);
    $('lockGroup').hidden=!pool.some(r=>r.unavailable?.length);
    choices('target',pool.map(r=>r.target),'全部目标','无目标');
    choices('actual',pool.flatMap(r=>r.chosen.high),'全部结果','无高层');
    options('plan',[['','全部方案'],['-','沿用第八轮'],...unique(pool.map(r=>r.plan).filter(Boolean)).map(v=>[v,planName(v)])]);
    $('scope').textContent=notes[group];
    apply();
  }
  function open(key){
    group=key;
    $('tabs').replaceChildren(...Object.keys(groups).map(k=>{
      const btn=document.createElement('button');
      btn.textContent=labels[k]+' · '+groups[k].length;
      btn.setAttribute('aria-pressed',String(key===k));
      btn.onclick=()=>open(k);
      return btn;
    }));
    reset();
  }
  options('outcome',Object.keys(filters).map(t=>[t,t]));
  $('target').onchange=$('actual').onchange=$('outcome').onchange=$('plan').onchange=$('find').oninput=apply;
  $('reset').onclick=reset;
  $('seed').onchange=()=>inspect($('seed').selectedIndex);
  $('prev').onclick=()=>inspect(index-1);
  $('next').onclick=()=>inspect(index+1);
  for(const id of ['banPanel','lockPanel']){
    document.addEventListener('click',e=>{if(!$(id).contains(e.target))$(id).open=false;});
    document.addEventListener('keydown',e=>{if(e.key==='Escape')$(id).open=false;});
  }
  open(Object.keys(groups)[0]);
}

export function nineReport({groups,timelines={}}){
  const data=JSON.stringify({...prepare(groups),timelines}).replaceAll('<','\\u003c');
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>第九轮 · 多阵容与高层盟约复盘</title>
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
#scope{margin:12px 0}.controls{display:grid;grid-template-columns:1.05fr 1.05fr 1fr 1fr 1.25fr 1.5fr .84fr auto;gap:12px;align-items:end}
.controls select,.controls input[type=search]{display:block;width:100%}.controls>*,.panel>*{min-width:0}
.label{display:block;margin-bottom:4px}
details{position:relative}summary{white-space:nowrap;text-overflow:ellipsis;overflow:hidden;list-style-position:inside}
.boxes{position:absolute;z-index:2;top:44px;left:0;width:min(344px,80vw);background:white;border:1px solid var(--line);box-shadow:0 6px 16px #0001;border-radius:8px;display:grid;grid-template-columns:repeat(3,1fr);padding:16px;gap:12px 8px;max-height:42vh;overflow:auto}
.boxes label{cursor:pointer;display:flex;align-items:center;gap:6px;white-space:nowrap}
section{padding:24px;margin-top:16px;background:var(--paper);border-radius:12px}
.heading{margin-bottom:12px}.heading strong{font-size:17px;color:var(--teal)}
.scroll{overflow-x:auto}.scroll tr>:first-child{position:sticky;left:0;background:white;padding-right:10px}table{width:100%;border-collapse:collapse;text-align:right;white-space:nowrap}
td,th{padding:8px;border-bottom:1px solid var(--line);font-weight:450}thead th{color:var(--muted);font-size:12px}
tr>:first-child{text-align:left;padding-left:0}tr>:last-child{padding-right:0}tbody tr:last-child>*{border-bottom:0}
.compare tbody tr:nth-child(2)>*{color:var(--teal);font-weight:650}
.up,.high{color:var(--teal);font-weight:650}.down{color:#a34222;font-weight:650}.same{color:var(--muted)}
.panel{display:grid;grid-template-columns:1fr 1fr;gap:16px}.pair{display:grid;grid-template-columns:6em 1fr 6em 3em;align-items:center;gap:8px;margin:12px 0}
.pair b{font-weight:500}.pair span{text-align:right}.pair i{display:block;height:6px;background:#bfc3c2;border-radius:4px}.pair i+i{margin-top:4px;background:var(--teal)}.pair strong{color:var(--teal)}
#route{margin:16px 0 4px}#missing{margin-bottom:12px}#levels{margin-top:12px}#position{min-width:60px;text-align:right;color:var(--muted)}
#none{padding:32px;text-align:center}footer{margin-top:16px}#changes{margin-bottom:8px}
@media(max-width:1100px){.controls{grid-template-columns:repeat(4,minmax(0,1fr))}.panel{grid-template-columns:1fr;gap:0}}
@media(max-width:640px){main{padding:16px}section{padding:16px}nav{display:grid;grid-template-columns:1fr 1fr;gap:4px 12px}nav button{text-align:left}.controls{grid-template-columns:1fr 1fr;gap:8px}.boxes{padding:12px;grid-template-columns:1fr 1fr}.pair{grid-template-columns:5em 1fr 5em 2.5em;gap:4px}#lockOptions{right:0;left:auto}#seed{max-width:44vw}#position{font-size:12px}}
@media print{body{background:white}main{padding:0}button,.boxes{display:none}nav button[aria-pressed=true]{display:block}.panel{display:block}section{break-inside:avoid;padding:8px 0}.scroll{overflow:visible}td,th{font-size:11px}}
#hit{font-weight:650;color:var(--teal)}#scope{max-width:85%}.boxes:empty::before{content:"本组没有禁用记录";grid-column:1/-1}
#byTarget{margin-bottom:24px}
#rounds{margin-top:24px}#track{min-width:100px}#pace summary{cursor:pointer;color:var(--teal);font-size:13px}
#pace td{vertical-align:top}#pace details{position:static;text-align:left}#pace .lineup{margin-top:8px;line-height:1.8;font-size:13px}
</style>
</head>
<body>
<main>
<header><p>卫戍协议　/　单人规程 20　/　复奏　/　第九轮</p>
<h1>多阵容运营与高层盟约复盘</h1>
<nav id="tabs" aria-label="开局分组"></nav>
<div class="flex spread"><p id="scope"></p><span id="hit" role="status"></span></div></header>
<div class="controls">
<div><span class="label">禁用栏同时包含</span><details id="banPanel"><summary id="restrictions"></summary><div id="banOptions" class="boxes"></div></details></div>
<div id="lockGroup"><span class="label">实际不可用</span><details id="lockPanel"><summary id="locked"></summary><div id="lockOptions" class="boxes"></div></details></div>
<label><span class="label">追叠目标</span><select id="target"></select></label>
<label><span class="label">本轮实际高层</span><select id="actual"></select></label>
<label><span class="label">选用方案</span><select id="plan"></select></label>
<label><span class="label">对局表现</span><select id="outcome"></select></label>
<label><span class="label">查找种子</span><input id="find" type="search" inputmode="numeric" placeholder="输入数字"></label>
<button id="reset">重置筛选</button>
</div>
<small>同一筛选框内勾选多项时须同时满足。禁用栏中的附属盟约仍可能通过其他干员生效。实际不可用按开局卡池记录筛选，实际高层按本轮终局筛选。</small>
<p id="none" hidden role="status">没有符合条件的开局。请更换筛选条件或重置筛选。</p>
<div id="result">
<section><div class="flex spread heading"><h2>同开局对照</h2><p id="plans"></p></div>
<p id="changes"></p><div id="totals" class="scroll compare"></div>
<small>双通须同时通过主线和隐藏关。高层按终局生效且可叠层的单项盟约超过 500 层计算，多项高层至少有两条达标。其他高层指精准和灵巧以外至少一条达标。仅其他高层还要求精准、灵巧都未达标。满层为 999 层。</small></section>
<div class="panel">
<section><div class="flex spread heading"><h2>各盟约高层双通</h2><p id="legend"></p></div>
<div id="freq"></div><small>灰色为第八轮，绿色为第九轮。每项盟约分别统计局数，同局可计入多项。</small></section>
<section>
<div id="byTarget"><h2 class="heading">追叠目标达成情况</h2><div id="targets" class="scroll"></div>
<small>测试组优先记录选用方案的目标，均未选用时记录首个候选目标。历史组按各自阶段独立对照。选用列为实际选择新方案的局数。右侧三列从第八轮指向第九轮，层数只统计双通局中的目标盟约。</small></div>
<h2 class="heading">四合院续层与通关</h2><div id="court" class="scroll compare"></div>
<small>完整四合院中，凛御银灰位于佩佩身后且当轮身后灵巧实际增加，计为有效回合。本表仅汇总双通局。最长连加取单局最高连续有效回合数。</small></section>
</div>
<section><div class="flex spread heading"><h2>逐项盟约对照</h2><p id="sample"></p></div>
<div id="bonds" class="scroll"></div>
<small>箭头从第八轮指向第九轮。高层双通及其变化覆盖全部筛选开局。平均层数、最高层数与至少 200 层的局数只比较两版均双通的开局，未生效按 0 层计。</small>
</section>
<section><div class="flex spread"><h2>逐局复盘</h2>
<div class="flex"><button id="prev">上一局</button><select id="seed" aria-label="选择种子"></select><button id="next">下一局</button><span id="position"></span></div></div>
<h3 id="route"></h3><p id="bans"></p><p id="missing"></p>
<div id="single" class="scroll compare"></div>
<div id="levels" class="scroll"></div><small>精锐佩佩登场指前 12 回合中至少一次以精锐形态出现在开战阵容。横线表示未生效或未指定目标，计算层数变化时未生效计 0。</small>
<div id="rounds" hidden><div class="flex spread"><h3>逐回合运营</h3><label>查看盟约 <select id="track"></select></label></div>
<div id="pace" class="scroll"></div><small>点击阵容看开战站位，数字为行、列，箭头为朝向。层数和生命取回合结算。改选只列本轮明确记录的经济动作，站位可能另有调整。</small></div>
</section></div>
<footer>单盟约 0–199 层为低层，200–500 为中层，501–999 为高层。各组取样条件不同，请分组比较。</footer>
</main>
<script>(${draw.toString()})(${data})</script>
</body></html>`;
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
  const confirm=process.argv[2]==='confirm',transfer=process.argv[2]==='transfer';
  const root=new URL('../runs/bond-training/court-09/'+(transfer?'transfer/':confirm?'confirm/':''),import.meta.url);
  const input=JSON.parse(readFileSync(new URL('report-data.json',root),'utf8'));
  input.timelines={};
  function frames(p){
    return p.alternative.rounds.map(row=>{
      const a=p.actions[row.round],bonds=Object.fromEntries(Object.entries(row.bonds).filter(([n,v])=>stackLevel(n,v)));
      const action=a.openBuy?'补 '+a.openBuy[1]:a.ninePick?(a.ninePick[0]==='keep'?'留 ':'补 ')+a.ninePick[1]:'';
      return {bonds,field:a.field,hp:row.hp,shop:row.shop,action};
    });
  }
  for(const r of Object.values(input.groups).flat().filter(r=>r.split==='test')){
    const {base,model,keep}=JSON.parse(readFileSync(new URL('holdout/'+r.seed+'.json',root),'utf8')).results;
    input.timelines[r.seed]=[frames(base),model||keep?frames(model??keep):null];
  }
  const html=nineReport(input);
  writeFileSync(new URL('report.html',root),confirm?html.replaceAll('第九轮','第九轮保守版'):transfer?html.replaceAll('第九轮','关底保牌版'):html);
  console.log('已生成第九轮离线复盘',Object.keys(labels).map(k=>[k,input.groups[k]?.length??0]));
}
