'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const {retrySafe}=require('./refund_retry.cjs');
const cid='0x'+'1'.repeat(64),tx='0x'+'2'.repeat(64),tx2='0x'+'3'.repeat(64);
const j={channel:cid,tx,nonce:'97',state:'SUBMISSION_UNKNOWN',height:1000,era:128};
const p={history:[j,{...j,tx:tx2,height:1400,era:512,era_death:1912}],cid,height:3000,nonce:'97',pending:[]};
test('all expired and same nonce',()=>assert.equal(retrySafe(p),true));
test('pending, nonce change, live era or invalid history block',()=>{for(const q of [{...p,pending:[tx2]},{...p,nonce:'98'},{...p,height:1950},{...p,history:[j,{...j,tx}]},{...p,history:[{...j,era:0}]},{...p,history:[]}])assert.equal(retrySafe(q),false)});
