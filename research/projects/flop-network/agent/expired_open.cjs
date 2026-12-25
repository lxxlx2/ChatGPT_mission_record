'use strict';
// SDK 0.18.0 direct-session-chain uses FlopChainSubmitter without a custom
// signer/era, hence polkadot-api's default mortal signing (5 minutes, rounded
// up to a power of two). LongSession has a different durable spend path.
const failed=require('./failed_open.cjs');
const HEX=/^0x[0-9a-f]{64}$/i;
const reason='EXPIRED_DIRECT_OPEN_NO_SPEND';
const errorAt=j=>j.sdk_error_at_epoch??j.phase_at_epoch;
function eligible(j){
 return failed.eligible(j)&&j.before_runtime===1014058&&['0.18.0','0.19.0'].includes(j.sdk_version)&&
 j.sdk_error_code==='SDK_OR_RPC_ERROR'&&Array.isArray(j.sdk_transport_trace)&&!j.sdk_transport_trace.length&&
 j.long_session?.prepared!==true&&j.long_session?.broadcast!==true&&
 /^\d+$/.test(j.signed_offer?.expiry??'')&&Number.isSafeInteger(Number(j.signed_offer.expiry))&&
 Number(j.signed_offer.expiry)>j.before_height&&Number.isFinite(errorAt(j))&&errorAt(j)>0;
}
function period(blockMs,count){
 if(!Number.isSafeInteger(blockMs)||blockMs<1||!Number.isSafeInteger(count)||count<4)return null;
 const n=Math.min(count,Math.floor(300000/blockMs)+5);
 return Math.max(4,Math.min(65536,2**Math.ceil(Math.log2(n))));
}
function receipt(j,e){
 return !!(eligible(j)&&e?.ok===true&&e.state==='EXPIRED_DIRECT_OPEN_RECONCILED'&&e.reason===reason&&
 e.runtime===1014058&&e.wallet===j.wallet&&e.genesis===j.genesis&&e.channel===j.channel&&
 e.sdk_error_at_epoch===errorAt(j)&&e.expiry===Number(j.signed_offer.expiry)&&
 e.era_period===period(e.block_ms,e.block_hash_count)&&Number.isSafeInteger(e.era_period)&&
 Number.isSafeInteger(e.height)&&e.height>e.expiry&&Number.isSafeInteger(e.anchor_height)&&e.anchor_height>j.before_height&&
 e.height-e.anchor_height>=e.era_period&&Number.isSafeInteger(e.anchor_time_ms)&&
 e.anchor_time_ms>errorAt(j)*1000+300000&&HEX.test(e.anchor_hash)&&HEX.test(e.finalized_hash)&&
 ['nonce','best_nonce','pool_nonce','old_nonce','anchor_nonce'].every(k=>e[k]===j.before_nonce)&&
 ['free_raw','best_free_raw','old_free_raw','anchor_free_raw'].every(k=>e[k]===j.before_free_raw)&&
 e.voucher_raw===j.before_voucher&&e.reserved_raw==='0'&&e.spent_raw==='0'&&
 e.channel_absent===true&&e.tombstone_absent===true&&e.zero_exposure===true&&e.fresh===true);
}
async function inspect({api,s,j,walletExposure,zeroExposure,freshness}){
 if(!eligible(j)||s.spec!==1014058||s.nonce!==j.before_nonce||s.free!==j.before_free_raw||s.voucher!==j.before_voucher||s.reserved!=='0')return null;
 const oldHash=await api.rpc.chain.getBlockHash(j.before_height),old=await api.at(oldHash);
 const block_ms=Number(old.consts.babe.expectedBlockTime.toString()),block_hash_count=Number(old.consts.system.blockHashCount.toString());
 const era_period=period(block_ms,block_hash_count);if(!era_period)return null;
 const anchor_height=s.height-era_period;
 // The offer must have expired at the current finalized head. The era
 // anchor instead needs to be later than the SDK error + clock margin.
 // Waiting another full era *after offer expiry* adds no safety.
 if(s.height<=Number(j.signed_offer.expiry)||anchor_height<=j.before_height)return null;
 const anchorHash=await api.rpc.chain.getBlockHash(anchor_height),anchor=await api.at(anchorHash);
 const [oldA,anchorA,anchorTime,best,exposure,health,oldV,oldC,finC,bestC,finUsed,bestUsed,oldRV,anchorRV]=await Promise.all([
  old.query.system.account(j.wallet),anchor.query.system.account(j.wallet),anchor.query.timestamp.now(),
  api.query.system.account(j.wallet),walletExposure(s),freshness(s),old.query.assets.account('0x9eeb574d95c5fec6786b691f65a4b78ca519c5241883113a15418f44f7f076ee',j.wallet),
  old.query.computeChannel.channels(j.channel),s.at.query.computeChannel.channels(j.channel),api.query.computeChannel.channels(j.channel),
  s.at.query.computeChannel.usedChannelIds(j.channel),api.query.computeChannel.usedChannelIds(j.channel),
  api.rpc.state.getRuntimeVersion(oldHash),api.rpc.state.getRuntimeVersion(anchorHash)]);
 if(oldRV.specVersion.toNumber()!==1014058||anchorRV.specVersion.toNumber()!==1014058||
    (oldV.isSome?oldV.unwrap().balance.toString():'0')!==j.before_voucher||
    oldA.data.reserved.toString()!=='0'||anchorA.data.reserved.toString()!=='0')return null;
 const e={ok:true,state:'EXPIRED_DIRECT_OPEN_RECONCILED',reason,runtime:1014058,wallet:j.wallet,genesis:j.genesis,channel:j.channel,
  sdk_error_at_epoch:errorAt(j),expiry:Number(j.signed_offer.expiry),era_period,block_ms,block_hash_count,height:s.height,
  anchor_height,anchor_time_ms:Number(anchorTime.toString()),anchor_hash:anchorHash.toHex(),finalized_hash:s.head,
  nonce:s.nonce,best_nonce:exposure.bestNonce,pool_nonce:exposure.poolNonce,old_nonce:oldA.nonce.toString(),anchor_nonce:anchorA.nonce.toString(),
  free_raw:s.free,best_free_raw:best.data.free.toString(),old_free_raw:oldA.data.free.toString(),anchor_free_raw:anchorA.data.free.toString(),
  voucher_raw:s.voucher,reserved_raw:s.reserved,spent_raw:'0',channel_absent:[oldC,finC,bestC].every(x=>x.isSome===false),
  tombstone_absent:[finUsed,bestUsed].every(x=>x.isSome===false),zero_exposure:zeroExposure(exposure),fresh:health.code==='RPC_FRESHNESS_READY'};
 return receipt(j,e)?e:null;
}
module.exports={eligible,receipt,period,inspect,reason};
