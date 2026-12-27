'use strict';
// Buy at most one signed-offer channel for a bounded operational review with distinct actionable stages.
// Never execute model output, recycle funds, pad prompts, or generate dummy turns.
const path=require('node:path');
const fs=require('node:fs');
const {classifySdkError}=require('./sdk_fee_guard.cjs');
const MAX_TURNS=6, MAX_OUTPUT=2048;
function envelope(model,messages,cap){return {version:'flop.chat-turn.v2',model,messages,max_tokens:Math.min(MAX_OUTPUT,cap)}}
function reviewFollowup(){return 'Now critically review the preceding operational note against the supplied measured facts. Identify incorrect assumptions, distinguish actual settled compute from token transfers and estimate-only fees, and produce a prioritized verification checklist for the next testnet operator handoff. Include only actionable findings; do not propose new payments or eligibility workarounds.'}
function followup(i){
 if(i===0)return reviewFollowup();
 if(i===1)return 'Design a concrete regression-test matrix for the observed claim and settlement failures. For each test specify input, expected result, evidence to retain and what would falsify the hypothesis.';
 if(i===2)return 'Review the proposed test matrix for observable failure modes, particularly signer-independent status GET, offer expiry, and fee versus actual verified computation. Identify only uncovered cases.';
 if(i===3)return 'Prioritize the previously identified issues by severity and implementation dependency. Produce a short verification sequence using genuine read-only observations and a rollback condition for every proposed change.';
 return finalReview();
}
function finalReview(){return 'Synthesize the original evidence and the critical review into a concise engineering action plan. For each proposed change give the minimal reproducible regression scenario, the acceptance evidence, and a rollback or stop condition. Resolve any contradictions and omit redundant analysis. Do not execute actions or suggest eligibility workarounds.'}
function safeFailure(e){
 const code=typeof e?.code==='string'&&/^[A-Z_0-9]{1,80}$/.test(e.code)?e.code:null;
 if(code)return code;
 const m=String(e?.message??'');
 if(/^LONG_[A-Z_0-9]+$/.test(m))return m;
 const cls=classifySdkError(e);return cls==='SDK_OR_RPC_ERROR'?'LONG_SESSION_UNAVAILABLE':cls;
}
async function runLong({sdk,sdkDist,api,pair,j,filename,identity,offer,refreshOffer,beforeOpen,preparedChannel,prepareOpening,save,feeLimit,genesis,hex,modules}){
 const catalog=modules?.catalog??require(path.join(sdkDist,'compute-channel/direct-catalog.js'));
 const createRuntime=modules?.createRuntime??require(path.join(sdkDist,'compute-channel/long-session-chain.js')).createLongSessionRuntime;
 const decode=modules?.decode??require(path.join(sdkDist,'compute-channel/transport-http.js')).decodeTextTurnOutput;
 const cc=sdk.computeChannel; let session,prepared=false,broadcast=false,openCount=0,turns=0,totalTokens=0n,aggregate=0n;
 let phase='CATALOG';
 const result={mode:'LONG_SESSION',channel:null,turns:0,prepared:false,broadcast:false};
 function store(){j.long_session={mode:'LONG_SESSION',turns,output_tokens:String(totalTokens),aggregate_gn:String(aggregate),prepared,broadcast};save(j)}
 try{
  const models=await catalog.fetchCatalog('https://gateway.testnet.flop.network',fetch);
  const entry=models.find(r=>r.id===j.model);if(!entry)throw Error('LONG_MODEL_MISSING');
  const model=catalog.directModelFromCatalog(entry,j.miner,Date.now());
  for(const k of ['requestedSlug','registryModel','registryVersion','backendModelName','precision'])if(model.identity[k]!==identity[k])throw Error('LONG_MODEL_MISMATCH');
  for(const k of ['modelHash','decodePolicyHash'])if(hex(model.identity[k])!==hex(identity[k]))throw Error('LONG_MODEL_MISMATCH');
  const cap=Math.min(MAX_OUTPUT,model.maxOutputTokens); if(cap<128)throw Error('LONG_OUTPUT_CAP');
  const amount=BigInt(j.budget_raw);
  const turnsAllowed=Math.min(MAX_TURNS,Number(offer.terms.max_turns??MAX_TURNS));if(!Number.isSafeInteger(turnsAllowed)||turnsAllowed<2)throw Error('LONG_TURN_LIMIT');
  const base=new cc.FlopChainSubmitter(api,pair,true);
  // Native journal records the exact signed hash before send; mirror only its public channel ID in the existing ledger immediately before broadcast.
  const submitter={payer:base.payer,waitsForFinality:true,submit:()=>{throw Error('LONG_UNJOURNALED_SUBMIT')},prepare:async(pallet,method,args)=>{
    if(prepared||pallet!=='computeChannel'||!['openChannelWithOffer','openChannelWithProfiledOffer'].includes(method))throw Error('LONG_ONE_SIGNED_OPEN_ONLY');
    await beforeOpen(method,args); const cid=preparedChannel();if(!cid)throw Error('LONG_CHANNEL_UNVERIFIED');
    const tx=prepareOpening?await prepareOpening(pallet,method,args):await base.prepare(pallet,method,args);prepared=true;store();
    return {...tx,send:async()=>{if(broadcast||j.channel)throw Error('LONG_ONE_BROADCAST_ONLY');j.channel=cid;j.open_method=method;j.state='CHANNEL_PREPARED';j.long_open_tx=tx.txHash;if(tx.openingEvidence){j.opening_signed=tx.openingEvidence;}broadcast=true;store();if(tx.openingEvidence){const fd=fs.openSync(filename,'r');try{fs.fsyncSync(fd)}finally{fs.closeSync(fd)}}return tx.send()}};
  }};
  // One durable native journal is recovered on each invocation under the SDK's per-payer lock.
  const dir=path.join(path.dirname(filename),'long-session-native');fs.mkdirSync(dir,{mode:0o700,recursive:true});
  const journal=new cc.FileSpendJournal(dir,genesis,base.payer);
  const worst=en=>catalog.worstCaseTurnGn(model.price,model.contextLength,en);
  const cfg={api,submitter,journal,miner:j.miner,endpoint:j.endpoint,modelIdentity:identity,windowSeconds:900,minOfferWindowSeconds:360,maxLockSeconds:14400,maxChannelPlanck:amount,minChannelPlanck:amount,topUpPlanck:'required',budgetPlanck:amount,maxFeeMultiplierRaw:feeLimit,maxTurns:turnsAllowed,worstCaseTurnGn:worst,turnTimeoutSeconds:180,indexerUrl:offer.terms.indexer,walletEvidence:true,beforeSpend:async(kind)=>{if(kind!=='open'||openCount++!==0||j.channel)throw Error('LONG_ONE_SIGNED_OPEN_ONLY')}};
  // The SDK journal has a lifetime debit, whereas this existing job authorizes
  // only the current attempt's escrow. Set the cumulative ceiling after the
  // journal's own exclusive lock has been acquired. The per-channel ceiling
  // and beforeSpend still prevent additional opens or top-ups.
  const acquire=journal.acquire.bind(journal);journal.acquire=async()=>{await acquire();try{cfg.budgetPlanck=BigInt(journal.state().debited)+amount}catch(e){await journal.release();throw e}};
  phase='RUNTIME';const rt=await createRuntime(cfg);rt.unconsented=null;rt.requestOffer=undefined;
  const trace=j.long_trace=[];
  function mark(stage,outcome,e){const entry={stage,outcome};if(e){entry.failure=safeFailure(e);const code=Number(e?.status??e?.statusCode??String(e?.message??'').match(/(?:HTTP\s+|→\s*)([45]\d{2})\b/)?.[1]);if(Number.isInteger(code)&&code>=400&&code<=599)entry.http_status=code;}if(trace.length<24){trace.push(entry);save(j)}}
  function wrap(obj,name,stage){const f=obj[name];if(typeof f!=='function')return;obj[name]=async function(...args){mark(stage,'STARTED');try{const v=await f.apply(this,args);mark(stage,'RETURNED');return v}catch(e){mark(stage,'FAILED',e);throw e}}}
  wrap(rt,'info','INFO');
  if(typeof rt.connect==='function'){const connect=rt.connect;rt.connect=async function(...args){mark('CONNECT','STARTED');try{const t=await connect.apply(this,args);mark('CONNECT','RETURNED');wrap(t,'serveTurn','TURN');wrap(t,'recordAck','ACK');return t}catch(e){mark('CONNECT','FAILED',e);throw e}}}
  rt.offers=async()=>{const next=await refreshOffer();return [next.offer]};
  cfg.runtime=rt;
  phase='SESSION_OPEN';session=await cc.LongSession.open(cfg);
  const messages=[{role:'user',content:j.prompt+' For this operator review, apply the published FLOP testnet rule that agent Voucher is capped by verified G_n times 0.00000002 FLOP, not escrow. Distinguish actual miner payout, execution, fees, finality, and voucher accrual. Produce a detailed evidence-based review with concrete failure diagnostics and a prioritized action checklist for the operator; identify unknowns rather than inventing facts.'}];
  const first=envelope(j.model,messages,cap);
  // Native preview checks the exact offer, calibrated allowance, model and tariff without signing.
  phase='PREVIEW';const pre=await session.previewTurn(first);if(!pre||!['openChannelWithOffer','openChannelWithProfiledOffer'].includes(pre.method)||BigInt(pre.amount)!==amount)throw Error('LONG_PREVIEW_UNAVAILABLE');
  j.long_session_plan={turns:turnsAllowed,max_output:cap,first_worst_gn:String(worst(first)),method:pre.method};save(j);
  for(let i=0;i<turnsAllowed;i++){
    const en=envelope(j.model,messages,cap);
    // If a new request would require another channel or top-up, close and settle the verified prefix instead.
    if(i){try{const next=await session.previewTurn(en);if(next!==null){j.long_stop='ADDITIONAL_SPEND_REQUIRED';break}}catch{j.long_stop='SECOND_TURN_NOT_ADMITTED';break}}
    phase='TURN';const turn=await session.turn(en,{requestId:path.basename(filename)+':'+i});
    if(turn.replayed||turn.channelId!==j.channel)throw Error('LONG_CHANNEL_RESULT_MISMATCH');
    const receipt=turn.receipt;turns++;totalTokens+=BigInt(receipt.completionTokens??0);aggregate+=BigInt(receipt.gN);
    const reply=Buffer.from(decode(receipt.output)).toString('utf8');
    j.output_tokens=String(totalTokens);j.verified_output_hash=hex(receipt.hOut);j.verified_output_base64=Buffer.from(receipt.output).toString('base64');j.state='OUTPUT_VERIFIED';
    // Keep the actual review as a useful operator artifact; its content is untrusted, never executed.
    j.long_review=[...(j.long_review??[]),reply.slice(0,16000)];store();
    if(i+1<turnsAllowed){if(!reply.trim())break;messages.push({role:'assistant',content:reply},{role:'user',content:i+2===turnsAllowed?finalReview():followup(i)})}
  }
  phase='CLOSE';const report=await session.close();session=null;
  j.long_close={unresolved:report.unresolved.length,channels:report.channels.map(c=>({channel:c.channel,state:c.state,turns:c.turns}))};
  if(j.channel){j.state='SDK_RETURNED';store();return {...result,channel:j.channel,turns,prepared,broadcast,done:true}}
  throw Error('LONG_NO_CHANNEL');
 }catch(e){
  j.long_failure_phase=phase;j.long_error=safeFailure(e);store();
  if(session)try{const report=await session.close();j.long_close={unresolved:report.unresolved.length,channels:report.channels.map(c=>({channel:c.channel,state:c.state,turns:c.turns}))};}catch{};
  j.long_error=safeFailure(e);store();
  // Fall back ONLY before any transaction has been prepared and before any broadcast.
  if(!prepared&&!broadcast&&!j.channel)return {...result,fallback:true,code:j.long_error};
  return {...result,channel:j.channel??null,turns,prepared,broadcast,done:false,code:j.long_error};
 }
}
module.exports={runLong,envelope,reviewFollowup,MAX_TURNS,MAX_OUTPUT};
