'use strict';
// Pure terminal event verification. Never signs, queries, or changes state.
// ForceOpenExpired(channel, miner, refund, failedAcks) differs from
// TimedOutRefunded(channel, refund). Evidence: network#1822 comment 7222749597.
// The escrow account is pinned to the observed Testnet transfer source.
const POT='5EYCAe5givRj4J2LCBnZV53aisbMcviXBWiWV2kCMrLbGkVw';
const raw=x=>{if(!/^(0x[0-9a-f]+|[0-9]+)$/i.test(String(x)))throw Error('REFUND_BAD_AMOUNT');return BigInt(x)};
const norm=x=>String(x).toLowerCase();
function verifyRefund({type,terminal,events,channel,wallet,miner,escrow,budget,zeroOutput,issued,acct}){
 if(!Array.isArray(terminal)||norm(terminal[0])!==norm(channel))throw Error('REFUND_CHANNEL_MISMATCH');
 let amount;
 if(type==='forceopenexpired'){
  if(terminal.length!==4||acct(terminal[1])!==acct(miner))throw Error('REFUND_FORCE_EVENT_MISMATCH');
  amount=raw(terminal[2]);
 }else if(type==='timedoutrefunded'){
  if(terminal.length!==2)throw Error('REFUND_TIMEOUT_EVENT_MISMATCH');
  amount=raw(terminal[1]);
 }else throw Error('REFUND_EVENT_UNKNOWN');
 if(zeroOutput!==true||issued!==0n||amount<=0n||amount!==raw(escrow)||amount>raw(budget))throw Error('REFUND_AMOUNT_OR_OUTPUT_MISMATCH');
 const transfers=events.filter(x=>norm(x.section)==='balances'&&norm(x.method)==='transfer'&&x.data.length===3&&acct(x.data[0])===acct(POT)&&acct(x.data[1])===acct(wallet)&&raw(x.data[2])===amount);
 if(transfers.length!==1)throw Error('REFUND_TRANSFER_UNVERIFIED');
 return amount;
}
module.exports={verifyRefund,POT};
