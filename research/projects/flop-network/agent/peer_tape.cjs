'use strict';
// A peer hint is not payment authority. Discard ambiguous multi-settlement
// extrinsics instead of attributing the first issuance to the wrong channel.
function peerEvent(events,{agentAsset,minerAsset,raw,acct,reviewed}){
 try{
  const settles=events.filter(e=>e.section==='computeChannel'&&e.method==='Settled');
  if(settles.length!==1)return null;
  const s=settles[0];
  if(String(s.data[4])!=='true'||raw(s.data[1])<=0n||raw(s.data[3])<=0n)return null;
  const iss=events.filter(e=>e.section==='assets'&&e.method==='Issued'&&String(e.data[0]).toLowerCase()===agentAsset);
  if(iss.length!==1||raw(iss[0].data[2])<=0n)return null;
  const miner=events.filter(e=>e.section==='assets'&&e.method==='Issued'&&String(e.data[0]).toLowerCase()===minerAsset);
  const agent=acct(iss[0].data[1]), positive={settlement:true,match:null};
  if(miner.length!==1||raw(miner[0].data[2])<=0n)return positive;
  const m=acct(miner[0].data[1]);
  if(agent===m||!reviewed.has(m))return positive;
  return {settlement:true,match:[s.data[0],agent,raw(iss[0].data[2]),m]};
 }catch{return null;}
}
function nativeMinimumBlocks(blockMs){
 const ms=BigInt(blockMs);if(ms<=0n)throw Error("BLOCK_TIME_UNVERIFIED");return (360000n+ms-1n)/ms;
}
function chooseSignedCandidate(candidates,preferLong,minBlocks=120n){
 const cheapest=candidates[0];
 if(!preferLong||!cheapest)return cheapest;
 // A long channel should buy several actual review stages rather than
 // expensive idle escrow. Compare signed minimum per planned useful turn;
 // a bigger min is reasonable only if its multi-turn economics fit.
 return candidates.find(({top:{offer:o}})=>o.maxTurns>=2&&o.maxDuration>=minBlocks&&
   (typeof o.minEscrow!=='bigint'||typeof cheapest.top.offer.minEscrow!=='bigint'||
    o.minEscrow<=cheapest.top.offer.minEscrow*BigInt(Math.min(o.maxTurns,3))))||cheapest;
}
module.exports={peerEvent,chooseSignedCandidate,nativeMinimumBlocks};
