'use strict';
// Normal Substrate transaction priority tip for the reviewed SDK direct-open
// path. Derive it from successful finalized offer opens, never miner claims.
const OPEN=new Set(['openChannelWithOffer','openChannelWithProfiledOffer']);
const ERA=128;
function isOpen(pallet,method){return pallet==='computeChannel'&&OPEN.has(method)}
function medianTip(rows){
 const tips=rows.filter(x=>x.success===true&&typeof x.tip==='string'&&/^\d+$/.test(x.tip)).map(x=>BigInt(x.tip)).sort((a,b)=>a<b?-1:a>b?1:0);
 return {count:tips.length,positive:tips.filter(x=>x>0n).length,tip:tips.length?tips[Math.floor(tips.length/2)]:0n};
}
function marketTip(rows){
 const m=medianTip(rows);
 const good=rows.filter(x=>x.success===true&&typeof x.tip==='string'&&/^\d+$/.test(x.tip)).map(x=>BigInt(x.tip)).sort((a,b)=>a<b?-1:a>b?1:0);
 // When virtually all observed successful opens pay tips, use the actual
 // upper competitive quote rather than the median that repeatedly arrived late.
 const congested=m.count>0&&m.positive*10>=m.count*9&&m.tip>0n;
 return {...m,median:m.tip,tip:congested?good[Math.floor((good.length-1)*0.9)]:m.tip,percentile:congested?90:50};
}
async function sample(api,height){
 const rows=[];let blocks=0;
 const nums=Array.from({length:12},(_,i)=>height-i).filter(x=>x>0);
 for(let i=0;i<nums.length;i+=4){
  const results=await Promise.allSettled(nums.slice(i,i+4).map(async n=>{
   const hash=await api.rpc.chain.getBlockHash(n);
   const [b,events]=await Promise.all([api.rpc.chain.getBlock(hash),(await api.at(hash)).query.system.events()]);
   const good=new Set(events.filter(e=>e.phase.isApplyExtrinsic&&e.event.section==='system'&&e.event.method==='ExtrinsicSuccess').map(e=>e.phase.asApplyExtrinsic.toNumber()));
   return Array.from(b.block.extrinsics.entries()).filter(([,x])=>x.isSigned&&isOpen(x.method.section,x.method.method)).map(([i,x])=>({tip:x.tip.toString(),success:good.has(i)}));
  }));
  for(const r of results)if(r.status==='fulfilled'){blocks++;rows.push(...r.value)}
 }
 const m=marketTip(rows);
 // Even a quiet network gets a zero tip. Never use a failed sample as proof
 // that a positive price is required.
 return {...m,height,blocks};
}
function safeCause(e){
 for(let x=e,i=0;x&&i<5;x=x.cause,i++){
  if(x.code==='TRANSACTION_UNCONFIRMED')return {code:x.code,status:['Timeout','Invalid','Dropped','Usurped','FinalityTimeout','SubmissionError'].includes(x.status)?x.status:'OTHER'};
  if(x.code==='TRANSACTION_FINALIZED_FAILED')return {code:x.code};
 }
 return undefined;
}
module.exports={isOpen,medianTip,marketTip,sample,safeCause,ERA};
