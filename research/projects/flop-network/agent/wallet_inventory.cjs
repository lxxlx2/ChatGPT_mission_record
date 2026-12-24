// Wallet-scoped admission for the dedicated Testnet identity.
 // The runtime counter is a capacity reservation signal, not a proof of
 // every historical channel. Independently verify local known channels.
const {retired}=require('./nonce_fence.cjs');
const failedOpen=require('./failed_open.cjs');
const expiredOpen=require('./expired_open.cjs');
const signedExpiry=require('./signed_open_expiry.cjs');
const HEX=/^0x[0-9a-f]{64}$/i;
const digits=x=>typeof x==='string'&&/^\d+$/.test(x);
function zeroExposure(o){
 return !!(o&&[1014049,1014057,1014058].includes(o.spec)&&o.liveSpec===o.spec&&digits(o.nonce)&&
  o.bestNonce===o.nonce&&o.poolNonce===o.nonce&&
  o.reserved==='0'&&o.bestReserved==='0'&&o.finalCount==='0'&&o.bestCount==='0');
}
function terminalProof(j,height){
 try{
  const e=j.evidence;
  if(!e||e.ok!==true||e.state!==j.state||e.channel!==j.channel||
     !HEX.test(e.tx||'')||!Number.isSafeInteger(e.block)||e.block<=0||e.block>height)return false;
  if(j.state==='VOUCHER_VERIFIED')return e.terminal_event==='Settled'&&digits(e.issued_raw)&&BigInt(e.issued_raw)>0n&&
      digits(e.miner_paid_raw)&&BigInt(e.miner_paid_raw)>0n&&digits(e.spent_raw)&&BigInt(e.spent_raw)>0n&&
      digits(j.budget_raw)&&BigInt(e.spent_raw)<=BigInt(j.budget_raw);
  if(j.state==='REFUNDED')return ['ForceOpenExpired','TimedOutRefunded'].includes(e.terminal_event)&&
      e.issued_raw==='0'&&e.spent_raw==='0'&&e.miner_paid_raw==='0'&&digits(e.refunded_raw)&&BigInt(e.refunded_raw)>0n;
  return false;
 }catch{return false}
}
function collect(rows,wallet,genesis,{spec,height}={}){
 if(!Array.isArray(rows)||!rows.length)return null;
 const ids=new Set(), absent=new Set(), expectedClosed=new Set(), proved=new Set();
 for(const j of rows){
  if(!j||j.wallet!==wallet||j.genesis!==genesis||
     !['VOUCHER_VERIFIED','REFUNDED','PRECHECK_FAILED'].includes(j.state))return null;
  if(j.previous_channels!==undefined){
   if(!Array.isArray(j.previous_channels)||j.previous_channels.some(x=>!HEX.test(x)))return null;
   for(const cid of j.previous_channels){ids.add(cid);expectedClosed.add(cid)}
  }
  if(j.channel){
   if(!HEX.test(j.channel))return null;
   ids.add(j.channel);
   if(j.state==='PRECHECK_FAILED'){
    const prepared={...j,state:'CHANNEL_PREPARED'};
    if(!(j.reason==='PREPARED_NONCE_RETIRED_NO_OPEN'&&retired(prepared,j.reconciliation))&&
       !(j.reason===j.reconciliation?.reason&&failedOpen.receipt(prepared,j.reconciliation))&&
       !(j.reason===expiredOpen.reason&&expiredOpen.receipt(prepared,j.reconciliation))&&
       !(j.reason===signedExpiry.reason&&signedExpiry.receipt(prepared,j.reconciliation)))return null;
    absent.add(j.channel);
   }else {expectedClosed.add(j.channel);if(spec===1014058&&terminalProof(j,height))proved.add(j.channel)}
  }else if(j.state!=='PRECHECK_FAILED')return null;
 }
 if(!ids.size||(spec!==1014058&&ids.size>1000)||[...absent].some(x=>expectedClosed.has(x)))return null;
 return {ids:[...ids],absent:[...absent],...(spec===1014058?{proved:[...proved]}:{})};
}
function checkKnown(inventory,observations){
 if(!inventory||!Array.isArray(observations)||observations.length!==inventory.ids.length)return null;
 const map=new Map(observations.map(x=>[x.id,x]));
 if(map.size!==observations.length)return null;
 const closed=[], absent=new Set(inventory.absent), proved=new Set(inventory.proved||[]);
 for(const cid of inventory.ids){
  const o=map.get(cid);
  if(!o)return null;
  if(absent.has(cid)){
   if(o.exists!==false||o.pruned===true)return null;
  }else{
   if(o.priorTerminal===true&&proved.has(cid)){closed.push({channel_id:cid,state:{closed:null},verified_terminal:true});continue}
   if(o.exists===false&&o.pruned===true){
    // A runtime-qualified tombstone proves this known previously closed
    // channel cannot be reopened; never infer pruning for expected absent IDs.
    closed.push({channel_id:cid,state:{closed:null},pruned:true});continue;
   }
   if(o.exists!==true||o.owned!==true||o.closed!==true)return null;
   closed.push({channel_id:cid,state:{closed:null}});
  }
 }
 return closed;
}
module.exports={zeroExposure,collect,checkKnown,terminalProof};
