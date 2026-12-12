// Read-only finalized Testnet model policy lookup using the locally installed official CLI dependencies.
const fs=require('node:fs');
const {createRequire}=require('node:module');
const GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
const MODEL='0x263622e42364eb7f21c7442027822c67cb37bb424232eff0803a0e9394e7d087';
const POLICY='0x863c99fbfccf08487842655a10f1994e3c5f1f6f70f0fc9370285d7f912d8d9f';
async function main(){
  const cli=process.argv[2];
  if(!cli)throw Error('CLI_PATH_REQUIRED');
  const req=createRequire(fs.realpathSync(cli));
  let lib;try{lib=req('@polkadot/api');}catch{lib=createRequire(req.resolve('@flop-labs/sdk'))('@polkadot/api');}
  const {ApiPromise,WsProvider,HttpProvider}=lib;
  const mode=process.argv[3]||'https';
  if(!['https','ws'].includes(mode))throw Error('INVALID_TRANSPORT');
  const provider=mode==='https'?new HttpProvider('https://testnet.flop.network/'):new WsProvider('wss://testnet.flop.network', 10000);
  let api;
  try{
    api=await ApiPromise.create({provider,noInitWarn:true});
    if(api.genesisHash.toHex()!==GENESIS)throw Error('GENESIS_MISMATCH');
    const head=await api.rpc.chain.getFinalizedHead();
    const header=await api.rpc.chain.getHeader(head);
    const at=await api.at(head);
    const raw=await at.query.modelRegistry.allowedDecodePolicies(MODEL);
    const allowed=raw.isSome?Array.from(raw.unwrap(),x=>x.toHex()):[];
    const registry=await at.query.modelRegistry.models(MODEL);
    const present=registry.isSome===true;
    const match=present&&allowed.includes(POLICY);
    console.log(JSON.stringify({status:match?'FINALIZED_POLICY_ALLOWLIST_MATCH':'POLICY_OR_MODEL_NOT_CONFIRMED',
      transport:mode,genesis:GENESIS,block:header.number.toString(),block_hash:head.toHex(),model_hash:MODEL,policy_hash:POLICY,
      allowed,model_present:present,registry:present?registry.unwrap().toJSON():null,
      modelpack_verity_root_verified:false,provider_ready:false},null,2));
    if(!match)process.exitCode=2;
  }finally{if(api)await api.disconnect();else await provider.disconnect();}
}
const timer=setTimeout(()=>{console.error('READ_ONLY_RPC_TIMEOUT');process.exit(3)},60000);
main().catch(e=>{console.error(String(e.message||e));process.exitCode=1}).finally(()=>clearTimeout(timer));
