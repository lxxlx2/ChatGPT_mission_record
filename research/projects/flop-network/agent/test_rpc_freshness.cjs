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

test('bounded healthy selection closes rejected backend and stops on rate limit',async()=>{
 const {selectHealthy}=require('./rpc_freshness.cjs');
 let connections=0;const closed=[],waited=[];
 const x=await selectHealthy({connect:async()=>++connections,observe:async a=>({code:a===1?'RPC_BACKEND_SYNCING':'RPC_FRESHNESS_READY'}),close:async a=>closed.push(a),wait:async ms=>waited.push(ms)});
 assert.equal(x.api,2);assert.equal(x.reports.length,2);assert.deepEqual(closed,[1]);assert.deepEqual(waited,[3000]);
 connections=0;closed.length=0;
 await assert.rejects(selectHealthy({connect:async()=>++connections,observe:async()=>({code:'RPC_FINALITY_STALE'}),close:async a=>closed.push(a),wait:async()=>{}}),/RPC_FINALITY_STALE/);
 assert.equal(connections,2);assert.deepEqual(closed,[1,2]);
 connections=0;
 await assert.rejects(selectHealthy({connect:async()=>{connections++;throw Error('429')},observe:async()=>({}),close:async()=>{},wait:async()=>{}}),/429/);
 assert.equal(connections,1);
});
