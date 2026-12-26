import {readFileSync,mkdirSync,writeFileSync,existsSync} from 'node:fs';
import {pool} from '../lib/squad-pool.mjs';
const styles=JSON.parse(readFileSync('client/data/styles.json','utf8')).filter(s=>['court','leithanien'].includes(s.id));
const dir='runs/desktop-lab/scout-onnx/';
mkdirSync(dir,{recursive:true});
const start=performance.now(),jobs=[];
for(let i=0;i<Number(process.argv[2]??12);i++)for(const [j,style] of styles.entries()){
  const key=style.id+'-'+i;
  if(!existsSync(dir+key+'.json'))jobs.push({style,key,first:1990000000+j*500000+i*250,phase:'scout',variants:['base']});
}
await pool(jobs,{},v=>{
  console.log(v.key,v.out.base.both,v.out.base.target,v.stats,Math.round(performance.now()-start));
  writeFileSync(dir+v.key+'.json',JSON.stringify(v));
});
