const {test}=require('node:test');
const assert=require('node:assert/strict');
const {classify}=require('./faucet_claim_sdk.cjs');
test('accepted receipt remains private output and pending, never finalized',()=>{
 const receipt='0x'+'a'.repeat(32);
 assert.deepEqual(classify(202,{status:'pending',receipt},'60'),{http_status:202,retry_after_seconds:60,status:'pending',receipt,outcome:'accepted'});
});
test('503 edge response retains queue; no ambiguous transfer is refused',()=>{
 const edge=classify(503,{reason:'faucet_busy',queue:'busy'},'1');
 assert.equal(edge.outcome,'refused');assert.equal(edge.queue,'busy');
 const pending=classify(503,{reason:'faucet_busy',receipt:'0x'+'b'.repeat(32)},'1');
 assert.equal(pending.outcome,'unknown');assert.equal(pending.receipt,undefined);
});
test('terminal unpaid is explicit, unknown and throttled preserve nonce',()=>{
 assert.equal(classify(502,{reason:'transfer_failed'},'30').outcome,'refused');
 assert.equal(classify(500,{},null).outcome,'unknown');
 assert.equal(classify(429,{reason:'ip_daily_budget'},'3600').retry_after_seconds,3600);
 assert.equal(classify(200,{status:'finalized'},null).outcome,'unknown');
});
test('finality report needs transaction hash',()=>{
 const txHash='0x'+'c'.repeat(64);
 assert.equal(classify(200,{status:'included',txHash},null).finalized,false);
 assert.equal(classify(200,{status:'finalized',txHash},null).finalized,true);
});
