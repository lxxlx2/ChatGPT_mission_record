// One existing Testnet channel only. Read-only by default; explicit --refund-expired
// permits one zero-output expiry recovery, never opening a session.
const fs=require('node:fs');
const path=require('node:path');
const {createRequire}=require('node:module');
const pin='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
const [cli,cid,flag]=process.argv.slice(2);
const hash=/^0x[0-9a-f]{64}$/i;
const d=path.join(process.env.HOME,'.local/share/flop-agent');
const norm=x=>String(x).replace(/[^a-z0-9]/gi,'').toLowerCase();
const has=(o,k)=>o&&Object.prototype.hasOwnProperty.call(o,k);
const raw=x=>{if(!/^(0x[0-9a-f]+|[0-9]+)$/i.test(String(x)))throw Error('BAD_AMOUNT');return BigInt(x)};
const timer=setTimeout(()=>{console.log('TIMEOUT_RECONCILE_NO_RETRY');process.exit(2)},160000);
async function main(){
 if(!hash.test(cid)|| (flag!==undefined&&flag!=='--refund-expired'))throw Error('BAD_INPUT');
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
   return {height,c};
  }
  async function terminal(s){
   if(!has(s.c.state,'closed'))return false;
   let lo=Number(s.c.openedAt),hi=s.height;
   if(!Number.isSafeInteger(lo)||lo<1||lo>hi)throw Error('BAD_OPEN_HEIGHT');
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
  if(await terminal(s))return;
  const c=s.c;
  if(!has(c.state,'open')||c.transcriptRef!==null||raw(c.lockedComputeConsumed)!==0n)throw Error('NOT_ZERO_OUTPUT_OPEN');
  const end=Number(c.openedAt)+Number(c.sla.maxDuration);
  if(!Number.isSafeInteger(end)||s.height<=end){console.log('NOT_EXPIRED',end);return}
  if(flag!=='--refund-expired'){console.log('EXPIRED_REFUND_ELIGIBLE_NOT_SUBMITTED');return}
  const journal=path.join(d,'recovery-'+cid.toLowerCase()+'.json');
  if(fs.existsSync(journal))throw Error('PRIOR_RECOVERY_REQUIRES_RECONCILIATION');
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
  const latest=await snapshot();
  if(await terminal(latest))return;
  if(!has(latest.c.state,'open')||latest.c.transcriptRef!==null||raw(latest.c.lockedComputeConsumed)!==0n||latest.height<=end)throw Error('STATE_CHANGED');
  const tx=api.tx.computeChannel.timeout(cid);
  const nonce=await api.rpc.system.accountNextIndex(pair.address);
  await tx.signAsync(pair,{nonce});
  fs.writeFileSync(journal,JSON.stringify({channel:cid,tx:tx.hash.toHex(),nonce:nonce.toString(),state:'SUBMISSION_UNKNOWN',height:latest.height}),{flag:'wx',mode:0o600});
  console.log('REFUND_SUBMISSION',tx.hash.toHex());
  await new Promise((resolve,reject)=>{
   tx.send(r=>{
    if(r.status.isInvalid||r.status.isDropped||r.status.isUsurped)reject(Error('SUBMISSION_UNCERTAIN'));
    if(!r.status.isFinalized)return;
    console.log('REFUND_FINALIZED_BLOCK',r.status.asFinalized.toHex());
    for(const e of r.events)console.log(e.event.section,e.event.method,JSON.stringify(e.event.data.toJSON()));
    if(r.dispatchError||!r.events.some(e=>norm(e.event.section)==='system'&&norm(e.event.method)==='extrinsicsuccess'))reject(Error('REFUND_EXTRINSIC_FAILED_OR_UNKNOWN'));
    else resolve();
   }).catch(reject);
  });
  await terminal(await snapshot());
 }finally{await api.disconnect()}
}
main().then(()=>{clearTimeout(timer);process.exit(0)}).catch(e=>{clearTimeout(timer);console.log('RECOVERY_STOP',/^[A-Z_]+$/.test(e.message)?e.message:'UNCONFIRMED');process.exit(1)});
