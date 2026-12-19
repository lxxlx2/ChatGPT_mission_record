// Local export of already-existing dedicated Testnet wallet(s).
// No wallet generation, network, claims, jobs, or writes to runtime state.
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {createRequire}=require('node:module');

function same(a,b){return Buffer.from(a).equals(Buffer.from(b))}
function readWallet(dir,{decodeAddress,base64Decode,decodePair,sr25519PairFromSeed,sr25519Sign,sr25519Verify}){
 const identity=JSON.parse(fs.readFileSync(path.join(dir,'agent-identity.json'),'utf8'));
 const key=JSON.parse(fs.readFileSync(path.join(dir,'agent-key.json'),'utf8'));
 const pw=fs.readFileSync(path.join(dir,'agent-password'),'utf8').trim();
 if(identity.purpose!=='FLOP_TESTNET_ONLY'||identity.key_type!=='sr25519'||
    !Array.isArray(key.encoding?.content)||!key.encoding.content.includes('sr25519')||!pw||
    !same(decodeAddress(identity.address),decodeAddress(key.address)))throw Error('WALLET_IDENTITY_MISMATCH');
 const encoded=key.encoded.startsWith('0x')?Buffer.from(key.encoded.slice(2),'hex'):base64Decode(key.encoded);
 let pair=decodePair(pw,encoded,key.encoding.type);
 if(pair.secretKey.length===32)pair=sr25519PairFromSeed(pair.secretKey);
 if(pair.secretKey.length!==64||!same(pair.publicKey,decodeAddress(identity.address)))throw Error('KEY_ADDRESS_MISMATCH');
 const m=Buffer.from('FLOP offline backup verification');
 if(!sr25519Verify(m,sr25519Sign(m,pair),pair.publicKey))throw Error('KEY_VERIFICATION_FAILED');
 return {address:identity.address,secret:Buffer.from(pair.secretKey).toString('hex'),publicKey:Buffer.from(pair.publicKey).toString('hex'),key};
}
function exportWallets(dirs,crypto,home=os.homedir()){
 const rows=dirs.map(dir=>readWallet(dir,crypto));
 if(!rows.length||new Set(rows.map(x=>x.publicKey)).size!==rows.length)throw Error('DUPLICATE_OR_EMPTY_WALLETS');
 const folder=fs.mkdtempSync(path.join(home,'.flop-wallet-backup-'));
 fs.chmodSync(folder,0o700);
 const file=path.join(folder,'wallets.txt');
 try{
  fs.writeFileSync(file,rows.map((r,i)=>'私钥'+(i+1)+': 0x'+r.secret+'\n地址'+(i+1)+': '+r.address+'\n').join('\n'),{mode:0o600,flag:'wx'});
  for(let i=0;i<rows.length;i++)fs.writeFileSync(path.join(folder,'wallet-'+(i+1)+'.json'),JSON.stringify(rows[i].key,null,2)+'\n',{mode:0o600,flag:'wx'});
 }catch(e){fs.rmSync(folder,{recursive:true,force:true});throw e}
 return {count:rows.length,file,folder,addresses:rows.map(x=>x.address)};
}
async function main(){
 const cli=fs.realpathSync(process.argv[2]);
 const req=createRequire(cli),sdkreq=createRequire(req.resolve('@flop-labs/sdk'));
 const deps=createRequire(sdkreq.resolve('@polkadot/api'));
 const util=deps('@polkadot/util-crypto');
 // decodePair is exported by its decode submodule, not the pair index.
 const {decodePair}=deps('@polkadot/keyring/pair/decode');
 if(!await util.cryptoWaitReady())throw Error('CRYPTO_NOT_READY');
 const dirs=process.argv.slice(3);
 const result=exportWallets(dirs.length?dirs:[path.join(os.homedir(),'.local/share/flop-agent')],{...util,decodePair});
 console.log('EXPORT_SUCCESS count='+result.count);
 console.log('FILE='+result.file);
 result.addresses.forEach((x,i)=>console.log('地址'+(i+1)+': '+x));
}
if(require.main===module)main().catch(()=>{console.error('EXPORT_FAILED (no secret output)');process.exitCode=1});
module.exports={readWallet,exportWallets};
