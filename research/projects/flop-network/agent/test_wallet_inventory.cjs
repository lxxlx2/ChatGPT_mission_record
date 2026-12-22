const test=require('node:test');
const assert=require('node:assert/strict');
const {zeroExposure,collect,checkKnown}=require('./wallet_inventory.cjs');
const H='0x'+'a'.repeat(64),C='0x'+'b'.repeat(64),D='0x'+'c'.repeat(64);
const o={spec:1014049,liveSpec:1014049,nonce:'26',bestNonce:'26',poolNonce:'26',reserved:'0',bestReserved:'0',finalCount:'0',bestCount:'0'};
test('wallet exposure requires matching finalized best pool and zero counters',()=>{
 assert.equal(zeroExposure(o),true);
 for(const [k,v] of Object.entries({spec:1014047,liveSpec:1014050,bestNonce:'27',poolNonce:'27',reserved:'1',bestReserved:'1',finalCount:'1',bestCount:'1'}))assert.equal(zeroExposure({...o,[k]:v}),false,k);
 assert.equal(zeroExposure({...o,finalCount:undefined}),false);
});
const j={wallet:'w',genesis:H,state:'VOUCHER_VERIFIED',channel:C,previous_channels:[D]};
test('known wallet channels must be closed; unknown or foreign intent cannot pass',()=>{
 const inv=collect([j],'w',H);
 assert.deepEqual(inv,{ids:[D,C],absent:[]});
 const observed=[D,C].map(id=>({id,exists:true,owned:true,closed:true}));
 assert.equal(checkKnown(inv,observed).length,2);
 for(const k of ['exists','owned','closed'])assert.equal(checkKnown(inv,[{...observed[0],[k]:false},observed[1]]),null);
 assert.equal(checkKnown(inv,[observed[0]]),null);
 assert.equal(collect([{...j,state:'CHANNEL_PREPARED'}],'w',H),null);
 assert.equal(collect([{...j,wallet:'other'}],'w',H),null);
 assert.equal(collect([{...j,state:'PRECHECK_FAILED'}],'w',H),null);
});
test('verified retired intent is absent not a fake closed channel',()=>{
 const t='0x'+'d'.repeat(64);
 const row={...j,channel:H,state:'PRECHECK_FAILED',reason:'PREPARED_NONCE_RETIRED_NO_OPEN',
 before_nonce:'25',before_voucher:'9',before_free_raw:'100',
 nonce_fence:{tx:t,nonce:'25',height:1,free_raw:'100'},
 reconciliation:{state:'PREPARED_NONCE_RETIRED',channel:H,tx:t,nonce_before:'25',nonce_after:'26',
 block:2,runtime:1014049,finalized:true,exact_remark:true,success:true,no_compute_events:true,channel_absent:true,
 pool_clear:true,reserved_raw:'0',voucher_raw:'9',spent_raw:'0',fee_raw:'2',free_raw:'98'}};
 const inv=collect([j,row],'w',H);
 assert.deepEqual(inv.absent,[H]);
 const obs=[D,C].map(id=>({id,exists:true,owned:true,closed:true})).concat({id:H,exists:false});
 assert.equal(checkKnown(inv,obs).length,2);
 assert.equal(checkKnown(inv,[...obs.slice(0,2),{id:H,exists:true,owned:true,closed:true}]),null);
 assert.equal(collect([j,{...row,reconciliation:{...row.reconciliation,finalized:false}}],'w',H),null);
});

test('reviewed runtime reuses exact terminal receipts but still checks unresolved historical IDs',()=>{
 const {terminalProof}=require('./wallet_inventory.cjs');
 const e={ok:true,state:'VOUCHER_VERIFIED',channel:C,tx:H,block:10,terminal_event:'Settled',
          issued_raw:'1',spent_raw:'5',miner_paid_raw:'4'};
 const row={...j,budget_raw:'5',evidence:e};
 assert.equal(terminalProof(row,10),true);
 assert.equal(terminalProof(row,9),false);
 assert.equal(terminalProof({...row,evidence:{...e,tx:'bad'}},10),false);
 const inv=collect([row],'w',H,{spec:1014058,height:20});
 assert.deepEqual(inv.proved,[C]);
 assert.equal(checkKnown(inv,[{id:C,priorTerminal:true},{id:D,exists:true,owned:true,closed:true}]).length,2);
 assert.equal(checkKnown(inv,[{id:C,priorTerminal:true},{id:D,priorTerminal:true}]),null);
 assert.equal(collect([row],'w',H,{spec:1014057,height:20}).proved,undefined);
});
test('reviewed wallet scoped path does not stop at arbitrary 1000 historical IDs',()=>{
 const ids=Array.from({length:1001},(_,i)=>'0x'+i.toString(16).padStart(64,'0'));
 const row={...j,previous_channels:ids};
 assert.equal(collect([row],'w',H),null);
 assert.equal(collect([row],'w',H,{spec:1014058,height:20}).ids.length,1002);
});
