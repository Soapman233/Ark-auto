import {test} from 'node:test';
import assert from 'node:assert/strict';
import {runInNewContext} from 'node:vm';
import {panel} from '../lib/special-panel.mjs';

function mount(){
  const html=panel(),ids=[...html.matchAll(/ id="([^"]+)"/g)].map(m=>m[1]);
  assert.equal(ids.length,new Set(ids).size);
  const el=Object.fromEntries(ids.map(id=>[id,{dataset:{}}]));
  const window={},pending=new Set();
  let tick;
  const document={
    getElementById:id=>el[id],
    createElement(tag){
      assert.equal(tag,'script');
      return {remove(){pending.delete(this);}};
    },
    head:{appendChild:s=>pending.add(s)}
  };
  const setInterval=(fn,n)=>{tick=fn;assert.equal(n,4000);};
  runInNewContext(html.split('<script>')[1].split('</script>')[0],{document,window,setInterval});
  function load(data){
    tick();
    assert.equal(pending.size,1);
    const [s]=pending;
    assert.match(s.src,/^\.\/progress\.js\?t=\d+-\d+$/);
    if(data===null)s.onerror();
    else{window.arkStatus=data;s.onload();}
    assert.equal(pending.size,0);
    return s.src;
  }
  return {el,load};
}

test('special panel polls locally, escapes data and preserves the prior snapshot on failure',()=>{
  const {el,load}=mount();
  const first=load(null);
  assert.match(el.warning.textContent,/等待/);
  assert.equal(el.comparison.hidden,true);
  const src=load({state:'running',phase:'scan',cycle:2,cycles:8,batchDone:7,batchSize:20,workers:8,services:2,
    message:'<iframe>',train:{court:6,pallas:2,sargon:3,variety:4},coverage:{'<img>':1,灵巧:6},examples:{build:4,sustain:2},
    updatedAt:'2000-01-01T00:00:00Z'});
  assert.notEqual(src,first);
  assert.equal(el.phase.textContent,'筛选公开卡池');
  assert.equal(el.message.textContent,'<iframe>');
  assert.equal(el.cycle.textContent,'2 / 8');
  assert.equal(el.pairs.textContent,'15');
  assert.match(el.examples.textContent,/补齐四人 4.*持续叠层 2/);
  assert.equal(el.progress.max,20);
  assert.equal(el.progress.value,7);
  assert.match(el.arms.innerHTML,/四合院.*width:40%.*帕拉斯.*萨尔贡.*禁用转阵/);
  assert.match(el.coverage.innerHTML,/灵巧.*&lt;img&gt;/);
  assert.match(el.warning.textContent,/5 分钟/);
  load(null);
  assert.match(el.warning.textContent,/仍显示上次/);
  assert.equal(el.pairs.textContent,'15');
  for(const [state,label] of [['paused','已暂停'],['failed','训练出错'],['budget','已达预算'],['stable','达到停训条件']]){
    load({state,phase:'done',batchSize:2,batchDone:2});
    assert.equal(el.state.textContent,label);
    assert.equal(el.batch.hidden,true);
  }
});

test('special panel separates targeted, mixed and independent comparisons and uses all openings',()=>{
  const {el,load}=mount();
  const a={n:40,hidden:38,high:3,court:0,lost:2},b={n:40,hidden:38,high:4,court:2,lost:0};
  const q={a,b,changed:3,losses:0,safe:true,accept:true};
  load({state:'stable',phase:'done',stale:3,patience:3,comparison:q,history:[
    {cycle:1,trained:['build','hold'],selected:['court'],checks:{court:q,sargon:{...q,accept:false}},mixed:q},
    {cycle:2,trained:['focus'],selected:[],checks:{},mixed:null}
  ]});
  assert.equal(el.stale.textContent,'3 / 3');
  assert.match(el.history.innerHTML,/保留来源.*无.*补齐四人、保阵.*3 → 4.*通过保护检查.*四合院/);
  assert.match(el.checks.innerHTML,/有效叠层 0 → 2.*后期失效 2 → 0.*未晋级/);
  assert.equal(el.comparison.hidden,false);
  assert.match(el.final.innerHTML,/第 20 轮留用策略.*7\.50%.*专项留用策略.*10\.00%/);
  assert.match(el.verdict.textContent,/保护项损失 0 局/);
  load({history:[{cycle:1,checks:{court:{...q,accept:false,parentSafe:false}},mixed:{...q,parentSafe:false}}]});
  for(const id of ['history','checks'])assert.match(el[id].innerHTML,/未通过第 20 轮保护检查/);
});

test('continuation separates the stage milestone from stopping and shows the entry plan',()=>{
  const {el,load}=mount();
  load({state:'running',phase:'sample',cycle:17,cycles:24,warmSeeds:1920,
    evidence:{counts:{pallas:5,sargon:7}},examples:{entry:4}});
  assert.match(el.stageTitle.textContent,/阶段末轮/);
  assert.match(el.stage.textContent,/1,920.*自动进入下一阶段/);
  assert.match(el.evidence.textContent,/帕拉斯 5 \/ 12.*萨尔贡 7 \/ 12/);
  assert.match(el.examples.textContent,/帕拉斯起手 4/);
});
