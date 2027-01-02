const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {exportWallets}=require('./wallet_backup.cjs');
test('existing wallet export is local, private, ordered and duplicate-safe',()=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'flop-backup-test-'));
 try{
  const dirs=['a','b'].map((addr,i)=>{
   const d=path.join(root,addr);fs.mkdirSync(d);
   fs.writeFileSync(path.join(d,'agent-identity.json'),JSON.stringify({address:addr,key_type:'sr25519',purpose:'FLOP_TESTNET_ONLY'}));
   fs.writeFileSync(path.join(d,'agent-key.json'),JSON.stringify({address:addr,encoding:{content:['pkcs8','sr25519'],type:['none']},encoded:Buffer.from(addr).toString('base64')}));
   fs.writeFileSync(path.join(d,'agent-password'),'dummy');
   return d;
  });
  const crypto={decodeAddress:x=>Buffer.from(x),base64Decode:x=>Buffer.from(x,'base64'),decodePair:(_,bytes)=>({publicKey:bytes,secretKey:Buffer.alloc(64,1)}),sr25519Sign:()=>Buffer.alloc(64),sr25519Verify:()=>true};
  const r=exportWallets(dirs,crypto,root);
  assert.equal(r.count,2);
  assert.equal(fs.statSync(r.file).mode&0o777,0o600);
  assert.equal(fs.statSync(r.folder).mode&0o777,0o700);
  assert.match(fs.readFileSync(r.file,'utf8'),/^私钥1: 0x[0-9a-f]{128}\n地址1: a\n\n私钥2: 0x[0-9a-f]{128}\n地址2: b\n$/);
  assert.throws(()=>exportWallets([dirs[0],dirs[0]],crypto,root),/DUPLICATE/);
  assert.throws(()=>exportWallets(dirs,{...crypto,sr25519Verify:()=>false},root),/VERIFICATION_FAILED/);
 }finally{fs.rmSync(root,{recursive:true,force:true})}
});
