// This function is embedded in a local, self-contained HTML file.
function monitor(){
  const el=id=>document.getElementById(id);
  const text=(id,value)=>{el(id).textContent=value;};
  const last=new Map();
  function html(id,value){
    if(last.get(id)===value)return;
    el(id).innerHTML=value;
    last.set(id,value);
  }
  const number=n=>Number.isFinite(n)&&n>=0?n.toLocaleString('zh-CN'):'—';
  const ratio=(n,d)=>number(n)+' / '+number(d);
  const percent=(n,d)=>d>0&&Number.isFinite(n)?(100*n/d).toFixed(2)+'%':'—';
  const escape=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const row=(...cells)=>'<tr>'+cells.map(s=>'<td>'+escape(s)+'</td>').join('')+'</tr>';
  const labels={court:'四合院',pallas:'帕拉斯',sargon:'萨尔贡',variety:'禁用转阵'};
  const plans={build:'补齐四人',sustain:'持续叠层',merge:'优先合成',level:'择机升本',entry:'帕拉斯起手',
    hold:'保阵',grow:'补强',pivot:'转阵',focus:'保留来源'};
  const states={running:'运行中',paused:'已暂停',stable:'达到停训条件',budget:'已达预算',failed:'训练出错',ready:'就绪'};
  const phases={scan:'筛选公开卡池',sample:'同开局采样',fit:'拟合模型',validate:'专项验证',mixed:'随机开局验证',
    compare:'独立验收',done:'本次运行结束'};
  const label=(map,k,fallback)=>Object.hasOwn(map,k)?map[k]:fallback;
  const names=(map,ks)=>Array.isArray(ks)&&ks.length?ks.map(k=>label(map,k,'—')).join('、'):'无';
  const safety=q=>q?.parentSafe===false?'未通过第 20 轮保护检查':
    q?.safe===true?'通过保护检查':q?.safe===false?'未通过保护检查':'—';
  const pair=(q,key)=>number(q?.a?.[key])+' → '+number(q?.b?.[key]);
  function render(s){
    const state=Object.hasOwn(states,s.state)?s.state:'ready';
    text('state',states[state]);
    el('state').dataset.mode=state;
    text('phase',label(phases,s.phase,'等待进度'));
    text('message',s.message||'');
    const device=s.device==='cuda'?'CUDA':s.device==='cpu'?'CPU':'自动';
    text('workers',number(s.workers)+' 线程 · '+number(s.services)+' 个站位服务 · '+device+' 拟合');
    const date=new Date(s.updatedAt);
    text('updated',Number.isFinite(date.getTime())?date.toLocaleString('zh-CN',{hour12:false}):'—');
    el('batch').hidden=!(s.batchSize>0&&Number.isFinite(s.batchDone)&&s.phase!=='done');
    if(!el('batch').hidden){
      text('fraction',ratio(s.batchDone,s.batchSize));
      el('progress').max=s.batchSize;
      el('progress').value=Math.max(0,Math.min(s.batchDone,s.batchSize));
    }
    text('cycle',ratio(s.cycle,s.cycles));
    text('stageTitle',s.warmSeeds?'当前轮次 / 阶段末轮':'当前轮次 / 上限');
    text('stage',s.warmSeeds?'已复用前期 '+number(s.warmSeeds)+' 个训练开局。开局与仿真数从续训开始计算。未判稳会自动进入下一阶段。':'');
    text('evidence',s.warmSeeds?'本次连续未晋级期间的验证机会　'+Object.entries(labels)
      .map(([k,label])=>label+' '+ratio(s.evidence?.counts?.[k]??0,12)).join('　')+
      (s.evidence?.pending?.length?'　尚待拟合 '+names(plans,s.evidence.pending):''):'');
    text('seeds',number(s.seeds));
    text('games',number(s.games));
    text('stale',ratio(s.stale,s.patience));
    const counts=Object.keys(labels).map(k=>s.train?.[k]);
    const total=counts.every(Number.isFinite)?counts.reduce((a,b)=>a+b,0):null;
    text('pairs',number(total));
    html('arms',Object.values(labels).map((name,i)=>{
      const n=counts[i],width=total>0?Math.min(100,Math.max(0,100*n/total)):0;
      return '<div><span>'+name+'</span><i><b style="width:'+width+'%"></b></i><strong>'+number(n)+'</strong></div>';
    }).join(''));
    const coverage=Object.entries(s.coverage??{}).sort((a,b)=>b[1]-a[1]);
    html('coverage',coverage.map(([k,n])=>'<div><span>'+escape(k)+'</span><strong>'+number(n)+'</strong></div>').join('')||
      '<p>采样后显示各盟约的样本对数。</p>');
    text('examples',Object.entries(plans).filter(([k])=>s.examples?.[k]>0)
      .map(([k,name])=>name+' '+number(s.examples[k])).join(' · '));
    const history=Array.isArray(s.history)?s.history.slice().reverse():[];
    html('history',history.map(h=>row(number(h.cycle),names(plans,h.trained),
      h.mixed?number(h.mixed.b?.n):'—',h.mixed?pair(h.mixed,'hidden'):'—',
      h.mixed?pair(h.mixed,'high'):'—',safety(h.mixed),names(labels,h.selected))).join('')||
      '<tr><td colspan="7">首轮结束后显示结果。</td></tr>');
    const checks=history.flatMap(h=>Object.entries(labels).map(([k,name])=>{
      const q=h.checks?.[k];
      if(!q)return '';
      const focus={court:['有效叠层','court'],pallas:['双精锐','pallas'],sargon:['后期失效','lost'],variety:['其他高层','other']}[k];
      return row(number(h.cycle),name,number(q.b?.n),number(q.opportunities),number(q.changed),pair(q,'hidden'),pair(q,'high'),
        focus[0]+' '+pair(q,focus[1]),number(q.losses),q.accept?'通过':q.safe&&q.parentSafe!==false?'未晋级':safety(q));
    })).join('');
    html('checks',checks||'<tr><td colspan="10">等待专项验证。</td></tr>');
    el('comparison').hidden=!s.comparison;
    if(s.comparison){
      const q=s.comparison;
      text('verdict',safety(q)+' · 保护项损失 '+number(q.losses)+' 局');
      html('final',[['第 20 轮留用策略',q.a],['专项留用策略',q.b]].map(([name,o={}])=>row(name,
        number(o.n),number(o.win),number(o.hidden),number(o.high),percent(o.high,o.n),
        number(o.multi),number(o.court),number(o.courtHigh),number(o.court999))).join(''));
    }
  }
  // Local files may not support fetch. Read only one snapshot script at a
  // time, retaining the previous good view if a file is temporarily absent.
  let busy=false,serial=0,received=false;
  function read(){
    if(busy)return;
    busy=true;
    const script=document.createElement('script');
    script.src='./progress.js?t='+Date.now()+'-'+(++serial);
    window.arkStatus=undefined;
    function finish(ok){
      script.remove();
      busy=false;
      const s=window.arkStatus;
      if(ok&&s&&typeof s==='object'&&!Array.isArray(s)){
        render(s);
        received=true;
        text('warning',s.state==='running'&&Date.now()-Date.parse(s.updatedAt)>300000?
          '超过 5 分钟没有新进度，请检查训练进程。':'');
      }else text('warning',received?'暂时无法更新，仍显示上次读取的进度。':'等待同目录的 progress.js，页面会自动重试。');
    }
    script.onload=()=>finish(true);
    script.onerror=()=>finish(false);
    document.head.appendChild(script);
  }
  render({});
  read();
  setInterval(read,4000);
}

export function panel(){
  return `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>专项训练 · Ark-Auto</title>
<style>
*{box-sizing:border-box}
:root{--rule:#dce5e1;--green:#12654f;--label:#51635f;background:#f4f6f4;color:#192b27;font:14px/1.6 "Segoe UI","Microsoft YaHei UI",sans-serif;font-variant-numeric:tabular-nums}
body,h1,h2,p{margin:0}
[hidden]{display:none!important}
main{max-width:1240px;margin:auto;padding:24px}
.line,#arms>div,#coverage>div{display:flex;align-items:center;gap:12px;justify-content:space-between}
.line{flex-wrap:wrap}
h1{font-size:28px;font-weight:650}
h1 span{font-size:18px;color:var(--green);margin-right:16px}
h2{font-size:17px;font-weight:650}
small,p,footer{font-size:13px;color:var(--label)}
p:not(:empty){margin-top:8px}
#warning:not(:empty){margin-bottom:12px;color:#8a501a}
header{margin-bottom:18px}
section{background:white;border:1px solid var(--rule);border-radius:12px;padding:18px 22px;margin-bottom:16px;min-width:0}
#state{color:var(--green);margin-right:12px}
#state[data-mode=failed]{color:#ad3226}
#state[data-mode=paused],#state[data-mode=budget]{color:#94581c}
#message{overflow-wrap:anywhere;white-space:pre-wrap}
#batch{margin-top:12px}
progress{display:block;accent-color:var(--green);width:100%;height:10px}
.metrics,.split,#coverage{display:grid;gap:16px}
.metrics{grid-template-columns:repeat(4,1fr);margin-top:16px;border-top:1px solid var(--rule);padding-top:14px}
.metrics strong{font-size:clamp(20px,3vw,28px);display:block}
.split{grid-template-columns:4fr 5fr}
#arms>div{margin-top:10px}
#arms span{min-width:60px}
#arms strong{min-width:56px;text-align:right}
i{flex:1;height:8px;border-radius:4px;background:#e8eeeb;overflow:hidden}
i b{display:block;height:100%;background:var(--green)}
#arms>div:nth-child(2) b{background:#3e7192}
#arms>div:nth-child(3) b{background:#aa7834}
#arms>div:nth-child(4) b{background:#726295}
#coverage{grid-template-columns:repeat(auto-fit,minmax(128px,1fr));gap:0 20px;margin-top:6px}
#coverage div{border-bottom:1px solid var(--rule);padding:7px 0;overflow-wrap:anywhere}
#coverage p{grid-column:1/-1}
.scroll{overflow:auto;max-height:340px;margin-top:12px}
table{border-collapse:collapse;width:100%;white-space:nowrap;text-align:right}
th,td{border-bottom:1px solid var(--rule);padding:9px 11px}
th{position:sticky;top:0;background:#f4f7f5;color:var(--label);font-weight:500;font-size:13px}
tr>:first-child{text-align:left}
tbody tr:hover{background:#f6faf8}
@media(max-width:780px){main{padding:14px}.split{grid-template-columns:1fr;gap:0}.metrics{grid-template-columns:1fr 1fr}section{padding:14px}.line{gap:4px}}
</style></head><body><main>
<header class="line"><h1><span>Ark-Auto</span>专项训练</h1><small>上次更新 <span id="updated"></span>　每 4 秒读取</small></header>
<p id="warning" role="status"></p>
<section aria-label="当前进度"><div class="line"><h2><span id="state" role="status"></span><span id="phase"></span></h2><small id="workers"></small></div>
<p id="message"></p>
<div id="batch" hidden><div class="line">本批进度<strong id="fraction"></strong></div><progress id="progress" aria-label="本批进度"></progress></div>
<div class="metrics"><div><span id="stageTitle">当前轮次</span><strong id="cycle"></strong></div><div>开局数<strong id="seeds"></strong></div>
<div>仿真局数<strong id="games"></strong></div><div>训练样本对数<strong id="pairs"></strong></div></div><p id="stage"></p></section>
<div class="split"><section><h2>专项样本分布</h2><div id="arms"></div><p id="examples"></p><p>同一开局可以比较多种操作，每种操作各计一对样本。</p></section>
<section><div class="line"><h2>目标盟约覆盖</h2><small>样本对数</small></div><div id="coverage"></div></section></div>
<section><div class="line"><h2>逐轮留用</h2><small>连续未晋级轮数 <strong id="stale"></strong></small></div>
<p id="evidence"></p>
<p>随机开局按上轮留用策略 → 本轮候选显示。双通要求主线和隐藏核心都通过，高层要求至少一个盟约超过 500 层。</p>
<div class="scroll"><table><thead><tr><th>轮次</th><th>已拟合策略</th><th>随机开局</th><th>双通</th><th>高层双通</th><th>随机验证</th><th>新增留用</th></tr></thead><tbody id="history"></tbody></table></div></section>
<section><h2>定向开局验证</h2><p>按旧策略 → 新策略显示。专项指标仅统计双通局，萨尔贡后期失效越少越好。定向开局的结果不能代表随机开局。</p>
<div class="scroll"><table><thead><tr><th>轮次</th><th>专项</th><th>开局</th><th>可干预</th><th>改动局数</th><th>双通</th><th>高层双通</th><th>专项指标</th><th>通关或满层损失</th><th>定向验证</th></tr></thead><tbody id="checks"></tbody></table></div></section>
<section id="comparison" hidden><div class="line"><h2>独立验收</h2><small id="verdict"></small></div>
<p>高层双通率以全部独立开局为分母。多高层要求同局至少两个盟约超过 500 层。</p>
<div class="scroll"><table><thead><tr><th>策略</th><th>开局</th><th>主线</th><th>双通</th><th>高层双通</th><th>高层双通率</th><th>多高层双通</th><th>四合院双通</th><th>四合院高层双通</th><th>四合院 999 双通</th></tr></thead><tbody id="final"></tbody></table></div></section>
<footer>关闭看板不影响训练。在项目根目录打开 PowerShell，运行 <code>npm.cmd run train:special:pause</code> 暂停，运行 <code>npm.cmd run train:special</code> 启动或续训。</footer>
</main><script>(${monitor.toString()})()</script></body></html>`;
}
