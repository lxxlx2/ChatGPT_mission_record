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
 for(const v of [{nonce_fence:{}},{sdk_error_code:'SDK_OR_RPC_ERROR'},{reported_tx:hash('7')}])
  assert.equal(eligible({...j,...v}),false);
});
