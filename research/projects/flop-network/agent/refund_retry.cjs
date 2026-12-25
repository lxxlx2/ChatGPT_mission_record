'use strict';
// Same-nonce replacement only after every prior mortal transaction has expired,
// is absent from the connected pool, and its nonce remains unconsumed at finality.
const HASH=/^0x[0-9a-f]{64}$/i;
function retrySafe({history,cid,height,nonce,pending}){
 if(!Array.isArray(history)||!history.length||!Number.isSafeInteger(height)||!/^\d+$/.test(nonce)||!Array.isArray(pending))return false;
 const hashes=new Set();
 for(const j of history){
  if(j.channel!==cid||!HASH.test(j.tx)||hashes.has(j.tx)||j.nonce!==nonce||j.state!=='SUBMISSION_UNKNOWN'||!Number.isSafeInteger(j.height)||j.height<1||![128,512].includes(j.era))return false;
  if(j.era_death!==undefined&&j.era_death!==j.height+j.era)return false;
  // Legacy journals recorded finalized head just before default mortal signing.
  // Double the recorded era as a conservative margin; new records pin the anchor.
  if(height<=j.height+2*j.era||pending.includes(j.tx))return false;
  hashes.add(j.tx);
 }
 return true;
}
module.exports={retrySafe};
