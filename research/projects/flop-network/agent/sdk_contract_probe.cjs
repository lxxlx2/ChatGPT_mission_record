// Static inspection of installed official CLI dependencies, no SDK execution.
const fs=require('node:fs'),path=require('node:path'),{createRequire}=require('node:module');
const [cli]=process.argv.slice(2);
function packageRoot(entry,name){
 let dir=path.dirname(fs.realpathSync(entry));
 for(;;){
  const p=path.join(dir,'package.json');
  if(fs.existsSync(p)){const meta=JSON.parse(fs.readFileSync(p,'utf8'));if(meta.name===name)return {dir,meta}}
  const parent=path.dirname(dir);if(parent===dir)throw Error('PACKAGE_ROOT_UNVERIFIED');dir=parent;
 }
}
try{
 const entry=fs.realpathSync(cli),req=createRequire(entry);
 const {dir,meta}=packageRoot(req.resolve('@flop-labs/sdk'),'@flop-labs/sdk');
 const files=[];
 function walk(p,depth){
  if(depth>7||files.length>=500)return;
  for(const e of fs.readdirSync(p,{withFileTypes:true})){
   if(e.isSymbolicLink()||e.name==='node_modules')continue;
   const q=path.join(p,e.name);
   if(e.isDirectory())walk(q,depth+1);
   else if(e.isFile()&&e.name.endsWith('.d.ts')&&fs.statSync(q).size<=1000000)files.push(q);
  }
 }
 walk(dir,0);
 const markers=['LongSession','LongSessionOptions','DirectSessionOptions','beforeOpen','onPrepared','onVerified','maxFeeMultiplierRaw','maxTurns','maxDuration','maxFlop','chatTurn','openLongSession','resume','close','settle','checkpoint','onChannelOpened'];
 const hits={};
 for(const marker of markers)hits[marker]=[];
 for(const p of files){
  const lines=fs.readFileSync(p,'utf8').split(/\r?\n/);
  for(const m of markers)for(let i=0;i<lines.length&&hits[m].length<4;i++){
   if(new RegExp('\\b'+m+'\\b').test(lines[i]))hits[m].push({file:path.relative(dir,p),line:i+1,declaration:lines.slice(Math.max(0,i-1),i+3).join('\n').trim().slice(0,600)});
  }
 }
 console.log(JSON.stringify({code:'STATIC_SDK_DECLARATIONS',sdk_version:meta.version,declarations:files.length,markers:hits,
  conclusion:'Declaration availability only. No lifecycle, runtime or payment compatibility verified.'},null,2));
}catch(e){console.log(JSON.stringify({code:'SDK_CONTRACT_UNAVAILABLE'}));process.exitCode=1}
