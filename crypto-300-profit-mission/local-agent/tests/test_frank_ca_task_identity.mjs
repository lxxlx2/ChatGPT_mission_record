import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import {harness, fixture, jobId, mint, secondJob, pendingMint, selectSavedReport, deferred, tick} from './frank_ca_render_harness.mjs';

const tasks=vm.createContext({});
const source=readFileSync(new URL('../mission_agent/mission_control/static/frank_ca_tasks.js',import.meta.url),'utf8');
vm.runInContext(source,tasks);
const owner='1'.repeat(31)+'3';
const [id,base,holder,opening]=['a','b','c','d'].map(x=>x.repeat(32));
const digest='e'.repeat(64), holderDigest='f'.repeat(64);
const query={id,mint,scope:'wallet',owner,baseJobId:base,baseReportSha256:digest};
const payload={mint,ca_job_id:id,query_scope:'wallet',base_job_id:base,
  base_report_sha256:digest,focus_owner:owner,wallet_detail:{owner}};

test('only valid navigable task pointers can be restored, including old unscoped sessions',()=>{
  assert.equal(tasks.clusterValidPending({id,mint}),true);
  assert.equal(tasks.clusterValidPending(query),true);
  for (const wrong of [{id:[id]},{mint:[mint]},{scope:'other'},{chain:'eth'},{baseJobId:id},
    {baseReportSha256:'bad'},{owner:null},{scope:'overview'}]) {
    assert.equal(tasks.clusterValidPending({...query,...wrong}),false,JSON.stringify(wrong));
  }
});

test('a by-ID response retains the original chain, scope, parent, digest and wallet',()=>{
  assert.equal(tasks.clusterQueryMatches({...payload,optional_field:1},query),true);
  for (const wrong of [{chain:'eth'},{query_scope:'opening'},{base_job_id:holder},
    {base_report_sha256:holderDigest},{base_report_sha256:undefined},{focus_owner:mint},
    {wallet_detail:{owner:mint}}]) {
    assert.equal(tasks.clusterQueryMatches({...payload,...wrong},query),false,JSON.stringify(wrong));
  }
});

test('a full report may only use the opening of its own parent or verified holder branch',()=>{
  const report={mint,query_scope:'full',ca_job_id:id,base_job_id:base,base_report_sha256:digest};
  const saved={mint,ca_job_id:opening,base_job_id:holder,base_report_sha256:holderDigest,
    ancestor_overview_id:base,ancestor_overview_sha256:digest,launch_flow:{status:'OK'}};
  const prior=changes=>tasks.boundPriorOpening({...report,overview_opening:{...saved,...changes}});
  assert.equal(prior({}).ca_job_id,opening);
  for(const wrong of [{ca_job_id:id},{base_job_id:opening},{base_job_id:id},
    {base_job_id:undefined},{base_report_sha256:undefined},{ancestor_overview_sha256:holderDigest},
    {ancestor_overview_id:holder},{chain:'eth'},{query_scope:'wallet'}]) {
    assert.equal(prior(wrong),null,JSON.stringify(wrong));
  }
  assert.equal(tasks.boundPriorOpening({...report,overview_opening:{ca_job_id:base}}).ca_job_id,base);
});

test('older standalone reports can only satisfy the matching full request and exact ID',()=>{
  const legacy={mint,ca_job_id:id,coverage:{scope:'SOURCE_END_TOP20_OWNERS_OBSERVED_ACCOUNTS'}};
  const ref={mint,id,scope:'full'};
  assert.equal(tasks.clusterQueryMatches(legacy,ref),true);
  for(const wrong of [{ca_job_id:opening},{job_id:opening},{mint:owner},{network:'devnet'},
    {base_job_id:base},{coverage:{scope:'CA_OPENING_ONLY'}},{coverage:{scope:'CA_OVERVIEW_ONLY'}}]) {
    assert.equal(tasks.clusterQueryMatches({...legacy,...wrong},ref),false,JSON.stringify(wrong));
  }
  assert.equal(tasks.clusterQueryMatches(legacy,{...ref,scope:'overview'}),false);
  assert.equal(tasks.clusterQueryMatches(legacy,{...ref,baseJobId:base}),false);
});

test('a matching ID alone cannot validate a contradictory prior opening',()=>{
  const report={mint,query_scope:'full',ca_job_id:id,base_job_id:base,base_report_sha256:digest};
  const prior=changes=>tasks.boundPriorOpening({...report,overview_opening:{ca_job_id:base,...changes}});
  assert.equal(prior({query_scope:'opening'}).ca_job_id,base);
  for(const wrong of [{query_scope:'wallet'},{base_job_id:base},{base_job_id:id},
    {ancestor_overview_id:opening},{focus_owner:owner}]) assert.equal(prior(wrong),null);
  const proof={mint,ca_job_id:opening,base_job_id:holder,base_report_sha256:holderDigest,
    holder_job_id:base,holder_report_sha256:digest};
  assert.equal(prior(proof).ca_job_id,opening);
  for (const wrong of [{holder_job_id:opening},{holder_report_sha256:holderDigest},
    {base_job_id:opening},{base_job_id:id},{ancestor_overview_id:base}]) assert.equal(prior({...proof,...wrong}),null);
});

test('a recovered snapshot keeps its original time only for the requested slot',()=>{
  const report={query_scope:'holders',observed_at:1800000000,holder_recovery:{requested_slot:710},
    holder_rankings:{snapshot_slot:710},coverage:{snapshot_observed_at:1790000040}};
  assert.equal(tasks.clusterReportAt(report),1790000040);
  for (const change of [{query_scope:'overview'},{holder_rankings:{snapshot_slot:711}},
      {holder_recovery:null},{coverage:{snapshot_observed_at:0}},{coverage:{}}]) {
    assert.equal(tasks.clusterRecoveredAt({...report,...change}),null);
    assert.equal(tasks.clusterReportAt({...report,...change}),1800000000);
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

const historyKey='mission-meme-cluster-reports-v1';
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
function setPending(h) {
  h.context.__id=secondJob;h.context.__mint=pendingMint;
  vm.runInContext('clusterSetJob(__id,__mint)',h.context);
  h.element('cluster-mint').value=pendingMint;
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

test('rejected wallet base is distinct from uncertain submission and cannot trigger an automatic retry',async()=>{
  const h=harness({initialMint:mint});
  h.setResponse(async()=>({ok:false,status:400,json:async()=>({error:'INVALID_CA_WALLET_BASE'})}));
  await h.context.clusterStartQuery({mint,scope:'wallet',owner:mint,baseJobId:jobId});
  assert.equal(h.element('cluster-wallet-detail').textContent,'请重新打开原报告');
  assert.equal(h.requests.filter(x=>x.method==='POST').length,1);
});
