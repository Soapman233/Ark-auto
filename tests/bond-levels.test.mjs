import {test} from 'node:test';
import assert from 'node:assert/strict';
import {stackGoal,stackLevel,stackProfile,stackComparison} from '../web/bond-levels.js';

test('single-bond thresholds include 200 and 500 in the middle band',()=>{
  assert.deepEqual(stackGoal,{cap:999,highAbove:500,lowBelow:200});
  assert.deepEqual([0,199,200,500,501,998,999].map(n=>stackLevel('奥术',n)),
    ['low','low','mid','mid','high','high','capped']);
  assert.deepEqual(stackProfile({奥术:0,精准:199,灵巧:200,远见:500,聚合:501,迅捷:998,炎:999}),
    {peak:999,high:3,capped:1,mid:2,low:2});
});

test('only recorded, stackable bonds count, including an active zero',()=>{
  const empty={peak:0,high:0,capped:0,mid:0,low:0};
  assert.deepEqual(stackProfile({}),empty);
  assert.deepEqual(stackProfile({调和:0,协防干员:0,独行:999,绝技:500}),empty);
  assert.deepEqual(stackProfile({maniShip:0,emptyShip:0,soloShip:0,suntShip:0,精准:0}),{...empty,low:1});
  assert.deepEqual(stackProfile({精准:null,灵巧:-1,远见:1000,奥术:NaN,迅捷:'999'}),empty);
});

function game(bonds,overrides={}){
  return {phase:'fit',win:true,rounds:[{bonds:{炎:999}},{before:{bonds:{精准:999}},bonds}],
    total:Object.values(bonds).reduce((a,b)=>a+b,0),...overrides};
}

test('a win is grouped once by its highest final bond and the total stays separate',()=>{
  const rows=[game({炎:999,精准:999}),game({炎:501,精准:600}),game({精准:500,迅捷:500,远见:500}),
    game({奥术:0}),game({绝技:0}),game({炎:999,精准:999,远见:999},{win:false}),
    game({炎:999,精准:999,远见:999},{phase:'test'})];
  assert.deepEqual(stackComparison(rows),{peak:999,high:2,capped:1,mid:1,low:1,total:1998});
  assert.deepEqual(stackComparison([rows[2]]),{peak:500,high:0,capped:0,mid:1,low:0,total:1500});
  assert.deepEqual(stackComparison(rows.slice(-2)),{peak:null,high:0,capped:0,mid:0,low:0,total:null});
});
