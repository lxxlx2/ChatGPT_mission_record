// Pure fail-closed evidence checks for a prepared but absent Testnet channel.
// The maintenance transaction is explicit opt-in; normal ticks are read-only.
const HEX=/^0x[0-9a-f]{64}$/i;
const digits=x=>typeof x==='string'&&/^[0-9]+$/.test(x);
const CAP=25000000000000000n; // quote limit only, not a protocol fee cap
function eligible(j,o){return checkEvidence(j,o,true)}
function checkEvidence(j,o,requireOriginalAge){
 if(!j||!o||j.state!=='CHANNEL_PREPARED'||!HEX.test(j.channel||'')||j.nonce_fence||j.reported_tx||
    j.sdk_version!=='0.16.0'||j.before_runtime!==1014049||o.runtime!==1014049||
    !digits(j.before_nonce)||j.channel_scan_nonce!==j.before_nonce||
    !digits(j.before_free_raw)||!digits(j.before_voucher)||
    !Number.isSafeInteger(j.before_height)||j.before_height<1||
    !Number.isFinite(j.phase_at_epoch)||!Number.isFinite(o.now)||o.now<j.phase_at_epoch||
    (requireOriginalAge&&o.now-j.phase_at_epoch<3600)||
    !j.fee_check||j.fee_check.code!=='FEE_ESTIMATED'||j.fee_check.runtime!==1014049||
    j.fee_check.free_raw!==j.before_free_raw||j.fee_check.escrow_raw!==j.budget_raw||
    !digits(j.minimum_remaining_raw)||BigInt(j.minimum_remaining_raw)<550000000000000000n||
    !digits(o.fee_raw)||BigInt(o.fee_raw)<=0n||BigInt(o.fee_raw)>CAP||
    BigInt(j.before_free_raw)<BigInt(j.minimum_remaining_raw)+2n*BigInt(o.fee_raw)||
    !Number.isSafeInteger(o.height)||o.height<j.before_height||
    o.old_runtime!==1014049||o.old_nonce!==j.before_nonce||o.old_free!==j.before_free_raw||
    o.old_voucher!==j.before_voucher||o.old_reserved!=='0'||
    o.final_nonce!==j.before_nonce||o.best_nonce!==j.before_nonce||o.pool_nonce!==j.before_nonce||
    o.final_free!==j.before_free_raw||o.best_free!==j.before_free_raw||
    o.voucher!==j.before_voucher||o.final_reserved!=='0'||o.best_reserved!=='0'||
    o.old_absent!==true||o.final_absent!==true||o.best_absent!==true||
    o.previous_closed!==true)return false;
 return true;
}
function candidates(j){
 const history=j?.nonce_fence_history??[];
 if(!Array.isArray(history)||history.length>1)return [];
 const all=[...history,j?.nonce_fence].filter(Boolean);
 if(new Set(all.map(x=>x.tx)).size!==all.length)return [];
 return all;
}
function retryEligible(j,o){
 const fs=candidates(j),f=fs[0];
 // Exactly one prior attempt, same nonce, no assumed expiry. Both hashes
 // must be retained because either same-nonce transaction could win.
 // The prior durable fence was written only after first-attempt age/evidence
 // checks. save() updates phase_at_epoch for that fence; do not restart the
 // original session's one-hour delay. Keep the independent 128-block gate.
 return fs.length===1&&f===j.nonce_fence&&HEX.test(f.tx||'')&&HEX.test(f.head||'')&&
  f.nonce===j.before_nonce&&f.runtime===1014049&&f.era===64&&
  f.free_raw===j.before_free_raw&&f.voucher_raw===j.before_voucher&&
  Number.isSafeInteger(f.height)&&f.height>=j.before_height&&
  o.height>=f.height+128&&o.prior_canonical===true&&o.zero_exposure===true&&
  o.fresh===true&&checkEvidence({...j,nonce_fence:null},o,false);
}
function retired(j,e){
 const f=candidates(j).find(x=>x.tx===e?.tx);
 return !!(f&&e&&j.state==='CHANNEL_PREPARED'&&HEX.test(j.channel||'')&&
   HEX.test(f.tx||'')&&e.tx===f.tx&&e.channel===j.channel&&
   digits(f.nonce)&&f.nonce===j.before_nonce&&e.nonce_before===f.nonce&&
   digits(e.nonce_after)&&BigInt(e.nonce_after)===BigInt(f.nonce)+1n&&
   Number.isSafeInteger(f.height)&&Number.isSafeInteger(e.block)&&e.block>f.height&&
   e.runtime===1014049&&e.finalized===true&&e.exact_remark===true&&e.success===true&&
   e.no_compute_events===true&&e.channel_absent===true&&e.pool_clear===true&&
   e.reserved_raw==='0'&&e.voucher_raw===j.before_voucher&&e.spent_raw==='0'&&
   digits(f.free_raw)&&f.free_raw===j.before_free_raw&&digits(e.free_raw)&&
   digits(e.fee_raw)&&BigInt(e.fee_raw)>0n&&
   BigInt(f.free_raw)-BigInt(e.free_raw)===BigInt(e.fee_raw));
}
// Compare the complete SCALE Address encoding produced by the same runtime
// registry for the known AccountId. Type aliases and portable metadata may
// use different codec class names; comparing rawType strings is not reliable.
// Never drop a discriminant or accept a truncated/mismatched address.
function addressBytes(codec){
 try{
  const bytes=codec.toU8a();
  return bytes instanceof Uint8Array && (bytes.length===32||bytes.length===33)
    ? Buffer.from(bytes).toString('hex') : null;
 }catch{return null}
}
function signedFields(tx,expectedAddress,nonce,expectedMethod){
 if(tx.isSigned!==true)return 'FENCE_UNSIGNED';
 const expected=addressBytes(expectedAddress),actual=addressBytes(tx.signer);
 if(!expected||actual!==expected)return 'FENCE_SIGNER_MISMATCH';
 if(tx.nonce?.toString()!==nonce)return 'FENCE_NONCE_MISMATCH';
 if(tx.era?.isMortalEra!==true||tx.era.asMortalEra.period.toString()!=='64')return 'FENCE_ERA_MISMATCH';
 if(tx.tip?.toString()!=='0')return 'FENCE_TIP_MISMATCH';
 if(tx.method?.toHex()!==expectedMethod)return 'FENCE_CALL_MISMATCH';
 return null;
}
function codecShape(codec){
 try{return {type:String(codec.toRawType()).slice(0,80),encoded_length:codec.toU8a().length};}
 catch{return {type:'UNAVAILABLE',encoded_length:null}}
}
module.exports={eligible,retryEligible,candidates,retired,CAP,addressBytes,signedFields,codecShape};
