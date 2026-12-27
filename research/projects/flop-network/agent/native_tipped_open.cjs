'use strict';
// Adapter for SDK 0.19's journaled prepare contract. The caller supplies the
// same verified signing/fee checks as the direct path; the native journal
// receives the hash of the exact signed bytes before any broadcast.
async function prepareNativeTipped({tx,sign,checkBeforeSend,broadcast}){
 const evidence=await sign(tx);
 if(!evidence||!tx.isSigned||typeof evidence.tx!=='string'||evidence.tx!==tx.hash.toHex()||
    !/^0x[0-9a-f]{64}$/i.test(evidence.tx)||!/^\d+$/.test(evidence.nonce)||
    !Number.isSafeInteger(evidence.era_birth)||!Number.isSafeInteger(evidence.era_period)||
    evidence.era_period<=0||typeof evidence.signer!=='string'||!evidence.signer)
   throw Error('LONG_TIPPED_PREPARE_MISMATCH');
 let attempted=false;
 return {txHash:evidence.tx,signer:evidence.signer,accountNonce:BigInt(evidence.nonce),
   eraBirth:BigInt(evidence.era_birth),eraPeriod:BigInt(evidence.era_period),openingEvidence:evidence,
   send:async()=>{
     if(attempted)throw Error('LONG_ONE_BROADCAST_ONLY');
     attempted=true;
     await checkBeforeSend(tx,evidence);
     if(!tx.isSigned||tx.hash.toHex()!==evidence.tx)throw Error('LONG_TIPPED_BYTES_CHANGED');
     return broadcast(tx);
   }};
}
module.exports={prepareNativeTipped};
