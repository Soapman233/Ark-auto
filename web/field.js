// Live status reads saved logs. Capture and annotation are independent controls.
const root = document.getElementById('field');
const el = name => root.querySelector('#field-' + name);
const scenes = {
  terminal:'终端', lobby:'卫戍协议大厅', difficulty:'难度选择', briefing:'作战简报',
  strategy:'策略选择', squad:'自选编队', shop:'商店与准备', battle:'战斗',
  bounty:'悬赏决策', result:'结算', unknown:'无法判断'
};
const sceneName = key => Object.hasOwn(scenes,key) ? scenes[key] : scenes.unknown;
const prompt = '只核对 Ark-Auto 预览区当前这张 MuMu 截图。请列出能看清的场景、回合、生命、商店等级、各生效盟约及层数。若是结算画面，请核对通关结果。看不清的地方标为不确定。仅回复核对结果，不点击、不输入、不切换窗口。';
const dateFormat = new Intl.DateTimeFormat('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
const time = value => Number.isFinite(new Date(value).getTime()) ? dateFormat.format(new Date(value)) : '时间未知';
const drafts = new Map();
let frames = [], current, form, task, timer, auto = false, follow = true, loaded = false;
const onPage = () => location.hash === '#field';

function setup(){
  root.innerHTML = `
    <div class="head">
      <div><h1>MuMu <span>·</span> 实机记录</h1><p>对局进度只读本地日志。采样按钮通过 MAA 的 ADB 读取画面。</p></div>
      <div class="field-actions">
        <button class="outline" id="field-refresh">刷新</button>
        <button class="outline" id="field-train" title="从已核对的画面学习场景类别，不训练买牌或站位">训练场景识别</button>
        <button class="outline" id="field-auto" aria-pressed="false">每 8 秒采样</button>
        <button class="primary" id="field-capture">采集一张</button>
      </div>
    </div>
    <section class="panel field-live" id="field-ladder" hidden>
      <div id="field-ladder-top"></div>
      <details><summary>近期实机对局与耗时</summary>
        <div class="scroll" id="field-ladder-games"></div>
        <p>推理取本局单次决策的中位数，整备取最近一次提交准备前的用时。单人局中的时限来自对应回合的多人配置。断点恢复可能只记录后半段。</p>
      </details>
    </section>
    <section class="panel field-live" id="field-live" hidden>
      <div id="field-live-summary"></div>
      <details id="field-live-history"><summary>查看各回合最后记录</summary>
        <div id="field-live-rows"></div>
      </details>
    </section>
    <div class="field-summary">
      <span id="field-counts">正在读取本地样本…</span>
      <span id="field-state" role="status"></span>
    </div>
    <div id="field-error" role="alert" hidden></div>
    <div class="field-layout">
      <section class="panel">
        <div class="heading"><h2>截图预览</h2>
          <div class="field-history">
            <select aria-label="采样历史" id="field-history" disabled></select>
            <button id="field-latest" disabled>查看最新</button>
          </div>
        </div>
        <div class="field-screen">
          <p id="field-empty">先在 MuMu 中打开卫戍协议，再点「采集一张」。</p>
          <img id="field-image" alt="当前 MuMu 画面样本" hidden>
        </div>
        <div id="field-observation" hidden>
          <div class="field-meta"><span id="field-info"></span>
            <a id="field-open" target="_blank" rel="noopener noreferrer">查看原图 ↗</a>
          </div>
          <h3>自动识别</h3>
          <p id="field-reading"></p><p id="field-cards"></p><p id="field-hints"></p>
          <div id="field-context" hidden>
            <strong id="field-actual"></strong> <button type="button" id="field-proof">查看技能截图</button>
            <p id="field-comparison"></p>
          </div>
        </div>
        <div class="field-assist">
          <div class="heading"><h3>Skydive 辅助复核</h3><button class="outline" id="field-copy" disabled>复制复核提示</button></div>
          <p id="field-clipboard" role="status">只复制文字。需要复核时，将提示粘贴到 Skydive。</p>
          <textarea id="field-prompt" aria-label="Skydive 复核提示" readonly hidden></textarea>
        </div>
      </section>
      <aside>
        <div class="heading"><h2>核对标注</h2><span id="field-flag"></span></div>
        <p class="field-note">对照截图修正识别结果。无法确认的数值留空。</p>
        <form id="field-form" autocomplete="off">
          <label>场景<select name="scene" required></select></label>
          <div class="field-numbers">
            <label>回合<input name="round" type="number" min="1" max="15" step="1"></label>
            <label>生命<input name="hp" type="number" min="0" step="1"></label>
            <label>商店等级<input name="shop" type="number" min="0" step="1"></label>
          </div>
          <label>生效盟约与层数 <small id="field-sum"></small>
            <textarea name="bonds" rows="3" placeholder="精准 120&#10;奥术 85"></textarea>
          </label>
          <p>每行填一个盟约名和层数，用空格分隔。</p>
          <label>对局编号<input name="matchId" placeholder="选填，同一局使用相同编号"></label>
          <label id="field-outcome" hidden>通关结果<select name="outcome">
            <option value="">无法确认</option><option value="loss">未通关</option>
            <option value="main">主首领通关</option><option value="hidden">隐藏核心通关</option>
          </select></label>
          <button class="primary" id="field-save" type="submit" disabled>保存标注</button>
          <p id="field-message" role="status"></p>
        </form>
      </aside>
    </div>`;
  form = el('form');
  for (const [id,label] of Object.entries(scenes)) form.elements.scene.add(new Option(label,id));
  el('refresh').onclick = () => { request('list'); readLive(); };
  el('train').onclick = () => request('train');
  el('capture').onclick = () => request('capture');
  el('auto').onclick = () => {
    if (auto) return stopAuto();
    auto = true;
    request('capture');
  };
  el('history').onchange = () => choose(el('history').value);
  el('latest').onclick = () => choose(frames[0]?.id);
  el('copy').onclick = copyPrompt;
  form.oninput = () => {
    if (!current) return;
    drafts.set(current.id,Object.fromEntries(new FormData(form)));
    el('message').textContent = '';
    syncForm();
  };
  form.onsubmit = event => {
    event.preventDefault();
    if (!current || task || !loaded) return;
    try {
      const fields = form.elements;
      const data = {id:current.id,scene:fields.scene.value};
      for (const key of ['round','hp','shop']){
        if (fields[key].value !== '') data[key] = fields[key].valueAsNumber;
      }
      if (fields.matchId.value.trim()) data.matchId = fields.matchId.value.trim();
      if (data.scene === 'result' && fields.outcome.value) data.outcome = fields.outcome.value;
      if (fields.bonds.value.trim()) data.bonds = parseBonds(fields.bonds.value);
      request('label',data);
    } catch(err) {
      el('message').textContent = err.message;
      form.elements.bonds.focus();
    }
  };
  controls();
}

function parseBonds(input){
  const bonds = {};
  for (const line of input.trim().split(/[\n,，;；]+/u)){
    if (!line.trim()) continue;
    const match = /^([\p{Script=Han}]+)\s*(?:[：:=]\s*)?(\d+)$/u.exec(line.trim());
    if (!match || !Number.isSafeInteger(Number(match[2]))) throw Error('请按“精准 120”的格式填写各盟约。');
    if (Object.hasOwn(bonds,match[1])) throw Error(match[1]+' 重复填写，请核对。');
    bonds[match[1]] = Number(match[2]);
  }
  return bonds;
}
function syncForm(){
  el('flag').textContent = !current ? '暂无样本' : drafts.has(current.id) ? '未保存' :
    !current.label ? '待核对' : current.label.scene === current.scene ? '场景一致' : '场景已修正';
  el('outcome').hidden = form.elements.scene.value !== 'result';
  try {
    const values = Object.values(parseBonds(form.elements.bonds.value));
    el('sum').textContent = values.length ? '合计 '+values.reduce((sum,n)=>sum+n,0)+' 层' : '';
  } catch { el('sum').textContent = '请核对格式'; }
}
function choose(id){
  const row = frames.find(f=>f.id===id);
  if (!row) return;
  follow = row === frames[0];
  el('history').value = row.id;
  const changed = current?.id !== id;
  current = row;
  const obs = row.observation ?? {};
  if (changed || !loaded){
    loaded = false;
    const img = new Image();
    img.id = 'field-image';
    img.alt = sceneName(row.scene)+' · '+time(row.capturedAt);
    img.hidden = true;
    el('image').replaceWith(img);
    el('empty').hidden = false;
    el('empty').textContent = '加载截图…';
    img.onload = () => {
      if (img !== el('image')) return;
      loaded = true;
      img.hidden = false;
      el('empty').hidden = true;
      controls();
    };
    img.onerror = () => {
      if (img !== el('image')) return;
      stopAuto();
      el('empty').textContent = '截图加载失败，点击刷新重试。';
    };
    img.src = '/api/field/frame?id='+encodeURIComponent(row.id);
    el('open').href = img.src;
    el('clipboard').textContent = '只复制文字。需要复核时，将提示粘贴到 Skydive。';
    el('prompt').hidden = true;
  }
  el('observation').hidden = false;
  el('info').textContent = time(row.capturedAt)+'　·　'+row.width+' × '+row.height;
  const summary = [sceneName(row.scene)];
  for (const [key,name] of Object.entries({level:'规程',round:'回合',hp:'生命',gold:'金币',shop:'商店等级',slots:'剩余部署位',candidate:'候选策略',strategy:'实际策略'})){
    if (obs[key] != null && obs[key] !== '') summary.push(name+' '+obs[key]);
  }
  el('reading').textContent = summary.join('　·　');
  el('cards').textContent = obs.cards?.length ? '卡牌　'+obs.cards.join('　') : '';
  const group = row.label?.matchId ? frames.filter(f=>f.label?.matchId===row.label.matchId) : [];
  const proof = group.find(f=>f.label.scene==='shop' && f.observation?.strategy);
  const preview = group.find(f=>f.label.scene==='strategy' && f.observation?.candidate);
  el('context').hidden = !proof;
  if (proof){
    el('actual').textContent = '同局技能详情 · '+proof.observation.strategy;
    el('proof').hidden = row===proof;
    el('proof').onclick = ()=>choose(proof.id);
    el('comparison').textContent = preview && preview.observation.candidate!==proof.observation.strategy
      ? '选择时预览了'+preview.observation.candidate+'，实际为'+proof.observation.strategy+'。本局按实际策略复盘。' : '';
  }
  el('hints').textContent = obs.hints?.join('　') || '';
  if(obs.visualCheck){
    const {scene,samples}=obs.visualCheck;
    el('hints').textContent += '　画面分类模型（'+samples+' 张训练图）判断为「'+sceneName(scene)+'」'+(scene===row.scene?'。':'，请复核。');
  }
  const draft = drafts.get(row.id);
  // An in-flight capture can finish after the user starts typing. Preserve focus and selection.
  if (changed || !draft) {
    const label = row.label ?? {scene:row.scene,round:obs.round,hp:obs.hp,shop:obs.shop};
    for (const key of ['scene','round','hp','shop','matchId','outcome']) form.elements[key].value = (draft ?? label)[key] ?? '';
    form.elements.bonds.value = draft?.bonds ?? Object.entries(label.bonds ?? {}).map(([name,n])=>name+' '+n).join('\n');
    el('message').textContent = draft ? '已恢复此图的草稿。' : '';
  }
  syncForm();
  controls();
}

function update(data,mode){
  const previous = current?.id;
  const old = new Set(frames.map(row=>row.id));
  frames = [...new Map(data.frames.map(row=>[row.id,row])).values()];
  if (mode==='label') drafts.delete(previous);
  el('counts').textContent = '共 '+frames.length+' 张　·　已核对 '+data.labeled+' 张　·　场景一致 '+data.agreed+' 张';
  el('history').replaceChildren(...frames.map(row=>new Option(
    time(row.capturedAt)+' · '+sceneName(row.label?.scene ?? row.scene)+(row.label?' · 已核对':''),row.id
  )));
  if (!frames.length){
    current = undefined;
    loaded = false;
    form.reset();
    el('image').hidden = el('observation').hidden = true;
    el('empty').hidden = false;
    el('empty').textContent = '先在 MuMu 中打开卫戍协议，再点「采集一张」。';
    syncForm();
    return;
  }
  const hold = previous && (!follow || drafts.has(previous) || mode==='label' || form.contains(document.activeElement));
  const selected = hold && frames.some(f=>f.id===previous) ? previous : frames[0].id;
  choose(selected);
  if (mode==='label') el('message').textContent = '标注已保存到本机。';
  if (mode==='train') el('state').textContent = '用 '+data.model.count+' 张图学习了 '+data.model.classes.length+' 类场景。下次采集时用于复核。';
  if (mode==='capture'){
    const duplicate = frames.every(f=>old.has(f.id));
    el('state').textContent = duplicate ? '没有新增样本' : selected===frames[0].id ? '采集完成' : '已采集新图，保留当前核对画面';
  }
}

function controls(){
  const busy = Boolean(task);
  el('capture').disabled = el('refresh').disabled = busy || auto;
  el('train').disabled = busy || auto || !frames.some(f=>f.label);
  el('auto').disabled = busy && !auto;
  el('auto').setAttribute('aria-pressed',String(auto));
  el('auto').textContent = auto ? '停止自动采样' : '每 8 秒采样';
  el('history').disabled = !frames.length || task?.mode==='label';
  el('latest').disabled = el('history').disabled || current?.id===frames[0]?.id;
  el('copy').disabled = !loaded;
  for (const input of form.elements) input.disabled = !current || task?.mode==='label';
  el('save').disabled = !loaded || busy;
  el('save').textContent = task?.mode==='label' ? '保存中…' : '保存标注';
}
function stopAuto(){
  clearTimeout(timer);
  if (auto) el('state').textContent = task?.mode==='capture' ? '当前截图完成后停止' : '已停止自动采样';
  auto = false;
  controls();
}
async function request(mode,body={}){
  if (task || !onPage()) return;
  clearTimeout(timer);
  const controller = new AbortController();
  task = {mode,controller};
  const timeout = setTimeout(()=>controller.abort(),45000);
  el('error').hidden = true;
  el('state').textContent = {list:'正在刷新…',train:'正在用已核对的样本训练场景识别…',capture:'正在采集…',label:'正在保存…'}[mode];
  controls();
  try {
    const init = mode==='list' ? {} : {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)};
    const response = await fetch('/api/field'+(mode==='list'?'':'/'+mode),{...init,signal:controller.signal,cache:'no-store'});
    const data = await response.json();
    if (!response.ok || !Array.isArray(data.frames)) throw Error(data.error || '无法读取本地样本。');
    if (task?.controller!==controller) return;
    el('state').textContent = '';
    update(data,mode);
  } catch(err){
    if (task?.controller!==controller) return;
    stopAuto();
    el('state').textContent = '';
    el('error').textContent = controller.signal.aborted ? '请求超时，请刷新核对本地记录。' : err.message;
    el('error').hidden = false;
  } finally {
    clearTimeout(timeout);
    if (task?.controller===controller){
      task = null;
      controls();
      if (auto && onPage()) timer = setTimeout(()=>request('capture'),8000);
    }
  }
}
async function copyPrompt(){
  try {
    await navigator.clipboard.writeText(prompt);
    el('clipboard').textContent = '已复制复核提示。粘贴到 Skydive 后可核对当前截图。';
    el('prompt').hidden = true;
  } catch {
    el('clipboard').textContent = '浏览器未允许自动复制，请手动复制下方文字。';
    el('prompt').value = prompt;
    el('prompt').hidden = false;
    el('prompt').select();
  }
}

let liveTimer,liveTask,lastBody;
const liveScene=key=>({inspect:'查看干员',facing:'调整朝向',deploy:'部署',popup:'提示窗口',
  equipment:'装备',offer:'奖励选择',tactics:'战术决策'})[key]??sceneName(key);
const textValue=value=>String(value??'—').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const liveAction=kind=>({
  auto:'沿用基础策略',upgrade:'优先升级商店',duplicate:'优先买同名',transform:'变换干员',rehearse:'试算站位',
  abstain:'未采纳模型输出',sell:'出售',buy:'购买',offer:'领取奖励',refresh:'刷新',level:'升级商店',
  field:'上场',bench:'撤下',end:'结束经济决策',equip:'装备',link:'调整站位关联',freeze:'锁店',command:'使用技能',
  go:'开始回合',roll:'刷新',reward:'领取奖励',opening:'开局双买',pause:'暂停核对'
})[kind]??(kind?.includes(':')?'开局双买':'未确认');
function policyText(policy){
  if(!policy) return ['—','—','—'];
  const {q,alpha,guard}=policy;
  return [liveAction(q.action),
    [liveAction(alpha.kind),alpha.name,alpha.target?'→ '+alpha.target:''].filter(Boolean).join(' '),
    [guard.action==='equip'?'购买后核对装备':liveAction(guard.action),...guard.names].join(' ')];
}
function liveDecisions(row){
  if(!row) return '<h3>决策记录</h3><p>本局还没有记录模型建议。</p>';
  const p=row.policy,[q,a,g]=policyText(p);
  const data=p.q.visits!=null?'采样 '+p.q.visits+' 次 · Q 值 '+textValue(p.q.value):'';
  const weight=p.alpha.weight==null?'':'候选权重 '+(100*p.alpha.weight).toFixed(1)+'%';
  return `<h3>最近决策 · 第 ${row.round} 回合</h3>
    <dl><dt>Q 学习</dt><dd>${textValue(q)}<small>${data}</small></dd>
    <dt>Alpha</dt><dd>${textValue(a)}<small>${weight}</small></dd>
    <dt>守卫规则</dt><dd><b>${textValue(g)}</b><small>${p.guard.execute?'执行模式，尚需核对动作结果':'只生成建议'}</small></dd></dl>`;
}
function liveShop(row,bondsRow){
  if(!row) return '<h3>商店与盟约</h3><p>本局还没有可用的商店记录。</p>';
  const s=row.shop,b=bondsRow?.bonds;
  const cards=s.cards.map(c=>textValue(c.name)+(c.cost!=null?' '+c.cost+' 金':'')).join('、');
  return `<h3>最近商店 · 第 ${row.round} 回合</h3>
    <p>${s.level??'—'} 级　${s.gold??'—'} 金　空位 ${s.slots??'—'}</p>
    <p>${cards||'未读到卡片'}</p>
    ${b?`<h3>第 ${bondsRow.round} 回合可见盟约 · ${b.sum} 层</h3>
    <p>${Object.entries(b.values).map(([name,n])=>textValue(name)+' '+n).join('　')}</p>`:
    '<p>暂未识别到可见盟约。</p>'}`;
}
function liveRoster(roster){
  if(!roster) return '<h3>阵容</h3><p>本局还没有保存阵容。</p>';
  const arrow={U:'↑',D:'↓',R:'→',L:'←',unknown:'·'};
  return `<h3>阵容 · 第 ${roster.round} 回合</h3>
    <ul>${roster.board.map(u=>`<li><small>${textValue(u.tile)} ${arrow[u.face]}</small>
      <span>${textValue(u.name)}</span><small>${u.skill?'S'+u.skill:'—'}</small></li>`).join('')}</ul>
    <p>手牌　${roster.hand.map(textValue).join('、')||'空'}${roster.skillRound?'　上次变换 R'+roster.skillRound:''}</p>`;
}
function liveHistory(rows){
  return `<p>每回合分别保留最后一次观测、商店和决策。可见层数是画面中识别到的盟约之和。模型权重不能当作胜率，规则决策也不能证明操作成功。</p>
    <div class="scroll"><table><thead><tr><th>回合</th><th>最后画面</th><th>生命</th>
      <th>商店 / 金币</th><th>可见层数</th><th>Q 学习</th><th>Alpha</th><th>守卫规则</th></tr></thead>
    <tbody>${rows.slice().reverse().map(r=>`<tr><td>${r.round}</td><td>${textValue(liveScene(r.latest.scene))}</td>
      <td>${r.latest.hp??'—'}</td><td>${r.shop?r.shop.level??'—':'—'} / ${r.shop?.gold??'—'}</td>
      <td>${r.bonds?.sum??'—'}</td>${policyText(r.policy).map(value=>`<td>${textValue(value)}</td>`).join('')}</tr>`).join('')}
    </tbody></table></div>`;
}
function renderLadder(data){
  const current=data?.latest;
  el('ladder').hidden=!current;
  if(!current) return;
  const title=r=>r.level?'规程 '+textValue(r.level):'联合模拟';
  const outcome=r=>r.outcome==='completed'?(r.passedRounds===15?'隐藏关通关':'主关通关'):
    r.outcome==='interrupted'?'未通关':textValue(r.decision??'未结算');
  const clock=(n,scale,unit)=>Number.isFinite(n)?(n/scale).toFixed(1)+' '+unit:'—';
  const timeMs=n=>clock(n,1,'毫秒'), timeSec=n=>clock(n,1000,'秒');
  const metrics=[['当前记录',outcome(current)],['模型推理中位',timeMs(current.inferMs)],
    ['最近整备',timeSec(current.prepMs)],['本回合多人时限',Number.isFinite(current.prepBudget)?current.prepBudget+' 秒':'—']];
  el('ladder-top').innerHTML=`<div class="heading"><h2>${title(current)}　${textValue(current.model)}${current.round?'　回合 '+textValue(current.round):''}${current.hp!=null?'　生命 '+textValue(current.hp):''}</h2>
    <small>${current.at?time(current.at)+' 记录　':''}每 5 秒更新</small></div>
    <dl class="ladder-metrics">${metrics.map(([k,v])=>`<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>`;
  el('ladder-games').innerHTML=`<table><thead><tr><th>记录时间</th><th>模式</th><th>模型</th><th>状态</th>
    <th>通过回合</th><th>模型推理中位</th><th>最近整备</th></tr></thead><tbody>${data.games.map(r=>
    `<tr><td>${time(r.at)}</td><td>${title(r)}</td><td>${textValue(r.model)}</td><td>${outcome(r)}</td>
      <td>${textValue(r.passedRounds)}</td><td>${timeMs(r.inferMs)}</td><td>${timeSec(r.prepMs)}</td></tr>`).join('')}</tbody></table>`;
}
function renderLive(data){
  renderLadder(data.ladder);
  el('live').hidden=!data.ready&&!data.partial;
  if(el('live').hidden) return;
  const now=data.latest,rows=data.rounds??[];
  const label={loss:'已核实未通关',main:'已核实主关通过',hidden:'已核实隐藏通过'}[data.outcome]??
    (data.observedResult?'已见结算画面，结果未核实，不计胜负':'尚无已核实的终局，不计胜负');
  const observation=[now?.round?'第 '+now.round+' 回合':'',now?liveScene(now.scene):'无完整观测',
    now?.hp!=null?'生命 '+now.hp:''].filter(Boolean).join('　');
  el('live-summary').innerHTML=`<div class="heading"><h2>${data.ladder?.latest?'早期实机记录':'实机对局'}　${textValue(observation)}</h2>
    <small>${now?.at?time(now.at)+' 记录　':''}每 5 秒读取本地日志</small></div>
    <p class="live-outcome">${label}。${data.partial?'部分日志未能读取。':''}</p>
    <div class="live-grid">
      <div>${liveShop(rows.findLast(r=>r.shop),rows.findLast(r=>r.bonds))}</div>
      <div>${liveDecisions(rows.findLast(r=>r.policy))}</div>
      <div>${liveRoster(data.roster)}</div>
    </div>`;
  el('live-history').hidden=!rows.length;
  const offset=el('live-rows').querySelector('.scroll')?.scrollLeft??0;
  el('live-rows').innerHTML=liveHistory(rows);
  el('live-rows').querySelector('.scroll').scrollLeft=offset;
}
function stopLive(){
  clearTimeout(liveTimer);
  liveTask?.abort();
  liveTask=null;
}
async function readLive(){
  if(!onPage()||document.hidden||liveTask) return;
  clearTimeout(liveTimer);
  const controller=liveTask=new AbortController();
  const timeout=setTimeout(()=>controller.abort(),6500);
  try{
    const res=await fetch('/api/field/live',{cache:'no-store',signal:controller.signal});
    if(!res.ok) throw Error();
    const body=await res.text();
    if(controller!==liveTask||body===lastBody) return;
    renderLive(JSON.parse(body));
    lastBody=body;
  }catch{
    if(controller!==liveTask) return;
    lastBody=null;
    el('live').hidden=false;
    el('live-summary').textContent='本地对局日志暂时不可用，稍后自动重试。';
    el('live-history').hidden=true;
  }finally{
    clearTimeout(timeout);
    if(controller===liveTask){
      liveTask=null;
      if(onPage()&&!document.hidden) liveTimer=setTimeout(readLive,5000);
    }
  }
}

function leave(){
  stopLive();
  if (!form) return;
  stopAuto();
  task?.controller.abort();
  task = null;
}
function route(){
  if (!onPage()) return leave();
  if (!form) setup();
  request('list');
  readLive();
}
window.addEventListener('hashchange',route);
window.addEventListener('pagehide',leave);
window.addEventListener('pageshow',event=>{ if (event.persisted) route(); });
document.addEventListener('visibilitychange',()=>{
  if(document.hidden){
    if(auto) stopAuto();
    stopLive();
  }else if(onPage()) readLive();
});
route();
