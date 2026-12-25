'use strict';
const path=require('node:path');
// Preserve SDK semantics including dispatch failure and circuit breaker checks.
// The signed 128-block era outlives its default 120-second watcher under load.
// One signature, one broadcast, finality only; never create another transaction.
const TIMEOUT_MS=360000;
async function watchOpening({tx,signer,api,prepareSigned,sdkDist,modules}){
 const watch=modules?.watch??require(path.join(sdkDist,'watch-transaction.js')).watchTransaction;
 const map=modules?.map??require(path.join(sdkDist,'compute-channel/flop-submitter.js')).mapChainEvents;
 const tripped=modules?.tripped??require(path.join(sdkDist,'submit-tx.js')).trippedCircuitBreaker;
 const CircuitError=modules?.CircuitError??require(path.join(sdkDist,'errors.js')).CircuitBreakerTrippedError;
 if(typeof prepareSigned!=='function')throw Error('DIRECT_TIP_SDK_CONTRACT');
 const signed=await prepareSigned(tx);
 const {txHash,events,status}=await watch(signed,signer,{api,waitForFinality:true,alreadySigned:true,timeoutMs:TIMEOUT_MS});
 if(tripped(events))throw new CircuitError(txHash.toHex());
 if(!status?.isFinalized)throw Error('DIRECT_OPEN_FINALITY_UNVERIFIED');
 return {txHash:txHash.toHex(),events:map(events),blockHash:status.asFinalized.toHex()};
}
module.exports={watchOpening,TIMEOUT_MS};
