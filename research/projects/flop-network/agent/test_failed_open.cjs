const assert=require('node:assert/strict');
const test=require('node:test');
const {eligible,receipt,reason}=require('./failed_open.cjs');
const {collect}=require('./wallet_inventory.cjs');
const hash=n=>'0x'+n.repeat(64);
const j={state:'CHANNEL_PREPARED',sdk_error_phase:'CHANNEL_PREPARED',sdk_error_code:'SDK_CAPACITY_REJECTED',
 before_runtime:1014057,sdk_version:'0.17.2',open_method:'openChannelWithProfiledOffer',fee_check:{code:'FEE_ESTIMATED'},
 channel_scan_scope:'WALLET_RESERVATIONS',channel_scan_nonce:'64',before_nonce:'64',before_free_raw:'1000',
 before_voucher:'41',budget_raw:'80',channel:hash('a'),before_height:900,wallet:'test-wallet',genesis:hash('b'),
 signed_offer:{nonce:'17',model_hash:hash('c'),signature:'0x'+'d'.repeat(128)},previous_channels:[hash('e')]};
const e={ok:true,state:'PAID_OPEN_REJECTED',reason,error:'MinerCapacityFullyReserved',runtime:1014057,
 wallet:j.wallet,genesis:j.genesis,channel:j.channel,nonce_before:'64',nonce_after:'65',tx:hash('1'),block_hash:hash('2'),
 block:912,height:1025,block_time_ms:12345,voucher_raw:'41',reserved_raw:'0',fee_raw:'7',free_raw:'993'};
test('paid opening failure marks an absent channel, not a refund or closed channel',()=>{
 assert.equal(eligible(j),true);assert.equal(receipt(j,e),true);
 assert.deepEqual(collect([{...j,state:'PRECHECK_FAILED',reason,reconciliation:e}],j.wallet,j.genesis),
  {ids:[hash('e'),hash('a')],absent:[hash('a')]});
});
test('isolates the exact nonce, finalized fee and absent voucher transfer',()=>{
 for(const v of [{fee_raw:'8'},{nonce_after:'66'},{reserved_raw:'1'},{voucher_raw:'42'},
   {height:911},{channel:hash('6')},{error:'Unknown'}])assert.equal(receipt(j,{...e,...v}),false);
 for(const v of [{nonce_fence:{}},{sdk_error_code:'SDK_RETURNED'},{reported_tx:hash('7')}])
  assert.equal(eligible({...j,...v}),false);
});

test('opaque post-prepare SDK error can be reconciled only by the exact failed chain receipt',()=>{
 const opaque={...j,sdk_error_code:'SDK_OR_RPC_ERROR'};
 assert.equal(eligible(opaque),true);
 assert.equal(receipt(opaque,e),true);
 assert.equal(receipt(opaque,{...e,error:'Unknown'}),false);
 assert.equal(receipt(opaque,{...e,fee_raw:'0'}),false);
 assert.equal(eligible({...opaque,sdk_error_phase:'PRECOMMITTED'}),false);
});

test('OfferNonceUsed is exact paid rejection, never a refund; mismatched reason fails',()=>{
 const n={...j,before_runtime:1014058,sdk_version:'0.18.0',sdk_error_code:'SDK_OR_RPC_ERROR'};
 const r={...e,runtime:1014058,reason:'SIGNED_OPEN_OFFER_NONCE_USED_FINALIZED',error:'OfferNonceUsed'};
 assert.equal(receipt(n,r),true);assert.equal(receipt(n,{...r,reason}),false);
 assert.deepEqual(collect([{...n,state:'PRECHECK_FAILED',reason:r.reason,reconciliation:r}],n.wallet,n.genesis),{ids:[hash('e'),hash('a')],absent:[hash('a')]});
});

test('delayed inclusion beyond 128 blocks is accepted only with exact finalized nonce and fee',()=>{
 const r={...e,block:1150,height:2000};
 assert.equal(receipt(j,r),true);
 for(const bad of [{height:1149},{nonce_after:'66'},{fee_raw:'8'},{block:900}])
  assert.equal(receipt(j,{...r,...bad}),false);
});

test('OfferExpired with exact signed hash and finalized block after signed expiry is a paid rejection',()=>{
 const n={...j,before_runtime:1014058,sdk_version:'0.18.0',sdk_error_code:'SDK_OR_RPC_ERROR',signed_offer:{...j.signed_offer,expiry:'911'},opening_signed:{tx:e.tx}};
 const r={...e,runtime:1014058,reason:'SIGNED_OPEN_OFFER_EXPIRED_FINALIZED',error:'OfferExpired'};
 assert.equal(receipt(n,r),true);
 assert.equal(receipt(n,{...r,block:911}),false);
 assert.equal(receipt(n,{...r,tx:hash('9')}),false);
 assert.deepEqual(collect([{...n,state:'PRECHECK_FAILED',reason:r.reason,reconciliation:r}],n.wallet,n.genesis),{ids:[hash('e'),hash('a')],absent:[hash('a')]});
});
