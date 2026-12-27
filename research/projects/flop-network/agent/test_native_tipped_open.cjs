'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const {prepareNativeTipped}=require('./native_tipped_open.cjs');
const hash='0x'+'ab'.repeat(32);
function fixture({badHash=false,badState=false,mutate=false}={}){
 let sent=0,checks=0,signs=0; const tx={isSigned:false,hash:{toHex:()=>hash}};
 const opts={tx,sign:async t=>{signs++;t.isSigned=true;return {tx:badHash?'0x'+'cd'.repeat(32):hash,signer:'owner',nonce:'9',era_birth:2000,era_period:128,tip_raw:'200000000000000000'}},
 checkBeforeSend:async(t,e)=>{checks++;assert.equal(e.tx,hash);if(badState)throw Error('STALE');if(mutate)t.hash.toHex=()=> '0x'+'ee'.repeat(32)},
 broadcast:async t=>{sent++;assert.equal(t.hash.toHex(),hash);return {txHash:hash}}};
 return {opts,counts:()=>[signs,checks,sent]};
}
test('records exact prepared hash and native journal fields before one submission',async()=>{const f=fixture();const p=await prepareNativeTipped(f.opts);assert.deepEqual(f.counts(),[1,0,0]);assert.equal(p.txHash,hash);assert.equal(p.accountNonce,9n);assert.equal(p.eraBirth,2000n);assert.equal(p.eraPeriod,128n);assert.equal((await p.send()).txHash,hash);assert.deepEqual(f.counts(),[1,1,1]);await assert.rejects(p.send(),/ONE_BROADCAST/);});
test('mismatched signed hash never submitted',async()=>{const f=fixture({badHash:true});await assert.rejects(prepareNativeTipped(f.opts),/MISMATCH/);assert.deepEqual(f.counts(),[1,0,0]);});
test('changed state and modified signed bytes fail closed',async()=>{for(const opt of [{badState:true},{mutate:true}]){const f=fixture(opt);const p=await prepareNativeTipped(f.opts);await assert.rejects(p.send(),/STALE|BYTES_CHANGED/);assert.deepEqual(f.counts(),[1,1,0]);await assert.rejects(p.send(),/ONE_BROADCAST/)}});
