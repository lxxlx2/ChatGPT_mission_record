const test=require('node:test');
const assert=require('node:assert/strict');
const {eligible,retired,addressBytes,signedFields}=require('./nonce_fence.cjs');
const H='0x'+'a'.repeat(64), T='0x'+'b'.repeat(64);
const j={state:'CHANNEL_PREPARED',channel:H,sdk_version:'0.16.0',before_runtime:1014049,
 before_nonce:'7',channel_scan_nonce:'7',before_free_raw:'8000000000000000000',
 before_voucher:'12000000000000000000',before_height:100,phase_at_epoch:1000,
 budget_raw:'1000000000000000000',minimum_remaining_raw:'3750000000000000000',
 fee_check:{code:'FEE_ESTIMATED',runtime:1014049,free_raw:'8000000000000000000',escrow_raw:'1000000000000000000'}};
const o={runtime:1014049,now:4600,height:5000,fee_raw:'1000000000000000',
 old_runtime:1014049,old_nonce:'7',old_free:j.before_free_raw,old_voucher:j.before_voucher,
 old_reserved:'0',final_nonce:'7',best_nonce:'7',pool_nonce:'7',
 final_free:j.before_free_raw,best_free:j.before_free_raw,voucher:j.before_voucher,
 final_reserved:'0',best_reserved:'0',old_absent:true,final_absent:true,best_absent:true,previous_closed:true};
test('explicit fence only for unchanged absent prepared intent',()=>{
 assert.equal(eligible(j,o),true);
 assert.equal(eligible({...j,minimum_remaining_raw:'1050000000000000000'},o),true);
 assert.equal(eligible({...j,minimum_remaining_raw:'549999999999999999'},o),false);
 for(const [k,v] of Object.entries({now:4599,fee_raw:'25000000000000001',pool_nonce:'8',
 old_nonce:'6',old_free:'1',final_free:'1',best_absent:false,previous_closed:false,
 final_reserved:'1',runtime:1014048,voucher:'0'}))assert.equal(eligible(j,{...o,[k]:v}),false,k);
 assert.equal(eligible({...j,nonce_fence:{}},o),false);
 assert.equal(eligible({...j,reported_tx:T},o),false);
});
const fenced={...j,nonce_fence:{tx:T,nonce:'7',height:5000,free_raw:j.before_free_raw}};
const e={tx:T,channel:H,nonce_before:'7',nonce_after:'8',block:5001,runtime:1014049,
 finalized:true,exact_remark:true,success:true,no_compute_events:true,channel_absent:true,
 pool_clear:true,reserved_raw:'0',voucher_raw:j.before_voucher,spent_raw:'0',
 fee_raw:'1000000000000000',free_raw:'7999000000000000000'};
test('retire only exact finalized replacement with zero spend and exact fee',()=>{
 assert.equal(retired(fenced,e),true);
 for(const [k,v] of Object.entries({tx:H,nonce_after:'9',block:5000,success:false,
 no_compute_events:false,channel_absent:false,pool_clear:false,reserved_raw:'1',
 voucher_raw:'0',spent_raw:'1',free_raw:'1',fee_raw:'0'}))assert.equal(retired(fenced,{...e,[k]:v}),false,k);
 assert.equal(retired(j,e),false);
});

const codec=(hex,type='UnknownPortableAlias')=>({toU8a:()=>Buffer.from(hex,'hex'),toRawType:()=>type});
test('complete SCALE address encoding works across codec aliases, not truncated variants',()=>{
 const raw=H.slice(2),multi='00'+raw;
 assert.equal(addressBytes(codec(raw)),raw);
 assert.equal(addressBytes(codec(multi)),multi);
 assert.equal(addressBytes(codec('01')),null);
 const tx={isSigned:true,signer:codec(multi),nonce:{toString:()=> '7'},
 era:{isMortalEra:true,asMortalEra:{period:{toString:()=> '64'}}},
 tip:{toString:()=> '0'},method:{toHex:()=> '0x000100'}};
 assert.equal(signedFields(tx,codec(multi,'Address'),'7','0x000100'),null);
 assert.equal(signedFields(tx,codec(raw),'7','0x000100'),'FENCE_SIGNER_MISMATCH');
 assert.equal(signedFields({...tx,signer:codec('01'+raw)},codec(multi),'7','0x000100'),'FENCE_SIGNER_MISMATCH');
 assert.equal(signedFields({...tx,signer:codec('00'+T.slice(2))},codec(multi),'7','0x000100'),'FENCE_SIGNER_MISMATCH');
});
test('signed fields require exact signer nonce mortal period tip and call',()=>{
 const method='0x000100',id=codec(H.slice(2)),wrong=codec(T.slice(2));
 const tx={isSigned:true,signer:id,nonce:{toString:()=> '7'},
 era:{isMortalEra:true,asMortalEra:{period:{toString:()=> '64'}}},
 tip:{toString:()=> '0'},method:{toHex:()=>method}};
 assert.equal(signedFields(tx,id,'7',method),null);
 assert.equal(signedFields(tx,wrong,'7',method),'FENCE_SIGNER_MISMATCH');
 assert.equal(signedFields(tx,id,'8',method),'FENCE_NONCE_MISMATCH');
 assert.equal(signedFields(tx,id,'7','0x01'),'FENCE_CALL_MISMATCH');
 assert.equal(signedFields({...tx,era:{isMortalEra:false}},id,'7',method),'FENCE_ERA_MISMATCH');
 assert.equal(signedFields({...tx,era:{isMortalEra:true,asMortalEra:{period:{toString:()=> '128'}}}},id,'7',method),'FENCE_ERA_MISMATCH');
 assert.equal(signedFields({...tx,tip:{toString:()=> '1'}},id,'7',method),'FENCE_TIP_MISMATCH');
 assert.equal(signedFields({...tx,isSigned:false},id,'7',method),'FENCE_UNSIGNED');
});

test('one explicitly authorized same-nonce retry requires fresh unchanged evidence',()=>{
 const {retryEligible}=require('./nonce_fence.cjs');
 const old={...fenced,nonce_fence:{...fenced.nonce_fence,head:H,runtime:1014049,era:64,voucher_raw:j.before_voucher}};
 const obs={...o,height:5128,prior_canonical:true,zero_exposure:true,fresh:true};
 assert.equal(retryEligible(old,obs),true);
 for(const [k,v] of Object.entries({height:5127,prior_canonical:false,zero_exposure:false,fresh:false,pool_nonce:'8',final_free:'1'}))
  assert.equal(retryEligible(old,{...obs,[k]:v}),false,k);
 assert.equal(retryEligible({...old,nonce_fence_history:[{...old.nonce_fence,tx:'0x'+'c'.repeat(64)}]},obs),false);
});
test('either preserved same-nonce hash can be the finalized winner',()=>{
 const {retired,candidates}=require('./nonce_fence.cjs');
 const older=fenced.nonce_fence;
 const newer={...older,tx:'0x'+'c'.repeat(64),height:5100};
 const both={...fenced,nonce_fence:newer,nonce_fence_history:[older]};
 assert.equal(candidates(both).length,2);
 assert.equal(retired(both,e),true);
 assert.equal(retired(both,{...e,tx:newer.tx,block:5101}),true);
 assert.equal(retired(both,{...e,tx:newer.tx,block:5100}),false);
 assert.equal(retired({...both,nonce_fence_history:[newer]},e),false);
});

test('maintenance journal save does not restart original session age gate',()=>{
 const {retryEligible}=require('./nonce_fence.cjs');
 const prior={...fenced,phase_at_epoch:4500,nonce_fence:{...fenced.nonce_fence,head:H,runtime:1014049,era:64,voucher_raw:j.before_voucher}};
 const obs={...o,height:5128,prior_canonical:true,zero_exposure:true,fresh:true};
 assert.equal(eligible({...prior,nonce_fence:null},obs),false);
 assert.equal(retryEligible(prior,obs),true);
 assert.equal(retryEligible({...prior,phase_at_epoch:4601},obs),false);
 assert.equal(retryEligible(prior,{...obs,height:5127}),false);
 assert.equal(retryEligible(prior,{...obs,fee_raw:'25000000000000001'}),false);
 assert.equal(retryEligible(prior,{...obs,best_absent:false}),false);
 assert.equal(retryEligible(prior,{...obs,zero_exposure:false}),false);
});
