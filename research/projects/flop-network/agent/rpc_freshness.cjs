'use strict';
// Same-connection freshness evidence; not a consensus or transaction proof.
function assess({height,best,stamp,now,syncing,minHeight=0}){
 if(![height,best,stamp,now,minHeight].every(Number.isSafeInteger)||
    height<1||best<height||stamp<1||minHeight<0||typeof syncing!=='boolean')
  return 'RPC_FRESHNESS_UNVERIFIED';
 if(height<minHeight)return 'RPC_FINALITY_REGRESSED';
 if(syncing)return 'RPC_BACKEND_SYNCING';
 if(best-height>32)return 'RPC_FINALITY_LAG';
 if(now-stamp>30000||stamp-now>5000)return 'RPC_FINALITY_STALE';
 return 'RPC_FRESHNESS_READY';
}
async function sample(api,snapshot,minHeight=0){
 const [header,health,ts]=await Promise.all([
  api.rpc.chain.getHeader(),api.rpc.system.health(),snapshot.at.query.timestamp.now()
 ]);
 const height=snapshot.height,best=header.number.toNumber(),stamp=Number(ts.toString()),now=Date.now();
 const syncing=health.isSyncing.isTrue;
 const observations={height,best,stamp,now,syncing,minHeight};
 return {...observations,code:assess(observations),finalized_hash:snapshot.head,
  finalized_age_ms:now-stamp,best_finalized_gap:best-height};
}
const RETRYABLE=new Set(['RPC_BACKEND_SYNCING','RPC_FINALITY_LAG','RPC_FINALITY_STALE','RPC_FINALITY_REGRESSED']);
async function selectHealthy({connect,observe,close,wait}){
 const reports=[];
 for(let i=0;i<2;i++){
  const api=await connect();
  let selected=false;
  try{
   const observation=await observe(api);
   reports.push(observation);
   if(observation.code==='RPC_FRESHNESS_READY'){
    selected=true;return {api,observation,reports};
   }
   if(i===1||!RETRYABLE.has(observation.code)){
    const e=Error(observation.code);e.rpc_reports=reports;throw e;
   }
  }finally{if(!selected)await close(api)}
  await wait(3000);
 }
 throw Error('RPC_FRESHNESS_UNVERIFIED');
}
module.exports={assess,sample,selectHealthy};
