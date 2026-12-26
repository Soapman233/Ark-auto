import {randomUUID} from 'node:crypto';
import {lstatSync,realpathSync,renameSync,unlinkSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {records,verifyFrame,verifyFrameFields,verifyLabel} from '../tools/field-report.mjs';

function checkId(id) {
  if (typeof id!=='string' || !/^[0-9a-f]{32}$/.test(id)) throw Error('截图编号无效');
}

// Only the capture process adds frames. This store updates human labels separately.
export function createFieldStore(root) {
  const dir=join(realpathSync(root),'field');
  const labelsPath=join(dir,'labels.jsonl');
  const info=file=>lstatSync(file,{throwIfNoEntry:false});

  function load() {
    const frames=new Map(), labels=new Map();
    const folder=info(dir);
    if (!folder) return {frames,labels};
    if (!folder.isDirectory() || folder.isSymbolicLink()) throw Error('实机采集目录无效');
    if (info(join(dir,'frames.jsonl'))) records(dir,'frames.jsonl',frame=>{
      checkId(frame.id);
      if (frame.file!==frame.id+'.png') throw Error('截图文件名与编号不符');
      verifyFrameFields(frame);
      const data=frame.observation;
      if (data!==undefined && (!data || typeof data!=='object' || Array.isArray(data))) throw Error('识别记录无效');
      frames.set(frame.id,frame);
    });
    if (info(labelsPath)) records(dir,'labels.jsonl',label=>{
      verifyLabel(label);
      if (!frames.has(label.id)) throw Error('标注没有对应截图');
      labels.set(label.id,label);
    });
    return {frames,labels};
  }

  function list() {
    const {frames,labels}=load();
    let agreed=0;
    const rows=Array.from(frames.values(),({id,scene,width,height,capturedAt,observation})=>{
      const row={id,scene,width,height,capturedAt};
      if (observation!==undefined) row.observation=observation;
      if (labels.has(id)) {
        row.label=labels.get(id);
        if (row.label.scene===scene) agreed++;
      }
      return row;
    });
    rows.reverse().sort((a,b)=>Date.parse(b.capturedAt)-Date.parse(a.capturedAt));
    return {frames:rows,labeled:labels.size,agreed};
  }

  function image(frames,id) {
    const frame=frames.get(id);
    if (!frame) throw Error('找不到对应截图');
    return verifyFrame(dir,frame);
  }
  function png(id) {
    checkId(id);
    return image(load().frames,id);
  }

  function label(input) {
    verifyLabel(input);
    checkId(input.id);
    const {frames,labels}=load();
    image(frames,input.id);
    labels.set(input.id,input);
    const lines=Array.from(labels.values(),row=>JSON.stringify(row)).join('\n')+'\n';
    const temp=join(dir,'.labels-'+randomUUID()+'.tmp');
    writeFileSync(temp,lines,{flag:'wx',mode:0o600});
    try {
      renameSync(temp,labelsPath);
    } catch(e) {
      unlinkSync(temp);
      throw e;
    }
    return list();
  }

  return {list,label,png};
}
