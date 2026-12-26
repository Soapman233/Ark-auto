import {pool} from '../lib/squad-pool.mjs';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import assert from 'node:assert/strict';
const styles=JSON.parse(readFileSync('client/data/styles.json','utf8'));
const dir='runs/desktop-lab/squad-diagnostics/';
mkdirSync(dir,{recursive:true});
const seeds=process.argv.slice(2).map(Number);
const jobs=seeds.map(first=>{
  assert.ok(Number.isSafeInteger(first)&&first>0);
  return {key:'probe-'+first,style:styles[0],first,phase:'diagnostic',variants:['base','full']};
});
await pool(jobs,{workers:2,policy:'squad-plan'},v=>{
  assert.equal(v.key,'probe-'+v.seed);
  writeFileSync(dir+v.key+'.json',JSON.stringify(v));
  const a=v.out.base,b=v.out.full;
  console.log(v.seed,[a.both,b.both],[a.target,b.target],b.peakCore,b.formedRounds,
     b.rounds.map(t=>t.count).join(''),b.changes.length);
});
