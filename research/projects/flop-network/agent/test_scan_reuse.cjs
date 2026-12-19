const test=require('node:test');
const assert=require('node:assert/strict');
const {bridge}=require('./scan_reuse.cjs');
const H='0x'+'a'.repeat(64),T='0x'+'b'.repeat(64),C='0x'+'c'.repeat(64);
const old={genesis:H,wallet:'wallet',spec:1014049,nonce:'7',height:100,own:[{channel_id:C}]};
const s={spec:1014049,nonce:'8',height:5002,free:'7999000000000000000',voucher:'9',reserved:'0'};
const j={genesis:H,wallet:'wallet',state:'PRECHECK_FAILED',reason:'PREPARED_NONCE_RETIRED_NO_OPEN',channel:H,
 before_nonce:'7',before_height:101,before_voucher:'9',before_free_raw:'8000000000000000000',previous_channels:[C],
 nonce_fence:{tx:T,nonce:'7',height:5000,free_raw:'8000000000000000000'},
 reconciliation:{state:'PREPARED_NONCE_RETIRED',genesis:H,wallet:'wallet',tx:T,channel:H,nonce_before:'7',nonce_after:'8',
 block:5001,runtime:1014049,finalized:true,exact_remark:true,success:true,no_compute_events:true,channel_absent:true,pool_clear:true,
 reserved_raw:'0',voucher_raw:'9',spent_raw:'0',fee_raw:'1000000000000000',free_raw:s.free}};
test('only exact finalized fee-only nonce transition can reuse snapshot',()=>{
 assert.equal(bridge(old,j,s,H,'wallet'),true);
 for(const [k,v] of Object.entries({nonce:'9',free:'1',voucher:'0',reserved:'1',spec:1014050,height:5000}))
  assert.equal(bridge(old,j,{...s,[k]:v},H,'wallet'),false,k);
 assert.equal(bridge({...old,own:[]},j,s,H,'wallet'),false);
 assert.equal(bridge(old,{...j,previous_channels:[T]},s,H,'wallet'),false);
 assert.equal(bridge(old,{...j,reconciliation:{...j.reconciliation,success:false}},s,H,'wallet'),false);
});
