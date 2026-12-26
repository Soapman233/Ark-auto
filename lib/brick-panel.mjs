// Serialized into progress.html so a saved run can be viewed without a web server.
function monitor(){
  const el=id=>document.getElementById(id);
  const text=(id,value)=>{el(id).textContent=value;};
  const num=n=>Number.isFinite(n)&&n>=0?n.toLocaleString('zh-CN'):'—';
  const ratio=(n,d)=>num(n)+' / '+num(d);
  const rate=(n,d)=>Number.isFinite(n)&&d>0?(100*n/d).toFixed(2)+'%':'—';
  const escape=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const row=(...values)=>'<tr>'+values.map(v=>'<td>'+escape(v)+'</td>').join('')+'</tr>';
  const last=new Map();
  function html(id,value){
    if(last.get(id)===value)return;
    el(id).innerHTML=value;
    last.set(id,value);
  }
  const states={running:'运行中',paused:'已暂停',failed:'训练出错',ready:'准备中',stable:'达到停训条件',budget:'已达预算'};
  const phases={scan:'准备开局',sample:'同开局采样',fit:'拟合模型',validate:'策略验证',mixed:'随机开局验证',
    compare:'独立验收',done:'本次训练结束'};
  const plans={bridge:'桥接选牌',protect:'关键干员保护',relay:'动态接力'};
  const methods={single:'单次干预',relay:'动态接力'};
  const names=(map,keys)=>Array.isArray(keys)&&keys.length?keys.map(k=>Object.hasOwn(map,k)?map[k]:'—').join('、'):'无';
  const safe=q=>q?.parentSafe===false?'未通过基线保护':q?.safe===true?'通过保护检查':q?.safe===false?'未通过保护检查':'—';
  const pair=(q,k)=>q?num(q.a?.[k])+' → '+num(q.b?.[k]):'—';
  function render(s){
    const state=Object.hasOwn(states,s.state)?s.state:'ready';
    text('state',states[state]);
    el('state').dataset.mode=state;
    text('phase',Object.hasOwn(phases,s.phase)?phases[s.phase]:'等待进度');
    text('message',s.message||'');
    const device=s.device==='cuda'?'CUDA':s.device==='cpu'?'CPU':'自动';
    const econ=s.economy==='cuda'?'CUDA':'CPU';
    const usage=s.gpu?.calls?' · 累计 '+num(s.gpu.calls)+' 次经济推理请求，CPU 复核或接管 '+num(s.gpu.cpuChecks)+' 次':'';
    text('workers',num(s.workers)+' 个采样线程 · '+num(s.services)+' 个 CPU 站位服务 · '+device+' 拟合'+
      (['sample','validate','mixed','compare'].includes(s.phase)?' · '+econ+' 经济推理':'')+usage);
    const date=new Date(s.updatedAt);
    text('updated',Number.isFinite(date.getTime())?date.toLocaleString('zh-CN',{hour12:false}):'—');
    text('cycle',ratio(s.cycle,s.cycles));
    text('seeds',num(s.seeds));
    text('games',num(s.games));
    text('stale',ratio(s.stale,s.patience));
    el('batch').hidden=!(s.phase!=='done'&&s.batchSize>0&&Number.isFinite(s.batchDone));
    if(!el('batch').hidden){
      text('fraction',ratio(s.batchDone,s.batchSize));
      el('progress').max=s.batchSize;
      el('progress').value=Math.max(0,Math.min(s.batchSize,s.batchDone));
    }
    html('examples',Object.entries(plans).map(([k,name])=>
      '<div>'+name+'<strong>'+num(s.examples?.[k]??0)+'</strong></div>').join(''));
    const coverage=Object.entries(s.coverage??{}).sort((a,b)=>b[1]-a[1]);
    html('coverage',coverage.map(([name,n])=>'<div>'+escape(name)+'<strong>'+num(n)+'</strong></div>').join('')||
      '<p>等待首批训练提议。</p>');
    const history=Array.isArray(s.history)?s.history.slice().reverse():[];
    html('history',history.map(h=>row(num(h.cycle),names(plans,h.trained),num(h.mixed?.b?.n),
      pair(h.mixed,'hidden'),pair(h.mixed,'high'),pair(h.mixed,'multi'),safe(h.mixed),names(methods,h.selected))).join('')||
      '<tr><td colspan="8">首轮结束后显示随机开局对照。</td></tr>');
    html('checks',history.flatMap(h=>Object.entries(methods).map(([k,name])=>{
      const q=h.checks?.[k];
      return q?row(num(h.cycle),name,num(q.b?.n),num(q.changed),pair(q,'hidden'),pair(q,'high'),pair(q,'multi'),
        pair(q,'court999'),num(q.losses),num(q.highLosses),safe(q)):'';
    })).join('')||'<tr><td colspan="11">等待候选策略验证。</td></tr>');
    const q=s.comparison;
    el('comparison').hidden=!q;
    if(q){
      text('verdict',safe(q)+' · 保护项损失 '+num(q.losses)+' 局 · 高层双通损失 '+num(q.highLosses)+' 局');
      html('final',[['第 20 轮基线',q.a],['本阶段策略',q.b]].map(([name,o={}])=>row(name,num(o.n),
        num(o.win),num(o.hidden),rate(o.hidden,o.n),num(o.high),rate(o.high,o.n),num(o.multi),num(o.court999))).join(''));
      const bonds=new Set([...Object.keys(q.a?.counts??{}),...Object.keys(q.b?.counts??{})]);
      text('bonds',[...bonds].map(k=>k+' '+num(q.a?.counts?.[k]??0)+' → '+num(q.b?.counts?.[k]??0)).join('　'));
    }
  }
  // Local script polling works over file://. Keep the last good view on a missed read.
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
<title>积木理论专项训练 · Ark-Auto</title>
<style>
*{box-sizing:border-box}
:root{--rule:#dbe5e2;--green:#12654f;--label:#50645f;background:#f4f6f4;color:#192b27;font:14px/1.6 "Segoe UI","Microsoft YaHei UI",sans-serif;font-variant-numeric:tabular-nums}
body,h1,h2,p{margin:0}
[hidden]{display:none!important}
main{max-width:1240px;margin:auto;padding:24px}
header,section{margin-bottom:16px}
.line,#examples>div,#coverage>div{display:flex;align-items:center;gap:12px;justify-content:space-between}
.line{flex-wrap:wrap}
h1{font-size:26px;font-weight:650}
h1 span{font-size:18px;color:var(--green);margin-right:16px}
h2{font-size:17px;font-weight:650}
small,p,footer{font-size:13px;color:var(--label)}
p:not(:empty){margin-top:8px}
#warning:not(:empty){margin-bottom:12px;color:#8a501a}
section{background:white;border:1px solid var(--rule);border-radius:12px;padding:18px 22px;min-width:0}
#state{color:var(--green);margin-right:12px}
#state[data-mode=failed]{color:#ad3226}
#state[data-mode=paused],#state[data-mode=budget]{color:#94581c}
#message{overflow-wrap:anywhere;white-space:pre-wrap}
#batch{margin-top:12px}
progress{display:block;accent-color:var(--green);width:100%;height:10px}
.metrics,.split,#coverage{display:grid;gap:16px}
.metrics{grid-template-columns:repeat(4,1fr);margin-top:16px;border-top:1px solid var(--rule);padding-top:14px}
.metrics strong{font-size:clamp(20px,3vw,28px);display:block}
.split{grid-template-columns:2fr 3fr}
#coverage{grid-template-columns:repeat(auto-fit,minmax(116px,1fr));gap:0 20px}
#examples,#coverage{margin-top:6px}
#examples div,#coverage div{border-bottom:1px solid var(--rule);padding:7px 0;overflow-wrap:anywhere}
#coverage p{grid-column:1/-1}
.scroll{overflow:auto;max-height:340px;margin-top:12px}
table{border-collapse:collapse;width:100%;white-space:nowrap;text-align:right}
th,td{border-bottom:1px solid var(--rule);padding:9px 10px}
th{position:sticky;top:0;background:#f4f7f5;color:var(--label);font-weight:500;font-size:13px}
tr>:first-child{text-align:left}
tbody tr:hover{background:#f6faf8}
@media(max-width:780px){main{padding:14px}.split{grid-template-columns:1fr;gap:0}.metrics{grid-template-columns:1fr 1fr}section{padding:14px}.line{gap:4px}}
</style></head><body><main>
<header class="line"><h1><span>Ark-Auto</span>积木理论专项训练</h1><small>上次更新 <span id="updated"></span>　每 4 秒读取</small></header>
<p id="warning" role="status"></p>
<section aria-label="当前进度"><div class="line"><h2><span id="state" role="status"></span><span id="phase"></span></h2><small id="workers"></small></div>
<p id="message"></p>
<div id="batch" hidden><div class="line">本批开局<strong id="fraction"></strong></div><progress id="progress" aria-label="本批开局进度"></progress></div>
<div class="metrics"><div>当前轮次 / 阶段末轮<strong id="cycle"></strong></div><div>开局数<strong id="seeds"></strong></div>
<div>仿真局数<strong id="games"></strong></div><div>连续未改进轮数 / 判稳门槛<strong id="stale"></strong></div></div>
<p>主线和隐藏核心都通过算双通。高层双通还要求至少一个盟约超过 500 层，多高层双通要求至少两个。只有通过独立验收，才考虑使用新策略。</p></section>
<section id="comparison" hidden><div class="line"><h2>独立验收</h2><small id="verdict"></small></div>
<p>两项比率都以全部独立开局为分母。下方按盟约列出基线和本阶段的高层双通局数，同一局可计入多个盟约。</p>
<div class="scroll"><table><thead><tr><th>策略</th><th>开局</th><th>主线</th><th>双通</th><th>双通率</th><th>高层双通</th><th>高层双通率</th><th>多高层双通</th><th>四合院 999 双通</th></tr></thead><tbody id="final"></tbody></table></div>
<p id="bonds"></p></section>
<div class="split"><section><h2>训练样本对数</h2><div id="examples"></div><p>同一开局可产生多对样本。</p></section>
<section><div class="line"><h2>目标盟约覆盖</h2><small>训练提议数</small></div><div id="coverage"></div></section></div>
<section><h2>逐轮随机验证</h2><p>箭头左侧为当前留用策略，首轮使用第 20 轮基线。右侧为候选策略。轮内留用仅用于后续训练。</p>
<div class="scroll"><table><thead><tr><th>轮次</th><th>已拟合策略</th><th>随机开局</th><th>双通</th><th>高层双通</th><th>多高层双通</th><th>保护检查</th><th>本轮留用</th></tr></thead><tbody id="history"></tbody></table></div></section>
<section><h2>候选策略对照</h2><p>单次干预每局最多改变一次买牌或保阵决策。动态接力在后续回合重新评估，再决定是否干预第二次。</p>
<div class="scroll"><table><thead><tr><th>轮次</th><th>策略</th><th>开局</th><th>改动局数</th><th>双通</th><th>高层双通</th><th>多高层双通</th><th>四合院 999 双通</th><th>保护项损失</th><th>高层双通损失</th><th>保护检查</th></tr></thead><tbody id="checks"></tbody></table></div></section>
<footer>关闭看板不影响后台训练。</footer>
</main><script>(${monitor.toString()})()</script></body></html>`;
}
