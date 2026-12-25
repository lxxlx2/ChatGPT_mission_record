'use strict';
const HEX=/^0x[0-9a-f]{64}$/i;
const SIG=/^0x[0-9a-f]{128}$/i;
const digits=x=>typeof x==='string'&&/^\d+$/.test(x);
const method='openChannelWithProfiledOffer';
const reason='SIGNED_OPEN_CAPACITY_REJECTED_FINALIZED';
const nonceReason='SIGNED_OPEN_OFFER_NONCE_USED_FINALIZED';
const expiryReason='SIGNED_OPEN_OFFER_EXPIRED_FINALIZED';
const reasonFor=error=>error==='MinerCapacityFullyReserved'?reason:error==='OfferNonceUsed'?nonceReason:error==='OfferExpired'?expiryReason:null;

function eligible(j){
 const t=j?.signed_offer;
 return j?.state==='CHANNEL_PREPARED'&&j.sdk_error_phase==='CHANNEL_PREPARED'&&
  // A generic SDK error can conceal a finalized dispatch failure. It permits a
  // read-only receipt search, never clearance without exact chain evidence.
  ['SDK_CAPACITY_REJECTED','SDK_OR_RPC_ERROR'].includes(j.sdk_error_code)&&((j.before_runtime===1014057&&['0.17.2','0.18.0'].includes(j.sdk_version))||(j.before_runtime===1014058&&['0.18.0','0.19.0'].includes(j.sdk_version)))&&
  j.open_method===method&&j.fee_check?.code==='FEE_ESTIMATED'&&j.channel_scan_scope==='WALLET_RESERVATIONS'&&
  j.channel_scan_nonce===j.before_nonce&&digits(j.before_nonce)&&digits(j.before_free_raw)&&digits(j.before_voucher)&&
  digits(j.budget_raw)&&HEX.test(j.channel)&&Number.isSafeInteger(j.before_height)&&j.before_height>0&&
  !j.reported_tx&&!j.nonce_fence&&!j.nonce_fence_history?.length&&
  digits(t?.nonce)&&HEX.test(t?.model_hash)&&SIG.test(t?.signature);
}
function receipt(j,e){
 return !!(eligible(j)&&e?.ok===true&&e.state==='PAID_OPEN_REJECTED'&&reasonFor(e.error)!==null&&e.reason===reasonFor(e.error)&&
  e.runtime===j.before_runtime&&e.wallet===j.wallet&&e.genesis===j.genesis&&
  (!j.opening_signed||e.tx===j.opening_signed.tx)&&
  (e.error!=='OfferExpired'||(digits(j.signed_offer.expiry)&&BigInt(e.block)>BigInt(j.signed_offer.expiry)))&&
  e.channel===j.channel&&e.nonce_before===j.before_nonce&&digits(e.nonce_after)&&
  BigInt(e.nonce_after)===BigInt(j.before_nonce)+1n&&HEX.test(e.tx)&&HEX.test(e.block_hash)&&
  Number.isSafeInteger(e.block)&&e.block>j.before_height&&
  Number.isSafeInteger(e.height)&&e.height>=e.block&&Number.isSafeInteger(e.block_time_ms)&&e.block_time_ms>0&&
  e.voucher_raw===j.before_voucher&&e.reserved_raw==='0'&&digits(e.fee_raw)&&BigInt(e.fee_raw)>0n&&
  digits(e.free_raw)&&BigInt(j.before_free_raw)-BigInt(e.free_raw)===BigInt(e.fee_raw));
}
async function inspect({api,s,j,acct,walletExposure,zeroExposure}){
 if(!eligible(j)||s.spec!==j.before_runtime||s.voucher!==j.before_voucher||
    BigInt(s.nonce)!==BigInt(j.before_nonce)+1n||s.reserved!=='0')return null;
 const [exposure,bestChannel]=await Promise.all([walletExposure(s),api.query.computeChannel.channels(j.channel)]);
 if(!zeroExposure(exposure)||bestChannel.isSome)return null;
 const read=async n=>{
  const h=await api.rpc.chain.getBlockHash(n), a=await api.at(h),acc=await a.query.system.account(j.wallet);
  return {h,a,nonce:acc.nonce.toString(),free:acc.data.free.toString(),reserved:acc.data.reserved.toString()};
 };
 // A submitted extrinsic can remain pending for more than 128 blocks.
 // The exact nonce transition is monotonic and the binary search is logarithmic;
 // use the pinned finalized head, never an arbitrary block-distance cutoff.
 let lo=j.before_height,hi=s.height;
 if(hi<=lo)return null;
 const [start,end]=await Promise.all([read(lo),read(hi)]);
 if(start.nonce!==j.before_nonce||start.free!==j.before_free_raw||start.reserved!=='0'||end.nonce!==s.nonce||
    (await start.a.query.computeChannel.channels(j.channel)).isSome)return null;
 while(hi-lo>1){
  const mid=Math.floor((hi+lo)/2),p=await read(mid);
  if(p.nonce===j.before_nonce)lo=mid;
  else if(p.nonce===s.nonce)hi=mid;
  else return null;
 }
 const [p,b]=await Promise.all([read(hi),read(lo)]);
 if(b.nonce!==j.before_nonce||b.free!==j.before_free_raw||b.reserved!=='0'||
    p.nonce!==s.nonce||p.free!==s.free||p.reserved!=='0')return null;
 const [block,events,channel,ts,rv]=await Promise.all([api.rpc.chain.getBlock(p.h),p.a.query.system.events(),
  p.a.query.computeChannel.channels(j.channel),p.a.query.timestamp.now(),api.rpc.state.getRuntimeVersion(p.h)]);
 if(channel.isSome||rv.specVersion.toNumber()!==j.before_runtime)return null;
 const matches=Array.from(block.block.extrinsics.entries()).filter(([,x])=>x.isSigned&&acct(x.signer.toString())===acct(j.wallet)&&x.nonce.toString()===j.before_nonce);
 if(matches.length!==1)return null;
 const [ix,x]=matches[0],offer=x.method.args[0]?.toJSON();
 if(x.method.section!=='computeChannel'||x.method.method!==method||
    !offer||acct(offer.miner)!==acct(j.miner)||BigInt(offer.nonce)!==BigInt(j.signed_offer.nonce)||
    offer.modelHash!==j.signed_offer.model_hash||x.method.args[1].toHex()!==j.signed_offer.signature||
    x.method.args[5].toString()!==j.budget_raw)return null;
 const ours=events.filter(e=>e.phase.isApplyExtrinsic&&e.phase.asApplyExtrinsic.toNumber()===ix).map(e=>e.event);
 const kind=(e,section,name)=>e.section===section&&e.method===name;
 const failure=ours.filter(e=>kind(e,'system','ExtrinsicFailed'));
 const fees=ours.filter(e=>kind(e,'transactionPayment','TransactionFeePaid'));
 if(failure.length!==1||fees.length!==1||ours.some(e=>e.section==='computeChannel'||kind(e,'system','ExtrinsicSuccess'))||
    !failure[0].data[0].isModule||acct(fees[0].data[0].toString())!==acct(j.wallet))return null;
 const err=p.a.registry.findMetaError(failure[0].data[0].asModule);
 if(err.section!=='computeChannel'||!reasonFor(err.name))return null;
 if(j.opening_signed&&x.hash.toHex()!==j.opening_signed.tx)return null;
 if(err.name==='OfferExpired'&&(!digits(j.signed_offer.expiry)||BigInt(hi)<=BigInt(j.signed_offer.expiry)))return null;
 const result={ok:true,state:'PAID_OPEN_REJECTED',reason:reasonFor(err.name),error:err.name,runtime:s.spec,wallet:j.wallet,genesis:j.genesis,
  channel:j.channel,nonce_before:j.before_nonce,nonce_after:s.nonce,tx:x.hash.toHex(),block_hash:p.h.toHex(),
  block:hi,height:s.height,block_time_ms:Number(ts.toString()),voucher_raw:s.voucher,reserved_raw:s.reserved,
  free_raw:s.free,fee_raw:fees[0].data[1].toString()};
 return receipt(j,result)?result:null;
}
module.exports={eligible,receipt,inspect,reason,nonceReason,reasonFor};
