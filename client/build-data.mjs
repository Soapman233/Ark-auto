// Regenerate after changing the local simulator. Runtime only needs the slim catalog.
import {createHash} from 'node:crypto';
import {existsSync,readFileSync,writeFileSync} from 'node:fs';
import {getVersionData} from '../.runtime/engine/server/data.js';
import {GameData} from '../.runtime/engine/server/match/gamedata.js';
const version='act3autochess@V3_1_1';
const data=getVersionData(version);
if(data.config.version.id!==version)throw Error('引擎版本不匹配');
const out=(name,x)=>writeFileSync(new URL('./data/'+name+'.json',import.meta.url),JSON.stringify(x,null,2)+'\n');
const kit=new URL('../.runtime/ark-full/ArkHarness/',import.meta.url);
const names=entries=>Object.fromEntries(Object.entries(entries).map(([k,v])=>[k,v.name]));
const bands=names(data.bands), portraits={}, modes={};
for(const [id,name] of Object.entries(bands)){
  const file=createHash('sha256').update(name).digest('hex')+'.png';
  if(existsSync(new URL('resource/image/commander/'+file,kit)))portraits[id]=file;
}
let ids;
for(const mode of Object.keys(data.config.modes)){
  const gd=new GameData(data,mode);
  const units=gd.visibleChess.filter(id=>gd.poolCopies(id)>0);
  if(!gd.regulationBondDraw||ids&&units.join()!==ids.join())throw Error('需要更新卡池计算规则');
  ids=units;
  modes[mode]=[...gd.modeInactiveBonds];
}
const core=Object.keys(data.bonds).filter(k=>data.bonds[k].isCore);
out('pool',{version,bands,portraits,bonds:names(data.bonds),core,modes,units:ids.map(id=>{
  const {name,bonds}=data.chess[id];
  return [name,bonds];
})});
// Only export the two explicitly selected prep snapshots. No raw player or screen data.
if(process.argv.includes('--fixtures')){
  const examples=[];
  for(const [path,round,label] of [['alpha-ark/game00',5,'PC 联合模拟'],['strong/game07',1,'MuMu 独立模拟 N17']]){
    const logs=readFileSync(new URL('logs/live/'+path+'/decisions.jsonl',kit),'utf8').trim().split(/\r?\n/).map(line=>JSON.parse(line));
    const {state:s}=logs.find(r=>r.screen==='prep'&&r.state?.match?.round===round);
    const owned=[...new Set([...s.self.board,...s.self.hand].filter(u=>u?.kind==='chess').map(u=>data.chess[u.id].name))];
    const modeId=s.config.modeId;
    examples.push({label,round,modeId,mode:modeId.startsWith('mode_multi')?'joint':'solo',commander:s.self.bandId,
      owned,disabled:s.match.disabledBonds,known:true,source:'history',ready:false});
  }
  out('examples',examples);
}
