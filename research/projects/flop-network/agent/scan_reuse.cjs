// Reuse only an exhausted canonical snapshot across one exact finalized
// fee-only maintenance remark. Unknown nonce transitions still require a scan.
const {retired}=require('./nonce_fence.cjs');
function bridge(old,j,s,genesis,wallet){
 if(!old||!j||!s||old.genesis!==genesis||old.wallet!==wallet||
    j.genesis!==genesis||j.wallet!==wallet||old.spec!==1014049||s.spec!==old.spec||
    j.state!=='PRECHECK_FAILED'||j.reason!=='PREPARED_NONCE_RETIRED_NO_OPEN'||
    !j.nonce_fence||!j.reconciliation||j.reconciliation.state!=='PREPARED_NONCE_RETIRED'||
    !retired({...j,state:'CHANNEL_PREPARED'},j.reconciliation)||
    old.nonce!==j.before_nonce||s.nonce!==j.reconciliation.nonce_after||
    j.reconciliation.genesis!==genesis||j.reconciliation.wallet!==wallet||
    s.free!==j.reconciliation.free_raw||s.voucher!==j.before_voucher||s.reserved!=='0'||
    !Number.isSafeInteger(j.before_height)||old.height>j.before_height||
    j.before_height>j.nonce_fence.height||j.reconciliation.block>s.height||
    !Array.isArray(old.own)||!Array.isArray(j.previous_channels)||
    old.own.length!==j.previous_channels.length)return false;
 const ids=old.own.map(x=>x.channel_id).sort(),prev=j.previous_channels.slice().sort();
 return new Set(ids).size===ids.length&&ids.every((x,i)=>x===prev[i]&&x!==j.channel);
}
module.exports={bridge};
