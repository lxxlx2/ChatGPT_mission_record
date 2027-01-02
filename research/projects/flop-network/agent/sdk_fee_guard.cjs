// Reviewed SDK override for the observed 100x congestion window. Exact fee and balance checks still govern payment.
const LIMIT=100n*10n**18n;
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
 if(/da[._ -](reconstruct|retrieve|submit|retention)|data availability|insufficient custody|toploc.*publication|evidence.*(publish|publication|unavailable)/.test(m))return 'SDK_DA_OR_EVIDENCE_ERROR';
 if(/attestationstale|attestation stale/.test(m))return 'SDK_ATTESTATION_STALE';
 if(/settlement|retirement\.settle|close\.transcript/.test(m))return 'SDK_SETTLEMENT_ERROR';
 if(/capacity|no free slot/.test(m))return 'SDK_CAPACITY_REJECTED';
 if(/info.proof|not ready|unready/.test(m))return 'SDK_READINESS_REJECTED';
 if(/model identity|model.*not verified|model.*not found/.test(m))return 'SDK_MODEL_REJECTED';
 if(/timeout|timed out|abort/.test(m))return 'SDK_TIMEOUT';
 return 'SDK_OR_RPC_ERROR';
}
function agentTerminalFee(events,wallet,acct){
 const paid=events.filter(x=>String(x.section).toLowerCase()==='transactionpayment'&&String(x.method).toLowerCase()==='transactionfeepaid');
 if(paid.length!==1||!Array.isArray(paid[0].data)||paid[0].data.length!==3)return null;
 const [payer,fee,tip]=paid[0].data;
 if(!/^\d+$/.test(String(fee))||!/^\d+$/.test(String(tip)))return null;
 try{return acct(payer)===acct(wallet)?String(fee):'0'}catch(e){return null}
}
module.exports={LIMIT,feeGate,classifySdkError,agentTerminalFee};
