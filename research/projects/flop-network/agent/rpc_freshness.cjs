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
const HTTPS='https://testnet.flop.network/';
async function connectReadOnly(ApiPromise,WsProvider,HttpProvider,url,timeout=6000){
 const provider=url===HTTPS?new HttpProvider(url):new WsProvider(url,1000);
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
async function selectReadOnly({ApiPromise,WsProvider,HttpProvider,observe,preferred=OFFICIAL,allowStaleTerminal=false}){
 // Same official genesis, finality and freshness checks on an independent HTTP
 // transport. Never use this read-only provider to sign or replay a payment.
 const base=preferred===PUBLICNODE?[PUBLICNODE,OFFICIAL]:preferred===HTTPS&&HttpProvider?[HTTPS,OFFICIAL,PUBLICNODE]:[OFFICIAL,PUBLICNODE];
 const endpoints=HttpProvider&&!base.includes(HTTPS)?[...base,HTTPS]:base;
 const reports=[];
 for(const endpoint of endpoints){
  const started=Date.now();let api,selected=false,timer;
  try{
   api=await connectReadOnly(ApiPromise,WsProvider,HttpProvider,endpoint);
   const observation=await Promise.race([observe(api),new Promise((_,reject)=>{
    timer=setTimeout(()=>reject(Error('RPC_OBSERVE_TIMEOUT')),6000);
   })]);
   reports.push({...observation,endpoint,elapsed_ms:Date.now()-started});
   if(observation.code==='RPC_FRESHNESS_READY'||
      (allowStaleTerminal&&observation.code==='RPC_FINALITY_STALE')){
    // A caller inspecting an already finalized closing event may use a
    // stale finalized head. Its caller must forbid all nonterminal outcomes.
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
