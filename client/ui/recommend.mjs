// Mirrors GameData.bondsExclude for regulation. Never count stock or predict a draw.
export function availability(pool, info) {
  const disabled = new Set(info.disabled || []);
  const inactive = new Set([...(pool.modes[info.modeId] || []), ...(info.static || [])]);
  const core = new Set(pool.core);
  const off = id => inactive.has(id) || disabled.has(id);
  const units = new Set(), affiliations = new Set();
  for (const [name,bonds] of pool.units) {
    const mains = bonds.filter(id => core.has(id));
    if (bonds.length && (mains.length ? mains : bonds).every(off)) continue;
    units.add(name);
    for (const id of bonds) {
      if (!inactive.has(id) && !(core.has(id) && disabled.has(id))) affiliations.add(id);
    }
  }
  return {units, affiliations, inactive};
}

export function rank(pool, styles, info={}) {
  const {units, affiliations, inactive} = availability(pool,info);
  const owned = new Set(info.owned), borrowed = new Set(info.borrowed);
  const known = !!info.known, some = known || !!info.disabled?.length || !!inactive.size;
  const evidence = some || !!info.commander || !!owned.size || !!borrowed.size;
  return styles.map((s,index) => {
    const reasons=[], notes=[];
    const primary=pool.bonds[s.main];
    const present=s.core.filter(n=>owned.has(n));
    const missing=s.core.filter(n=>!owned.has(n)&&!units.has(n));
    const other=s.support.filter(id=>!affiliations.has(id));
    const hits=[s.main,...s.support].filter(id=>borrowed.has(id)&&affiliations.has(id));
    let blocked='', score=0;
    // Strict formations only. An optional support or a randomly drawn
    // secondary bond does not make a formation impossible.
    if (info.modeId==='mode_multi_funny' && ['court','assist','victoria'].includes(s.id))
      blocked='标准模拟禁用「灵巧」，该流派无法成型';
    else if (!affiliations.has(s.main)) blocked=primary+'无法入池';
    else if (missing.length && missing.length===s.core.length) blocked='核心干员均无法入池';
    if (info.commander && s.commander) {
      if (info.commander===s.commander) {
        reasons.push('指挥官'+pool.bands[info.commander]+'匹配'); score+=26;
      } else {notes.push('建议指挥官为'+pool.bands[s.commander]);score-=10;}
    }
    if(present.length) {
      reasons.push('已有'+present.join('、'));
      score+=present.length*14+12*present.length/s.core.length;
    }
    if(hits.length) {
      reasons.push('可借用'+hits.map(id=>pool.bonds[id]).join('、'));
      score+=hits.includes(s.main)?18:8;
    }
    if(missing.length) {notes.push(missing.join('、')+'不在当前牌池');score-=26*missing.length/s.core.length;}
    if(other.length){notes.push(other.map(id=>pool.bonds[id]).join('、')+'受限');score-=7*other.length;}
    if(!blocked&&known&&!missing.length){
      reasons.push('核心干员均可入池');score+=12;
    }
    if(!blocked&&!known&&info.scope==='core'&&pool.core.includes(s.main)){
      reasons.push(primary+'主盟约可用');score+=8;
    }
    if(!blocked && info.disabled?.includes(s.main))
      notes.push(primary+'在附属禁用栏，仍有其他盟约成员可携带');
    if(!known&&evidence) notes.push('卡池信息不完整');
    if(blocked){score=-1000;reasons.length=0;}
    return {style:s,index,blocked,reasons,notes,score,evidence};
  }).sort((a,b)=>b.score-a.score||a.index-b.index);
}

export function modeName(info) {
  const names={mode_multi_funny:'标准模拟',mode_multi_normal:'险境模拟',mode_multi_hard:'绝境模拟',mode_multi_abyss:'终极模拟'};
  if(names[info.modeId])return names[info.modeId];
  if(/^mode_single_\d+$/.test(info.modeId))return '独立模拟 N'+info.modeId.split('_').pop();
  return info.mode==='joint'?'联合模拟':info.mode==='solo'?'独立模拟':'模式未识别';
}

export function launchBlock({info,live,item,device,token,equipped}) {
  if(!equipped)return '本机缺少实机模型或运行环境';
  if(item.style.status!=='rules')return '仅供研究，可加入训练计划';
  if(item.blocked)return item.blocked+'，请切换流派';
  if(info.source==='history'||info.replay)return '回放仅供分析，请先读取本局';
  if(!live?.ready||live.device!==device||live.token!==token)return '请在游戏整备阶段读取本局';
  if(!['solo','joint'].includes(live.mode))return '未确认模拟模式，请重新读取';
  if(live.mode==='solo'&&!/^mode_single_(1\d|20)$/.test(live.modeId))return '独立模拟支持 N10 至 N20';
  if(live.mode==='joint'&&!/^mode_multi_(funny|normal|hard|abyss)$/.test(live.modeId))return '未确认联合模拟难度';
  return '';
}

// Keep a briefing only for the same device and mode when going directly to preparation.
// A snapshot from the library never becomes evidence for a live request.
export function combine(previous, data, now) {
  const fresh={...data,source:'device',at:now};
  if (!previous || previous.replay || previous.source!=='device' || previous.device!==fresh.device || previous.token!==fresh.token ||
      now-previous.at>120000 || previous.modeId && fresh.modeId && previous.modeId!==fresh.modeId ||
      previous.commander && fresh.commander && previous.commander!==fresh.commander ||
      previous.round && fresh.round && previous.round!==fresh.round || !fresh.ready) return fresh;
  if(previous.borrowed?.length)fresh.borrowed=previous.borrowed.filter(k=>!fresh.disabled?.includes(k));
  if(fresh.known || !['briefing','matchInfo'].includes(previous.scene) && !previous.corrected ||
      (!previous.known&&!previous.disabled?.length))return fresh;
  return {...fresh,known:previous.known,scope:previous.scope,disabled:previous.disabled,carried:true};
}
