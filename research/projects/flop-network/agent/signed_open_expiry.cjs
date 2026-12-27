'use strict';
// A durable exact signed direct-open intent with a mortal era can be retired
// at finality without waiting for its longer miner offer expiration.
const HEX=/^0x[0-9a-f]{64}$/i;
const digits=x=>typeof x==='string'&&/^\d+$/.test(x);
const reason='SIGNED_MORTAL_DIRECT_OPEN_NO_SPEND';
const ASSET='0x9eeb574d95c5fec6786b691f65a4b78ca519c5241883113a15418f44f7f076ee';
function eligible(j){
 const m=j?.opening_signed;
 // Exact SDK-native tipped opens now carry the same signed bytes, and the
 // native journal persists before broadcast. Only a zero-turn, matching
 // intent with exact mortality may use the same finalized absence proof.
 const n=j?.long_session;
 const nativeExact=j?.long_workload===true&&n?.prepared===true&&n?.broadcast===true&&n.turns===0&&
  n.output_tokens==='0'&&n.aggregate_gn==='0'&&j.long_open_tx===m?.tx&&!j.verified_output_hash;
 const direct=!n?.prepared&&!n?.broadcast;
 return !!(j?.state==='CHANNEL_PREPARED'&&j.before_runtime===1014058&&['0.18.0','0.19.0'].includes(j.sdk_version)&&
 j.channel_scan_scope==='WALLET_RESERVATIONS'&&j.channel_scan_nonce===j.before_nonce&&
 j.fee_check?.code==='FEE_ESTIMATED'&&['openChannelWithOffer','openChannelWithProfiledOffer'].includes(j.open_method)&&
 HEX.test(j.channel)&&digits(j.before_nonce)&&digits(j.before_free_raw)&&digits(j.before_voucher)&&
 !j.reported_tx&&!j.nonce_fence&&(direct||nativeExact)&&
 m&&HEX.test(m.tx)&&HEX.test(m.anchor_hash)&&HEX.test(m.call_hash)&&m.nonce===j.before_nonce&&digits(m.tip_raw)&&
 m.tip_raw===j.fee_check.open_tip_raw&&Number.isSafeInteger(m.era_birth)&&m.era_birth>=j.before_height&&m.era_period===128&&m.era_death===m.era_birth+m.era_period);
}
function receipt(j,e){
 const m=j?.opening_signed;
 return !!(eligible(j)&&e?.ok===true&&e.state==='SIGNED_MORTAL_DIRECT_OPEN_RECONCILED'&&e.reason===reason&&
 e.runtime===j.before_runtime&&e.wallet===j.wallet&&e.genesis===j.genesis&&e.channel===j.channel&&
 e.tx===m.tx&&e.call_hash===m.call_hash&&e.anchor_hash===m.anchor_hash&&e.era_birth===m.era_birth&&e.era_death===m.era_death&&
 HEX.test(e.finalized_hash)&&Number.isSafeInteger(e.height)&&e.height>m.era_death&&
 ['nonce','best_nonce','pool_nonce','anchor_nonce'].every(k=>e[k]===j.before_nonce)&&
 ['free_raw','best_free_raw','anchor_free_raw'].every(k=>e[k]===j.before_free_raw)&&
 e.voucher_raw===j.before_voucher&&e.reserved_raw==='0'&&e.spent_raw==='0'&&e.channel_absent===true&&
 e.tombstone_absent===true&&e.zero_exposure===true&&e.fresh===true);
}
async function inspect({api,s,j,walletExposure,zeroExposure,freshness}){
 if(!eligible(j)||s.spec!==j.before_runtime||s.nonce!==j.before_nonce||s.free!==j.before_free_raw||s.voucher!==j.before_voucher||s.reserved!=='0')return null;
 const m=j.opening_signed;if(s.height<=m.era_death)return null;
 const h=await api.rpc.chain.getBlockHash(m.era_birth);if(h.toHex()!==m.anchor_hash)return null;
 const a=await api.at(h);
 const [anchorA,anchorV,anchorC,finC,bestC,finUsed,bestUsed,exposure,health,best,rv]=await Promise.all([
  a.query.system.account(j.wallet),a.query.assets.account(ASSET,j.wallet),a.query.computeChannel.channels(j.channel),
  s.at.query.computeChannel.channels(j.channel),api.query.computeChannel.channels(j.channel),
  s.at.query.computeChannel.usedChannelIds(j.channel),api.query.computeChannel.usedChannelIds(j.channel),
  walletExposure(s),freshness(s),api.query.system.account(j.wallet),api.rpc.state.getRuntimeVersion(h)]);
 if(rv.specVersion.toNumber()!==s.spec||anchorA.data.reserved.toString()!=='0'||
    (anchorV.isSome?anchorV.unwrap().balance.toString():'0')!==j.before_voucher)return null;
 const e={ok:true,state:'SIGNED_MORTAL_DIRECT_OPEN_RECONCILED',reason,runtime:s.spec,wallet:j.wallet,genesis:j.genesis,channel:j.channel,
  tx:m.tx,call_hash:m.call_hash,anchor_hash:m.anchor_hash,era_birth:m.era_birth,era_death:m.era_death,height:s.height,finalized_hash:s.head,
  nonce:s.nonce,best_nonce:exposure.bestNonce,pool_nonce:exposure.poolNonce,anchor_nonce:anchorA.nonce.toString(),
  free_raw:s.free,best_free_raw:best.data.free.toString(),anchor_free_raw:anchorA.data.free.toString(),voucher_raw:s.voucher,
  reserved_raw:s.reserved,spent_raw:'0',channel_absent:[anchorC,finC,bestC].every(x=>x.isSome===false),
  tombstone_absent:[finUsed,bestUsed].every(x=>x.isSome===false),zero_exposure:zeroExposure(exposure),fresh:health.code==='RPC_FRESHNESS_READY'};
 return receipt(j,e)?e:null;
}
module.exports={eligible,receipt,inspect,reason};
