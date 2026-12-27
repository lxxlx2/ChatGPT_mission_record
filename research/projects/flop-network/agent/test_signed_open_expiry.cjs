const test=require('node:test'),assert=require('node:assert/strict');
const {eligible,receipt,reason}=require('./signed_open_expiry.cjs');
const {collect}=require('./wallet_inventory.cjs');
const h=n=>'0x'+n.repeat(64);
const m={tx:h('1'),nonce:'93',tip_raw:'150',era_birth:1000,era_period:128,era_death:1128,anchor_hash:h('2'),call_hash:h('3')};
const j={state:'CHANNEL_PREPARED',before_runtime:1014058,sdk_version:'0.18.0',open_method:'openChannelWithProfiledOffer',fee_check:{code:'FEE_ESTIMATED',open_tip_raw:'150'},
 channel_scan_scope:'WALLET_RESERVATIONS',channel_scan_nonce:'93',before_nonce:'93',before_free_raw:'1000',before_voucher:'41',before_height:999,
 channel:h('a'),wallet:'test',genesis:h('b'),opening_signed:m,previous_channels:[h('e')]};
const e={ok:true,state:'SIGNED_MORTAL_DIRECT_OPEN_RECONCILED',reason,runtime:1014058,wallet:j.wallet,genesis:j.genesis,channel:j.channel,
 tx:m.tx,call_hash:m.call_hash,anchor_hash:m.anchor_hash,era_birth:1000,era_death:1128,height:1129,finalized_hash:h('4'),
 nonce:'93',best_nonce:'93',pool_nonce:'93',anchor_nonce:'93',free_raw:'1000',best_free_raw:'1000',anchor_free_raw:'1000',voucher_raw:'41',
 reserved_raw:'0',spent_raw:'0',channel_absent:true,tombstone_absent:true,zero_exposure:true,fresh:true};
test('exact signed mortal opening expires independently of signed offer, no fee or point fabricated',()=>{
 assert.equal(eligible(j),true);assert.equal(receipt(j,e),true);
 assert.deepEqual(collect([{...j,state:'PRECHECK_FAILED',reason,reconciliation:e}],j.wallet,j.genesis,{spec:1014058,height:1129}),{ids:[h('e'),h('a')],absent:[h('a')],proved:[]});
});
test('do not retire until exact signed era expired and finalized absence is proven',()=>{
 for(const patch of [{height:1128},{tx:h('9')},{pool_nonce:'94'},{best_free_raw:'999'},{tombstone_absent:false},{fresh:false},{era_death:1127},{voucher_raw:'42'}])
  assert.equal(receipt(j,{...e,...patch}),false);
 for(const patch of [{opening_signed:{...m,era_period:64}},{reported_tx:h('8')},{long_session:{prepared:true}},{fee_check:{code:'FEE_ESTIMATED',open_tip_raw:'149'}}])assert.equal(eligible({...j,...patch}),false);
});

test('exact tipped native zero-turn expiry uses same independently verified absence proof',()=>{
 const n={...j,long_workload:true,long_open_tx:m.tx,long_session:{prepared:true,broadcast:true,turns:0,output_tokens:'0',aggregate_gn:'0'}};
 assert.equal(eligible(n),true);assert.equal(receipt(n,e),true);
 assert.deepEqual(collect([{...n,state:'PRECHECK_FAILED',reason,reconciliation:e}],j.wallet,j.genesis,{spec:1014058,height:1129}),{ids:[h('e'),h('a')],absent:[h('a')],proved:[]});
 assert.equal(eligible({...n,long_open_tx:h('9')}),false);
 assert.equal(eligible({...n,long_session:{...n.long_session,turns:1}}),false);
 assert.equal(eligible({...n,verified_output_hash:h('1')}),false);
});
