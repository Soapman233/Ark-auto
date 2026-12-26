// Shared by the web replay and the offline trainer. The existing server
// serves this entry point even before its next restart.
export const stackGoal = {cap:999, highAbove:500, lowBelow:200};

// The replay snapshots contain active bonds only, including non-stacking ones.
const noStack = new Set(['调和','协防干员','独行','绝技','maniShip','emptyShip','soloShip','suntShip']);

export function stackLevel(name, n) {
  if (noStack.has(name) || !Number.isInteger(n) || n < 0 || n > stackGoal.cap) return null;
  if (n === stackGoal.cap) return 'capped';
  if (n > stackGoal.highAbove) return 'high';
  return n < stackGoal.lowBelow ? 'low' : 'mid';
}

export function stackProfile(bonds) {
  const profile = {peak:0, high:0, capped:0, mid:0, low:0};
  for (const [name,n] of Object.entries(bonds ?? {})) {
    const level = stackLevel(name,n);
    if (!level) continue;
    profile.peak = Math.max(profile.peak,n);
    profile[level]++;
    if (level === 'capped') profile.high++;
  }
  return profile;
}

// The caller supplies complete seed groups. Classify each main win by its
// highest active stackable bond at settlement, regardless of the chart focus.
export function stackComparison(rows) {
  const stats = {peak:null, high:0, capped:0, mid:0, low:0, total:null};
  for (const r of rows) {
    if (!r.win || r.phase !== 'fit') continue;
    stats.total = Math.max(stats.total ?? 0,r.total);
    const p = stackProfile(r.rounds.at(-1).bonds);
    if (!p.high && !p.mid && !p.low) continue;
    stats.peak = Math.max(stats.peak ?? 0,p.peak);
    if (p.high) stats.high++;
    else if (p.mid) stats.mid++;
    else stats.low++;
    if (p.capped) stats.capped++;
  }
  return stats;
}

if (typeof document !== 'undefined') {
const $ = id => document.getElementById(id);
const esc = value => String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const num = id => $(id).valueAsNumber;
let meta, job, timer, pending=false, selected=-1, selectedRound=-1, lastDraw='';
let showBefore=false;
const field = document.querySelector('fieldset');
const advanced = ['pairs','alpha_econ','alpha_full'];
const label = id => meta.openers[id] ?? id;
const available = id => Object.hasOwn(meta.openers,id) && (!Array.isArray(meta.available) || meta.available.includes(id));
const targetName = id => id === 'total' ? '生效总层数' : id;
const percent = (n,d) => d ? Math.round(100*n/d)+'%' : '—';
const outcome = r => r.hiddenCleared ? '隐藏通关' : r.win ? (r.hiddenReached ? '主首领通关，隐藏未过' : '主首领通关') : r.passed<13 ? '道中出局' : '主首领失败';
const choices = () => field.querySelectorAll('input[type=checkbox]');
const getChoices = () => [...choices()].filter(e=>e.checked).map(e=>e.value);

const levelNames = {capped:'满层',high:'高层',mid:'中层',low:'低层'};
function levelTag(name,n){
  const level=stackLevel(name,n);
  return level ? '（'+levelNames[level]+'）' : '';
}
function stackSummary(bonds){
  const p=stackProfile(bonds);
  if(!p.high && !p.mid && !p.low) return '无生效的可叠层盟约';
  return '单盟约最高 '+p.peak+' 层 · 高层 '+p.high+' 种（含满层 '+p.capped+' 种） · 中层 '+p.mid+' 种 · 低层 '+p.low+' 种';
}
function compareStacks(rows,ranking){
  if(!ranking.some(r=>r.wins)) return '';
  const {cap,highAbove,lowBelow}=stackGoal;
  const body=ranking.map(r=>{
    const s=stackComparison(rows.filter(x=>x.id===r.id));
    return '<tr><td>'+esc(label(r.id))+'</td><td>'+(s.peak??'—')+'</td><td>'+s.high+
      '</td><td>'+s.capped+'</td><td>'+s.mid+'</td><td>'+s.low+'</td><td>'+(s.total??'—')+'</td></tr>';
  }).join('');
  return '<details><summary>通关局的单盟约层数分布</summary>'+
    '<p>按每局终局最高的生效可叠层盟约分档。低层 ＜ '+lowBelow+'，中层 '+lowBelow+'–'+highAbove+
    '，高层 ＞ '+highAbove+'，其中 '+cap+' 为满层。只统计完整对比组，复验局不计入。</p>'+
    '<div class="scroll"><table><thead><tr><th>方案</th><th>单盟约最高</th><th>高层局</th><th>其中满层局</th>'+
    '<th>中层局</th><th>低层局</th><th>最高总层数</th></tr></thead><tbody>'+body+'</tbody></table></div></details>';
}

// Split only completed wins for the selected strategy. Never mix in the verification block.
function compareGrowth(rows){
  const wins=rows.filter(r=>r.win);
  const low=wins.filter(r=>r.total<1000), high=wins.filter(r=>r.total>=1000);
  if(!low.length || !high.length) return '';
  const med=(group,n)=>{
    const values=group.map(r=>r.rounds[n-1].layers).sort((a,b)=>a-b);
    return (values[Math.floor(values.length/2)]+values[Math.floor((values.length-1)/2)])/2;
  };
  const checkpoints=[8,10,12,14].filter(n=>wins.every(r=>r.rounds[n-1]?.round===n));
  if(!checkpoints.length) return '';
  const values=group=>checkpoints.map(n=>'<td>'+med(group,n)+'</td>').join('');
  return '<details><summary>千层局和其他通关局从哪回合拉开差距？</summary>'+
    '<p>仅看本方案通关局，按终局总层数分组。表中为各回合结算总层数的中位数。</p>'+
    '<div class="scroll"><table><thead><tr><th>终局总层数</th>'+
    checkpoints.map(n=>'<th>第 '+n+' 回合</th>').join('')+'</tr></thead><tbody>'+
    '<tr><td>≥ 1000 · '+high.length+' 局</td>'+values(high)+'</tr>'+
    '<tr><td>＜ 1000 · '+low.length+' 局</td>'+values(low)+'</tr></tbody></table></div></details>';
}

function initChoices(){
  for(const [id,name] of Object.entries(meta.openers)){
    const special=advanced.includes(id);
    const el=document.createElement('label');
    const check=document.createElement('input');
    check.type='checkbox';
    check.value=id;
    const text=document.createElement('span');
    text.textContent=name;
    if(!available(id)){
      const reason=document.createElement('small');
      reason.textContent=id.startsWith('alpha_')?'模型未就绪':'暂不可用';
      text.append(reason);
    }
    el.append(check,text);
    $(special?'models':'choices').append(el);
  }
  $('challenge').hidden=!$('models').childElementCount;
}

function error(message='') {
  $('error').textContent = message;
  $('error').hidden = !message;
}
async function api(path, data) {
  const response = await fetch('/api/'+path, data ? {
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)
  } : {});
  const json = await response.json();
  if(!response.ok) throw Error(json.error);
  return json;
}
function setForm(config){
  for (const id of ['level','count','seed','check','goal','target']) $(id).value=config[id];
  for (const box of choices()) box.checked=config.choices.includes(box.value);
}
function controls(){
  const running=job?.status==='running';
  field.disabled = running || pending;
  $('start').hidden = running;
  $('stop').hidden = !running;
  $('stop').disabled = pending;
  $('history').disabled = running || pending || !$('history').options.length;
  $('export').disabled = !job?.rows.length;
  $('preset').disabled = running || pending || !available('band_bonus');
  $('recommended').hidden = !available('alpha_full');
  $('recommended').disabled = running || pending;
  const high=['15','20'].includes($('level').value);
  const allowed=id=>available(id) && (high || !advanced.includes(id));
  for(const input of choices()) if(!allowed(input.value)) input.checked=false;
  const missing=advanced.some(id=>id.startsWith('alpha_') && Object.hasOwn(meta.openers,id) && !available(id));
  $('modelHint').textContent=[
    high?($('level').value==='15'?'规程 15 为离线试验。':''):'切到规程 15 或 20 后可选。',
    missing?'缺少模型时，载入对比会跳过未就绪的方案。':'模型方案仅做本地推理，不在对局中训练。'
  ].join('');
  const n = getChoices().length;
  const count = n*num('count') + num('check');
  $('start').textContent = n && Number.isInteger(count) ? '开始模拟　·　最多 '+count+' 局' : '请选择开局策略';
  $('start').disabled = !meta.ready || !n || n>6 || pending;
  for (const input of choices()) input.disabled = !allowed(input.value) || (n>=6 && !input.checked);
}
function draw(){
  controls();
  if(!job) {
    $('board').innerHTML='<tr><td colspan="7">选择开局策略后开始模拟</td></tr>';
    $('games').hidden=true;
    return;
  }
  const {config:c,rows,live,ranking,chosen,verification:v,status} = job;
  const total=c.count*c.choices.length+c.check;
  const aim=targetName(c.target);
  $('overview').textContent='规程 '+c.level+'　/　'+aim+' ≥ '+c.goal;
  $('status').textContent=({running:'模拟中',done:'已完成',stopped:'已停止',error:'异常停止'})[status]+' · '+rows.length+' 局';
  const doing=live && status==='running';
  $('progress').textContent=status==='running' && job.loading ? '正在加载本地站位模型…' : doing ?
    ((live.task.phase==='test'?'复验':'对比')+' · '+label(live.task.id)+' · 种子 '+live.task.seed+' · '+(live.round?'第 '+live.round+' 回合':'准备中')+'　'+rows.length+' / '+total+' 局已结算') :
    '起始种子 '+c.seed+'　·　'+ranking[0].games+' 组完整开局　·　'+c.choices.length+' 种策略';
  // Match the ranking denominator. Exclude verification and unfinished seed groups.
  const compared=rows.filter(r=>r.phase==='fit').slice(0,ranking[0].games*c.choices.length);
  $('board').innerHTML=ranking.map(r=>{
    const lost=compared.filter(x=>x.id===r.id && !x.win);
    const early=lost.filter(x=>x.passed<13).length;
    return '<tr class="'+(chosen===r.id && r.wins?'best':'')+'"><td>'+esc(label(r.id))+'</td><td>'+
      r.wins+' / '+r.games+'</td><td>'+r.hits+' / '+r.games+'</td><td>'+(r.median ?? '—')+
      '</td><td>'+early+'</td><td>'+(lost.length-early)+'</td><td>'+r.fallback+'</td></tr>';
  }).join('');
  let note='只比较所有候选策略都已结算的种子。未通关局不计入层数中位数。';
  if(chosen){
    const top=ranking[0];
    note='<strong>'+esc(label(chosen))+'</strong>　主首领通关率 '+percent(top.wins,top.games)+'，通关且达标 '+percent(top.hits,top.games)+'，'+(top.reached?'隐藏核心通过 '+top.hidden+' / '+top.reached:'未进入隐藏核心')+'。';
    if(top.wins && c.target==='total'){
      const high=compared.filter(r=>r.id===chosen && r.win && r.layers>=1000).length;
      note+='<br>通关且总层数 ≥ 1000 的有 '+high+' / '+top.games+' 局，通关最高 '+top.best+' 层。';
    }
    if(v.games) note+='<br>新开局复验 '+v.wins+' / '+v.games+' 局通关，'+v.hits+' 局同时达标，通关中位数 '+(v.median??'—')+' 层，自动改选 '+v.fallback+' 局。';
  } else if(status==='done') note='本组所有策略都未通关，已跳过复验。可查看失败局，调整规程等级或开局策略。';
  if(status==='error') note=esc(job.error);
  const rejected = rows.reduce((n,r)=>n+(r.modelStats?.placementFallbacks?.length||0),0);
  if(rejected) note+='<br>有 '+rejected+' 个回合的模型站位未采用，原因见导出记录。';
  if(status!=='running') note+=compareStacks(compared,ranking);
  if(chosen && c.target==='total' && status==='done') note+=compareGrowth(compared.filter(r=>r.id===chosen));
  $('verdict').innerHTML=note;
  if(job.name+':'+rows.length !== lastDraw){
    lastDraw=job.name+':'+rows.length;
    updatePeaks(rows);
    $('empty').hidden=Boolean(rows.length);
    $('games').hidden=!rows.length;
    $('analysis').hidden=!rows.length;
    $('games').replaceChildren(...rows.map((r,i)=>new Option(
      (r.phase==='test'?'复验':'对比')+' · '+r.seed+' · '+label(r.id)+(r.fallback?' → '+r.actual:'')+' · '+r.layers+' 层'+(r.win?'':' · 失败'),i)));
    replay();
  }
}

function viewRecord(peak=''){
  const url=new URL(location.href);
  url.search='';
  if(job && job.status!=='running' && job.rows.length){
    url.searchParams.set('run',job.name);
    if(peak) url.searchParams.set('best',peak);
  }
  history.replaceState(null,'',url);
}
function updatePeaks(rows){
  let total, single;
  rows.forEach((r,index)=>{
    if(!r.win) return;
    if(!total || r.total>total.value) total={index,value:r.total};
    for(const [bond,value] of Object.entries(r.rounds.at(-1).bonds)){
      if(stackLevel(bond,value) && (!single || value>single.value)) single={index,bond,value};
    }
  });
  $('peaks').hidden=!total;
  $('peakBond').hidden=!single;
  function peak(button,record,title,key){
    if(!record) return;
    button.textContent=title+' '+record.value+' 层'+(record.bond?levelTag(record.bond,record.value):'');
    button.onclick=()=>{
      selected=record.index;
      selectedRound=-1;
      showBefore=false;
      $('trend').value=record.bond ?? 'total';
      viewRecord(key);
      replay();
    };
  }
  peak($('peakTotal'),total,'最高总层数','total');
  peak($('peakBond'),single,'最高单盟约 · '+single?.bond,'single');
}
function replay(){
  const rows=job.rows;
  if(!rows.length) return;
  let index=selected;
  if(index<0){
    index=rows.reduce((best,r,i)=>{
      const b=rows[best];
      if(r.win!==b.win) return r.win ? i : best;
      return (r.win ? r.layers>b.layers : r.passed>b.passed) ? i : best;
    },0);
  }
  $('games').value=index;
  const r=rows[index];
  const recorded=r.rounds.every(rr=>rr.before);
  const before=showBefore && recorded;
  const when=before?'开战':'结算';
  $('before').disabled=!recorded;
  $('before').setAttribute('aria-pressed',String(before));
  $('after').setAttribute('aria-pressed',String(!before));
  const focus=$('trend').value || job.config.target;
  $('chartLabel').textContent=recorded?'':'旧记录仅含结算';
  const rounds=r.rounds.map(rr=>{
    const state=before?rr.before:rr;
    const layers=focus==='total'?Object.values(state.bonds).reduce((a,b)=>a+b,0):state.bonds[focus]??0;
    return {...state,round:rr.round,layers};
  });
  const j=selectedRound<0?rounds.length-1:selectedRound;
  const current=rounds[j];
  const name=label(r.id);
  const opener=name===r.actual || advanced.includes(r.id) ? name : name+' · '+r.actual;
  const finalSummary=stackSummary(r.rounds.at(-1).bonds);
  $('brief').innerHTML='<b class="'+(r.win?'win':'loss')+'">'+outcome(r)+'</b><span>'+esc(opener)+' · '+esc(r.stage)+' · '+esc(r.boss)+'</span><span>通过 '+r.passed+' 回合</span><span>终局总计 '+r.total+' 层</span>'+
    (finalSummary?'<span>终局'+finalSummary+'</span>':'');
  const goal=focus===job.config.target?job.config.goal:0;
  const ymax=Math.ceil(Math.max(goal,...rounds.map(v=>v.layers),10)/50)*50;
  const y=v=>174-142*v/ymax;
  const width=680, pitch=(width-40)/rounds.length, bar=Math.min(26,pitch*.62);
  let chart='<svg viewBox="0 0 680 190" role="img" aria-label="每回合'+when+esc(targetName(focus))+'">';
  for(const v of [0,ymax/2,ymax]){
    chart+='<path d="M36 '+y(v)+'H678" stroke="#e8e9e8"/><text x="0" y="'+(y(v)+4)+'">'+v+'</text>';
  }
  if(goal) chart+='<path d="M36 '+y(goal)+'H678" stroke="#599d83" stroke-dasharray="5 4"/>';
  rounds.forEach((rr,i)=>{
    const x=36+pitch*(i+.5);
    chart+='<g data-r="'+i+'"><title>第 '+rr.round+' 回合，'+rr.layers+' 层</title><rect x="'+(x-pitch/2)+'" y="8" width="'+pitch+'" height="170" fill="transparent"/><rect class="bar '+(i===j?'chosen':'')+'" x="'+(x-bar/2)+'" y="'+y(rr.layers)+'" width="'+bar+'" height="'+(174-y(rr.layers))+'" rx="3"/><text class="'+(i===j?'value':'')+'" text-anchor="middle" x="'+x+'" y="'+(y(rr.layers)-7)+'">'+rr.layers+'</text></g>';
  });
  $('chart').innerHTML=chart+'</svg>';
  $('rounds').innerHTML=rounds.map((rr,i)=>'<button class="'+(i===j?'picked':'')+'" data-r="'+i+'" aria-label="第 '+rr.round+' 回合">'+rr.round+'</button>').join('');
  const bonds=Object.entries(current.bonds).map(([name,n])=>esc(name)+' '+n+levelTag(name,n)).join('　');
  const summary=stackSummary(current.bonds);
  const total=focus==='total'?'':'　·　总计 '+Object.values(current.bonds).reduce((a,b)=>a+b,0)+' 层';
  const tag=focus==='total'?'':Object.hasOwn(current.bonds,focus)?levelTag(focus,current.layers):'（未生效）';
  $('lineup').innerHTML='<strong>第 '+current.round+' 回合'+when+'　'+esc(targetName(focus))+' '+current.layers+' 层'+tag+total+
    '　·　生命 '+current.hp+'　·　商店 '+current.shop+' 级</strong>'+(summary?'<p>'+summary+'</p>':'')+
    '<p>'+(bonds||'暂无生效盟约')+'</p><p>场上　'+(current.units.map(esc).join('　')||'无在场干员')+'</p>';
}
async function syncHistory(){
  const {names}=await api('runs');
  $('history').replaceChildren(...names.map(name=>{
    const d=new Date(Number(name.slice(0,13)));
    return new Option('历史　'+d.toLocaleString('zh-CN',{hour12:false}),name);
  }));
  if(job) $('history').value=job.name;
  controls();
}
function follow(){
  clearTimeout(timer);
  if(job?.status!=='running') return;
  timer=setTimeout(async()=>{
    try {
      job=await api('run');
      error();draw();
      if(job.status!=='running') await syncHistory();
    } catch(e){error('更新失败，正在重试。'+e.message);}
    follow();
  },900);
}
async function change(path,data,peak){
  clearTimeout(timer);pending=true;controls();error();
  try{
    job=await api(path,data);
    selected=selectedRound=-1;
    lastDraw='';
    if(job) {
      setForm(job.config);
      $('trend').value=job.config.target;
    }
    draw();await syncHistory();
    if(path!=='run') viewRecord();
    if(job && !$('peaks').hidden && job.status!=='running'){
      if(peak==='total') $('peakTotal').click();
      if(peak==='single' && !$('peakBond').hidden) $('peakBond').click();
    }
  }catch(e){error(e.message);}
  finally{pending=false;controls();follow();}
}
$('setup').oninput=controls;
$('recommended').onclick=()=>{
  setForm({level:20,seed:1+Math.floor(Math.random()*1e9),count:1,check:0,
    goal:1000,target:'total',choices:['alpha_full']});
  controls();
};
$('preset').onclick=()=>{
  setForm({level:20,seed:8201,count:4,check:0,goal:300,target:'total',
    choices:['band_bonus',...advanced].filter(available)});
  controls();
};
$('setup').onsubmit=e=>{
  e.preventDefault();
  change('start',{level:Number($('level').value),seed:num('seed'),count:num('count'),goal:num('goal'),
    target:$('target').value,choices:getChoices(),check:num('check')});
};
$('stop').onclick=()=>change('stop',{name:job.name});
$('history').onchange=()=>change('run?name='+encodeURIComponent($('history').value));
$('games').onchange=()=>{selected=Number($('games').value);selectedRound=-1;viewRecord();replay();};
$('trend').onchange=()=>{selected=Number($('games').value);viewRecord();replay();};
$('before').onclick=$('after').onclick=e=>{
  showBefore=e.currentTarget.id==='before';
  selected=Number($('games').value);
  replay();
};
$('rounds').onclick=$('chart').onclick=e=>{
  const el=e.target.closest('[data-r]');
  if(el){selected=Number($('games').value);selectedRound=Number(el.dataset.r);replay();}
};
$('export').onclick=()=>{
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([JSON.stringify(job,null,2)],{type:'application/json'}));
  a.download='Ark-Auto-N'+job.config.level+'-'+job.config.seed+'.json';a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};

function article(content){
  const inline=line=>esc(line)
    .replace(/\[([^\]]+)\]\((https:\/\/[^)]+)\)/g,'<a target="_blank" rel="noopener" href="$2">$1</a>')
    .replace(/\[([^\]]+)\]\(攻略清单.md\)/g,'<a href="#guides">$1</a>')
    .replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>').replace(/\x60/g,'');
  let html='',table=false;
  for (const line of [...content.split('\n'),'']){
    if(line.startsWith('|')){
      if(/^\|[- |:]+\|/.test(line)) continue;
      if(!table) html+='<div class="scroll"><table>';
      const cell=table?'td':'th';
      html+='<tr>'+line.trim().slice(1,-1).split('|').map(c=>'<'+cell+'>'+inline(c.trim())+'</'+cell+'>').join('')+'</tr>';
      table=true;
    }else{
      if(table){html+='</table></div>';table=false;}
      if(!line.trim()) continue;
      const tag=line.startsWith('# ')?'h1':line.startsWith('## ')?'h2':'p';
      html+='<'+tag+'>'+inline(line.replace(/^(##? |- )/,''))+'</'+tag+'>';
    }
  }
  return html;
}
async function page(){
  const id=['references','guides','plan','field','learning'].includes(location.hash.slice(1))?location.hash.slice(1):'lab';
  document.querySelectorAll('nav button').forEach(btn=>btn.classList.toggle('selected',btn.dataset.page===id));
  $('lab').hidden=id!=='lab';$('field').hidden=id!=='field';$('learning').hidden=id!=='learning';
  $('docs').hidden=['lab','field','learning'].includes(id);
  if(!$('docs').hidden) $('docs').innerHTML=article(await (await fetch('/'+id)).text());
  window.scrollTo(0,0);
}
document.querySelectorAll('nav button').forEach(btn=>btn.onclick=()=>location.hash=btn.dataset.page);
window.onhashchange=page;
await page();
try{
  meta=await api('init');
  $('engine').textContent=meta.ready?'本地引擎已连接':'未安装引擎';
  $('engine').classList.toggle('ok',meta.ready);
  for(let n=1;n<=20;n++) $('level').add(new Option('规程 '+n,n));
  $('trend').add(new Option('生效总层数','total'));
  for(const name of meta.targets){
    $('target').add(new Option(name,name));
    $('trend').add(new Option(name,name));
  }
  initChoices();
  setForm({level:5,seed:310,goal:200,count:4,check:3,target:'total',choices:['band_bonus','band_bond','band_limit']});
  const params=new URLSearchParams(location.search);
  const desired=params.get('run');
  const saved=desired?await api('runs'):null;
  if(saved && !saved.running && saved.names.includes(desired)){
    await change('run?name='+encodeURIComponent(desired),undefined,params.get('best'));
  }else{
    await change('run');
    if(desired) viewRecord();
  }
  if(available('alpha_full') && job?.status!=='running') $('recommended').click();
  if(!meta.ready) error('请运行 python setup.py 安装网页模拟引擎，再重启服务。');
}catch(e){error(e.message);}
}
