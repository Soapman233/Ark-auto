import {writeFileSync} from 'node:fs';
import {isDeepStrictEqual} from 'node:util';
import {pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';
import {get} from '../lib/eleven-store.mjs';
import {metrics,record,outcome11} from '../lib/eleven-metrics.mjs';
import {retained} from '../lib/ten-metrics.mjs';
import {summarize} from '../lib/seven-route.mjs';
import {stackLevel} from '../web/bond-levels.js';

const plans={pallas:'帕拉斯',sargon:'萨尔贡',variety:'多盟约'};
function describe({plan,target,from,to,detail:d}){
  const kinds={level:'升本',sell:'出售',bench:'撤回',buy:'买入',refresh:'刷新',end:'结束',equip:'装备'};
  const pair=(kinds[from]??from)+' → '+(kinds[to]??to);
  if(plan==='pallas')return pair+' '+(d.card??(d.level+' 本升 '+(d.level+1)+' 本'))+
    (d.merge?'（合成）':'')+'，花费 '+d.cost+' 金，已有帕拉斯 '+d.pallas+' 名，其中精锐 '+d.goldenPallas+' 名';
  if(plan==='sargon')return (from==='bench'||from==='sell'?'保留':'合成')+d.card+'，'+pair+'，萨尔贡 '+d.layers+' 层';
  return target+' · '+(d.item?d.item+'　'+d.from+' → '+d.to:pair+' '+d.to+(d.merge?'（合成）':''));
}
function frames(g){
  return g.rounds.map(({round,hp,shop,before,bonds})=>{
    const c=g.court?.[round-1];
    return {hp,shop,units:before.units,
      bonds:Object.fromEntries(Object.entries(bonds).filter(([n,v])=>stackLevel(n,v))),
      rear:c?.full&&c.behind==='凛御银灰'?g.gains?.[round]?.rear?.灵巧??0:0};
  });
}
function collect(load){
  const {rows}=load('benchmark');
  assert.ok(rows.length&&new Set(rows.map(r=>r.seed)).size===rows.length,'对照开局为空或重复');
  return rows.map(({seed,base,trunk,chosen,plan,bans,unavailable,missing,file})=>{
    const alpha=load('alpha/'+seed),src=file??'duel';
    assert.ok(src==='duel'||src==='challenger');
    const {model,base:parent}=load(src+'/'+seed).results;
    const duel=src==='duel'?{model,base:parent}:load('duel/'+seed).results;
    const g=model.alternative,prior=(duel.base??duel.model).alternative;
    for(const [game,out] of [[alpha,base],[prior,trunk],[g,chosen]]){
      assert.equal(seed,game.seed);
      assert.deepEqual(game.bans,bans);
      assert.deepEqual(outcome11(game),out,'对局与汇总不一致 '+seed);
    }
    const events=Object.entries(model.points.eleven).map(([key,e])=>({
      key,round:e.state.round,target:e.state.target,taken:!!e.plan
    }));
    assert.equal(events.find(o=>o.taken)?.key??null,plan);
    const actions=Object.fromEntries(Object.entries(model.actions)
      .filter(([,a])=>a.eleven?.length).map(([r,a])=>[r,a.eleven.map(describe)]));
    const ref=frames(alpha),final=frames(g);
    return {seed,base,trunk,chosen,plan,bans,unavailable,missing,events,actions,
      changed:{base:!isDeepStrictEqual(alpha.rounds,g.rounds),trunk:!isDeepStrictEqual(prior.rounds,g.rounds)},
      frames:{base:ref,trunk:prior===g?null:frames(prior),chosen:final}};
  });
}

// The browser uses the same summary functions as the training CLI.
function render(rows,plans){
  const $=id=>document.getElementById(id);
  const esc=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const list=a=>a.join('、')||'无';
  const signed=n=>(n>0?'+':'')+n;
  const value=n=>n==null?'—':n>500?'<b>'+n+'</b>':n;
  const pct=(v,n)=>(100*v/n).toFixed(1)+'%';
  const count=(a,f)=>a.filter(f).length;
  const table=(id,head,body)=>{
    const cells=(r,tag)=>'<tr>'+r.map(v=>'<'+tag+'>'+v+'</'+tag+'>').join('')+'</tr>';
    $(id).innerHTML='<table><thead>'+cells(head,'th')+'</thead><tbody>'+
      body.map(r=>cells(r,'td')).join('')+'</tbody></table>';
  };
  const select=(id,items)=>$(id).replaceChildren(...items.map(([v,s])=>new Option(s,String(v))));
  const labels={base:'原版 AlphaArk',trunk:'第八轮（留用）',chosen:'第十一阶段候选'};
  const allGroups={all:'全部开局',four:'四人同池',missing:'四人缺员'};
  const fields=['base','trunk','chosen'];
  const stats=[['主线','wins'],['双通','hidden'],['高层双通','doubleHigh'],['多高层','multi'],['其他高层','other'],
    ['高层种类','kinds'],['任意满层','capped'],['四合院有效','formed'],['四合院 999','courtCap']];
  const special=[['双精锐帕拉斯','pallas'],['双精锐迷迭香','rose'],['助力 ≥200','aidMid'],['聚合 ≥200','docMid'],
    ['萨尔贡 ≥200','sargonMid'],['萨尔贡失效','sargonLost'],['四合院高层','courtHigh'],['有效回合合计','effective']];
  const high=o=>o.hidden&&o.high.length>0;
  const pallas=o=>o.hidden&&!!o.pallas;
  const filters={
    '全部表现':()=>true,'回合记录不同':r=>r.changed[ref],'出现退步':r=>!retained({base:r[ref],chosen:r.chosen}),
    '新增双通':r=>!r[ref].hidden&&r.chosen.hidden,'失去双通':r=>r[ref].hidden&&!r.chosen.hidden,
    '新增高层双通':r=>!high(r[ref])&&high(r.chosen),'失去高层双通':r=>high(r[ref])&&!high(r.chosen),
    '新增其他高层双通':r=>!(r[ref].hidden&&r[ref].otherHigh)&&r.chosen.hidden&&r.chosen.otherHigh,
    '候选多高层双通':r=>r.chosen.hidden&&r.chosen.high.length>1,
    '候选四合院 999 双通':r=>r.chosen.hidden&&r.chosen.effective&&r.chosen.skill===999,
    '候选双精锐帕拉斯双通':r=>pallas(r.chosen),
    '新增双精锐帕拉斯双通':r=>!pallas(r[ref])&&pallas(r.chosen),
    '萨尔贡由失效变为生效':r=>r[ref].hidden&&r.chosen.hidden&&r[ref].sargonAt12>=100&&!r[ref].bonds.萨尔贡&&r.chosen.bonds.萨尔贡,
    '候选萨尔贡失效':r=>r.chosen.hidden&&r.chosen.sargonAt12>=100&&!r.chosen.bonds.萨尔贡,
    '候选未双通':r=>!r.chosen.hidden
  };
  const names=new Set(['助力','萨尔贡','聚合','奥术','莱塔尼亚','精准','灵巧']);
  for(const r of rows)for(const f of Object.values(r.frames))for(const d of f??[])for(const n in d.bonds)names.add(n);
  for(const t of names){
    const hit=o=>o.hidden&&o.high.includes(t);
    filters[t+'新增高层双通']=r=>!hit(r[ref])&&hit(r.chosen);
    filters[t+'失去高层双通']=r=>hit(r[ref])&&!hit(r.chosen);
  }
  const unique=key=>[...new Set(rows.flatMap(r=>r[key]))].sort().map(n=>[n,n]);
  select('reference',Object.entries(labels).slice(0,2));
  select('group',Object.entries(allGroups));
  select('ban',[['','不限'],...unique('bans')]);
  select('off',[['','不限'],...unique('unavailable')]);
  select('plan',[['','全部'],['any','采用本阶段分支'],['none','沿用第八轮'],...Object.entries(plans)]);
  select('filter',Object.keys(filters).map(t=>[t,t]));
  let ref='base',current=[],index=0;
  function totals(){
    const data=record(current.map(r=>({seed:r.seed,base:r[ref],chosen:r.chosen})));
    const {base:a,chosen:b,regressions}=data;
    const results={base:ref==='base'?a:metrics(current,'base'),trunk:ref==='trunk'?a:metrics(current,'trunk'),chosen:b};
    const keeper=record(current.map(r=>({seed:r.seed,base:r.base,chosen:r.trunk})));
    $('kept').textContent='第八轮（留用）相对原版 AlphaArk，双通新增 '+keeper.clear.gained.length+
      ' 局、失去 '+keeper.clear.lost.length+' 局，高层双通新增 '+keeper.high.gained.length+' 局、失去 '+keeper.high.lost.length+' 局。';
    $('headline').textContent=labels[ref]+' → 第十一阶段候选，双通 '+a.hidden+' → '+b.hidden+
      '，高层双通 '+a.doubleHigh+' → '+b.doubleHigh+'，四合院 999 双通 '+a.courtCap+' → '+b.courtCap;
    for(const [id,columns] of [['scores',stats],['focus',special]]){
      table(id,['策略',...columns.map(([title])=>title)],fields.map(k=>[labels[k],...columns.map(([,key])=>results[k][key])]));
    }
    table('changes',['与'+labels[ref]+'配对','参考占比','候选占比','新增','失去','净增'],
      [['双通','clear','hidden'],['高层双通','high','doubleHigh'],['其他高层双通','other','other'],
        ['任意满层双通','capped','capped']].map(([title,key,k])=>
          [title,pct(a[k],a.games),pct(b[k],b.games),data[key].gained.length,data[key].lost.length,signed(b[k]-a[k])]));
    $('summary').textContent='相对'+labels[ref]+'，回合记录不同 '+count(current,r=>r.changed[ref])+
      ' 局，退步 '+regressions.length+' 局。退步包含丢掉原有主线、双通、任一高层或满层、四合院高层。';
    const both=current.filter(r=>r[ref].hidden&&r.chosen.hidden);
    const pair=f=>both.length?[ref,'chosen'].map(k=>f(both.map(r=>r[k]))).join(' → '):'—';
    const mean=values=>(values.reduce((s,v)=>s+v,0)/values.length).toFixed(1);
    $('matched').textContent='两版都双通的 '+both.length+' 局中，平均总层数 '+
      pair(os=>mean(os.map(o=>o.total)))+'，平均最高单项 '+pair(os=>mean(os.map(o=>o.peak)))+'。未生效按 0 层计。';
    table('bonds',['盟约','高层双通','新增','失去','两版双通中 ≥200','平均层数','最高层数'],[...names].map(t=>{
      const hit=o=>o.hidden&&o.high.includes(t);
      const calc=f=>pair(os=>f(os.map(o=>o.bonds[t]??0)));
      return [esc(t),(a.counts[t]??0)+' → '+(b.counts[t]??0),
        count(current,r=>!hit(r[ref])&&hit(r.chosen)),count(current,r=>hit(r[ref])&&!hit(r.chosen)),
        calc(v=>count(v,n=>n>=200)),calc(mean),calc(v=>Math.max(...v))];
    }));
  }
  const result=o=>o.hidden?'双通':o.win?'仅主线':'未通关';
  function inspect(i){
    if(!current.length)return;
    index=(i+current.length)%current.length;
    const r=current[index],a=r.frames[ref]??r.frames.chosen,b=r.frames.chosen;
    $('seed').value=String(r.seed);
    $('position').textContent=(index+1)+' / '+current.length;
    $('pool').textContent='禁用栏 '+list(r.bans)+'　实际不可用 '+list(r.unavailable)+'　四人缺员 '+list(r.missing);
    $('events').textContent=r.events.map(o=>'第 '+o.round+' 回合 · '+plans[o.key]+' / '+o.target+
      (o.taken?'（采用）':'（未采用）')).join('　')||'没有触发本阶段的候选方案';
    table('game',['策略','结果','最高','生效总层','高层盟约','双精锐帕拉斯首回合','助力','萨尔贡','四合院有效回合'],
      fields.map(k=>{
        const o=r[k];
        return [labels[k],result(o),value(o.peak),o.total,esc(list(o.high)),o.pallas??'—',value(o.bonds.助力),value(o.bonds.萨尔贡),o.effective];
      }));
    const keys=new Set([r.events.find(e=>e.taken)?.target,...r.chosen.high,...r[ref].high,'助力','萨尔贡','灵巧',
      ...[...a,...b].flatMap(f=>Object.keys(f.bonds))].filter(Boolean));
    select('bond',[...keys].map(t=>[t,t]));
    function draw(){
      const key=$('bond').value;
      const n=Math.max(a.length,b.length);
      const x=j=>48+j*640/Math.max(1,n-1),y=v=>202-v*.18;
      const line=(series,color,style)=>{
        const pts=series.map((f,j)=>x(j)+','+y(f.bonds[key]??0));
        return '<polyline points="'+pts.join(' ')+'" fill="none" stroke="'+color+'" stroke-width="3" '+style+'/>';
      };
      const dash='stroke-dasharray="6 4"';
      $('chart').innerHTML='<svg viewBox="0 0 716 232" role="img" aria-label="同种子层数曲线">'+
        [0,200,500,999].map(v=>'<text x="4" y="'+(y(v)+4)+'">'+v+'</text><path d="M48 '+y(v)+' H695" stroke="#dce4e2"/>').join('')+
        Array.from({length:n},(_,j)=>'<text x="'+x(j)+'" y="225" text-anchor="middle">'+(j+1)+'</text>').join('')+
        line(b,'#086358','')+line(a,'#bb5626',dash)+'</svg>';
      $('legend').textContent=labels[ref]+' 为橙色虚线，第十一阶段候选为绿色实线。横轴为回合，纵轴为'+key+'层数，未生效按 0 计。';
      const cells=f=>f?[value(f.bonds[key]),f.hp+' / '+f.shop,f.rear,
        '<details><summary>'+f.units.length+' 名</summary>'+esc(list(f.units))+'</details>']:['已出局','—','—','—'];
      table('rounds',['回合',esc(key)+' · '+labels[ref],'生命 / 本','身后灵巧','开战阵容',esc(key)+' · 第十一阶段候选','生命 / 本','身后灵巧','开战阵容','本阶段改选'],
        Array.from({length:n},(_,j)=>[j+1,...cells(a[j]),...cells(b[j]),r.actions[j+1]?.map(esc).join('<br>')||'—']));
    }
    $('bond').onchange=draw;
    draw();
  }
  function update(){
    const old=current[index]?.seed;
    ref=$('reference').value;
    const group=$('group').value,plan=$('plan').value,ban=$('ban').value,off=$('off').value;
    current=rows.filter(r=>(group==='all'||(group==='four')===!r.missing.length)&&
      (!plan||(plan==='any'?r.plan:(r.plan??'none')===plan))&&(!ban||r.bans.includes(ban))&&
      (!off||r.unavailable.includes(off))&&filters[$('filter').value](r)&&String(r.seed).includes($('search').value.trim()));
    $('status').textContent=current.length+' / '+rows.length+' 局，采用本阶段分支 '+count(current,r=>r.plan)+' 局';
    $('content').hidden=!current.length;
    $('none').hidden=!!current.length;
    if(!current.length)return;
    totals();
    select('seed',current.map(r=>[r.seed,r.seed+' · '+result(r.chosen)+' · '+(plans[r.plan]??'沿用第八轮')]));
    const focus=current.find(r=>r.seed===old)??current.find(r=>high(r.chosen)&&!high(r[ref]))??current.find(r=>r.plan)??current[0];
    inspect(current.indexOf(focus));
  }
  const inputs=['reference','group','plan','ban','off','filter'];
  for(const k of inputs)$(k).onchange=update;
  $('search').oninput=update;
  $('reset').onclick=()=>{
    for(const k of inputs)$(k).selectedIndex=0;
    $('search').value='';
    update();
  };
  $('seed').onchange=()=>inspect($('seed').selectedIndex);
  $('prev').onclick=()=>inspect(index-1);
  $('next').onclick=()=>inspect(index+1);
  update();
}

export function elevenReport(load=get){
  const rows=JSON.stringify(collect(load)).replaceAll('<','\\u003c');
  const helpers=[summarize,retained,metrics,record].map(f=>f.toString()).join('\n');
  return `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>卫戍协议 · AlphaArk、第八轮与第十一阶段候选</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f6f6f2;color:#17312f;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:1320px;padding:32px;margin:auto}h1,h2,p{margin:0 0 10px}h1{font-size:clamp(24px,4vw,34px)}h2{font-size:19px}
section{background:white;margin:20px 0;border:1px solid #dce4e2;border-radius:12px;padding:18px}
small,p,label{color:#4a625f}.row{display:flex;gap:10px;align-items:end;flex-wrap:wrap}
label{display:grid;font-size:14px;gap:4px;max-width:100%}select,input,button{border-radius:5px;font:inherit;padding:7px;background:white;border:1px solid #adc5c1;color:#17312f;max-width:100%}
input{width:8em}button,select,summary{cursor:pointer}#status,summary,b{color:#086358}strong{font-weight:600}
.scroll{overflow:auto;margin:12px 0}table{white-space:nowrap;text-align:right;width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
td,th{padding:9px;border-bottom:1px solid #e3ece8}th{font-size:13px;font-weight:500;color:#47635f}
tr>*:first-child{text-align:left}#scores tr:nth-child(3),#focus tr:nth-child(3),#game tr:nth-child(3),#rounds tr>:nth-child(6){background:#e5f4ef}
#rounds tr>*{vertical-align:top}#rounds td:is(:nth-child(5),:nth-child(9),:last-child){white-space:normal;min-width:9em;text-align:left}
#chart{max-width:840px;margin:auto}svg{width:100%;font-size:13px;fill:#435c59}
@media(max-width:650px){main,section{padding:12px}table{font-size:14px}}
</style></head><body><main>
<p>卫戍协议　/　单人规程 20　/　复奏　/　同种子对照</p>
<h1>原版 AlphaArk、第八轮与第十一阶段候选</h1>
<p><strong>第十一阶段候选未晋级，留用第八轮策略。</strong>原版使用 Archettto/alpha-ark 的本地经济模型 v0.3.1 与站位模型 v0.2.0。第八轮和第十一阶段均沿用这两套模型。</p>
<p>第十一阶段候选列展示末轮训练的帕拉斯、萨尔贡和多盟约三个网络在第八轮策略上共同运行的结果。每局最多采用一个分支。选择第八轮作参考，可单独查看本阶段候选带来的变化。</p>
<section><div class="row">
<label>参考策略<select id="reference"></select></label><label>卡池<select id="group"></select></label>
<label>禁用栏包含<select id="ban"></select></label><label>实际不可用<select id="off"></select></label>
<label>候选分支<select id="plan"></select></label><label>表现<select id="filter"></select></label>
<label>种子<input type="search" id="search" inputmode="numeric"></label><button id="reset">重置</button></div>
<p id="status" role="status"></p>
<small>四人同池要求佩佩、凛御银灰、阿米娅和 Mon3tr 都可入池。附属盟约列入禁用栏后仍可能由其他干员激活。</small></section>
<p id="none" hidden>没有匹配的开局。可重置筛选。</p>
<div id="content">
<section><h2>相同开局下的通关与叠层</h2><p id="kept"></p>
<div class="scroll" id="scores"></div>
<p>双通要求主线和隐藏核心都通过。按结算时每项生效盟约单独计算，0–199 为低层，200–500 为中层，501–999 为高层。多高层要求同局至少两项超过 500。其他高层要求精准、灵巧以外至少一项超过 500。</p>
<h2 id="headline"></h2><div class="scroll" id="changes"></div><p id="summary"></p>
<small>配对变化与下方箭头均从当前参考策略指向第十一阶段候选。筛选后的数字只描述所选开局。</small></section>
<section><h2>双通局中的阵容与叠层</h2><div class="scroll" id="focus"></div>
<p>双精锐要求同一开战阵容有两名同名精锐。萨尔贡失效指第 12 回合至少 100 层，到结算时没有正层数。四合院有效要求四人齐备且凛御银灰位于佩佩身后，实际获得身后灵巧加层。四合院 999 还要求结算灵巧满层。</p>
<p id="matched"></p><div class="scroll" id="bonds"></div></section>
<section><h2>逐回合复盘</h2>
<div class="row"><button id="prev">上一局</button><select id="seed" aria-label="选择开局"></select><button id="next">下一局</button><strong id="position"></strong>
<label>追踪盟约<select id="bond"></select></label></div>
<p id="pool"></p><p id="events"></p><div class="scroll" id="game"></div><div id="chart"></div><p id="legend"></p>
<div class="scroll" id="rounds"></div><small>生命、商店等级和层数取回合结算值。展开阵容可查看开战干员，★ 表示精锐。改选栏只列本阶段的额外决策。</small></section>
</div></main>
<script>${helpers}
(${render.toString()})(${rows},${JSON.stringify(plans)})</script></body></html>`;
}

if(process.argv[1]&&pathToFileURL(process.argv[1]).href===import.meta.url){
  const file=new URL('../runs/bond-training/court-11/report.html',import.meta.url);
  writeFileSync(file,elevenReport());
  console.log('已生成第十一阶段离线复盘',file.href);
}
