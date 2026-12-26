const root=document.getElementById('learning');
const esc=s=>String(s??'—').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const fixed=n=>Number.isFinite(n)?n.toFixed(2):'—';
const names={auto:'沿用基础策略',upgrade:'先升商店',duplicate:'优先买同名',transform:'先变换干员',rehearse:'试算站位',
  estelle:'艾丝黛尔',jack:'杰克',mousse:'慕斯'};
const policy=id=>id==='after'?'学习策略':'基础策略';
function action(id){
  if(!id.includes(':')) return names[id]??'未知动作';
  const [pair,layout]=id.split(':');
  return pair.split('-').map(key=>names[key]).join('、')+(layout==='down'?' ↓↓':' ↑→');
}
const heading=`<div class="head"><div><h1>离线强化学习</h1>
  <p>规程 15　/　地图 #05　/　昆图斯　/　频次、折射</p></div>
  <button class="outline" id="rl-refresh">刷新结果</button></div>`;
const commands=`<section class="panel rl-commands"><div class="heading">
  <h2>在本机训练</h2><a href="/learning-guide" target="_blank" rel="noopener">参数和复现说明</a></div>
  <p>在项目目录依次运行。第一条训练 18 局，再用 6 对开局选型。第二条用另外 8 对开局独立验证。按 Ctrl+C 可停止。</p>
  <pre>npm run field:rl -- --train 18 --eval 6 --workers 2 --seed 511001
npm run field:verify -- --eval 8 --workers 2 --seed 541001</pre>
  <p>只有完整训练会更新策略。重复相同种子属于复现。两条命令都只运行本地模拟，页面不会向模拟器发送操作。</p></section>`;

function scores(label,s){
  return `<tr><td>${label}</td><td>${esc(s.wins)} / ${esc(s.games)}</td><td>${esc(s.hidden)} / ${esc(s.reached)}</td>
    <td>${esc(s.hits)}</td><td>${esc(s.median)}</td><td>${esc(s.best)}</td><td>${esc(s.maxPassed)}</td></tr>`;
}
function pairs(title,group){
  if(!group) return '<p>这轮策略还没有完成独立验证。请按下方命令使用新种子复验。</p>';
  const {higher,same,lower,meanDelta,evalSeed,before:{games}}=group;
  return `<div class="rl-pair"><div><b>${title}</b><small>${esc(evalSeed)}–${Number(evalSeed)+games-1}</small></div>
    <div><span>${esc(higher)} 高　${esc(same)} 平　${esc(lower)} 低</span>
    <svg role="img" aria-label="学习策略相对基础策略的层数变化分布" width="100%" height="7" viewBox="0 0 ${Number(games)} 1" preserveAspectRatio="none">
      <rect width="${Number(games)}" height="1" fill="#b46c4f"/>
      <rect width="${Number(higher+same)}" height="1" fill="#d4d7d5"/>
      <rect width="${Number(higher)}" height="1" fill="#218361"/></svg></div>
    <strong>${meanDelta>0?'+':''}${fixed(meanDelta)} 层</strong></div>`;
}
function performance(d){
  const {train,selection:s,holdout:h}=d;
  return `<section class="panel"><div class="heading"><h2>模拟成绩</h2><small>已选用${policy(d.selected)}</small></div>
    <p>使用实机记录 ${esc(d.source)} 的开局重建对局。首波、后续商店和战斗由模拟引擎生成，成绩只适用于这一组条件。</p>
    <div class="scroll"><table><thead><tr><th>阶段</th><th>主关通过 / 局</th><th>隐藏通过 / 进入</th>
      <th>千层通关</th><th>中位层数</th><th>最高层数</th><th>最远回合</th></tr></thead><tbody>
      ${scores('探索训练',train)}
      ${scores('选型 · 基础',s.before)}${scores('选型 · 学习',s.after)}
      ${h?scores('留出 · 基础',h.before)+scores('留出 · 学习',h.after):''}
    </tbody></table></div>
    <p>中位和最高层数只计主关通过的局。探索训练会尝试不同动作，选型决定使用哪套策略。留出局不更新策略。</p>
    <h3>同种子逐局对比</h3>
    ${pairs('选型',s)}${pairs('独立留出',h)}
    <p>每对开局各运行一次基础和学习策略。高、平、低按学习策略的结算层数统计，右侧为全部配对的平均层数差，包含失败局。</p>
    <details><summary>训练参数和奖励</summary>
      <p>记录 ${esc(d.run)} · ${esc(d.version)} · ${esc(d.base)} · 起始种子 ${esc(d.seed)}</p>
      <p>表格 Q 学习更新 ${esc(d.updates)} 次，更新幅度绝对值之和为 ${fixed(d.totalAbsoluteUpdate)}，每局平均奖励 ${fixed(train.reward)}。</p>
      <p>每过一回合 +1，每损失 1 生命扣 0.15 分。生效层数变化除以 100 计入奖励，层数上限为 1500。主关通过 +50，失败 −10，隐藏通过 +8，千层通关 +6。</p>
    </details></section>`;
}
function trace(t){
  if(!t) return '';
  const events={buy:'买',levelUp:'升级',refresh:'刷新',useCommand:'用技能'};
  const label=e=>events[e.method]+(e.detail?' '+esc(e.detail):'');
  return `<section class="panel"><div class="heading"><h2>留出局轨迹</h2><small>种子 ${esc(t.seed)} · ${esc(t.layers)} 层</small></div>
    <p>当前所选策略层数最高的一局。已通过 ${esc(t.passed)} 回合，${t.win?'主关通过':'主关失败'}${t.hidden?'，隐藏通过':''}。单局轨迹只用于复盘。</p>
    <details><summary>查看逐回合购买、商店和生命变化</summary>
      <p>策略列是优先动作。操作列按顺序记录引擎成功执行的购买、升级、刷新和技能，包含基础策略的后续操作。这里没有实机点击记录。</p>
      <div class="scroll"><table><thead><tr><th>回合</th><th>策略</th><th>起始金</th><th>操作</th><th>商店</th><th>生命</th><th>层数</th></tr></thead>
      <tbody>${t.steps.map(s=>`<tr><td>${esc(s.round)}</td><td>${esc(action(s.action))}</td><td>${esc(s.gold)}</td>
        <td class="rl-events">${s.events.map(label).join(' → ')||'—'}</td><td>${esc(s.shop)} → ${esc(s.shopAfter)}</td>
        <td>${esc(s.hp)} → ${esc(s.hpAfter)}</td><td>${esc(s.layersAfter)}</td></tr>`).join('')}</tbody></table></div>
    </details></section>`;
}
function recommendation(a){
  const directions={UP:'↑',DOWN:'↓',LEFT:'←',RIGHT:'→'};
  const plan=a.plan?.map(({name,tile:[row,col,dir]})=>`<div><b>${esc(name)}</b><span>${esc(row)} 行 ${esc(col)} 列　${directions[dir]}</span></div>`).join('');
  return `<div class="rl-result"><small>${policy(a.policy)} · ${esc(a.base)}</small>
    ${plan||`<strong>${esc(action(a.action))}</strong>`}</div>
    <p>${esc(a.intent)}</p>
    <details><summary>比较候选动作</summary>
      <div class="scroll"><table><thead><tr><th>动作</th><th>采样</th><th>Q 值</th></tr></thead>
      <tbody>${a.q.map(c=>`<tr><td>${esc(action(c.id))}${c.id===a.action?' ✓':''}</td>
        <td>${esc(c.visits??0)}</td><td>${fixed(c.value)}</td></tr>`).join('')}</tbody></table></div>
      <p>Q 值估计后续折扣奖励，不能当作通关率。学习策略仅在基础动作和备选动作各采样至少 3 次，且备选高出至少 0.5 分时更换动作。基础策略沿用表中第一项。</p>
    </details>`;
}
function controls(advice){
  const options=n=>Array.from({length:n},(_,i)=>`<option>${i+1}</option>`).join('');
  return `<aside><h2>回合建议</h2><p>手动输入同一开局的状态，按实际可执行的操作勾选。首回合固定为 4 金空场。</p>
    <form id="rl-state">
      <label>回合<select name="round">${options(15)}</select></label>
      <div class="duo"><label>生命<input name="hp" type="number" min="1" required value="24" disabled></label>
        <label>商店等级<select name="shop" disabled>${options(6)}</select></label></div>
      <fieldset hidden><legend>可执行的操作</legend>
        <label><input type="checkbox" name="canUpgrade">金币足够升级商店（低于 4 级）</label>
        <label><input type="checkbox" name="canBuyDuplicate">能买已持有的同名非精锐干员</label>
        <label><input type="checkbox" name="canTransform">能变换手中非精锐且低于六阶的干员</label>
      </fieldset>
    </form>
    <div id="rl-advice" aria-live="polite">${recommendation(advice)}</div>
    <p class="rl-note">强化学习根据模拟对局奖励选择动作。<a href="#field">MuMu 实机</a>页的识别训练用于判断画面场景，两者分别训练。</p>
  </aside>`;
}
async function get(query=''){
  const response=await fetch('/api/learning'+query);
  const data=await response.json();
  if(!response.ok) throw Error(data.error||'无法读取训练记录');
  return data;
}
function listen(run){
  const form=root.querySelector('#rl-state'),out=root.querySelector('#rl-advice');
  const {round,hp,shop,canTransform,canUpgrade,canBuyDuplicate}=form.elements;
  let serial=0;
  form.onsubmit=e=>e.preventDefault();
  form.oninput=async e=>{
    const request=++serial;
    const start=round.value==='1';
    form.querySelector('fieldset').hidden=start;
    hp.disabled=shop.disabled=start;
    if(start){hp.value=24;shop.value=1;}
    canTransform.disabled=Number(round.value)<4;
    canUpgrade.disabled=Number(shop.value)>=4;
    const params=new URLSearchParams({run,round:round.value,hp:hp.value,shop:shop.value});
    for(const input of [canUpgrade,canBuyDuplicate,canTransform]){
      if(input.disabled||e.target===round||e.target===shop) input.checked=false;
      if(input.checked) params.set(input.name,'1');
    }
    if(!form.checkValidity()){out.textContent='生命需要填写正整数。';return;}
    out.textContent='读取策略…';
    try{
      const data=await get('?'+params);
      if(request===serial) out.innerHTML=recommendation(data.advice);
    }catch(error){if(request===serial) out.textContent=error.message;}
  };
}
let loadId=0;
async function show(){
  if(location.hash!=='#learning') return;
  const id=++loadId;
  root.innerHTML=heading+'<p>读取本地训练记录…</p>';
  try{
    const d=await get();
    if(id!==loadId) return;
    root.innerHTML=heading+(d.ready?
      `<div class="grid">${controls(d.advice)}<div class="reports">${performance(d)}${trace(d.trace)}</div></div>`:
      '<p>没有已完成的本地训练。请先在项目目录运行下方命令，再刷新结果。</p>')+commands;
    if(d.ready) listen(d.run);
  }catch(error){
    if(id===loadId) root.innerHTML=heading+`<p role="alert">${esc(error.message)}</p>`+commands;
  }
}
root.addEventListener('click',e=>{if(e.target.id==='rl-refresh') show();});
window.addEventListener('hashchange',show);
show();
