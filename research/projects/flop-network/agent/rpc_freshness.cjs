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
const OFFICIAL='wss://testnet.flop.network';
const PUBLICNODE='wss://flop-testnet-rpc.publicnode.com';
async function connectReadOnly(ApiPromise,WsProvider,url,timeout=6000){
 const provider=new WsProvider(url,1000);
 let timer,expired=false;
 const pending=ApiPromise.create({provider,noInitWarn:true}).then(async api=>{
  if(expired){await api.disconnect();throw Error('RPC_CONNECT_TIMEOUT')}
  return api;
 });
 try{return await Promise.race([pending,new Promise((_,reject)=>{
  timer=setTimeout(()=>{expired=true;reject(Error('RPC_CONNECT_TIMEOUT'))},timeout);
 })])}
 catch(e){try{await provider.disconnect()}catch{}throw e}
 finally{clearTimeout(timer)}
}
async function selectReadOnly({ApiPromise,WsProvider,observe,preferred=OFFICIAL}){
 const endpoints=preferred===PUBLICNODE?[PUBLICNODE,OFFICIAL]:[OFFICIAL,PUBLICNODE];
 const reports=[];
 for(const endpoint of endpoints){
  const started=Date.now();let api,selected=false,timer;
  try{
   api=await connectReadOnly(ApiPromise,WsProvider,endpoint);
   const observation=await Promise.race([observe(api),new Promise((_,reject)=>{
    timer=setTimeout(()=>reject(Error('RPC_OBSERVE_TIMEOUT')),6000);
   })]);
   reports.push({...observation,endpoint,elapsed_ms:Date.now()-started});
   if(observation.code==='RPC_FRESHNESS_READY'){
    selected=true;return {api,reports,observation};
   }
  }catch(e){
   reports.push({endpoint,elapsed_ms:Date.now()-started,code:/^RPC_[A-Z_]+$/.test(e.message)?e.message:'RPC_READ_CONNECTION_UNAVAILABLE'});
  }finally{
   clearTimeout(timer);
   if(api&&!selected)try{await api.disconnect()}catch{}
  }
 }
 const e=Error(reports.at(-1)?.code||'RPC_READ_CONNECTION_UNAVAILABLE');e.rpc_reports=reports;throw e;
}
module.exports={assess,sample,selectHealthy,selectReadOnly,OFFICIAL,PUBLICNODE};
