// Exercise the shipped #signals handlers with controlled reads and a minimal DOM.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import vm from 'node:vm';
import { harness, mint } from './frank_ca_render_harness.mjs';

const observedPanelConfigs=[
  {kind:'intelligence',refresh:'refreshFrankIntelligence',endpoint:'/api/frank-intelligence',
   root:'frank-intelligence-cards',summary:'frank-intelligence-summary',updated:'frank-intelligence-updated',
   filter:'frank-intelligence-search',status:'LOCAL_SOURCE_RESEARCH_ONLY'},
  {kind:'activity',refresh:'refreshFrankActivity',endpoint:'/api/frank-activity-watch',
   root:'frank-activity-feed',summary:'frank-activity-summary',updated:'frank-activity-updated',
   filter:'frank-activity-search',status:'LOCAL_SOURCE_ACTIVITY_RESEARCH_ONLY'},
];
function observedPayload(config,target,side='SELL') {
  const row=config.kind==='intelligence'
    ? {mint:target,latest_side:side,latest_action_at:1,source_signal_id:'FIXTURE_'+side,
       facts:side==='SELL'?['FRANK_SELL_OBSERVED_REVIEW_RISK']:[],missing:[],price:{}}
    : {mint:target,source_side:side,signature:'5'.repeat(64),block_time:1};
  return {status:config.status,rows:[row],source_rows_considered:1,counts:{}};
}
function invokeObserved(h,config) {
  return vm.runInContext(config.refresh+'()',h.context,{timeout:2500});
}
function observedHarness() {
  const h=harness({signals:true});
  h.element('frank-activity-type').value='ALL';
  return h;
}
for (const config of observedPanelConfigs) {
  const newerMint='3'.repeat(32);
  test(config.kind+': delayed older BUY cannot overwrite the newer SELL response or filtering snapshot',async()=>{
    const h=observedHarness(),old=Promise.withResolvers();
    let calls=0;
    h.setResponse(async()=>++calls===1?old.promise:
      {ok:true,status:200,json:async()=>observedPayload(config,newerMint)});
    const pending=invokeObserved(h,config);
    await invokeObserved(h,config);
    assert.ok(h.element(config.root).innerHTML.includes(newerMint));
    old.resolve({ok:true,status:200,json:async()=>observedPayload(config,mint,'BUY')});
    await pending;
    assert.ok(h.element(config.root).innerHTML.includes(newerMint));
    assert.ok(!h.element(config.root).innerHTML.includes(mint));
    h.element(config.filter).listeners.get('input')();
    assert.ok(h.element(config.root).innerHTML.includes(newerMint));
    assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
  });
  test(config.kind+': late old success cannot resurrect rows after the latest GET failure',async()=>{
    const h=observedHarness(),old=Promise.withResolvers();
    let calls=0;
    h.setResponse(async()=>{
      if(++calls===1)return old.promise;
      throw new TypeError('fixture connection failure');
    });
    const pending=invokeObserved(h,config);
    await invokeObserved(h,config);
    assert.equal(h.element(config.updated).textContent,'来源不可用');
    old.resolve({ok:true,status:200,json:async()=>observedPayload(config,mint,'BUY')});
    await pending;
    assert.equal(h.element(config.updated).textContent,'来源不可用');
    assert.ok(!h.element(config.root).innerHTML.includes(mint));
  });
  test(config.kind+': late old failure cannot clear a newer successful response',async()=>{
    const h=observedHarness(),old=Promise.withResolvers();
    let calls=0;
    h.setResponse(async()=>++calls===1?old.promise:
      {ok:true,status:200,json:async()=>observedPayload(config,newerMint)});
    const pending=invokeObserved(h,config);
    await invokeObserved(h,config);
    old.reject(new TypeError('old fixture failure'));
    await pending;
    assert.ok(h.element(config.root).innerHTML.includes(newerMint));
    assert.notEqual(h.element(config.updated).textContent,'来源不可用');
  });
  test(config.kind+': filter after a failed refresh cannot restore a last-good snapshot',async()=>{
    const h=observedHarness();
    h.element('frank-d2-rows').innerHTML='KEEP_D2';
    h.element('cluster-status').innerHTML='KEEP_CA';
    h.setResponse(async()=>({ok:true,status:200,json:async()=>observedPayload(config,mint,'BUY')}));
    await invokeObserved(h,config);
    assert.ok(h.element(config.root).innerHTML.includes(mint));
    h.setResponse(async()=>{throw new TypeError('fixture failure');});
    await invokeObserved(h,config);
    h.element(config.filter).listeners.get('input')();
    assert.ok(!h.element(config.root).innerHTML.includes(mint));
    assert.equal(h.element(config.updated).textContent,'来源不可用');
    assert.equal(h.element('frank-d2-rows').innerHTML,'KEEP_D2');
    assert.equal(h.element('cluster-status').innerHTML,'KEEP_CA');
  });
  test(config.kind+': a subsequent successful GET restores normal rendering after a failure',async()=>{
    const h=observedHarness();
    h.setResponse(async()=>{throw new TypeError('fixture failure');});
    await invokeObserved(h,config);
    h.setResponse(async()=>({ok:true,status:200,json:async()=>observedPayload(config,newerMint)}));
    await invokeObserved(h,config);
    assert.ok(h.element(config.root).innerHTML.includes(newerMint));
    assert.notEqual(h.element(config.updated).textContent,'来源不可用');
    assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
  });
}

test('signed activity follows its cursor and reaches past the old 200-row ceiling',async()=>{
  const h=harness({signals:true});
  h.element('signed-activity-days').value='all';
  const seen=[];
  h.setResponse(async path=>{
    const query = new URL(path,'http://test.invalid').searchParams;
    const after = Number(query.get('cursor') || 0);
    seen.push(query);
    return {ok:true,json:async()=>({
      status:'INDEXED_LOCAL_ONLY',as_of:1792683606,total_signatures:201,
      next_cursor:after < 200 ? String(after + 100) : null,
      rows:Array.from({length:Math.min(100,201-after)},(_,i)=>({sig:'fixture-'+(after+i),trades:[]})),
    })};
  });
  await h.context.refreshSignedActivity(true);
  await h.element('signed-activity-more').listeners.get('click')();
  await h.element('signed-activity-more').listeners.get('click')();
  assert.deepEqual(seen.map(q=>[q.get('days'),q.get('limit'),q.get('cursor')]),
    [['all','100',null],['all','100','100'],['all','100','200']]);
  assert.equal((h.element('signed-activity-rows').innerHTML.match(/<tr>/g)||[]).length,201);
  assert.match(h.element('signed-activity-rows').innerHTML,/fixture-200/);
  assert.match(h.element('signed-activity-summary').textContent,/已显示 201 条.*匹配 201 条/);
  assert.equal(h.element('signed-activity-more').hidden,true);
});

test('signed activity binds subsequent pages to the submitted filters and resets on new filters',async()=>{
  const h=harness({signals:true});
  h.element('signed-activity-days').value='30';
  h.element('signed-activity-kind').value='BUY';
  h.element('signed-activity-search').value=mint;
  const paths=[];
  h.setResponse(async path=>{
    paths.push(path);
    const hasCursor = path.includes('cursor=');
    return {ok:true,json:async()=>({status:'INDEXED_LOCAL_ONLY',rows:[{sig:hasCursor?'older':'recent'}],
      as_of:1792683606,total_signatures:2,next_cursor:hasCursor?null:'stable'})};
  });
  await h.context.refreshSignedActivity(true);
  h.element('signed-activity-search').value='3'.repeat(88);
  await h.element('signed-activity-more').listeners.get('click')();
  assert.match(paths[1],new RegExp('mint='+mint+'&cursor=stable$'));
  await h.element('signed-activity-reload').listeners.get('click')();
  assert.deepEqual(paths,[ '/api/frank-signed-activity?days=30&limit=100&kind=BUY&mint='+mint,
    '/api/frank-signed-activity?days=30&limit=100&kind=BUY&mint='+mint+'&cursor=stable',
    '/api/frank-signed-activity?days=30&limit=100&kind=BUY&signature='+'3'.repeat(88)]);
  assert.doesNotMatch(h.element('signed-activity-rows').innerHTML,/older/);
});

test('signed activity retains loaded rows when paging fails and restarts after a ledger change',async()=>{
  const h=harness({signals:true});
  let status=200;
  const urls=[];
  h.setResponse(async url=>{
    urls.push(url);
    return {ok:status===200,status,json:async()=>({
      status:'INDEXED_LOCAL_ONLY',rows:[{sig:'first-activity'}],as_of:1792683606,next_cursor:'stable',
    })};
  });
  await h.context.refreshSignedActivity(true);
  status=503;
  const more=h.element('signed-activity-more');
  const click=()=>more.listeners.get('click')();
  await click();
  assert.match(h.element('signed-activity-rows').innerHTML,/first-activity/);
  assert.match(h.element('signed-activity-updated').textContent,/读取更早流水失败/);
  assert.equal(more.hidden,false);
  status=409;
  await click();
  assert.match(h.element('signed-activity-rows').innerHTML,/first-activity/);
  assert.match(h.element('signed-activity-updated').textContent,/账本已更换/);
  assert.equal(more.hidden,true);
  status=200;
  await h.element('signed-activity-reload').listeners.get('click')();
  assert.deepEqual(urls.map(url=>new URL(url,'http://test.invalid').searchParams.get('cursor')),
    [null,'stable','stable',null]);
  assert.equal(more.hidden,false);
});
