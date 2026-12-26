// node tools/silver-replay.mjs [--id mix-damage-2]
// Build an offline comparison from completed records only. No simulator imports.
import assert from 'node:assert/strict';
import {readFileSync,readdirSync,writeFileSync} from 'node:fs';

const root=new URL('../runs/bond-training/',import.meta.url);
const dir=new URL('court-silver/',root);
const read=url=>JSON.parse(readFileSync(url,'utf8'));
const skill=s=>s.bonds.灵巧??0;
const atEnd=row=>row.rounds.at(-1);
const gained=(g,k)=>g[k].灵巧??0;
const silver=court=>court.full && court.behind==='凛御银灰';
const double=row=>row.win && row.hiddenCleared;
const files=readdirSync(dir).filter(f=>f.endsWith('.json') && f!=='summary.json').sort();
const options=files.map(file=>{
  const d=read(new URL(file,dir));
  assert.equal(file,d.plan.id+'.json');
  assert.equal(d.seed,61335);
  const end=atEnd(d.row);
  const eligible=double(d.row) && Object.entries(d.logs).some(([r,l])=>
    silver(l.court) && gained(d.gains[r],'rear')>0);
  return {d,id:d.plan.id,eligible,score:skill(end),hp:end.hp};
});
// Sort is stable, so an exact tie preserves the filename order above.
const keepsCourt=o=>Number(silver(o.d.logs[atEnd(o.d.row).round].court));
const qualified=options.filter(o=>o.eligible).sort((a,b)=>b.score-a.score || b.hp-a.hp || keepsCourt(b)-keepsCourt(a));
const args=process.argv.slice(2);
if(args[0]==='--id')args.shift();
const forced=args[0]?.replace(/^--id=/,'');
assert.ok(args.length<=1 && (!process.argv[2] || forced),'用法 node tools/silver-replay.mjs [--id 方案名]');
const pick=forced?options.find(o=>o.id===forced):qualified[0];
assert.ok(pick,forced?'找不到指定的方案':'没有满足双通关、完整阵型和银灰身后实加条件的方案');
console.log('所选方案',pick.id,forced?'（指定）':'（自动）');
const chosen=pick.d;
const baseline=read(new URL('guard-01/extra/61335.json',root)).baseline;
const prior=read(new URL('court-02/extra/61335.json',root)).alternative;
const series=[
  {name:'原策略',row:baseline,color:'#526595'},
  {name:'原四合院',row:prior,color:'#ae580f',gains:prior.gains},
  {name:'银灰方案',row:chosen.row,color:'#007560',gains:chosen.gains}
];
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const directions={RIGHT:['→',0,1],LEFT:['←',0,-1],UP:['↑',1,0],DOWN:['↓',-1,0]};
const roles=['佩佩','凛御银灰','阿米娅','Mon3tr'];
const active=[],positions=[];
for(const {row,gains} of series){
  assert.equal(row.seed,61335);
  assert.equal(row.modelStats.modeId,'mode_single_20');
  assert.equal(row.stage,baseline.stage);
  assert.equal(row.boss,baseline.boss);
  assert.equal(row.total,atEnd(row).layers);
  row.rounds.forEach((s,i)=>{
    assert.equal(s.round,i+1);
    if(gains){
      const g=gains[s.round];
      assert.equal(gained(g,'self')+gained(g,'rear'),gained(g,'pepe'));
      assert.equal(gained(g,'all'),skill(s)-skill(s.before));
    }
  });
}
for(const s of chosen.row.rounds){
  const {court,field}=chosen.logs[s.round];
  assert.deepEqual(field.map(f=>f[0]),s.before.units.map(n=>n.replace(/^★/,'')));
  assert.equal(new Set(field.map(f=>f[1])).size,field.length);
  for(const [,k,d] of field){
    assert.ok(directions[d]);
    positions.push(k.split(',').map(Number));
  }
  if(!silver(court))continue;
  for(const name of roles)assert.ok(field.some(f=>f[0]===name));
  const [,key,dir]=field.find(f=>f[0]==='佩佩');
  const [r,c]=key.split(',').map(Number),[,dr,dc]=directions[dir];
  assert.ok(field.some(f=>f[0]==='凛御银灰' && f[1]===[r-dr,c-dc].join(',')));
  active.push(s.round);
}
const axis=i=>[...new Set(positions.map(p=>p[i]))].sort((a,b)=>a-b);
const cols=axis(1),rows=axis(0).reverse();
const sum=k=>active.reduce((a,r)=>a+gained(chosen.gains[r],k),0);
const end=atEnd(chosen.row),finalGain=chosen.gains[end.round];
const result=row=>double(row)?'双通关':row.win?(row.hiddenReached?'仅主线':'未进隐藏'):'主线未过';
const band=n=>n===999?'满层':n>500?'高层':n>=200?'中层':'低层';
const title=d=>`<b style="color:${d.color}">${d.name}</b>`;
const comparison=series.map(d=>{
  const s=atEnd(d.row);
  return `<tr><td>${title(d)}</td><td><b>${skill(s)}</b> · ${band(skill(s))}</td><td>${d.row.total}</td><td>${s.hp}</td><td>${result(d.row)}</td></tr>`;
}).join('');

const nRounds=Math.max(...series.map(d=>d.row.rounds.length));
const x=i=>50+i*53,y=n=>215-189*n/999;
function chart(before){
  const values=series.map(d=>d.row.rounds.map(s=>skill(before?s.before:s)));
  const guides=[0,200,500,999].map(n=>`<path d="M50 ${y(n)}H792" stroke="#b8c8c2" stroke-dasharray="5 5"/><text x="38" y="${y(n)+5}" text-anchor="end">${n}</text>`).join('');
  const lines=values.map((v,i)=>`<polyline fill="none" stroke="${series[i].color}" stroke-linejoin="round" stroke-width="${[8,5,3][i]}" stroke-dasharray="${['2 5','none','10 3'][i]}" points="${v.map((n,j)=>x(j)+','+y(n)).join(' ')}"/>`).join('');
  const labels=Array.from({length:nRounds},(_,i)=>`<g data-i="${i}"><title>第 ${i+1} 回合　${values.map((v,j)=>series[j].name+' '+(v[i]??'—')).join('　')}</title><rect x="${x(i)-26}" width="53" height="250" fill="transparent"/><text x="${x(i)}" y="241" text-anchor="middle">${i+1}</text></g>`).join('');
  return `<div class="plot"${before?' hidden':''}><svg role="img" aria-label="各方案逐回合${before?'开战':'结算'}灵巧层数" viewBox="0 0 821 252">
  <rect x="50" y="26" width="742" height="${y(500)-26}" fill="#ecf7f0"/>${guides}${lines}
  <line class="mark" stroke="#263d35" y1="14" y2="220" x1="${x(end.round-1)}" x2="${x(end.round-1)}"/>${labels}</svg></div>`;
}

function board(s){
  const {court,field,hand}=chosen.logs[s.round];
  const cells=rows.flatMap(r=>cols.map(c=>{
    const key=r+','+c,i=field.findIndex(f=>f[1]===key);
    if(i<0)return '<div></div>';
    const [name,,dir]=field[i],role=roles.indexOf(name);
    return `<div class="unit role${role}"><small>${key}　${directions[dir][0]}</small>${esc(s.before.units[i])}</div>`;
  })).join('');
  const note=silver(court)?'完整四合院 · 凛御银灰在佩佩身后':court.center?
    (court.full?'完整四合院':'未成完整阵型')+' · 佩佩身后为'+esc(court.behind||'空位'):'佩佩未上场';
  return `<div class="layout"><div class="scroll"><div class="grid">${cells}</div></div>
  <aside><h3>银灰方案 · 布阵</h3><b>${note}</b><p>${roles.map(n=>esc(n)+'　'+(field.some(f=>f[0]===n)?'在场':hand.includes(n)?'在手':'未在场')).join('<br>')}</p>
  <small>格内为行、列和朝向，★ 为精锐。行号向上递增，列号向右递增。仅示意本局使用的区域，空格不代表可部署。</small></aside></div>`;
}
function roundPanel(i){
  const s=chosen.row.rounds[i];
  const table=series.map((d,j)=>{
    const r=d.row.rounds[i];
    if(!r)return `<tr><td>${title(d)}</td><td colspan="5">对局已结束</td></tr>`;
    const court=j===2?chosen.logs[r.round].court:j===1?prior.court.find(v=>v.round===r.round):null;
    const g=d.gains?.[r.round];
    return `<tr><td>${title(d)}</td><td><b>${skill(r.before)} → ${skill(r)}</b></td><td>${g?'+'+gained(g,'self'):'—'}</td>
    <td>${g?'+'+gained(g,'rear'):'—'}</td><td>${court?esc(court.behind||'无'):'—'}</td><td>${r.hp}</td></tr>`;
  }).join('');
  return `<article${i===end.round-1?'':' hidden'}><h2>第 ${i+1} 回合</h2><div class="scroll"><table><thead><tr><th>方案</th><th>开战 → 结算</th><th>佩佩自身</th><th>身后实加</th><th>身后干员</th><th>余命</th></tr></thead><tbody>${table}</tbody></table></div>
  <small>表内仅计灵巧。自身及身后是佩佩实际增加的层数，已包含在结算中。— 表示未记录来源。</small>
  ${s?board(s):''}</article>`;
}
const buttons=Array.from({length:nRounds},(_,i)=>`<button data-i="${i}" aria-pressed="${i===end.round-1}">${i+1}</button>`).join('');
const ledger=active.map(r=>{
  const s=chosen.row.rounds[r-1],g=chosen.gains[r];
  return `<tr><td><button data-i="${r-1}">第 ${r} 回合</button></td><td>${skill(s.before)} → ${skill(s)}</td><td>+${gained(g,'self')}</td><td>+${gained(g,'rear')}</td><td>+${gained(g,'all')-gained(g,'pepe')}</td></tr>`;
}).join('');
function controls(){
  const all=selector=>document.querySelectorAll(selector);
  all('[data-i]').forEach(el=>el.onclick=()=>{
    const i=Number(el.dataset.i);
    all('article').forEach((a,j)=>a.hidden=i!==j);
    all('nav button').forEach((b,j)=>b.setAttribute('aria-pressed',String(i===j)));
    all('.mark').forEach(line=>['x1','x2'].forEach(k=>line.setAttribute(k,50+53*i)));
    if(el.closest('td'))all('article')[i].scrollIntoView({block:'start'});
  });
  all('.toggle button').forEach((el,i)=>el.onclick=()=>{
    all('.plot').forEach((p,j)=>p.hidden=i!==j);
    all('.toggle button').forEach((b,j)=>b.setAttribute('aria-pressed',String(i===j)));
  });
}
const html=`<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>灵巧 ${pick.score} 层 · 四合院对照复盘 · 61335</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f2f5ef;color:#20342e;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1030px;margin:auto;padding:32px 24px}header{padding:4px 3px 16px}h1,h2,h3,p{margin:0}h1{font-size:clamp(26px,4vw,42px);line-height:1.2;letter-spacing:-.02em;margin:12px 0}
h2{font-size:19px}h3{font-size:15px}small,footer,th{font-size:13px;color:#586b63}em{font-style:normal;color:#007560}
section{background:#fff;border:1px solid #dce5db;border-radius:14px;padding:19px;margin:0 0 15px}
.scroll,.plot{overflow-x:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;margin:4px 0 8px}th,td{text-align:right;padding:7px;border-bottom:1px solid #ebefed}th:first-child,td:first-child{text-align:left}
article tr:last-child td,.results tr:last-child td{background:#eef8f3}
svg{display:block;width:100%;min-width:510px;fill:#52655e;font-size:15px}.head,nav,.toggle,.legend{display:flex;gap:6px;align-items:center}
.head{justify-content:space-between;flex-wrap:wrap}.legend{gap:18px;margin-top:6px;flex-wrap:wrap}
nav{display:grid;grid-template-columns:repeat(15,1fr);margin:10px 0 16px}
button,g{cursor:pointer}button{border:0;background:#edf2ec;color:inherit;min-height:34px;border-radius:6px;font:inherit;padding:2px 9px}button:hover{background:#dceade}button[aria-pressed=true]{color:white;background:#126b56}
.layout{display:grid;grid-template-columns:minmax(0,2.2fr) minmax(210px,1fr);gap:20px;margin-top:16px}
.grid{display:grid;grid-template-columns:repeat(${cols.length},1fr);gap:4px;min-width:510px}
.grid div{background:#f4f6f4;min-height:62px;border-radius:6px;display:grid;place-content:center;text-align:center;font-size:13px;white-space:nowrap}
.grid .unit{background:#e4eae6;font-weight:600}.grid .role0{background:#006853;color:white}.grid .role0 small{color:white}.grid .role1{background:#f9e0aa}.grid :is(.role2,.role3){background:#d6e6f7}
aside p{margin:9px 0}aside b{color:#007560}.note{margin-top:10px;background:#fcf1e0;color:#754311;border-radius:8px;padding:10px}
@media(max-width:720px){main{padding:16px 9px}section{padding:12px}.layout{grid-template-columns:minmax(0,1fr)}nav{grid-template-columns:repeat(8,1fr)}td,th{padding:5px;font-size:13px}.legend{gap:8px;font-size:13px}.grid{min-width:300px;gap:2px}.grid div,.grid small{font-size:11px;white-space:normal;text-align:center}.grid div{display:flex;flex-direction:column;justify-content:center}.grid small{white-space:nowrap;font-size:10px}}
</style>
<main><header><b>规程 20　 /　 ${esc(baseline.actual)}　 /　 种子 61335</b>
<h1>灵巧 <em>${pick.score} 层</em>，${double(chosen.row)?'主线与隐藏双通关':result(chosen.row)}</h1>
<p>${forced?'指定':'自动选中'}方案 <b>${esc(pick.id)}</b>。完整四合院中，凛御银灰位于佩佩身后的回合有 ${active.length} 个。仅计这些回合，佩佩自身实加 ${sum('self')} 层，身后实加 ${sum('rear')} 层。</p>
<small>同一个历史开局的多方案定向搜索。这里只展示这一局的结果，无法据此判断新开局的通关率或泛化能力。</small></header>
<section class="results"><h2>终局对照</h2><div class="scroll"><table><thead><tr><th>方案</th><th>灵巧</th><th>生效总层</th><th>剩余生命</th><th>结果</th></tr></thead><tbody>${comparison}</tbody></table></div>
<small>单盟约低于 200 为低层，200–500 为中层，超过 500 为高层，999 为满层。</small>
<p class="note">第 ${end.round} 回合${silver(chosen.logs[end.round].court)?'仍为银灰在佩佩身后的完整四合院':'没有维持银灰在佩佩身后的完整四合院'}。灵巧开战 ${skill(end.before)} 层，结算 ${skill(end)} 层。佩佩自身 +${gained(finalGain,'self')}，身后 +${gained(finalGain,'rear')}。${skill(end.before)===999?'本回合开战时已满层。':''}</p></section>
<section><div class="head"><h2>灵巧逐回合对照</h2><div class="toggle"><button aria-pressed="true">结算</button><button aria-pressed="false">开战</button></div></div>
<div class="legend">${series.map(title).join('')}</div>${chart(false)}${chart(true)}
<small>点选图中回合或下方数字查看布阵。未激活时按 0 层显示，相同数值的曲线重叠。</small>
<nav aria-label="选择回合">${buttons}</nav>
<div aria-live="polite">${Array.from({length:nRounds},(_,i)=>roundPanel(i)).join('')}</div></section>
${active.length?`<section><h2>银灰在身后的完整四合院</h2>
<p>仅列佩佩、凛御银灰、阿米娅和 Mon3tr 组成完整阵型的回合。实加为 0 的回合也保留。</p>
<div class="scroll"><table><thead><tr><th>定位回合</th><th>灵巧开战 → 结算</th><th>佩佩自身</th><th>身后实加</th><th>其他战斗来源</th></tr></thead><tbody>${ledger}</tbody></table></div>
<small>相邻回合间的整备增量不计入战斗实加。原策略没有佩佩来源明细，原四合院记录不含完整坐标，站位图只展示银灰方案。</small></section>`:''}
<footer>${esc(baseline.stage)}　·　主首领 ${esc(baseline.boss)}<br>读取 ${files.length} 个方案，${qualified.length} 个双通关且至少一回合完整成阵、凛御银灰在身后并实加灵巧。${forced?'当前为手动指定方案。':'自动按终局灵巧、余命降序，同分优先终局仍保持银灰四合院的方案，再按文件名升序。'}
<br>来源　guard-01/extra/61335.json（基线） · court-02/extra/61335.json（对照） · court-silver/${esc(pick.id)}.json</footer></main>
<script>(${controls.toString()})();</script></html>`;
assert.ok(!/<(?:script|link|img)[^>]+(?:href|src)=/i.test(html));
assert.ok(!html.includes('undefined'));
writeFileSync(new URL('replay.html',dir),html);
console.log({files:files.length,eligible:qualified.length,skill:pick.score,total:chosen.row.total,hp:pick.hp,
  formed:active,self:sum('self'),rear:sum('rear'),last:[skill(end.before),skill(end),gained(finalGain,'self'),gained(finalGain,'rear')]});
