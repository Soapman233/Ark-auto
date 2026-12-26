import assert from 'node:assert/strict';
export const branches=['pallas','sargon','variety'];
export function validateConfig(c){
  assert.ok(c&&/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}$/.test(c.name)&&typeof c.name==='string'&&
    !/^(con|prn|aux|nul|com[0-9]|lpt[0-9])$/i.test(c.name),'实验名称无效');
  assert.ok(['auto','cuda','cpu'].includes(c.device),'device 仅支持 auto、cuda、cpu');
  assert.equal(typeof c.history,'boolean','history 必须是布尔值');
  const limits={workers:[1,20],services:[1,4],startSeed:[1,2147483647],holdoutStart:[1,2147483647],
    maxSeeds:[2,1000000],minSeeds:[1,1000000],initialSeeds:[1,16384],batchSize:[1,4096],minTrain:[1,16384],
    minValid:[1,100000],replayPerArm:[8,16384],patience:[1,50],holdoutSize:[1,16384],freeGB:[1,2048]};
  for(const [k,[l,h]] of Object.entries(limits))
    assert.ok(Number.isSafeInteger(c[k])&&l<=c[k]&&c[k]<=h,k+' 必须在 '+l+' 到 '+h+' 之间');
  for(const k of Object.keys(c))assert.ok(['name','device','history'].includes(k)||Object.hasOwn(limits,k),'未知字段 '+k);
  assert.ok(c.workers>=c.services,'站位服务数不能超过并行对局数');
  assert.ok(c.initialSeeds<c.maxSeeds&&c.minSeeds<=c.maxSeeds,'检查初始、最低和最大开局数');
  assert.ok(c.minTrain<=c.replayPerArm,'回放容量不足');
  assert.ok(c.startSeed>=300000&&c.holdoutStart>=300000,'请避开历史实验种子区间');
  assert.ok(c.startSeed+c.maxSeeds<=2147483648&&c.holdoutStart+c.holdoutSize<=2147483648,'种子超出范围');
  assert.ok(c.startSeed+c.maxSeeds<=c.holdoutStart||c.holdoutStart+c.holdoutSize<=c.startSeed,'开发集和测试集重叠');
  return c;
}
export function identity(c){
  const {workers,services,freeGB,device,...fixed}=validateConfig(c);
  return {schema:1,...fixed};
}
export function stopReason(c,h,seeds){
  const recent=h.slice(-c.patience);
  if(seeds>=c.minSeeds&&recent.length===c.patience&&recent.every(r=>!r.selected.length)&&
      branches.every(p=>recent.every(r=>r.trained.includes(p))&&
        recent.reduce((s,r)=>s+r.opportunities[p],0)>=c.minValid))return 'stable';
  return seeds>=c.maxSeeds?'budget':null;
}
export function ranges(first,size,chunk=512){
  const blocks=[];
  for(let n=0;n<size;n+=chunk)blocks.push({first:first+n,size:Math.min(chunk,size-n)});
  return blocks;
}