const test=require('node:test'),assert=require('node:assert/strict');
const {eligible,receipt,period,reason}=require('./expired_open.cjs');
const {collect}=require('./wallet_inventory.cjs');
const h=n=>'0x'+n.repeat(64);
const j={state:'CHANNEL_PREPARED',sdk_error_phase:'CHANNEL_PREPARED',sdk_error_code:'SDK_OR_RPC_ERROR',
 before_runtime:1014058,sdk_version:'0.18.0',open_method:'openChannelWithProfiledOffer',fee_check:{code:'FEE_ESTIMATED'},
 channel_scan_scope:'WALLET_RESERVATIONS',channel_scan_nonce:'93',before_nonce:'93',before_free_raw:'1000',
 before_voucher:'41',budget_raw:'80',channel:h('a'),before_height:900,wallet:'test-wallet',genesis:h('b'),
 signed_offer:{nonce:'17',expiry:'1400',model_hash:h('c'),signature:'0x'+'d'.repeat(128)},
 phase_at_epoch:1000,sdk_transport_trace:[],long_session:{prepared:false,broadcast:false},previous_channels:[h('e')]};
const e={ok:true,state:'EXPIRED_DIRECT_OPEN_RECONCILED',reason,runtime:1014058,wallet:j.wallet,genesis:j.genesis,channel:j.channel,
 sdk_error_at_epoch:1000,expiry:1400,era_period:512,block_ms:1000,block_hash_count:4096,height:3000,
 anchor_height:2488,anchor_time_ms:1400000,anchor_hash:h('1'),finalized_hash:h('2'),
 nonce:'93',best_nonce:'93',pool_nonce:'93',old_nonce:'93',anchor_nonce:'93',free_raw:'1000',best_free_raw:'1000',
 old_free_raw:'1000',anchor_free_raw:'1000',voucher_raw:'41',reserved_raw:'0',spent_raw:'0',
 channel_absent:true,tombstone_absent:true,zero_exposure:true,fresh:true};
test('expired SDK 0.18 direct opening is reconciled without fee, nonce fence or voucher',()=>{
 assert.equal(period(1000,4096),512); assert.equal(eligible(j),true); assert.equal(receipt(j,e),true);
 assert.equal(receipt(j,{...e,anchor_height:1300,height:1812}),true);
 const retired={...j,state:'PRECHECK_FAILED',reason,reconciliation:e,phase_at_epoch:1500,sdk_error_at_epoch:1000};
 assert.deepEqual(collect([retired],j.wallet,j.genesis,{spec:1014058,height:3000}),{ids:[h('e'),h('a')],absent:[h('a')],proved:[]});
});
test('never clear before expiry+era, with pending nonce, changed account or pruned channel',()=>{
 for(const patch of [{height:2999},{anchor_height:900},{height:1400},{anchor_time_ms:1300000},{pool_nonce:'94'},
  {best_free_raw:'999'},{old_nonce:'92'},{voucher_raw:'42'},{tombstone_absent:false},{zero_exposure:false},
  {fresh:false},{era_period:128},{spent_raw:'1'}])assert.equal(receipt(j,{...e,...patch}),false);
 for(const patch of [{long_session:{prepared:true}},{long_session:{broadcast:true}},{reported_tx:h('9')},
  {sdk_transport_trace:[{method:'OPEN',outcome:'STARTED'}]},{sdk_version:'0.17.2'}])assert.equal(eligible({...j,...patch}),false);
});
