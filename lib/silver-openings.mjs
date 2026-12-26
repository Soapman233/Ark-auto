import assert from 'node:assert/strict';
import {Match} from '../.runtime/engine/server/match/Match.js';
import {getVersionData} from '../.runtime/engine/server/data.js';
import {VirtualScheduler} from '../.runtime/engine/server/match/scheduler.js';
import {alpha} from './models.mjs';
import {version} from './study.mjs';
import {quartet} from './silver-line.mjs';

// Stop at the public pool after AlphaArk chooses the ban group. No shop,
// reward, placement or battle outcome is inspected to include an opening.
export async function scanner(){
  const modeId='mode_single_20',data=getVersionData(version);
  const ai=await alpha('alpha_econ',data,null,modeId);
  return (seed,details=false,includePool=false)=>{
    const game=new Match({roomCode:'STUDY',mode:'solo',modeId,difficulty:data.config.modes[modeId].difficulty,
      seed,data,scheduler:new VirtualScheduler(),
      seats:[{seat:0,playerId:'local',name:'Ark-Auto',isBot:true,connected:true}],
      botStrategy:ai.strategy,botStrategySeats:{},botRehearsal:0,
      send:()=>true,broadcast(){},onEnd(){},log:{info(){},debug(){},warn(){},error(...args){throw Error(args.join(' '));}}});
    try{
      ai.setup(game,game.order[0]);
      game.start();
      assert.equal(game.phase,'INFO_CHECK');
      assert.ok([0,1].includes(game.bondChoice.picked));
      assert.ok(!game.errorCount);
      const pool=new Set([...game.pool.entries.keys()].map(id=>game.gd.chess(id).name));
      const eligible=quartet.every(name=>pool.has(name));
      if(!details)return eligible;
      const bonds=game.gd.bondIds.filter(id=>!game.gd.bond(id).noStack);
      const named=id=>game.gd.bond(id).name;
      return {seed,eligible,bans:game.disabledBonds.map(named),
        unavailable:bonds.filter(id=>!game.bondPlayable(id)).map(named),
        missing:quartet.filter(name=>!pool.has(name)),...(includePool?{pool}:{})};
    }finally{game.dispose();}
  };
}
// The two stress cohorts use only the public pool at INFO_CHECK.
export async function restrictedOpenings(first,count){
  const scan=await scanner(),noCore=[],doubleDraw=[];
  for(let seed=first;noCore.length<count||doubleDraw.length<count;seed++){
    assert.ok(seed<first+200*count,'指定禁用组合样本不足');
    const {eligible,bans,unavailable}=scan(seed,true);
    if(eligible)continue;
    if(unavailable.includes('莱塔尼亚')){
      if(noCore.length<count)noCore.push(seed);
    }else if(bans.includes('精准')&&bans.includes('奥术')&&doubleDraw.length<count){
      doubleDraw.push(seed);
    }
  }
  return {noCore,doubleDraw};
}
export async function openingAvailability(seeds){
  const scan=await scanner();
  return seeds.map(s=>scan(s,true));
}
// Additional paired stress test. Sample only the public draw and playable core.
export async function sargonOpenings(first,count){
  const scan=await scanner(),ids=[];
  for(let s=first;ids.length<count;s++){
    assert.ok(s<first+count*100,'萨尔贡公开组合不足');
    const {bans,unavailable}=scan(s,true);
    if(unavailable.includes('莱塔尼亚')&&bans.includes('精准')&&!unavailable.includes('萨尔贡'))ids.push(s);
  }
  return ids;
}
export async function eligibleOpenings(first,count){
  const scan=await scanner(),seeds=[];
  for(let seed=first;seeds.length<count;seed++){
    assert.ok(seed<first+100*count,'四人入池频率异常');
    if(scan(seed))seeds.push(seed);
  }
  return seeds;
}
