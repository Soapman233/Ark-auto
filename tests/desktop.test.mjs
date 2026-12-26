import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync,readFileSync} from 'node:fs';
import {rank,availability,combine,launchBlock} from '../client/ui/recommend.mjs';
const load=name=>JSON.parse(readFileSync(new URL('../client/data/'+name+'.json',import.meta.url)));
const pool=load('pool'),styles=load('styles'),[pc,solo]=load('examples');
const item=(id,info={})=>rank(pool,styles,info).find(r=>r.style.id===id);

test('目录 ID、干员、盟约、指挥官与来源一致',()=>{
 assert.equal(new Set(styles.map(s=>s.id)).size,styles.length);
 for(const s of styles){
  assert.ok(s.steps.length===3 && s.sources.length>0 && s.core.length>0);
  for(const id of [s.main,...s.support])assert.ok(pool.bonds[id],id);
  assert.ok(!s.commander||pool.bands[s.commander],s.name);
  for(const unit of [...s.core,...s.flex])assert.ok(pool.units.some(([name])=>name===unit),unit);
  for(const ref of s.sources)assert.match(ref.url,/^https:\/\/www\.bilibili\.com\/video\/BV[a-zA-Z0-9]{10}\/$/);
 }
});
test('不同模式和两局实录的入池判断与网页引擎一致',{skip:!existsSync(new URL('../.runtime/engine/server/data.js',import.meta.url))},async()=>{
 const {getVersionData}=await import('../.runtime/engine/server/data.js');
 const {GameData}=await import('../.runtime/engine/server/match/gamedata.js');
 const data=getVersionData(pool.version);
 for(const mode of Object.keys(data.config.modes)){
  const gd=new GameData(data,mode);
  for(const disabled of [pc.disabled,solo.disabled,[],pool.core]){
   const expected=new Set(),bonds=new Set(),off=new Set([...gd.modeInactiveBonds,...disabled]);
   for(const id of gd.visibleChess){
    const c=gd.chess(id);
    if(gd.poolCopies(id)<=0||gd.bondsExclude(c,off))continue;
    expected.add(c.name);
    for(const k of c.bonds)if(!gd.modeInactiveBonds.has(k)&&!(gd.bond(k).isCore&&disabled.includes(k)))bonds.add(k);
   }
   const actual=availability(pool,{modeId:mode,disabled});
   assert.deepEqual(actual.units,expected);assert.deepEqual(actual.affiliations,bonds);
  }
 }
});
test('未读到不推荐，当前持牌和借用影响排序，禁用仍优先',()=>{
 assert.ok(rank(pool,styles).every(s=>!s.evidence&&s.reasons.length===0));
 assert.equal(rank(pool,styles,{owned:['佩佩','凛御银灰','Mon3tr']})[0].style.id,'court');
 assert.equal(rank(pool,styles,{borrowed:['sargonShip']})[0].style.id,'sargon');
 assert.ok(item('sargon',{disabled:['sargonShip'],borrowed:['sargonShip']}).blocked);
 assert.ok(!item('court',pc).blocked);assert.ok(item('court',pc).notes.some(n=>n.includes('附属')));
 assert.ok(item('xiexu',solo).blocked);
 assert.ok(item('xiexu',{scope:'core',disabled:['yanShip']}).reasons.includes('叙拉古主盟约可用'));
});
test('只在同一设备和时限内沿用本局信息，历史数据不会混入新局',()=>{
 const brief={...pc,device:'pc',token:'1:2',source:'device',scene:'matchInfo',at:1000};
 const frame={modeId:pc.modeId,device:'pc',token:'1:2',round:5,ready:true,disabled:[],known:false};
 assert.ok(combine(brief,frame,2000).known);
 for(const change of [{source:'history'},{device:'adb'},{token:'3:4'},{at:-120000},{round:6},{modeId:solo.modeId}]){
  assert.ok(!combine({...brief,...change},frame,2000).known);
 }
});
test('接管校验拒绝历史数据、研究打法、错误设备和不支持的规程',()=>{
 const live={device:'pc',token:'1:2',mode:'solo',modeId:'mode_single_17',ready:true};
 const args={live,info:live,item:item('court'),device:'pc',token:'1:2',equipped:true};
 assert.equal(launchBlock(args),'');
 for(const change of [{info:pc},{item:item('meter')},{item:item('sargon',{disabled:['sargonShip']})},{device:'adb'},{live:{...live,modeId:'mode_single_9'}},{live:null},{equipped:false}]){
  assert.ok(launchBlock({...args,...change}));
 }
});
