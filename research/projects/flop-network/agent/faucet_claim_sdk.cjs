// Official D10 async claim protocol; preserve receipt before polling.
// One POST only, no retry on rate limits, no redirects or raw error dumps.
const fs = require('node:fs');
const path = require('node:path');
const {createRequire} = require('node:module');
const ENDPOINT = 'https://faucet.flop.network';
const GENESIS = '0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
const emit = value => { console.log(JSON.stringify(value)); };
const safeCode = v => typeof v === 'string' && /^[A-Za-z0-9_.:-]{1,100}$/.test(v) ? v : undefined;
const hash = v => typeof v === 'string' && /^0x[0-9a-fA-F]{64}$/.test(v) ? v : undefined;
function classify(http, body, retryHeader) {
  const parsedDate=Date.parse(retryHeader||'');
  const retry = /^\d{1,9}$/.test(retryHeader || '') ? Number(retryHeader) :
    Number.isFinite(parsedDate)?Math.max(0,Math.ceil((parsedDate-Date.now())/1000)):undefined;
  const fields = {http_status:http,retry_after_seconds:retry};
  const tx = hash(body?.txHash || body?.tx_hash);
  if (http===202 && body?.status==='pending' && typeof body.receipt==='string' &&
      /^0x[0-9a-f]{32}$/.test(body.receipt) && !tx)
    return {...fields,status:'pending',receipt:body.receipt,outcome:'accepted'};
  if (http===200 && ['included','finalized'].includes(body?.status) && tx)
    return {...fields,status:body.status,tx_hash:tx,finalized:body.status==='finalized',outcome:'accepted'};
  const reason=safeCode(body?.reason), action=safeCode(body?.action);
  const queue=safeCode(body?.queue);
  if (http===503 && reason==='faucet_busy' && !tx && !body?.receipt)
    return {...fields,status:http,reason,action,queue,code:'FAUCET_REFUSED',outcome:'refused',retryable:true};
  if (http===502 && ['transfer_failed','transfer_preparation_failed'].includes(reason) && !tx && !body?.receipt)
    return {...fields,status:http,reason,action,code:'FAUCET_REFUSED',outcome:'refused',retryable:true};
  return {...fields,status:http,reason,action,queue,tx_hash:tx,
    code:http===429?'RATE_LIMITED':'FAUCET_OUTCOME_UNKNOWN',outcome:'unknown',retryable:true};
}
async function main() {
  const [root, address, nonce] = process.argv.slice(2);
  if (!/^(0|[1-9][0-9]{0,18})$/.test(nonce||'')) throw Error('BAD_NONCE');
  const req=createRequire(path.join(root,'runtime-1014058-sdk019','package.json'));
  const sdk=req('@flop-labs/sdk');
  const sdkreq=createRequire(req.resolve('@flop-labs/sdk'));
  const deps=createRequire(sdkreq.resolve('@polkadot/api'));
  const {Keyring}=deps('@polkadot/keyring');
  const {cryptoWaitReady,decodeAddress}=deps('@polkadot/util-crypto');
  const chain=await sdk.getFaucetChainInfo({network:'testnet',endpoint:ENDPOINT,timeout:15000});
  if(chain.network!=='testnet'||chain.genesisHash!==GENESIS||chain.asyncClaims!==true) {
    emit({code:'FAUCET_CHAIN_OR_ASYNC_UNVERIFIED',outcome:'unknown'});return;
  }
  const keyfile=path.join(root,'agent-key.json');
  if(fs.statSync(keyfile).mode&0o077)throw Error('KEY_PERMISSIONS');
  await cryptoWaitReady();
  const pair=new Keyring({type:'sr25519'}).addFromJson(JSON.parse(fs.readFileSync(keyfile,'utf8')));
  if(!Buffer.from(pair.addressRaw).equals(Buffer.from(decodeAddress(address))))throw Error('SIGNER_MISMATCH');
  pair.decodePkcs8(process.env.FLOP_KEY_PASSWORD);
  const signature='0x'+Buffer.from(pair.sign(new TextEncoder().encode(sdk.d10AgentClaimMessage(address,nonce)))).toString('hex');
  delete process.env.FLOP_KEY_PASSWORD;
  const r=await fetch(ENDPOINT+'/v1/testnet/agent-claims',{method:'POST',redirect:'error',
    headers:{'Content-Type':'application/json'},body:JSON.stringify({address,nonce,signature,async:true}),signal:AbortSignal.timeout(30000)});
  let body={}; try{body=await r.json()}catch{}
  emit(classify(r.status,body,r.headers.get('retry-after')));
}
if(require.main===module) main().catch(e=>{
  // No raw exception text: credentials, signed payloads and private receipts never enter logs.
  emit({code:'FAUCET_CLIENT_ERROR',outcome:'unknown',diagnostic:safeCode(e?.cause?.code)||safeCode(e?.name)||'UNKNOWN'});
  process.exitCode=1;
});
module.exports={classify};
