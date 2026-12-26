// Regenerate the offline comparison from the three saved diagnostic matches.
import assert from 'node:assert/strict';
import {readFileSync, writeFileSync} from 'node:fs';
import {stackProfile, stackGoal} from '../web/bond-levels.js';

const dir=new URL('../runs/bond-training/precision-probe/',import.meta.url);
const labels=['原策略','复制站位','复制＋留牌'];
const colors=['#485c87','#ab590c','#007561'];
const ids=['control','copy','copy-bench'];
const arrow={UP:'↑',DOWN:'↓',LEFT:'←',RIGHT:'→'};
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const data=ids.map((key,i)=>{
  const {seed,row,records,summary,plan}=JSON.parse(readFileSync(new URL(key+'.json',dir),'utf8'));
  assert.equal(plan.id,key);
  assert.equal(seed,61194);
  assert.equal(row.seed,seed);
  assert.equal(row.modelStats.modeId,'mode_single_20');
  assert.ok(row.win && row.hiddenCleared && row.hiddenReached);
  assert.equal(row.rounds.length,15);
  const rounds=row.rounds.map((r,j)=>{
    assert.equal(r.round,j+1);
    const rec=records[r.round];
    assert.deepEqual(rec.field.map(f=>f[0]).sort(),[...r.before.units].sort());
    assert.ok(![...r.before.units,...r.units,...rec.hand].some(x=>x.includes('佩佩')));
    assert.equal(r.layers,Object.values(r.bonds).reduce((a,b)=>a+b,0));
    return {...r,rec,n:r.bonds.精准??0};
  });
  const last=rounds.at(-1);
  assert.equal(last.n,summary.precision);
  assert.equal(last.layers,row.total);
  return {rounds,last,row,label:labels[i],color:colors[i]};
});
const [base,copy,bench]=data;
assert.deepEqual(data.map(d=>[d.last.n,d.last.hp,d.last.layers]),[[819,15,2102],[993,5,1930],[999,5,2075]]);
assert.deepEqual(data.map(d=>[d.rounds[11].hp,d.rounds[12].hp]),[[15,15],[15,5],[15,5]]);
assert.deepEqual(copy.rounds.slice(0,14).map(r=>r.n),bench.rounds.slice(0,14).map(r=>r.n));
assert.equal(bench.last.rec.funds,8);
const held=bench.last.rec.changes.find(c=>c.endWith).endWith;
assert.equal(held.length,4);
assert.ok(bench.last.rec.field.some(([name])=>name==='华法琳'));
assert.ok(bench.last.rec.field.some(([name])=>name==='★淬羽赫默'));
const {highAbove,cap,lowBelow}=stackGoal;
const x=i=>54+i*54, y=n=>231-201*n/cap;
const title=d=>`<b style="color:${d.color}">${d.label}</b>`;
const lines=data.map((d,i)=>`<polyline fill="none" stroke="${d.color}" stroke-width="${[3,6,3][i]}" stroke-linejoin="round" stroke-dasharray="${['3 5','none','9 5'][i]}" points="${d.rounds.map((r,j)=>x(j)+','+y(r.n)).join(' ')}"/>`).join('');
const grid=[0,lowBelow,highAbove,cap].map(n=>`<path d="M54 ${y(n)}H810" stroke="${n>=highAbove?'#94a89b':'#e1e7e1'}" stroke-dasharray="5 4"/><text x="42" y="${y(n)+5}" text-anchor="end">${n}</text>`).join('');
const chart=`<svg viewBox="0 0 844 268" role="img" aria-label="精准结算层数，横轴为第 1 到 15 回合。复制两组前 14 轮重合。">
<rect x="54" width="756" y="30" height="${y(highAbove)-30}" fill="#eaf5ee"/>${grid}${lines}
<line id="mark" x1="810" x2="810" y1="16" y2="235" stroke="#172b26"/>
${base.rounds.map((r,i)=>`<g data-round="${i}"><title>第 ${i+1} 回合　${data.map(d=>d.label+' '+d.rounds[i].n).join('　')}</title><rect x="${x(i)-27}" width="54" height="268" fill="transparent"/><text x="${x(i)}" y="257" text-anchor="middle">${i+1}</text></g>`).join('')}</svg>`;

function result(d) {
  const r=d.last,p=stackProfile(r.bonds);
  return `<tr><td>${title(d)}</td><td><b>${r.n}</b>${p.capped?' 满层':''}</td><td>${r.layers}</td><td>${r.hp}</td><td>${p.high} / ${p.mid} / ${p.low}</td></tr>`;
}
function card(d,i){
  const r=d.rounds[i],{hand,field,funds,copied}=r.rec;
  const before=r.before.bonds.精准??0;
  const layout=[...field].sort((a,b)=>a[1].localeCompare(b[1],'en',{numeric:true})).map(([name,key,dir,bonds,items])=>
    `<li><span>${esc(key)} ${arrow[dir]}</span><b class="${bonds.includes('preciShip')?'member':''}">${esc(name)}</b>${items.length?'<small>'+items.map(esc).join('、')+'</small>':''}</li>`).join('');
  const details=Object.entries(r.bonds).map(([name,n])=>esc(name)+' '+n).join('　');
  return `<article style="border-top:3px solid ${d.color}">${title(d)}
    <div class="metric">${before} → <strong>${r.n}</strong></div>
    <p>生命 ${r.hp}　总层 ${r.layers}　余金 ${funds}</p>
    <h3>手牌 · ${hand.length} 张</h3><p>${hand.map(esc).join('、')||'无'}</p>
    <h3>布阵 · 行列与朝向</h3>${copied?'<p class="member">塞雷娅面向精锐迷迭香</p>':''}
    <ul>${layout}</ul><h3>生效盟约 · 结算</h3><p>${details||'无'}</p></article>`;
}
const panels=base.rounds.map((_,i)=>`<div class="cards" id="r${i}"${i===14?'':' hidden'}>${data.map(d=>card(d,i)).join('')}</div>`).join('');
const buttons=base.rounds.map((_,i)=>`<button data-round="${i}" aria-label="第 ${i+1} 回合" aria-pressed="${i===14}">${i+1}</button>`).join('');
const html=`<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>精准 999 层 · 种子 61194 对照复盘</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f5ef;color:#192e29;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1100px;margin:auto;padding:36px 26px}header{padding:4px 3px 18px}h1,h2,h3,p{margin:0}h1{font-size:clamp(27px,4vw,43px);letter-spacing:-.025em;line-height:1.25;margin:10px 0}
em,.member{font-style:normal;color:#007561}h2{font-size:19px}h3{font-size:13px;color:#536460;margin-top:14px}
section,article{border:1px solid #dce5dc;background:#fff;border-radius:14px;padding:19px;margin-bottom:16px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;white-space:nowrap}th,td{text-align:right;padding:7px;border-bottom:1px solid #edf0ec}th:first-child,td:first-child{text-align:left}th,small,footer,.note{font-size:13px;color:#50665d}tr:last-child td{background:#f1f8f3}
.risk{padding:10px 14px;background:#fcf1e0;color:#844514;border-radius:8px;margin:12px 0}
svg{display:block;width:100%;min-width:530px;font-size:15px;fill:#52655e}g,button{cursor:pointer}
nav,.cards,.readings{display:grid;gap:10px;grid-template-columns:repeat(3,minmax(0,1fr))}
nav{grid-template-columns:repeat(15,1fr);gap:4px;margin:10px 0}
button{border:0;background:#eef2eb;color:inherit;min-height:36px;border-radius:6px;font:inherit;padding:0}button:hover{background:#dceade}button[aria-pressed=true]{color:white;background:#126b56}
.readings{margin:10px 0;text-align:center;font-size:14px}.cards[hidden]{display:none}.metric{font-size:19px}.metric strong{font-size:30px}
ul{list-style:none;margin:4px 0;padding:0}li{border-top:1px solid #eef1ed;padding:4px 0;font-size:14px}li span{display:inline-block;width:65px;color:#66776e}li small{display:block;padding-left:65px}
@media(max-width:680px){main{padding:20px 10px}section,article{padding:12px}.cards{grid-template-columns:1fr;gap:0}nav{grid-template-columns:repeat(8,1fr)}.readings b{display:block}td,th{padding:5px;font-size:12px}}
</style><main>
<header><b>规程 20　 /　 复奏　 /　 种子 61194</b>
<h1>精准 <em>999 层</em>，主首领与隐藏核心双通关</h1>
<p>同一历史开局的三次对照。三组均双通关，复制＋留牌组的精准比原策略多 180 层，总层数少 27。</p>
<p class="note">三组均未使用佩佩。此次只验证了这个开局的精准满层，未证明“四合院”能达到 999 层，也不能据此推断通关率。</p></header>
<section><h2>终局对照</h2><div class="scroll"><table><thead><tr><th>方案</th><th>精准</th><th>生效总层</th><th>余命</th><th>高 / 中 / 低（种）</th></tr></thead><tbody>${data.map(result).join('')}</tbody></table></div>
<p class="risk"><b>风险在第 13 回合。</b> 两个复制方案的生命都从 15 降至 5，原策略保持 15。满层组最终只剩 5 点生命。</p>
<p class="note">单盟约低于 ${lowBelow} 为低层，${lowBelow}–${highAbove} 为中层，超过 ${highAbove} 为高层，${cap} 满层计入高层。仅统计生效且可叠层的盟约。</p></section>
<section><h2>精准层数 · 每回合结算</h2>
<p>第 9 回合起，两个复制方案让塞雷娅面向精锐迷迭香。第 12 回合均达 582 层，原策略为 468 层。</p>
<p>第 15 回合，留牌组在精锐淬羽赫默在场、手中有 4 张精准牌时停止刷牌，留下 8 金，华法琳在场。精准从 921 升至 999，继续运营组从 917 升至 993。</p>
<p class="note">四张精准牌为 ${held.map(esc).join('、')}。末轮两组的装备和布阵也有变化，6 层差距不能全部归因于留牌。</p>
<div class="scroll">${chart}</div>
<p class="note">前 8 回合三线重合，两条复制曲线至第 14 回合仍重合。未生效按 0 显示。点击曲线或回合按钮查看对照。</p>
<nav aria-label="选择回合">${buttons}</nav>
<h2 id="chosen" aria-live="polite">第 15 回合</h2><div class="readings">${data.map(d=>'<div>'+title(d)+' <span>'+d.last.n+' 层</span></div>').join('')}</div>
<p class="note">下方数字为精准开战 → 结算。手牌和布阵取整备结束时，★ 表示精锐，绿色名字表示携带精准盟约。</p></section>
${panels}
<footer>${esc(base.row.stage)}　·　主首领 ${esc(base.row.boss)}　·　历史单局诊断<br>数据文件　${ids.map(k=>k+'.json').join('　')}</footer></main>
<script>
const values=${JSON.stringify(data.map(d=>d.rounds.map(r=>r.n)))};
function show(i){
  document.querySelectorAll('.cards').forEach((el,j)=>el.hidden=j!==i);
  document.querySelectorAll('button').forEach((el,j)=>el.setAttribute('aria-pressed',String(j===i)));
  document.querySelectorAll('.readings span').forEach((el,j)=>el.textContent=values[j][i]+' 层');
  document.getElementById('chosen').textContent='第 '+(i+1)+' 回合';
  for(const k of ['x1','x2'])document.getElementById('mark').setAttribute(k,54+i*54);
}
document.querySelectorAll('[data-round]').forEach(el=>el.onclick=()=>show(Number(el.dataset.round)));
</script></html>`;
assert.ok(!/<(?:link|script|img)[^>]+(?:href|src)=/i.test(html));
assert.equal((html.match(/<article /g)||[]).length,45);
writeFileSync(new URL('replay.html',dir),html);
console.log('核对后生成三组共 45 份回合复盘。');
