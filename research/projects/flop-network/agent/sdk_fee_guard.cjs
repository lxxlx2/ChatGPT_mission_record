// Official SDK 0.16.0 default ceiling on runtime 1014049. No override.
const LIMIT=50n*10n**18n;
function feeGate(best,finalized){
 const valid=x=>typeof x==='string'&&/^\d+$/.test(x)&&BigInt(x)>0n;
 if(!valid(best)||!valid(finalized))return {sdk_fee_gate:'UNVERIFIED'};
 return {sdk_fee_gate:BigInt(best)>LIMIT||BigInt(finalized)>LIMIT?'WAIT':'READY',
 sdk_fee_multiplier_raw:best,sdk_fee_finalized_raw:finalized,sdk_fee_limit_raw:LIMIT.toString()};
}
function classifySdkError(error){
 const m=String(error?.message||'').toLowerCase();
 if(/fee multiplier|maxfeemultiplier/.test(m))return 'SDK_FEE_MULTIPLIER_REJECTED';
 if(/calibrat/.test(m))return 'SDK_CALIBRATION_REJECTED';
 if(/capacity|no free slot/.test(m))return 'SDK_CAPACITY_REJECTED';
 if(/info.proof|not ready|unready/.test(m))return 'SDK_READINESS_REJECTED';
 if(/model identity|model.*not verified|model.*not found/.test(m))return 'SDK_MODEL_REJECTED';
 if(/timeout|timed out|abort/.test(m))return 'SDK_TIMEOUT';
 return 'SDK_OR_RPC_ERROR';
}
module.exports={feeGate,classifySdkError};
