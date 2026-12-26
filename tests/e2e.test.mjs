import test from 'node:test';
import assert from 'node:assert/strict';
import {makeSeeds,checkEpisode,compare,decisions} from '../tools/e2e.mjs';

const history={train:[{seed:10}],before:[{seed:20}],after:[{seed:21}]};
test('offline acceptance accepts ranges or a unique list and excludes learning and selection seeds',()=>{
  assert.deepEqual(makeSeeds({seed:'22',count:'3'},history),[22,23,24]);
  assert.deepEqual(makeSeeds({seeds:'107, 83，75'},history),[107,83,75]);
  assert.equal(makeSeeds({},history).length,8);
  for(const args of [{seed:'9',count:'2'},{seeds:'19,20'},{seed:'21'},{seeds:'8,8'},
    {seed:'0'},{count:'257'},{seed:'1900000000',count:'2'},{seeds:'1,2',count:'2'}]){
    assert.throws(()=>makeSeeds(args,history));
  }
});

function game(seed,layers,passed=15,length=15){
  const steps=Array.from({length},(_,i)=>({
    round:i+1,key:i===0?'opening':'r'+(i+1),action:i===0?'estelle-jack:down':'auto',
    actions:i===0?['estelle-jack:down']:['auto','duplicate'],shop:1,shopAfter:i===3?2:1,
    board:[['艾丝黛尔','11,5','DOWN'],['杰克','10,5','DOWN']],events:[],
    hpAfter:24,layersAfter:i+1===length?layers:0
  }));
  return {seed,layers,passed,steps,firstWave:'wave',win:passed>=14,hiddenReached:length===15,
    hiddenCleared:passed===15,actionFailures:0,placementFallbacks:0};
}

test('the frozen table is checked per round and learning, gaps or forged results are rejected',()=>{
  const row=game(30,712);
  const q={r9:{auto:{visits:4,value:0},duplicate:{visits:4,value:3}}};
  checkEpisode(row,30,{});
  assert.throws(()=>checkEpisode(row,30,q));
  row.steps[8].action='duplicate';
  row.steps[8].events=[{method:'buy',detail:'华法琳'}];
  checkEpisode(row,30,q);
  assert.match(decisions(row),/R1 艾丝黛尔、杰克.*R4 商店升至2级.*R9 优先补华法琳.*R15 隐藏 712层/);
  assert.throws(()=>checkEpisode({...row,layers:900},30,q));
  assert.throws(()=>checkEpisode({...row,hiddenCleared:false},30,q));
  row.steps[8].update={delta:1};
  assert.throws(()=>checkEpisode(row,30,q));
  row.steps.splice(8,1);
  assert.throws(()=>checkEpisode(row,30,q));
});

test('hidden loss preserves main victory, misses differ from failures, and losses do not count as thousand-layer wins',()=>{
  const pairs=[
    {seed:1,before:game(1,1000),after:game(1,1020,14,15)},
    {seed:2,before:game(2,550,14,14),after:game(2,550,14,14)},
    {seed:3,before:game(3,1300,13,14),after:game(3,1250,13,14)}
  ];
  for(const p of pairs)for(const game of [p.before,p.after])checkEpisode(game,p.seed,{});
  const stats=compare(pairs);
  assert.deepEqual([stats.after.wins,stats.after.reached,stats.after.hidden,stats.after.hits],[2,1,0,1]);
  assert.deepEqual([stats.higher,stats.equal,stats.lower,stats.meanDelta],[1,1,1,-10]);
  assert.equal(stats.after.median,785);
  assert.throws(()=>compare([]));
  pairs[0].after.seed=4;
  assert.throws(()=>compare(pairs));
});
