import {pieceBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {parseKey,pieceDir,tileKey} from '../.runtime/engine/server/match/board.js';
import {DIRS,frontOf} from '../.runtime/engine/server/sim/dir.js';

const empty = () => ({center:null,behind:null,amiya:false,mon:false,warfarin:false,full:false,moves:[]});
const front = (u,k=1) => tileKey(...frontOf(u.row,u.col,u.dir,k));
const adjacent = (a,b) => Math.max(Math.abs(a.row-b.row),Math.abs(a.col-b.col))===1;

function unitsOf(ps) {
  const units=[];
  for(const [key,piece] of ps.board) {
    if(piece.kind!=='chess') continue;
    const [row,col]=parseKey(key);
    const name=ps.gd.chess(piece.id)?.name;
    const active=pieceBonds(ps.gd,piece,ps.m?.rules)
      .some(id=>ps.bonds[id]?.active && !ps.gd.bond(id)?.noStack);
    units.push({key,row,col,piece,name,active,dir:pieceDir(piece)});
  }
  return units;
}

// Amiya and Warfarin buff the operator directly in front of them. Mon3tr
// covers the diagonals as well.
function readCourt(units,center,focus) {
  const pepe=center.name==='佩佩';
  const rear=pepe && units.find(u=>u.key===front(center,-1) && u.active);
  if(!center.active && !rear) return null;
  const faces=u=>front(u)===center.key;
  const amiya=units.filter(u=>u.name==='阿米娅' && faces(u));
  const mon=units.filter(u=>u.name==='Mon3tr' && adjacent(u,center));
  const warfarin=units.some(u=>u.name==='华法琳' && faces(u));
  const full=!!rear && amiya.some(u=>u!==rear) && mon.some(u=>u!==rear);
  const result={center:center.name,behind:rear?.name??null,amiya:!!amiya.length,
    mon:!!mon.length,warfarin,full,moves:[]};
  const rearPriority=rear?.name==='凛御银灰' ? (faces(rear)?4:3) : rear?.name==='仇白'?2:0;
  // Compare complete courts first, then coverage and the quality of the rear
  // slot. A single available support still benefits a developing formation.
  const coverage=Number(!!rear)+Number(result.amiya)+Number(result.mon)+Number(warfarin);
  const preferred=focus && rear && rear.name===focus ? 6 : 0;
  const score=1000*pepe+100*full+10*coverage+rearPriority+preferred+2*result.amiya+result.mon;
  return {result,score};
}

function moveGroups(ps,units,center,focus) {
  const owners=new Set([...ps.board.values()].filter(p=>p.kind==='token').map(p=>p.ownerUid));
  const sides=DIRS.map(dir=>{
    const [row,col]=frontOf(center.row,center.col,dir,-1);
    return {row,col,dir};
  });
  const corners=[-1,1].flatMap(dr=>[-1,1].map(dc=>({row:center.row+dr,col:center.col+dc})));
  const groups=[[],[],[],[],[]];
  // _legal may lazily cache the deployment map on its receiver.
  const view=Object.create(ps);
  for(const u of units) {
    if(owners.has(u.piece.uid) || !view._legal(u.piece,u.row,u.col)) continue;
    const add=(group,{row,col,dir=u.dir})=>{
      const key=tileKey(row,col);
      if(key===u.key && dir===u.dir) return;
      if(!view._legal(u.piece,row,col)) return;
      groups[group].push({u,next:{...u,key,row,col,dir}});
    };
    if(u===center && u.name==='佩佩') {
      for(const dir of DIRS) add(0,{row:u.row,col:u.col,dir});
    } else if(u.name==='Mon3tr') {
      for(const pos of [...corners,...sides]) add(1,{...pos,dir:u.dir});
    } else if(center.name==='佩佩' && u.active && ['凛御银灰','仇白',focus].includes(u.name)) {
      for(const pos of sides) add(2,u.name==='凛御银灰'?pos:{...pos,dir:u.dir});
    } else if(u.name==='阿米娅' || u.name==='华法琳') {
      for(const pos of sides) add(u.name==='阿米娅'?3:4,pos);
    }
  }
  return groups.filter(g=>g.length);
}

function planCourt(ps,plan,focus) {
  const units=unitsOf(ps);
  const occupied=new Set(ps.board.keys());
  const moves=[];
  let best=empty(), bestScore=-1, bestDistance=Infinity;
  for(const center of units) {
    if(center.name!=='佩佩' && center.name!=='霍尔海雅') continue;
    if(center.name==='霍尔海雅' && !center.active) continue;
    const groups=plan?moveGroups(ps,units,center,focus):[];
    // Each group may stay in place or perform one move. Only touch private
    // projections here, including when a previous move frees a useful tile.
    function search(i,distance) {
      if(i===groups.length) {
        const state=readCourt(units,center,focus);
        if(!state || state.score<bestScore) return;
        if(state.score===bestScore && (moves.length>best.moves.length ||
          (moves.length===best.moves.length && distance>=bestDistance))) return;
        bestScore=state.score;
        bestDistance=distance;
        best={...state.result,moves:moves.slice()};
        return;
      }
      search(i+1,distance);
      for(const {u,next} of groups[i]) {
        if(next.key!==u.key && occupied.has(next.key)) continue;
        const prev={...u};
        occupied.delete(u.key);
        occupied.add(next.key);
        Object.assign(u,next);
        moves.push({uid:u.piece.uid,name:u.name,row:u.row,col:u.col,dir:u.dir});
        search(i+1,distance+Math.abs(prev.row-u.row)+Math.abs(prev.col-u.col));
        moves.pop();
        occupied.delete(next.key);
        occupied.add(prev.key);
        Object.assign(u,prev);
      }
    }
    search(0,0);
  }
  return best;
}

export function inspectCourt(ps) {
  return planCourt(ps,false);
}

export function arrangeCourt(ps,apply=false,focus=null) {
  const plan=planCourt(ps,true,focus);
  if(!apply || !plan.moves.length) return plan;
  for(const {uid,name,row,col,dir} of plan.moves) {
    const key=tileKey(row,col);
    const piece=[...ps.board.values()].find(p=>p.uid===uid);
    const occupant=ps.board.get(key);
    if(!piece || (occupant && occupant!==piece) || !ps._legal(piece,row,col))
      throw Error(`四合院站位不可用 ${name} ${key}`);
    const result=ps.move(uid,{area:'board',row,col},dir);
    const placed=ps.board.get(key);
    if(!result?.ok || placed?.uid!==uid || pieceDir(placed)!==dir)
      throw Error(`四合院站位失败 ${name} ${key}`);
  }
  return {...inspectCourt(ps),moves:plan.moves};
}
