// One existing Testnet channel only. Read-only by default; explicit --refund-expired
// permits one zero-output expiry recovery, never opening a session.
const fs=require('node:fs');
const path=require('node:path');
const {createRequire}=require('node:module');
const pin='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
const [cli,cid,flag]=process.argv.slice(2);
const hash=/^0x[0-9a-f]{64}$/i;
const {retrySafe}=require('./refund_retry.cjs');
const directTip=require('./direct_open_tip.cjs');
const ERA=512;
const d=path.join(process.env.HOME,'.local/share/flop-agent');
const norm=x=>String(x).replace(/[^a-z0-9]/gi,'').toLowerCase();
const has=(o,k)=>o&&Object.prototype.hasOwnProperty.call(o,k);
const raw=x=>{if(!/^(0x[0-9a-f]+|[0-9]+)$/i.test(String(x)))throw Error('BAD_AMOUNT');return BigInt(x)};
const timer=setTimeout(()=>{console.log('TIMEOUT_RECONCILE_NO_RETRY');process.exit(2)},160000);
async function main(){
 if(!hash.test(cid)|| (flag!==undefined&&!['--refund-expired','--retry-expired-same-nonce'].includes(flag)))throw Error('BAD_INPUT');
 const req=createRequire(fs.realpathSync(cli));
 const sdk=createRequire(req.resolve('@flop-labs/sdk'));
 const lib=sdk('@polkadot/api');
 const {ApiPromise,WsProvider}=lib;
 const api=await ApiPromise.create({provider:new WsProvider('wss://testnet.flop.network'),noInitWarn:true});
 try{
  if(api.genesisHash.toHex()!==pin)throw Error('GENESIS_MISMATCH');
  const identity=JSON.parse(fs.readFileSync(path.join(d,'agent-identity.json'),'utf8'));
  const acct=x=>api.createType('AccountId',x).toHex();
  if(identity.purpose!=='FLOP_TESTNET_ONLY')throw Error('WRONG_IDENTITY');
  async function snapshot(){
   const head=await api.rpc.chain.getFinalizedHead();
   const height=(await api.rpc.chain.getHeader(head)).number.toNumber();
   const at=await api.at(head);
   const e=await at.query.computeChannel.channels(cid);
   if(!e.isSome)throw Error('CHANNEL_NOT_FOUND');
   const c=e.unwrap().toJSON();
   if(acct(c.agent)!==acct(identity.address))throw Error('WRONG_WALLET');
   const a=await at.query.system.account(identity.address);
   console.log(JSON.stringify({height,channel:cid,state:c.state,openedAt:c.openedAt,sla:c.sla,transcript:c.transcriptRef,lockedComputeConsumed:c.lockedComputeConsumed,escrow_raw:raw(c.escrow).toString(),free_raw:a.data.free.toString(),reserved_raw:a.data.reserved.toString()}));
   return {height,c,head:head.toHex()};
  }
  async function terminal(s){
   if(!has(s.c.state,'closed'))return false;
   let lo=Number(s.c.openedAt),hi=s.height;
   if(!Number.isSafeInteger(lo)||lo<1||lo>hi)throw Error('BAD_OPEN_HEIGHT');
   const latest=await api.at(await api.rpc.chain.getBlockHash(s.height));
   if(latest.query.computeChannel.channelClosedAt){
    const marker=await latest.query.computeChannel.channelClosedAt(cid);
    if(marker.isSome){
     const n=Number(marker.unwrap().toString());
     if(!Number.isSafeInteger(n)||n<lo||n>hi)throw Error('BAD_CLOSE_HEIGHT');
     lo=n;
    }
   }
   while(lo<hi){
    const mid=Math.floor((lo+hi)/2);
    const a=await api.at(await api.rpc.chain.getBlockHash(mid));
    const e=await a.query.computeChannel.channels(cid);
    if(e.isSome&&has(e.unwrap().toJSON().state,'closed'))hi=mid;else lo=mid+1;
   }
   const h=await api.rpc.chain.getBlockHash(lo);
   const a=await api.at(h), b=await api.rpc.chain.getBlock(h);
   const events=await a.query.system.events();
   const matches=events.filter(e=>e.phase.isApplyExtrinsic&&norm(e.event.section)==='computechannel'&&JSON.stringify(e.event.data.toJSON()).toLowerCase().includes(cid.toLowerCase()));
   const ids=new Set(matches.map(e=>e.phase.asApplyExtrinsic.toNumber()));
   for(const ix of ids){
    const ev=events.filter(e=>e.phase.isApplyExtrinsic&&e.phase.asApplyExtrinsic.toNumber()===ix);
    console.log(JSON.stringify({closed_block:lo,tx:b.block.extrinsics[ix].hash.toHex(),events:ev.map(e=>({section:e.event.section,method:e.event.method,data:e.event.data.toJSON()}))}));
   }
   if(!ids.size)console.log('CLOSED_TERMINAL_EVENT_UNVERIFIED');
   return true;
  }
  const s=await snapshot();
  const journal=path.join(d,'recovery-'+cid.toLowerCase()+'.json');
  const retryJournal=journal+'.retry.json';
  const historyNames=fs.readdirSync(d).filter(n=>n===path.basename(journal)||n===path.basename(retryJournal)||n.startsWith(path.basename(journal)+'.attempt-')&&/^.+\.attempt-\d+\.json$/.test(n));
  const history=historyNames.map(n=>JSON.parse(fs.readFileSync(path.join(d,n),'utf8'))).sort((a,b)=>a.height-b.height);
  let original=null;
  if(fs.existsSync(journal)){
   const j=JSON.parse(fs.readFileSync(journal,'utf8'));
   if(j.channel!==cid||!hash.test(j.tx)||!/^[0-9]+$/.test(j.nonce)||!Number.isSafeInteger(j.height)||j.height<1||j.height>s.height)throw Error('BAD_RECOVERY_JOURNAL');
   original=j;
   const current=await api.at(await api.rpc.chain.getBlockHash(s.height));
   const finalNonce=BigInt((await current.query.system.account(identity.address)).nonce.toString());
   console.log(JSON.stringify({original_tx:j.tx,original_nonce:j.nonce,original_height:j.height,finalized_nonce:finalNonce.toString(),journal_state:j.state,last_status:j.last_status||null}));
   if(finalNonce>BigInt(j.nonce)){
    let lo=j.height,hi=s.height;
    while(lo<hi){
     const mid=Math.floor((lo+hi)/2);
     const a=await api.at(await api.rpc.chain.getBlockHash(mid));
     const n=BigInt((await a.query.system.account(identity.address)).nonce.toString());
     if(n>BigInt(j.nonce))hi=mid;else lo=mid+1;
    }
    const bh=await api.rpc.chain.getBlockHash(lo), b=await api.rpc.chain.getBlock(bh);
    const ix=b.block.extrinsics.findIndex(x=>x.hash.toHex()===j.tx.toLowerCase());
    if(ix>=0){
     const a=await api.at(bh);
     const ev=(await a.query.system.events()).filter(e=>e.phase.isApplyExtrinsic&&e.phase.asApplyExtrinsic.toNumber()===ix);
     console.log(JSON.stringify({original_tx_finalized:true,block:lo,tx:j.tx,events:ev.map(e=>({section:e.event.section,method:e.event.method,data:e.event.data.toJSON()}))}));
    }else console.log('NONCE_ADVANCED_ORIGINAL_TX_NOT_FOUND_AT_NONCE_TRANSITION');
   }else console.log('ORIGINAL_NONCE_NOT_CONSUMED_AT_FINALITY');
   try{
    const pending=await api.rpc.author.pendingExtrinsics();
    console.log('ORIGINAL_TX_IN_CONNECTED_NODE_POOL',pending.some(x=>x.hash.toHex()===j.tx.toLowerCase()));
   }catch{console.log('CONNECTED_NODE_POOL_UNAVAILABLE')}
  }
  if(await terminal(s))return;
  const c=s.c;
  const pending=has(c.state,'pendingAck');
  if((!pending&&!has(c.state,'open'))||c.transcriptRef!==null||raw(c.lockedComputeConsumed)!==0n)throw Error('NOT_ZERO_OUTPUT_OPEN');
  async function expiry(snap){
   if(has(snap.c.state,'pendingAck')){
    const n=Number(snap.c.state.pendingAck.ackDeadline);if(!Number.isSafeInteger(n))throw Error('BAD_ACK_DEADLINE');return n;
   }
   const at=await api.at(await api.rpc.chain.getBlockHash(snap.height));
   let opened=Number(snap.c.openedAt);
   const duration=Number(snap.c.sla.maxDuration);
   if(at.query.computeChannel.channelAuthoredOpenedAt){
    const v=await at.query.computeChannel.channelAuthoredOpenedAt(cid);
    const authored=v.isSome!==undefined?(v.isSome?Number(v.unwrap().toString()):null):Number(v.toString());
    if(authored!==null){
     if(!Number.isSafeInteger(authored)||authored<0||authored>snap.height)throw Error('BAD_AUTHORED_HEIGHT');
     opened=Math.max(opened,authored);
    }
   }
   if(!Number.isSafeInteger(opened)||!Number.isSafeInteger(duration)||duration<=0)throw Error('BAD_EXPIRY');
   return opened+duration;
  }
  const end=await expiry(s);
  if(s.height<=end+16){console.log('NOT_EXPIRED_WITH_MARGIN',end);return}
  if(!flag){console.log('EXPIRED_REFUND_ELIGIBLE_NOT_SUBMITTED');return}
  const retry=flag==='--retry-expired-same-nonce';
  if(retry){
   if(!original)throw Error('ORIGINAL_JOURNAL_REQUIRED');
   if(s.height-original.height<256)throw Error('ORIGINAL_TOO_RECENT');
  }else if(original)throw Error('PRIOR_RECOVERY_REQUIRES_RECONCILIATION');
  const deps=createRequire(sdk.resolve('@polkadot/api'));
  const {Keyring}=deps('@polkadot/keyring');
  const {cryptoWaitReady}=deps('@polkadot/util-crypto');
  await cryptoWaitReady();
  for(const n of ['agent-key.json','agent-password']){
   if(fs.statSync(path.join(d,n)).mode&0o077)throw Error('KEY_PERMISSIONS');
  }
  const pair=new Keyring({type:'sr25519'}).addFromJson(JSON.parse(fs.readFileSync(path.join(d,'agent-key.json'),'utf8')));
  pair.decodePkcs8(fs.readFileSync(path.join(d,'agent-password'),'utf8').trim());
  if(acct(pair.address)!==acct(identity.address))throw Error('SIGNER_MISMATCH');
  const sample=await directTip.sample(api,s.height);
  if(sample.blocks<6)throw Error('RECOVERY_TIP_SAMPLE_UNAVAILABLE');
  const tip=sample.tip;
  const latest=await snapshot();
  if(await terminal(latest))return;
  if(!(pending?has(latest.c.state,'pendingAck'):has(latest.c.state,'open'))||latest.c.transcriptRef!==null||raw(latest.c.lockedComputeConsumed)!==0n||latest.height<=end)throw Error('STATE_CHANGED');
  if(latest.height<=await expiry(latest)+16)throw Error('AUTHORED_EXPIRY_NOT_FINALIZED');
  const tx=pending?api.tx.computeChannel.expireForceOpen(cid):api.tx.computeChannel.timeout(cid);
  const finalAt=await api.at(await api.rpc.chain.getBlockHash(latest.height));
  const finalNonce=(await finalAt.query.system.account(identity.address)).nonce.toString();
  const bestNonce=(await api.query.system.account(identity.address)).nonce.toString();
  const poolNonce=(await api.rpc.system.accountNextIndex(identity.address)).toString();
  if(finalNonce!==bestNonce||bestNonce!==poolNonce)throw Error('NONCE_NOT_SYNCHRONIZED');
  if(retry){
   const pending=await api.rpc.author.pendingExtrinsics();
   if(!retrySafe({history,cid,height:latest.height,nonce:finalNonce,pending:pending.map(x=>x.hash.toHex())}))throw Error('PRIOR_REFUND_NOT_PROVEN_EXPIRED');
  }
  const nonce=retry?original.nonce:finalNonce;
  const spec=api.runtimeVersion.specVersion.toNumber();
  const finalizedSpec=(await api.rpc.state.getRuntimeVersion(await api.rpc.chain.getBlockHash(latest.height))).specVersion.toNumber();
  if(![1014042,1014047,1014049,1014057,1014058].includes(spec)||finalizedSpec!==spec)throw Error('RECOVERY_RUNTIME_REVIEW_REQUIRED');
  if([1014047,1014049,1014057,1014058].includes(spec)){
   const [info,best]=await Promise.all([tx.paymentInfo(identity.address,{nonce,tip}),api.query.system.account(identity.address)]);
   const fee=raw(info.partialFee.toString())+tip;
   if(fee<=0n||best.nonce.toString()!==nonce||api.runtimeVersion.specVersion.toNumber()!==spec||raw(best.data.free.toString())<2n*fee)throw Error('RECOVERY_FEE_RESERVE_UNVERIFIED_OR_INSUFFICIENT');
  }
  const era=api.registry.createType('ExtrinsicEra',{current:latest.height,period:ERA});
  await tx.signAsync(pair,{nonce,blockHash:latest.head,era,tip});
  if(!tx.isSigned||tx.nonce.toString()!==nonce||tx.tip.toString()!==tip.toString()||!tx.era.isMortalEra||Number(tx.era.asMortalEra.period.toString())!==ERA||Number(tx.era.asMortalEra.phase.toString())!==latest.height%ERA)throw Error('RECOVERY_SIGNED_INTENT_MISMATCH');
  const target=retry?journal+'.attempt-'+latest.height+'.json':journal;
  const record={channel:cid,tx:tx.hash.toHex(),nonce,state:'SUBMISSION_UNKNOWN',height:latest.height,era:ERA,era_death:latest.height+ERA,anchor_hash:latest.head,tip_raw:tip.toString(),previous_tx:retry?history.at(-1).tx:null};
  const fd=fs.openSync(target,'wx',0o600);try{fs.writeFileSync(fd,JSON.stringify(record));fs.fsyncSync(fd)}finally{fs.closeSync(fd)}
  console.log(JSON.stringify({refund_tip_raw:tip.toString(),sample_count:sample.count,expiry:record.era_death}));
  console.log('REFUND_SUBMISSION',tx.hash.toHex());
  await new Promise((resolve,reject)=>{
   tx.send(r=>{
    if(r.status.isInvalid||r.status.isDropped||r.status.isUsurped||r.status.isFinalityTimeout){
     console.log('SUBMISSION_TERMINAL_STATUS',r.status.type);
     reject(Error('SUBMISSION_UNCERTAIN'));
     return;
    }
    if(!r.status.isFinalized)return;
    console.log('REFUND_FINALIZED_BLOCK',r.status.asFinalized.toHex());
    for(const e of r.events)console.log(e.event.section,e.event.method,JSON.stringify(e.event.data.toJSON()));
    if(r.dispatchError||!r.events.some(e=>norm(e.event.section)==='system'&&norm(e.event.method)==='extrinsicsuccess'))reject(Error('REFUND_EXTRINSIC_FAILED_OR_UNKNOWN'));
    else resolve();
   }).catch(reject);
  });
  if(!await terminal(await snapshot()))throw Error('FINAL_CHANNEL_NOT_CLOSED');
 }finally{await api.disconnect()}
}
main().then(()=>{clearTimeout(timer);process.exit(0)}).catch(e=>{clearTimeout(timer);console.log('RECOVERY_STOP',/^[A-Z_]+$/.test(e.message)?e.message:'UNCONFIRMED');process.exit(1)});
