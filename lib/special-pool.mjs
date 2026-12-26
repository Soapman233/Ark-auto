import assert from 'node:assert/strict';

// These are overlapping scenarios, not estimates of the prevalence of a
// lineup. Use separate seed windows for each arm and for random validation.
const tests={
  court:eligible=>eligible,
  pallas:({unavailable,pool})=>!unavailable.includes('助力')&&
    pool.has('帕拉斯')&&pool.has('迷迭香'),
  sargon:({unavailable,pool})=>unavailable.includes('莱塔尼亚')&&
    !unavailable.includes('萨尔贡')&&['鸿雪','佩佩','异客'].every(n=>pool.has(n)),
  // A drawn add-on (精准) can still activate through a surviving core.
  // Distinguish this from an unavailable core when selecting a pivot.
  variety:({unavailable,bans})=>unavailable.includes('莱塔尼亚')&&bans.includes('精准'),
};

export async function cohort(first,count,arm,{check,focused=false}={}){
  const span=100000;
  assert.ok(Number.isSafeInteger(first)&&first>0&&first+span-1<=2147483647,'专项种子范围无效');
  assert.ok(Number.isSafeInteger(count)&&count>=0&&count<=span,'专项开局数量无效');
  assert.ok(arm==='random'||Object.hasOwn(tests,arm),'未知专项');
  check?.();
  if(!count||arm==='random')return Array.from({length:count},(_,i)=>first+i);
  const {scanner}=await import('./silver-openings.mjs');
  const scan=await scanner(),seeds=[];
  for(let i=0;i<span&&seeds.length<count;i++){
    if(i%8===0)check?.();
    const seed=first+i;
    // The lightweight path for the court only needs the four operator names.
    const info=arm==='court'?scan(seed):scan(seed,true,true);
    if(focused&&arm==='pallas'&&(!info.bans.includes('莱塔尼亚')||info.bans.includes('助力')))continue;
    if(focused&&arm==='sargon'&&(!info.bans.includes('精准')||info.bans.includes('聚合')))continue;
    const match=tests[arm](info);
    if(match)seeds.push(seed);
  }
  assert.equal(seeds.length,count,'专项公开卡池样本不足 '+arm);
  return seeds;
}
