import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

import {harness, fixture, jobId, mint, source} from './frank_ca_render_harness.mjs';

test('technical notes in a saved CA report stay off the workspace',()=>{
  const h=harness();
  const technical='ORIGINAL_LIMITATION';
  h.context.renderClusterReport({...fixture,limitations:[technical],
    coverage:{history_scan_mode:'SOURCE_END',gaps:[technical]},
    analysis_completeness:{status:'INCOMPLETE_EVIDENCE',requirements:[technical]}});
  const html=readFileSync(new URL('../mission_agent/mission_control/static/index.html',import.meta.url),'utf8');
  assert.doesNotMatch(html,/原始证据摘要|查看覆盖与限制说明|id="cluster-coverage"|id="cluster-completeness"/);
  for (const id of ['cluster-summary','cluster-quick-check','cluster-token-profile','cluster-holders']) {
    assert.ok(!h.element(id).innerHTML.includes(technical));
  }
});

test('unfinished persisted job restore uses GET and offers a separate source continuation',async()=>{
  const h=harness({store:new Map([['session:mission-meme-cluster-pending-v1',JSON.stringify({id:jobId,mint})]]),
    responseFor:async url=>url.startsWith('/api/cluster-analysis?')
      ? {ok:true,json:async()=>({job_id:jobId,mint,status:'PAUSED',resume_available:true})} : new Promise(()=>{})});
  h.context.clusterRestorePending();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(h.element('cluster-continuation').hidden,false);
  assert.match(h.element('cluster-status').innerHTML,/查询已暂停/);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
  assert.ok(h.store.has('session:mission-meme-cluster-pending-v1'));
});

test('source continuation POST is explicit same-job and double-click guarded',async()=>{
  let posts=0,reads=0,release;
  const h=harness({responseFor:async(url,options)=>{
    if(options.method==='POST') {
      posts++;
      assert.deepEqual(JSON.parse(options.body),{mint,resume_job_id:jobId});
      await new Promise(resolve=>{release=resolve;});
      return {ok:true,json:async()=>({job_id:jobId,mint,status:'QUEUED'})};
    }
    if(url.startsWith('/api/cluster-analysis?')) return {ok:true,json:async()=>({job_id:jobId,mint,
      status:++reads===1?'PAUSED':'RUNNING',resume_available:true})};
    return new Promise(()=>{});
  }});
  h.element('cluster-mint').value=mint;
  h.context.clusterSetJob(jobId,mint);
  await h.context.pollClusterJob(jobId);
  const first=h.element('cluster-resume-scan').listeners.get('click')();
  await h.element('cluster-resume-scan').listeners.get('click')();
  assert.equal(posts,1);
  release(); await first;
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(h.element('cluster-continuation').hidden,true);
  assert.equal(JSON.parse(h.store.get('session:mission-meme-cluster-pending-v1')).id,jobId);
});

test('failed continuation POST retains the same pending job and never retries automatically',async()=>{
  const h=harness({responseFor:async(url,options)=>{
    if(options.method==='POST') throw new TypeError('Failed to fetch');
    if(url.startsWith('/api/cluster-analysis?')) return {ok:true,json:async()=>({job_id:jobId,mint,status:'PAUSED',resume_available:true})};
    return new Promise(()=>{});
  }});
  h.element('cluster-mint').value=mint;
  h.context.clusterSetJob(jobId,mint); await h.context.pollClusterJob(jobId);
  await h.element('cluster-resume-scan').listeners.get('click')();
  assert.equal(h.requests.filter(x=>x.method==='POST').length,1);
  assert.equal(JSON.parse(h.store.get('session:mission-meme-cluster-pending-v1')).id,jobId);
  assert.match(h.element('cluster-status').innerHTML,/不会自动重发/);
  assert.equal(h.element('cluster-continuation').hidden,true);
  await h.element('cluster-resume-scan').listeners.get('click')();
  assert.equal(h.requests.filter(x=>x.method==='POST').length,1);
});

test('expired or incompatible checkpoint cannot initiate source continuation',async()=>{
  const h=harness({responseFor:async url=>url.startsWith('/api/cluster-analysis?')
    ? {ok:true,json:async()=>({job_id:jobId,mint,status:'PAUSED',resume_available:false})} : new Promise(()=>{})});
  h.element('cluster-mint').value=mint;
  h.context.clusterSetJob(jobId,mint); await h.context.pollClusterJob(jobId);
  assert.equal(h.element('cluster-continuation').hidden,true);
  await h.element('cluster-resume-scan').listeners.get('click')();
  assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
});

test('a continuation acknowledgment for another job cannot replace the pending identity',async()=>{
  const h=harness({responseFor:async(url,options)=>{
    if(options.method==='POST') return {ok:true,json:async()=>({job_id:'b'.repeat(32),mint,status:'QUEUED'})};
    if(url.startsWith('/api/cluster-analysis?')) return {ok:true,json:async()=>({job_id:jobId,mint,status:'PAUSED',resume_available:true})};
    return new Promise(()=>{});
  }});
  h.element('cluster-mint').value=mint;
  h.context.clusterSetJob(jobId,mint); await h.context.pollClusterJob(jobId);
  await h.element('cluster-resume-scan').listeners.get('click')();
  assert.equal(JSON.parse(h.store.get('session:mission-meme-cluster-pending-v1')).id,jobId);
  assert.equal(h.requests.filter(x=>x.url.includes('b'.repeat(32))).length,0);
});

test('resumed report visibly retains its historical source epoch',()=>{
  const h=harness();
  const started=fixture.observed_at-3600;
  h.context.renderClusterReport({...fixture,collection_checkpoint:{
    mode:'RESUMED_HISTORICAL_JOB',source_epoch_started_at:started}});
  const observed=h.element('cluster-report-observed');
  assert.equal(observed.hidden,false);
  assert.equal(observed.textContent,'原查询时间 '+h.context.clusterKnownTime(started));
  h.context.renderClusterReport(fixture);
  assert.equal(observed.hidden,true);
});

test('first entry with a remembered CA only lists saved reports until a report is selected',async()=>{
  const stored={id:jobId,mint,scope:'overview',observed_at:fixture.observed_at,name:'RECENT_REPORT'};
  const store=new Map([['local:mission-meme-last-cluster-ca',mint],
    ['local:mission-meme-cluster-reports-v1',JSON.stringify([stored])]]);
  const h=harness({store,responseFor:async url=>url.includes('job_id='+jobId)
    ? {ok:true,json:async()=>({...fixture,ca_job_id:jobId,query_scope:stored.scope})} : new Promise(()=>{})});
  await tick();
  assert.equal(h.element('cluster-mint').value,'');
  assert.equal(h.element('cluster-result').hidden,true);
  assert.match(h.element('cluster-reports').innerHTML,/RECENT_REPORT/);
  assert.deepEqual(h.requests,[]);
  await selectSavedReport(h,jobId);
  assert.deepEqual(h.requests,[{url:'/api/cluster-latest?mint='+mint+'&job_id='+jobId,method:'GET'}]);
  assert.equal(h.element('cluster-result').hidden,false);
});

test('prefilling CA from the buy page waits for a query or explicit history selection',async()=>{
  const selected='33333333333333333333333333333333';
  const store=new Map([['local:mission-meme-last-cluster-ca',mint]]);
  const h=harness({store,initialMint:selected});
  await tick();
  assert.equal(h.element('cluster-mint').value,selected);
  assert.equal(h.element('cluster-result').hidden,true);
  assert.deepEqual(h.requests,[]);
});

test('startup historical cache cannot preempt a pending task',async()=>{
  const store=new Map([
    ['local:mission-meme-last-cluster-ca',mint],
    ['session:mission-meme-cluster-pending-v1',JSON.stringify({id:jobId,mint})],
  ]);
  const h=harness({store});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(h.requests.filter(x=>x.url.startsWith('/api/cluster-latest?')).length,0);
  assert.equal(JSON.parse(h.store.get('session:mission-meme-cluster-pending-v1')).id,jobId);
});

test('failed history lookup for another CA hides the previously rendered report',async()=>{
  const h=harness();
  await finish(h,jobId,'OLD_CA_REPORT');
  assert.equal(h.element('cluster-result').hidden,false);
  h.element('cluster-preview').hidden=false;
  h.element('cluster-mint').value='33333333333333333333333333333333';
  const response=deferred();
  h.setResponse(async()=>response.promise);
  const reading=h.element('cluster-read-cached').listeners.get('click')();
  assert.equal(h.element('cluster-result').hidden,true);
  assert.equal(h.element('cluster-preview').hidden,true);
  response.resolve({ok:false,status:404,json:async()=>({})});
  await reading;
  assert.equal(h.element('cluster-result').hidden,true);
  assert.match(h.element('cluster-status').innerHTML,/历史缓存读取失败/);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
});

test('full shipped app.js directly renders a verified-shape incomplete CA report',()=>{
  const h=harness();
  // Calls the real report renderer, not a test substitute.
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:fixture}),{timeout:2500});
  assert.equal(h.element('cluster-result').hidden,false);
  assert.match(h.element('cluster-summary').innerHTML,/FIXTURE_REPORT/);
  assert.match(h.element('cluster-quick-check').innerHTML,/开盘买家|狙击/);
  assert.match(h.element('cluster-holders').innerHTML,/暂无持有人数据/);
  assert.equal(h.element('cluster-status').hidden,true);
  assert.doesNotMatch(h.element('cluster-status').className,/done/);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
});

test('full script DONE -> existing report GET -> pending cleared without phantom render failure',async()=>{
  const h=harness();
  h.element('cluster-mint').value=mint;
  vm.runInContext('clusterSetJob(__id,__mint)',Object.assign(h.context,{__id:jobId,__mint:mint}),{timeout:2500});
  await vm.runInContext('pollClusterJob(__id)',h.context,{timeout:2500});
  assert.match(h.element('cluster-summary').innerHTML,/FIXTURE_REPORT/);
  assert.equal(h.requests.filter(x=>x.url.startsWith('/api/cluster-analysis?job_id=')).length,1);
  assert.equal(h.requests.filter(x=>x.url.startsWith('/api/cluster-latest')).length,1);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
  assert.equal(h.store.has('session:mission-meme-cluster-pending-v1'),false);
  assert.equal(h.element('cluster-submit').disabled,false);
  assert.equal(h.element('cluster-recovery').hidden,true);
  assert.doesNotMatch(h.element('cluster-status').innerHTML,/历史报告|中断|失败/);
});

const secondJob='bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb';
const historyKey='mission-meme-cluster-reports-v1';
function selectSavedReport(h,id=jobId) {
  return h.element('cluster-reports').listeners.get('click')({
    target:{closest:()=>({dataset:{clusterReport:id}})},
  });
}
async function finish(h,id,name='REPORT') {
  h.element('cluster-mint').value=mint;
  h.setResponse(async url=>({ok:true,status:200,json:async()=>
    url.startsWith('/api/cluster-analysis?') ? {job_id:id,mint,status:'DONE'} :
      {...fixture,ca_job_id:id,market:{...fixture.market,name}}}));
  h.context.__id=id;h.context.__mint=mint;
  vm.runInContext('clusterSetJob(__id,__mint)',h.context);
  await vm.runInContext('pollClusterJob(__id)',h.context);
}

test('history read is visible outside transient task recovery controls',()=>{
  const html=readFileSync(new URL('../mission_agent/mission_control/static/index.html',import.meta.url),'utf8');
  const recovery=html.match(/<div id="cluster-recovery"[\s\S]*?<\/div>/)[0];
  assert.doesNotMatch(recovery,/id="cluster-read-cached"/);
  assert.match(html,/id="cluster-reports"/);
});

test('completed A and B survive a new page; selecting A reads exact ID without POST',async()=>{
  const h=harness();
  await finish(h,jobId,'REPORT_A');await finish(h,secondJob,'REPORT_B');
  const saved=JSON.parse(h.store.get('local:'+historyKey));
  assert.equal(saved.length,2);assert.equal(saved[0].id,secondJob);
  assert.equal(h.store.has('session:mission-meme-cluster-pending-v1'),false);
  const restored=harness({store:h.store});
  assert.match(restored.element('cluster-reports').innerHTML,new RegExp(jobId));
  restored.setResponse(async url=>({ok:true,status:200,json:async()=>
    url.startsWith('/api/cluster-analysis?') ? {job_id:jobId,mint,status:'DONE'} :
      {...fixture,ca_job_id:jobId,market:{...fixture.market,name:'REPORT_A'}}}));
  await selectSavedReport(restored);
  await new Promise(resolve=>setImmediate(resolve));
  assert.match(restored.element('cluster-summary').innerHTML,/REPORT_A/);
  assert.ok(restored.requests.some(x=>x.url.includes('&job_id='+jobId)));
  assert.equal(restored.requests.filter(x=>x.method==='POST').length,0);
});

test('invalid CA preserves pending identity and does not attempt submission',async()=>{
  const h=harness();
  h.context.__id=jobId;h.context.__mint=mint;
  vm.runInContext('clusterSetJob(__id,__mint)',h.context);
  h.element('cluster-mint').value='bad CA';h.element('cluster-preset').value='quick';
  await h.element('cluster-form').listeners.get('submit')({preventDefault(){}});
  assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
  assert.equal(JSON.parse(h.store.get('session:mission-meme-cluster-pending-v1')).id,jobId);
  assert.match(h.element('cluster-status').innerHTML,/完整.*Solana CA/);
});

test('explicit historical lookup uses entered Mint and keeps the other pending task',async()=>{
  const h=harness(), otherMint='33333333333333333333333333333333';
  h.context.__id=jobId;h.context.__mint=mint;
  vm.runInContext('clusterSetJob(__id,__mint)',h.context);
  h.element('cluster-mint').value=otherMint;
  h.setResponse(async url=>({ok:true,status:200,json:async()=>({...fixture,mint:otherMint})}));
  await h.element('cluster-read-cached').listeners.get('click')();
  assert.equal(h.requests.at(-1).url,'/api/cluster-latest?mint='+otherMint);
  assert.equal(JSON.parse(h.store.get('session:mission-meme-cluster-pending-v1')).id,jobId);
  assert.match(h.element('cluster-status').innerHTML,/历史报告/);
  h.setResponse(async url=>({ok:true,status:200,json:async()=>({job_id:jobId,mint,status:'RUNNING'})}));
  h.element('cluster-resume-get').listeners.get('click')();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(h.element('cluster-mint').value,mint);
});

test('report shortcuts are bounded, validated and contain no report payload',async()=>{
  const h=harness();
  for(let i=1;i<=12;i++) await finish(h,i.toString(16).padStart(32,'0'));
  const saved=JSON.parse(h.store.get('local:'+historyKey));
  assert.equal(saved.length,10);
  assert.deepEqual(Object.keys(saved[0]).sort(),['id','mint','name','observed_at']);
  const bad=harness({store:new Map([['local:'+historyKey,JSON.stringify([{id:'<script>',mint,observed_at:1}])]])});
  assert.equal(bad.element('cluster-clear-reports').disabled,true);
  assert.doesNotMatch(bad.element('cluster-reports').innerHTML,/<script>/);
});

const pendingKey='session:mission-meme-cluster-pending-v1';
const pendingMint='33333333333333333333333333333333';
function setPending(h) {
  h.context.__id=secondJob;h.context.__mint=pendingMint;
  vm.runInContext('clusterSetJob(__id,__mint)',h.context);
  h.element('cluster-mint').value=pendingMint;
}
function deferred() {
  let resolve, reject;
  const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});
  return {promise,resolve,reject};
}

test('reading saved A preserves pending B and resume reads B with its own CA',async()=>{
  const h=harness();await finish(h,jobId,'REPORT_A');setPending(h);
  const pending=h.store.get(pendingKey);
  h.setResponse(async url=>({ok:true,status:200,json:async()=>
    url.startsWith('/api/cluster-analysis?') ? {job_id:jobId,mint,status:'DONE'} :
      {...fixture,ca_job_id:jobId,market:{...fixture.market,name:'REPORT_A'}}}));
  await selectSavedReport(h);
  assert.match(h.element('cluster-summary').innerHTML,/REPORT_A/);
  assert.equal(h.store.get(pendingKey),pending);
  assert.equal(h.element('cluster-recovery').hidden,false);
  h.setResponse(async()=>({ok:true,status:200,json:async()=>({job_id:secondJob,mint:pendingMint,status:'RUNNING'})}));
  h.element('cluster-resume-get').listeners.get('click')();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(h.element('cluster-mint').value,pendingMint);
  assert.equal(h.requests.at(-1).url,'/api/cluster-analysis?job_id='+secondJob);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
});

test('failed saved A lookup leaves pending B recoverable',async()=>{
  const h=harness();await finish(h,jobId);setPending(h);
  const pending=h.store.get(pendingKey);
  h.setResponse(async()=>({ok:false,status:404}));
  await selectSavedReport(h);
  assert.equal(h.store.get(pendingKey),pending);
  assert.equal(h.element('cluster-recovery').hidden,false);
  assert.equal(h.element('cluster-result').hidden,true);
});

for (const control of ['cluster-read-cached','cluster-reports']) {
  test(control+' during POST cannot discard its eventual acknowledged job',async()=>{
    const h=harness();await finish(h,jobId);
    const ack=deferred();
    h.setResponse(async(url,options)=>options.method==='POST' ? ack.promise :
      {ok:true,status:200,json:async()=>url.startsWith('/api/cluster-analysis?') ?
        {job_id:secondJob,mint:pendingMint,status:'RUNNING',query_scope:'overview'} : {...fixture,ca_job_id:jobId}});
    h.element('cluster-mint').value=pendingMint;h.element('cluster-preset').value='quick';
    const submitting=h.element('cluster-form').listeners.get('submit')({preventDefault(){}});
    const requestCount=h.requests.length;
    await (control==='cluster-reports' ? selectSavedReport(h) : h.element(control).listeners.get('click')());
    assert.equal(h.requests.length,requestCount,'no history GET while POST receipt is pending');
    ack.resolve({ok:true,status:202,json:async()=>({job_id:secondJob,mint:pendingMint,query_scope:'overview'})});
    await submitting;await new Promise(resolve=>setImmediate(resolve));
    assert.equal(JSON.parse(h.store.get(pendingKey)).id,secondJob);
    assert.equal(h.element('cluster-mint').value,pendingMint);
    assert.equal(h.requests.filter(x=>x.method==='POST').length,1);
  });
}

for (const wrong of [{ca_job_id:secondJob},{mint:pendingMint},{ca_job_id:undefined}]) {
  test('saved report rejects unverified server identity '+JSON.stringify(wrong),async()=>{
    const h=harness();await finish(h,jobId);setPending(h);
    const pending=h.store.get(pendingKey);
    h.setResponse(async()=>({ok:true,status:200,json:async()=>({...fixture,ca_job_id:jobId,...wrong})}));
    await selectSavedReport(h);
    assert.equal(h.element('cluster-result').hidden,true);
    assert.equal(h.store.get(pendingKey),pending);
    assert.match(h.element('cluster-status').innerHTML,/核对失败/);
  });
}

test('late saved report cannot overwrite the resumed pending task',async()=>{
  const h=harness();await finish(h,jobId);setPending(h);
  const report=deferred();
  h.setResponse(async url=>url.startsWith('/api/cluster-latest?') ? report.promise :
    {ok:true,status:200,json:async()=>({job_id:secondJob,mint:pendingMint,status:'RUNNING'})});
  const loading=selectSavedReport(h);
  h.element('cluster-resume-get').listeners.get('click')();
  await new Promise(resolve=>setImmediate(resolve));
  const status=h.element('cluster-status').innerHTML;
  report.resolve({ok:true,status:200,json:async()=>({...fixture,ca_job_id:jobId})});
  await loading;
  assert.equal(h.element('cluster-mint').value,pendingMint);
  assert.equal(h.element('cluster-result').hidden,true);
  assert.equal(h.element('cluster-status').innerHTML,status);
  assert.equal(JSON.parse(h.store.get(pendingKey)).id,secondJob);
});

test('failed POST unlocks history controls without automatically resubmitting',async()=>{
  const h=harness();await finish(h,jobId);
  h.element('cluster-preset').value='quick';
  h.setResponse(async()=>{throw new TypeError('lost POST response');});
  await h.element('cluster-form').listeners.get('submit')({preventDefault(){}});
  assert.equal(h.element('cluster-read-cached').disabled,false);
  assert.match(h.element('cluster-reports').innerHTML,/data-cluster-report=/);
  assert.doesNotMatch(h.element('cluster-reports').innerHTML,/ disabled/);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,1);
  assert.match(h.element('cluster-status').innerHTML,/未确认查询是否开始/);
});

test('blocked localStorage reads do not prevent CA controls from initializing',()=>{
  const h=harness({storageReadError:true});
  assert.equal(typeof h.element('cluster-form').listeners.get('submit'),'function');
  assert.equal(typeof h.element('cluster-read-cached').listeners.get('click'),'function');
  assert.equal(h.element('cluster-clear-reports').disabled,true);
});

test('a failed optional last-CA write cannot discard an acknowledged POST job',async()=>{
  const h=harness({storageWriteError:true});
  h.element('cluster-mint').value=mint;h.element('cluster-preset').value='quick';
  h.setResponse(async(url,options)=>({ok:true,status:options.method==='POST'?202:200,json:async()=>
    options.method==='POST'?{job_id:jobId,mint,query_scope:'overview'}:{job_id:jobId,mint,status:'RUNNING',query_scope:'overview'}}));
  await h.element('cluster-form').listeners.get('submit')({preventDefault(){}});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(JSON.parse(h.store.get(pendingKey)).id,jobId);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,1);
  assert.equal(h.requests.at(-1).url,'/api/cluster-analysis?job_id='+jobId);
  assert.doesNotMatch(h.element('cluster-status').innerHTML,/未确认查询是否开始/);
});

test('an optional storage write failure after DONE keeps the received report successful',async()=>{
  const h=harness({storageWriteError:true});
  await finish(h,jobId,'REPORT_WITHOUT_STORAGE');
  assert.match(h.element('cluster-summary').innerHTML,/REPORT_WITHOUT_STORAGE/);
  assert.equal(h.store.has(pendingKey),false);
  assert.equal(h.element('cluster-submit').disabled,false);
  assert.equal(h.element('cluster-status').hidden,true);
  assert.doesNotMatch(h.element('cluster-status').innerHTML,/读取中断/);
});

test('editing CA while POST awaits receipt cannot mislabel its acknowledged job',async()=>{
  const h=harness(),ack=deferred();
  h.setResponse(async(url,options)=>options.method==='POST'?ack.promise:
    {ok:true,status:200,json:async()=>({job_id:jobId,mint,status:'RUNNING',query_scope:'overview'})});
  h.element('cluster-mint').value=mint;h.element('cluster-preset').value='quick';
  const submitting=h.element('cluster-form').listeners.get('submit')({preventDefault(){}});
  h.element('cluster-mint').value=pendingMint;
  h.element('cluster-mint').listeners.get('input')();
  ack.resolve({ok:true,status:202,json:async()=>({job_id:jobId,mint,query_scope:'overview'})});
  await submitting;await new Promise(resolve=>setImmediate(resolve));
  assert.equal(h.element('cluster-mint').value,pendingMint);
  assert.equal(h.element('cluster-recovery').hidden,false);
  assert.equal(h.element('cluster-submit').disabled,false);
  assert.equal(h.requests.filter(x=>x.url.startsWith('/api/cluster-analysis?')).length,0);
  assert.equal(JSON.parse(h.store.get(pendingKey)).mint,mint);
});

test('editing the CA hides its old cards, preserves the job, and discards a late result',async()=>{
  const h=harness(), report=deferred();
  await finish(h,jobId,'FIRST_CA');
  h.element('cluster-mint').value=mint;
  h.context.clusterSetJob(jobId,mint);
  h.setResponse(async url=>url.startsWith('/api/cluster-latest?')?report.promise:
    {ok:true,status:200,json:async()=>({job_id:jobId,mint,status:'DONE'})});
  const polling=h.context.pollClusterJob(jobId);
  await new Promise(resolve=>setImmediate(resolve));
  assert.ok(h.requests.at(-1).url.startsWith('/api/cluster-latest?'));
  h.element('cluster-mint').value=pendingMint;
  h.element('cluster-mint').listeners.get('input')();
  report.resolve({ok:true,status:200,json:async()=>({...fixture,ca_job_id:jobId})});
  await polling;
  assert.equal(h.element('cluster-result').hidden,true);
  assert.equal(h.element('cluster-preview').hidden,true);
  assert.equal(h.element('cluster-recovery').hidden,false);
  assert.equal(JSON.parse(h.store.get(pendingKey)).id,jobId);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
});

test('editing CA during historical GET still exposes the paused pending task',async()=>{
  const h=harness(),report=deferred();
  setPending(h);
  h.element('cluster-submit').disabled=true;
  h.setResponse(async()=>report.promise);
  const loading=h.element('cluster-read-cached').listeners.get('click')();
  h.element('cluster-mint').value=mint;
  report.resolve({ok:true,status:200,json:async()=>({...fixture,mint:pendingMint})});
  await loading;
  assert.equal(h.element('cluster-recovery').hidden,false);
  assert.equal(h.element('cluster-resume-get').hidden,false);
  assert.equal(JSON.parse(h.store.get(pendingKey)).id,secondJob);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
});

for(const action of ['history-invalid-ca','submit-invalid-ca']){
  test(action+' hides prior report/preview without a request or losing pending identity',async()=>{
    const h=harness();
    setPending(h);
    h.context.renderClusterReport({...fixture,ca_job_id:jobId});
    h.element('cluster-preview').hidden=false;
    assert.equal(h.element('cluster-result').hidden,false);
    const pending=h.store.get(pendingKey),requests=h.requests.length;
    h.element('cluster-mint').value='bad CA';
    if(action==='history-invalid-ca')await h.element('cluster-read-cached').listeners.get('click')();
    else await h.element('cluster-form').listeners.get('submit')({preventDefault(){}});
    assert.equal(h.element('cluster-result').hidden,true);
    assert.equal(h.element('cluster-preview').hidden,true);
    assert.equal(h.store.get(pendingKey),pending);
    assert.equal(h.requests.length,requests);
    assert.match(h.element('cluster-status').innerHTML,/请输入完整|请选择有效/);
  });
}

async function readGetFixture(h,path) {
  h.context.__getPath=path;
  return await vm.runInContext('get(__getPath)',h.context,{timeout:2500});
}

for (const endpoint of ['/api/runtime','/api/control-health','/api/candidates','/api/follow-opportunities']) {
  test('GET network failure identifies '+endpoint+' without leaking exception details or retrying',async()=>{
    const h=harness(),before=h.requests.length;
    h.setResponse(async()=>{throw new TypeError('private-fixture-origin?token=fixture-secret');});
    await assert.rejects(()=>readGetFixture(h,endpoint+'?mint=fixture-mint&job_id=fixture-job'),error=>{
      assert.match(error.message,/\[NETWORK\]/);
      assert.ok(error.message.includes(endpoint));
      assert.doesNotMatch(error.message,/private-fixture|fixture-secret|fixture-mint|fixture-job|token=|job_id=/);
      return true;
    });
    assert.equal(h.requests.length,before+1);
    assert.equal(h.requests.at(-1).method,'GET');
  });
}

test('GET JSON failure identifies the decode stage without exposing response contents',async()=>{
  const h=harness(),before=h.requests.length;
  let jsonReads=0;
  h.setResponse(async()=>({ok:true,status:200,json:async()=>{
    jsonReads++;throw new SyntaxError('private JSON body with fixture-secret');
  }}));
  await assert.rejects(()=>readGetFixture(h,'/api/candidates?mint=fixture-mint'),error=>{
    assert.match(error.message,/GET \/api\/candidates 200 \[JSON\]/);
    assert.doesNotMatch(error.message,/private JSON|fixture-secret|fixture-mint|SyntaxError/);
    return true;
  });
  assert.equal(jsonReads,1);
  assert.equal(h.requests.length,before+1);
});

test('GET HTTP 404 retains the CA terminal-status contract and does not read error body',async()=>{
  const h=harness(),before=h.requests.length;
  let jsonReads=0;
  h.setResponse(async()=>({ok:false,status:404,json:async()=>{jsonReads++;throw Error('private body');}}));
  await assert.rejects(()=>readGetFixture(h,'/api/cluster-analysis?job_id='+jobId),error=>{
    assert.match(error.message,/GET \/api\/cluster-analysis 404 \[HTTP\]/);
    assert.ok(error.message.includes(' 404'));
    assert.doesNotMatch(error.message,new RegExp(jobId));
    return true;
  });
  assert.equal(jsonReads,0);
  assert.equal(h.requests.length,before+1);
});

test('GET failure never echoes an unrecognized URL or its private query',async()=>{
  const h=harness();
  h.setResponse(async()=>{throw Error('fixture-secret');});
  await assert.rejects(()=>readGetFixture(h,'https://private-fixture.invalid/path?token=fixture-secret'),error=>{
    assert.match(error.message,/\[NETWORK\]/);
    assert.doesNotMatch(error.message,/private-fixture|fixture-secret|https:|token=/);
    return true;
  });
});

test('GET success returns the unchanged payload with one fetch and one JSON read',async()=>{
  const h=harness(),before=h.requests.length,payload={rows:[{value:'fixture'}]};
  let jsonReads=0;
  h.setResponse(async()=>({ok:true,status:200,json:async()=>{jsonReads++;return payload;}}));
  assert.equal(await readGetFixture(h,'/api/candidates'),payload);
  assert.equal(jsonReads,1);
  assert.equal(h.requests.length,before+1);
});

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
function observedHarness(config) {
  const h=harness();
  h.element('frank-activity-type').value='ALL';
  return h;
}
for (const config of observedPanelConfigs) {
  const newerMint='3'.repeat(32);
  test(config.kind+': delayed older BUY cannot overwrite the newer SELL response or filtering snapshot',async()=>{
    const h=observedHarness(config),old=deferred();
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
    const h=observedHarness(config),old=deferred();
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
    const h=observedHarness(config),old=deferred();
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
    const h=observedHarness(config);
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
    const h=observedHarness(config);
    h.setResponse(async()=>{throw new TypeError('fixture failure');});
    await invokeObserved(h,config);
    h.setResponse(async()=>({ok:true,status:200,json:async()=>observedPayload(config,newerMint)}));
    await invokeObserved(h,config);
    assert.ok(h.element(config.root).innerHTML.includes(newerMint));
    assert.notEqual(h.element(config.updated).textContent,'来源不可用');
    assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
  });
}

test('CA has one visible query entry and no accuracy preset selector',()=>{
  const html=readFileSync(new URL('../mission_agent/mission_control/static/index.html',import.meta.url),'utf8');
  assert.doesNotMatch(html,/id="cluster-preset"|title="扫描深度"/);
  assert.match(html,/id="cluster-submit"/);
  assert.doesNotMatch(html,/统一查询|最多保存 10 个报告入口/);
});

test('CA submit requests an overview without reading a mode control',async()=>{
  let posted;
  const h=harness({responseFor:async(url,options)=>{
    if(options.method==='POST'){
      posted=JSON.parse(options.body);
      return {ok:false,status:400,json:async()=>({error:'FIXTURE_DENIED'})};
    }
    return new Promise(()=>{});
  }});
  h.element('cluster-mint').value=mint;
  h.element('cluster-preset').value='unsupported-stale-dom';
  await h.element('cluster-form').listeners.get('submit')({preventDefault(){}});
  assert.deepEqual(posted,{mint,preset:'standard',scope:'overview'});
  assert.equal(h.requests.filter(x=>x.method==='POST').length,1);
});

test('CA history progress and unknown stop reason never echo raw provider errors',()=>{
  const h=harness();
  assert.match(h.context.clusterProgressDetail({progress:{stage:'HISTORY_PAGE',phase:'holder',pages:2,signature_count:60}}),/历史交易/);
  h.context.renderClusterReport({...fixture,coverage:{...fixture.coverage,history_windows:[{owner:mint,phase:'holder',pages:1,stop_reason:'https://private.invalid/SECRET'}]}});
  assert.ok(!h.element('cluster-coverage').innerHTML.includes('SECRET'));
});

test('external page claims remain readable without exact CA recognition and escape publisher markup',()=>{
  const h=harness();const report=structuredClone(fixture);
  report.narrative={version:1,status:'PARTIAL',official_recognition:'VERIFIED',exhaustive:false,search_coverage:'BOUNDED_HINTS_ONLY',evidence:[{classification:'THIRD_PARTY_CLAIM',source_url:'https://project.example.org/about',publisher_host:'project.example.org',title:'Fixture story',excerpt:'A cat explores distant planets <img onerror=bad>',exact_ca_mentioned:false,published_at_claim:null,first_seen_at:100,response_sha256:'a'.repeat(64)}],attempts:[{kind:'LAUNCHPAD_PAGE',source_url:'https://pump.fun/coin/'+mint,status:'UNAVAILABLE',reason:'HTTP_403',requested:true}]};
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:report}));
  const html=h.element('cluster-narrative').innerHTML;
  assert.match(html,/A cat explores/);
  assert.match(h.element('cluster-story').innerHTML,/CA 认领<\/strong> <span>未核实/);
  assert.doesNotMatch(html,/<img|精确 CA 未提及|本报告首次读取|未做全网检索/);
});

test('reading legacy report removes prior external claim and does not fabricate source attempts',()=>{
  const h=harness();const report=structuredClone(fixture);
  report.narrative={version:1,status:'PARTIAL',evidence:[{classification:'THIRD_PARTY_CLAIM',source_url:'https://project.example.org/',excerpt:'UNIQUE_OLD_NARRATIVE',response_sha256:'a'.repeat(64)}],attempts:[]};
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:report}));
  assert.match(h.element('cluster-narrative').innerHTML,/UNIQUE_OLD_NARRATIVE/);
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:fixture}));
  assert.doesNotMatch(h.element('cluster-narrative').innerHTML,/UNIQUE_OLD_NARRATIVE/);
  assert.doesNotMatch(h.element('cluster-narrative').innerHTML,/未记录外部来源读取/);
});

test('archived inconclusive Pump response and finalized absence have distinct display',()=>{
  const h=harness(), report={launch_identity:{version:1,pump:{status:'NOT_PUMP_LAUNCH',reason:'BONDING_CURVE_ACCOUNT_ABSENT'}}};
  assert.match(h.context.renderLaunchIdentity(report),/发射台身份读取未完成/);
  report.launch_identity.pump.slot=777;
  report.launch_identity.pump.account_present=false;
  assert.match(h.context.renderLaunchIdentity(report),/该槽位未找到.*历史发射身份仍待核实/);
});

test('the holder table pages through the complete ranking and opens any ranked wallet',()=>{
  const h=harness(), withScope={...fixture,ca_job_id:jobId,query_scope:'overview'};
  const owners=[...'123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz']
    .slice(0,52).map(code=>({owner:'1'.repeat(31)+code,raw:'123456',supply_pct:'1.23456'}));
  owners[0].raw=String(10000000-51*123456);
  owners[0].supply_pct='37.03744';
  h.context.renderClusterReport({...withScope,supply_raw:'10000000',holder_rankings:{
    status:'COMPLETE_SNAPSHOT', snapshot_slot:100, supply_slot:100, owners, supply_raw:'10000000',
    total_raw:'10000000', nonzero_owner_count:52, mint, response_sha256:'b'.repeat(64),
    source:'SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS',
  }});
  const body=h.element('cluster-holders'), range=h.element('cluster-holder-range');
  const next=h.element('cluster-holder-next'), previous=h.element('cluster-holder-prev');
  const count=()=>body.innerHTML.match(/<tr>/g).length;
  assert.equal(h.element('cluster-holder-title').textContent,'持有人');
  assert.equal(count(),25);
  assert.equal(range.textContent,'1–25 / 52');
  assert.match(body.innerHTML,/1\.23%/);
  assert.ok(body.innerHTML.includes('data-cluster-owner="'+owners[24].owner+'"'));
  next.listeners.get('click')();
  assert.equal(count(),25);
  assert.equal(range.textContent,'26–50 / 52');
  next.listeners.get('click')();
  assert.equal(count(),2);
  assert.equal(range.textContent,'51–52 / 52');
  assert.ok(body.innerHTML.includes('data-cluster-owner="'+owners.at(-1).owner+'"'));
  assert.equal(next.disabled,true);
  previous.listeners.get('click')();
  assert.equal(range.textContent,'26–50 / 52');
  h.context.renderClusterReport({...withScope,holder_rankings:{status:'COMPLETE_SNAPSHOT',
    snapshot_slot:100,supply_slot:100,owners:[{owner:owners[1].owner,supply_pct:'1.23456'}]}});
  assert.doesNotMatch(body.innerHTML,/%/);
  h.context.renderClusterReport(withScope);
  assert.equal(h.element('cluster-holder-pages').hidden,true);
});

test('source account and legacy identity labels remain unverified outside the account audit',()=>{
  const h=harness();
  assert.match(h.context.holderRole({role:'ORDINARY'}),/账户结构标签，归属未核实/);
  assert.doesNotMatch(h.context.holderRole({role:'ORDINARY'}),/普通地址/);
  assert.match(h.context.holderRole({role:'LP'}),/来源标签：LP（身份待核对）/);
  assert.match(h.context.holderRole({role:'UNRECOGNIZED_PRIVATE_VALUE'}),/身份未核实/);
  assert.doesNotMatch(h.context.holderRole({role:'UNRECOGNIZED_PRIVATE_VALUE'}),/UNRECOGNIZED_PRIVATE_VALUE/);
});

function storyReport() {
  const report=structuredClone(fixture);
  report.narrative={version:1,status:'PARTIAL',official_recognition:'UNVERIFIED',attempts:[],evidence:[{
    classification:'THIRD_PARTY_CLAIM',source_url:'https://project.example.org/',source_kind:'MARKET_WEBSITE_HINT',
    title:'A crawler model',excerpt:'A crawler trains an AI model.',exact_ca_mentioned:false,
    response_sha256:'a'.repeat(64),content_sha256:'b'.repeat(64),
    story:{version:1,themes:['AI／模型训练','爬虫／智能体'],actors_mentioned:['ELON_MUSK'],
      interaction_status:'UNVERIFIED',post_links:['https://x.com/elonmusk/status/1234567890123456789']},
  }]};
  return report;
}

test('source narrative explains content and keeps actor interaction separate from CA recognition',()=>{
  const h=harness();h.context.renderClusterReport(storyReport());
  const html=h.element('cluster-narrative').innerHTML;
  const story=h.element('cluster-story').innerHTML;
  assert.match(story,/AI／模型训练/);
  assert.match(html,/A crawler trains an AI model\./);
  assert.match(story,/CA 认领<\/strong> <span>未核实/);
  assert.doesNotMatch(story+html,/Elon Musk|已获得背书|叙事讲什么|精确 CA 未提及/);
});

for (const change of ['forged_verification','broken_content_hash','forged_theme_and_actor']) test('narrative refuses unsupported story fields '+change,()=>{
  const report=storyReport(),row=report.narrative.evidence[0];
  if(change==='forged_verification') row.story.interaction_status='VERIFIED_ELON_ENDORSEMENT';
  if(change==='broken_content_hash') row.content_sha256='bad';
  if(change==='forged_theme_and_actor') {row.story.themes=['<img src=x onerror=bad()>'];row.story.actors_mentioned=['<script>bad</script>'];}
  report.narrative.story_summary={version:1,status:'VERIFIED',themes:['FORGED_SUMMARY'],official_recognition:'VERIFIED'};
  const h=harness();h.context.renderClusterReport(report);const html=h.element('cluster-narrative').innerHTML;
  assert.match(html,/A crawler trains an AI model/);
  assert.match(h.element('cluster-story').innerHTML,/CA 认领<\/strong> <span>未核实/);
  assert.doesNotMatch(h.element('cluster-story').innerHTML,/FORGED_SUMMARY|VERIFIED_ELON_ENDORSEMENT|<img/);
  assert.doesNotMatch(html,/VERIFIED_ELON_ENDORSEMENT|FORGED_SUMMARY|<img|<script>/);
});

test('narrative post hints reject unsafe targets and do not trigger reads',()=>{
  const report=storyReport(),row=report.narrative.evidence[0];
  row.story.post_links=['javascript:bad()','https://127.0.0.1/elonmusk/status/123','https://x.com:8443/elonmusk/status/123',
    'https://x.com.attacker.example/elonmusk/status/123','https://u:SECRET@x.com/elonmusk/status/123',
    'https://x.com/elonmusk/status/123?key=SECRET','https://x.com/elonmusk/status/123'];
  const h=harness();h.context.renderClusterReport(report);const html=h.element('cluster-narrative').innerHTML;
  assert.doesNotMatch(html,/SECRET|attacker|127\.0\.0\.1|javascript:|8443/);
  assert.match(html,/href="https:\/\/x\.com\/elonmusk\/status\/123"/);
  assert.equal(h.requests.filter(x=>x.url.startsWith('https://')).length,0);
});

test('legacy narrative is preserved without inventing story or actor verification',()=>{
  const report=storyReport();delete report.narrative.evidence[0].story;delete report.narrative.evidence[0].content_sha256;
  const h=harness();h.context.renderClusterReport(report);const html=h.element('cluster-narrative').innerHTML;
  assert.match(html,/A crawler trains an AI model/);assert.doesNotMatch(html,/历史报告未记录主题或人物互动分析/);
  assert.doesNotMatch(html,/已读来源提及主题：|已读文本提及 Elon Musk/);
});

const supplementPost='https://x.com/source_reader/status/12345';
function supplementReport(id=jobId,ca=mint) {
  return {...structuredClone(fixture),ca_job_id:id,mint:ca,narrative:{version:1,evidence:[{
    classification:'THIRD_PARTY_CLAIM',source_url:supplementPost,response_sha256:'a'.repeat(64),
    title:'ORIGINAL_SOURCE_TITLE',excerpt:'ORIGINAL_SHORT_CLAIM',
  }]}};
}
function supplementRecord(report=supplementReport(),summary='账号称爬虫读取加密网页并用语料训练模型，训练后开放权重。') {
  return {version:1,status:'BROWSER_OBSERVED_ACCOUNT_CLAIM',job_id:report.ca_job_id,mint:report.mint,
    report_sha256:'b'.repeat(64),source_url:supplementPost,author_handle:'@source_reader',
    published_at_utc:new Date((report.observed_at-86400)*1000).toISOString(),
    captured_at_utc:new Date((report.observed_at+60)*1000).toISOString(),summary,
    source_text_sha256:'c'.repeat(64),capture_method:'MANUAL_BROWSER_READ',
    official_recognition:'UNVERIFIED',interaction_status:'UNVERIFIED',earliest_origin:'UNVERIFIED'};
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
async function supplementHarness(record,action='latest',report=supplementReport()) {
  const h=harness({responseFor:async url=>{
    if(url.startsWith('/api/cluster-narrative-supplement?')) {
      if(typeof record==='function') return record(url);
      return {ok:true,json:async()=>record};
    }
    if(url.startsWith('/api/cluster-latest?')) return {ok:true,json:async()=>report};
    return new Promise(()=>{});
  }});
  h.element('cluster-mint').value=report.mint;
  if(action==='latest') {
    h.context.clusterSetJob(report.ca_job_id,report.mint);
    assert.equal(await h.context.loadLatestCluster(report.mint,true),true);
  } else if(action==='history') await h.context.clusterLoadHistoricalCache();
  else {
    h.store.set('local:'+ 'mission-meme-cluster-reports-v1',JSON.stringify([{id:report.ca_job_id,mint:report.mint,observed_at:report.observed_at}]));
    await selectSavedReport(h,report.ca_job_id);
  }
  await tick();
  return h;
}

for(const action of ['latest','history','selected']) test('browser narrative supplement follows successful '+action+' report GET without modifying its source',async()=>{
  const report=supplementReport(),before=JSON.stringify(report),record=supplementRecord(report);
  const h=await supplementHarness(record,action,report);
  assert.equal(JSON.stringify(report),before);
  assert.match(h.element('cluster-narrative').innerHTML,/ORIGINAL_SHORT_CLAIM/);
  const html=h.element('cluster-narrative-supplement').innerHTML;
  assert.equal(h.element('cluster-narrative-supplement').hidden,false);
  assert.match(html,/账号称爬虫读取加密网页/);
  assert.match(html,/@source_reader/);
  assert.doesNotMatch(html,/CA 官方归属|不代表来源|最早起源/);
  assert.equal(h.requests.filter(x=>x.url.startsWith('/api/cluster-narrative-supplement?')).length,1);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
});

for(const change of ['job','mint','source','hash','source_hash','author','verified','extra_verified','future','published_after_capture','invalid_date','control','format','newline','surrogate','oversize']) test('browser narrative supplement rejects unbound or unverified data '+change,async()=>{
  const report=supplementReport(),record=supplementRecord(report,'SHOULD_NOT_BE_DISPLAYED');
  if(change==='job') record.job_id='b'.repeat(32);
  if(change==='mint') record.mint='33333333333333333333333333333333';
  if(change==='source') record.source_url='https://x.com/source_reader/status/67890';
  if(change==='hash') record.report_sha256='bad';
  if(change==='source_hash') record.source_text_sha256='bad';
  if(change==='author') record.author_handle='@ElonMusk';
  if(change==='verified') record.official_recognition='VERIFIED';
  if(change==='extra_verified') record.interaction_verified=true;
  if(change==='future') record.captured_at_utc=new Date(Date.now()+120000).toISOString();
  if(change==='published_after_capture') record.published_at_utc=new Date(Date.parse(record.captured_at_utc)+1000).toISOString();
  if(change==='invalid_date') record.published_at_utc='2026-02-30T00:00:00Z';
  if(change==='control') record.summary+='\u0000';
  if(change==='format') record.summary+='\u202e';
  if(change==='newline') record.summary+='\n';
  if(change==='surrogate') record.summary+='\ud800';
  if(change==='oversize') record.summary='x'.repeat(801);
  const h=await supplementHarness(record,'latest',report),node=h.element('cluster-narrative-supplement');
  assert.equal(node.hidden,true);
  assert.equal(node.innerHTML,'');
  assert.doesNotMatch(node.innerHTML,/SHOULD_NOT_BE_DISPLAYED|ElonMusk/);
  assert.match(h.element('cluster-narrative').innerHTML,/ORIGINAL_SHORT_CLAIM/);
  assert.equal(h.element('cluster-result').hidden,false);
});

test('missing browser supplement leaves no empty card and does not fabricate source details',async()=>{
  const report=supplementReport(),record={version:1,status:'NOT_RECORDED',job_id:report.ca_job_id,mint:report.mint,report_sha256:'b'.repeat(64)};
  const h=await supplementHarness(record,'latest',report);
  assert.equal(h.element('cluster-narrative-supplement').hidden,true);
  assert.equal(h.element('cluster-narrative-supplement').innerHTML,'');
  assert.match(h.element('cluster-narrative').innerHTML,/ORIGINAL_SHORT_CLAIM/);
});

test('unverified browser supplement uses only a fixed message',async()=>{
  const report=supplementReport(),record={version:1,status:'UNVERIFIED',job_id:report.ca_job_id,mint:report.mint,report_sha256:'b'.repeat(64),reason:'SUPPLEMENT_NOT_VERIFIED'};
  const h=await supplementHarness(record,'latest',report);
  assert.equal(h.element('cluster-narrative-supplement').hidden,true);
  assert.match(h.element('cluster-narrative').innerHTML,/ORIGINAL_SHORT_CLAIM/);
});

for(const failure of ['HTTP403','transport']) test('optional browser supplement '+failure+' cannot fail or erase the report',async()=>{
  const response=async()=>{
    if(failure==='transport') throw new TypeError('PRIVATE_RAW_ERROR');
    return {ok:false,status:403,json:async()=>({error:'PRIVATE_RAW_ERROR'})};
  };
  const h=await supplementHarness(response);
  assert.equal(h.element('cluster-narrative-supplement').hidden,true);
  assert.match(h.element('cluster-narrative').innerHTML,/ORIGINAL_SHORT_CLAIM/);
  assert.equal(h.element('cluster-result').hidden,false);
  assert.equal(h.requests.filter(x=>x.url.startsWith('/api/cluster-narrative-supplement?')).length,1);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
});

test('browser supplement escapes source text and keeps its exact allowed post link',async()=>{
  const h=await supplementHarness(supplementRecord(undefined,'<img src=x onerror="attack()"> & <script>bad</script>'));
  const html=h.element('cluster-narrative-supplement').innerHTML;
  assert.match(html,/&lt;img src=x onerror=&quot;attack\(\)&quot;&gt;/);
  assert.doesNotMatch(html,/<img|<script/);
  assert.match(html,/href="https:\/\/x.com\/source_reader\/status\/12345"/);
});

for(const change of ['no_job','no_evidence','not_post','wrong_host']) test('browser supplement skips ineligible historical report '+change,async()=>{
  const report=supplementReport();
  if(change==='no_job') delete report.ca_job_id;
  if(change==='no_evidence') report.narrative.evidence=[];
  if(change==='not_post') report.narrative.evidence[0].source_url='https://x.com/source_reader';
  if(change==='wrong_host') report.narrative.evidence[0].source_url='https://x.com.evil.invalid/source_reader/status/12345';
  const h=harness();h.element('cluster-mint').value=report.mint;h.context.renderClusterReport(report);
  const before=h.requests.length;await h.context.loadClusterNarrativeSupplement(report);
  assert.equal(h.requests.length,before);
  assert.equal(h.element('cluster-narrative-supplement').hidden,true);
});

test('late A browser supplement cannot attach to report B',async()=>{
  const a=supplementReport(),b=supplementReport('b'.repeat(32),'33333333333333333333333333333333');
  let resolveA;
  const h=await supplementHarness(()=>new Promise(resolve=>{resolveA=resolve;}),'latest',a);
  h.setResponse(async url=>url.startsWith('/api/cluster-narrative-supplement?')
    ? {ok:true,json:async()=>supplementRecord(b,'CURRENT_B_NOTE')}
    : url.startsWith('/api/cluster-latest?') ? {ok:true,json:async()=>b} : new Promise(()=>{}));
  h.element('cluster-mint').value=b.mint;await h.context.clusterLoadHistoricalCache();await tick();
  resolveA({ok:true,json:async()=>supplementRecord(a,'STALE_A_NOTE')});await tick();
  assert.match(h.element('cluster-narrative-supplement').innerHTML,/CURRENT_B_NOTE/);
  assert.doesNotMatch(h.element('cluster-narrative-supplement').innerHTML,/STALE_A_NOTE/);
});

for(const hide of ['invalid_input','input_roundtrip','new_job']) test('pending browser supplement is cleared after '+hide,async()=>{
  const report=supplementReport();let resolveNote;
  const h=await supplementHarness(()=>new Promise(resolve=>{resolveNote=resolve;}),'latest',report);
  if(hide==='invalid_input') {h.element('cluster-mint').value='bad CA';await h.context.clusterLoadHistoricalCache();}
  if(hide==='input_roundtrip') {
    h.element('cluster-mint').value='33333333333333333333333333333333';h.element('cluster-mint').listeners.get('input')();
    h.element('cluster-mint').value=mint;h.element('cluster-mint').listeners.get('input')();
  }
  if(hide==='new_job') h.context.clusterSetJob('b'.repeat(32),mint);
  resolveNote({ok:true,json:async()=>supplementRecord(report,'STALE_HIDDEN_NOTE')});await tick();
  assert.equal(h.element('cluster-narrative-supplement').hidden,true);
  assert.doesNotMatch(h.element('cluster-narrative-supplement').innerHTML,/STALE_HIDDEN_NOTE/);
});

test('view roundtrip reloads the same displayed report supplement and discards a hidden-view response',async()=>{
  const report=supplementReport();let releaseFirst,reads=0;
  const h=await supplementHarness(async()=>{
    if(++reads===1) return new Promise(resolve=>{releaseFirst=resolve;});
    return {ok:true,json:async()=>supplementRecord(report,'CURRENT_RETURN_NOTE')};
  },'latest',report);
  h.context.setView('signals');h.context.setView('cluster');await tick();
  releaseFirst({ok:true,json:async()=>supplementRecord(report,'STALE_HIDDEN_NOTE')});await tick();
  assert.equal(reads,2);assert.equal(h.element('cluster-narrative-supplement').hidden,false);
  assert.match(h.element('cluster-narrative-supplement').innerHTML,/CURRENT_RETURN_NOTE/);
  assert.doesNotMatch(h.element('cluster-narrative-supplement').innerHTML,/STALE_HIDDEN_NOTE/);
});

test('DONE task cleanup does not discard its separately loaded browser supplement',async()=>{
  const report=supplementReport();let release;
  const h=harness({responseFor:async url=>{
    if(url.startsWith('/api/cluster-analysis?')) return {ok:true,json:async()=>({job_id:jobId,mint,status:'DONE'})};
    if(url.startsWith('/api/cluster-latest?')) return {ok:true,json:async()=>report};
    if(url.startsWith('/api/cluster-narrative-supplement?')) return new Promise(resolve=>{release=resolve;});
    return new Promise(()=>{});
  }});
  h.element('cluster-mint').value=mint;h.context.clusterSetJob(jobId,mint);await h.context.pollClusterJob(jobId);
  assert.equal(h.store.has('session:mission-meme-cluster-pending-v1'),false);
  release({ok:true,json:async()=>supplementRecord(report,'DONE_TASK_NOTE')});await tick();
  assert.match(h.element('cluster-narrative-supplement').innerHTML,/DONE_TASK_NOTE/);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
});

for(const secondsBeforeReport of [1,300,86400]) test('browser narrative retains a true read '+secondsBeforeReport+' seconds before the report',async()=>{
  const report=supplementReport(),record=supplementRecord(report,'READ_BEFORE_CHAIN_REPORT');
  record.captured_at_utc=new Date((report.observed_at-secondsBeforeReport)*1000).toISOString();
  record.published_at_utc=new Date(Date.parse(record.captured_at_utc)-60000).toISOString();
  const original=JSON.stringify(record),h=await supplementHarness(record,'latest',report);
  const html=h.element('cluster-narrative-supplement').innerHTML;
  assert.match(html,/READ_BEFORE_CHAIN_REPORT/);
  assert.ok(html.includes(new Date(record.published_at_utc).toLocaleString('zh-CN')));
  assert.equal(JSON.stringify(record),original);
  assert.doesNotMatch(html,/CA 官方归属|最早起源/);
});

test('Pump complete flag does not claim a verified migration',()=>{
  const h=harness();
  const html=h.context.renderLaunchIdentity({launch_identity:{version:1,pump:{status:'VERIFIED_CHAIN_STATE',complete:true}}});
  assert.match(html,/曲线已完成，池迁移未核实/);
  assert.doesNotMatch(html,/已完成并迁移/);
});

test('launch evidence keeps account links on their own readable address without arrow buttons',()=>{
  const h=harness(),curve='1'.repeat(31)+'2', creator='1'.repeat(31)+'3';
  const report={launch_identity:{version:1,pump:{status:'VERIFIED_CHAIN_STATE',bonding_curve:curve,creator}}};
  const html=h.context.renderLaunchIdentity(report);
  assert.match(html,/曲线地址/);
  assert.match(html,/创建者手续费地址/);
  assert.ok(html.includes('href="https://solscan.io/account/'+curve+'"'));
  assert.ok(html.includes('href="https://solscan.io/account/'+creator+'"'));
  assert.equal((html.match(/class="ca-evidence-address"/g)||[]).length,2);
  assert.doesNotMatch(html,/↗|link-btn/);
  report.launch_identity.pump.creator='"><img src=x onerror=alert(1)>';
  assert.doesNotMatch(h.context.renderLaunchIdentity(report),/<img/);
});

test('nonstandard token exchange first-buy amount is explicitly a net boundary observation',()=>{
  const h=harness();
  const html=h.context.acquisitionCell({first_acquisition:{status:'CONFIRMED_ACCOUNT_COMPLETE',quote_quantity:'12',quote_asset:mint,
    quote_amount_semantics:'NET_WALLET_PAIR_NOT_EXACT_FINAL_TARGET_COST'}});
  assert.match(html,/账户净交换量/);assert.match(html,/不等于精确买入成本/);
});

test('a sourced story belongs in the inline report disclosure and remains independent of exact CA recognition',()=>{
  const h=harness(), report=storyReport();
  report.narrative.origin={version:1,recognition:{status:'NO_VERIFIABLE_CLAIM',mint}};
  h.context.renderClusterPreview({mint,query_scope:'overview',status:'RUNNING',preview:{
    narrative:report.narrative, token_status:'OK', market_status:'OK', market_cap_usd:123456,
  }});
  const preview=h.element('cluster-preview').innerHTML;
  assert.doesNotMatch(preview,/AI／模型训练、爬虫／智能体|A crawler trains an AI model|CA 认领/);
  h.context.renderClusterReport(report);
  assert.doesNotMatch(h.element('cluster-summary').innerHTML,/cluster-narrative-popover/);
  const view=h.element('cluster-story').innerHTML;
  assert.match(view,/AI／模型训练、爬虫／智能体/);
  assert.doesNotMatch(view,/A crawler trains an AI model/);
  assert.match(view,/href="https:\/\/project\.example\.org\/"/);
  assert.match(view,/CA 认领<\/strong> <span>未核实/);
  assert.doesNotMatch(view,/已核实链上资料关联账号/);
});

test('first view shows source-bound interaction and requires exact Mint and source-bound evidence for claim',()=>{
  const h=harness(), report=storyReport();
  const source='a'.repeat(64), metadata='b'.repeat(64);
  const from='https://x.com/elonmusk/status/456',to='https://x.com/example/status/123';
  report.narrative.origin={
    version:1,creator_metadata:{uri:'https://project.example.org/metadata',description:'A cat in space <script>alert(1)</script>',response_sha256:metadata},
    posts:[{id:'456',url:from,author:'elonmusk',text:'Interesting',response_sha256:source,created_at:1792683606},
      {id:'123',url:to,author:'example',author_id:'999',text:'CA: '+mint,response_sha256:source,exact_ca_mentioned:true,relation:'LINKED_BY_CREATOR_METADATA'}],
    interactions:[{status:'API_REPORTED_STRUCTURAL_RELATION',from,to,type:'REPLY',author:'elonmusk'}],
    recognition:{mint,basis:'CHAIN_LINKED_POST_AUTHOR_EXPLICIT_EXACT_MINT_CLAIM',status:'EXACT_CA_CLAIM_VERIFIED',
      source_url:to,author:'example',author_id:'999',post_response_sha256:source,metadata_response_sha256:metadata},
  };
  h.context.renderClusterReport(report);
  const view=h.element('cluster-story').innerHTML;
  assert.doesNotMatch(view,/cat in space|<script>/);
  assert.match(h.element('cluster-narrative').innerHTML,/cat in space &lt;script&gt;/);
  assert.match(view,/@elonmusk 回复 @example/);
  assert.match(view,/CA 认领<\/strong> <span>已核实/);
  assert.match(view,/href="https:\/\/x\.com\/example\/status\/123"/);
  report.narrative.origin.recognition.mint=pendingMint;
  h.context.renderClusterReport(report);
  assert.match(h.element('cluster-story').innerHTML,/CA 认领<\/strong> <span>未核实/);
  assert.doesNotMatch(h.element('cluster-story').innerHTML,/认领原帖/);
});

test('overview and wallet are explicitly separate jobs and wallet details preserve the overview',async()=>{
  const owner='44444444444444444444444444444444';
  const fullId='cccccccccccccccccccccccccccccccc', base_report_sha256='f'.repeat(64), posts=[];
  const h=harness({responseFor:async(url,options)=>{
    if (options.method==='POST') {
      const body=JSON.parse(options.body);posts.push(body);
      const binding=body.scope==='wallet' ? {focus_owner:owner,base_job_id:jobId} : {base_job_id:jobId,base_report_sha256};
      return {ok:true,status:202,json:async()=>({mint,job_id:body.scope==='wallet'?secondJob:fullId,query_scope:body.scope,...binding})};
    }
    if (url.startsWith('/api/cluster-full?')) return {ok:true,json:async()=>({job:null,base_report_sha256})};
    if (url.endsWith('job_id='+secondJob)) {
      const fields={mint,query_scope:'wallet',focus_owner:owner,base_job_id:jobId};
      return {ok:true,status:200,json:async()=>url.startsWith('/api/cluster-analysis') ?
        {...fields,job_id:secondJob,status:'DONE'} : {...fields,ca_job_id:secondJob,observed_at:1792683606,wallet_detail:{owner,raw:'191',supply_pct:'1.5'},decimals:2}};
    }
    return new Promise(()=>{});
  }});
  h.element('cluster-mint').value=mint;
  h.context.renderClusterReport({...fixture,ca_job_id:jobId,query_scope:'overview'});
  const summary=h.element('cluster-summary').innerHTML;
  const click=h.element('cluster-result').listeners.get('click');
  await click({target:{closest:selector=>selector==='button[data-cluster-owner]' ? {dataset:{clusterOwner:owner}} : null}});
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(posts,[{mint,preset:'standard',scope:'wallet',owner,base_job_id:jobId}]);
  assert.equal(h.element('cluster-wallet-panel').hidden,false);
  assert.match(h.element('cluster-wallet-detail').innerHTML,/1\.91/);
  assert.equal(h.element('cluster-summary').innerHTML,summary);
  await h.element('cluster-full-query').listeners.get('click')();
  assert.deepEqual(posts[1],{mint,preset:'standard',scope:'full',base_job_id:jobId,base_report_sha256});
});

test('funding evidence displays verified payment legs grouped by the selected wallet and buy transaction',()=>{
  const h=harness(),owner='3'.repeat(32),first='4'.repeat(64),second='5'.repeat(64);
  const scope='MINT_WALLET_ACQUISITION_TRANSACTION';
  const acquisition={status:'CONFIRMED_BOUNDED',history_scope:'EARLIEST_OBSERVED_SLOT_INTRA_SLOT_ORDER_UNVERIFIED',
    same_slot_buy_signatures:[first,second]};
  const leg=(signature,asset,amount_raw,decimals,amount_basis)=>({source:owner,signature,asset,amount_raw,decimals,amount_basis});
  const evidence=[
    leg(first,'SOL','1234567890',9,'WALLET_NET_OUTFLOW'),
    leg(first,'So11111111111111111111111111111111111111112','9007199254740993',9,'INSTRUCTION_BOUND_PAYMENT'),
    leg(second,'EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v','2500001',6,'NET_WALLET_PAIR'),
  ];
  const report={mint,query_scope:'wallet',focus_owner:owner,coverage:{funding_scope:scope},
    wallet_detail:{owner,first_acquisition:acquisition,
      funding:{scope,status:'ACQUISITION_TRANSACTION_VERIFIED',evidence}}};
  const render=()=>{
    h.context.renderClusterWalletReport(report);
    return h.element('cluster-wallet-detail').innerHTML;
  };
  let html=render();
  assert.match(html,/本币买入资金/);
  assert.match(html,/1\.23 SOL 钱包净支出/);
  assert.match(html,/9,007,199\.25 WSOL 可核对支付/);
  assert.match(html,/2\.5 USDC 钱包净交换量/);
  assert.match(html,/同一 slot 有多笔候选，首买顺序未核实/);
  assert.equal((html.match(/查看候选买入交易/g)||[]).length,2);
  for (const signature of [first,second]) assert.ok(html.includes('https://solscan.io/tx/'+signature));
  assert.match(html,/上游资金来源未核实/);
  assert.doesNotMatch(html,/首买前资金转入|已核实上游/);

  const funding=report.wallet_detail.funding;
  funding.evidence=evidence.slice(0,2);
  assert.match(render(),/部分候选的资金未核实/);
  for (const conflict of [{source:mint},{signature:'7'.repeat(64)},{asset:mint}]) {
    funding.evidence=[{...evidence[0],...conflict}];
    html=render();
    assert.match(html,/本笔买入资金未核实/);
    assert.doesNotMatch(html,/查看候选买入交易/);
  }
  funding.status='ACQUISITION_TRANSACTION_UNAVAILABLE';
  assert.match(render(),/本笔买入资金未核实/);
  funding.status='NO_VERIFIED_ACQUISITION';
  assert.match(render(),/未找到可核实的买入/);
});

test('wallet trade coverage distinguishes assessed zero from missing history, originals, and legacy coverage',()=>{
  const h=harness(),owner='3'.repeat(32),signature='4'.repeat(64);
  const report={mint,query_scope:'wallet',focus_owner:owner,decimals:6,wallet_detail:{owner}};
  const pnl={version:1,basis:'GROSS_FIFO_EXCLUDING_NETWORK_FEES',owner,mint,transactions:[]};
  const render=coverage=>{
    report.wallet_detail.pnl={...pnl,coverage};
    h.context.renderClusterWalletReport(report);
    return h.element('cluster-wallet-detail').innerHTML;
  };
  assert.doesNotMatch(render(undefined),/cluster-wallet-coverage|已识别 0 笔买卖/);
  assert.match(render({state:'COMPLETE',unclassified_target_movements:0,unavailable_transactions:0,incomplete_history:false}),
    /class="cluster-wallet-coverage">已识别 0 笔买卖 · 仅已读本币账户，关闭账户全集未证实<\/p>/);
  assert.match(render({state:'PARTIAL',unclassified_target_movements:0,unavailable_transactions:0,incomplete_history:true}),
    /已识别 0 笔买卖 · 本次交易记录不完整/);
  const partial=render({state:'PARTIAL',unclassified_target_movements:0,unavailable_transactions:1,incomplete_history:false});
  assert.match(partial,/已识别 0 笔买卖 · 1 笔交易原件未取得/);
  assert.doesNotMatch(partial,/cluster-wallet-trades/);
  pnl.transactions=[{signature,slot:123,side:'BUY',token_raw:'1000000',quote:null}];
  const identified=render({state:'PARTIAL',unclassified_target_movements:17,unavailable_transactions:2,incomplete_history:true});
  assert.match(identified,/已识别 1 笔买卖 · 17 笔本币变动未识别 · 2 笔交易原件未取得 · 本次交易记录不完整/);
  assert.equal((identified.match(/https:\/\/solscan\.io\/tx\//g) || []).length,1);
});

test('full report opens wallet detail without surfacing an unrelated transfer',()=>{
  const h=harness(),owner='3'.repeat(32),source='4'.repeat(32);
  const holders=[{rank:1,owner,deep_scanned:true,funding:{source,sol:'1.25'}}];
  const report={...fixture,query_scope:'full',ca_job_id:jobId,holders,
    coverage:{...fixture.coverage,funding_scope:'SELECTED_WALLET_ONLY',history_scan_mode:'SOURCE_END'}};
  h.context.renderClusterReport(report);
  assert.match(h.element('cluster-holders').innerHTML,/查询钱包明细/);
  assert.doesNotMatch(h.element('cluster-holders').innerHTML,/1\.25 SOL/);
});

test('missing launch evidence does not hide the chain-proven Pump creator',()=>{
  const h=harness();
  h.context.renderClusterReport({...fixture,launch_identity:{pump:{status:'VERIFIED_CHAIN_STATE',creator:mint}},
    launch_flow:{status:'PARTIAL',reason:'MALFORMED_SIGNATURE_PAGE'},quick_check:{dev:null}});
  const view=h.element('cluster-quick-check').innerHTML;
  assert.match(view,/创建者/);
  assert.doesNotMatch(view,/当前持仓未核实|卖出未核实|开盘覆盖不完整/);
  assert.doesNotMatch(view,/非 Pump.fun/);
});

test('Frank default buys opt in to historical USD evidence without loading market or old signal feeds',async()=>{
  const paths=[];
  const h=harness({initialView:'',responseFor:async(url,options)=>{
    paths.push(url);
    assert.equal(options.headers['X-Frank-Research-Read'],'1');
    assert.equal(options.headers['X-Frank-USD-Refresh'],'1');
    const rows=url.includes('mint=') ? [] : [
      {mint,signature:mint,at:1792683606,name:'<b>样例</b>',quantity:'1',paid:'0.5',currency:'USDC',spent_usd:'12.345',entry_price_usd:'0.00000001234'},
      {mint:pendingMint,signature:pendingMint,at:1792683605,name:'多跳样例',quantity:'42',paid:null,currency:null},
    ];
    return {ok:true,json:async()=>({status:'LOCAL_EVIDENCE_ONLY',rows,next_cursor:null,scanner_coverage:'CAUGHT_UP'})};
  }});
  await new Promise(resolve=>setImmediate(resolve));
  assert.match(h.element('frank-buy-rows').innerHTML,/\$12\.35/);
  assert.match(h.element('frank-buy-rows').innerHTML,/\$0\.000000012/);
  assert.equal((h.element('frank-buy-rows').innerHTML.match(/data-buy-usd>—<\/span>/g)||[]).length,2);
  assert.doesNotMatch(h.element('frank-buy-rows').innerHTML,/USDC|42 枚|仅展示/);
  assert.match(h.element('frank-buy-rows').innerHTML,/&lt;b&gt;样例&lt;\/b&gt;/);
  assert.match(h.element('frank-buy-rows').innerHTML,/data-cluster-ca/);
  assert.deepEqual(paths,['/api/frank-buys?days=7']);
  h.element('frank-buy-mint').value=mint;
  await h.context.loadFrankBuys();
  assert.equal(h.element('frank-buy-rows').innerHTML,'');
  assert.match(h.element('frank-buy-status').textContent,/这段时间没有已核实的买入记录/);
  assert.deepEqual(paths,['/api/frank-buys?days=7','/api/frank-buys?days=7&mint='+mint]);
});

function buyUsdTestRow(key) {
  const cells=[{textContent:'—',innerHTML:''},{textContent:'—',innerHTML:''}];
  return {dataset:{frankBuyKey:key},querySelectorAll:()=>cells,cells};
}

function buyUsdTestResult(rows,next_cursor=null,usd_pending=false,usd_refresh_cursor=null) {
  return {ok:true,json:async()=>({status:'LOCAL_EVIDENCE_ONLY',rows,next_cursor,usd_pending,usd_refresh_cursor})};
}

function buyUsdTestObservation(buy,spent,price) {
  return {...buy,estimated_spent_usd:spent,estimated_entry_price_usd:price,
    usd_estimate_basis:'PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND'};
}

test('buy USD refresh stays active for both pages after loading older buys',async()=>{
  const first={mint,signature:mint,at:1792683606,usd_row_key:'a'.repeat(64)};
  const second={...first,at:first.at-10,usd_row_key:'b'.repeat(64)};
  const timers=[],queries=[];
  const responses=[
    buyUsdTestResult([first],'next',true,'usd.first'),
    buyUsdTestResult([second],null,true,'usd.second'),
    buyUsdTestResult([buyUsdTestObservation(first,'55','5.50')]),
    buyUsdTestResult([buyUsdTestObservation(second,'28','1.40')]),
  ];
  const h=harness({initialView:'#buys',setTimeout(callback,delay){if(delay===1000) timers.push(callback);},responseFor:async url=>{
    queries.push(url);
    return responses.shift();
  }});
  await new Promise(resolve=>setImmediate(resolve));
  await h.context.loadFrankBuys(true);
  const rows=h.element('frank-buy-rows');
  const firstRow=buyUsdTestRow(first.usd_row_key),secondRow=buyUsdTestRow(second.usd_row_key);
  rows.children=[firstRow,secondRow];
  assert.equal((rows.innerHTML.match(/data-frank-buy-key=/g)||[]).length,2);
  assert.equal(timers.length,2);
  await timers.shift()();
  assert.match(firstRow.cells[0].innerHTML,/\$55</);
  assert.match(firstRow.cells[1].innerHTML,/\$5\.5</);
  assert.equal(secondRow.cells[0].innerHTML,'');
  await timers.shift()();
  assert.match(secondRow.cells[0].innerHTML,/\$28</);
  assert.match(secondRow.cells[1].innerHTML,/\$1\.4</);
  assert.deepEqual(queries,[
    '/api/frank-buys?days=7','/api/frank-buys?days=7&cursor=next',
    '/api/frank-buys?days=7&cursor=usd.first','/api/frank-buys?days=7&cursor=usd.second',
  ]);
});

test('buy USD refresh drops responses after filter changes and after leaving the buy view',async()=>{
  const buy={mint,signature:mint,at:1792683606,usd_row_key:'a'.repeat(64)};
  const timers=[],finish=[];
  const first=buyUsdTestResult([buy],null,true);
  const completed=buyUsdTestResult([buyUsdTestObservation(buy,'55','5.50')]);
  const responses=[first,null,first,null];
  const h=harness({initialView:'#buys',setTimeout(callback,delay){if(delay===1000) timers.push(callback);},responseFor:async()=>{
    return responses.shift() || await new Promise(resolve=>finish.push(()=>resolve(completed)));
  }});
  await new Promise(resolve=>setImmediate(resolve));
  const oldFilter=timers.shift()();
  h.element('frank-buy-days').value='30';
  await h.context.loadFrankBuys();
  const visibleRow=buyUsdTestRow(buy.usd_row_key);
  h.element('frank-buy-rows').children=[visibleRow];
  finish.shift()();
  await oldFilter;
  assert.deepEqual(visibleRow.cells.map(cell=>cell.innerHTML),['','']);
  const oldView=timers.shift()();
  h.context.setView('cluster');
  finish.shift()();
  await oldView;
  assert.deepEqual(visibleRow.cells.map(cell=>cell.innerHTML),['','']);
});

test('hidden buy pages keep their source deadline and resume once after becoming visible',async()=>{
  const buy={mint,signature:mint,at:1792683606,usd_row_key:'a'.repeat(64)};
  let now=5_000,nextId=1,requests=0;
  const timers=new Map(),listeners=new Map();
  const h=harness({
    initialView:'#buys',documentListeners:listeners,Date:class extends Date {static now(){return now;}},
    setTimeout(callback,delay){const id=nextId++;timers.set(id,{callback,delay});return id;},
    clearTimeout(id){timers.delete(id);},
    responseFor:async()=>{
      requests++;
      return requests===1
        ? {ok:true,json:async()=>({status:'LOCAL_EVIDENCE_ONLY',rows:[buy],usd_pending:true,usd_retry_after_seconds:124})}
        : buyUsdTestResult([buyUsdTestObservation(buy,'55','5.50')]);
    },
  });
  await new Promise(resolve=>setImmediate(resolve));
  const rendered=buyUsdTestRow(buy.usd_row_key);
  h.element('frank-buy-rows').children=[rendered];
  const show=hidden=>{h.context.document.hidden=hidden;listeners.get('visibilitychange')();};
  const pending=()=>[...timers.values()].map(task=>task.delay);
  assert.ok(pending().includes(124000));
  const startupZeroIds=new Set([...timers].filter(([,task])=>task.delay===0).map(([id])=>id));
  show(true);
  now+=100_000;
  show(false);
  assert.equal(pending().filter(delay=>delay===24_000).length,1);
  show(true);
  now+=30_000;
  assert.equal(requests,1);
  show(false);show(false);
  const due=[...timers].filter(([id,task])=>!startupZeroIds.has(id) && task.delay===0).map(([,task])=>task);
  assert.equal(due.length,1);
  await due[0].callback();
  assert.equal(requests,2);
  assert.match(rendered.cells[0].innerHTML,/\$55</);
  assert.match(rendered.cells[1].innerHTML,/\$5\.5</);
});

test('buy history distinguishes a known lag, missing progress, and a caught-up empty result',async()=>{
  const h=harness();
  for (const [coverage,message] of [
    ['CATCHING_UP','采集尚未追平，暂无已核实的买入记录。'],
    [undefined,'暂无已核实的买入记录，采集进度待确认。'],
    ['CAUGHT_UP','这段时间没有已核实的买入记录。'],
  ]) {
    h.setResponse(async()=>({ok:true,json:async()=>({
      status:'LOCAL_EVIDENCE_ONLY',rows:[],next_cursor:null,scanner_coverage:coverage,
    })}));
    await h.context.loadFrankBuys();
    assert.equal(h.element('frank-buy-status').textContent,message);
    assert.equal(h.element('frank-buy-table').hidden,true);
  }
});

test('signed activity follows its cursor and reaches past the old 200-row ceiling',async()=>{
  const h=harness();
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
  const h=harness();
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

test('Frank money keeps every integer digit and rounds only the significant fraction',()=>{
  const {context}=harness();
  for (const [value,expected] of [
    ['1000.002333','$1,000.0023'], ['0.0049','$0.0049'], ['19.315','$19.32'],
    ['0.008319757381390525','$0.0083'], ['0.000000012345','$0.000000012'],
    [1.2345e-8,'$0.000000012'], ['1.344999999999999999','$1.34'],
    ['1.345000000000000000','$1.35'], ['9999.9999','$10,000'],
    ['-500.007654','-$500.0077'], ['500.0000','$500'], ['0','$0'], [null,'—'],
  ]) {
    assert.equal(context.formatMoney(value,{prefix:'$',signed:true,missing:'—'}),expected);
  }
  const row=context.frankBuyRow({mint,signature:mint,at:1792683606,
    spent_usd:'1000.002333',entry_price_usd:'0.0049'});
  assert.match(row,/data-buy-usd>\$1,000\.0023</);
  assert.match(row,/data-buy-usd>\$0\.0049</);
});

test('Frank USD same-second market conversions are visibly approximate and not exact fills',()=>{
  const h=harness(), row={mint,signature:mint,at:1792683606,spent_usd:null,entry_price_usd:null,
    estimated_spent_usd:'0.4935',estimated_entry_price_usd:'0.24675',
    usd_estimate_basis:'PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND'};
  const rendered=h.context.frankBuyRow(row);
  assert.equal((rendered.match(/并非美元实付/g)||[]).length,2);
  assert.ok(rendered.includes('$0.49') && rendered.includes('$0.25'));
  assert.match(h.context.frankBuyRow({...row,spent_usd:'0.30'}),/data-buy-usd>\$0\.3<\/span>/);
  assert.doesNotMatch(h.context.frankBuyRow({...row,usd_estimate_basis:'UNKNOWN'}),/≈/);
  assert.doesNotMatch(h.context.frankBuyRow({...row,estimated_spent_usd:'<script>'}),/<script>/);
});

const tradePool='11111111111111111111111111111112';
const tradePeer='11111111111111111111111111111113';
const alternatePool='11111111111111111111111111111114';
function tradesReport() {
  return {...fixture,ca_job_id:jobId,query_scope:'overview',
    token_profile:{status:'OK',is_initialized:true},
    market:{status:'OK',chain:'solana',mint,price_usd:'0.008319757381390525',
      main_pair:{pair_address:tradePool,base_address:mint,quote_address:tradePeer},
      pool_candidates:[{pair_address:alternatePool,base_address:tradePeer,quote_address:mint}]}};
}
function holderMarketReport(price) {
  const report=tradesReport();
  return {...report,market:{...report.market,source:'DEXSCREENER_API',price_usd:price,
    observed_at:fixture.observed_at-60}};
}
function tradesResponse(rows,{pool=tradePool,id=jobId,status='OK'}={}) {
  return {ok:true,json:async()=>({mint,job_id:id,pool,source:'GECKOTERMINAL_PUBLIC_API',currency:'USD',
    trades:{status,observed_at:1792683600,coverage:{},rows}})};
}
function prepareTradeTest(h,report=tradesReport()) {
  h.element('cluster-mint').value=report.mint;
  h.context.clusterPresentReport(report);
}
test('CA and buy amounts preserve integer and fractional meaning end to end',async()=>{
  const h=harness(), at=1792683600;
  const reference='0.008319757381390525';
  h.context.renderClusterPreview({mint,query_scope:'overview',status:'RUNNING',preview:{
    token_status:'OK',market_bound:true,price_usd:reference,
  }});
  assert.match(h.element('cluster-preview').innerHTML,/\$0\.0083</);

  const row=h.context.frankBuyRow({mint,signature:mint,at,entry_price_usd:'1245.6379321',spent_usd:'19.315'});
  assert.match(row,/data-buy-usd>\$19\.32</);
  assert.match(row,/data-buy-usd>\$1,245\.64</);
  assert.doesNotMatch(row,/1245\.6379321/);
  for (const entry_price_usd of ['1.349999999999999999','1.350000000000000001']) {
    assert.match(h.context.frankBuyRow({mint,signature:mint,at,entry_price_usd}),/data-buy-usd>\$1\.35</);
  }

  prepareTradeTest(h);
  const visible=['cluster-summary','cluster-conclusion','cluster-market'].map(id=>h.element(id).innerHTML).join('');
  assert.match(visible,/\$0\.0083</);
  assert.doesNotMatch(visible,/0\.008319757381390525/);
  const rows=[{wallet:tradePeer,side:'BUY',quantity:'8300.12345678',price_usd:'0.000000012345',
    usd_amount:'1000.002333',at,signature:'1'.repeat(64)}];
  const original=JSON.stringify(rows);
  h.setResponse(async()=>tradesResponse(rows));
  h.element('cluster-series-panel').open=true;
  await h.context.loadClusterTrades();
  const trades=h.element('cluster-series-trades').innerHTML;
  assert.match(trades,/<td>\$1,000\.0023<\/td><td>\$0\.000000012<\/td>/);
  assert.match(trades,/币量<\/summary><span>8,300\.12<\/span>/);
  assert.doesNotMatch(trades,/0\.000000012345|本池近期交易者/);
  assert.equal(JSON.stringify(rows),original);
});

test('Chinese CA summary deduplicates chain name and withholds a mismatched market',()=>{
  const h=harness(), report=storyReport();
  report.launch_identity={metadata:{status:'VERIFIED_CHAIN_STATE',mint,name:'Agency',symbol:'AGENCY'}};
  report.market={status:'OK',chain:'solana',mint:pendingMint,name:'错代币',symbol:'错',price_usd:'99'};
  report.narrative.evidence.push({...report.narrative.evidence[0],excerpt:'该社区用公开网页训练人工智能模型。'});
  h.context.renderClusterReport(report);
  const summary=h.element('cluster-summary').innerHTML;
  assert.equal((summary.match(/Agency/gi)||[]).length,1);
  assert.doesNotMatch(summary,/错代币|\$99/);
  assert.match(h.element('cluster-story').innerHTML,/该社区用公开网页训练人工智能模型/);
});

test('trades open without loading and discard late responses after a requested pool switch',async()=>{
  const h=harness(),panel=h.element('cluster-series-panel');
  prepareTradeTest(h);
  assert.equal(panel.hidden,false);
  assert.equal(panel.open,true);
  assert.equal(h.element('cluster-series-load').textContent,'读取成交');
  const select=h.element('cluster-series-pool');
  select.value=alternatePool;
  select.listeners.get('change')();
  assert.equal(h.requests.filter(x=>x.url.includes('/api/cluster-market-')).length,0);
  select.value=tradePool;
  select.listeners.get('change')();
  const stale=deferred();
  const rows=amount=>[{wallet:tradePeer,side:'BUY',usd_amount:amount,
    at:1792683600,signature:'1'.repeat(64)}];
  h.setResponse(url=>url.includes('pool='+tradePool) ? stale.promise :
    Promise.resolve(tradesResponse(rows('71'),{pool:alternatePool})));
  h.element('cluster-series-load').listeners.get('click')();
  select.value=alternatePool;
  select.listeners.get('change')();
  await tick();
  stale.resolve(tradesResponse(rows('42')));
  await tick();
  assert.equal(h.element('cluster-series-load').textContent,'刷新成交');
  assert.match(h.element('cluster-series-trades').innerHTML,/>\$71</);
  assert.doesNotMatch(h.element('cluster-series-trades').innerHTML,/>\$42</);
  h.element('cluster-series-side').value='SELL';
  h.element('cluster-series-side').listeners.get('change')();
  assert.doesNotMatch(h.element('cluster-series-trades').innerHTML,/>\$71</);
  h.element('cluster-series-side').value='ALL';
  h.element('cluster-series-wallet').value=alternatePool;
  h.element('cluster-series-wallet').listeners.get('input')();
  assert.doesNotMatch(h.element('cluster-series-trades').innerHTML,/>\$71</);
  assert.equal(h.requests.filter(x=>x.url.startsWith('/api/cluster-market-trades?')).length,2);
  assert.ok(h.requests.every(r=>r.method==='GET' && !/market-series|period=|before=/.test(r.url)));
});

test('trades refresh preserves matching rows on failure and never uses an unrelated report',async()=>{
  const h=harness();
  prepareTradeTest(h);
  h.element('cluster-series-panel').open=true;
  const trades=h.element('cluster-series-trades'), status=h.element('cluster-series-status');
  const rows=amount=>[{wallet:tradePeer,side:'BUY',usd_amount:amount,at:1792683600,signature:'1'.repeat(64)}];
  h.setResponse(async()=>tradesResponse(rows('742')));
  await h.context.loadClusterTrades();
  const cached=trades.innerHTML;
  assert.match(cached,/>\$742</);

  h.setResponse(async()=>{throw new Error('fixture unavailable');});
  await h.context.loadClusterTrades(true);
  assert.match(status.textContent,/保留上次成交/);
  assert.equal(trades.innerHTML,cached);

  h.setResponse(async()=>tradesResponse(rows('842'),{id:'b'.repeat(32)}));
  await h.context.loadClusterTrades(true);
  assert.equal(trades.innerHTML,cached);
  h.setResponse(async()=>tradesResponse(rows('942'),{status:'STALE'}));
  await h.context.loadClusterTrades(true);
  assert.match(trades.innerHTML,/上次更新.*>\$942</s);
  assert.equal(status.textContent,'');
  assert.equal(new URL(h.requests.at(-1).url,'http://localhost').searchParams.get('refresh'),'1');
});

test('a priced reverse fallback selects the matching trade pool without loading it automatically',async()=>{
  const h=harness();
  const report={...tradesReport(),decimals:0,holders:[{owner:'3'.repeat(32),raw:'1000',role:'ORDINARY'}],
    market:{status:'UNAVAILABLE',reason:'NO_BASE_TOKEN_PAIR',chain:'solana',mint,
    pool_candidates:[{pair_address:tradePool,base_address:tradePeer,quote_address:mint},
      {pair_address:alternatePool,base_address:tradePeer,quote_address:mint}],
    reverse_market:{status:'OK',source:'GECKOTERMINAL_PUBLIC_API',response_sha256:'a'.repeat(64),mint,
      pool_address:alternatePool,quote_address:tradePeer,target_orientation:'QUOTE',price_usd:'0.007',
      observed_at:fixture.observed_at-60}}};
  prepareTradeTest(h,report);
  const select=h.element('cluster-series-pool');
  assert.equal(select.value,alternatePool);
  assert.ok(select.innerHTML.includes(tradePool) && select.innerHTML.includes(alternatePool));
  assert.match(h.element('cluster-summary').innerHTML,/\$0\.007/);
  assert.match(h.element('cluster-holders').innerHTML,/<td>\$7<\/td>/);
  assert.ok(!h.requests.some(({url})=>url.includes('/api/cluster-market-')));
  h.setResponse(async()=>tradesResponse([],{pool:alternatePool}));
  h.element('cluster-series-panel').open=true;
  await h.context.loadClusterTrades();
  assert.ok(h.requests.some(({url,method})=>method==='GET' && url.includes('pool='+alternatePool)));
});

test('avatar stays bound to the exact report mint and degrades on an untrusted source',()=>{
  const h=harness(), report=tradesReport();
  const url='https://cdn.dexscreener.com/cms/images/asset.png';
  prepareTradeTest(h,{...report,token_avatar:{mint,url,source:'DEXSCREENER_API'}});
  assert.match(h.element('cluster-summary').innerHTML,/class="ca-token-avatar".*<img.*referrerpolicy="no-referrer"/);
  for (const token_avatar of [{mint:tradePeer,url,source:'DEXSCREENER_API'},
      {mint,url,source:'GENERIC_WEBSITE'}, {mint,url:'javascript:alert(1)',source:'CHAIN_METADATA_URI'}]) {
    prepareTradeTest(h,{...report,token_avatar});
    assert.match(h.element('cluster-summary').innerHTML,/class="ca-token-avatar"/);
    assert.doesNotMatch(h.element('cluster-summary').innerHTML,/<img/);
  }
});

function pairedBatchesFixture(status='NEAR_TIME_DIFFERENCES'){
  return {version:1,status,secondary_provider:'PUBLICNODE',
    scope:'ALL_PROVIDED_TOKEN_ACCOUNTS_AND_MINT_SUPPLY; NOT_INDEPENDENT_ENUMERATION',
    accounts_compared:25,matches:21,differences:3,missing:1,batches_completed:3,rows:[],
    batches:[
      {index:0,address_offset:0,address_count:10,primary_slot:400,secondary_slot:400,matches:9,differences:1,missing:0},
      {index:1,address_offset:10,address_count:10,primary_slot:402,secondary_slot:403,matches:8,differences:1,missing:1},
      {index:2,address_offset:20,address_count:5,primary_slot:410,secondary_slot:410,matches:4,differences:1,missing:0},
    ]};
}
test('signed activity retains loaded rows when paging fails and restarts after a ledger change',async()=>{
  const h=harness();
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

test('local CA translation uses installed browser models and keeps the evidence link', async()=>{
  const h=harness(),c=h.context, block=h.element('cluster-story-translation');
  block.setAttribute=(key,value)=>{block[key]=value;};
  c.LanguageDetector={availability:async()=> 'available',create:async()=>({
    detect:async()=>[{detectedLanguage:'en',confidence:0.95}],
  })};
  let options;
  c.Translator={availability:async()=> 'available',create:async input=>{
    options=input;
    return {translate:async text=>{
      assert.equal(text,'This token is a community mascot.');
      return '这个代币是社区吉祥物。';
    }};
  }};
  const row={name:'Token',classification:'THIRD_PARTY_CLAIM',excerpt:'This token is a community mascot.',
    response_sha256:'a'.repeat(64),source_url:'https://example.test/mascot'};
  const report={mint,narrative:{evidence:[row]}};
  let original;
  const rendered=c.clusterNarrativeHeadline(report,text=>{original=text;});
  assert.match(rendered,/example.test\/mascot/);
  assert.match(rendered,/cluster-story-translation/);
  assert.doesNotMatch(rendered,/This token is a community mascot/);
  c.localTranslationReport=report;
  vm.runInContext('clusterVisibleReport=localTranslationReport',c);
  await c.translateClusterStory(report,original);
  assert.equal(options.sourceLanguage,'en');
  assert.equal(options.targetLanguage,'zh');
  assert.equal(block.textContent,'这个代币是社区吉祥物。');
  assert.equal(block.hidden,false);
  assert.equal(h.requests.length,0);
});

test('missing model stays offline and late translation cannot cross from an old CA', async()=>{
  const h=harness(),c=h.context, block=h.element('cluster-story-translation');
  block.setAttribute=()=>{};
  c.LanguageDetector={availability:async()=> 'available',create:async()=>({
    detect:async()=>[{detectedLanguage:'en',confidence:1}],
  })};
  const old={mint}, next={mint:'33333333333333333333333333333333'};
  c.localTranslationReport=old;
  vm.runInContext('clusterVisibleReport=localTranslationReport',c);
  c.Translator={availability:async()=> 'downloadable',create:async()=>assert.fail('no model download')};
  await c.translateClusterStory(old,'This mascot belongs to our community.');
  let resolve, started;
  const ready=new Promise(r=>{started=r;});
  c.Translator={availability:async()=> 'available',create:async()=>({
    translate:()=>new Promise(r=>{resolve=r;started();}),
  })};
  const waiting=c.translateClusterStory(old,'This mascot belongs to our community.');
  await ready;
  c.localTranslationReport=next;
  vm.runInContext('clusterVisibleReport=localTranslationReport',c);
  resolve('这条旧叙事不能串到新币。');
  await waiting;
  assert.equal(block.textContent,'');
  assert.equal(h.requests.length,0);
});

test('narrative opening uses no language controls and does not download a missing detector', async()=>{
  const h=harness(),c=h.context,report=storyReport();
  let probes=0, creates=0;
  c.LanguageDetector={availability:async()=>{probes++;return 'downloadable';},create:async()=>{creates++;}};
  c.Translator={availability:async()=> 'available',create:async()=>{creates++;}};
  c.renderClusterReport(report);
  const summary=h.element('cluster-summary').innerHTML, story=h.element('cluster-story').innerHTML;
  const popup=h.element('cluster-narrative-popover');
  assert.doesNotMatch(summary,/cluster-narrative-popover/);
  assert.match(story,/https:\/\/project\.example\.org\//);
  assert.doesNotMatch(story,/原文语言|cluster-story-language|在本机翻译|语言包下载/);
  assert.equal(probes,0);
  const onToggle=popup.ontoggle;
  popup.open=false;
  onToggle();
  assert.equal(probes,0);
  popup.open=true;
  onToggle();
  await tick();
  assert.equal(probes,1);
  assert.equal(creates,0);
  assert.equal(popup.ontoggle,null);
  assert.equal(h.requests.length,0);
});

test('Japanese text is detected as a translation candidate and links the original without controls',()=>{
  const h=harness(),c=h.context;
  let original;
  const source='地域の有志が作った公共プロジェクトです。';
  const html=c.clusterNarrativeHeadline({mint,narrative:{evidence:[{
    classification:'THIRD_PARTY_CLAIM',source_url:'https://example.test/jp',response_sha256:'b'.repeat(64),excerpt:source,
  }]}},text=>{original=text;});
  assert.equal(original,source);
  assert.match(html,/https:\/\/example.test\/jp/);
  assert.doesNotMatch(html,/公共プロジェクト|cluster-story-language|在本机翻译/);
});

test('a pending available-only translator is disposed without updating a different CA', async()=>{
  const h=harness(),c=h.context,old={mint},next={mint:'33333333333333333333333333333333'};
  let finish, started, translated=false, released=false;
  const ready=new Promise(resolve=>{started=resolve;});
  c.LanguageDetector={availability:async()=> 'available',create:async()=>({
    detect:async()=>[{detectedLanguage:'en',confidence:1}],
  })};
  c.Translator={availability:async()=> 'available',create:opts=>{
    assert.deepEqual({...opts},{sourceLanguage:'en',targetLanguage:'zh'});
    return new Promise(resolve=>{finish=resolve;started();});
  }};
  c.localTranslationReport=old;
  vm.runInContext('clusterVisibleReport=localTranslationReport',c);
  const pending=c.translateClusterStory(old,'Public sample only.');
  await ready;
  c.localTranslationReport=next;
  vm.runInContext('clusterVisibleReport=localTranslationReport',c);
  finish({translate:()=>{translated=true;}, destroy:()=>{released=true;}});
  await pending;
  assert.equal(released,true);
  assert.equal(translated,false);
  assert.equal(h.element('cluster-story-translation').hidden,true);
});

test('compact PumpSwap LP supply retains selected-pool and chain evidence checks',()=>{
  const h=harness(), poolAddress='4'.repeat(32), quote='3'.repeat(32);
  const r={...fixture,market:{status:'OK',source:'DEXSCREENER_API',mint,
    main_pair:{pair_address:poolAddress,base_address:mint,quote_address:quote}}};
  const pool=r.pool_vaults={status:'VAULT_BALANCE_SNAPSHOT',mint,pool_address:poolAddress,snapshot_slot:101,
    target:{mint,vault:'A',authority:poolAddress},quote:{mint:quote,vault:'B',authority:poolAddress},
    protocol:'PUMPSWAP',pool_program:'pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA',response_sha256:'e'.repeat(64)};
  const evidence={version:1,status:'SUPPLY_OBSERVED',pool_address:poolAddress,snapshot_slot:101,
    response_sha256:pool.response_sha256, scope:'SAME_FINALIZED_SLOT_SUPPLY_OBSERVATION_NOT_BURN_OR_LOCK',
    layout_reference_blob:'d907b16a91f035aeb3c3182bfa0972a91bf23a86',burn_attribution:'UNVERIFIED',lock_status:'UNVERIFIED',
    lp_mint:'9'.repeat(32),token_program:'TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb',
    pool_counter_raw:'901',mint_supply_raw:'300',counter_minus_mint_supply_raw:'601',decimals:0};
  pool.lp_supply_evidence=evidence;
  const render=()=>{h.context.renderClusterReport(r);return h.element('cluster-market').innerHTML;};
  assert.match(render(),/LP 供应量.*300 枚.*锁仓与销毁未核实/);
  pool.lp_supply_evidence={...evidence,pool_counter_raw:'1000000601',mint_supply_raw:'1000000000',decimals:6};
  assert.match(render(),/LP 供应量.*1K 枚.*锁仓与销毁未核实/);
  pool.lp_supply_evidence={...evidence,decimals:undefined};
  assert.match(render(),/LP 供应量<\/span><strong>—<\/strong>.*精度未核实 · 原始数量 300/);
  for (const bad of [{pool_address:'WRONG'},{snapshot_slot:102},{response_sha256:'d'.repeat(64)},
    {lp_mint:r.mint},{counter_minus_mint_supply_raw:'602'},
    {lock_status:'LOCKED'},{mint_supply_raw:'<unsafe>'},{token_program:'WRONG'}]) {
    pool.lp_supply_evidence={...evidence,...bad};
    assert.doesNotMatch(render(),/LP 供应量|<unsafe>/);
  }
});

test('compact Meteora permanent lock only shows verified native pool units',()=>{
  const h=harness(),pool='4'.repeat(32),quote='3'.repeat(32);
  const r={...fixture,market:{status:'OK',source:'DEXSCREENER_API',mint,
    main_pair:{pair_address:pool,base_address:mint,quote_address:quote}}};
  const program='cpamdpZCGKUy5JxQXB4dcpGPiikHawvSWAd6mEn1sGG';
  const lock={version:1,status:'PERMANENT_LOCK_AGGREGATE_OBSERVED',
    scope:'NATIVE_POOL_LIQUIDITY_UNITS_NOT_VAULT_BALANCES_OR_POSITION_RIGHTS',commitment:'finalized',
    pool_address:pool,pool_program:program,target_mint:mint,quote_mint:quote,
    snapshot_slot:101,response_sha256:'a'.repeat(64),layout_reference_blob:'2a9ab1d5f48a485c946d786a5ea9d324d94752eb',
    layout_version:1,liquidity_raw:'143634367777540396383832646846',permanent_lock_liquidity_raw:'8589934592000000001'};
  r.pool_vaults={status:'INCOMPLETE_EVIDENCE',reason:'VAULTS_NOT_VERIFIED_FOR_METEORA_DAMM_V2',mint,pool_address:pool,
    discovery_slot:101,protocol:'METEORA_DAMM_V2',pool_program:program,pool_lock_evidence:lock};
  const render=()=>{h.context.renderClusterReport(r);return h.element('cluster-market').innerHTML;};
  assert.match(render(),/永久锁仓.*流动性单位/);
  assert.doesNotMatch(render(),/\$|%/);
  r.pool_vaults.pool_lock_evidence={...lock,permanent_lock_liquidity_raw:'0'};
  assert.match(render(),/永久锁仓.*<strong>0<\/strong>/);
  for (const bad of [{pool_address:'WRONG'},{snapshot_slot:102},{pool_program:'WRONG'},{quote_mint:r.mint},
    {commitment:'confirmed'},{layout_version:2},{permanent_lock_liquidity_raw:'-1'},
    {permanent_lock_liquidity_raw:'143634367777540396383832646847'},{liquidity_raw:'340282366920938463463374607431768211456'}]) {
    r.pool_vaults.pool_lock_evidence={...lock,...bad};
    assert.doesNotMatch(render(),/永久锁仓/);
  }
});

test('selected pool shows both finalized token reserves separately from market liquidity',()=>{
  const h=harness(),pair='3'.repeat(32),vault='4'.repeat(32),quoteVault='5'.repeat(32);
  const program='TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA';
  const wsol='So11111111111111111111111111111111111111112';
  const market={mint,status:'OK',source:'DEXSCREENER_API',name:'Demo Token',symbol:'DEMO',
    main_pair:{pair_address:pair,base_address:mint,quote_address:wsol,liquidity_usd:24520}};
  const reserve={version:1,status:'VAULT_BALANCE_SNAPSHOT',source:'SOLANA_FINALIZED_RAW_ACCOUNTS',
    commitment:'finalized',scope:'RAW_VAULT_BALANCES_AND_DOCUMENTED_RESERVE_MODEL_NOT_MARKET_PRICE',
    protocol:'PUMPSWAP',pool_program:'pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA',
    mint,pool_address:pair,vault_authority:pair,discovery_slot:100,snapshot_slot:101,response_sha256:'a'.repeat(64),
    target:{mint,vault,authority:pair,token_program:program,raw:'408268367911150',decimals:6},
    quote:{mint:wsol,vault:quoteVault,authority:pair,token_program:program,raw:'98118887439',decimals:9}};
  const report={...fixture,market,decimals:6,token_profile:{status:'OK',is_initialized:true,program_id:program}};
  const render=(pool=reserve,m=market)=>{
    h.context.renderClusterReport({...report,market:m,pool_vaults:pool});
    return h.element('cluster-market').innerHTML;
  };
  const archived=render();
  assert.match(archived,/data-pool-reserves.*链上储备.*408,268,367\.91 DEMO \/ 98\.12 WSOL.*槽位 101/);
  assert.doesNotMatch(archived,/\$|USD/);
  assert.match(render(reserve,{...market,chain:'solana'}),/408,268,367\.91 DEMO \/ 98\.12 WSOL/);
  assert.match(h.element('cluster-summary').innerHTML,/\$24\.52K/);
  assert.doesNotMatch(render(reserve,{...market,chain:'ethereum'}),/data-pool-reserves/);
  for (const wrong of [
    {source:'INDEXER'}, {commitment:'confirmed'}, {snapshot_slot:99}, {response_sha256:'invalid'},
    {pool_address:'7'.repeat(32)}, {vault_authority:'7'.repeat(32)}, {pool_program:'7'.repeat(32)},
    {target:{...reserve.target,decimals:5}}, {target:{...reserve.target,vault:quoteVault}},
    {quote:{...reserve.quote,authority:'7'.repeat(32)}}, {quote:{...reserve.quote,mint:'7'.repeat(32)}},
    {quote:{...reserve.quote,token_program:'invalid'}}, {quote:{...reserve.quote,raw:'18446744073709551616'}},
  ]) {
    assert.doesNotMatch(render({...reserve,...wrong}),/data-pool-reserves/);
  }
});

test('holder total requires a bound current-report supply and distinct positive wallet rows',()=>{
  const h=harness(),total=h.element('cluster-holder-total');
  const owner='3'.repeat(32),other='4'.repeat(32),supply='1000000';
  const rows=[{owner,raw:'700000'},{owner:other,raw:'300000'}];
  const ranks={status:'COMPLETE_SNAPSHOT',source:'SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS',mint,
    snapshot_slot:101,supply_slot:100,supply_raw:supply,total_raw:supply,nonzero_owner_count:2,
    response_sha256:'a'.repeat(64),owners:rows,
    supply_bracket:{method:'NO_MINT_AUTHORITY_MONOTONIC_SUPPLY_BRACKET',before_slot:100,after_slot:102,mint_authority_slot:99}};
  const base={...fixture,mint,supply_raw:supply,decimals:6};
  const render=(ranking=ranks,extra={})=>h.context.renderClusterReport({...base,holder_rankings:ranking,...extra});
  render();
  assert.equal(total.hidden,false);
  assert.equal(total.textContent,'持有人总数 2');
  for (const wrong of [{mint:other},{status:'INCOMPLETE_EVIDENCE'},{source:'INDEXER'},
    {nonzero_owner_count:3},{total_raw:'999999'},{owners:rows.slice(0,1)},{top20_reconciled:false},
    {owners:[rows[0],{...rows[1],owner}]},{supply_bracket:null}]) {
    render({...ranks,...wrong});
    assert.equal(total.hidden,true);
    assert.equal(total.textContent,'');
  }
  render(ranks,{coverage:{gaps:['POOL_HOLDER_SAME_SLOT_CONTRADICTION']}});
  assert.equal(total.hidden,true);
  render({...ranks,snapshot_slot:100,supply_bracket:null});
  assert.equal(total.hidden,false);
});

test('opening buyers show only verified sale evidence in a separate cell',()=>{
  const h=harness(),body=h.element('cluster-launch-buyers');
  const first='3'.repeat(64),second='4'.repeat(64),different='5'.repeat(64);
  const evidence={signature:first,slot:100,token_raw:'1000002333'};
  const buyer={owner:'3'.repeat(32),status:'PARTIAL_REDUCED',current_raw:'500000000',bought_raw:'1500000000'};
  const render=sales=>{
    h.context.renderClusterOpening({...fixture,decimals:6,launch_flow:{status:'PARTIAL',buyers:[
      {...buyer,verified_sales:sales}, {...buyer,owner:'4'.repeat(32)},
    ]}});
    return body.innerHTML;
  };
  const single=render([evidence,evidence,{signature:different,slot:99,token_raw:'0'},
    {signature:'https://unsafe.invalid',slot:99,token_raw:'5000000'}]);
  assert.match(single,/<td>当前余额减少<\/td><td class="ca-opening-sale">1,000\.0023 · /);
  assert.match(single,new RegExp('https://solscan.io/tx/'+first+'[^>]*>1 笔'));
  assert.match(single,/<td>当前余额减少<\/td><td class="ca-opening-sale">—<\/td>/);
  assert.doesNotMatch(single,/unsafe/);
  const multiple=render([evidence,{signature:second,slot:101,token_raw:'1234000'}]);
  assert.match(multiple,/<td class="ca-opening-sale">1,001\.24 · <details class="trade-proof"><summary>2 笔<\/summary>/);
  assert.ok(multiple.includes('https://solscan.io/tx/'+second));
  assert.doesNotMatch(render([{...evidence,slot:0}]),/https:\/\/solscan\.io\/tx\//);
});

test('focused wallet ATA evidence shows bounded history with closure and never lifetime ownership',()=>{
  const h=harness(),owner='3'.repeat(32),program='TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA';
  const out={mint,focus_owner:owner,token_profile:{program_id:program},wallet_detail:{owner}};
  const evidence={version:1,scope:'ONE_DERIVED_ATA_BOUNDED_NOT_LIFETIME',history_complete:false,owner,mint,address:'4'.repeat(32),
    token_program:program,pages:2,bound_transactions:2,unverified_transactions:0,unrelated_metadata_gaps:1,
    classification_gaps:0,stop_reason:'PAGE_LIMIT',
    earliest_observed_buy:{type:'MARKET_BUY',slot:101,signature:'5'.repeat(64),response_sha256:'b'.repeat(64),
      evidence_scope:'OWNER_BUY_WITH_POSITIVE_CANONICAL_ATA_DELTA'},
    observed_close:{slot:104,signature:'6'.repeat(64),response_sha256:'a'.repeat(64)}};
  out.wallet_detail.canonical_ata_history=evidence;
  h.context.renderClusterWalletReport(out);
  const html=h.element('cluster-wallet-detail').innerHTML;
  assert.match(html,/默认代币账户历史补查/);
  assert.match(html,/最早核实的买入所在 slot：101/);
  assert.match(html,/slot 104 的交易结束时已关闭，不能判断现在是否关闭/);
  assert.match(html,/不能确定终身首买/);
  out.wallet_detail.canonical_ata_history={...evidence,scope:'ONE_DERIVED_ATA_SOURCE_WINDOW_NOT_LIFETIME',
    pages:4,bound_transactions:52,stop_reason:'PROVIDER_EMPTY_PAGE'};
  assert.match(h.context.renderCanonicalAtaHistory(out),/核对 4 页；可绑定交易 52/);
  for (const bad of [{owner:'7'.repeat(32)},{mint:owner},{token_program:'other'},{pages:3},{history_complete:true}]) {
    out.wallet_detail.canonical_ata_history={...evidence,...bad};
    assert.equal(h.context.renderCanonicalAtaHistory(out),'');
  }
});

test('throttled holder rankings display a sample without leaking internal errors',()=>{
  const h=harness(), r=structuredClone(fixture);
  r.coverage.history_windows=[
    {owner:mint,address:mint,phase:'holder',stop_reason:'SOURCE_UNAVAILABLE',source_error:'RATE_LIMITED',next_before:'last-verified-cursor'},
    {owner:mint,address:mint,phase:'holder',stop_reason:'SOURCE_UNAVAILABLE',source_error:'https://private.invalid/SECRET'},
  ];
  r.holder_rankings={requested:true,status:'INCOMPLETE_EVIDENCE',reason:'SOURCE_UNAVAILABLE',source_error:'RATE_LIMITED',metrics:{GLOBAL_OWNER_TOP10_PCT:'99.8765'},owners:[]};
  h.context.renderClusterReport(r);
  assert.equal(h.element('cluster-holder-title').textContent,'持有人样本 · 来源限流');
  assert.doesNotMatch(h.element('cluster-holders').innerHTML,/SECRET|last-verified-cursor|99\.8765/);
});

test('largest-account lookup problems have distinct holder states and preserve verified results',()=>{
  const h=harness(), panel=h.element('cluster-quick-check'), body=h.element('cluster-holders');
  const report={...fixture,query_scope:'overview',ca_job_id:jobId,supply_raw:'1000'};
  const render=(error,options={})=>h.context.renderClusterReport({
    ...report,coverage:{gaps:[],largest_accounts_source_error:error},...options,
  });
  render('RATE_LIMITED');
  assert.ok(panel.innerHTML.includes('<dt>前十持仓</dt><dd>无数据</dd><small>来源限流</small>'));
  assert.ok(body.innerHTML.includes('来源限流'));
  assert.doesNotMatch(panel.innerHTML,/查看持仓明细/);
  render('SOURCE_UNAVAILABLE');
  assert.ok(panel.innerHTML.includes('<dt>前十持仓</dt><dd>无数据</dd><small>持仓读取失败</small>'));
  assert.ok(body.innerHTML.includes('持仓读取失败'));

  const owner='7'.repeat(32);
  const ranks={status:'COMPLETE_SNAPSHOT',snapshot_slot:100,supply_slot:100,supply_raw:'1000',
    owners:[{owner,raw:'1000',supply_pct:'100.0000'}]};
  render('RATE_LIMITED',{query_scope:'full',holder_rankings:ranks});
  assert.ok(panel.innerHTML.includes('<dt>前十持仓</dt><dd>100%</dd><small>按钱包余额</small>'));
  assert.ok(panel.innerHTML.includes('查看持仓明细'));
  assert.ok(body.innerHTML.includes('data-cluster-owner="'+owner+'"'));

  render('https://private.invalid/SECRET');
  assert.ok(panel.innerHTML.includes('<dt>前十持仓</dt><dd>无数据</dd>'));
  assert.doesNotMatch(panel.innerHTML+body.innerHTML,/SECRET|来源限流|持仓读取失败/);
  assert.equal(h.requests.filter(request=>request.method==='POST').length,0);
});

test('compact CA indicators distinguish a holder sample, verified opening counts and missing data',()=>{
  const h=harness(), c=h.context;
  const panel=h.element('cluster-quick-check');
  const summary={first_buyers:{count:31},snipers:{count:0}};
  const report={
    ...fixture, supply_raw:'1000000', holders:[{owner:'7'.repeat(32),raw:'358325',role:'ORDINARY'}],
    coverage:{...fixture.coverage,gaps:[]}, token_profile:{status:'OK',chain_permission_status:'PASS',
      mint_authority:null,freeze_authority:null}, assessment:{chain_permission_status:'PASS'},
    launch_flow:{status:'OK',summary},
  };
  c.renderClusterOpening(report);
  assert.match(panel.innerHTML,/<dt>前十持仓<\/dt><dd>35\.83%<\/dd><small>已读样本<\/small>/);
  assert.match(panel.innerHTML,/<dt>开盘买家<\/dt><dd>31 个地址<\/dd>/);
  assert.match(panel.innerHTML,/<dt>狙击<\/dt><dd>0 个地址<\/dd>/);
  assert.match(panel.innerHTML,/<dt>合约检查<\/dt><dd>未见活动权限<\/dd>/);
  c.renderClusterOpening({...report, launch_flow:{status:'PARTIAL',summary},
    coverage:{gaps:['TOP_ACCOUNT_CONTEXT_CONFLICT']}});
  assert.match(panel.innerHTML,/<dt>前十持仓<\/dt><dd>无数据<\/dd>/);
  assert.match(panel.innerHTML,/<dt>开盘买家<\/dt><dd>无数据<\/dd>/);
  assert.match(panel.innerHTML,/<dt>狙击<\/dt><dd>无数据<\/dd>/);
  const buyers=[{owner:'2'.repeat(32),sniper:true},{owner:'3'.repeat(32),sniper:false}];
  c.renderClusterOpening({...report, launch_flow:{status:'PARTIAL',
    create:{create_instruction_observed:true},buyers,unranked_cutoff_buyers:[buyers[0]]}});
  assert.match(panel.innerHTML,/<dt>开盘买家<\/dt><dd>2 个地址<\/dd><small>已核实样本<\/small>/);
  assert.match(panel.innerHTML,/<dt>狙击<\/dt><dd>1 个地址<\/dd><small>已核实样本<\/small>/);
  c.renderClusterOpening({...report, launch_flow:{status:'PARTIAL',
    create:{create_instruction_observed:true},buyers:buyers.slice(1)}});
  assert.match(panel.innerHTML,/<dt>狙击<\/dt><dd>无数据<\/dd>/);
});

test('Mayhem vault identification and the adjusted headline share use the same clickable holder projection',async()=>{
  const h=harness();
  const vault='BwWK17cbHxwWBKZkUYvzxLcNQ1YVyaFezduWbtm2de6s';
  const pool='3'.repeat(32);
  const wallet='4'.repeat(32);
  const zero='5'.repeat(32);
  const row=(owner,raw,role='ORDINARY')=>({owner,raw:String(raw),role});
  const base={...fixture,supply_raw:'1000',ca_job_id:jobId,query_scope:'overview',decimals:0};
  const panel=h.element('cluster-quick-check'),body=h.element('cluster-holders');
  const clickTop=()=>h.element('cluster-result').listeners.get('click')({
    target:{closest:selector=>selector==='[data-cluster-top-holders]' ? {} : null},
  });
  const render=report=>h.context.renderClusterReport(report);
  h.context.renderClusterPreview({mint,query_scope:'overview',preview:{
    adjusted_top10_pct:'99.8765',quick_check:{top10_ex_pool_program_pct:'98.7654'},
  }});
  assert.doesNotMatch(h.element('cluster-preview').innerHTML,/99\.88%|98\.77%/);
  for (const markedVault of [row(vault,500),row('6'.repeat(32),500,'PUMP_MAYHEM_VAULT')]) {
    render({...base,holders:[markedVault,row(pool,200,'PROTOCOL_VAULT'),row(wallet,300),row(zero,0)]});
    assert.match(body.innerHTML,/Mayhem 金库/);
    assert.ok(body.innerHTML.includes('data-cluster-owner="'+markedVault.owner+'"'));
    assert.match(panel.innerHTML,/<dt>前十持仓<\/dt><dd>30%<\/dd><small>已读样本 · 排除已识别池 · 排除 Mayhem 金库<\/small>/);
    await clickTop();
    assert.equal(h.element('cluster-holder-basis').textContent,'已读样本 · 排除已识别池 · 排除 Mayhem 金库');
    assert.equal((body.innerHTML.match(/<tr>/g)||[]).length,1);
    assert.ok(body.innerHTML.includes('data-cluster-owner="'+wallet+'"'));
    assert.doesNotMatch(body.innerHTML,new RegExp(markedVault.owner));
    h.element('cluster-holder-all').listeners.get('click')();
    assert.ok(body.innerHTML.includes('data-cluster-owner="'+markedVault.owner+'"'));
  }

  const holders=[80,60,40,30,20,10,9,8,7,6,5,5].map((raw,index)=>row('8'.repeat(31)+'123456789ABC'[index],raw));
  const oldMetric='69.1000';
  const ranks={status:'COMPLETE_SNAPSHOT',snapshot_slot:100,supply_slot:100,supply_raw:'1000',
    verified_pool_authorities:[pool],metrics:{GLOBAL_EX_VERIFIED_POOLS_OWNER_TOP10_PCT:oldMetric},
    owners:[row(vault,420),row(pool,300,'PROTOCOL_VAULT'),...holders]};
  render({...base,holder_rankings:ranks});
  assert.match(panel.innerHTML,/<dt>前十持仓<\/dt><dd>27%<\/dd><small>排除已核实池 · 排除 Mayhem 金库<\/small>/);
  assert.equal(ranks.metrics.GLOBAL_EX_VERIFIED_POOLS_OWNER_TOP10_PCT,oldMetric);
  await clickTop();
  assert.equal(h.element('cluster-holder-basis').textContent,'排除已核实池 · 排除 Mayhem 金库');
  assert.equal((body.innerHTML.match(/<tr>/g)||[]).length,10);
  assert.doesNotMatch(body.innerHTML,new RegExp(vault));
  assert.ok(body.innerHTML.includes('data-cluster-owner="'+holders[9].owner+'"'));
  assert.ok(!body.innerHTML.includes('data-cluster-owner="'+holders[10].owner+'"'));

  render({...base,holder_rankings:{...ranks,owners:ranks.owners.slice(0,3)},
    holders:[row(vault,420),row(pool,300,'PROTOCOL_VAULT'),row(wallet,50)]});
  assert.match(panel.innerHTML,/<dt>前十持仓<\/dt><dd>5%<\/dd><small>已读样本 · 排除已识别池 · 排除 Mayhem 金库<\/small>/);
  await clickTop();
  assert.equal((body.innerHTML.match(/<tr>/g)||[]).length,1);
  assert.ok(body.innerHTML.includes('data-cluster-owner="'+wallet+'"'));

  render({...base,holders:[row(vault,528),row(pool,472,'PROTOCOL_VAULT'),row(zero,0)]});
  assert.match(panel.innerHTML,/<dt>前十持仓<\/dt><dd>无数据<\/dd>/);
  await clickTop();
  assert.match(body.innerHTML,/Mayhem 金库/);
  assert.ok(body.innerHTML.includes('data-cluster-owner="'+vault+'"'));
});

test('verified ordinary Top10 projects the same ranked wallets in its headline and detail',async()=>{
  const h=harness(), panel=h.element('cluster-quick-check'), body=h.element('cluster-holders');
  const vault='BwWK17cbHxwWBKZkUYvzxLcNQ1YVyaFezduWbtm2de6s';
  const pool='3'.repeat(32), cex='4'.repeat(32);
  const row=(owner,raw,role='ORDINARY')=>({owner,raw:String(raw),role});
  const wallets=[80,60,40,30,20,10,9,8,7,6,5,5].map((raw,index)=>
    row('8'.repeat(31)+'123456789ABC'[index],raw,index<10 ? 'ORDINARY' : 'UNKNOWN'));
  const owners=[row(vault,400),row(pool,220,'UNKNOWN'),row(cex,100,'CEX'),...wallets];
  const key='GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT';
  const proof={
    method:'TOP10_PREFIX_ROLE_SUFFICIENT_SAME_ENUMERATION',
    metrics:{[key]:'27.0000'},
    prefix:{[key]:{owners_scanned:13,excluded_owners:[vault,pool,cex],blocker:null}},
  };
  const ranks={
    status:'COMPLETE_SNAPSHOT',source:'SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS',mint,
    snapshot_slot:100,supply_slot:100,supply_raw:'1000',total_raw:'1000',nonzero_owner_count:owners.length,
    response_sha256:'1'.repeat(64),decimals:0,owners,
    verified_pool_authorities:[pool],metrics:{GLOBAL_EX_VERIFIED_POOLS_OWNER_TOP10_PCT:'76.3000'},
    role_sufficient_top10:proof,
  };
  const render=holder_rankings=>h.context.renderClusterReport({...fixture,query_scope:'opening',
    ca_job_id:jobId,decimals:0,supply_raw:'1000',holder_rankings});
  render(ranks);
  assert.match(panel.innerHTML,/<dt>前十持仓<\/dt><dd>27%<\/dd><small>普通钱包 · 排除已识别特殊地址<\/small>/);
  await h.element('cluster-result').listeners.get('click')({
    target:{closest:selector=>selector==='[data-cluster-top-holders]' ? {} : null},
  });
  assert.deepEqual(Array.from(body.innerHTML.matchAll(/data-cluster-owner="([^"]+)"/g),match=>match[1]),
    wallets.slice(0,10).map(({owner})=>owner));
  assert.equal(h.element('cluster-holder-basis').textContent,'普通钱包 · 排除已识别特殊地址');

  const indexed={...ranks,source:'ALCHEMY_FINALIZED_GET_TOKEN_HOLDERS_AT_SLOT'};
  render(indexed);
  assert.match(panel.innerHTML,/普通钱包 · 排除已识别特殊地址/);
  render({...indexed,supply_slot:99});
  assert.doesNotMatch(panel.innerHTML,/普通钱包 · 排除已识别特殊地址/);

  const overridePrefix=change=>({...proof,prefix:{[key]:{...proof.prefix[key],...change}}});
  const staleMayhem=overridePrefix({owners_scanned:12,excluded_owners:[pool,cex]});
  for (const change of [
    {role_sufficient_top10:staleMayhem},
    {role_sufficient_top10:overridePrefix({owners_scanned:14})},
    {role_sufficient_top10:overridePrefix({excluded_owners:[pool,vault,cex]})},
    {role_sufficient_top10:{...proof,metrics:{[key]:'26.9900'}}},
    {role_sufficient_top10:{...proof,metrics:{[key]:27.0001}}},
    {role_sufficient_top10:undefined},
    {mint:'7'.repeat(32)},
    {supply_raw:'999',total_raw:'999'},
    {owners:[...owners.slice(0,4),{...owners[4],role:'UNKNOWN'},...owners.slice(5)]},
    {owners:[...owners.slice(0,-2),owners.at(-1),owners.at(-2)]},
  ]) {
    render({...ranks,...change});
    assert.doesNotMatch(panel.innerHTML,/普通钱包 · 排除已识别特殊地址/);
  }
  render({...ranks,role_sufficient_top10:staleMayhem});
  assert.match(panel.innerHTML,/<small>排除已核实池 · 排除 Mayhem 金库<\/small>/);
});

test('an unresolved identity never puts an already identified protocol vault back into the top ten',()=>{
  const h=harness();
  const owners=['2','3','4'].map((digit,i)=>({
    owner:digit.repeat(32),raw:['600','300','100'][i],role:['UNKNOWN','PROTOCOL_VAULT','EOA'][i],
  }));
  const ranks={status:'COMPLETE_SNAPSHOT',snapshot_slot:100,supply_slot:100,supply_raw:'1000',owners};
  const top=h.context.clusterVisibleTopHolders({...fixture,decimals:0,supply_raw:'1000',holder_rankings:ranks});
  assert.deepEqual(Array.from(top.rows,row=>row.owner),[owners[0].owner,owners[2].owner]);
  assert.equal(top.basis,'排除已核实池');
});

test('verified ordinary holder projection includes all wallets when fewer than ten are present',()=>{
  const h=harness(), pool='3'.repeat(32), wallet='4'.repeat(32);
  const key='GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT';
  const source={
    status:'COMPLETE_SNAPSHOT',source:'SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS',mint,
    snapshot_slot:100,supply_slot:100,supply_raw:'1000',total_raw:'1000',nonzero_owner_count:2,
    response_sha256:'1'.repeat(64),decimals:0,
    owners:[{owner:pool,raw:'800',role:'PROTOCOL_VAULT'},{owner:wallet,raw:'200',role:'EOA'}],
    role_sufficient_top10:{
      method:'TOP10_PREFIX_ROLE_SUFFICIENT_SAME_ENUMERATION',metrics:{[key]:'20.0000'},
      prefix:{[key]:{owners_scanned:2,excluded_owners:[pool],blocker:null}},
    },
  };
  const result=h.context.clusterVisibleTopHolders({...fixture,decimals:0,supply_raw:'1000',holder_rankings:source});
  assert.equal(result.basis,'普通钱包 · 排除已识别特殊地址');
  assert.equal(result.share,'20.0000');
  assert.deepEqual(Array.from(result.rows,({owner,raw})=>[owner,raw]),[[wallet,'200']]);
});

test('vault-only historical and rate-limited samples expose positive rows separately from ordinary Top10',async()=>{
  const h=harness(),panel=h.element('cluster-quick-check'),body=h.element('cluster-holders');
  const vault={owner:'BwWK17cbHxwWBKZkUYvzxLcNQ1YVyaFezduWbtm2de6s',role:'ORDINARY',
    role_source:'RPC_SYSTEM_OWNED',raw:'1057043876361215',supply_pct:'52.8522'};
  const curve={owner:'3'.repeat(32),role:'PROTOCOL_VAULT',role_source:'PUMP_BONDING_CURVE_PDA_VERIFIED',
    raw:'942956123638785',supply_pct:'47.1478'};
  const base={...holderMarketReport('0.000001348'),supply_raw:'2000000000000000',decimals:6,
    holders:[vault,curve,{owner:'4'.repeat(32),role:'ORDINARY',raw:'0'}]};
  const render=report=>{
    h.context.renderClusterReport(report);
    return panel.innerHTML.split('<dt>开盘买家</dt>',1)[0];
  };
  assert.match(render(base),/<dt>前十持仓（含金库）<\/dt>.*data-cluster-pool-holding>Mayhem 金库 \$1\.42K · 52\.85%.*Pump 曲线金库 \$1\.27K · 47\.15%.*<small>已读样本<\/small>/);
  const current={...base,query_scope:'full',holders:[
    {...vault,role:'PUMP_MAYHEM_VAULT',role_source:'PUMP_MAYHEM_SOL_VAULT_PDA'},curve,
  ],holder_rankings:{status:'UNAVAILABLE',source_error:'RATE_LIMITED'}};
  assert.match(render(current),/<dt>前十持仓（含金库）<\/dt>.*Mayhem 金库 \$1\.42K · 52\.85%.*Pump 曲线金库 \$1\.27K · 47\.15%.*<small>已读样本 · 全量限流<\/small>.*data-cluster-top-holders/);
  assert.doesNotMatch(panel.innerHTML,/<dt>前十持仓<\/dt>|100%/);
  render(base);
  await h.element('cluster-result').listeners.get('click')({
    target:{closest:selector=>selector==='[data-cluster-top-holders]' ? {} : null},
  });
  assert.equal(h.element('cluster-holder-panel').open,true);
  assert.equal(h.element('cluster-holder-title').textContent,'前十持仓（含金库）');
  assert.equal((body.innerHTML.match(/<tr>/g)||[]).length,2);
  assert.match(body.innerHTML,/\$1\.42K.*52\.85%.*Mayhem 金库/);
  assert.match(body.innerHTML,/\$1\.27K.*47\.15%.*Pump 曲线金库/);
  h.element('cluster-holder-all').listeners.get('click')();
  assert.equal((body.innerHTML.match(/<tr>/g)||[]).length,3);
  const amounts=render({...current,supply_raw:'0',coverage:{gaps:['SUPPLY_UNAVAILABLE']}});
  assert.match(amounts,/<dt>前十持仓（含金库）<\/dt>.*Mayhem 金库 \$1\.42K.*Pump 曲线金库 \$1\.27K.*供应量未核实/);
  assert.doesNotMatch(amounts,/%/);
  assert.match(render({...current,coverage:{gaps:['TOP_ACCOUNT_CONTEXT_CONFLICT']}}),/<dd>无数据<\/dd><small>持仓数据冲突<\/small>/);
  for (const holders of [[],[{...vault,raw:'0'}],[vault,{...curve,raw:null}],[vault,{...curve,owner:'unknown'}],
    [vault,{...curve,role_source:'LOCAL_REGISTRY'}]]) {
    const missing=render({...base,holders});
    assert.match(missing,/<dd>无数据<\/dd>/);
    assert.doesNotMatch(missing,/含金库|持仓数据冲突/);
  }
});

test('verified wallets remain ranked by quantity without showing stale supply shares',async()=>{
  const h=harness(),panel=h.element('cluster-quick-check'),body=h.element('cluster-holders');
  const wallets='123456789ABC'.split('').map((key,index)=>({
    owner:'7'.repeat(31)+key,raw:String((index+1)*1000000),role:'ORDINARY',supply_pct:'52.71',
  }));
  wallets[11].raw='1000002333';
  const vault={owner:'BwWK17cbHxwWBKZkUYvzxLcNQ1YVyaFezduWbtm2de6s',raw:'9000000000',role:'ORDINARY'};
  const pool={owner:'3'.repeat(32),raw:'9000000001',role:'PROTOCOL_VAULT'};
  const base={...holderMarketReport('2.25'),supply_raw:'0',decimals:6,
    coverage:{gaps:['SUPPLY_UNAVAILABLE']},holders:[vault,pool,...wallets]};
  const render=report=>{
    h.context.renderClusterReport(report);
    return panel.innerHTML.split('<dt>开盘买家</dt>',1)[0];
  };
  const clickTop=()=>h.element('cluster-result').listeners.get('click')({
    target:{closest:selector=>selector==='[data-cluster-top-holders]' ? {} : null},
  });
  const card=render(base);
  assert.match(card,/<dt>前十持仓（钱包样本）<\/dt>.*data-cluster-wallet-holding>77777…777C \$2\.25K.*77777…777B \$24\.75.*供应量未核实/);
  assert.doesNotMatch(card,/%|data-cluster-account-holding/);
  await clickTop();
  assert.equal(h.element('cluster-holder-title').textContent,'前十持仓（钱包样本）');
  assert.equal((body.innerHTML.match(/<tr>/g)||[]).length,10);
  assert.match(body.innerHTML,new RegExp('data-cluster-owner="'+wallets[11].owner+'"'));
  assert.match(body.innerHTML,/<td>\$2\.25K<\/td><td>—<\/td>/);
  assert.doesNotMatch(body.innerHTML,/%|Mayhem 金库/);
  h.element('cluster-holder-all').listeners.get('click')();
  assert.equal((body.innerHTML.match(/<tr>/g)||[]).length,14);
  assert.match(body.innerHTML,/Mayhem 金库/);
  assert.doesNotMatch(body.innerHTML,/%/);

  const ranks={
    status:'INCOMPLETE_EVIDENCE',reason:'SUPPLY_UNAVAILABLE',source:'SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS',
    mint,snapshot_slot:101,response_sha256:'f'.repeat(64),nonzero_owner_count:wallets.length,
    total_raw:String(wallets.reduce((sum,row)=>sum+BigInt(row.raw),0n)),owners:wallets,
  };
  const onlySample={owner:'4'.repeat(32),raw:'2000000',role:'ORDINARY'};
  const full={...base,query_scope:'full',holders:[onlySample],holder_rankings:ranks};
  assert.match(render(full),/77777…777C \$2\.25K/);
  await clickTop();
  assert.equal((body.innerHTML.match(/<tr>/g)||[]).length,10);
  h.element('cluster-holder-all').listeners.get('click')();
  assert.equal((body.innerHTML.match(/<tr>/g)||[]).length,12);
  assert.ok(body.innerHTML.includes(wallets[0].owner));
  assert.ok(!body.innerHTML.includes(onlySample.owner));
  assert.doesNotMatch(body.innerHTML,/%/);
  assert.match(render({...full,holder_rankings:{...ranks,total_raw:'1'}}),/44444…4444 \$4\.5/);
  assert.match(render({...base,coverage:{gaps:['SUPPLY_UNAVAILABLE','TOP_ACCOUNT_CONTEXT_CONFLICT']}}),
    /<dd>无数据<\/dd><small>持仓数据冲突<\/small>/);
  assert.match(render({...base,holders:[]}),/<dd>无数据<\/dd>/);
});

test('missing owner data still exposes the saved largest token accounts and estimated USD amounts',async()=>{
  const h=harness(),panel=h.element('cluster-quick-check'),body=h.element('cluster-holders');
  const accounts=Array.from({length:22},(_,i)=>({token_account:'7'.repeat(31)+'123456789ABCDEFGHJKLMNPQRST'[i],raw:String(1234567-i*100)}));
  const sample={source:'SOLANA_FINALIZED_GET_TOKEN_LARGEST_ACCOUNTS',mint,slot:101,decimals:4,
    accounts:[...accounts,{token_account:'8'.repeat(32),raw:'0'}]};
  const base={...holderMarketReport('10'),holders:[],decimals:4,
    coverage:{gaps:['SUPPLY_UNAVAILABLE']},largest_account_sample:sample};
  h.context.renderClusterReport(base);
  let card=panel.innerHTML.split('<dt>开盘买家</dt>',1)[0];
  assert.match(card,/<dt>前十持仓（代币账户）<\/dt>.*data-cluster-account-holding>77777…7771 \$1\.23K.*查看持仓明细/);
  assert.doesNotMatch(card,/%|100%/);
  await h.element('cluster-result').listeners.get('click')({
    target:{closest:selector=>selector==='[data-cluster-top-holders]' ? {} : null},
  });
  assert.equal(h.element('cluster-holder-title').textContent,'前十持仓（代币账户）');
  assert.equal((body.innerHTML.match(/<tr>/g)||[]).length,10);
  assert.match(body.innerHTML,/\$1\.23K/);
  assert.doesNotMatch(body.innerHTML,/data-cluster-owner|%/);
  h.element('cluster-holder-all').listeners.get('click')();
  assert.equal((body.innerHTML.match(/<tr>/g)||[]).length,22);
  assert.match(body.innerHTML,new RegExp(accounts.at(-1).token_account));

  for (const bad of [
    {...base,largest_account_sample:{...sample,mint:'6'.repeat(32)}},
    {...base,coverage:{gaps:['TOP_ACCOUNT_CONTEXT_CONFLICT']}},
  ]) {
    h.context.renderClusterReport(bad);
    card=panel.innerHTML.split('<dt>开盘买家</dt>',1)[0];
    assert.match(card,/<dt>前十持仓<\/dt><dd>无数据<\/dd>/);
    assert.doesNotMatch(card,/data-cluster-account-holding/);
  }
});

test('wallet and raw token-account samples stay accessible independently when their coverage differs',async()=>{
  const h=harness(), body=h.element('cluster-holders'), button=h.element('cluster-holder-accounts');
  const heading={textContent:''};
  h.element('cluster-holder-panel').querySelector=()=>heading;
  const addresses='123456789ABCDEFGHJKLMNPQRSTUVW';
  const accounts=addresses.split('').map((key,i)=>({token_account:'7'.repeat(31)+key,raw:String(200000-i*1000)}));
  const rows=accounts.map((account,i)=>({...account,owner:'5'.repeat(31)+addresses[i],role:'ORDINARY'}));
  const largest={source:'SOLANA_FINALIZED_GET_TOKEN_LARGEST_ACCOUNTS',mint,slot:101,decimals:2,accounts};
  const base={...holderMarketReport('2'),supply_raw:'100000000',decimals:2,largest_account_sample:largest};
  const fallbackAccounts=()=>h.element('cluster-holder-accounts').listeners.get('click')();
  const clickTop=()=>h.element('cluster-result').listeners.get('click')({
    target:{closest:selector=>selector==='[data-cluster-top-holders]' ? {} : null},
  });
  h.context.renderClusterReport({...base,holders:rows.slice(0,2)});
  assert.equal(button.hidden,false);
  await clickTop();
  assert.equal(heading.textContent,'钱包');
  assert.equal(h.element('cluster-holder-title').textContent,'前十持仓');
  assert.equal((body.innerHTML.match(/data-cluster-owner/g)||[]).length,2);
  assert.ok(!body.innerHTML.includes(accounts[2].token_account));
  const requests=h.requests.length;
  fallbackAccounts();
  assert.equal(button.textContent,'返回持有人');
  assert.equal(heading.textContent,'代币账户');
  assert.equal(h.element('cluster-holder-title').textContent,'代币账户样本');
  assert.equal(h.element('cluster-holder-basis').textContent,'已读样本');
  assert.equal((body.innerHTML.match(/<tr>/g)||[]).length,25);
  assert.match(body.innerHTML,/<td>\$4K<\/td><td>—<\/td>/);
  assert.doesNotMatch(body.innerHTML,/data-cluster-owner/);
  h.element('cluster-holder-next').listeners.get('click')();
  assert.ok(body.innerHTML.includes(accounts.at(-1).token_account));
  fallbackAccounts();
  assert.equal(heading.textContent,'钱包');
  assert.equal((body.innerHTML.match(/data-cluster-owner/g)||[]).length,2);
  assert.equal(h.requests.length,requests);

  h.context.renderClusterReport({...base,holders:rows});
  assert.equal(button.hidden,true);
  const grouped=rows.map(row=>({...row,owner:rows[0].owner}));
  h.context.renderClusterReport({...base,holders:grouped});
  assert.equal(button.hidden,false);
  await clickTop();
  assert.equal((body.innerHTML.match(/data-cluster-owner/g)||[]).length,1);
  fallbackAccounts();
  assert.equal((body.innerHTML.match(/<tr>/g)||[]).length,25);
  assert.doesNotMatch(body.innerHTML,/data-cluster-owner/);

  const small={...base,largest_account_sample:{...largest,accounts:accounts.slice(0,3)}};
  h.context.renderClusterReport({...small,holders:rows.slice(0,2)});
  assert.equal(button.hidden,false);
  h.context.renderClusterReport({...small,holders:rows.slice(0,3)});
  assert.equal(button.hidden,true);
  h.context.renderClusterReport({...base,holders:rows.slice(0,2),coverage:{gaps:['TOP_ACCOUNT_CONTEXT_CONFLICT']}});
  assert.equal(button.hidden,true);
});

test('holder valuation multiplies exact raw units before formatting, and requires a usable report price',()=>{
  const h=harness(),body=h.element('cluster-holders');
  const base={...holderMarketReport('1.1157741397482822611878e-13'),decimals:0,supply_raw:'18446744073709551615',
    holders:[{owner:'3'.repeat(32),raw:'9007199254740992',role:'ORDINARY',supply_pct:'1'},
      {owner:'4'.repeat(32),raw:'9007199254740993',role:'ORDINARY',supply_pct:'1'}]};
  const render=report=>{
    h.context.renderClusterReport(report);
    return body.innerHTML;
  };
  const exact=render(base);
  assert.match(exact,/<td>\$1K<\/td><td>0\.049%<\/td>/);
  assert.match(exact,/<td>\$1\.01K<\/td><td>0\.049%<\/td>/);
  assert.match(render({...base,market:{...base.market,price_usd:'0.001'},decimals:9,holders:[
    {...base.holders[0],raw:'18446744073709551615'},
  ]}),/<td>\$18\.45M<\/td>/);
  for (const patch of [
    {price_usd:'0'},{price_usd:'-1'},{price_usd:'Infinity'},{price_usd:true},
    {observed_at:0},{observed_at:null},{observed_at:fixture.observed_at+1},
    {source:'OTHER'},{mint:tradePeer},{chain:'ethereum'},
    {main_pair:{...base.market.main_pair,base_address:tradePeer}},
  ]) {
    const missing=render({...base,market:{...base.market,...patch}});
    assert.match(missing,/<td>—<\/td><td>0\.049%<\/td>/);
    assert.match(missing,/<td>9,007,199,254,740,992 枚<\/td><\/tr>/);
    assert.doesNotMatch(missing,/\$\d|≈/);
  }
  for (const decimals of [undefined,-1,256,'0']) {
    assert.match(render({...base,decimals}),/<td>—<\/td><td>0\.049%<\/td>/);
  }
  const template=readFileSync(new URL('../mission_agent/mission_control/static/index.html',import.meta.url),'utf8');
  assert.match(template,/<th>持币金额<\/th><th>占比<\/th>/);
  assert.match(template,/<th>持币数量<\/th>/);
});

test('saved positive holder balances whose stored share is zero retain small percentages',()=>{
  const h=harness();
  const sample={...fixture,supply_raw:'928017949912159',holders:[
    {owner:'3'.repeat(32),raw:'423801663',supply_pct:'0.0000'},
    {owner:'4'.repeat(32),raw:'0',supply_pct:'0.0000'}]};
  h.context.renderClusterReport(sample);
  assert.match(h.element('cluster-holders').innerHTML,/0\.000046%/);
  assert.match(h.element('cluster-holders').innerHTML,/>0%<\/td>/);
  h.context.renderClusterReport({...sample,supply_raw:null});
  assert.doesNotMatch(h.element('cluster-holders').innerHTML,/%/);
});

// Only synthetic profiles are used here. Each of the three render paths must
// surface the same findings, even when unrelated launch counts are absent.
const checkMint='DsKfuRzP41e8WUt6eQpfGX3MqRXmH2h9FqSnujaWzGtQ';
const checkJob='c0430a6792e34c46b31b11911023a860';
const row=(name,reason)=>({name,reason});
const closeRisk=row('mintCloseAuthority','MINT_CLOSE_AUTHORITY_ACTIVE');
const cannotTransfer=row('nonTransferable','NON_TRANSFERABLE');
const unreadable=row('unparseableExtension','EXTENSION_UNPARSEABLE');
for (const [title, fields, required, excluded] of [
  ['retained close authority',{chain_permission_status:'RISK',active_extension_risks:[closeRisk]},
    ['供给为零时可关闭铸币账户'],['未见活动权限']],
  ['nontransferable with unreadable second extension',{chain_permission_status:'RISK',
    active_extension_risks:[cannotTransfer],unresolved_sensitive_extensions:[unreadable]},
    ['禁止转让','扩展无法解析'],['未见活动权限']],
  ['two independent restrictions',{chain_permission_status:'RISK',active_extension_risks:[closeRisk,cannotTransfer]},
    ['供给为零时可关闭铸币账户','禁止转让'],['未见活动权限']],
  ['future extension with untrusted label',{chain_permission_status:'UNRESOLVED',
    unresolved_sensitive_extensions:[row('Future<EXT>','EXTENSION_NOT_ASSESSED')]},
    ['Future&lt;EXT&gt; 待核实'],['未见活动权限','Future<EXT>']],
  ['no decoded list',{chain_permission_status:'UNRESOLVED',
    unresolved_sensitive_extensions:[row('extensions','EXTENSION_LIST_UNVERIFIED')]},
    ['扩展列表不完整'],['未见活动权限']],
  ['revoked close authority',{chain_permission_status:'PASS',
    inactive_sensitive_extensions:[row('mintCloseAuthority','MINT_CLOSE_AUTHORITY_REVOKED')]},
    ['未见活动权限'],['供给为零时可关闭铸币账户']],
  ['token mint and freeze active together',{chain_permission_status:'RISK',mint_authority:checkMint,freeze_authority:checkMint},
    ['可增发','可冻结账户'],['未见活动权限']],
  ['archive status unavailable',{},['待核实'],['未见活动权限']],
]) {
  test('contract evidence UI: '+title,async()=>{
    const profile={status:'OK',mint_authority:null,freeze_authority:null,...fields};
    const report={mint:checkMint,ca_job_id:checkJob,observed_at:1778765432,query_scope:'full',
      token_profile:profile,assessment:{chain_permission_status:'PASS'},coverage:{},market:{},metrics:{},holders:[]};
    const savedKey='local:mission-meme-cluster-reports-v1';
    const saved=[{id:checkJob,mint:checkMint,name:'Synthetic permissions',observed_at:report.observed_at,scope:'full'}];
    const h=harness({store:new Map([[savedKey,JSON.stringify(saved)]]),responseFor:async url=>
      url==='/api/cluster-latest?mint='+checkMint+'&job_id='+checkJob
        ? {ok:true,json:async()=>report} : {ok:true,json:async()=>({})}
    });
    const assertText=html=>{
      for (const text of required) assert.ok(html.includes(text),text);
      for (const text of excluded) assert.ok(!html.includes(text),text);
    };
    const preview={...profile,token_status:'OK',unresolved_extension_risks:profile.unresolved_sensitive_extensions};
    for (const quick_check of [undefined,{first_buyers:{count:0}}]) {
      h.context.renderClusterPreview({mint:checkMint,preview:{...preview,quick_check}});
      const html=h.element('cluster-preview').innerHTML;
      assertText(html);
      assert.equal((html.match(/合约检查/g)||[]).length,1);
    }
    h.context.renderClusterReport(report);
    assertText(h.element('cluster-quick-check').innerHTML);
    await h.context.clusterReadSavedReport(checkJob);
    assertText(h.element('cluster-quick-check').innerHTML);
    assert.ok(h.requests.some(request=>request.url.includes('/api/cluster-latest?') && request.method==='GET'));
    assert.equal(h.requests.filter(request=>request.method==='POST').length,0);
    const detail=h.element('cluster-token-profile').innerHTML;
    if (fields.inactive_sensitive_extensions) assert.match(detail,/铸币账户关闭权限<\/span><strong>已撤销/);
    if (fields.unresolved_sensitive_extensions || fields.active_extension_risks) assertText(detail);
  });
}

test('contract evidence UI: missing Mint is visible in first preview even with stale PASS',()=>{
  const h=harness();
  h.context.renderClusterPreview({mint:checkMint,query_scope:'overview',preview:{
    token_status:'UNAVAILABLE',chain_permission_status:'PASS',
  }});
  const html=h.element('cluster-preview').innerHTML;
  assert.match(html,/合约检查<\/span><strong>待核实/);
  assert.doesNotMatch(html,/未见活动权限/);
});

test('contract evidence UI: active finding and both saved uncertainty fields remain visible',()=>{
  const h=harness();
  const result=h.context.clusterContractCheck({status:'OK',chain_permission_status:'RISK',
    active_extension_risks:[cannotTransfer],
    unresolved_extension_risks:[],unresolved_sensitive_extensions:[unreadable],
  });
  assert.equal(result.headline,'禁止转让');
  assert.equal(result.note,'扩展无法解析');
});

test('a partial follow-up keeps the verified opening table and its observation time across history reads',()=>{
  const h=harness(), el=h.element('cluster-quick-check');
  const parent='cc097dc47f56af33a4e7b5f42036f7c8';
  const wallet='4'.repeat(32);
  const saved={mint,ca_job_id:parent,observed_at:1784110325,launch_flow:{
    status:'OK',summary:{first_buyers:{count:27},snipers:{count:8}},
    buyers:[{owner:wallet,rank:1,bought_raw:'12845'}]}};
  const report={...fixture,ca_job_id:jobId,query_scope:'full',base_job_id:parent,
    overview_opening:saved,launch_flow:{status:'PARTIAL',buyers:[]},decimals:0};
  h.context.renderClusterOpening(report);
  assert.match(el.innerHTML,/开盘买家<\/dt><dd>27 个地址/);
  assert.match(el.innerHTML,/狙击<\/dt><dd>8 个地址/);
  assert.equal((el.innerHTML.match(/开盘快照/g)||[]).length,2);
  assert.match(h.element('cluster-launch-buyers').innerHTML,/12,845/);
  const fresh={status:'PARTIAL',sniper_window:{status:'OK',verified_count:0},summary:{snipers:{count:0}}};
  h.context.renderClusterOpening({...report,launch_flow:fresh});
  assert.match(el.innerHTML,/开盘买家<\/dt><dd>27 个地址/);
  assert.match(el.innerHTML,/狙击<\/dt><dd>0 个地址/);
  assert.equal((el.innerHTML.match(/开盘快照/g)||[]).length,1);
  for (const different of [{mint:'9'.repeat(32)},{ca_job_id:jobId}]) {
    h.context.renderClusterOpening({...report,overview_opening:{...saved,...different}});
    assert.match(el.innerHTML,/开盘买家<\/dt><dd>无数据/);
    assert.doesNotMatch(h.element('cluster-launch-buyers').innerHTML,/12,845/);
  }
  const old={...saved};
  delete old.mint;
  h.context.renderClusterOpening({...report,overview_opening:old});
  assert.match(el.innerHTML,/开盘买家<\/dt><dd>27 个地址/);
});

test('independent sniper evidence can exceed a legacy capped cohort, with a partial count labelled as a sample',()=>{
  const h=harness(), el=h.element('cluster-quick-check');
  const parent='19caf76e4bf249dc992b2159a552dda1';
  const legacy={status:'OK',create:{slot:192},summary:{first_buyers:{count:70},snipers:{count:69}},
    buyers:[{owner:'6'.repeat(32),rank:70,first_slot:193}]};
  const report={...fixture,query_scope:'full',base_job_id:parent,
    overview_opening:{ca_job_id:parent,mint,observed_at:1784110325,launch_flow:legacy},
    launch_flow:{status:'PARTIAL',sniper_window:{status:'PARTIAL',verified_count:82}}};
  h.context.renderClusterOpening(report);
  assert.match(el.innerHTML,/开盘买家<\/dt><dd>70 个地址/);
  assert.match(el.innerHTML,/狙击<\/dt><dd>82 个地址<\/dd><small>已核实样本/);
  h.context.renderClusterOpening({...report,launch_flow:legacy,query_scope:'opening'});
  assert.match(el.innerHTML,/狙击<\/dt><dd>69 个地址<\/dd><small>已核实样本/);
});

test('full report from an overview admits its separately saved opening only with the verified parent digest',()=>{
  const h=harness(), el=h.element('cluster-quick-check');
  const base='a0'.repeat(16), child='3b'.repeat(16), digest='4e'.repeat(32);
  const saved={mint,ca_job_id:child,base_job_id:base,base_report_sha256:digest,
    launch_flow:{version:2,status:'OK',summary:{first_buyers:{count:22},snipers:{count:11}},
      sniper_window:{status:'OK',verified_count:11}}};
  const full={...fixture,query_scope:'full',base_job_id:base,base_report_sha256:digest,overview_opening:saved,
    launch_flow:{version:2,status:'PARTIAL',summary:{first_buyers:{count:33}},sniper_window:{status:'PARTIAL',verified_count:4}}};
  h.context.renderClusterOpening(full);
  assert.match(el.innerHTML,/开盘买家<\/dt><dd>33 个地址/);
  assert.match(el.innerHTML,/狙击<\/dt><dd>11 个地址/);
  h.context.renderClusterOpening({...full,base_report_sha256:'9d'.repeat(32)});
  assert.match(el.innerHTML,/狙击<\/dt><dd>4 个地址<\/dd><small>已核实样本/);
});

test('new and historical full reports distinguish partial evidence from an unassessed old report',()=>{
  const {context}=harness();
  const old={query_scope:'full'}, partial={...old,analysis_completeness:{status:'INCOMPLETE_EVIDENCE'}};
  assert.equal(context.clusterReportTitle(old),'完整尽调报告已生成');
  assert.equal(context.clusterReportTitle(partial),'完整尽调报告已生成 · 数据有缺项');
  assert.equal(context.clusterReportTitle(partial,true),'完整尽调历史报告 · 数据有缺项');
  assert.equal(context.clusterReportTitle(old,true),'完整尽调历史报告');
});

test('recent trades identify source-window and provider count even after local filtering',()=>{
  const h=harness();
  h.element('cluster-series-side').value='SELL';
  vm.runInContext("clusterTrades={trades:{status:'OK',rows:[],coverage:{scope:'FIRST_PAGE_LAST_24H_ONLY',provider_rows:300,has_more:true}}};renderClusterTrades()",h.context);
  assert.match(h.element('cluster-series-trades').innerHTML,/本池近 24 小时 · 来源返回 300 笔 · 仅显示来源首批/);
  vm.runInContext("clusterTrades.trades.coverage={scope:'FIRST_PAGE_LAST_24H_ONLY',provider_rows:8,has_more:false,expired_rows:2,future_rows:1,unusable_rows:3,duplicate_rows:1};renderClusterTrades()",h.context);
  assert.doesNotMatch(h.element('cluster-series-trades').innerHTML,/首批/);
  assert.match(h.element('cluster-series-trades').innerHTML,/不代表全量/);
  assert.match(h.element('cluster-series-trades').innerHTML,/超出时间窗 2 笔 · 晚于观测时间 1 笔 · 无效或冲突 3 笔 · 重复 1 笔/);
  assert.match(h.element('cluster-series-trades').innerHTML,/不代表该时段没有成交/);
});

test('wallet shows native FIFO figures side by side and keeps saved single-quote details readable',()=>{
  const {context}=harness();
  const sol='So11111111111111111111111111111111111111112';
  const usdc='EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v';
  const money=(mint,denomination,value)=>({mint,denomination,value});
  const old={transactions:[],realized:money(sol,'SOL','1.002333')};
  const legacy=context.renderClusterWalletPnl(old,2);
  assert.match(legacy,/1\.0023 SOL/);
  assert.doesNotMatch(legacy,/分币种盈亏/);
  const pnl={transactions:[],by_quote:[
    {mint:sol,denomination:'SOL',remaining_token_raw:'100',avg_cost:money(sol,'SOL','0.2'),realized:money(sol,'SOL','1.002333')},
    {mint:usdc,denomination:'USDC',remaining_token_raw:'0',realized:money(usdc,'USDC','-2')},
  ]};
  const mixed=context.renderClusterWalletPnl(pnl,2);
  assert.match(mixed,/分币种盈亏/);
  assert.match(mixed,/1\.0023 SOL/);
  assert.match(mixed,/-2 USDC/);
  assert.match(mixed,/—/);
  assert.doesNotMatch(mixed,/\$|合计/);
});

test('partial wallet balance survives missing supply and is separate from the independent balance',()=>{
  const h=harness(), owner='4'.repeat(32), first='5'.repeat(32), second='6'.repeat(32);
  const report={...fixture,focus_owner:owner,supply_raw:'50000',decimals:2,
    holders:[{owner,token_account:first,raw:'1200'},{owner,token_account:first,raw:'1200'},
      {owner,token_account:second,raw:'300'}],wallet_detail:{owner,raw:null},
    coverage:{snapshot_slots:{account_batches:[63],supply:62}}};
  h.context.renderClusterWalletReport(report);
  const detail=()=>h.element('cluster-wallet-detail').innerHTML;
  assert.match(detail(),/已读账户余额（样本）<\/span><strong>15<\/strong>/);
  assert.doesNotMatch(detail(),/3%/);
  h.context.renderClusterWalletReport({...report,coverage:{snapshot_slots:{account_batches:[62],supply:62}}});
  assert.match(detail(),/样本占比<\/span><strong>3%<\/strong>/);
  h.context.renderClusterWalletReport({...report,holders:[]});
  assert.doesNotMatch(detail(),/已读账户余额（样本）|3%/);
  h.context.renderClusterOpening({...report,launch_flow:{status:'PARTIAL',buyers:[{rank:1,owner,bought_raw:'5000'}]}});
  assert.match(h.element('cluster-launch-buyers').innerHTML,/15（样本）/);
  assert.doesNotMatch(h.element('cluster-launch-buyers').innerHTML,/当前余额减少|当前余额为 0/);
  const top=h.context.clusterTopHolders(report);
  assert.equal(top.rows[0].raw,'1500');
  for (const supply_raw of [null, '50000']) {
    const sample=h.context.clusterTopHolders({...report,supply_raw});
    const card=h.context.renderClusterOpeningSummary({},null,null,{},sample,'','','');
    assert.match(card,/data-cluster-wallet-holding>44444…4444 金额 — · 数量 15 枚/);
    assert.doesNotMatch(card,/55555…5555|66666…6666|3%/);
  }
  const conflict={...report,holders:[...report.holders,{owner,token_account:first,raw:'1301'}]};
  assert.equal(h.context.clusterTopHolders(conflict).rows[0].raw,'300');
  h.context.renderClusterWalletReport(conflict);
  assert.match(detail(),/已读账户余额（样本）<\/span><strong>3<\/strong>/);
});

test('group shares are re-derived from the same sample without exposing atomic units',()=>{
  const h=harness(), a='4'.repeat(32), b='7'.repeat(32);
  const group={wallets:[a,b],wallet_balances_raw:{[a]:'200',[b]:'150'},combined_raw:'350',supply_pct:'99'};
  const report={...holderMarketReport('2'),decimals:2,supply_raw:'1000',
    holders:[{owner:a,token_account:'5'.repeat(32),raw:'120'},
      {owner:a,token_account:'6'.repeat(32),raw:'80'},{owner:b,token_account:'8'.repeat(32),raw:'150'}],
    confirmed_relation_groups:[group],probable_execution_clusters:[group],probable_control_clusters:[group]};
  const render=(slot,extra={})=>{
    h.context.renderClusterReport({...report,coverage:{snapshot_slots:{supply:101,account_batches:[slot,102]}},...extra});
    return h.element('cluster-control').innerHTML+h.element('cluster-execution').innerHTML;
  };
  const valid=render(101);
  assert.equal(valid.match(/<b>35%<\/b>/g)?.length,3);
  assert.match(valid,/\$4.*\$3/);
  assert.doesNotMatch(valid,/ raw|99%/);
  for (const html of [render(102),render(null),render(101,{supply_raw:null}),
    render(101,{holders:[...report.holders,{owner:'9'.repeat(32),token_account:'A'.repeat(32),raw:'651'}]}),
    render(101,{holders:report.holders.slice(1)}),render(101,{coverage:{gaps:['SUPPLY_UNAVAILABLE'],
      snapshot_slots:{supply:101,account_batches:[101]}}})]) {
    assert.equal(html.match(/<b>—<\/b>/g)?.length,3);
    assert.doesNotMatch(html,/%| raw/);
    assert.match(html,/\$4/);
  }
  assert.match(render(101,{market:null}),/2 枚.*1\.5 枚/);
  assert.match(render(101,{supply_raw:'760000000'}),/0\.000046%/);
});

test('an unaligned mint enumeration cannot borrow an aligned Top20 denominator',()=>{
  const h=harness(),owner='4'.repeat(32),r={...fixture,supply_raw:'100',decimals:0,focus_owner:owner,
    holders:[{owner,token_account:'5'.repeat(32),raw:'9',supply_pct:'9'}],
    wallet_detail:{owner,raw:null,supply_pct:'80'},
    launch_flow:{status:'PARTIAL',buyers:[{rank:1,owner,bought_raw:'51'}]},
    holder_rankings:{status:'INCOMPLETE_EVIDENCE',reason:'SNAPSHOT_SLOT_UNRECONCILED',mint,
      source:'SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS',snapshot_slot:500,nonzero_owner_count:1,
      total_raw:'21',response_sha256:'a'.repeat(64),owners:[{owner,raw:'21',supply_pct:'21'}]}};
  h.context.renderClusterHolders(r);
  h.context.renderClusterOpening(r);
  h.context.renderClusterWalletReport(r);
  for (const id of ['cluster-wallet-detail','cluster-holders','cluster-launch-buyers']) {
    const html=h.element(id).innerHTML;
    assert.match(html,/21/);
    assert.doesNotMatch(html,/%/);
  }
  const stale={...r,wallet_detail:{owner,raw:'21',supply_pct:'21'}};
  h.context.renderClusterWalletReport(stale);
  assert.doesNotMatch(h.element('cluster-wallet-detail').innerHTML,/21%/);
  const malformed={...r,holder_rankings:{...r.holder_rankings,reason:'MINT_MISMATCH'}};
  assert.equal(h.context.clusterQuantityRankedOwners(malformed),null);
});

test('launch links require the exact mint and DBC identity survives a linked partial report',()=>{
  const {context:c}=harness();
  const report={...fixture,launch_identity:{version:1,pump:{status:'NOT_PUMP_LAUNCH'}}};
  const origin=url=>c.renderNarrativeOrigin({...report,narrative:{origin:{version:1,
    creator_metadata:{links:{createdOn:url}}}}});
  assert.doesNotMatch(origin('https://pump.fun/coin/'+mint),/pump\.fun|发行页面/);
  assert.doesNotMatch(origin('https://studio.example/launch/'+mint+'9'),/发行页面/);
  assert.match(origin('https://studio.example/launch/'+mint),/studio\.example.*发行页面/);
  const oldPage={source_url:'https://pump.fun/coin/'+mint,classification:'THIRD_PARTY_CLAIM',
    excerpt:'旧版猜错了发射台',response_sha256:'a'.repeat(64)};
  const saved={...report,narrative:{evidence:[oldPage]}};
  assert.equal(c.clusterNarrativePages(saved).length,0);
  assert.doesNotMatch(c.renderNarrativeSources(saved,''),/pump\.fun|猜错/);
  const flow={address_kind:'METEORA_DBC_VIRTUAL_POOL',address:'3'.repeat(32),creator:'4'.repeat(32),
    create:{basis:'METEORA_DBC_POOL_INITIALIZE',create_instruction_observed:true,slot:101}};
  const full={...report,query_scope:'full',base_job_id:jobId,launch_flow:{status:'PARTIAL'},
    overview_opening:{mint,ca_job_id:jobId,launch_flow:flow}};
  assert.match(c.renderLaunchIdentity(full),/Meteora DBC.*开盘池地址.*创建者地址/);
  assert.doesNotMatch(c.renderLaunchIdentity({...full,base_job_id:'b'.repeat(32)}),/Meteora/);
  assert.doesNotMatch(c.renderLaunchIdentity({...full,mint:'3'.repeat(32)}),/Meteora/);
  report.launch_identity.pump.status='VERIFIED_CHAIN_STATE';
  assert.equal(c.clusterNarrativePages(saved).length,1);
  assert.match(origin('https://pump.fun/coin/'+mint),/pump\.fun.*发行页面/);
});

test('Frank cross conversion names the bridge and leaves unknown routes empty', () => {
  const {context} = harness({initialView:'#buys'});
  const item = {currency:'USDC', estimated_spent_usd:'1000.002333',
    estimated_entry_price_usd:'0.000042839', usd_estimate_bridge:'ETH',
    usd_estimate_basis:'PAYMENT_ASSET_CROSS_SAME_SECOND'};
  assert.match(context.buyUsdCell(item),/同秒.*ETH.*交叉估算.*\$1,000\.0023</);
  assert.match(context.buyUsdCell(item,true),/\$0\.000043</);
  assert.equal(context.buyUsdCell({...item,usd_estimate_bridge:'unknown'}),'—');
  assert.equal(context.buyUsdCell({...item,currency:'SOL'}),'—');
  assert.equal(context.buyUsdCell({...item,spent_usd:'99.52'}),'$99.52');
});

test('a legacy LP label cannot erase unrelated token accounts held by a mixed vault owner',()=>{
  const {context}=harness();
  const hash='a'.repeat(64), receipt='b'.repeat(64);
  const owners=['3','4','5'].map((c,i)=>({owner:c.repeat(32),role:i?'ORDINARY':'LP',raw:['600','300','100'][i]}));
  const binary={mint,status:'RECONCILED_NONZERO_BALANCE_MASS',snapshot_slot:101,mint_supply_raw:'1000',
    full_positive_mass_reconciled:true,response_sha256:receipt,enumeration_slot:100,enumeration_response_sha256:hash};
  const ranks={mint,owners,status:'COMPLETE_SNAPSHOT',snapshot_slot:100,supply_slot:100,supply_raw:'1000',
    response_sha256:hash,normalization_complete:false,metrics:{GLOBAL_EX_LP_OWNER_TOP10_PCT:'UNRESOLVED'},
    raw_balance_check:binary};
  const coverage={status:'EXACT_OBSERVED_ROLE_PARTITION',holder_snapshot_slot:101,holder_response_sha256:receipt,
    observed_raw:'1000',chain_role_raw:'500',attribution_claim_raw:'0',owners:owners.map(({owner,raw},i)=>({
      owner,raw,chain_role_raw:['400','0','100'][i],unknown_role_raw:['200','300','0'][i],
      mixed_evidence:i===0,chain_roles:i===1?[]:['PROTOCOL_VAULT']}))};
  const net={status:'EXACT_KNOWN_EXCLUSION_ARITHMETIC',deducted_raw:'500',remaining_raw:'500',top10_raw:'500',
    owners:[{owner:owners[1].owner,raw:'300'},{owner:owners[0].owner,raw:'200'}]};
  const rankings={mint,holder_mass_verified:true,conflicts:[],holder_snapshot_slot:101,
    holder_response_sha256:receipt,role_coverage:coverage,metrics:{known_ex_lp:net}};
  const project=(audit=rankings,input=ranks)=>context.clusterTopHolders({...fixture,supply_raw:'1000',decimals:0,
    holder_rankings:input,special_address_roles:{mint,rankings:audit}});
  const top=project();
  assert.equal(top.share,'50.0000');
  assert.deepEqual(Array.from(top.rows,r=>[r.owner,r.raw]),net.owners.map(r=>[r.owner,r.raw]));
  assert.equal(top.rows[1].role,'UNKNOWN');
  assert.equal(owners[0].raw,'600');
  assert.equal(owners[0].role,'LP');
  for(const changed of [
    {mint:'7'.repeat(32)}, {holder_snapshot_slot:100}, {holder_response_sha256:hash}, {holder_mass_verified:false},
    {conflicts:[{reason:'conflicting claim'}]}, {role_coverage:{...coverage,holder_response_sha256:hash}},
    {role_coverage:{...coverage,owners:coverage.owners.slice(1)}},
    {metrics:{known_ex_lp:{...net,owners:[net.owners[0],net.owners[0]]}}},
  ]) assert.doesNotMatch(project({...rankings,...changed}).basis,/排除已核实金库/);
  for (const change of [{response_sha256:receipt},{snapshot_slot:101,supply_slot:101},
                         {raw_balance_check:{...binary,full_positive_mass_reconciled:false}}])
    assert.doesNotMatch(project(rankings,{...ranks,...change}).basis,/排除已核实金库/);
});

test('Frank keeps a route-wide payment separate from the unpriced target',()=>{
  const {context}=harness();
  const row={mint,signature:mint,at:1792683606,paid:null,currency:null,
    spent_usd:null,entry_price_usd:null,direction:'BUY',
    route_payment:{currency:'USDC',instruction_index:0,route_amount:'1000.002333',
      other_outflow:'0.017667',wallet_amount:'1000.02',residuals:[{mint:tradePool,quantity:'0.007831'}]}};
  const list=context.frankBuyRow(row), detail=context.frankBuyDetailRow(row);
  assert.equal((list.match(/data-buy-usd>—</g)||[]).length,2);
  for (const html of [list,detail]) {
    assert.match(html,/整笔兑换 1,000\.0023 USDC/);
    assert.doesNotMatch(html,/手续费|≈\$/);
  }
  assert.match(detail,/另转出 0\.018 USDC/);
  assert.match(detail,/钱包净付 1,000\.02 USDC/);
  assert.match(detail,/中间币留存/);
  assert.match(detail,/0\.0078/);
  assert.match(detail,/单币成本/);
  assert.doesNotMatch(context.frankBuyDetailRow({...row,direction:'SELL'}),/整笔兑换/);
  assert.doesNotMatch(context.frankBuyRow({...row,route_payment:{...row.route_payment,residuals:[]}}),/整笔兑换/);
});

test('Frank shows a retained hop as traced flow and never as the cost of the target',()=>{
  const {context}=harness();
  const via='TTWofwHbpV5ZsjDVbSCEHn3ySPqNbAZAHcy5SJy5Zzz';
  const route={currency:'USDC',instruction_index:0,route_amount:'4979.75',other_outflow:'20.25',
    wallet_amount:'5000',residuals:[{mint:via,quantity:'0.174779'}],
    matched_legs:[{paid:'680.029832',quantity:'746449.507882',via_mint:tradePool,via_quantity:'3.1'}],
    residual_legs:[{input_amount:'4298.226243',via_mint:via,via_received:'18.627688',
      via_spent:'18.452909',via_retained:'0.174779',quantity:'4566055.36498'}],
    unassigned_route_outflow:'1.493925'};
  const row={mint,signature:mint,at:1792683606,paid:null,currency:null,
    spent_usd:null,entry_price_usd:null,direction:'BUY',route_payment:route};
  const list=context.frankBuyRow(row), detail=context.frankBuyDetailRow(row);
  assert.equal((list.match(/data-buy-usd>—</g)||[]).length,2);
  assert.doesNotMatch(list,/换入中间币|未分摊/);
  assert.match(detail,/其中 680\.03 USDC → 746,449\.51 枚.*另有 4,298\.23 USDC.*未分摊 1\.49 USDC/);
  assert.doesNotMatch(detail,/680\.029832|4298\.226243|1\.493925/);
  const raw=context.frankRoutePayment(row,true,x=>x);
  assert.match(raw,/其中 680\.029832 USDC → 746449\.507882 枚</);
  assert.doesNotMatch(detail,/中间币留存 0\.17 /);
  const usdc=[...raw.matchAll(/(?:其中|另有|未分摊) ([0-9.]+) USDC/g)].map(m=>Math.round(Number(m[1])*1e6));
  assert.equal(usdc.length,3);
  assert.equal(usdc.reduce((a,b)=>a+b,0),4979750000);
  assert.match(raw,/另有 4298\.226243 USDC 换入中间币/);
  assert.match(raw,/转入 18\.627688 · 转出 18\.452909 · 留存 0\.174779</);
  assert.match(raw,/这部分到账 4566055\.36498 枚（含留存，不能折成单币成本）/);
  assert.match(raw,/未分摊 1\.493925 USDC/);
  assert.match(raw,/单币成本 —/);
  assert.doesNotMatch(detail,/手续费|≈\$|\$\d/);
  const shown=change=>context.frankBuyDetailRow({...row,route_payment:{...route,...change}});
  const leg=route.residual_legs[0];
  for (const change of [
    {unassigned_route_outflow:'1.493926'}, {unassigned_route_outflow:undefined}, {unassigned_route_outflow:'-1'},
    {residual_legs:[]}, {residual_legs:[{...leg,via_spent:'18.4'}]}, {residual_legs:[{...leg,quantity:'0'}]},
    {residual_legs:[{...leg,via_mint:tradePool}]}, {residual_legs:[{...leg,via_retained:'0.2'}]},
    {residual_legs:[leg,leg]}, {residual_legs:[{...leg,input_amount:'<b>1</b>'}]},
    {matched_legs:[{paid:'680.029832',quantity:'x'}]}, {route_amount:'4979.7500001'},
  ]) {
    const html=shown(change);
    assert.doesNotMatch(html,/换入中间币|未分摊|<b>/,JSON.stringify(change));
    assert.match(html,/中间币留存 0\.17 /);
    assert.match(html,/整笔兑换[\s\S]*单币成本 —/);
  }
  assert.doesNotMatch(shown({unassigned_route_outflow:'0',route_amount:'4978.256075'}),/未分摊/);
  assert.match(shown({unassigned_route_outflow:'0',route_amount:'4978.256075'}),/换入中间币/);
});

test('Frank reports three separate same-second market pairs as a conversion, never a payment',()=>{
  const {context}=harness();
  const row={currency:'USDC',paid:'3',spent_usd:null,entry_price_usd:null,
    estimated_spent_usd:'3.000214',estimated_entry_price_usd:'0.000001156',
    usd_estimate_basis:'PAYMENT_ASSET_CROSS_SAME_SECOND',usd_estimate_bridge:'USDT → SOL',
    usd_estimate_venues:['Binance','Binance','Kraken']};
  const cell=context.buyUsdCell(row);
  assert.match(cell,/同秒.*三.*USDT → SOL/);
  assert.match(cell,/\$3\.00021/);
  assert.match(context.buyUsdCell(row,true),/\$0\.0000012/);
  assert.equal(context.buyUsdCell({...row,usd_estimate_bridge:'USDT → X'}),'—');
});

test('additional spot markets show the same-second estimate on amount and price',()=>{
  const {context}=harness();
  for (const asset of ['XRP','DOGE','ADA','LTC']) {
    const source=asset==='DOGE'?'Binance':'HitBTC';
    const row={currency:'USDC',paid:'1000',estimated_spent_usd:'1000.002333',
      estimated_entry_price_usd:'0.00004877',usd_estimate_basis:'PAYMENT_ASSET_CROSS_SAME_SECOND',
      usd_estimate_bridge:asset,usd_estimate_venues:[source,'Coinbase']};
    const cell=context.buyUsdCell(row);
    assert.match(cell,/\$1,000\.0023/);
    assert.ok(cell.includes(source+' × Coinbase') && cell.includes(asset+' 交叉估算'));
    assert.match(context.buyUsdCell(row,true),/\$0\.000049/);
    assert.equal(context.buyUsdCell({...row,usd_estimate_bridge:'USDT → '+asset}),'—');
  }
});

test('USDT can be the last independent leg without implying a direct USDC trade',()=>{
  const {context}=harness();
  const r={currency:'USDC',paid:'1',estimated_spent_usd:'1.001875',estimated_entry_price_usd:'0.001234',
    usd_estimate_basis:'PAYMENT_ASSET_CROSS_SAME_SECOND',usd_estimate_bridge:'DOGE → USDT',
    usd_estimate_venues:['Binance','Binance','Kraken']};
  assert.match(context.buyUsdCell(r),/同秒的三笔市场报价经 DOGE → USDT 交叉估算/);
  assert.match(context.buyUsdCell(r,true),/\$0\.0012/);
  assert.equal(context.buyUsdCell({...r,usd_estimate_bridge:'ETH → DOGE'}),'—');
});

test('independent spot conversions display in both USD fields only with the correct leg count',()=>{
  const {context}=harness();
  for (const asset of ['ZEC','SUI','NEAR','PEPE','LINK','BNB','HYPE','AVAX','WLD','ENA','STRK','AAVE','PUMP','UNI','TAO','XRP','LTC']) {
    const row={currency:'USDC',paid:'1',estimated_spent_usd:'1000.002333',estimated_entry_price_usd:'0.00004877',
      usd_estimate_basis:'PAYMENT_ASSET_CROSS_SAME_SECOND',usd_estimate_bridge:asset,usd_estimate_venues:['Binance','Coinbase']};
    assert.match(context.buyUsdCell(row),/\$1,000\.0023/);
    row.usd_estimate_bridge='USDT → '+asset;
    assert.equal(context.buyUsdCell(row),'—');
    row.usd_estimate_venues=['Binance','Binance','Kraken'];
    assert.match(context.buyUsdCell(row,true),/\$0\.000049/);
    assert.ok(context.buyUsdCell(row).includes('三笔市场报价经 USDT → '+asset));
  }
});

test('Frank identifies the direct USD spot venue without inventing a bridge or a fiat payment',()=>{
  const {context}=harness();
  const item={currency:'USDC',estimated_spent_usd:'1000.002333',estimated_entry_price_usd:'0.000046125',
    usd_estimate_basis:'PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND',usd_estimate_bridge:null,usd_estimate_venues:['Binance']};
  for (const unit of [false,true]) {
    const html=context.buyUsdCell(item,unit);
    assert.match(html,/Binance · 按成交同秒的支付币美元市价估算，并非美元实付/);
    assert.match(html,unit ? /\$0\.000046/ : /\$1,000\.0023/);
    assert.doesNotMatch(html,/交叉估算|null/);
  }
});

test('opening report with bound pool exposes on-demand trades just like full and overview',()=>{
  const h=harness();
  const report={...holderMarketReport('1'),query_scope:'opening',ca_job_id:jobId};
  h.context.renderClusterReport(report);
  assert.equal(h.element('cluster-series-panel').hidden,false);
  assert.equal(h.element('cluster-series-panel').open,true);
  assert.equal(h.requests.filter(x=>x.url.includes('/api/cluster-market-trades?')).length,0);
  h.context.renderClusterReport({...report,query_scope:'wallet'});
  assert.equal(h.element('cluster-series-panel').hidden,true);
});

test('resume receipt for A arriving after input switches to B is preserved without rendering A or polling in B',async()=>{
  const receipt=deferred();
  const h=harness({responseFor:async(url,options)=>{
    if(options.method==='POST') return receipt.promise;
    if(url.startsWith('/api/cluster-analysis?')) return {ok:true,json:async()=>({job_id:jobId,mint,status:'PAUSED',resume_available:true})};
    return new Promise(()=>{});
  }});
  h.element('cluster-mint').value=mint;h.context.clusterSetJob(jobId,mint);await h.context.pollClusterJob(jobId);
  const resume=h.element('cluster-resume-scan').listeners.get('click')();
  const other='3'.repeat(32);h.element('cluster-mint').value=other;h.element('cluster-mint').listeners.get('input')();
  receipt.resolve({ok:true,json:async()=>({job_id:jobId,mint,status:'QUEUED'})});
  await resume;
  assert.equal(h.element('cluster-mint').value,other);
  assert.equal(h.element('cluster-continuation').hidden,true);
  assert.equal(h.element('cluster-recovery').hidden,false);
  assert.equal(h.requests.filter(x=>x.url.startsWith('/api/cluster-analysis?')).length,1);
  assert.equal(JSON.parse(h.store.get('session:mission-meme-cluster-pending-v1')).id,jobId);
});

test('resumed report values only a hash-bound quote inside its checkpoint interval',()=>{
  const h=harness(), base=holderMarketReport('0.25'), start=base.observed_at,
    at=start+0.77, finished=start+10;
  const ref={schema_version:1,method:'GET',observed_at:String(at),received_at:String(at),
    response_sha256:'a'.repeat(64),request_hash:'b'.repeat(64)};
  const c={version:1,mode:'RESUMED_HISTORICAL_JOB',resume_count:1,source_epoch_started_at:start,last_source_read_at:start+1};
  const report={...base,completed_at:finished,collection_checkpoint:c,market:{...base.market,observed_at:at,source_ref:ref}};
  assert.equal(h.context.clusterHolderUsdPrice(report).observedAt,at);
  h.context.renderClusterReport(report);
  assert.match(h.element('cluster-holder-valuation-time').textContent,/非同槽持仓市值/);
  for (const bad of [
    {...report,collection_checkpoint:{...c,source_epoch_started_at:start-1}},
    {...report,collection_checkpoint:{...c,last_source_read_at:start+0.5}},
    {...report,completed_at:start+0.5},
    {...report,market:{...report.market,source_ref:undefined}},
    {...report,market:{...report.market,source_ref:{...ref,observed_at:String(start)}}},
    {...report,market:{...report.market,source_ref:{...ref,response_sha256:'missing'}}}
  ]) assert.equal(h.context.clusterHolderUsdPrice(bad),null);
});

test('DAMM v2 displays shared-authority raw reserves and same-batch lock independently',()=>{
  const h=harness(), pool='4'.repeat(32), quote='3'.repeat(32),
    authority='HLnpSz9h2S4hiLQ43rnSD9XkcUThA7B8hQMKmDaiTLcC',
    token='TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA',
    program='cpamdpZCGKUy5JxQXB4dcpGPiikHawvSWAd6mEn1sGG';
  const pair={pair_address:pool,base_address:mint,quote_address:quote};
  const lock={version:1,status:'PERMANENT_LOCK_AGGREGATE_OBSERVED',
    scope:'NATIVE_POOL_LIQUIDITY_UNITS_NOT_VAULT_BALANCES_OR_POSITION_RIGHTS',
    commitment:'finalized',pool_address:pool,pool_program:program,target_mint:mint,
    quote_mint:quote,snapshot_slot:102,response_sha256:'a'.repeat(64),
    layout_reference_blob:'2a9ab1d5f48a485c946d786a5ea9d324d94752eb',layout_version:1,
    liquidity_raw:'100',permanent_lock_liquidity_raw:'23'};
  const reserve={version:1,status:'VAULT_BALANCE_SNAPSHOT',source:'SOLANA_FINALIZED_RAW_ACCOUNTS',
    scope:'RAW_VAULT_BALANCES_AND_DOCUMENTED_RESERVE_MODEL_NOT_MARKET_PRICE',commitment:'finalized',
    protocol:'METEORA_DAMM_V2',pool_program:program,mint,pool_address:pool,
    shared_vault_authority:true,vault_authority:authority,discovery_slot:101,snapshot_slot:102,response_sha256:'a'.repeat(64),
    target:{mint,authority,vault:'5'.repeat(32),token_program:token,raw:'1000000',decimals:6},
    quote:{mint:quote,authority,vault:'6'.repeat(32),token_program:token,raw:'2000000',decimals:6},
    pool_lock_evidence:lock};
  const report={...fixture,decimals:6,token_profile:{status:'OK',is_initialized:true,program_id:token},
    market:{status:'OK',source:'DEXSCREENER_API',mint,chain:'solana',main_pair:pair},pool_vaults:reserve};
  assert.match(h.context.renderPoolReserveSnapshot(report,pair,'TEST'),/链上储备.*槽位 102/);
  assert.match(h.context.renderMeteoraPoolLock(report),/永久锁仓.*23/);
  assert.equal(h.context.renderPoolReserveSnapshot({...report,pool_vaults:{...reserve,shared_vault_authority:false}},pair,'TEST'),'');
  assert.equal(h.context.renderMeteoraPoolLock({...report,pool_vaults:{...reserve,pool_lock_evidence:{...lock,response_sha256:'b'.repeat(64)}}}),'');
});

test('linked profile exact statement is not promoted to independent official recognition',()=>{
  const h=harness(),report=storyReport(),post='https://x.com/issuer/status/12345',profile='https://x.com/issuer';
  const sh='a'.repeat(64),mh='b'.repeat(64);
  report.narrative.origin={version:1,creator_metadata:{uri:'https://project.example.org/metadata',
    description:'A project',links:{twitter:profile},response_sha256:mh},
    posts:[{id:'12345',url:post,author:'issuer',author_id:'10',text:'Our official CA: '+mint,
      response_sha256:sh,exact_ca_mentioned:true,relation:'LINKED_BY_CREATOR_DESCRIPTION'}],
    recognition:{mint,status:'LINKED_PROFILE_EXACT_CA_STATEMENT',
      basis:'CHAIN_LINKED_PROFILE_AUTHOR_EXPLICIT_EXACT_MINT_STATEMENT_NOT_INDEPENDENT_OFFICIAL_IDENTITY',
      profile_url:profile,source_url:post,author:'issuer',author_id:'10',post_response_sha256:sh,metadata_response_sha256:mh}};
  h.context.renderClusterReport(report);
  assert.match(h.element('cluster-story').innerHTML,/关联账号明确声明（独立官方身份未核实）/);
  assert.match(h.element('cluster-story').innerHTML,/声明原帖/);
  assert.doesNotMatch(h.element('cluster-story').innerHTML,/CA 认领<\/strong> <span>已核实/);
  report.narrative.origin.recognition.profile_url='https://x.com/someoneelse';
  h.context.renderClusterReport(report);
  assert.match(h.element('cluster-story').innerHTML,/CA 认领<\/strong> <span>未核实/);
  assert.doesNotMatch(h.element('cluster-story').innerHTML,/声明原帖/);
});

test('rejected wallet base is distinct from uncertain submission and cannot trigger an automatic retry',async()=>{
  const h=harness({initialMint:mint});
  h.setResponse(async()=>({ok:false,status:400,json:async()=>({error:'INVALID_CA_WALLET_BASE'})}));
  await h.context.clusterStartQuery({mint,scope:'wallet',owner:mint,baseJobId:jobId});
  assert.equal(h.element('cluster-wallet-detail').textContent,'请重新打开原报告');
  assert.equal(h.requests.filter(x=>x.method==='POST').length,1);
});

test('Meteora DBC pool authority is labelled and excluded in legacy, fresh and supplyless holder reports',async()=>{
  const h=harness();
  const owner='FhVo3mqL8PW5pH5U2CN4XE33DokiyZnUwuGpH2hmHLuM';
  const vault={owner,raw:'900',role:'ORDINARY'};
  const wallet={owner:'4'.repeat(32),raw:'100',role:'ORDINARY'};
  const base={...fixture,ca_job_id:jobId,query_scope:'overview',supply_raw:'1000',decimals:0,holders:[vault,wallet]};
  const ranks={status:'COMPLETE_SNAPSHOT',snapshot_slot:100,supply_slot:100,supply_raw:'1000',owners:base.holders};
  for (const report of [base,{...base,holder_rankings:ranks},
      {...base,holders:[{...vault,role:'PROTOCOL_VAULT'},wallet]}]) {
    h.context.renderClusterReport(report);
    assert.match(h.element('cluster-holders').innerHTML,/Meteora DBC 金库/);
    assert.match(h.element('cluster-quick-check').innerHTML,/<dt>前十持仓<\/dt><dd>10%<\/dd>/);
    await h.element('cluster-result').listeners.get('click')({
      target:{closest:selector=>selector==='[data-cluster-top-holders]' ? {} : null},
    });
    const rows=h.element('cluster-holders').innerHTML;
    assert.ok(rows.includes('data-cluster-owner="'+wallet.owner+'"'));
    assert.ok(!rows.includes(owner));
  }
  const partial=h.context.clusterVisibleTopHolders({...base,supply_raw:null});
  assert.equal(partial.rows.length,1);
  assert.equal(partial.rows[0].owner,wallet.owner);
  const vaultOnly=h.context.clusterVisibleTopHolders({...base,holders:[vault]});
  assert.equal(vaultOnly.poolSample,true);
  assert.equal(vaultOnly.rows[0].poolLabel,'Meteora DBC 金库');
  assert.equal(vault.role,'ORDINARY');
});

test('shared Meteora and LaunchLab authorities are excluded before slicing the first ten individual balances',()=>{
  const h=harness();
  const vaults=['WLHv2UAZm6z4KyaaELi5pjdbJh6RESMva1Rnn8pJVVh','FhVo3mqL8PW5pH5U2CN4XE33DokiyZnUwuGpH2hmHLuM','HLnpSz9h2S4hiLQ43rnSD9XkcUThA7B8hQMKmDaiTLcC'];
  const wallets=Array.from('123456789AB',(d,i)=>({owner:d.repeat(32),raw:String(11-i),role:'ORDINARY'}));
  const holders=[...vaults.map(owner=>({owner,raw:'200',role:'ORDINARY'})),...wallets];
  const report={...fixture,mint,decimals:0,supply_raw:'666',holders};
  const ranks={status:'COMPLETE_SNAPSHOT',snapshot_slot:10,supply_slot:10,supply_raw:'666',owners:holders};
  for (const data of [report,{...report,holder_rankings:ranks},{...report,supply_raw:null}]) {
    const top=h.context.clusterVisibleTopHolders(data);
    assert.deepEqual(Array.from(top.rows,v=>v.owner),wallets.slice(0,10).map(v=>v.owner));
    assert.equal(top.rows.at(-1).raw,'2');
  }
});

test('selected pool proof excludes only the exact legacy sample account, even across amount changes',()=>{
  const h=harness();
  const owner='2'.repeat(32),vault='3'.repeat(32),other='5'.repeat(32);
  const holders=[{owner,token_account:vault,raw:'800'},{owner,token_account:'4'.repeat(32),raw:'10'},
    {owner:other,token_account:'6'.repeat(32),raw:'190'}];
  const program='pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA';
  const pool={status:'VAULT_BALANCE_SNAPSHOT',source:'SOLANA_FINALIZED_RAW_ACCOUNTS',mint,commitment:'finalized',
    protocol:'PUMPSWAP',pool_program:program,pool_address:owner,vault_authority:owner,
    target:{mint,vault,authority:owner,raw:'750'},snapshot_slot:101,response_sha256:'a'.repeat(64)};
  const proof={mint,pool_program:program,pool_address:owner,authority:owner,vault_address:vault,pool_slot:101,
    role:'SELECTED_POOL_TARGET_TOKEN_VAULT',role_basis:'PROGRAM_DISCRIMINATOR_STORED_VAULT_AND_TOKEN_AUTHORITY',
    pool_response_sha256:pool.response_sha256};
  const top=changes=>h.context.clusterVisibleTopHolders({...fixture,mint,holders,decimals:0,supply_raw:'1000',
    pool_vaults:pool,pool_holder_roles:{...proof,...changes}});
  assert.deepEqual(Array.from(top({}).rows,r=>[r.owner,r.raw]),[[other,'190'],[owner,'10']]);
  for (const bad of [{pool_slot:102},{mint:other},{pool_response_sha256:'d'.repeat(64)},
      {authority:other},{vault_address:other},{pool_program:other},{role_basis:'INFERRED'}]) {
    assert.equal(top(bad).rows[0].raw,'810');
  }
});
