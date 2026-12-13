const test=require('node:test'),assert=require('node:assert/strict');
const {assess}=require('./rpc_freshness.cjs');
test('freshness checks same connection lag age and minimum observed height',()=>{
 const o={height:1000,best:1004,stamp:100000,now:110000,syncing:false,minHeight:999};
 assert.equal(assess(o),'RPC_FRESHNESS_READY');
 assert.equal(assess({...o,minHeight:1001}),'RPC_FINALITY_REGRESSED');
 assert.equal(assess({...o,syncing:true}),'RPC_BACKEND_SYNCING');
 assert.equal(assess({...o,best:1033}),'RPC_FINALITY_LAG');
 assert.equal(assess({...o,now:130001}),'RPC_FINALITY_STALE');
 assert.equal(assess({...o,stamp:115001}),'RPC_FINALITY_STALE');
 assert.equal(assess({...o,best:999}),'RPC_FRESHNESS_UNVERIFIED');
 assert.equal(assess({...o,syncing:undefined}),'RPC_FRESHNESS_UNVERIFIED');
});
