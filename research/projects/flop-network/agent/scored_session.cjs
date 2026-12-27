// Existing encrypted Testnet identity only. Read-only inspection or one bounded
// SDK force session. onPrepared persists public intent before broadcast.
const fs=require('node:fs'), path=require('node:path'), crypto=require('node:crypto');
const {createRequire}=require('node:module');
const {verifyRefund}=require('./scored_refund.cjs');
const fence=require('./nonce_fence.cjs');
const {bridge}=require('./scan_reuse.cjs');
const walletInventory=require('./wallet_inventory.cjs');
const sdkFeeGuard=require('./sdk_fee_guard.cjs');
const rpcFreshness=require('./rpc_freshness.cjs');
const openingFee=require('./opening_fee.cjs');
const failedOpen=require('./failed_open.cjs');
const expiredOpen=require('./expired_open.cjs');
const directTip=require('./direct_open_tip.cjs');
const signedExpiry=require('./signed_open_expiry.cjs');
const {peerEvent,chooseSignedCandidate,nativeMinimumBlocks}=require('./peer_tape.cjs');
const [cli,mode,filename,reconcileReport,retryMinimum]=process.argv.slice(2);
const retryFence=['retry-prepared','retry-prepared-check'].includes(mode);
const maintenance=retryFence||['retire-prepared','retire-prepared-check'].includes(mode);
let maintenanceStage='CONNECT';
let runStage='CONNECT';
const d=path.join(process.env.HOME,'.local/share/flop-agent');
const GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
const ASSET='0x9eeb574d95c5fec6786b691f65a4b78ca519c5241883113a15418f44f7f076ee';
const HEX=/^0x[0-9a-f]{64}$/i;
const norm=s=>String(s).replace(/[^a-z0-9]/gi,'').toLowerCase();
const has=(o,k)=>o&&Object.prototype.hasOwnProperty.call(o,k);
const raw=x=>{if(!/^(0x[0-9a-f]+|[0-9]+)$/i.test(String(x)))throw Error('BAD_AMOUNT');return BigInt(x)};
const hex=x=>typeof x==='string'?x:(x&&'0x'+Buffer.from(x).toString('hex'));
let rpcReports=null;
const out=o=>console.log(JSON.stringify(rpcReports&&Object.hasOwn(o,'ok')?{...o,rpc_selection:rpcReports}:o,(_,v)=>typeof v==='bigint'?v.toString():v));
const cliReq=createRequire(fs.realpathSync(cli));
const sdk19=path.join(d,'runtime-1014058-sdk019','package.json');
const req=fs.existsSync(path.join(d,'runtime-1014058-sdk019','node_modules','@flop-labs','sdk','package.json'))?createRequire(sdk19):cliReq;
const sdkreq=createRequire(req.resolve('@flop-labs/sdk'));
const sdk=req('@flop-labs/sdk');
const sdkDist=path.resolve(path.dirname(req.resolve('@flop-labs/sdk')),'..');
const SIGNED_FEEDS=['https://mailbox.testnet.flop.network','https://flopmesh.com'];
const bytes32=x=>{const s='0x'+String(x).replace(/^0x/,'');if(!HEX.test(s))throw Error('SIGNED_PROOF_FIELDS');return Buffer.from(s.slice(2),'hex')};
async function selectOffer(api,j,ready,{only=null,full=false,minTurns=1,minBlocks=0n,preferLong=false,minRemaining=12n}={}){
 const spec=api.runtimeVersion.specVersion.toNumber();
 if(![1014057,1014058].includes(spec)||!feeSdk(spec,sdkVersion())||api.genesisHash.toHex()!==GENESIS)throw Error('SIGNED_OFFER_RUNTIME');
 const capacity=await sdk.computeChannel.readMinerCapacity(api,j.miner);
 if(capacity?.fits!==true)throw Error(capacity?.fits===false?'SIGNED_MINER_CAPACITY_UNAVAILABLE':'SIGNED_MINER_CAPACITY_UNVERIFIED');
 const {proof,challenge}=ready, w=proof.model_identity;
 const admission=require(path.join(sdkDist,'miner-admission.js'));
 const modelHash=bytes32(w.model_hash),enclave=bytes32(proof.enclave_key);
 const identity={requestedSlug:w.requested_slug,registryModel:w.registry_model,registryVersion:w.registry_version,
   backendModelName:w.backend_model_name,modelHash,precision:w.precision,measuredRoot:bytes32(w.measured_root),decodePolicyHash:bytes32(w.decode_policy_hash)};
 await cryptoWaitReady();
 if(!admission.verifySessionInfoProof(proof,{challenge,genesisHash:bytes32(GENESIS),account:decodeAddress(j.miner),
   enclaveKey:enclave,modelIdentityHash:admission.modelIdentityHash(identity)}))throw Error('SIGNED_READINESS_UNVERIFIED');
 const queries=await Promise.allSettled((only?[only]:SIGNED_FEEDS).map(indexerUrl=>sdk.listDirectSessionOffers({api,indexerUrl,
   miner:j.miner,modelHash,precision:w.precision,maxFlop:raw(j.budget_raw)})));
 const candidates=[];
 for(const q of queries){
  if(q.status!=='fulfilled')continue;
  const eligible=q.value.offers.filter(({offer:o})=>!o.forward&&hex(o.enclaveKey)===hex(enclave)
   &&o.capacityHint>0&&(minTurns===1||o.maxTurns>=minTurns)&&(minBlocks===0n||o.maxDuration>=minBlocks)&&o.expiry>q.value.finalizedBlock+minRemaining&&o.minEscrow<=raw(j.budget_raw));
  for(const top of eligible)candidates.push({top,indexer:q.value.indexerUrl});
 }
 // A valid one-turn quote on the first indexer must not hide a fitting
 // multi-turn signed quote on the other approved indexer.
 let nativeBlocks=null;
 try{nativeBlocks=nativeMinimumBlocks(api.consts.babe.expectedBlockTime.toString())}catch{}
 candidates.sort((a,b)=>a.top.offer.minEscrow<b.top.offer.minEscrow?-1:a.top.offer.minEscrow>b.top.offer.minEscrow?1:0);
 const chosen=chooseSignedCandidate(candidates,preferLong&&nativeBlocks!==null,nativeBlocks??120n);
 if(chosen){
   const {top,indexer}=chosen;
   const terms={indexer,signature:hex(top.minerSignature),nonce:String(top.offer.nonce),
     expiry:String(top.offer.expiry),enclave:hex(enclave),model_hash:hex(modelHash),precision:w.precision,max_turns:top.offer.maxTurns,max_duration:String(top.offer.maxDuration),minimum_escrow_raw:String(top.offer.minEscrow),native_window_ready:nativeBlocks!==null&&top.offer.maxTurns>=2&&top.offer.maxDuration>=nativeBlocks};
   return full?{terms,offer:top}:terms;
 }
 throw Error('SIGNED_OFFER_NOT_READY');
}

function sdkVersion(){
 let dir=path.dirname(fs.realpathSync(req.resolve('@flop-labs/sdk')));
 for(;;){
  const manifest=path.join(dir,'package.json');
  if(fs.existsSync(manifest)){
   const p=JSON.parse(fs.readFileSync(manifest,'utf8'));
   if(p.name==='@flop-labs/sdk')return p.version;
  }
  const parent=path.dirname(dir);if(parent===dir)break;dir=parent;
 }
 return null;
}
// Exact released pairs, not an open-ended range. Old journal reconciliation
// remains restricted to its original 1014047 / SDK 0.15.0 proof.
const reviewedSpec=spec=>[1014042,1014047,1014049,1014057,1014058].includes(spec);
const feeAware=spec=>[1014047,1014049,1014057,1014058].includes(spec);
const multiplierRuntime=spec=>[1014049,1014057,1014058].includes(spec);
const currentSdk=version=>['0.18.0','0.19.0'].includes(version);
const feeSdk=(spec,version)=>spec===1014058?currentSdk(version):spec===1014057?['0.17.2','0.18.0'].includes(version):spec===1014049?version==='0.16.0':
 spec===1014047&&['0.15.0','0.16.0'].includes(version);
const {ApiPromise,WsProvider,HttpProvider}=sdkreq('@polkadot/api');
const deps=createRequire(sdkreq.resolve('@polkadot/api'));
const {Keyring}=deps('@polkadot/keyring');
const {cryptoWaitReady,decodeAddress}=deps('@polkadot/util-crypto');
function save(j){
 j.phase_at_epoch=Date.now()/1000;
 const tmp=filename+'.tmp';
 fs.writeFileSync(tmp,JSON.stringify(j),{mode:0o600});
 fs.renameSync(tmp,filename);
}
async function checkRoute(j,acct,id){
  // Same reviewed endpoint/account catalog used by Python discovery. Remote
  // directory data alone cannot authorize any new signed destination.
  const reviewed=JSON.parse(fs.readFileSync(path.join(__dirname,'miner_catalog.json'),'utf8'));
  const candidate=reviewed.find(x=>x.endpoint===j.endpoint&&x.miner===j.miner&&(x.models||[x.model]).includes(j.model));
  if(!candidate||acct(j.miner)===acct(id.address))throw Error('ENDPOINT_NOT_REVIEWED');
  if(candidate.direct_force===true){
   const age=Date.now()-Date.parse(candidate.reviewed_at);
   if((!Number.isFinite(age)||age<0||age>=72*3600*1000)&&j.live_terms!==true)throw Error('DIRECT_TERMS_EXPIRED');
  }
  const floor=BigInt(candidate.floor_flop.split('.')[0])*1000000000000000000n+
   BigInt((candidate.floor_flop.split('.')[1]||'').padEnd(18,'0'));
  if(j.lowest_live_escrow===true){
   if(j.quote_verified!==true||j.live_minimum!==true||j.live_terms!==true||
      raw(j.minimum_raw)<=0n||raw(j.budget_raw)<raw(j.minimum_raw))throw Error('LIVE_MINIMUM_NOT_VERIFIED');
  }else if(raw(j.budget_raw)<floor||raw(j.budget_raw)<raw(j.minimum_raw))throw Error('MINIMUM_ESCROW');
  if(raw(j.budget_raw)>3500000000000000000n&&(
    j.high_budget_verified!==true||j.quote_verified!==true||j.live_minimum!==true||j.live_terms!==true))throw Error('HIGH_BUDGET_NOT_VERIFIED');
  const dns=require('node:dns').promises;
  const host=new URL(j.endpoint).hostname;
  const ips=await dns.lookup(host,{all:true});
  // The catalog only uses operator-published IPv4 endpoints. Refuse local,
  // reserved and IPv6 addresses rather than trusting any directory redirect.
  if(!ips.length||ips.some(({address:a,family})=>{
   if(family!==4)return true;
   const [x,y,z]=a.split('.').map(Number);
   return x===0||x===10||x===127||x>=224||x===169&&y===254||x===172&&y>=16&&y<=31||
    x===192&&(y===168||y===0||y===2)||x===100&&y>=64&&y<=127||x===198&&(y===18||y===19||y===51&&z===100)||x===203&&y===0&&z===113;
  }))throw Error('ENDPOINT_NONPUBLIC_DNS');
  const challenge=crypto.randomBytes(32);
  const proof=await fetch(j.endpoint+'/session/info-proof',{method:'POST',redirect:'error',headers:{'Content-Type':'application/json'},body:JSON.stringify({challenge:challenge.toString('hex'),version:2}),signal:AbortSignal.timeout(12000)}).then(r=>{if(!r.ok)throw Error('PROOF_HTTP');return r.json()});
  if(proof.ready!==true||('0x'+String(proof.genesis_hash).replace(/^0x/,'')).toLowerCase()!==GENESIS||('0x'+String(proof.account_id).replace(/^0x/,'')).toLowerCase()!==acct(j.miner).toLowerCase()||proof.model_identity?.requested_slug!==j.model||!HEX.test('0x'+String(proof.model_identity?.model_hash).replace(/^0x/,'')))throw Error('PROOF_IDENTITY_OR_MODEL');
  return {proof,challenge};
}
async function main(){
 if(mode==='probe'||mode==='offer-probe'){
  const id=JSON.parse(fs.readFileSync(path.join(d,'agent-identity.json'),'utf8'));
  if(id.purpose!=='FLOP_TESTNET_ONLY')throw Error('IDENTITY');
  const acct=x=>'0x'+Buffer.from(decodeAddress(x)).toString('hex');
   const candidates=JSON.parse(filename);
   if(!Array.isArray(candidates)||candidates.length>6)throw Error('PROBE_LIMIT');
   // Public anonymous proof only, no keystore, signer, channel or transaction.
   const offerApi=mode==='offer-probe'?(await rpcFreshness.selectReadOnly({ApiPromise,WsProvider,HttpProvider,
    preferred:process.env.FLOP_READ_RPC,observe:async a=>{
     if(a.genesisHash.toHex()!==GENESIS||![1014057,1014058].includes(a.runtimeVersion.specVersion.toNumber())||!feeSdk(a.runtimeVersion.specVersion.toNumber(),sdkVersion()))throw Error('RPC_NETWORK_OR_RUNTIME');
     const head=await a.rpc.chain.getFinalizedHead(),at=await a.at(head);
     const height=(await a.rpc.chain.getHeader(head)).number.toNumber();
     return rpcFreshness.sample(a,{head:head.toHex(),height,at});
    }})).api:null;
   try{
    const results=await Promise.all(candidates.map(async j=>{
     try{const proof=await checkRoute(j,acct,id);const offer=offerApi?await selectOffer(offerApi,j,proof,{preferLong:offerApi.runtimeVersion.specVersion.toNumber()===1014058&&j.prefer_long===true}):null;
      return {miner:j.miner,endpoint:j.endpoint,model:j.model,ok:true,...(offer?{signed_offer:offer}:{})}}
     catch(e){return {miner:j.miner,endpoint:j.endpoint,model:j.model,ok:false,code:/^[A-Z_]+$/.test(e.message)?e.message:'PROBE_UNAVAILABLE'}}
    }));
    out({ok:true,results});return;
   }finally{if(offerApi)await offerApi.disconnect()}

 }
 const connect=()=> (mode==='run'||maintenance)?sdk.connectFlopApi('wss://testnet.flop.network',undefined,{expectedGenesisHash:GENESIS}):ApiPromise.create({provider:new WsProvider('wss://testnet.flop.network'),noInitWarn:true});
 // Choose only before wallet operations; never replay a write.
 const healthMode=maintenance||['run','inspect','inspect-fresh','audit-opening','balance','balance-window','channels','wallet-fast-check','peer-tape','reconcile-unfunded','reconcile-unfunded-v2'].includes(mode);
 let selected;
 if(healthMode){
  const min=(mode==='inspect-fresh'?reconcileReport:retryFence?retryMinimum:'0');
  if(!/^\d+$/.test(min||'')||!Number.isSafeInteger(Number(min)))throw Error('MINIMUM_HEIGHT_REQUIRED');
  const observe=async a=>{
    if(a.genesisHash.toHex()!==GENESIS||!reviewedSpec(a.runtimeVersion.specVersion.toNumber()))throw Error('NETWORK_OR_RUNTIME');
    const head=await a.rpc.chain.getFinalizedHead(),at=await a.at(head);
    const height=(await a.rpc.chain.getHeader(head)).number.toNumber();
    return rpcFreshness.sample(a,{head:head.toHex(),height,at},Number(min));
  };
  selected=(mode==='run'||maintenance)
   ? await rpcFreshness.selectHealthy({connect,close:async a=>{await a.disconnect()},wait:ms=>new Promise(resolve=>setTimeout(resolve,ms)),observe})
   : await rpcFreshness.selectReadOnly({ApiPromise,WsProvider,HttpProvider,observe,preferred:process.env.FLOP_READ_RPC,
       allowStaleTerminal:mode==='inspect'});
  rpcReports=selected.reports;
 }
 const api=selected?selected.api:await connect();
 try{
  if(maintenance)maintenanceStage='IDENTITY';
  if(mode==='run')runStage='IDENTITY';
  const liveSpec=api.runtimeVersion.specVersion.toNumber();
  if(api.genesisHash.toHex()!==GENESIS||!reviewedSpec(liveSpec))throw Error('NETWORK_OR_RUNTIME');
  if(mode==='run'&&feeAware(liveSpec)&&!feeSdk(liveSpec,sdkVersion()))throw Error('SDK_VERSION_REQUIRED');
  const id=JSON.parse(fs.readFileSync(path.join(d,'agent-identity.json'),'utf8'));
  if(id.purpose!=='FLOP_TESTNET_ONLY')throw Error('IDENTITY');
  const acct=x=>api.createType('AccountId',x).toHex();
  async function snap(){
   const head=await api.rpc.chain.getFinalizedHead(), at=await api.at(head);
   const height=(await api.rpc.chain.getHeader(head)).number.toNumber();
   const spec=(await api.rpc.state.getRuntimeVersion(head)).specVersion.toNumber();
   if(!reviewedSpec(spec)||(mode==='run'&&spec!==liveSpec))throw Error('FINALIZED_RUNTIME_UNVERIFIED');
   const cfg=(await at.query.retainedBootstrap.configuration()).toJSON();
   if(cfg?.deployment?.instruments?.[0]?.toLowerCase()!==ASSET)throw Error('AGENT_ASSET_NOT_VERIFIED');
   const v=await at.query.assets.account(ASSET,id.address), a=await at.query.system.account(id.address);
   return {at,head:head.toHex(),spec,height,nonce:a.nonce.toString(),free:a.data.free.toString(),reserved:a.data.reserved.toString(),voucher:v.isSome?v.unwrap().balance.toString():'0'};
  }
  if(maintenance)maintenanceStage='FINALIZED_SNAPSHOT';
  if(mode==='run')runStage='FINALIZED_SNAPSHOT';
  let s=await snap();
  async function freshness(snapshot,minHeight=0){
   try{return await rpcFreshness.sample(api,snapshot,minHeight)}
   catch(e){return {code:'RPC_FRESHNESS_UNVERIFIED',height:snapshot.height}}
  }
  async function requireFresh(snapshot,minHeight=0){
   const f=await freshness(snapshot,minHeight);
   if(f.code!=='RPC_FRESHNESS_READY')throw Error(f.code);
   return f;
  }
  if(mode==='inspect-fresh'){
   if(!/^\d+$/.test(reconcileReport||'')||!Number.isSafeInteger(Number(reconcileReport)))throw Error('MINIMUM_HEIGHT_REQUIRED');
   const health=await freshness(s,Number(reconcileReport));
   out({ok:health.code==='RPC_FRESHNESS_READY',mode:'READ_ONLY_RPC_HEALTH',...health});
   if(health.code!=='RPC_FRESHNESS_READY')return;
  }
  const terminalOnly=mode==='inspect'&&selected?.observation.code==='RPC_FINALITY_STALE';
  if(healthMode&&!terminalOnly)await requireFresh(s,selected.observation.height);
  if(mode==='peer-tape'){
   // Narrow finalized sample; no indexer trust and no signing. Peers are
   // advisory and cannot add operators to the reviewed endpoint catalog.
   const peers=new Map();
   const reviewed=new Set(JSON.parse(fs.readFileSync(path.join(__dirname,'miner_catalog.json'),'utf8')).map(x=>acct(x.miner)));
   const minerAsset='0xc0c7530b3840cb2e29ac8714fda06d6c1f353bcc20e2dbb156693c772bb4ad14';
   let settlements=0;
   const heights=[...new Set([...Array.from({length:12},(_,i)=>s.height-i),...Array.from({length:24},(_,i)=>s.height-20-i*20)])].filter(x=>x>0);
   const batches=[];
   for(let i=0;i<heights.length;i+=6){batches.push(...await Promise.allSettled(heights.slice(i,i+6).map(async height=>{
    const hash=await api.rpc.chain.getBlockHash(height),at=await api.at(hash);
    return at.query.system.events();
   })));}
   const matches=[];
   for(const batch of batches){
    if(batch.status!=='fulfilled')continue;
    const grouped=new Map();
    for(const {phase,event} of batch.value){
     if(!phase.isApplyExtrinsic)continue;
     const idx=phase.asApplyExtrinsic.toNumber();
     if(!grouped.has(idx))grouped.set(idx,[]);
     grouped.get(idx).push(event);
    }
    for(const events of grouped.values()){
     const receipt=peerEvent(events,{agentAsset:ASSET,minerAsset,raw,acct,reviewed});
     if(!receipt)continue;
     settlements++;
     if(receipt.match)matches.push(receipt.match);
    }
   }
   const seenChannels=new Set();
   for(let i=0;i<Math.min(144,matches.length);i+=18){
    const batch=matches.slice(i,Math.min(i+18,144));
    const cs=await s.at.query.computeChannel.channels.multi(batch.map(x=>x[0]));
    cs.forEach((c,k)=>{
     const cid=batch[k][0].toString();
     if(seenChannels.has(cid)||c.isNone||acct(c.unwrap().agent)!==batch[k][1]||batch[k][1]===acct(id.address)||acct(c.unwrap().miner)!==batch[k][3])return;
     seenChannels.add(cid);
     const miner=c.unwrap().miner.toString();
     const ch=c.unwrap();
     const item=peers.get(miner)||{miner,settlements:0,voucher_raw:0n,successful_escrows:[]};
     item.settlements++;item.voucher_raw+=batch[k][2];
     // Finalized successful escrow is an advisory affordability signal for the
     // exact same model and precision, not a new fixed scoring target.
     if(HEX.test(ch.modelHash.toHex())&&Number.isSafeInteger(ch.precision.index)&&raw(ch.escrow)>0n)
      item.successful_escrows.push({channel:batch[k][0].toString(),model_hash:ch.modelHash.toHex(),precision:ch.precision.index,escrow_raw:ch.escrow.toString(),voucher_raw:batch[k][2].toString(),peer_agent:batch[k][1]});
     peers.set(miner,item);
    });
   }
   out({ok:true,height:s.height,requested_blocks:heights.length,readable_blocks:batches.filter(x=>x.status==='fulfilled').length,settlements,peers:[...peers.values()]});return;
  }
  async function sdkMultiplier(snapshot){
   if(!multiplierRuntime(liveSpec)||snapshot.spec!==liveSpec||!feeSdk(liveSpec,sdkVersion()))return {sdk_fee_gate:'UNVERIFIED'};
   const q=api.query.transactionPayment?.nextFeeMultiplier,fq=snapshot.at.query.transactionPayment?.nextFeeMultiplier;
   if(typeof q!=='function'||typeof fq!=='function')return {sdk_fee_gate:'UNVERIFIED'};
   try{
    const [a,b]=await Promise.all([q(),fq()]);
    if(api.runtimeVersion.specVersion.toNumber()!==liveSpec)return {sdk_fee_gate:'UNVERIFIED'};
    return sdkFeeGuard.feeGate(a.toString(),b.toString());
   }catch(e){return {sdk_fee_gate:'UNVERIFIED'}}
  }
  async function walletExposure(snapshot){
   if(snapshot.spec!==liveSpec||!multiplierRuntime(liveSpec)||!feeSdk(liveSpec,sdkVersion()))throw Error('WALLET_FAST_RUNTIME');
   const finalQuery=snapshot.at.query.computeChannel.activeReservationCount;
   const bestQuery=api.query.computeChannel.activeReservationCount;
   if(typeof finalQuery!=='function'||typeof bestQuery!=='function')throw Error('WALLET_COUNTER_UNAVAILABLE');
   const [fc,bc,best,pool]=await Promise.all([finalQuery(id.address),bestQuery(id.address),
      api.query.system.account(id.address),api.rpc.system.accountNextIndex(id.address)]);
   // No coercion of missing/Option None into zero. Require the actual codec.
   const count=x=>{const v=x.toString();if(!/^\d+$/.test(v))throw Error('WALLET_COUNTER_SCHEMA');return v};
   return {spec:snapshot.spec,liveSpec:api.runtimeVersion.specVersion.toNumber(),nonce:snapshot.nonce,
       bestNonce:best.nonce.toString(),poolNonce:pool.toString(),reserved:snapshot.reserved,
       bestReserved:best.data.reserved.toString(),finalCount:count(fc),bestCount:count(bc)};
  }
  async function fastInventory(snapshot,ignoreFile=null){
   const exposure=await walletExposure(snapshot);
   if(!walletInventory.zeroExposure(exposure))return {ok:false,code:'WALLET_EXPOSURE_NOT_ZERO',...exposure};
   const folder=path.join(d,'scored-sessions');
   const rows=fs.readdirSync(folder).filter(x=>/^attempt-.*\.json$/.test(x))
    .filter(x=>!ignoreFile||path.resolve(folder,x)!==path.resolve(ignoreFile))
    .map(x=>JSON.parse(fs.readFileSync(path.join(folder,x),'utf8')));
   const inventory=walletInventory.collect(rows,id.address,GENESIS,{spec:snapshot.spec,height:snapshot.height});
   if(!inventory)return {ok:false,code:'WALLET_JOURNAL_UNVERIFIED',...exposure};
   // Independently finalized terminal receipts are immutable closed-channel
   // evidence on this reviewed runtime. Verify only unresolved historical
   // references/absent intents; always re-read the live wallet reservation
   // counters and nonce fence before any new payment.
   const proved=new Set(inventory.proved||[]);
   const observations=[...proved].map(id=>({id,priorTerminal:true}));
   const remaining=inventory.ids.filter(id=>!proved.has(id));
   for(let i=0;i<remaining.length;i+=24){
    const ids=remaining.slice(i,i+24);
    const entries=await snapshot.at.query.computeChannel.channels.multi(ids);
    if(entries.length!==ids.length)throw Error('WALLET_CHANNEL_QUERY_SCHEMA');
    const missing=ids.filter((_,k)=>!entries[k].isSome);
    const marks=new Map();
    if(missing.length&&snapshot.spec===1014058){
     const tombstone=snapshot.at.query.computeChannel.usedChannelIds;
     if(typeof tombstone?.multi!=='function')throw Error('WALLET_TOMBSTONE_QUERY_SCHEMA');
     const result=await tombstone.multi(missing);
     if(result.length!==missing.length)throw Error('WALLET_TOMBSTONE_QUERY_SCHEMA');
     missing.forEach((id,k)=>marks.set(id,result[k].isSome===true));
    }
    for(let k=0;k<ids.length;k++){
     const e=entries[k],cid=ids[k];
     if(!e.isSome){observations.push({id:cid,exists:false,pruned:marks.get(cid)===true});continue;}
     const ch=e.unwrap().toJSON();
     observations.push({id:cid,exists:true,owned:acct(ch.agent)===acct(id.address),closed:has(ch.state,'closed')});
    }
   }
   const closed=walletInventory.checkKnown(inventory,observations);
   if(!closed)return {ok:false,code:'WALLET_KNOWN_CHANNEL_UNVERIFIED',...exposure};
   const fresh=await snap(),again=await walletExposure(fresh);
   if(!walletInventory.zeroExposure(again)||fresh.nonce!==snapshot.nonce||
      fresh.voucher!==snapshot.voucher||fresh.free!==snapshot.free)
    return {ok:false,code:'WALLET_STATE_CHANGED',...again};
   return {ok:true,scope:'WALLET_RESERVATIONS',complete:true,open_found:false,pages:0,scanned:closed.length,
       count:closed.length,height:fresh.height,nonce:fresh.nonce,snapshot:fresh.head,resumed:false,
       reservation_count:again.finalCount,known_absent:inventory.absent.length,channels:closed};
  }
  if(mode==='wallet-fast-check'||mode==='channels'){
   if(mode==='channels'&&filename!==id.address)throw Error('CHANNEL_SCAN_IDENTITY');
   let fast;
   try{fast=await fastInventory(s)}catch(e){fast={ok:false,code:/^WALLET_[A-Z_]+$/.test(e.message)?e.message:'WALLET_FAST_QUERY_UNAVAILABLE'}}
   if(fast.ok||mode==='wallet-fast-check'){out(fast);return}
   // A nonzero wallet counter is real exposure, not a reason to open again.
   if(fast.code==='WALLET_EXPOSURE_NOT_ZERO'&&
      ((/^\d+$/.test(fast.finalCount||'')&&BigInt(fast.finalCount)>0n)||
       (/^\d+$/.test(fast.bestCount||'')&&BigInt(fast.bestCount)>0n))){
    out({ok:true,complete:false,open_found:true,scope:'WALLET_RESERVATIONS',code:'WALLET_ACTIVE_RESERVATIONS',reservation_count:fast.finalCount});return;
   }
   // Unknown schema or incomplete local evidence uses the old full scan.
   // Only the existing locked scheduler calls this mode. Store a private
   // local checkpoint, bound to wallet, chain, runtime, finalized hash and nonce.
   // Never combine pages from different storage snapshots.
   const checkpoint=path.join(d,'channel-scan-checkpoint-v1.json');
   const size=256, started=Date.now(), maxAge=7200000;
   let scan={version:1,genesis:GENESIS,wallet:id.address,head:s.head,height:s.height,spec:s.spec,
             nonce:s.nonce,created:started,cursor:null,pages:0,scanned:0,own:[]};
   let resumed=false, store=s.at.query.computeChannel.channels;
   function persist(){
    const tmp=checkpoint+'.tmp';
    fs.writeFileSync(tmp,JSON.stringify(scan),{mode:0o600});
    fs.renameSync(tmp,checkpoint);
   }
   function discard(){if(fs.existsSync(checkpoint))fs.unlinkSync(checkpoint);}
   const report=(extra={})=>({pages:scan.pages,scanned:scan.scanned,count:scan.own.length,
       height:scan.height,nonce:scan.nonce,resumed,snapshot:scan.head,...extra});
   try{
    if(fs.existsSync(checkpoint)){
     let old;
     try{old=JSON.parse(fs.readFileSync(checkpoint,'utf8'));}catch(e){old=null}
     const shape=old&&old.version===1&&old.genesis===GENESIS&&old.wallet===id.address&&
       old.spec===s.spec&&HEX.test(old.head||'')&&
       Number.isSafeInteger(old.height)&&old.height>0&&old.height<=s.height&&
       Number.isSafeInteger(old.created)&&started>=old.created&&
       Number.isSafeInteger(old.pages)&&old.pages>=0&&Number.isSafeInteger(old.scanned)&&
       old.scanned>=0&&old.scanned<=old.pages*size&&old.scanned<=10000000&&
       ((old.scanned===0&&old.cursor===null)||(old.scanned>0&&/^0x[0-9a-f]+$/i.test(old.cursor||'')))&&
       Array.isArray(old.own)&&old.own.length<=1000&&old.own.length<=old.scanned&&
       new Set(old.own.map(x=>x.channel_id)).size===old.own.length&&
       old.own.every(x=>HEX.test(x.channel_id||'')&&has(x.state,'closed'));
     // A completed scan plus an exact fee-only nonce transition is sufficient.
     // Reprove the canonical exhausted tail, finalized remark and current state.
     if(shape&&old.nonce!==s.nonce){
      try{
       const folder=path.join(d,'scored-sessions');
       const matches=fs.readdirSync(folder).filter(x=>/^attempt-[0-9]+\.json$/.test(x))
        .map(x=>JSON.parse(fs.readFileSync(path.join(folder,x),'utf8')))
        .filter(j=>bridge(old,j,s,GENESIS,id.address));
       if(matches.length===1){
        const j=matches[0],ev=j.reconciliation,f=j.nonce_fence;
        const oldHash=await api.rpc.chain.getBlockHash(old.height);
        const bh=await api.rpc.chain.getBlockHash(ev.block);
        if(oldHash.toHex()===old.head&&bh.toHex()===ev.block_hash){
         const at=await api.at(oldHash),a=await at.query.system.account(id.address);
         const oldSpec=(await api.rpc.state.getRuntimeVersion(oldHash)).specVersion.toNumber();
         const tail=await at.query.computeChannel.channels.entriesPaged({args:[],pageSize:size,...(old.cursor?{startKey:old.cursor}:{})});
         const b=await api.rpc.chain.getBlock(bh);
         const txs=b.block.extrinsics.filter(tx=>tx.hash.toHex()===f.tx);
         if(a.nonce.toString()===old.nonce&&oldSpec===old.spec&&Array.isArray(tail)&&tail.length===0&&txs.length===1&&
            !fence.signedFields(txs[0],api.registry.createType('Address',acct(id.address)),f.nonce,api.tx.system.remark('0x').method.toHex())){
          const fresh=await snap(),best=await api.query.system.account(id.address),pool=await api.rpc.system.accountNextIndex(id.address);
          let ok=bridge(old,j,fresh,GENESIS,id.address)&&best.nonce.toString()===fresh.nonce&&pool.toString()===fresh.nonce&&
             best.data.free.toString()===fresh.free&&best.data.reserved.toString()==='0'&&
             !(await fresh.at.query.computeChannel.channels(j.channel)).isSome&&
             !(await api.query.computeChannel.channels(j.channel)).isSome;
          if(ok)for(const x of old.own){
           const e=await fresh.at.query.computeChannel.channels(x.channel_id);
           if(!e.isSome||acct(e.unwrap().toJSON().agent)!==acct(id.address)||!has(e.unwrap().toJSON().state,'closed')){ok=false;break}
          }
          if(ok){out({ok:true,complete:true,open_found:false,pages:old.pages+1,scanned:old.scanned,count:old.own.length,
             height:fresh.height,nonce:fresh.nonce,resumed:true,snapshot:old.head,reuse:'FINALIZED_FENCE',channels:old.own});return}
         }
        }
       }
      }catch(e){/* historical state unavailable: fall through to normal scan */}
     }
     const valid=shape&&old.nonce===s.nonce&&started-old.created<=maxAge;
     if(valid){
      // Reprove the saved snapshot against the canonical finalized chain.
      // RPC failure leaves checkpoint intact. Explicit mismatch discards it.
      const hash=(await api.rpc.chain.getBlockHash(old.height)).toHex();
      if(hash===old.head){
       const at=await api.at(old.head);
       const a=await at.query.system.account(id.address);
       const spec=(await api.rpc.state.getRuntimeVersion(old.head)).specVersion.toNumber();
       if(a.nonce.toString()===old.nonce&&spec===old.spec){
        scan=old;store=at.query.computeChannel.channels;resumed=true;
       }else discard();
      }else discard();
     }else discard();
    }
    if(typeof store.entriesPaged!=='function')throw Error('PAGED_QUERY_UNAVAILABLE');
    persist();
    // Limit work per tick, not cumulative pages across the same snapshot.
    // Save only fully validated pages; never advance cursor on a partial decode.
    for(let n=0;;n++){
     if(n>=4096||Date.now()-started>480000){
      persist();out({ok:false,code:'CHANNEL_SCAN_CHECKPOINTED',...report()});return;
     }
     let entries;
     for(let retry=0;retry<2;retry++){
      try{
       entries=await store.entriesPaged({args:[],pageSize:size,...(scan.cursor?{startKey:scan.cursor}:{})});
       break;
      }catch(e){
       if(retry===1||Date.now()-started>420000)throw e;
       await new Promise(r=>setTimeout(r,1500));
      }
     }
     if(!Array.isArray(entries)||entries.length>size)throw Error('CHANNEL_PAGE_SCHEMA');
     if(!entries.length){
      // An empty page proves exhaustion. Recheck current finalized nonce and
      // each wallet channel before returning; run repeats all nonce checks.
      const fresh=await snap();
      if(fresh.nonce!==scan.nonce||fresh.spec!==scan.spec){
       discard();out({ok:false,code:'CHANNEL_SCAN_NONCE_OR_RUNTIME_CHANGED',...report()});return;
      }
      for(const x of scan.own){
       const e=await fresh.at.query.computeChannel.channels(x.channel_id);
       if(!e.isSome||acct(e.unwrap().toJSON().agent)!==acct(id.address)||!has(e.unwrap().toJSON().state,'closed')){
        discard();out({ok:false,code:'CHANNEL_SCAN_FINAL_RECHECK_FAILED',...report()});return;
       }
      }
      // Preserve the cursor at the end of this exact snapshot. If an
      // unsigned fee/preflight rejection leaves the account nonce unchanged,
      // the next locked tick can re-read the empty page and recheck all
      // closures without repeating the map scan. The existing age, canonical
      // hash, wallet, runtime, nonce and fresh recheck gates still apply.
      // A completed flag alone never authorizes payment.
      persist();
      out({ok:true,complete:true,open_found:false,...report({pages:scan.pages+1,height:fresh.height}),channels:scan.own});return;
     }
     let cursor=scan.cursor, own=scan.own.slice(), scanned=scan.scanned;
     for(const [key,value] of entries){
      const next=key.toHex();
      if(cursor&&next<=cursor)throw Error('CHANNEL_PAGE_ORDER');
      cursor=next;scanned++;
      if(!value.isSome)throw Error('CHANNEL_PAGE_MISSING_VALUE');
      const ch=value.unwrap().toJSON();
      if(typeof ch.agent!=='string'||!ch.state||typeof ch.state!=='object')throw Error('CHANNEL_PAGE_STATE');
      if(acct(ch.agent)!==acct(id.address))continue;
      const cid=key.args[0].toHex();
      if(!HEX.test(cid)||own.some(x=>x.channel_id===cid))throw Error('CHANNEL_PAGE_ID');
      own.push({channel_id:cid,state:ch.state});
      if(!has(ch.state,'closed')){
       discard();
       out({ok:true,complete:false,open_found:true,...report({pages:scan.pages+1,scanned,count:own.length}),channels:own});return;
      }
      if(own.length>1000)throw Error('CHANNEL_SCAN_OWN_LIMIT');
     }
     scan={...scan,cursor,own,scanned,pages:scan.pages+1};
     if(scan.pages%16===0)persist();
    }
   }catch(e){
    // Resume from the last fully verified page (at most 15 pages replayed
    // after process death). Preserve prior disk checkpoint if resume failed
    // before the historical snapshot could be independently re-established.
    if(resumed||!fs.existsSync(checkpoint))persist();
    out({ok:false,code:/^[A-Z_]+$/.test(e.message)?e.message:'CHANNEL_SCAN_RPC_ERROR',...report()});
   }
   return;
  }
  if(mode==='balance'||mode==='balance-window'){
   const b={ok:true,height:s.height,voucher_raw:s.voucher,free_raw:s.free,nonce:s.nonce};
   if(mode==='balance-window'){
    // No key loading or signing. The recovery calls are the same read-only
    // paymentInfo estimates used by the exact pre-funding hook below.
    // Opening fee is still unknown: this is a necessary lower bound only.
    try{
     if(filename!==id.address||!feeAware(liveSpec)||s.spec!==liveSpec||!feeSdk(liveSpec,sdkVersion()))throw Error('FEE_WINDOW_IDENTITY_OR_VERSION');
     const dummy='0x'+'00'.repeat(32);
     const [expiry,timeout,best,pool]=await Promise.all([
      api.tx.computeChannel.expireForceOpen(dummy).paymentInfo(id.address),
      api.tx.computeChannel.timeout(dummy).paymentInfo(id.address),
      api.query.system.account(id.address),
      api.rpc.system.accountNextIndex(id.address)
     ]);
     const e=raw(expiry.partialFee.toString()), t=raw(timeout.partialFee.toString());
     const bestFree=raw(best.data.free.toString());
     const ed=raw(api.consts.balances.existentialDeposit.toString());
     const frozen=raw(best.data.frozen.toString());
     const spendFloor=ed>frozen?ed:frozen;
     if(e<=0n||t<=0n||s.reserved!=='0'||best.data.reserved.toString()!=='0'||
        best.nonce.toString()!==s.nonce||pool.toString()!==s.nonce||
        api.runtimeVersion.specVersion.toNumber()!==liveSpec)throw Error('FEE_WINDOW_STATE_UNVERIFIED');
     b.free_raw=(bestFree<raw(s.free)?bestFree:raw(s.free)).toString();
     b.fee_window={ok:true,code:'RECOVERY_FEE_LOWER_BOUND_ONLY',runtime:liveSpec,
        observed_at:new Date().toISOString(),height:s.height,nonce:s.nonce,
        expire_raw:e.toString(),timeout_raw:t.toString(),recovery_raw:(e>t?e:t).toString(),spend_floor_raw:spendFloor.toString(),
         ...(multiplierRuntime(liveSpec)?await sdkMultiplier(s):{})};
    }catch(e){b.fee_window={ok:false,code:/^FEE_WINDOW_[A-Z_]+$/.test(e.message)?e.message:'FEE_WINDOW_QUOTE_UNVERIFIED',observed_at:new Date().toISOString()}}
   }
   out(b);return;
  }
  if(maintenance)maintenanceStage='JOURNAL';
  if(mode==='run')runStage='JOURNAL';
  const j=JSON.parse(fs.readFileSync(filename,'utf8'));
  if(j.wallet!==id.address||j.genesis!==GENESIS)throw Error('JOURNAL_IDENTITY');
  async function absentPreparedEvidence(){
   if(maintenance)maintenanceStage='HISTORICAL_BLOCK';
   const oldHash=await api.rpc.chain.getBlockHash(j.before_height);
   const old=await api.at(oldHash);
   if(maintenance)maintenanceStage='HISTORICAL_AND_CURRENT_STATE';
   const [oldA,oldV,oldC,finC,bestA,bestC,pool,oldVersion]=await Promise.all([
    old.query.system.account(id.address),old.query.assets.account(ASSET,id.address),
    old.query.computeChannel.channels(j.channel),s.at.query.computeChannel.channels(j.channel),
    api.query.system.account(id.address),api.query.computeChannel.channels(j.channel),
    api.rpc.system.accountNextIndex(id.address),api.rpc.state.getRuntimeVersion(oldHash)
   ]);
   if(maintenance)maintenanceStage='PRIOR_CHANNELS';
   let previousClosed=Array.isArray(j.previous_channels)&&j.previous_channels.length<=1000&&
      new Set(j.previous_channels).size===j.previous_channels.length;
   if(previousClosed)for(const cid of j.previous_channels){
    if(!HEX.test(cid)||cid===j.channel){previousClosed=false;break}
    const e=await s.at.query.computeChannel.channels(cid);
    if(!e.isSome||acct(e.unwrap().toJSON().agent)!==acct(id.address)||!has(e.unwrap().toJSON().state,'closed')){previousClosed=false;break}
   }
   return {runtime:liveSpec,now:Date.now()/1000,height:s.height,
    old_runtime:oldVersion.specVersion.toNumber(),old_nonce:oldA.nonce.toString(),
    old_free:oldA.data.free.toString(),old_voucher:oldV.isSome?oldV.unwrap().balance.toString():'0',
    old_reserved:oldA.data.reserved.toString(),old_absent:!oldC.isSome,final_absent:!finC.isSome,
    best_absent:!bestC.isSome,final_nonce:s.nonce,best_nonce:bestA.nonce.toString(),pool_nonce:pool.toString(),
    final_free:s.free,best_free:bestA.data.free.toString(),voucher:s.voucher,
    final_reserved:s.reserved,best_reserved:bestA.data.reserved.toString(),previous_closed:previousClosed};
  }
  if(maintenance){
   // One explicitly requested, same-account-nonce maintenance transaction.
   // No automatic submission in inspect, and no new compute channel here.
   maintenanceStage='GUARD';
   if((['retire-prepared','retry-prepared'].includes(mode)&&reconcileReport!=='CONFIRM_ONE_TESTNET_FEE')||sdkVersion()!=='0.16.0'||s.spec!==liveSpec||
      path.dirname(path.resolve(filename))!==path.join(d,'scored-sessions')||
      !/^attempt-[0-9]+\.json$/.test(path.basename(filename))||
      !HEX.test(j.channel||'')||!Number.isSafeInteger(j.before_height)||j.before_height<1||j.before_height>s.height||
      j.state!=='CHANNEL_PREPARED'||(retryFence?!j.nonce_fence:!!j.nonce_fence)||j.reported_tx)
      throw Error('FENCE_REVIEW_REQUIRED');
   let minHeight=0;
   if(retryFence){
    if(!/^\d+$/.test(retryMinimum||'')||!Number.isSafeInteger(Number(retryMinimum)))throw Error('FENCE_RETRY_MIN_HEIGHT_REQUIRED');
    minHeight=Number(retryMinimum);
    await requireFresh(s,minHeight);
   }
   async function withRetryEvidence(observation){
    if(!retryFence)return observation;
    const f=j.nonce_fence;
    if(!Number.isSafeInteger(f.height)||f.height<1||f.height>=s.height||!HEX.test(f.head||''))throw Error('FENCE_PRIOR_ANCHOR_UNVERIFIED');
    const [canonical,exposure,health]=await Promise.all([
      api.rpc.chain.getBlockHash(f.height),walletExposure(s),freshness(s,minHeight)]);
    return {...observation,prior_canonical:canonical.toHex()===f.head,
      zero_exposure:walletInventory.zeroExposure(exposure),fresh:health.code==='RPC_FRESHNESS_READY'};
   }
   const permitted=(o)=>o.maintenance_zero_exposure===true&&(retryFence?fence.retryEligible(j,o):fence.eligible(j,o));
   async function maintenanceEvidence(fee){
    return withRetryEvidence({...await absentPreparedEvidence(),fee_raw:fee,
     maintenance_zero_exposure:walletInventory.zeroExposure(await walletExposure(s))});
   }
   maintenanceStage='REMARK_METADATA';
   if(typeof api.tx.system?.remark!=='function')throw Error('REMARK_UNAVAILABLE');
   let tx=api.tx.system.remark('0x');
   const expectedMethod=tx.method.toHex();
   // Polkadot's signer uses registry Address constructed from addressRaw hex.
   const expectedAddress=api.registry.createType('Address',acct(id.address));
   const nonce=api.registry.createType('Index',j.before_nonce);
   maintenanceStage='QUOTE';
   const fee=(await tx.paymentInfo(id.address,{nonce,era:64,tip:0})).partialFee.toString();
   const evidence=await maintenanceEvidence(fee);
   maintenanceStage='EVIDENCE_GATE';
   if(!permitted(evidence)){
    // Print public chain observations only; never raw journal, prompts or keys.
    out({ok:false,code:'FENCE_EVIDENCE_OR_FEE_REJECTED',stage:maintenanceStage,evidence});
    return;
   }
   // Exercise the installed codec with this wallet's PUBLIC address and a
   // fake signature, then round-trip the exact extrinsic representation.
   // This never reads the wallet keys or broadcasts a transaction.
   maintenanceStage='PUBLIC_CODEC_PREFLIGHT';
   const fake=api.tx.system.remark('0x').signFake(id.address,{
    nonce,tip:0,era:api.registry.createType('ExtrinsicEra',{current:s.height,period:64}),
    blockHash:s.head,genesisHash:api.genesisHash,runtimeVersion:api.runtimeVersion,
    signedExtensions:api.registry.signedExtensions,version:api.extrinsicType});
   const decoded=api.registry.createType('Extrinsic',fake.toU8a());
   const codecError=fence.signedFields(decoded,expectedAddress,j.before_nonce,expectedMethod);
   if(codecError){
    out({ok:false,code:codecError,stage:maintenanceStage,actual:fence.codecShape(decoded.signer),
         expected:fence.codecShape(expectedAddress),signing:false,broadcast:false});return;
   }
   maintenanceStage='PUBLIC_CODEC_FEE_QUERY';
   const fakeBytes=decoded.toU8a();
   const codecFee=(await api.call.transactionPaymentApi.queryInfo(fakeBytes,fakeBytes.length)).partialFee.toString();
   if(!permitted({...evidence,fee_raw:codecFee}))throw Error('FENCE_CODEC_FEE_REJECTED');
   if(mode==='retire-prepared-check'||mode==='retry-prepared-check'){
    out({ok:true,state:'FENCE_PREFLIGHT_PASS',stage:maintenanceStage,fee_raw:codecFee,
         nonce:j.before_nonce,height:s.height,channel_absent:true,previous_closed:true,
         address_codec:fence.codecShape(decoded.signer),public_codec_roundtrip:true,
         signing:false,broadcast:false});return;
   }
   maintenanceStage='KEY_LOAD';
   await cryptoWaitReady();
   for(const n of ['agent-key.json','agent-password'])if(fs.statSync(path.join(d,n)).mode&0o077)throw Error('KEY_PERMISSIONS');
   const pair=new Keyring({type:'sr25519'}).addFromJson(JSON.parse(fs.readFileSync(path.join(d,'agent-key.json'),'utf8')));
   pair.decodePkcs8(fs.readFileSync(path.join(d,'agent-password'),'utf8').trim());
   if(acct(pair.address)!==acct(id.address))throw Error('SIGNER_MISMATCH');
   maintenanceStage='SIGN';
   await requireFresh(await snap(),s.height);
   tx=await tx.signAsync(pair,{nonce,era:64,tip:0});
   maintenanceStage='SIGNED_FIELDS';
   const fieldError=fence.signedFields(tx,expectedAddress,j.before_nonce,expectedMethod);
   if(fieldError){
    out({ok:false,code:fieldError,stage:maintenanceStage,actual:fence.codecShape(tx.signer),
         expected:fence.codecShape(expectedAddress),broadcast:false});return;
   }
   if(api.runtimeVersion.specVersion.toNumber()!==liveSpec)throw Error('FENCE_SIGNED_RUNTIME_CHANGED');
   // Recheck after signing, before handing bytes to RPC. A concurrent old
   // submission can win the same nonce, but cannot execute after our nonce.
   maintenanceStage='POST_SIGN_SNAPSHOT';
   s=await snap();
   maintenanceStage='SIGNED_QUOTE';
   // Query the exact signed bytes instead of asking paymentInfo to fake-sign
   // again. This is a read-only runtime API call, never a submission.
   const bytes=tx.toU8a();
   const finalFee=(await api.call.transactionPaymentApi.queryInfo(bytes,bytes.length)).partialFee.toString();
   const finalEvidence=await maintenanceEvidence(finalFee);
   maintenanceStage='FINAL_EVIDENCE_GATE';
   await requireFresh(await snap(),Math.max(s.height,minHeight));
   if(s.spec!==liveSpec||!permitted(finalEvidence))
      throw Error('FENCE_STATE_CHANGED_BEFORE_BROADCAST');
   maintenanceStage='PERSIST';
   if(retryFence){
    if(tx.hash.toHex()===j.nonce_fence.tx)throw Error('FENCE_DUPLICATE_HASH');
    j.nonce_fence_history=[j.nonce_fence];
   }
   j.nonce_fence={tx:tx.hash.toHex(),nonce:j.before_nonce,height:s.height,head:s.head,
      free_raw:s.free,voucher_raw:s.voucher,quoted_fee_raw:finalFee,runtime:liveSpec,era:64};
   save(j);
   for(const target of [filename,path.dirname(filename)]){
    const fd=fs.openSync(target,'r');try{fs.fsyncSync(fd)}finally{fs.closeSync(fd)}
   }
   // Persist the original intent plus exact replacement hash before broadcast.
   // Unknown RPC response leaves the record intact, never retries.
   maintenanceStage='BROADCAST';
   const hash=await api.rpc.author.submitExtrinsic(tx);
   if(hash.toHex()!==j.nonce_fence.tx)throw Error('FENCE_SUBMISSION_HASH_MISMATCH');
   out({ok:true,state:'FENCE_SUBMITTED_AWAIT_FINALITY',tx:hash.toHex(),quoted_fee_raw:finalFee});return;
  }
  async function inspectFenceCandidate(f){
   if(!f||!HEX.test(f.tx||'')||!HEX.test(f.head||'')||f.runtime!==1014049||
      f.nonce!==j.before_nonce||!/^\d+$/.test(f.nonce||'')||
      !Number.isSafeInteger(f.height)||f.height<1||f.height>=s.height||
      BigInt(s.nonce)!==BigInt(f.nonce)+1n||s.spec!==1014049||liveSpec!==1014049||
      f.free_raw!==j.before_free_raw||f.voucher_raw!==j.before_voucher)return null;
   const canonical=await api.rpc.chain.getBlockHash(f.height);
   if(canonical.toHex()!==f.head)return null;
   const before=await api.at(canonical);
   const [a,v,c]=await Promise.all([before.query.system.account(id.address),
     before.query.assets.account(ASSET,id.address),before.query.computeChannel.channels(j.channel)]);
   if(a.nonce.toString()!==f.nonce||a.data.free.toString()!==f.free_raw||
      a.data.reserved.toString()!=='0'||(v.isSome?v.unwrap().balance.toString():'0')!==f.voucher_raw||c.isSome)return null;
   let lo=f.height+1,hi=s.height;
   while(lo<hi){
    const mid=Math.floor((lo+hi)/2),at=await api.at(await api.rpc.chain.getBlockHash(mid));
    if(BigInt((await at.query.system.account(id.address)).nonce.toString())>BigInt(f.nonce))hi=mid;else lo=mid+1;
   }
   const hash=await api.rpc.chain.getBlockHash(lo),at=await api.at(hash),block=await api.rpc.chain.getBlock(hash);
   if((await api.rpc.state.getRuntimeVersion(hash)).specVersion.toNumber()!==1014049)return null;
   const matches=block.block.extrinsics.map((tx,i)=>({tx,i})).filter(({tx})=>tx.hash.toHex()===f.tx);
   if(matches.length!==1)return null;
   const {tx,i}=matches[0];
   if(fence.signedFields(tx,api.registry.createType('Address',acct(id.address)),f.nonce,api.tx.system.remark('0x').method.toHex())||
      norm(tx.method.section)!=='system'||norm(tx.method.method)!=='remark')return null;
   const events=(await at.query.system.events()).filter(x=>x.phase.isApplyExtrinsic&&x.phase.asApplyExtrinsic.toNumber()===i);
   const named=(x,section,method)=>norm(x.event.section)===section&&norm(x.event.method)===method;
   const paid=events.filter(x=>named(x,'transactionpayment','transactionfeepaid'));
   if(paid.length!==1||acct(paid[0].event.data[0])!==acct(id.address)||raw(paid[0].event.data[2].toString())!==0n)return null;
   const best=await api.query.system.account(id.address),pool=await api.rpc.system.accountNextIndex(id.address);
   const bestChannel=await api.query.computeChannel.channels(j.channel);
   const ev={ok:true,state:'PREPARED_NONCE_RETIRED',genesis:GENESIS,wallet:id.address,channel:j.channel,
      runtime:liveSpec,finalized:true,tx:f.tx,block:lo,block_hash:hash.toHex(),nonce_before:f.nonce,nonce_after:s.nonce,
      exact_remark:true,success:events.filter(x=>named(x,'system','extrinsicsuccess')).length===1&&!events.some(x=>named(x,'system','extrinsicfailed')),
      no_compute_events:!events.some(x=>norm(x.event.section)==='computechannel'),
      channel_absent:!bestChannel.isSome,pool_clear:best.nonce.toString()===s.nonce&&pool.toString()===s.nonce&&best.data.reserved.toString()==='0'&&best.data.free.toString()===s.free,
      reserved_raw:s.reserved,voucher_raw:s.voucher,free_raw:s.free,fee_raw:raw(paid[0].event.data[1].toString()).toString(),spent_raw:'0'};
   return fence.retired(j,ev)?ev:null;
  }
  async function inspectFence(){
   if((await freshness(s)).code!=='RPC_FRESHNESS_READY')return null;
   for(const f of fence.candidates(j)){
    const ev=await inspectFenceCandidate(f);if(ev)return ev;
   }
   return null;
  }
  if(mode==='reconcile-unfunded-v2'){
   // Read-only: missing durable markers on the reviewed force SDK, exact old
   // and new account state, and wallet scoped zero exposure are ALL required.
   // Never run an SDK session or load the signer in this mode.
   const unknown=(code)=>out({ok:true,state:'UNKNOWN_NO_CHANNEL',code,voucher_raw:s.voucher});
   const digits=x=>typeof x==='string'&&/^\d+$/.test(x);
   const folder=path.join(d,'scored-sessions'),file=path.resolve(filename);
   if(path.dirname(file)!==path.resolve(folder)||!/^attempt-.*\.json$/.test(path.basename(file))||
      fs.lstatSync(file).isSymbolicLink()||j.state!=='SDK_STARTED'||j.channel!=null||
      j.fee_check!=null||j.reported_tx!=null||j.nonce_fence!=null||
      j.before_runtime!==1014049||j.sdk_version!=='0.16.0'||sdkVersion()!=='0.16.0'||
      liveSpec!==1014049||s.spec!==1014049||j.channel_scan_scope!=='WALLET_RESERVATIONS'||
      !digits(j.before_nonce)||j.before_nonce!==j.channel_scan_nonce||
      !digits(j.before_free_raw)||!digits(j.before_voucher)||
      !Number.isSafeInteger(j.before_height)||j.before_height<1||j.before_height>=s.height||
      !Number.isFinite(j.phase_at_epoch)||Date.now()/1000-j.phase_at_epoch<3600||
      s.nonce!==j.before_nonce||s.voucher!==j.before_voucher||s.free!==j.before_free_raw||s.reserved!=='0'||
      !Array.isArray(j.previous_channels)||j.previous_channels.length>1000||
      new Set(j.previous_channels).size!==j.previous_channels.length||j.previous_channels.some(x=>!HEX.test(x))){
      unknown('JOURNAL_OR_CURRENT_ACCOUNT_UNVERIFIED');return;
   }
   let report;try{report=JSON.parse(reconcileReport||'null')}catch(e){unknown('SCAN_REPORT_SCHEMA');return}
   if(!report||report.complete!==true||report.open_found!==false||report.scope!=='WALLET_RESERVATIONS'||
      report.reservation_count!=='0'||report.nonce!==j.before_nonce||report.count!==j.previous_channels.length||
      !HEX.test(report.snapshot||'')||!Number.isSafeInteger(report.height)||report.height<1||report.height>j.before_height){
      unknown('SCAN_REPORT_UNVERIFIED');return;
   }
   const oldHash=await api.rpc.chain.getBlockHash(report.height);
   if(oldHash.toHex()!==report.snapshot){unknown('SCAN_HASH_MISMATCH');return}
   const beforeHash=await api.rpc.chain.getBlockHash(j.before_height);
   for(const hash of [oldHash,beforeHash]){
    const at=await api.at(hash);
    const [a,v,version,count]=await Promise.all([at.query.system.account(id.address),
      at.query.assets.account(ASSET,id.address),api.rpc.state.getRuntimeVersion(hash),
      at.query.computeChannel.activeReservationCount(id.address)]);
    if(version.specVersion.toNumber()!==1014049||a.nonce.toString()!==j.before_nonce||
       a.data.free.toString()!==j.before_free_raw||a.data.reserved.toString()!=='0'||
       (v.isSome?v.unwrap().balance.toString():'0')!==j.before_voucher||count.toString()!=='0'){
       unknown('HISTORICAL_ACCOUNT_MISMATCH');return;
    }
    for(let i=0;i<j.previous_channels.length;i+=24){
     const ids=j.previous_channels.slice(i,i+24),entries=await at.query.computeChannel.channels.multi(ids);
     if(entries.length!==ids.length||entries.some(e=>!e.isSome||acct(e.unwrap().toJSON().agent)!==acct(id.address)||!has(e.unwrap().toJSON().state,'closed'))){
       unknown('HISTORICAL_CHANNEL_UNVERIFIED');return;
     }
    }
   }
   // Exclude only the exact journal under review; all other journals must
   // already be terminal and their channel IDs must match the old inventory.
   const inventory=await fastInventory(s,file);
   if(!inventory.ok||inventory.nonce!==j.before_nonce||
      JSON.stringify(inventory.channels.map(x=>x.channel_id).sort())!==JSON.stringify(j.previous_channels.slice().sort())){
      unknown('CURRENT_INVENTORY_UNVERIFIED');return;
   }
   const fresh=await snap(),exposure=await walletExposure(fresh);
   const best=await api.query.system.account(id.address);
   if(!walletInventory.zeroExposure(exposure)||fresh.nonce!==j.before_nonce||
      fresh.free!==j.before_free_raw||fresh.voucher!==j.before_voucher||
      best.data.free.toString()!==j.before_free_raw||best.nonce.toString()!==j.before_nonce||
      best.data.reserved.toString()!=='0'){
      unknown('FRESH_ACCOUNT_CHANGED');return;
   }
   out({ok:true,state:'PRE_FUNDING_RECONCILED',runtime:1014049,sdk_version:'0.16.0',
      genesis:GENESIS,wallet:id.address,snapshot:oldHash.toHex(),snapshot_height:report.height,
      finalized_hash:fresh.head,height:fresh.height,nonce:fresh.nonce,best_nonce:exposure.bestNonce,pool_nonce:exposure.poolNonce,
      free_raw:fresh.free,best_free_raw:best.data.free.toString(),voucher_raw:fresh.voucher,reserved_raw:fresh.reserved,
      best_reserved_raw:exposure.bestReserved,final_count:exposure.finalCount,best_count:exposure.bestCount,
      previous_count:j.previous_channels.length,fee_marker_absent:true,channel_marker_absent:true,
      historical_account_match:true,historical_inventory_match:true,current_inventory_match:true,spent_raw:'0'});
   return;
  }
  if(mode==='reconcile-unfunded'){
   // This is a read-only recovery mode invoked solely under the existing
   // runtime lock. The reviewed 0.15.0 force route calls beforeOpen before
   // submission. On 1014047 our hook persists fee_check before returning,
   // and onPrepared persists the channel before broadcast. No missing-ID
   // heuristic or nonce-only retry: require both absent durable markers,
   // historical scan evidence, and a fresh matching finalized account.
   const unknown=()=>out({ok:true,state:'UNKNOWN_NO_CHANNEL',voucher_raw:s.voucher});
   if(j.state!=='SDK_STARTED'||j.channel!=null||j.fee_check!=null||j.reported_tx!=null||
      sdkVersion()!=='0.15.0'||liveSpec!==1014047||s.spec!==1014047||
      !/^[0-9]+$/.test(j.before_nonce||'')||j.before_nonce!==j.channel_scan_nonce||
      !/^[0-9]+$/.test(j.before_voucher||'')||
      !Number.isFinite(j.phase_at_epoch)||Date.now()/1000-j.phase_at_epoch<3600||
      s.nonce!==j.before_nonce||s.voucher!==j.before_voucher||s.reserved!=='0'||
      !Array.isArray(j.previous_channels)||j.previous_channels.length>1000||
      new Set(j.previous_channels).size!==j.previous_channels.length){unknown();return}
   let report;
   try{report=JSON.parse(reconcileReport||'null')}catch(e){unknown();return}
   if(!report||report.complete!==true||report.open_found!==false||
      report.nonce!==j.before_nonce||report.count!==j.previous_channels.length||
      !HEX.test(report.snapshot||'')||!Number.isSafeInteger(report.height)||
      report.height<1||report.height>s.height){unknown();return}
   const oldHead=report.snapshot;
   const oldHeight=(await api.rpc.chain.getHeader(oldHead)).number.toNumber();
   if(oldHeight<1||oldHeight>report.height||
      (await api.rpc.chain.getBlockHash(oldHeight)).toHex()!==oldHead||
      (await api.rpc.state.getRuntimeVersion(oldHead)).specVersion.toNumber()!==1014047){unknown();return}
   const old=await api.at(oldHead), oldAccount=await old.query.system.account(id.address);
   const oldVoucher=await old.query.assets.account(ASSET,id.address);
   if(oldAccount.nonce.toString()!==j.before_nonce||oldAccount.data.reserved.toString()!=='0'||
      (oldVoucher.isSome?oldVoucher.unwrap().balance.toString():'0')!==j.before_voucher){unknown();return}
   for(const cid of j.previous_channels){
    if(!HEX.test(cid)){unknown();return}
    const [a,b]=await Promise.all([old.query.computeChannel.channels(cid),s.at.query.computeChannel.channels(cid)]);
    if(!a.isSome||!b.isSome||[a,b].some(x=>{const c=x.unwrap().toJSON();return acct(c.agent)!==acct(id.address)||!has(c.state,'closed')})){unknown();return}
   }
   const best=await api.query.system.account(id.address), pool=(await api.rpc.system.accountNextIndex(id.address)).toString();
   const fresh=await snap();
   if(best.nonce.toString()!==j.before_nonce||pool!==j.before_nonce||
      best.data.reserved.toString()!=='0'||fresh.nonce!==j.before_nonce||
      fresh.voucher!==j.before_voucher||fresh.reserved!=='0'||fresh.spec!==1014047||
      api.runtimeVersion.specVersion.toNumber()!==1014047){unknown();return}
   out({ok:true,state:'PRE_FUNDING_RECONCILED',reason:'SDK_PRE_FUNDING_ABORT_RECONCILED',
        genesis:GENESIS,wallet:id.address,sdk_version:'0.15.0',runtime:1014047,
        snapshot:oldHead,snapshot_height:oldHeight,finalized_hash:fresh.head,height:fresh.height,
        nonce:fresh.nonce,best_nonce:best.nonce.toString(),pool_nonce:pool,
        reserved_raw:fresh.reserved,voucher_raw:fresh.voucher,free_raw:fresh.free,
        previous_count:j.previous_channels.length,fee_marker_absent:true,channel_marker_absent:true,
        spent_raw:'0'});return;
  }
  if(mode==='audit-opening'){
   // Standalone read-only audit, not part of the paid-session critical path.
   // openedAt is not necessarily the inclusion height: locate the first
   // finalized storage transition, then require the matching forceOpen event.
   const evidence=j.evidence;
   if(!['VOUCHER_VERIFIED','REFUNDED'].includes(j.state)||!evidence||evidence.state!==j.state||
      !HEX.test(j.channel||'')||evidence.channel!==j.channel||!HEX.test(evidence.tx||'')||
      !Number.isSafeInteger(j.before_height)||j.before_height<=0||
      !Number.isSafeInteger(evidence.block)||evidence.block<=j.before_height||evidence.block>s.height||
      !/^\d+$/.test(j.before_nonce||''))throw Error('OPENING_AUDIT_JOURNAL_UNVERIFIED');
   const read=async h=>{
    const bh=await api.rpc.chain.getBlockHash(h), at=await api.at(bh);
    const entry=await at.query.computeChannel.channels(j.channel);
    if(!entry.isSome)return {bh,at,exists:false};
    const c=entry.unwrap().toJSON();
    if(acct(c.agent)!==acct(id.address)||acct(c.miner)!==acct(j.miner)||raw(c.escrow)>raw(j.budget_raw))throw Error('OPENING_AUDIT_PARTIES');
    return {bh,at,exists:true,c};
   };
   let lo=j.before_height,hi=evidence.block;
   const [initial,terminal]=await Promise.all([read(lo),read(hi)]);
   if(initial.exists||!terminal.exists||!has(terminal.c.state,'closed'))throw Error('OPENING_AUDIT_BOUNDARY_UNVERIFIED');
   while(hi-lo>1){
    const mid=Math.floor((lo+hi)/2);
    if((await read(mid)).exists)hi=mid;else lo=mid;
   }
   const [previous,first]=await Promise.all([read(hi-1),read(hi)]);
   if(previous.exists||!first.exists)throw Error('OPENING_AUDIT_TRANSITION_UNVERIFIED');
   const [events,block]=await Promise.all([first.at.query.system.events(),api.rpc.chain.getBlock(first.bh)]);
   const records=events.filter(e=>e.phase.isApplyExtrinsic).map(e=>({index:e.phase.asApplyExtrinsic.toNumber(),section:e.event.section,method:e.event.method,data:Array.from(e.event.data,v=>v.toString())}));
   const calls=Array.from(block.block.extrinsics,x=>({signed:x.isSigned,section:x.method.section,method:x.method.method,signer:x.isSigned?x.signer.toString():null,nonce:x.isSigned?x.nonce.toString():null,hash:x.hash.toHex()}));
   const fee=openingFee.attribute(records,calls,j,acct);
   if(!fee)throw Error('OPENING_AUDIT_EVENT_UNVERIFIED');
   out({ok:true,code:'OPENING_FEE_VERIFIED',channel:j.channel,terminal_tx:evidence.tx,opening_block:hi,opening_block_hash:first.bh.toHex(),...fee});return;
  }
  if(mode==='inspect'||mode==='inspect-fresh'){
   if(!HEX.test(j.channel||'')){
    out({ok:true,state:'UNKNOWN_NO_CHANNEL',voucher_raw:s.voucher});return;
   }
   const e=await s.at.query.computeChannel.channels(j.channel);
   // With stale finality we may archive immutable historical settlement or
   // refund only; never authorize opening, timeout, nonce or absence work.
   if(terminalOnly&&(!e.isSome||!has(e.unwrap().toJSON().state,'closed')))throw Error('RPC_FINALITY_STALE');
   if(!e.isSome){
    if(j.nonce_fence){const ev=await inspectFence();if(ev){out(ev);return}}
    if(failedOpen.eligible(j)){
     const ev=await failedOpen.inspect({api,s,j,acct,walletExposure,zeroExposure:walletInventory.zeroExposure});
     if(ev){out(ev);return}
    }
    if(signedExpiry.eligible(j)){
     const ev=await signedExpiry.inspect({api,s,j,walletExposure,zeroExposure:walletInventory.zeroExposure,freshness});
     if(ev){out(ev);return}
    }
    if(!j.opening_signed&&expiredOpen.eligible(j)){
     const ev=await expiredOpen.inspect({api,s,j,walletExposure,zeroExposure:walletInventory.zeroExposure,freshness});
     if(ev){out(ev);return}
    }
    out({ok:true,state:j.nonce_fence?'FENCE_RECONCILIATION_PENDING':'CHANNEL_NOT_FOUND',voucher_raw:s.voucher,nonce:s.nonce,height:s.height});return
   }
   const c=e.unwrap().toJSON();
   if(acct(c.agent)!==acct(id.address)||acct(c.miner)!==acct(j.miner))throw Error('CHANNEL_PARTIES');
   let end=Number(c.openedAt)+Number(c.sla.maxDuration);
   if(s.at.query.computeChannel.channelAuthoredOpenedAt){
    const a=await s.at.query.computeChannel.channelAuthoredOpenedAt(j.channel);
    const n=a.isSome!==undefined?(a.isSome?Number(a.unwrap().toString()):0):Number(a.toString());
    if(!Number.isSafeInteger(n))throw Error('BAD_AUTHORED_HEIGHT');
    end=Math.max(end,n+Number(c.sla.maxDuration));
   }
   if(!has(c.state,'closed')){
    const pending=c.state?.pendingAck;
    if(pending)end=Number(pending.ackDeadline);
    out({ok:true,state:pending?'PENDING_ACK':has(c.state,'open')?'OPEN':'OTHER',height:s.height,deadline:end,
      zero_output:c.transcriptRef===null&&raw(c.lockedComputeConsumed)===0n,voucher_raw:s.voucher});return;
   }
   let lo=Number(c.openedAt),hi=s.height;
   // 1014058 records the authored close height, which is a lower bound,
   // not necessarily the inclusion height. Still verify the exact event block.
   if(s.spec===1014058&&s.at.query.computeChannel.channelClosedAt){
    const marker=await s.at.query.computeChannel.channelClosedAt(j.channel);
    if(marker.isSome){
     const n=Number(marker.unwrap().toString());
     if(!Number.isSafeInteger(n)||n<lo||n>hi)throw Error('CLOSE_HEIGHT_UNVERIFIED');
     lo=n;
    }
   }
   while(lo<hi){
    const mid=Math.floor((lo+hi)/2), a=await api.at(await api.rpc.chain.getBlockHash(mid)), v=await a.query.computeChannel.channels(j.channel);
    if(v.isSome&&has(v.unwrap().toJSON().state,'closed'))hi=mid;else lo=mid+1;
   }
   const bh=await api.rpc.chain.getBlockHash(lo), a=await api.at(bh), b=await api.rpc.chain.getBlock(bh);
   const events=await a.query.system.events();
   const terminal=events.filter(x=>x.phase.isApplyExtrinsic&&norm(x.event.section)==='computechannel'&&['settled','timedoutrefunded','forceopenexpired'].includes(norm(x.event.method))&&String(x.event.data[0]).toLowerCase()===j.channel.toLowerCase());
   if(terminal.length!==1){out({ok:true,state:'CLOSED_UNVERIFIED',voucher_raw:s.voucher});return}
   const t=terminal[0], ix=t.phase.asApplyExtrinsic.toNumber(), ev=events.filter(x=>x.phase.isApplyExtrinsic&&x.phase.asApplyExtrinsic.toNumber()===ix);
   if(!ev.some(x=>norm(x.event.section)==='system'&&norm(x.event.method)==='extrinsicsuccess'))throw Error('TERMINAL_NOT_SUCCESS');
   const fields=x=>Object.fromEntries(x.meta.fields.map((f,i)=>[norm(f.name.isSome?f.name.unwrap().toString():''),x.data[i]]));
   const terminalFee=sdkFeeGuard.agentTerminalFee(ev.map(x=>({section:x.event.section,method:x.event.method,data:Array.from(x.event.data,v=>v.toString())})),id.address,acct);
   let issued=0n,paid=0n;
   for(const x of ev){
    if(norm(x.event.section)==='assets'&&norm(x.event.method)==='issued'){
     const v=x.event.data;
     if(String(v[0]).toLowerCase()===ASSET&&acct(v[1])===acct(id.address))issued+=raw(v[2].toString());
    }
   }
   const tx=b.block.extrinsics[ix].hash.toHex(), type=norm(t.event.method);
   let accounting={};
   if(type==='settled'){
    const z=fields(t.event);
    paid=raw(z.minerpaid.toString());
    const escrow=raw(c.escrow);
    if(paid<=0n||String(z.cooperative)!=='true'||issued<=0n||escrow>raw(j.budget_raw))throw Error('SETTLEMENT_OR_VOUCHER_UNVERIFIED');
    if(issued!==escrow){
     const review=()=>out({ok:true,state:'VOUCHER_ACCOUNTING_REVIEW_REQUIRED',voucher_raw:s.voucher,channel:j.channel,block:lo,tx,observed_issued_raw:issued.toString(),escrow_raw:escrow.toString(),miner_paid_raw:paid.toString(),terminal_fee_agent_raw:terminalFee});
     const spec=(await api.rpc.state.getRuntimeVersion(bh)).specVersion.toNumber();
     if(![1014057,1014058].includes(spec)||issued>escrow){review();return;}
     // The reviewed runtime's compute-based voucher need not equal spend.
     // Prove both independently within the exact successful close extrinsic.
     const named=(section,method)=>ev.filter(x=>norm(x.event.section)===section&&norm(x.event.method)===method).map(x=>fields(x.event));
     const matching=(rows,predicate)=>rows.filter(predicate);
     const channel=x=>String(x.channelid).toLowerCase()===j.channel.toLowerCase();
     const records=matching(named('ledger','issued'),x=>String(x.instrument).toLowerCase()===ASSET&&acct(x.beneficiary)===acct(id.address));
     const validators=matching(named('computechannel','validatorfeeaccrued'),channel);
     const audits=matching(named('computechannel','auditfeeearmarked'),channel);
     if(records.length!==1||raw(records[0].units.toString())!==issued||validators.length!==1||audits.length!==1){review();return;}
     const f=validators[0], validator=raw(f.amount.toString()), audit=raw(audits[0].amount.toString()), burned=raw(z.burned.toString());
     const transfers=named('balances','transfer');
     const fromEscrow=x=>acct(x.from)===acct(f.source);
     const toMiner=matching(transfers,x=>fromEscrow(x)&&acct(x.to)===acct(j.miner)&&raw(x.amount.toString())===paid);
     const toValidator=matching(transfers,x=>fromEscrow(x)&&acct(x.to)===acct(f.feeaccount)&&raw(x.amount.toString())===validator);
     const returned=matching(transfers,x=>fromEscrow(x)&&acct(x.to)===acct(id.address));
     if(!validator||!audit||toMiner.length!==1||toValidator.length!==1||returned.length||paid+validator+audit+burned!==escrow||raw(z.aggregategn.toString())<=0n){review();return;}
     accounting={settlement_accounting:'RUNTIME_'+spec+'_INDEPENDENT_SPEND_AND_VOUCHER',settlement_runtime:spec,
        aggregate_gn:z.aggregategn.toString(),validator_fee_raw:validator.toString(),audit_fee_raw:audit.toString(),burned_raw:burned.toString()};
    }
   }else{
    verifyRefund({type,terminal:t.event.data.toJSON(),events:ev.map(x=>({section:x.event.section,method:x.event.method,data:x.event.data.toJSON()})),channel:j.channel,wallet:id.address,miner:j.miner,escrow:c.escrow,budget:j.budget_raw,zeroOutput:c.transcriptRef===null&&raw(c.lockedComputeConsumed)===0n,issued,acct});
   }
   out({ok:true,state:type==='settled'?'VOUCHER_VERIFIED':'REFUNDED',terminal_event:t.event.method,tx,block:lo,channel:j.channel,voucher_raw:s.voucher,issued_raw:issued.toString(),miner_paid_raw:paid.toString(),refunded_raw:type==='settled'?'0':raw(c.escrow).toString(),spent_raw:type==='settled'?raw(c.escrow).toString():'0',free_raw:s.free,terminal_fee_agent_raw:terminalFee,...accounting});return;
  }
  if(mode!=='run'||j.state!=='PRECOMMITTED'||j.channel)throw Error('RUN_STATE');
  runStage='BALANCE_NONCE';
  const computeVoucherPolicy=[1014057,1014058].includes(liveSpec);
  const adaptivePolicy=liveSpec===1014058&&j.adaptive_fee_policy===true;
  const feeReserve=(opening,recovery)=>openingFee.requiredReserve(opening,recovery,adaptivePolicy);
  if(j.lowest_live_escrow===true&&!computeVoucherPolicy)throw Error('LIVE_MINIMUM_RUNTIME_NOT_REVIEWED');
  if(computeVoucherPolicy&&((!adaptivePolicy&&raw(j.budget_raw)>3500000000000000000n)||!(j.max_tokens===1024||(liveSpec===1014058&&j.max_tokens===2048))||j.compute_yield_policy!==1||typeof j.compute_elevated_hold!=='boolean'))throw Error('COMPUTE_VOUCHER_BUDGET_POLICY');
  let terms=computeVoucherPolicy?j.signed_offer:null;
  if(computeVoucherPolicy&&(!terms||!SIGNED_FEEDS.includes(terms.indexer)||!/^0x[0-9a-f]{128}$/i.test(terms.signature)))throw Error('SIGNED_OFFER_REQUIRED');
  const computeFeeHeadroom=computeVoucherPolicy?raw(j.compute_fee_headroom_raw):0n;
  if(computeVoucherPolicy&&(computeFeeHeadroom<=0n||(!adaptivePolicy&&computeFeeHeadroom>12000000000000000000n)))throw Error('COMPUTE_VOUCHER_BUDGET_POLICY');
  const minimumRemaining=raw(j.minimum_remaining_raw);
  const configuredFloor=raw(j.reserve_floor_raw??'500000000000000000');
  const configuredFee=raw(j.fee_buffer_raw??'250000000000000000');
  if(configuredFloor<500000000000000000n||configuredFee<50000000000000000n||minimumRemaining<configuredFloor+configuredFee||raw(j.budget_raw)<=0n||s.height<448897||raw(s.free)<raw(j.budget_raw)+minimumRemaining||s.reserved!=='0')throw Error('BALANCE_OR_ACTIVATION');
  if(adaptivePolicy&&(computeFeeHeadroom>(raw(s.free)-configuredFloor-raw(j.budget_raw))||
    !terms||raw(j.budget_raw)!==(raw(j.minimum_raw)>raw(terms.minimum_escrow_raw)?raw(j.minimum_raw):raw(terms.minimum_escrow_raw))))throw Error('ADAPTIVE_MINIMUM_OR_FEE_CAPACITY');
  if(s.nonce!==(await api.rpc.system.accountNextIndex(id.address)).toString()||s.nonce!==(await api.query.system.account(id.address)).nonce.toString())throw Error('NONCE_PENDING');
  if(j.channel_scan_nonce!==undefined&&String(j.channel_scan_nonce)!==s.nonce)throw Error('CHANNEL_SCAN_NONCE_CHANGED');
  if(!Array.isArray(j.previous_channels)||(j.previous_channels.length>1000&&!(liveSpec===1014058&&j.channel_scan_scope==='WALLET_RESERVATIONS')))throw Error('EXTERNAL_CHANNEL_NOT_FINALIZED_CLOSED');
  if(j.previous_channels.some(cid=>!HEX.test(cid))||new Set(j.previous_channels).size!==j.previous_channels.length)throw Error('EXTERNAL_CHANNEL_NOT_FINALIZED_CLOSED');
  runStage='WALLET_INVENTORY';
  if(j.channel_scan_scope==='WALLET_RESERVATIONS'){
   // fastInventory verifies ownership, closure, exact known IDs, absent
   // retired IDs, and fresh wallet exposure. Do not repeat per-ID RPCs.
   const inventory=await fastInventory(s,filename);
   if(!inventory.ok||inventory.nonce!==s.nonce||JSON.stringify(inventory.channels.map(x=>x.channel_id).sort())!==JSON.stringify(j.previous_channels.slice().sort()))throw Error('WALLET_INVENTORY_CHANGED');
  }else{
   for(let i=0;i<j.previous_channels.length;i+=24){
    const ids=j.previous_channels.slice(i,i+24);
    const entries=await s.at.query.computeChannel.channels.multi(ids);
    if(entries.length!==ids.length||entries.some(e=>!e.isSome||acct(e.unwrap().toJSON().agent)!==acct(id.address)||!has(e.unwrap().toJSON().state,'closed')))throw Error('EXTERNAL_CHANNEL_NOT_FINALIZED_CLOSED');
   }
  }
  if(raw(j.budget_raw)>3500000000000000000n&&j.live_probe_verified!==true)throw Error('HIGH_BUDGET_NO_PROBE');
  runStage='ROUTE_PROOF';
  const readyProof=await checkRoute(j,acct,id);
  runStage='OFFER_IDENTITY';
  if(terms){
   const admission=require(path.join(sdkDist,'miner-admission.js'));
   const {proof,challenge}=readyProof,w=proof.model_identity;
   const identity={requestedSlug:w.requested_slug,registryModel:w.registry_model,registryVersion:w.registry_version,
     backendModelName:w.backend_model_name,modelHash:bytes32(w.model_hash),precision:w.precision,
     measuredRoot:bytes32(w.measured_root),decodePolicyHash:bytes32(w.decode_policy_hash)};
   await cryptoWaitReady();
   if(hex(identity.modelHash)!==terms.model_hash||w.precision!==terms.precision||
     !admission.verifySessionInfoProof(proof,{challenge,genesisHash:bytes32(GENESIS),account:decodeAddress(j.miner),
       enclaveKey:bytes32(terms.enclave),modelIdentityHash:admission.modelIdentityHash(identity)}))throw Error('SIGNED_READINESS_CHANGED');
  }
  runStage='FRESHNESS_FEE';
  await requireFresh(await snap(),s.height);
  if(multiplierRuntime(liveSpec)){
   const gate=await sdkMultiplier(await snap());
   if(gate.sdk_fee_gate!=='READY')throw Error(gate.sdk_fee_gate==='WAIT'?'FEE_SDK_MULTIPLIER_HIGH':'FEE_SDK_MULTIPLIER_UNVERIFIED');
  }
  // SDK performs its own calibration, finalized channel and receipt verification.
  runStage='SIGNER_LOAD';
  await cryptoWaitReady();
  for(const n of ['agent-key.json','agent-password'])if(fs.statSync(path.join(d,n)).mode&0o077)throw Error('KEY_PERMISSIONS');
  const pair=new Keyring({type:'sr25519'}).addFromJson(JSON.parse(fs.readFileSync(path.join(d,'agent-key.json'),'utf8')));
  pair.decodePkcs8(fs.readFileSync(path.join(d,'agent-password'),'utf8').trim());
  if(acct(pair.address)!==acct(id.address))throw Error('SIGNER_MISMATCH');
  // Official beforeOpen(method,args) hook is called before funding. Quote
  // exact prospective open and both expiry recovery calls. Dummy channel IDs
  // are used only for paymentInfo. These are estimates, not hard fee caps.
  let feeApproved=liveSpec===1014042, feeReject=null, quotedChannel=null, quotedMethod=null, quotedCallHash=null;
  let openTip=0n, directTipped=false,tipQuote=null;
  async function beforeOpen(method,args){
   if(!feeAware(liveSpec))return;
   try{
    if(!Array.isArray(args)||(!terms&&method!=='forceOpen')||(terms&&!['openChannelWithOffer','openChannelWithProfiledOffer'].includes(method)))throw Error('FEE_OPEN_METHOD_UNVERIFIED');
    if(terms&&(hex(args[1])!==terms.signature||String(args[0]?.nonce)!==terms.nonce||
      String(args[0]?.expiry)!==terms.expiry||hex(args[0]?.enclave_key)!==terms.enclave||
      hex(args[0]?.model_hash)!==terms.model_hash||args[0]?.precision!==terms.precision||raw(args[5])!==raw(j.budget_raw)))throw Error('FEE_SIGNED_OFFER_CHANGED');
    const current=await snap();
    if(terms&&(raw(terms.expiry)<=BigInt(current.height)+6n||(await current.at.query.computeChannel.usedOfferNonces(j.miner,BigInt(terms.nonce))).isSome))throw Error('FEE_SIGNED_OFFER_EXPIRED_OR_USED');
    const freshHead=await freshness(current,s.height);
    if(freshHead.code!=='RPC_FRESHNESS_READY')throw Error('FEE_RPC_'+freshHead.code);
    if(multiplierRuntime(liveSpec)){
     const gate=await sdkMultiplier(await snap());
     if(gate.sdk_fee_gate!=='READY')throw Error(gate.sdk_fee_gate==='WAIT'?'FEE_SDK_MULTIPLIER_HIGH':'FEE_SDK_MULTIPLIER_UNVERIFIED');
    }
    const dummy='0x'+'00'.repeat(32);
    const openTx=api.tx.computeChannel[method](...args);
    quotedCallHash=openTx.method.hash.toHex();
    const [opening,expiry,timeout,best,pool]=await Promise.all([
     openTx.paymentInfo(id.address,{nonce:s.nonce}),
     api.tx.computeChannel.expireForceOpen(dummy).paymentInfo(id.address),
     api.tx.computeChannel.timeout(dummy).paymentInfo(id.address),
     api.query.system.account(id.address),
     api.rpc.system.accountNextIndex(id.address)
    ]);
    const openFee=raw(opening.partialFee.toString())+openTip, expireFee=raw(expiry.partialFee.toString()), timeoutFee=raw(timeout.partialFee.toString());
    if(openFee<=0n||expireFee<=0n||timeoutFee<=0n)throw Error('FEE_QUOTE_UNVERIFIED');
    const recovery=expireFee>timeoutFee?expireFee:timeoutFee;
    const requiredFee=feeReserve(openFee,recovery);
    const ed=raw(api.consts.balances.existentialDeposit.toString());
    const frozen=raw(best.data.frozen.toString());
    const floor=[configuredFloor,ed,frozen].reduce((a,b)=>a>b?a:b);
    const bestFree=raw(best.data.free.toString()), free=bestFree<raw(s.free)?bestFree:raw(s.free);
    j.fee_check={code:'FEE_ESTIMATED',runtime:liveSpec,open_raw:openFee.toString(),open_tip_raw:openTip.toString(),recovery_raw:recovery.toString(),reserve_raw:requiredFee.toString(),free_raw:free.toString(),escrow_raw:String(j.budget_raw),floor_raw:floor.toString()};
    if(best.nonce.toString()!==s.nonce||pool.toString()!==s.nonce||best.data.reserved.toString()!=='0'||api.runtimeVersion.specVersion.toNumber()!==liveSpec)throw Error('FEE_STATE_CHANGED');
    if(j.channel_scan_scope==='WALLET_RESERVATIONS'){
     const fresh=await snap(),exposure=await walletExposure(fresh);
     if(!walletInventory.zeroExposure(exposure)||fresh.nonce!==s.nonce)throw Error('FEE_WALLET_EXPOSURE_CHANGED');
    }
    if(computeVoucherPolicy){
     if(openFee+recovery>computeFeeHeadroom)throw Error('FEE_COMPUTE_VOUCHER_COST_HIGH');
    }
    if(free<floor+raw(j.budget_raw)+requiredFee)throw Error('FEE_RESERVE_INSUFFICIENT');
    if(terms){
     // Read chain reservation headroom just before committing the paid intent.
     // Signed readiness and an offer can coexist with a full on-chain miner.
     let capacity;
     try{capacity=await sdk.computeChannel.readMinerCapacity(api,j.miner)}
     catch{throw Error('FEE_MINER_CAPACITY_UNVERIFIED')}
     if(capacity?.fits!==true)throw Error(capacity?.fits===false?'FEE_MINER_CAPACITY_UNAVAILABLE':'FEE_MINER_CAPACITY_UNVERIFIED');
     const {channelIdV1}=require(path.join(sdkDist,'compute-channel/transcript.js'));
     const cid=hex(channelIdV1(bytes32(GENESIS),decodeAddress(id.address),decodeAddress(j.miner),BigInt(terms.nonce)));
     if(!HEX.test(cid)||j.channel||j.previous_channels.includes(cid))throw Error('FEE_SIGNED_CHANNEL_INVALID');
     // SDK 0.18.0 requotes after beforeOpen and can fail before broadcasting.
     // Persist the signed-offer intent only at its last pre-sign quote callback.
     if(currentSdk(sdkVersion())){quotedChannel=cid;quotedMethod=method}
     else{j.channel=cid;j.open_method=method;j.state='CHANNEL_PREPARED'}
    }
    feeApproved=true;save(j);
   }catch(e){
    feeReject=/^FEE_[A-Z_]+$/.test(e.message)?e.message:'FEE_QUOTE_UNVERIFIED';
    j.fee_check={...(j.fee_check||{}),code:feeReject};save(j);
    throw Error(feeReject);
   }
  }
  if(!terms)j.state='SDK_STARTED';j.before_nonce=s.nonce;j.before_voucher=s.voucher;
  j.before_runtime=liveSpec;j.before_height=s.height;j.before_free_raw=s.free;j.sdk_version=sdkVersion();save(j);
  let result;
  runStage='SDK_SESSION';
  try{
   if(terms&&liveSpec===1014058&&currentSdk(sdkVersion())){
    // Sample the already verified finalized snapshot. Sampling is advisory;
    // the later beforeOpen and signed hook recheck freshness independently.
    tipQuote=await directTip.sample(api,s.height);
    j.direct_tip_quote={height:tipQuote.height,blocks:tipQuote.blocks,count:tipQuote.count,positive:tipQuote.positive,median_tip_raw:tipQuote.median.toString(),percentile:tipQuote.percentile,tip_raw:tipQuote.tip.toString()};save(j);
    // Native 0.19 prepare rejects custom signing hooks. Use the exact-byte
    // prepared-transaction adapter below when congested, rather than silently
    // reducing productive multi-turn work to one direct turn.
   }

   const options={api,signer:pair,miner:j.miner,endpoint:j.endpoint,model:j.model,
   chat:{version:'flop.chat-turn.v2',model:j.model,messages:[{role:'user',content:j.prompt}]},
   maxTokens:computeVoucherPolicy?j.max_tokens:128,maxFlop:raw(j.budget_raw),beforeOpen,
   ...(terms&&currentSdk(sdkVersion())?{onOpeningQuote:async quote=>{
    try{
     if(!feeApproved||!quotedChannel||j.channel||quote.method!==quotedMethod||
        quote.escrow!==raw(j.budget_raw)||quote.free<quote.required||
        quote.refundFeeCovered!==true||quote.fee<=0n||quote.refundFee<=0n||
        quote.fee+quote.refundFee+openTip>computeFeeHeadroom||
        quote.free<raw(j.fee_check.floor_raw)+raw(j.budget_raw)+feeReserve(quote.fee+openTip,quote.refundFee))throw Error('FEE_FINAL_OPENING_QUOTE_NOT_APPROVED');
     // Finalized offer discovery can lag the best block. Recheck the exact signed nonce at
     // the SDK's last pre-sign quote hook; a competing agent can still race after this read.
     const bestUsed=await api.query.computeChannel.usedOfferNonces(j.miner,BigInt(terms.nonce));
     if(bestUsed.isSome!==false)throw Error('FEE_SIGNED_OFFER_EXPIRED_OR_USED');
     j.channel=quotedChannel;j.open_method=quotedMethod;j.state='CHANNEL_PREPARED';save(j);
    }catch(e){feeReject=e.message==='FEE_SIGNED_OFFER_EXPIRED_OR_USED'?e.message:'FEE_FINAL_OPENING_QUOTE_NOT_APPROVED';throw Error(feeReject)}
   }}:{}),
   ...(terms?{via:'offer',indexerUrl:terms.indexer}:{via:'force',maxDurationSeconds:1200}),
    ...(multiplierRuntime(liveSpec)?{maxFeeMultiplierRaw:sdkFeeGuard.LIMIT}:{}),
   ...(!terms?{onPrepared:async intent=>{if(!feeApproved){feeReject='FEE_HOOK_NOT_VERIFIED';throw Error(feeReject)}const cid=hex(intent.channelId);if(!HEX.test(cid||'')||j.channel)throw Error('INTENT_NOT_UNIQUE');j.channel=cid;j.state='CHANNEL_PREPARED';save(j);out({phase:j.state,channel:cid})}}:{}),
   onVerified:async receipt=>{
     // The pinned SDKs invoke this after receipt verification and before payment ACK.
     // Preserve the signed output bytes, not a guessed decoding of the framed chat output.
     j.verified_output_base64=Buffer.from(receipt.output).toString('base64');
     j.verified_output_hash=hex(receipt.hOut);
     j.state='OUTPUT_VERIFIED';j.output_tokens=String(receipt.completionTokens??'');save(j);out({phase:j.state,channel:j.channel})}};
   // Official LongSession for distinct useful review stages, with the existing
   // exact signed-offer fee gate and a strict one-channel limit. No fallback
   // after a prepared/broadcast spend; original direct route remains available
   // for unsupported miners or unsigned preflight failures.
   if(terms&&liveSpec===1014058&&currentSdk(sdkVersion())&&j.long_workload===true){
    const originalTerms=terms;
    try{
     openTip=tipQuote?.tip??0n;
     const w=readyProof.proof.model_identity;
     const identity={requestedSlug:w.requested_slug,registryModel:w.registry_model,registryVersion:w.registry_version,
      backendModelName:w.backend_model_name,modelHash:bytes32(w.model_hash),precision:w.precision,
      measuredRoot:bytes32(w.measured_root),decodePolicyHash:bytes32(w.decode_policy_hash)};
     const refreshOffer=async()=>{const fresh=await selectOffer(api,j,readyProof,{full:true,minTurns:2,minBlocks:nativeMinimumBlocks(api.consts.babe.expectedBlockTime.toString()),minRemaining:openTip>0n?BigInt(directTip.ERA)+12n:12n});terms=fresh.terms;j.signed_offer=terms;save(j);return fresh};
     const offer=await refreshOffer();
     const prepareOpening=openTip>0n?async(pallet,method,args)=>{
      if(!feeApproved||!quotedChannel||j.channel||j.opening_signed||!directTip.isOpen(pallet,method))throw Error('LONG_TIPPED_INTENT_MISMATCH');
      const tx=api.tx[pallet][method](...args);
      if(tx.method.hash.toHex()!==quotedCallHash)throw Error('LONG_TIPPED_INTENT_MISMATCH');
      const adapter=require('./native_tipped_open.cjs');
      return adapter.prepareNativeTipped({tx,sign:async tx=>{
       const fresh=await snap();await requireFresh(fresh,s.height);
       const exposure=await walletExposure(fresh);
       const [best,used,pool]=await Promise.all([api.query.system.account(id.address),api.query.computeChannel.usedOfferNonces(j.miner,BigInt(terms.nonce)),api.rpc.system.accountNextIndex(id.address)]);
       if(!walletInventory.zeroExposure(exposure)||fresh.nonce!==j.before_nonce||pool.toString()!==fresh.nonce||fresh.free!==j.before_free_raw||
          fresh.voucher!==j.before_voucher||used.isSome!==false||raw(terms.expiry)<=BigInt(fresh.height)+BigInt(directTip.ERA))
          throw Error('LONG_TIPPED_STATE_CHANGED');
       const era=api.registry.createType('ExtrinsicEra',{current:fresh.height,period:directTip.ERA});
       const quote=await tx.paymentInfo(id.address,{nonce:fresh.nonce,tip:openTip});
       const opening=raw(quote.partialFee.toString())+openTip,recovery=raw(j.fee_check.recovery_raw),floor=raw(j.fee_check.floor_raw);
       const free=raw(best.data.free.toString())<raw(fresh.free)?raw(best.data.free.toString()):raw(fresh.free);
       if(opening+recovery>computeFeeHeadroom||free<floor+raw(j.budget_raw)+feeReserve(opening,recovery))
        throw Error('LONG_TIPPED_FEE_UNAFFORDABLE');
       await tx.signAsync(pair,{nonce:fresh.nonce,blockHash:fresh.head,era,tip:openTip});
       if(!tx.isSigned||tx.nonce.toString()!==fresh.nonce||tx.tip.toString()!==openTip.toString()||
          acct(tx.signer.toString())!==acct(id.address)||!tx.era.isMortalEra||
          Number(tx.era.asMortalEra.period.toString())!==directTip.ERA||
          Number(tx.era.asMortalEra.phase.toString())!==fresh.height%directTip.ERA)
         throw Error('LONG_TIPPED_SIGNED_BYTES_MISMATCH');
       j.fee_check={...j.fee_check,open_raw:opening.toString(),open_tip_raw:openTip.toString(),reserve_raw:(feeReserve(opening,recovery)).toString()};save(j);
       return {tx:tx.hash.toHex(),signer:id.address,nonce:fresh.nonce,tip_raw:openTip.toString(),era_birth:fresh.height,
        era_period:directTip.ERA,era_death:fresh.height+directTip.ERA,anchor_hash:fresh.head,call_hash:quotedCallHash};
      },checkBeforeSend:async(tx,evidence)=>{
       const fresh=await snap();await requireFresh(fresh,s.height);
       const exposure=await walletExposure(fresh);
       const [best,pool,used,anchor,capacity,gate]=await Promise.all([
        api.query.system.account(id.address),api.rpc.system.accountNextIndex(id.address),
        api.query.computeChannel.usedOfferNonces(j.miner,BigInt(terms.nonce)),
        api.rpc.chain.getBlockHash(evidence.era_birth),sdk.computeChannel.readMinerCapacity(api,j.miner),sdkMultiplier(fresh)]);
       const bestHeight=(await api.rpc.chain.getHeader()).number.toNumber();
       const free=raw(best.data.free.toString())<raw(fresh.free)?raw(best.data.free.toString()):raw(fresh.free);
       if(!j.opening_signed||j.opening_signed.tx!==evidence.tx||j.channel!==quotedChannel||
          !walletInventory.zeroExposure(exposure)||fresh.nonce!==evidence.nonce||pool.toString()!==evidence.nonce||
          fresh.free!==j.before_free_raw||fresh.voucher!==j.before_voucher||used.isSome!==false||
          anchor.toHex()!==evidence.anchor_hash||bestHeight<fresh.height||bestHeight+8>=evidence.era_death||
          raw(terms.expiry)<=BigInt(bestHeight)+8n||capacity?.fits!==true||gate.sdk_fee_gate!=='READY'||
          free<raw(j.fee_check.floor_raw)+raw(j.budget_raw)+raw(j.fee_check.reserve_raw))
          throw Error('LONG_TIPPED_STATE_CHANGED');
      },broadcast:tx=>require('./opening_watch.cjs').watchOpening({tx,signer:pair,api,prepareSigned:async same=>same,sdkDist})});
     }:undefined;
     const r=await require('./long_session_workload.cjs').runLong({sdk,sdkDist,api,pair,j,filename,identity,offer,refreshOffer,beforeOpen,
      preparedChannel:()=>quotedChannel,prepareOpening,save,feeLimit:sdkFeeGuard.LIMIT,genesis:GENESIS,hex});
     if(!r.fallback){
      if(r.done&&j.channel){out({ok:true,state:j.state,channel:j.channel,turns:r.turns,long_session:true});return}
      throw Error(r.code||'LONG_SESSION_RECONCILIATION_PENDING');
     }
     j.long_fallback=r.code;
    }catch(e){if(j.channel||j.long_session?.prepared||j.long_session?.broadcast)throw e;j.long_fallback='LONG_PREFLIGHT_UNAVAILABLE'}
    terms=originalTerms;j.signed_offer=terms;feeReject=null;feeApproved=false;quotedChannel=null;quotedMethod=null;delete j.fee_check;save(j);
   }
   let directRuntime;
   if(terms){
    // Refresh miner-signed terms only for this same verified endpoint, model,
    // enclave and already authorized escrow. Lock the SDK to that exact offer,
    // instead of comparing against a second independently picked offer.
    directRuntime=await require(path.join(sdkDist,'compute-channel/direct-session-chain.js')).createDirectSessionRuntime(options);
    if(liveSpec===1014058&&currentSdk(sdkVersion())){
     // The SDK exposes a custom prepareSigned hook for direct submit (not for
     // LongSession.prepare). Preserve its original watcher and event handling;
     // change only the opening extrinsic and persist the exact signed hash.
     openTip=tipQuote?.tip??0n;directTipped=true;
     const chain=directRuntime.chain?.chain;
     if(typeof chain?.submit!=='function')throw Error('DIRECT_TIP_SDK_CONTRACT');
     const tipped=new sdk.computeChannel.FlopChainSubmitter(api,pair,true,async tx=>{
      try{
      if(!feeApproved||!directTipped||j.state!=='CHANNEL_PREPARED'||j.opening_signed||
         !directTip.isOpen(tx.method.section,tx.method.method)||tx.method.hash.toHex()!==quotedCallHash)
       throw Error('DIRECT_TIP_OPEN_INTENT_MISMATCH');
      const fresh=await snap();await requireFresh(fresh,s.height);
      const exposure=await walletExposure(fresh);
      const [best,used]=await Promise.all([api.query.system.account(id.address),api.query.computeChannel.usedOfferNonces(j.miner,BigInt(terms.nonce))]);
      if(!walletInventory.zeroExposure(exposure)||fresh.nonce!==j.before_nonce||fresh.free!==j.before_free_raw||
         fresh.voucher!==j.before_voucher||used.isSome!==false||raw(terms.expiry)<=BigInt(fresh.height)+(openTip>0n?BigInt(directTip.ERA):6n))
       throw Error('DIRECT_TIP_STATE_CHANGED');
      const era=api.registry.createType('ExtrinsicEra',{current:fresh.height,period:directTip.ERA});
      const quote=await tx.paymentInfo(id.address,{nonce:fresh.nonce,tip:openTip});
      // paymentInfo inclusion of tip differs across API versions. Add once
      // conservatively rather than under-reserve; the actual chain fee is audited.
      const opening=raw(quote.partialFee.toString())+openTip;
      const recovery=raw(j.fee_check.recovery_raw),floor=raw(j.fee_check.floor_raw);
      const free=raw(best.data.free.toString())<raw(fresh.free)?raw(best.data.free.toString()):raw(fresh.free);
      if(opening+recovery>computeFeeHeadroom||free<floor+raw(j.budget_raw)+feeReserve(opening,recovery))
       throw Error('DIRECT_TIP_FEE_UNAFFORDABLE');
      await tx.signAsync(pair,{nonce:fresh.nonce,blockHash:fresh.head,era,tip:openTip});
      if(!tx.isSigned||tx.nonce.toString()!==fresh.nonce||tx.tip.toString()!==openTip.toString()||
         acct(tx.signer.toString())!==acct(id.address)||!tx.era.isMortalEra||
         Number(tx.era.asMortalEra.period.toString())!==directTip.ERA||
         Number(tx.era.asMortalEra.phase.toString())!==fresh.height%directTip.ERA)
       throw Error('DIRECT_TIP_SIGNED_BYTES_MISMATCH');
      j.opening_signed={tx:tx.hash.toHex(),nonce:fresh.nonce,tip_raw:openTip.toString(),era_birth:fresh.height,
       era_period:directTip.ERA,era_death:fresh.height+directTip.ERA,anchor_hash:fresh.head,call_hash:quotedCallHash};
      j.fee_check={...j.fee_check,open_raw:opening.toString(),open_tip_raw:openTip.toString(),reserve_raw:(feeReserve(opening,recovery)).toString()};
      save(j);
      // Flush the journal before handing any signed bytes to the SDK watcher.
      const fd=fs.openSync(filename,'r');try{fs.fsyncSync(fd)}finally{fs.closeSync(fd)}
      return tx;
      }catch(err){
       // This custom hook is called before watchTransaction/send. If it has
       // not returned a signed transaction, no opening bytes were submitted.
       if(!j.opening_signed&&j.state==='CHANNEL_PREPARED'){
        const safe=typeof err?.message==='string'&&/^(RPC_[A-Z0-9_]+|DIRECT_TIP_[A-Z0-9_]+)$/.test(err.message)?err.message:'DIRECT_TIP_PRESIGN_ERROR';
        j.direct_tip_presign_failure=safe;j.direct_tip_rejected_channel=j.channel;delete j.channel;delete j.open_method;
        j.state='PRECOMMITTED';feeReject='FEE_'+safe;save(j);
       }
       throw err;
      }
     });
     // Use the SDK's exact original finality watcher and event mapper, but
     // allow enough time for the signed 128-block era. A 120s timeout can
     // abandon an opening that actually lands before era expiry. No resubmission.
     tipped.submitTransaction=tx=>require('./opening_watch.cjs').watchOpening({tx,signer:pair,api,prepareSigned:tipped.prepareSigned,sdkDist});
     const originalSubmit=chain.submit.bind(chain);
     chain.submit=(pallet,method,args)=>directTip.isOpen(pallet,method)?tipped.submit(pallet,method,args):originalSubmit(pallet,method,args);
    }
    directRuntime.offers=async identity=>{
     if(hex(identity.modelHash)!==terms.model_hash||identity.precision!==terms.precision)throw Error('SIGNED_READINESS_CHANGED');
     let fresh;
     try{
      fresh=await selectOffer(api,j,readyProof,{full:true,minRemaining:openTip>0n?BigInt(directTip.ERA)+12n:12n});
      j.signed_offer_refresh_source='SIGNING_RPC';
     }catch(e){
      if(e?.message!=='SIGNED_OFFER_NOT_READY')throw e;
      // The independent public probe can verify signed offers while the
      // signing connection's listing returns empty. Check once against a
      // separate, fresh, same-genesis finalized view; never sign there.
      const read=await rpcFreshness.selectReadOnly({ApiPromise,WsProvider,HttpProvider,
       preferred:rpcFreshness.HTTPS,observe:async a=>{
        if(a.genesisHash.toHex()!==GENESIS||a.runtimeVersion.specVersion.toNumber()!==liveSpec)throw Error('RPC_NETWORK_OR_RUNTIME');
        const head=await a.rpc.chain.getFinalizedHead(),at=await a.at(head);
        const height=(await a.rpc.chain.getHeader(head)).number.toNumber();
        return rpcFreshness.sample(a,{head:head.toHex(),height,at},s.height);
       }});
      try{
       fresh=await selectOffer(read.api,j,readyProof,{full:true,minRemaining:openTip>0n?BigInt(directTip.ERA)+12n:12n});
       j.signed_offer_refresh_source='INDEPENDENT_FINALIZED_READ_RPC';
      }finally{await read.api.disconnect()}
     }
     // The original signing API must still independently verify freshness,
     // unused offer nonce, expiry, capacity, exact opening args and fees
     // in beforeOpen, before the official SDK signs anything.
     terms=fresh.terms;j.signed_offer=terms;save(j);
     return [fresh.offer];
    };
   }
   // Keep only fixed method/outcome/HTTP code, not raw SDK errors, prompts,
   // signatures, headers or session keys. The SDK may wrap the first failure
   // in a later RPC recovery failure, so capture the first transport stage.
   if(directRuntime){
    const trace=j.sdk_transport_trace=[];
    const mark=(method,outcome,error)=>{
     const entry={method,outcome};
     if(error){
      const m=String(error?.message||'');
      const code=Number(error?.status??error?.statusCode??m.match(/(?:HTTP\s+|→\s*)([45]\d{2})\b/)?.[1]);
      if(Number.isInteger(code)&&code>=400&&code<=599)entry.http_status=code;
      entry.failure=sdkFeeGuard.classifySdkError(error);
     }
     if(trace.length<16){trace.push(entry);try{save(j)}catch{ /* Diagnostics must not change execution. */ }}
    };
    const wrap=(obj,name,method)=>{
     const fn=obj[name];if(typeof fn!=='function')return;
     obj[name]=async function(...args){mark(method,'STARTED');try{const value=await fn.apply(this,args);mark(method,'RETURNED');return value;}
      catch(error){mark(method,'FAILED',error);throw error}};
    };
    wrap(directRuntime,'info','INFO');wrap(directRuntime,'open','OPEN');
    const make=directRuntime.transport;
    directRuntime.transport=function(...args){const transport=make.apply(this,args);wrap(transport,'serveTurn','TURN');wrap(transport,'recordAck','ACK');return transport};
   }
   result=await sdk.runDirectSession(options,directRuntime);
  }catch(e){
   // Only an explicit documented pre-broadcast hook rejection, with no
   // prepared channel, can return to the unsigned precommit.
   if(feeReject&&['PRECOMMITTED','SDK_STARTED'].includes(j.state)&&!j.channel&&(!multiplierRuntime(liveSpec)||feeReject!=='FEE_HOOK_NOT_VERIFIED')){
    j.state='PRECOMMITTED';j.fee_check={...(j.fee_check||{}),code:feeReject};save(j);
    throw Error(feeReject);
   }
   j.sdk_error_phase=j.state;
   const typed=typeof e?.message==='string'&&/^(RPC_[A-Z0-9_]+|DIRECT_TIP_[A-Z0-9_]+)$/.test(e.message)?e.message:null;
   if(typed)j.sdk_open_stage_error=typed;
   j.sdk_error_code=typed?.startsWith('RPC_')&&j.state==='PRECOMMITTED'?typed:sdkFeeGuard.classifySdkError(e);
   const cause=directTip.safeCause(e);if(cause)j.opening_sdk_cause=cause;
   const diagnostic=sdkFeeGuard.directDiagnostics(sdk,e);
   if(diagnostic)j.sdk_direct_diagnostics=diagnostic;
   save(j);
   throw Error(j.sdk_error_code);
  }
  if(terms&&hex(result.channelId)!==j.channel)throw Error('SIGNED_CHANNEL_RESULT_MISMATCH');
  j.state='SDK_RETURNED';j.reported_tx=hex(result.settleTx||result.settlement?.txHash);if(typeof result.reply==='string')j.reply=result.reply.slice(0,16000);save(j);
  out({ok:true,state:j.state,channel:j.channel,reported_tx:j.reported_tx});
 }finally{await api.disconnect()}
}
main().then(()=>process.exit(0)).catch(e=>{
 if(Array.isArray(e.rpc_reports))rpcReports=e.rpc_reports;
  const result={ok:false,code:/^[A-Z_]+$/.test(e.message)?e.message:(mode==='run'?sdkFeeGuard.classifySdkError(e):'SDK_OR_RPC_ERROR')};
 if(mode==='run'){result.run_stage=runStage;result.error_type=['Error','TypeError','RangeError','RpcError','SyntaxError','TimeoutError','AbortError'].includes(e.name)?e.name:'OTHER';}
 if(maintenance){
  result.stage=maintenanceStage;
  result.error_type=['Error','TypeError','RangeError','RpcError','SyntaxError'].includes(e.name)?e.name:'OTHER';
  if(maintenanceStage==='BROADCAST'){
   if(Number.isSafeInteger(e.code))result.rpc_code=e.code;
   result.outcome='UNKNOWN_RECONCILE_BEFORE_RETRY';
  }
  // Only public read-only stages can show a bounded sanitized error message.
  if(['CONNECT','IDENTITY','FINALIZED_SNAPSHOT','GUARD','REMARK_METADATA','QUOTE','HISTORICAL_BLOCK','HISTORICAL_AND_CURRENT_STATE','PRIOR_CHANNELS','EVIDENCE_GATE','PUBLIC_CODEC_PREFLIGHT','PUBLIC_CODEC_FEE_QUERY','POST_SIGN_SNAPSHOT','SIGNED_QUOTE','FINAL_EVIDENCE_GATE'].includes(maintenanceStage)){
   result.detail=String(e.message||'').replace(/0x[0-9a-f]{8,}/gi,'[hex]').replace(/[1-9A-HJ-NP-Za-km-z]{42,}/g,'[value]').replace(/https?:\/\/\S+|wss?:\/\/\S+/g,'[endpoint]').slice(0,240);
  }
 }
 out(result);process.exit(1)
});
