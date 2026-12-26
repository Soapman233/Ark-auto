import {test} from 'node:test';
import assert from 'node:assert/strict';
import {runInNewContext} from 'node:vm';
import {panel} from '../lib/brick-panel.mjs';

function mount(){
  const html=panel(),ids=[...html.matchAll(/ id="([^"]+)"/g)].map(m=>m[1]);
  assert.equal(new Set(ids).size,ids.length);
  assert.match(html,/只有通过独立验收/);
  const el=Object.fromEntries(ids.map(id=>[id,{dataset:{}}]));
  const window={},pending=new Set();
  let tick;
  const document={
    getElementById:id=>el[id],
    createElement(tag){
      assert.equal(tag,'script');
      return {remove(){pending.delete(this);}};
    },
    head:{appendChild:script=>pending.add(script)}
  };
  const setInterval=(fn,n)=>{tick=fn;assert.equal(n,4000);};
  runInNewContext(html.split('<script>')[1].split('</script>')[0],{document,window,setInterval});
  function load(data){
    tick();tick();
    assert.equal(pending.size,1);
    const [script]=pending;
    assert.match(script.src,/^\.\/progress\.js\?t=\d+-\d+$/);
    if(data===null)script.onerror();
    else{window.arkStatus=data;script.onload();}
    assert.equal(pending.size,0);
    return script.src;
  }
  return {el,load};
}

test('brick panel polls the local snapshot and retains progress on read errors',()=>{
  const {el,load}=mount();
  const src=load(null);
  assert.match(el.warning.textContent,/等待/);
  assert.equal(el.comparison.hidden,true);
  const next=load({state:'running',phase:'sample',device:'cuda',cycle:15,cycles:22,seeds:20,games:32,
    batchSize:128,batchDone:20,workers:8,services:2,message:'<img>',coverage:{'<img>':1,萨尔贡:7},
    examples:{bridge:7,protect:4,relay:1},updatedAt:'2000-01-01T00:00:00Z'});
  assert.notEqual(next,src);
  assert.equal(el.phase.textContent,'同开局采样');
  assert.equal(el.message.textContent,'<img>');
  assert.equal(el.cycle.textContent,'15 / 22');
  assert.equal(el.seeds.textContent,'20');
  assert.equal(el.games.textContent,'32');
  assert.match(el.workers.textContent,/8 .*2 .*CUDA/);
  assert.equal(el.progress.max,128);
  assert.equal(el.progress.value,20);
  assert.match(el.examples.innerHTML,/桥接选牌.*7.*关键干员保护.*4.*动态接力.*1/);
  assert.match(el.coverage.innerHTML,/萨尔贡.*7.*&lt;img&gt;/);
  assert.match(el.warning.textContent,/5 分钟/);
  load(null);
  assert.match(el.warning.textContent,/仍显示/);
  assert.equal(el.seeds.textContent,'20');
  for(const [state,label] of [['paused','已暂停'],['failed','训练出错'],['stable','达到停训条件']]){
    load({state,phase:'done',batchSize:128,batchDone:128});
    assert.equal(el.state.textContent,label);
    assert.equal(el.batch.hidden,true);
    assert.equal(el.warning.textContent,'');
  }
});

test('brick panel separates per-method, random and independent checks, with rates over all starts',()=>{
  const {el,load}=mount();
  const a={n:40,win:40,hidden:38,high:3,multi:1,court999:0,counts:{精准:4}};
  const b={...a,high:4,counts:{精准:4,灵巧:1}};
  const q={a,b,changed:3,losses:0,highLosses:0,safe:true};
  load({state:'stable',phase:'done',stale:3,patience:3,comparison:q,history:[
    {cycle:15,trained:['bridge','protect'],selected:['single'],checks:{single:q,relay:{...q,safe:false}},mixed:q},
    {cycle:16,trained:['relay'],selected:[],checks:{},mixed:null}
  ]});
  assert.equal(el.stale.textContent,'3 / 3');
  assert.match(el.history.innerHTML,/16.*动态接力.*无.*15.*桥接选牌、关键干员保护.*3 → 4.*通过保护检查.*单次干预/);
  assert.match(el.checks.innerHTML,/单次干预.*通过保护检查.*动态接力.*未通过保护检查/);
  assert.equal(el.comparison.hidden,false);
  assert.match(el.final.innerHTML,/第 20 轮基线.*95\.00%.*7\.50%.*本阶段策略.*10\.00%/);
  assert.match(el.bonds.textContent,/精准 4 → 4.*灵巧 0 → 1/);
  assert.match(el.verdict.textContent,/高层双通损失 0 局/);
  load({history:[{cycle:17,checks:{single:{...q,parentSafe:false}},mixed:{...q,parentSafe:false}}]});
  assert.equal(el.comparison.hidden,true);
  for(const id of ['history','checks'])assert.match(el[id].innerHTML,/未通过基线保护/);
});
