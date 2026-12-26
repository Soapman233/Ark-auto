import {rank,modeName,combine,launchBlock} from './recommend.mjs';
import {icon as i,blueprint} from './icons.mjs';
const $=s=>document.querySelector(s);
const host=window.chrome?.webview, modal=$('dialog'), main=$('main');
const esc=s=>String(s??'').replace(/[&<>'"]/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[m]));
const requests=new Map();
let seq=0, toastTimer;
function call(action,payload={}){
 return new Promise((resolve,reject)=>{
  if(!host)return reject(Error('请从项目目录启动卫戍助手。'));
  requests.set(++seq,{resolve,reject});host.postMessage({id:seq,action,payload});
 });
}
host?.addEventListener('message',({data})=>{
 const cb=requests.get(data.id);
 if(!cb)return;
 requests.delete(data.id);
 if(data.error)cb.reject(Error(data.error));else cb.resolve(data.result);
});
function notice(message){
 const n=$('#notice');n.textContent=message;n.hidden=false;
 clearTimeout(toastTimer);toastTimer=setTimeout(()=>n.hidden=true,5200);
}
const button=(action,content,cls='',attrs='')=>`<button type="button" class="${cls}" data-do="${action}" ${attrs}>${content}</button>`;
function dialog(title,body,footer='',cls=''){
 modal.className=cls;
 modal.innerHTML=`<header><h2>${esc(title)}</h2>${button('cancel',i('close'),'square','aria-label="关闭"')}</header><article>${body}</article>${footer?'<footer>'+footer+'</footer>':''}`;
 if(!modal.open)modal.showModal();
}
const tabs={home:'作战台',library:'流派库',training:'训练计划',records:'运行记录'};
let db,pool,page='home',device=localStorage.device==='adb'?'adb':'pc',token='',port=localStorage.adbPort||'16384';
let info={},live=null,busy=false,active=null,selected=localStorage.lastStyle||'court',cat='全部',query='',draft,choice='disabled',rows=[],pinned=false;
const saved=id=>db.candidates.some(c=>c.id===id);
const style=id=>db.styles.find(s=>s.id===id);
const locked=()=>!!active?.active||busy;
const disabled=val=>val?'disabled':'';
const mode=()=>info.mode?modeName(info):'';
const count=(text,num)=>text+' '+num;
const chosen=()=>rows.find(r=>r.style.id===selected)??rows[0];
function portrait(s,size=''){
 const picture=pool.portraits[s.commander];
 return `<span class="avatar ${size}">${i(s.id,23)}${picture?'<img alt="" src="https://portraits.local/'+picture+'">':''}</span>`;
}
document.addEventListener('error',e=>{if(e.target.tagName==='IMG')e.target.remove()},true);
function profile(s){return [pool.bands[s.commander],pool.bonds[s.main],pool.bonds[s.support[0]]].filter(Boolean).join(' · ')}
function rail(){
 $('aside').innerHTML=`<div class="brand"><img src="app.ico" width="38" alt=""><div>卫戍助手<small>ARK AUTO</small></div></div>
 <nav>${Object.entries(tabs).map(([key,label])=>button(key,i(key,19)+label+(key==='training'&&db.candidates.length?'<em>'+db.candidates.length+'</em>':''),page===key?'on':'')).join('')}</nav>
 <div class="rail-foot">${button('help',i('help')+'使用说明')}<div class="version">v0.1.0 <span>本地运行</span></div></div>`;
}
function devBar(){
 return `<div class="toolbar"><div class="device">
 ${['pc','adb'].map(d=>button('device',i(d,17)+(d==='pc'?'官方 PC':'MuMu / ADB'),device===d?'sel':'',`data-id="${d}" ${disabled(locked())}`)).join('')}</div>
 ${device==='adb'?button('settings',esc(port)+i('sliders',15),'outline',disabled(locked())):''}
 ${button('launcher',i('open',15)+(device==='pc'?'鹰角启动器':'启动 MuMu'),'outline',disabled(locked()))}
 ${button('read',i('scan')+(busy?'读取中…':'读取本局'),'outline scan',disabled(locked()))}</div>`;
}
function scene(){
 const known=info.known, list=(info.disabled||[]).map(k=>pool.bonds[k]).filter(Boolean);
 const head=[info.replay?'历史回放':info.source==='device'?'本局情报':info.source==='manual'?'手动配置':'本局情报',mode(),info.round?'第 '+info.round+' 回合':'',pool.bands[info.commander]].filter(Boolean);
 let text=busy?'仅观察当前画面，请保持游戏窗口可见。':!info.source?'进入整备或本局信息页后读取，按盟约和已有干员推荐流派。':
   [(list.length?'禁用 '+list.join('、'):known?'已确认无禁用盟约':'禁用信息未读全'),info.borrowed?.length?'借用 '+info.borrowed.map(k=>pool.bonds[k]).join('、'):'',info.owned?.length?'已持有 '+info.owned.length+' 名':'',info.carried?'沿用上一次情报页':'',info.corrected?'已手动校正':''].filter(Boolean).join('　');
 return `<section class="scene panel ${info.replay?'history-note':''}"><div class="radar">${i('radar',24)}</div>
 <div class="scene-text"><div><b>${head.map(esc).join(' · ')}</b>${!info.source?'<span class="status">未读取</span>':info.replay?'<span class="status">仅复盘</span>':live?.ready?'<span class="status good">整备中</span>':''}</div>
 <p title="${esc(text)}">${esc(text)}</p></div>
 <div class="toolbar">${info.source?button('clear',i('refresh',15)+'重置','text',disabled(locked())):button('examples',i('records',16)+'历史回放','text',disabled(locked()))}
 ${button('edit',i('sliders',16)+'编辑盟约','outline',disabled(locked()))}</div></section>`;
}
function listHtml(){
 const rec=rows.filter(r=>r.style.status==='rules'&&!r.blocked&&r.evidence&&r.reasons.length&&r.score>0).slice(0,3);
 const filtered=rows.filter(({style:s})=>(page==='library'||s.status==='rules')&&(cat==='全部'||s.category===cat)&&
   [s.name,profile(s),...s.aliases,...s.core,...s.flex,...s.support.map(id=>pool.bonds[id])].join(' ').toLowerCase().includes(query.trim().toLowerCase()));
 return filtered.map(r=>{
  const s=r.style,tag=r.blocked?'受限':s.status==='study'?'研究':rec.includes(r)?'推荐':'';
  return button('select',`${portrait(s)}<span class="row-text"><b>${s.name}</b><small>${esc(r.blocked||profile(s))}</small></span>
   ${tag?'<span class="status '+(tag==='推荐'?'good':'')+'">'+tag+'</span>':''}${i('next',15)}`,
    'style-row '+(s.id===selected?'selected ':'')+(r.blocked?'limited':''),`data-id="${s.id}" ${disabled(locked())}`);
 }).join('')||'<p class="empty">没有匹配的流派</p>';
}
function listPane(){
 return `<section class="panel choices"><div class="search">${i('search',17)}<input aria-label="搜索流派" placeholder="搜索流派、干员或盟约" value="${esc(query)}" maxlength="44"></div>
  <div class="filters">${['全部','低本','叠层','经济','转阵'].map(v=>button('filter',v,cat===v?'picked':'','data-id="'+v+'"')).join('')}</div>
  <div class="list">${listHtml()}</div></section>`;
}
const bookmark=s=>button('candidate',i('bookmark',16)+(saved(s.id)?'已加入计划':'加入训练计划'),'text '+(saved(s.id)?'added':''),`data-id="${s.id}"`);
function detail(){
 const r=chosen(),s=r.style;
 const feedback=[r.blocked,...r.reasons,...r.notes].filter(Boolean);
 const links=s.sources.map(link=>button('source',esc(link.title)+i('open',13),'source','data-url="'+esc(link.url)+'"')).join('');
 return `<section class="panel detail">
 <div class="hero">${blueprint()}<div class="hero-text">
 <div class="eyebrow">${i('library',15)}${s.category}流派<span></span>${s.status==='rules'?'购卡偏好':'仅供研究'}</div>
 <h2>${s.name}</h2><div class="affinity">${[s.main,...s.support].map(id=>'<span>'+pool.bonds[id]+'</span>').join('')}</div></div></div>
 <div class="guide"><div class="overview"><div><small>建议指挥官</small><strong>${pool.bands[s.commander]||'不限'}</strong></div>
 <div><small>核心干员</small><strong>${s.core.join('、')}</strong></div></div>
 ${feedback.length?'<p class="reason '+(r.blocked?'caution':'')+'">'+esc(feedback.join(' · '))+'</p>':''}
 <h3>运营思路</h3>
 <div class="timeline">${s.steps.map((text,n)=>'<div><b>'+['开局','中期','关底'][n]+'</b><span>'+esc(text)+'</span></div>').join('')}</div>
 <div class="pivot"><b>转阵</b><span>${esc(s.pivot)}</span></div>
 ${page==='library'?`<div class="more"><p><b>替补干员</b>${s.flex.join('、')}</p><p><b>风险</b>${esc(s.risk)}</p><p><b>训练目标</b>${esc(s.target)}</p></div>`:''}
 <div class="sources"><small>哔哩哔哩</small>${links}</div></div>
 <div class="detail-foot">${bookmark(s)}${page==='home'?button('library','查看完整攻略'+i('next',15),'text'):button('use',i('home',16)+'选用此流派','primary',disabled(locked()||s.status!=='rules'))}</div></section>`;
}
function block(){
 if(live?.ready&&Date.now()-live.checked>=90000)return '整备检测已过期，请重新读取';
 return launchBlock({info,live,item:chosen(),device,token,equipped:db.equipped});
}
function dock(){
 if(active?.active)return `<div class="dock active"><div>${i('radar',22)}<div><b>${esc(active.message)}</b><p>${style(active.style)?.name||chosen().style.name}　回合 ${active.round??'—'}　回执 ${active.actions??0}　改购 ${active.biases??0}　推理 ${active.inferMs??'—'} ms</p></div></div>${button('stop',i('stop',16)+'停止接管','danger')}</div>`;
 if(page!=='home')return '';
 const reason=block();
 return `<div class="dock"><div>${i('chip',22)}<div><b>AlphaArk 0.3.0</b><p>${db.equipped?'实机基础模型 · 单局':'未就绪'}</p></div></div><div class="start-line"><div><b>${info.replay?'历史回放':live?.ready?modeName(live):db.locks[device]?'停止保护已开启':'等待连接'}</b><p>${esc(reason||'确认后只接管当前一局')}</p></div>
 ${button('start',i('play',16)+'启动接管','primary',disabled(busy||reason))}</div></div>`;
}
function plans(){
 const ids=db.candidates.map(v=>v.id);
 return `<section class="panel page-scroll"><div class="intro"><h2>训练候选 · ${ids.length}</h2><p>按流派保存核心干员、适用盟约、目标和攻略来源。添加候选不会启动训练或覆盖现有模型。</p></div>
 ${[...db.styles].sort((a,b)=>Number(ids.includes(b.id))-Number(ids.includes(a.id))).map(s=>`<div class="plan">${portrait(s)}<div><b>${s.name}</b><p>${esc(s.target)}</p></div>${bookmark(s)}</div>`).join('')}</section>`;
}
function history(){
 const labels={running:'进行中',starting:'启动中',done:'已结算',stopped:'已停止',error:'中断',unknown:'未确认'};
 return `<section class="panel page-scroll"><div class="intro"><h2>单局记录 · ${db.records.length}</h2><p>收录由桌面助手发起的最近 50 次接管。推理时间只统计模型计算。</p></div>
 ${db.records.map(s=>`<div class="record"><div><b>${esc(style(s.style)?.name||s.style)} · ${s.device==='pc'?'官方 PC':'ADB'} · ${s.mode==='solo'?'独立':'联合'}</b> <span class="status">${labels[s.state]||'未知'}</span>
 <p>${esc(s.session)}　回合 ${s.round??'—'}　操作回执 ${s.actions??0}　流派改购 ${s.biases??0}　最近推理 ${esc(s.inferMs??'—')} ms</p>
 <p>${esc(s.message)}</p></div></div>`).join('')||'<div class="empty">暂无桌面接管记录。可在作战台载入历史回放。</div>'}</section>`;
}
function render(scrollTo=false){
 const old=$('.list')?.scrollTop||0, savedTop=$('.page-scroll')?.scrollTop||0;
 rail();
 const action=page==='home'?devBar():page==='library'?'<small>'+db.styles.length+' 个流派 · '+db.styles.filter(s=>s.status==='rules').length+' 个可试用</small>':button('folder',i('folder')+'打开记录目录','outline');
 main.innerHTML=`<div class="title"><h1>${tabs[page]}</h1>${action}</div>`+(page==='home'?scene():'')+
  (['home','library'].includes(page)?'<div class="two">'+listPane()+detail()+'</div>':page==='training'?plans():history())+dock();
 if($('.list'))$('.list').scrollTop=old;
 if($('.page-scroll'))$('.page-scroll').scrollTop=savedTop;
 if(scrollTo)$('.style-row.selected')?.scrollIntoView({block:'nearest'});
}
function reRank(){
 rows=rank(pool,db.styles,info);
 const best=rows.find(v=>v.style.status==='rules'&&!v.blocked);
 if(!pinned&&best)selected=best.style.id;
 if(!style(selected))selected='court';
}
function clear(){info={};live=null;token='';query='';cat='全部';pinned=false;selected='court';}
function edit(){
 const ids=new Set(draft[choice]);
 const other=new Set(draft[choice==='disabled'?'borrowed':'disabled']);
 const groups=[pool.core,Object.keys(pool.bonds).filter(id=>!pool.core.includes(id))];
 const chips=group=>group.map(id=>button('bond',esc(pool.bonds[id]),ids.has(id)?'checked':'',`data-id="${id}" ${disabled(other.has(id)||draft.static?.includes(id))}`)).join('');
 dialog('本局盟约',`<div class="mode-buttons">${button('switch','禁用 · '+draft.disabled.length,choice==='disabled'?'picked':'','data-id="disabled"')}${button('switch','可借用 · '+draft.borrowed.length,choice==='borrowed'?'picked':'','data-id="borrowed"')}</div>
 <p>借用只影响推荐排序。系统禁用和另一栏已选的盟约不可重复选择。</p>
 <h3>核心盟约</h3><div class="bonds">${chips(groups[0])}</div><h3>附属盟约</h3><div class="bonds">${chips(groups[1])}</div>
 <div class="editor-line"><label>指挥官 <select id="commander"><option value="">未确认</option>${Object.entries(pool.bands).map(([id,name])=>'<option '+(id===draft.commander?'selected':'')+' value="'+id+'">'+name+'</option>').join('')}</select></label>
 <label><input type="checkbox" id="complete" ${draft.known?'checked':''}> 已核对完整禁用列表</label></div>
 ${draft.owned?.length?'<p>场上及手牌　'+esc(draft.owned.join('、'))+'</p>':''}`,
 button('cancel','取消','outline')+button('apply','应用到推荐','primary'),'wide');
}
async function read(){
 if(locked())return;
 busy=true;live=null;render();
 try{
  if(device==='pc'){
   const found=await call('list');
   const windows=found.devices?.filter(d=>d.device===device)??[];
   if(!found.ok||windows.length!==1)throw Error(found.message||(windows.length?'请只保留一个官方 PC 游戏窗口。':'未找到明日方舟 PC 窗口，请先启动游戏。'));
   token=windows[0].token;
  }else token='127.0.0.1:'+port;
  const res=await call('probe',{device,token});
  if(!res.ok)throw Error(res.message||'设备读取失败。');
  db.locks=res.locks;live=res;res.checked=Date.now();info=combine(info,res,res.checked);query='';cat='全部';
  if(res.ready)setTimeout(()=>{
   if(live===res&&!locked()&&page==='home'&&$('.dock'))$('.dock').outerHTML=dock();
  },90050);
  reRank();notice(res.message);
 }catch(err){live=null;info={};reRank();throw err;}
 finally{busy=false;render(true);}
}
async function settings(){
 dialog('MuMu / ADB',`<p>仅连接本机模拟器。填写 MuMu 设备的 ADB 调试端口，或从下方已连接设备中选择。</p><label class="address">127.0.0.1 <span>:</span><input id="port" type="number" min="1024" max="65535" value="${esc(port)}"></label><div id="found">正在查询已连接设备…</div>`,button('cancel','取消','outline')+button('port','保存端口','primary'));
 const data=await call('list');
 if($('#found'))$('#found').innerHTML=(data.devices||[]).filter(d=>d.device==='adb').map(d=>button('pickPort',esc(d.label),'outline','data-id="'+esc(d.token.split(':')[1])+'"')).join('')||'未发现已连接的模拟器。读取时会尝试连接指定端口。';
}
function confirmStart(){
 if(locked()||block())return;
 const lock=db.locks[device],s=chosen().style;
 dialog('接管当前一局',`<h3>${s.name} · ${modeName(live)} · 第 ${live.round} 回合</h3>
 <p>${device==='pc'?'官方 PC 将申请管理员权限。确认后助手会最小化，请在 10 秒内切回游戏，后续失焦会停止。':'通过本机 ADB '+esc(token)+' 控制 MuMu，保持官服游戏在模拟器前台。'}</p>
 <p>AlphaArk 0.3.0 自动整备和就绪。每回合最多一次同价核心改购，不保证还原整套攻略。不会开启下一局。模型默认使用复奏，其他指挥官的专属操作尚未验证。</p>
 <p class="warn">第三方自动操作有账号风险。联合模拟只控制本席，决策会影响队友。${lock?' 本次将解除当前设备的停止标记，结束后恢复。':''}</p>`,
 button('cancel','取消','outline')+button('confirm',lock?'解除停止并接管':'确认接管','primary'));
}
let polling=false;
async function poll(){
 if(polling||!active?.active)return;
 polling=true;
 try{
  active=await call('status');db.locks=active.locks;
  if(!active.active){live=null;db.records=await call('history');render();notice(active.message);}
  else if($('.dock'))$('.dock').outerHTML=dock();
 }catch(err){notice(err.message);}
 finally{polling=false;if(active?.active)setTimeout(poll,1150);}
}
async function action(btn){
 const what=btn.dataset.do,id=btn.dataset.id;
 if(Object.hasOwn(tabs,what)){
  page=what;query='';cat='全部';
  if(page==='home'&&chosen().style.status==='study')selected='court';
  if(page==='records')db.records=await call('history');
  render(true);return;
 }
 switch(what){
 case 'cancel':modal.close();return;
 case 'device':if(id!==device){clear();localStorage.device=device=id;reRank();render();}return;
 case 'read':return read();
 case 'launcher':await call('launcher',{device});notice('已请求打开启动器，请手动进入游戏，准备好后点击读取本局。');return;
 case 'settings':live=null;render();return settings();
 case 'pickPort':$('#port').value=id;return;
 case 'port':{
  const n=Number($('#port').value);
  if(!Number.isInteger(n)||n<1024||n>65535||n===5037){$('#port').setCustomValidity('请输入 1024 至 65535 的端口，不能是 5037');$('#port').reportValidity();return;}
  modal.close();localStorage.adbPort=port=String(n);clear();reRank();render();return;}
 case 'filter':cat=id;$('.filters .picked')?.classList.remove('picked');btn.classList.add('picked');$('.list').innerHTML=listHtml();$('.list').scrollTop=0;return;
 case 'select':selected=id;pinned=true;if(style(id).status==='rules')localStorage.lastStyle=selected;render();return;
 case 'use':page='home';pinned=true;query='';cat='全部';localStorage.lastStyle=selected;render(true);return;
 case 'examples':
  dialog('选择历史回放','<p>从本机旧对局读取指定回合。回放不连接设备，也不会启动接管。</p>'+db.examples.map((v,k)=>button('loadExample',i(k?'adb':'pc')+v.label+' · 第 '+v.round+' 回合'+i('next'),'example','data-id="'+k+'"')).join(''));return;
 case 'loadExample':
  clear();info={...db.examples[+id],replay:true};modal.close();reRank();render(true);return;
 case 'clear':clear();reRank();render();return;
 case 'edit':
  draft=structuredClone({disabled:[],borrowed:[],known:false,...info});choice='disabled';edit();return;
 case 'switch':choice=id;edit();return;
 case 'bond':draft[choice]=draft[choice].includes(id)?draft[choice].filter(x=>x!==id):draft[choice].concat(id);edit();return;
 case 'apply':
  info={...draft,source:info.source||'manual',corrected:true,at:Date.now()};modal.close();reRank();render(true);return;
 case 'candidate':
  db.candidates=await call('candidate',{style:id,add:!saved(id)});render();notice(saved(id)?'已保存训练候选，当前训练不受影响。':'已从训练候选中移除。');return;
 case 'source':return call('source',{url:btn.dataset.url});
 case 'folder':return call('folder');
 case 'start':return confirmStart();
 case 'confirm':
  if(locked())return;
  if(block()){modal.close();notice(block());render();return;}
  modal.close();busy=true;
  try{active=await call('start',{style:selected,mode:live.mode,device,token,confirm:true,unlock:db.locks[device]});
   if(!active.active){notice(active.message);live=null;}else setTimeout(poll,650);
  }catch(error){live=null;throw error;}
  finally{busy=false;render();}
  return;
 case 'stop':
  btn.disabled=true;try{active=await call('stop');if(!active.active){db.locks=active.locks;live=null;notice(active.message);}render();}finally{btn.disabled=false;}return;
 case 'help':
  dialog('使用说明',`<h3>1　准备本局</h3><p>手动进入游戏的独立模拟 N10–N20 或联合模拟。官方 PC 需保持一个未最小化的窗口。MuMu 使用本机 ADB 端口，默认 16384。</p>
  <h3>2　读取与选择</h3><p>先在本局信息页读取盟约，再回整备页读取。识别不全时可手动编辑，借用情况需自行核对。推荐依次参考实际可入池干员、已有核心、指挥官和借用项。手选流派会保留，重置可恢复推荐。</p>
  <h3>3　确认接管</h3><p>检测后 90 秒内启动，控制器会复核整备、模式、地图和回合。PC 需保持前台，切走会停止。ADB 可在助手里停止。停止会保留对局，无法暂停多人倒计时。</p>
  <h3>训练与版本</h3><p>当前使用 AlphaArk 0.3.0。流派仅对同价购卡施加偏好，未导入网页专项权重。资料版本 ${esc(pool.version)}。</p>`);return;
 }
}
document.addEventListener('click',async e=>{
 const btn=e.target.closest('[data-do]');if(!btn||btn.disabled)return;
 try{await action(btn);}catch(ex){notice(ex.message);}
});
document.addEventListener('input',e=>{
 if(e.target.matches('.search input')){query=e.target.value;$('.list').innerHTML=listHtml();$('.list').scrollTop=0;}
 if(e.target.id==='port')e.target.setCustomValidity('');
});
document.addEventListener('change',e=>{
 if(e.target.id==='commander')draft.commander=e.target.value||null;
 if(e.target.id==='complete')draft.known=e.target.checked;
});
try{
 db=await call('init');pool=db.pool;rows=rank(pool,db.styles);if(!style(selected))selected='court';render(true);
}catch(err){main.textContent='加载失败　'+err.message;}
