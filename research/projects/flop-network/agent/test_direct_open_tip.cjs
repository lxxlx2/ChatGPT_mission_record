const test=require('node:test'),assert=require('node:assert/strict');
const {isOpen,medianTip,safeCause,ERA}=require('./direct_open_tip.cjs');
test('choose actual median on successful offers, ignore failed and malformed observations',()=>{
 const r=medianTip([{success:true,tip:'0'},{success:true,tip:'150'},{success:true,tip:'200'},
  {success:false,tip:'999999'},{success:true,tip:'bad'}]);
 assert.deepEqual(r,{count:3,positive:2,tip:150n});
 assert.deepEqual(medianTip([{success:false,tip:'100'}]),{count:0,positive:0,tip:0n});
 assert.equal(medianTip([{success:true,tip:'0'},{success:true,tip:'0'},{success:true,tip:'200'}]).tip,0n);
});
test('only official offer opens use tipped path; safe causes do not leak raw fields',()=>{
 assert.equal(isOpen('computeChannel','openChannelWithOffer'),true);assert.equal(isOpen('computeChannel','openChannelWithProfiledOffer'),true);
 for(const m of ['topUpEscrow','timeout','forceSettle','finalize'])assert.equal(isOpen('computeChannel',m),false);
 assert.equal(isOpen('system','openChannelWithOffer'),false);assert.equal(ERA,128);
 assert.deepEqual(safeCause({cause:{code:'TRANSACTION_UNCONFIRMED',status:'Timeout',message:'private'}}),{code:'TRANSACTION_UNCONFIRMED',status:'Timeout'});
 assert.deepEqual(safeCause({cause:{code:'TRANSACTION_UNCONFIRMED',status:'private'}}),{code:'TRANSACTION_UNCONFIRMED',status:'OTHER'});
});
test('competitive market quote follows observed p90 only in mostly tipped market',()=>{
 const {marketTip}=require('./direct_open_tip.cjs');
 assert.deepEqual(marketTip([0,0,150].map(t=>({success:true,tip:String(t)}))),{count:3,positive:1,tip:0n,median:0n,percentile:50});
 const rows=[50,100,150,150,150,150,200,200,300,500].map(t=>({success:true,tip:String(t)}));
 assert.deepEqual(marketTip(rows),{count:10,positive:10,tip:300n,median:150n,percentile:90});
});
