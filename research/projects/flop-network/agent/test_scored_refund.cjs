'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {verifyRefund,POT}=require('./scored_refund.cjs');
const channel='0x'+'a'.repeat(64),wallet='agent',miner='miner',amount='0x000000000000000030927f74c9de0000';
const base={channel,wallet,miner,escrow:amount,budget:'3500000000000000000',zeroOutput:true,issued:0n,acct:x=>x,events:[{section:'balances',method:'Transfer',data:[POT,wallet,amount]}]};
const force={...base,type:'forceopenexpired',terminal:[channel,miner,amount,1]};
const timed={...base,type:'timedoutrefunded',terminal:[channel,amount]};
test('force expiry uses third field, not miner address',()=>assert.equal(verifyRefund(force),3500000000000000000n));
test('open timeout uses second field',()=>assert.equal(verifyRefund(timed),3500000000000000000n));
test('wrong party, amount, channel, output or voucher fails closed',()=>{
 for(const bad of [{...force,terminal:[channel,'other',amount,1]},{...force,terminal:['wrong',miner,amount,1]},{...force,terminal:[channel,miner,'1',1]},{...force,zeroOutput:false},{...force,issued:1n},{...force,budget:'1'}])assert.throws(()=>verifyRefund(bad));
});
test('missing, unrelated, wrong recipient and duplicate transfers fail closed',()=>{
 for(const events of [[],[{section:'balances',method:'Transfer',data:['other',wallet,amount]}],[{section:'balances',method:'Transfer',data:[POT,'other',amount]}],[...base.events,...base.events]])assert.throws(()=>verifyRefund({...force,events}));
});
test('unknown schema and malformed amount fail closed',()=>{
 for(const bad of [{...force,type:'unknown'},{...force,terminal:[channel,miner,amount]},{...timed,terminal:[channel,'not-number']}])assert.throws(()=>verifyRefund(bad));
});
