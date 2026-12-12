import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const script = fs.readFileSync(new URL('../mission_agent/mission_control/static/frank_research.js',import.meta.url),'utf8');
const app = fs.readFileSync(new URL('../mission_agent/mission_control/static/app.js',import.meta.url),'utf8');
const formatters = app.slice(app.indexOf('function decimalDisplay'),app.indexOf('const short'));
function browser(fetcher, clock=Date) {
  const elements = new Map();
  const get = id => {
    if (!elements.has(id)) elements.set(id,{value:'',textContent:'',innerHTML:'',disabled:false,events:{},
      addEventListener(name,fn){this.events[name]=fn;},click(){return this.events.click?.();}});
    return elements.get(id);
  };
  const calls=[];
  const context={document:{getElementById:get},fetch:async(path,opts)=>{
    calls.push({path,opts});
    return {ok:true,json:async()=>fetcher(path,opts)};
  },crypto:{randomUUID:()=> 'unique-key'},Date:clock,Map,JSON,String,Number,Math,
  encodeURIComponent,setTimeout:fn=>{fn();}};
  context.window=context;
  vm.runInNewContext(formatters,context);
  vm.runInNewContext(script,context);
  return {get,calls,tick:context.frankSourceRefreshAge};
}
const wait = async () => {for(let n=0;n<30;n++) await new Promise(resolve=>setImmediate(resolve));};
const positions = (mint='mint-A',next=null) => ({status:'OK',current_balance_verified:true,
  snapshot_id:'snapshot-A',observed_at:Date.now()/1000,age_seconds:'1',native_sol:{ui_amount:'0.5'},
  programs:[],account_count:75,mint_count:75,total_matching:75,returned:1,next_cursor:next,
  rows:[{mint,ui_amount:'18446744073709551615.123',account_count:2,model_state:'CLOSED',chain_state:'NONZERO'}]});

test('new source controls do not request source or local state on startup',()=>{
  const b=browser(()=>{throw Error('must not run');});
  assert.equal(b.calls.length,0);
});
test('a reloaded page discovers a persisted interrupted first capture and resumes only on click',async()=>{
  let resumed=false;
  const b=browser(path=>path==='/api/frank-balance-refresh/resume'?
    (resumed=true,{job_id:'saved-task',state:'DONE',errors:[]}):
    {status:'UNAVAILABLE',reason:'BALANCE_SNAPSHOT_NOT_PRESENT',rows:null,
     latest_refresh_attempt:{job_id:'saved-task',state:resumed?'DONE':'PAUSED'}});
  b.get('frank-source-resume').disabled=true;
  b.get('frank-source-read').click();await wait();
  assert.equal(b.calls.some(c=>c.opts.method==='POST'),false);
  assert.equal(b.get('frank-source-resume').disabled,false);
  b.get('frank-source-resume').click();await wait();
  const posts=b.calls.filter(c=>c.opts.method==='POST');
  assert.equal(posts.length,1);
  assert.equal(posts[0].path,'/api/frank-balance-refresh/resume');
  assert.equal(JSON.parse(posts[0].opts.body).refresh_id,'saved-task');
});
test('explicit balance refresh posts once; subsequent status, market and positions are read-only',async()=>{
  const b=browser(path=>path.includes('balance-refresh')?{job_id:'jobA',state:'DONE',progress:{},errors:[]}:
    path.startsWith('/api/frank-positions')?positions():{rows:[],next_cursor:null});
  b.get('frank-source-balance').click(); await wait();
  assert.equal(b.calls.filter(c=>c.opts.method==='POST').length,1);
  assert.equal(b.calls[0].path,'/api/frank-balance-refresh');
  assert.ok(b.calls.slice(1).every(c=>c.opts.headers['X-Frank-Research-Read']==='1'));
  assert.match(b.get('frank-source-rows').innerHTML,/18446744073709551615\.123/);
  assert.match(b.get('frank-source-rows').innerHTML,/>18446744073709551615\.12<\/td>/);
  assert.match(b.get('frank-source-summary').textContent,/75/);
  assert.equal(b.calls.some(c=>/quote|cluster-analysis/.test(c.path)),false);
});
test('signals refresh explicitly selects signals; USD is never labelled USDC',async()=>{
  const b=browser(path=>path.includes('market-refresh')?{job_id:'market',state:'DONE',errors:[]}:
    path.startsWith('/api/frank-positions')?positions():{rows:[{mint:'mint-A',status:'OK',price_usd:'0.123',observed_at:Date.now()/1000}],next_cursor:null});
  b.get('frank-source-signals').click(); await wait();
  assert.equal(JSON.parse(b.calls[0].opts.body).scope,'signals');
  assert.match(b.get('frank-source-rows').innerHTML,/0\.123 USD\/token/);
  assert.match(b.get('frank-source-rows').innerHTML,/>0\.12 USD\/token/);
  assert.doesNotMatch(b.get('frank-source-rows').innerHTML,/USDC/);
});
test('next page stays reachable and all market pages are consumed without total cap',async()=>{
  const b=browser(path=>path.startsWith('/api/frank-positions')?
    (path.includes('cursor=')?positions('mint-B'):positions('mint-A','p2')):
    path.includes('cursor=m2')?{rows:[{mint:'mint-A',status:'OK',price_usd:'9',observed_at:Date.now()/1000}],next_cursor:null}:
      {rows:[],next_cursor:'m2'});
  b.get('frank-source-read').click(); await wait();
  assert.match(b.get('frank-source-rows').innerHTML,/9 USD/);
  assert.equal(b.get('frank-source-next').disabled,false);
  b.get('frank-source-next').click(); await wait();
  assert.ok(b.calls.some(c=>c.path==='/api/frank-positions?limit=100&cursor=p2'));
  assert.match(b.get('frank-source-rows').innerHTML,/mint-B/);
});
test('wallet prices and balances expire independently on the dashboard clock, with no extra requests',async()=>{
  const start=1800000000;
  let dt=0;
  class Clock extends Date { static now(){return (start+dt)*1000;} }
  const b=browser(path=>path.startsWith('/api/frank-positions')?
    {...positions(),observed_at:start,native_sol:{ui_amount:'1000.002333'},
      valuation:{covered_positions:1,unpriced_positions:1,priced_subtotal_usd:'0.000045998',
        total_value_usd:null,native_sol_valuation:{total_value_usd:'123.4567'}}}:
    {rows:[{mint:'mint-A',status:'OK',price_usd:'0.000045998',observed_at:start}]},Clock);
  await b.get('frank-source-read').click();
  assert.match(b.get('frank-source-rows').innerHTML,/>0\.000046 USD\/token/);
  const summary=b.get('frank-source-summary').textContent;
  assert.match(summary,/原生SOL 1000\.0023；/);
  assert.match(summary,/读取时估值.*已估值部分 0\.000046 USD.*非零Token合计 未知.*参考估值 123\.46 USD/);
  const count=b.calls.length;
  dt=60;b.tick();
  assert.match(b.get('frank-source-price-0').innerHTML,/>0\.000046 USD\/token（60秒前）/);
  dt=60.001;b.tick();
  assert.equal(b.get('frank-source-price-0').innerHTML,'参考价已过期');
  dt=300;b.tick();
  assert.match(b.get('frank-source-age').textContent,/仍在300秒有效期内/);
  dt=300.001;b.tick();
  assert.match(b.get('frank-source-age').textContent,/当前余额未知/);
  assert.doesNotMatch(b.get('frank-source-summary').textContent,/时效内采集余额/);
  assert.equal(b.calls.length,count);
});
test('invalid marks stay blank and failed balance reads cannot revive prices from the prior page',async()=>{
  let present=true;
  const b=browser(path=>path.startsWith('/api/frank-positions')?
    present?{...positions(),observed_at:null,rows:['A','B','C','D'].map(mint=>({mint}))}:{rows:null}:
    {rows:[{mint:'A',status:'OK',price_usd:null,observed_at:Date.now()/1000},
      {mint:'B',status:'OK',price_usd:'0',observed_at:Date.now()/1000},
      {mint:'C',status:'OK',price_usd:'55',observed_at:Date.now()/1000+300},
      {mint:'D',status:'OK',price_usd:'55',observed_at:null}]});
  await b.get('frank-source-read').click();
  assert.match(b.get('frank-source-age').textContent,/来源时间异常/);
  assert.doesNotMatch(b.get('frank-source-rows').innerHTML,/USD\/token|undefined|null/);
  assert.match(b.get('frank-source-rows').innerHTML,/来源时间异常/);
  present=false;
  await b.get('frank-source-read').click();
  b.tick();
  assert.equal(b.get('frank-source-age').textContent,'');
  assert.equal(b.get('frank-source-price-0').innerHTML,'');
});
test('late older query cannot replace a later Mint view; source content is escaped',async()=>{
  let resolveOld;
  const b=browser(path=>path.startsWith('/api/frank-positions')?
    (path.includes('mint=old')?new Promise(r=>{resolveOld=r;}):positions('<img src=x onerror=bad>')):
    {rows:[],next_cursor:null});
  b.get('frank-source-mint').value='old';b.get('frank-source-find').click();
  await new Promise(r=>setImmediate(r));
  b.get('frank-source-mint').value='new';b.get('frank-source-find').click();await wait();
  resolveOld(positions('old')); await wait();
  assert.match(b.get('frank-source-rows').innerHTML,/&lt;img/);
  assert.doesNotMatch(b.get('frank-source-rows').innerHTML,/<img|<code>old/);
});
