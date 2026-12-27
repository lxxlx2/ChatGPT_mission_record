const test=require('node:test'),assert=require('node:assert/strict');
const {attribute}=require('./opening_fee.cjs');
const channel='0x'+'a'.repeat(64),hash='0x'+'b'.repeat(64);
const j={channel,wallet:'agent',before_nonce:'42'};
const x={signed:true,section:'computeChannel',method:'forceOpen',signer:'agent',nonce:'42',hash};
const ev=[{index:0,section:'computeChannel',method:'ForceOpenRequested',data:[channel]},
{index:0,section:'transactionPayment',method:'TransactionFeePaid',data:['agent','400','0']},
{index:0,section:'system',method:'ExtrinsicSuccess',data:[]}];
const acct=x=>x;
test('opening fee requires exact successful channel call, signer, nonce and payer',()=>{
 assert.deepEqual(attribute(ev,[x],j,acct),{opening_tx:hash,opening_fee_raw:'400',opening_tip_raw:'0'});
 assert.equal(attribute(ev,[{...x,nonce:'43'}],j,acct),null);
 assert.equal(attribute(ev,[{...x,method:'forceAck'}],j,acct),null);
 assert.equal(attribute(ev,[{...x,signer:'miner'}],j,acct),null);
 assert.equal(attribute(ev.map(e=>e.method==='TransactionFeePaid'?{...e,index:1}:e),[x],j,acct),null);
 assert.equal(attribute(ev.map(e=>e.method==='TransactionFeePaid'?{...e,data:['miner','400','0']}:e),[x],j,acct),null);
 assert.equal(attribute([...ev,ev[1]],[x],j,acct),null);
 assert.equal(attribute(ev.slice(0,2),[x],j,acct),null);
});

test('signed opening audit requires recorded exact offer call and its ChannelOpened event',()=>{
 const offer={...j,open_method:'openChannelWithProfiledOffer'};
 const offerEvents=ev.map(e=>e.method==='ForceOpenRequested'?{...e,method:'ChannelOpened'}:e);
 assert.equal(attribute(offerEvents,[x],offer,acct),null);
 assert.equal(attribute(ev,[{...x,method:offer.open_method}],offer,acct),null);
 assert.equal(attribute(offerEvents,[{...x,method:offer.open_method}],offer,acct).opening_fee_raw,'400');
});

test('adaptive reserve covers exactly one quoted opening and recovery, legacy unchanged',()=>{
 const {requiredReserve}=require('./opening_fee.cjs');
 const opening=1370000000000000000n,recovery=1390000000000000000n;
 assert.equal(requiredReserve(opening,recovery,true),opening+recovery);
 assert.equal(requiredReserve(opening,recovery,false),2n*(opening+recovery));
 assert.throws(()=>requiredReserve(0n,recovery,true));
 assert.throws(()=>requiredReserve(opening,0n,true));
 assert.equal(requiredReserve(1n,1n,true),50000000000000000n);
});
