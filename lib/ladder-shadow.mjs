// A fresh, disposable court-09 view of an ArkHarness ScreenState. Never start
// a Match here: its constructor would draw a map, bans and hidden opponents.
import {getVersionData} from '../.runtime/engine/server/data.js';
import {GameData} from '../.runtime/engine/server/match/gamedata.js';
import {PlayerState} from '../.runtime/engine/server/match/PlayerState.js';
import {buildDeployMap} from '../.runtime/engine/server/match/board.js';
import {computeBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {version} from './study.mjs';

const data=getVersionData(version);
if(data.config.version.id!==version||version!=='act3autochess@V3_1_1')throw Error('court-09 数据版本不匹配');

function check(st){
  const {config,match,self}=st;
  const v=config?.version?.id??config?.version??config?.dataId;
  if(v&&v!==version)throw Error('实机数据版本不匹配');
  if(!Object.hasOwn(data.config.modes,config?.modeId)||!Number.isInteger(match?.round)||
     !Array.isArray(self?.board)||!Array.isArray(self.bonds))throw Error('实机回合数据不完整');
}

// Capture the FIRST readable prep frame of each round. A modal can obscure HP.
export function layerSnapshot(st){
  check(st);
  const {self,match,config}=st;
  if(!Number.isFinite(self.lp)||!Number.isFinite(self.shop?.level))return null;
  const bonds={};
  for(const b of self.bonds){
    if(!b.active)continue;
    const bond=data.bonds[b.bondId];
    if(!bond||!Number.isFinite(b.layers))return null;
    bonds[bond.name]=b.layers;
  }
  const units=[];
  for(const p of self.board){
    if(p?.kind!=='chess')continue;
    const rec=data.chess[p.id];
    if(!rec)return null;
    units.push((rec.isGolden?'★':'')+rec.name);
  }
  return {round:match.round,modeId:config.modeId,stageId:match.stageId,
    hp:self.lp,shop:self.shop.level,bonds,units};
}

export function shadow(st,previousLayers=null){
  check(st);
  const {config,match,self}=st;
  const gd=new GameData(data,config.modeId);
  const stage=gd.stage(match.stageId);
  if(!stage||!Array.isArray(match.disabledBonds)||!Array.isArray(self.hand)||!self.shop)
    throw Error('实机棋盘、禁用羁绊或手牌不完整');
  const disabledBonds=[...match.disabledBonds],off=new Set([...disabledBonds,...gd.modeInactiveBonds]);
  // Same availability test as Match.bondPlayable. Only test membership of
  // eligible operators, never assume a particular remaining shared stock.
  const eligible=new Set();
  for(const id of gd.visibleChess){
    const c=gd.chess(id);
    if(gd.poolCopies(id)>0&&!gd.bondsExclude(c,off))for(const k of c.bonds??[])eligible.add(k);
  }
  const boss=match.round===gd.bossRound||match.round===gd.hiddenRound;
  const field=({normal:'normal',bossLeft:'bossL',bossRight:'bossR',bossL:'bossL',bossR:'bossR'})[self.deployField]
    ??(boss?(gd.isSolo?'bossL':null):'normal');
  let syntheticUid=0;
  const m={
    gd,modeId:config.modeId,phase:'PREP',stage,stageId:match.stageId,round:match.round,
    bossId:match.bossId??null,hiddenBossId:match.hiddenBossId??null,disabledBonds,
    bondPlayable(id){
      return eligible.has(id)&&!gd.modeInactiveBonds.has(id)&&
        !(gd.regulationBondDraw&&gd.bond(id)?.isCore&&disabledBonds.includes(id));
    },
    deployFieldOf:()=>field,
    deployMapFor(ps){
      if(!field)return new Map();
      const tiles=buildDeployMap(stage,{field,deviceOverrides:ps.deviceOverrides,tileOverrides:ps.tileOverrides});
      if(self.deployTiles)for(const [k,kind] of tiles)if(self.deployTiles[k]!==kind)tiles.delete(k);
      return tiles;
    },
    // No shop draws, battle effects, scheduler or UI callbacks during a
    // hypothetical rearrangement. Temporary token IDs cannot alias live IDs.
    nextUid:()=>--syntheticUid,markPrivate(){},dispatch(){},dispose(){},
    arkLastRound:null
  };
  const ps=new PlayerState(m,{playerId:self.playerId??'local',seat:0,isBot:false,connected:true,diy:self.diy});
  const own=structuredClone(self);
  ps.lp=own.lp;
  ps.funds=own.funds;
  ps.bandId=own.bandId;
  ps.shop=own.shop;
  ps.shop.slots??=[];
  ps.offers=own.shop.rewardOffer?[own.shop.rewardOffer]:own.offers??[];
  // Live quotes already account for discounts. Unknown prices cannot be used.
  ps.priceOf=slot=>Number.isFinite(slot?.price)?slot.price:Infinity;
  ps.prepsEnded=m.round-1;
  if(Number.isInteger(own.deployCap))ps.deployCapBonus=own.deployCap-gd.deployCap;
  for(const k of ['deviceOverrides','tileOverrides','bondCountBonus','commandMarks','bounties'])
    if(own[k]!=null)ps[k]=own[k];
  const seen=new Set();
  function piece(p){
    if(!p)return null;
    if(!Number.isInteger(p.uid)||seen.has(p.uid)||p.kind==='chess'&&!ps.gd.chess(p.id))
      throw Error('干员身份缺失或重复');
    seen.add(p.uid);
    p.meta??={};
    if(p.kind==='chess')p.items=(p.items??[]).map(it=>typeof it==='string'?
      {kind:'item',id:it,uid:m.nextUid(),meta:{}}:it);
    return p;
  }
  ps.hand=own.hand.map(piece);
  ps.temp=(own.temp??ps.temp).map(piece);
  for(const p of own.board){
    if(!p)continue;
    const key=p.row+','+p.col;
    if(!Number.isInteger(p.row)||!Number.isInteger(p.col)||ps.board.has(key))throw Error('棋盘位置异常');
    ps.board.set(key,piece(p));
  }
  ps.layers=Object.fromEntries(own.bonds.filter(b=>Number.isFinite(b.layers)).map(b=>[b.bondId,b.layers]));
  ps.bonds=computeBonds(ps.gd,ps);
  const now=layerSnapshot(st);
  if(now&&previousLayers?.round===now.round-1&&previousLayers.modeId===now.modeId&&previousLayers.stageId===now.stageId){
    // The current first shop is the closest observable post-battle frame.
    // This estimate includes changes made during the previous preparation.
    m.arkLastRound={...now,round:previousLayers.round,before:structuredClone(previousLayers),
      source:'first-prep-delta'};
  }
  return {m,ps};
}
