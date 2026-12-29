import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import vm from 'node:vm';

const app=readFileSync(new URL('../mission_agent/mission_control/static/app.js',import.meta.url),'utf8');
const activity=readFileSync(new URL('../mission_agent/mission_control/static/frank_signal_activity.js',import.meta.url),'utf8');
const html=readFileSync(new URL('../mission_agent/mission_control/static/signals.html',import.meta.url),'utf8');
const begin=activity.indexOf('// D2: MANUAL/EXPLICIT local GET only.');
const end=activity.indexOf("$('watch-filter').addEventListener",begin);
assert.ok(begin>=0 && end>begin,'isolate the real D2 page handlers, not a mocked replica');
const numberBegin=app.indexOf('function decimalDisplay');
const numberEnd=app.indexOf('const short',numberBegin);
assert.ok(numberBegin>=0 && numberEnd>numberBegin);
const unitsBegin=app.indexOf('function frankD2Decimal');
const unitsEnd=app.indexOf('function clusterShowRecovery',unitsBegin);
assert.ok(unitsBegin>=0 && unitsEnd>unitsBegin);
const realSource=[app.slice(numberBegin,numberEnd),app.slice(unitsBegin,unitsEnd),activity.slice(begin,end)].join('\n');
const allControls=['frank-d2-panel','frank-d2-read','frank-d2-mint','frank-d2-find',
 'frank-d2-page-prev','frank-d2-page-next','frank-d2-summary','frank-d2-rows',
 'frank-d2-updated'];
for(const id of allControls)assert.ok(html.includes('id="'+id+'"'),'missing real HTML '+id);
const mint='So11111111111111111111111111111111111111112';
const doc={status:'BALANCE_AT_OBSERVED_FINALIZED_SLOTS_NOT_LIVE',
 observed_at_utc:'2026-10-23T14:46:32Z',observed_at_bangkok:'2026-10-23T21:46:32+07:00',
 age_seconds_at_response:3600,account_count:4148,mint_count:4148,
 program_coverage:[{program_id:'TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA',slot:460482174},
                   {program_id:'TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb',slot:460482176}],
 page:0,total_pages:42,rows:[{mint,raw_amount:'12000000',decimals:6,
  account_count:2,slot_min:460482174,slot_max:460482174}],result_count:1};
function fixture(results=[]){
  const nodes=new Map(),calls=[];
  let clockMs=Date.parse(doc.observed_at_utc)+3600*1000;
  class ClockDate extends Date {static now(){return clockMs;}}
  const get=id=>{
    if(!nodes.has(id))nodes.set(id,{value:'',textContent:'',innerHTML:'',disabled:false,
      listeners:{},addEventListener(event,cb){this.listeners[event]=cb;}});
    return nodes.get(id);
  };
  const ctx={ $:get, walletWatchData:{rows:[{mint,local_model_state:'CLOSED',last_event_side:'SELL'}]},
    esc:x=>String(x).replaceAll('<','&lt;'),short:x=>x.slice(0,8),
    copyButton:()=>'',encodeURIComponent,Number,String,
    Date:ClockDate,
    fetch:async(path,opts)=>{
      calls.push({path,opts});
      if(opts.method!=='GET')throw Error('unexpected POST');
      const next=results.shift();
      if(!next)throw Error('unexpected request');
      const response=await next;
      return response instanceof Error?Promise.reject(response):{
        ok:true,status:200,json:async()=>response};
    }};
  vm.createContext(ctx);
  vm.runInContext(realSource,ctx);
  return {ctx,el:get,calls,advance:ms=>{clockMs+=ms;}};
}
const task=body=>Promise.resolve(body);
function deferred(){let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};}

test('D2 page does not automatically request private Mint source or send RPC',()=>{
  const h=fixture();
  assert.equal(h.calls.length,0);
  assert.equal(h.el('frank-d2-read').listeners.click instanceof Function,false);
  assert.ok(typeof h.el('frank-d2-read').listeners.click==='function');
});
test('explicit read uses same-origin GET and formats raw integer accurately',async()=>{
  const h=fixture([task(doc)]);
  await h.ctx.frankD2Read({page:0});
  assert.equal(h.calls.length,1);
  assert.equal(h.calls[0].path,'/api/frank-d2-at-slot?page=0');
  assert.equal(h.calls[0].opts.headers['X-Frank-D2-Read'],'1');
  assert.match(h.el('frank-d2-rows').innerHTML,/12 枚/);
  assert.match(h.el('frank-d2-rows').innerHTML,/CLOSED/);
  assert.match(h.el('frank-d2-summary').textContent,/非原子快照/);
  assert.equal(h.el('frank-d2-page-next').disabled,false);
});
test('exact Mint absent is never mapped to zero, without scan or POST',async()=>{
  const h=fixture([task({...doc,lookup_mint:mint,
    lookup_state:'NO_ACTIVE_OWNER_TOKEN_ACCOUNT_OBSERVED_AT_SLOTS',
    rows:[],result_count:0,total_pages:undefined})]);
  h.el('frank-d2-mint').value=mint;
  h.el('frank-d2-find').listeners.click();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(h.calls.length,1);
  assert.equal(h.calls[0].path,'/api/frank-d2-at-slot?mint='+mint);
  assert.match(h.el('frank-d2-rows').innerHTML,/不是余额 0/);
  assert.equal(h.el('frank-d2-page-next').disabled,true);
});
test('missing imported file cannot display fabricated balances',async()=>{
  const h=fixture([task({status:'SOURCE_NOT_IMPORTED',rows:[]})]);
  await h.ctx.frankD2Read({page:0});
  assert.match(h.el('frank-d2-summary').textContent,/尚未经单独批准导入/);
  assert.match(h.el('frank-d2-rows').innerHTML,/不能按零仓位处理/);
});
test('late older request cannot overwrite a newer Mint or source failure state',async()=>{
  const older=deferred(),h=fixture([older.promise,task({status:'SOURCE_REJECTED',reason:'BAD_HASH'})]);
  const old=h.ctx.frankD2Read({page:0});
  await h.ctx.frankD2Read({mint});
  older.resolve(doc);
  await old;
  assert.match(h.el('frank-d2-summary').textContent,/BAD_HASH/);
  assert.doesNotMatch(h.el('frank-d2-rows').innerHTML,/12 枚/);
});
test('exact decimal formatting never uses JS floating point',()=>{
  const h=fixture();
  assert.equal(h.ctx.frankD2Decimal('1234567890123456789012345',9),
               '1234567890123456.789012345');
  assert.equal(h.ctx.frankD2Decimal('0',9),'0');
  assert.equal(h.ctx.frankD2Decimal('1000000000',9),'1');
});

test('invalid Mint after a successful read clears prior balances and source time without another GET',async()=>{
  const h=fixture([task(doc)]);
  await h.ctx.frankD2Read({page:1});
  assert.match(h.el('frank-d2-rows').innerHTML,/12 枚/);
  h.el('frank-d2-mint').value='invalid-mint';
  h.el('frank-d2-find').listeners.click();
  assert.equal(h.calls.length,1,'invalid local input must not issue a GET');
  assert.match(h.el('frank-d2-summary').textContent,/请输入完整/);
  assert.doesNotMatch(h.el('frank-d2-rows').innerHTML,/12 枚/);
  assert.equal(h.el('frank-d2-updated').textContent,'未核实');
  assert.equal(h.el('frank-d2-page-prev').disabled,true);
  assert.equal(h.el('frank-d2-page-next').disabled,true);
});
test('a pending new query cannot display balances from the previous query',async()=>{
  const pending=deferred(),h=fixture([task(doc),pending.promise]);
  await h.ctx.frankD2Read({page:0});
  const next=h.ctx.frankD2Read({mint});
  assert.doesNotMatch(h.el('frank-d2-rows').innerHTML,/12 枚/);
  assert.equal(h.el('frank-d2-updated').textContent,'正在核验');
  pending.resolve({...doc,lookup_mint:mint,lookup_state:'NONZERO_AT_SLOT'});
  await next;
  assert.match(h.el('frank-d2-rows').innerHTML,/12 枚/);
});
test('failed GET clears the previously verified source time and allows local recovery',async()=>{
  const h=fixture([task(doc),new Error('offline'),task(doc)]);
  await h.ctx.frankD2Read({page:0});
  await h.ctx.frankD2Read({mint});
  assert.doesNotMatch(h.el('frank-d2-rows').innerHTML,/12 枚/);
  assert.equal(h.el('frank-d2-updated').textContent,'未核实');
  assert.equal(h.el('frank-d2-read').disabled,false);
  await h.ctx.frankD2Read({page:0});
  assert.match(h.el('frank-d2-rows').innerHTML,/12 枚/);
});
test('invalid input invalidates any older pending result and a later valid read recovers',async()=>{
  const pending=deferred(),h=fixture([pending.promise,task(doc)]);
  const older=h.ctx.frankD2Read({page:0});
  h.el('frank-d2-mint').value='invalid-mint';
  h.el('frank-d2-find').listeners.click();
  pending.resolve(doc);
  await older;
  assert.match(h.el('frank-d2-summary').textContent,/请输入完整/);
  assert.doesNotMatch(h.el('frank-d2-rows').innerHTML,/12 枚/);
  assert.equal(h.el('frank-d2-read').disabled,false);
  assert.equal(h.el('frank-d2-find').disabled,false);
  await h.ctx.frankD2Read({page:0});
  assert.match(h.el('frank-d2-rows').innerHTML,/12 枚/);
});

test('D2 source age advances locally without another GET or replacing balance rows',async()=>{
  const h=fixture([task(doc)]);
  await h.ctx.frankD2Read({page:0});
  const rows=h.el('frank-d2-rows').innerHTML;
  h.advance(12345);
  h.ctx.frankD2RefreshAge();
  assert.match(h.el('frank-d2-summary').textContent,/数据年龄 3612 秒/);
  assert.equal(h.calls.length,1);
  assert.equal(h.el('frank-d2-rows').innerHTML,rows);
  assert.match(h.el('frank-d2-updated').textContent,/460482174 \/ 460482176/);
});
test('age updates never overwrite an invalid, pending, rejected or failed query state',async()=>{
  for(const outcome of ['invalid','pending','rejected','failed']){
    const later=deferred(),h=fixture([task(doc),later.promise]);
    await h.ctx.frankD2Read({page:0});
    let pending;
    if(outcome==='invalid'){
      h.el('frank-d2-mint').value='invalid';
      h.el('frank-d2-find').listeners.click();
    }else{
      pending=h.ctx.frankD2Read({page:1});
      if(outcome==='rejected')later.resolve({status:'SOURCE_REJECTED',reason:'BAD_HASH'});
      if(outcome==='failed')later.resolve(new Error('offline'));
      if(outcome!=='pending')await pending;
    }
    const summary=h.el('frank-d2-summary').textContent;
    h.advance(60000);h.ctx.frankD2RefreshAge();
    assert.equal(h.el('frank-d2-summary').textContent,summary,outcome);
    assert.doesNotMatch(h.el('frank-d2-rows').innerHTML,/12 枚/);
    if(outcome==='pending'){later.resolve(doc);await pending;}
  }
});
test('missing, naive, invalid or future source time remains unknown rather than becoming zero',async()=>{
  for(const observed of [null,undefined,false,'garbage','2026-10-23T14:46:32','2099-10-23T14:46:32Z']){
    const h=fixture([task({...doc,observed_at_utc:observed})]);
    await h.ctx.frankD2Read({page:0});h.advance(10000);h.ctx.frankD2RefreshAge();
    assert.match(h.el('frank-d2-summary').textContent,/数据年龄 未知/);
    assert.equal(h.calls.length,1);
  }
});
test('UTC source time, not an inconsistent cached age field, determines displayed age',async()=>{
  const h=fixture([task({...doc,age_seconds_at_response:0})]);
  await h.ctx.frankD2Read({page:0});h.advance(3600000);h.ctx.frankD2RefreshAge();
  assert.match(h.el('frank-d2-summary').textContent,/数据年龄 7200 秒/);
  assert.equal(h.calls.length,1);
});
test('new exact-Mint response uses its own source time and retains its lookup scope',async()=>{
  const h=fixture([task(doc),task({...doc,age_seconds_at_response:3700,
    observed_at_utc:new Date(Date.parse(doc.observed_at_utc)-10000).toISOString(),
    lookup_mint:mint,lookup_state:'NONZERO_AT_SLOT'})]);
  await h.ctx.frankD2Read({page:0});h.advance(90000);
  await h.ctx.frankD2Read({mint});h.advance(5100);h.ctx.frankD2RefreshAge();
  assert.match(h.el('frank-d2-summary').textContent,/数据年龄 3705 秒/);
  assert.match(h.el('frank-d2-summary').textContent,/NONZERO_AT_SLOT/);
  assert.equal(h.calls.length,2);
});
