// Assess one correction on a fresh cohort after the original test.
import assert from 'node:assert/strict';
import {get,freeze} from '../lib/nine-archive.mjs';
import {eligibleOpenings,restrictedOpenings} from '../lib/silver-openings.mjs';

const previous=get('policy');
assert.equal(get('summary').all.base.games,288);
const policy={open:{allowed:[],threshold:0,rule:null},mid:{...previous.policy.mid,rule:'ready'}};
freeze('confirm/policy',{...previous,policy,format:'silver-nine-confirm-v1'});
const consecutive=Array.from({length:128},(_,i)=>98101+i);
const eligible=await eligibleOpenings(99101,48);
const {noCore,doubleDraw}=await restrictedOpenings(101101,40);
const restricted=[...noCore,...doubleDraw];
assert.equal(new Set([...consecutive,...eligible,...restricted]).size,256);
freeze('confirm/groups',{consecutive,eligible,restricted,noCore,doubleDraw});
console.log('confirm',consecutive.at(-1),eligible.at(-1),noCore.at(-1),doubleDraw.at(-1));