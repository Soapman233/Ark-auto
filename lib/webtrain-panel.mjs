// Runs directly from file://. Read a new snapshot without reloading the page
// or disturbing a user's scroll position in the validation table.
function monitor(){
  const el=id=>document.getElementById(id);
  const number=n=>Number.isFinite(n)&&n>=0?n.toLocaleString('zh-CN',{maximumFractionDigits:1}):'—';
  const ratio=(n,d)=>number(n)+' / '+number(d);
  const percent=(n,d)=>d>0&&Number.isFinite(n)?(100*n/d).toFixed(1)+'%':'—';
  const escape=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const labels={pallas:'帕拉斯',sargon:'萨尔贡',variety:'多盟约'};
  const states={running:'运行中',paused:'已暂停',stable:'达到停训条件',budget:'已达预算，未判稳',failed:'训练出错',ready:'就绪'};
  const phases={prepare:'准备数据',sample:'对局采样',fit:'拟合模型',validate:'新开局验证',compare:'独立对照',done:'本次运行结束'};
  const text=(id,s)=>{if(el(id).textContent!==s)el(id).textContent=s;};
  const last=new Map();
  function markup(id,html){
    if(last.get(id)===html)return;
    last.set(id,html);
    el(id).innerHTML=html;
  }
  function row(...cells){
    return '<tr>'+cells.map(cell=>'<td>'+escape(cell)+'</td>').join('')+'</tr>';
  }
  function render(s){
    const mode=Object.hasOwn(states,s.state)?s.state:'ready';
    const phase=Object.hasOwn(phases,s.phase)?phases[s.phase]:'等待进度';
    text('name',s.name||'本地实验');
    text('state',states[mode]);
    el('state').dataset.mode=mode;
    text('phase',(s.cycle>0?'第 '+number(s.cycle)+' 轮 · ':'')+phase);
    text('message',s.message||'');
    text('workers',number(s.workers)+' 线程 · '+number(s.services)+' 个站位服务');
    text('device',s.device==='cuda'?'CUDA':s.device==='cpu'?'CPU':'—');
    const date=new Date(s.updatedAt);
    text('updated',Number.isFinite(date.getTime())?date.toLocaleString('zh-CN',{hour12:false}):'—');
    const show=Number.isFinite(s.batchDone)&&s.batchSize>0&&s.phase!=='done';
    el('batch').hidden=!show;
    if(show){
      text('fraction',ratio(s.batchDone,s.batchSize));
      el('progress').max=s.batchSize;
      el('progress').value=Math.min(s.batchSize,Math.max(0,s.batchDone));
    }
    text('seeds',number(s.seeds));
    text('budget','开局预算 '+number(s.maxSeeds));
    text('games',number(s.games));
    text('speed',number(s.speed));
    text('stale',ratio(s.stale,s.patience));
    const keys=Object.keys(labels),counts=keys.map(k=>s.train?.[k]);
    const total=counts.every(Number.isFinite)?counts.reduce((a,b)=>a+b,0):null;
    text('pairs',number(total));
    markup('arms',keys.map((k,i)=>{
      const n=counts[i],width=total>0?Math.min(100,Math.max(0,100*n/total)):0;
      return '<div class="arm"><span>'+labels[k]+'</span><div class="track"><div style="width:'+width+'%"></div></div><b>'+number(n)+'</b></div>';
    }).join(''));
    const entries=Object.entries(s.coverage??{}).sort((a,b)=>b[1]-a[1]);
    markup('coverage',entries.map(([name,n])=>'<div><span>'+escape(name)+'</span><b>'+number(n)+'</b></div>').join('')||
      '<p class="quiet">采样后显示各盟约的有效对数。</p>');
    const history=Array.isArray(s.history)?s.history:[];
    text('count',s.completedCycles>history.length?number(s.completedCycles)+' 轮，显示最近 '+history.length+' 轮':number(history.length)+' 轮');
    markup('history',history.slice().reverse().map(h=>{
      const triple=k=>[h.base,h.candidate,h.champion].map(o=>number(o?.[k])).join(' → ');
      const picked=(h.selected??[]).map(k=>Object.hasOwn(labels,k)?labels[k]:k).join('、');
      return row(number(h.cycle),number(h.trainSeeds),number(h.validSeeds),triple('hidden'),
        triple('doubleHigh'),triple('multi'),triple('courtCap'),picked||'无');
    }).join('')||'<tr><td colspan="8" class="quiet">首轮验证完成后显示结果。</td></tr>');
    el('comparison').hidden=!s.comparison;
    if(s.comparison){
      const policies={alpha:'原版 AlphaArk',candidate:'末轮候选',champion:'留用策略'};
      markup('final',Object.entries(policies).map(([key,label])=>{
        const o=s.comparison[key]??{};
        return row(label,number(o.games),number(o.hidden),number(o.doubleHigh),
          percent(o.doubleHigh,o.games),number(o.multi),number(o.courtCap));
      }).join(''));
    }
  }
  let loading=false,serial=0,received=false;
  function read(){
    if(loading)return;
    loading=true;
    const script=document.createElement('script');
    script.src='./progress.js?t='+Date.now()+'-'+(++serial);
    window.arkStatus=undefined;
    function finish(ok){
      script.remove();
      loading=false;
      const snapshot=window.arkStatus;
      if(ok&&snapshot&&typeof snapshot==='object'&&!Array.isArray(snapshot)){
        render(snapshot);
        received=true;
        text('warning',snapshot.state==='running'&&Date.now()-Date.parse(snapshot.updatedAt)>300000?
          '超过 5 分钟没有新进度，请检查训练窗口。':'');
      }else{
        text('warning',received?'暂时无法更新，仍显示上次读取的进度。':'等待同目录的 progress.js，页面会自动重试。');
      }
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
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>多流派训练 · Ark-Auto</title>
<style>
*{box-sizing:border-box}
:root{--text:#192b27;--label:#51635f;--rule:#dce5e1;--green:#12654f;color:var(--text);background:#f4f6f4;font:14px/1.6 "Segoe UI","Microsoft YaHei UI",sans-serif;font-variant-numeric:tabular-nums}
body,h1,h2,p{margin:0}
[hidden]{display:none!important}
header{background:white;border-bottom:1px solid var(--rule)}
main,header>div{max-width:1240px;margin:auto;padding:0 28px}
header>div,.brand,.line,.status,.arm{display:flex;gap:12px;align-items:center}
header>div,.line{justify-content:space-between;flex-wrap:wrap}
header>div{padding-block:16px;color:var(--label)}
.brand strong{font-size:20px;color:var(--text);letter-spacing:-.6px}
.brand svg{color:var(--green)}
h1{font-size:clamp(24px,3vw,32px);font-weight:650}
h2{font-size:17px;font-weight:650}
main{padding-block:26px}
.line.title{margin-bottom:16px}
#name{color:var(--label);overflow-wrap:anywhere}
.quiet,.note,footer,small{font-size:13px;color:var(--label)}
#warning:not(:empty){padding-bottom:12px;color:#8a501a}
section{background:white;border:1px solid var(--rule);border-radius:12px;padding:21px 23px;margin-bottom:16px;min-width:0}
.status{flex-wrap:wrap}
#state{display:inline-flex;align-items:center;gap:8px;color:var(--green);font-weight:650}
#state:before{content:"";width:9px;height:9px;background:currentColor;border-radius:100%}
#state[data-mode=failed]{color:#ad3226}
#state[data-mode=paused],#state[data-mode=budget]{color:#94581c}
#message:not(:empty){margin-top:8px;white-space:pre-wrap;overflow-wrap:anywhere}
#batch{margin-top:16px}
progress{appearance:none;background:#e8eeeb;accent-color:var(--green);color:var(--green);height:8px;border:0;border-radius:6px;display:block;width:100%;margin-top:6px;overflow:hidden}
progress::-webkit-progress-bar{background:#e8eeeb}
progress::-webkit-progress-value{background:var(--green)}
progress::-moz-progress-bar{background:var(--green)}
.metrics,.split,#coverage{display:grid}
.metrics{grid-template-columns:repeat(4,1fr);margin-top:19px;border-top:1px solid var(--rule);padding-top:17px}
.metrics>div{padding-left:22px;border-left:1px solid var(--rule)}
.metrics>div:first-child{padding:0;border-left:none}
.metrics strong{font-size:clamp(22px,3vw,30px);display:block;line-height:1.4;margin-block:3px}
.split{grid-template-columns:4fr 5fr;gap:16px}
.arm{margin-top:12px}
.arm span{width:52px}
.arm b{text-align:right;min-width:55px}
.track{flex:1;background:#ecf1ee;height:9px;border-radius:4px;overflow:hidden}
.track div{height:100%;background:var(--green)}
.arm:nth-child(2) .track div{background:#3e7192}
.arm:nth-child(3) .track div{background:#b48037}
.note{margin-top:12px}
#coverage{grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:0 22px;margin-top:6px}
#coverage div{display:flex;justify-content:space-between;padding:7px 0;border-bottom:1px solid var(--rule);gap:6px;overflow-wrap:anywhere}
#coverage p{grid-column:1/-1;margin-top:10px}
.scroll{overflow:auto;max-height:390px;margin-top:12px}
table{border-collapse:collapse;white-space:nowrap;width:100%;text-align:right}
th,td{padding:10px 12px;border-bottom:1px solid var(--rule)}
th{position:sticky;top:0;background:#f4f7f5;color:var(--label);font-weight:500;font-size:13px}
tr>:first-child{text-align:left}
td.quiet{text-align:center;padding:26px}
tbody tr:hover{background:#f6faf8}
footer{padding:2px 0 10px}
code{color:var(--text);font:inherit;font-weight:600}
@media(max-width:780px){.split{grid-template-columns:1fr;gap:0}.metrics{grid-template-columns:1fr 1fr;row-gap:18px}.metrics>div:nth-child(odd){border:0;padding:0}main,header>div{padding-inline:14px}section{padding:16px}.brand{gap:7px}header>div{gap:5px}}
</style></head><body>
<header><div><div class="brand"><svg aria-hidden="true" width="27" height="27" viewBox="0 0 32 32" fill="currentColor"><path d="M16 1 30 9v14l-14 8L2 23V9zm0 5L6 12v8l10 6 10-6v-8Z" fill-rule="evenodd"/><path d="M10 20 16 9l6 11-6-3z"/></svg><strong>Ark-Auto</strong><span>卫戍协议 · 本地网页引擎</span></div>
<small>上次更新 <span id="updated">—</span>　每 4 秒读取</small></div></header>
<main>
<div class="line title"><h1>多流派训练</h1><span id="name"></span></div>
<p id="warning" role="status"></p>
<section aria-label="当前进度">
<div class="line"><div class="status" role="status"><span id="state"></span><h2 id="phase"></h2></div>
<small><span id="workers"></span> · <span id="device"></span> 拟合</small></div>
<p id="message"></p>
<div id="batch" hidden><div class="line"><span>当前批次</span><b id="fraction"></b></div><progress id="progress" aria-label="当前批次"></progress></div>
<div class="metrics">
<div>开发开局<strong id="seeds"></strong><small id="budget"></small></div>
<div>开发仿真局数<strong id="games"></strong><small>含同开局的分支对照</small></div>
<div>本批仿真速度<strong id="speed"></strong><small>局 / 分钟，含分支重跑</small></div>
<div>有效训练样本<strong id="pairs"></strong><small>各分支可训练对数之和</small></div>
</div>
</section>
<div class="split">
<section><h2>训练分支</h2><div id="arms"></div><p class="note">同一开局可贡献多对样本。含启用的历史样本，按批次结束时更新。横条为该分支的累计占比。</p></section>
<section><div class="line"><h2>盟约覆盖</h2><small>有效样本对数</small></div><div id="coverage"></div></section>
</div>
<section id="comparison" hidden><h2>独立开局对照</h2>
<div class="scroll"><table><thead><tr><th>策略</th><th>开局</th><th>双通</th><th>高层双通</th><th>高层双通率</th><th>多高层双通</th><th>四合院 999 双通</th></tr></thead><tbody id="final"></tbody></table></div></section>
<section>
<div class="line"><h2>逐轮验收 <small id="count"></small></h2><span>连续未晋级轮数 <b id="stale"></b></span></div>
<p class="note">各项局数按「基线 → 候选 → 留用」排列。双通要求同时通过主线和隐藏核心。高层要求单项超过 500 层，多高层要求同局至少两项过线。</p>
<div class="scroll"><table><thead><tr><th>轮次</th><th>训练开局</th><th>验证开局</th><th>双通</th><th>高层双通</th><th>多高层双通</th><th>四合院 999 双通</th><th>晋级分支</th></tr></thead><tbody id="history"></tbody></table></div>
</section>
<footer>关闭看板不影响训练。在项目根目录打开 PowerShell，运行 <code>npm.cmd run train:web:pause</code> 暂停，运行 <code>npm.cmd run train:web</code> 启动或续训。</footer>
</main><script>(${monitor.toString()})()</script></body></html>`;
}
