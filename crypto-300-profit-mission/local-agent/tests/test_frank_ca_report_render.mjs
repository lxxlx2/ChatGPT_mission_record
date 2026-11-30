import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

// Runs the COMPLETE shipped browser app.js instead of extracting or mocking
// renderClusterReport. The DOM is deliberately small: actual Chrome behavior
// remains gated by the separate Mac fixture-browser acceptance.
const source=readFileSync(new URL('../mission_agent/mission_control/static/app.js',import.meta.url),'utf8');
const mint='22222222222222222222222222222222';
const jobId='aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
const fixture={
  mint,observed_at:1792683606,
  coverage:{special_normalization_complete:false,top_accounts_resolved:1,deep_holders_scanned:1,rpc_endpoint_failures:{}},
  market:{status:'UNAVAILABLE',mint,chain:'solana',name:'FIXTURE_REPORT',symbol:'QA',main_pair:{}},
  metrics:{},assessment:{chain_permission_status:'UNRESOLVED',cluster_status:'WALLET_CLUSTER_UNRESOLVED'},
  token_profile:{status:'UNAVAILABLE'},holders:[],limitations:['FIXTURE_ONLY_NOT_CHAIN_DATA'],
  transaction_errors:[],
};

function harness(options = {}) {
  const elements=new Map();
  const classes={add(){},remove(){},toggle(){}};
  const element=(id)=>{
    if (!elements.has(id)) elements.set(id,{
      id,hidden:true,disabled:false,value:'',textContent:'',innerHTML:'',className:'',classList:classes,
      style:{},dataset:{},listeners:new Map(),
      addEventListener(name,callback){this.listeners.set(name,callback)},
      querySelector:()=>null,querySelectorAll:()=>[],appendChild(){},remove(){},focus(){},select(){},
      replaceChildren(){this.innerHTML='';this.childElementCount=0},
      insertAdjacentHTML(_,html){this.innerHTML+=html;this.childElementCount+=(html.match(/<tr role="row">/g)||[]).length},
    });
    return elements.get(id);
  };
  const store=options.store || new Map(),requests=[];
  let responseFor=options.responseFor || null;
  const context={
    document:{
      getElementById:element,querySelectorAll:()=>[],
      addEventListener(){},body:{appendChild(){}},createElement:()=>element('__created'),
    },
    window:{location:{hash:options.initialView ?? '#cluster'},addEventListener(){}},
    history:{replaceState(){}},
    navigator:{clipboard:{writeText:async()=>{}}},
    localStorage:{
      getItem:k=>{if(options.storageReadError) throw new Error('SecurityError');return store.get('local:'+k)||null;},
      setItem:(k,v)=>{if(options.storageWriteError) throw new Error('QuotaExceededError');store.set('local:'+k,v);},
      removeItem:k=>store.delete('local:'+k),
    },
    sessionStorage:{getItem:k=>store.get('session:'+k)||null,setItem:(k,v)=>store.set('session:'+k,v),removeItem:k=>store.delete('session:'+k)},
    fetch:async(url,options={})=>{
      requests.push({url,method:options.method||'GET'});
      if (responseFor) return responseFor(url,options);
      if (options.method==='POST') throw new TypeError('fixture submission failed');
      if(url==='/api/cluster-latest?mint='+encodeURIComponent(mint)+'&job_id='+jobId)
        return {ok:true,status:200,json:async()=>fixture};
      if(url==='/api/cluster-analysis?job_id='+jobId)
        return {ok:true,status:200,json:async()=>({job_id:jobId,mint,status:'DONE'})};
      // Other startup polling must not hit any real external service
      return await new Promise(()=>{});
    },
    setInterval:()=>0,clearInterval(){},setTimeout:options.setTimeout || (()=>0),clearTimeout(){},
    console:{warn(){},error(){}},
    Date,Math,Number,String,JSON,URL,URLSearchParams,Intl,
  };
  vm.createContext(context);
  if (options.initialMint) element('cluster-mint').value=options.initialMint;
  element('frank-buy-days').value='7';
  vm.runInContext(source,context,{timeout:2500,filename:'app.js'});
  return {context,element,requests,store,setResponse(fn){responseFor=fn;}};
}

test('all-account second-provider batches keep source-universe and time limits explicit',()=>{
  const h=harness();
  const output=h.context.renderIndependentCheck({independent_balance_check:{
    version:1,status:'NEAR_TIME_ALL_MATCH',secondary_provider:'PUBLICNODE',
    scope:'ALL_PROVIDED_TOKEN_ACCOUNTS_AND_MINT_SUPPLY; NOT_INDEPENDENT_ENUMERATION',
    supplied_set_origin:'PRIMARY_MINT_ENUMERATION',accounts_compared:301,matches:301,differences:0,missing:0,rows:[],
  }});
  assert.match(output,/主来源枚举的全部账户/);
  assert.match(output,/逐批实际 slot/);
  assert.match(output,/独立枚举结果尚未取得/);
  assert.match(output,/不能证明原子同快照一致/);
  assert.doesNotMatch(output,/最大代币账户/);
});

test('independent enumeration uses its own slot and shows set conflict despite matching rereads',()=>{
  const h=harness();
  const output=h.context.renderIndependentCheck({independent_balance_check:{
    version:1,status:'SAME_SLOT_ALL_MATCH',secondary_provider:'PUBLICNODE',
    scope:'ALL_PROVIDED_TOKEN_ACCOUNTS_AND_MINT_SUPPLY; NOT_INDEPENDENT_ENUMERATION',
    supplied_set_origin:'PRIMARY_MINT_ENUMERATION',accounts_compared:3,matches:3,rows:[],
    independent_account_set:{status:'SAME_SLOT_DIFFERENCE',primary_slot:19,secondary_slot:19,
      only_primary:['a'],only_secondary:['b'],changed_owner_or_raw:['c']},
  }});
  assert.match(output,/同一 finalized slot 枚举冲突/);
  assert.match(output,/仅主源 1，  *仅第二源 1|仅主源 1，仅第二源 1/);
});

test('partial second-provider result preserves completed work without endorsing unread accounts',()=>{
  const h=harness();
  const output=h.context.renderIndependentCheck({independent_balance_check:{
    version:1,status:'PARTIAL',accounts_compared:100,
    reason:'https://private.invalid/SECRET',last_source_error:'HTTP_403',
  }});
  assert.match(output,/已完成 100 项/);
  assert.match(output,/未核对账户不视为一致/);
  assert.match(output,/HTTP_403/);
  assert.doesNotMatch(output,/SECRET|private.invalid/);
});

test('source-end history report does not promote collection to full wallet certainty',()=>{
  const h=harness();
  h.context.renderClusterCompleteness({...fixture,coverage:{history_scan_mode:'SOURCE_END'}});
  assert.match(h.element('cluster-completeness').innerHTML,/不设固定分页数或账户数配额/);
  assert.match(h.element('cluster-completeness').innerHTML,/无法发现的历史账户/);
  assert.doesNotMatch(h.element('cluster-completeness').innerHTML,/分析完整|尽调通过/);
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
  h.context.clusterSetJob(jobId,mint); await h.context.pollClusterJob(jobId);
  await h.element('cluster-resume-scan').listeners.get('click')();
  assert.equal(h.requests.filter(x=>x.method==='POST').length,1);
  assert.equal(JSON.parse(h.store.get('session:mission-meme-cluster-pending-v1')).id,jobId);
  assert.match(h.element('cluster-status').innerHTML,/不会自动重发/);
});

test('expired or incompatible checkpoint cannot initiate source continuation',async()=>{
  const h=harness({responseFor:async url=>url.startsWith('/api/cluster-analysis?')
    ? {ok:true,json:async()=>({job_id:jobId,mint,status:'PAUSED',resume_available:false})} : new Promise(()=>{})});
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
  h.context.clusterSetJob(jobId,mint); await h.context.pollClusterJob(jobId);
  await h.element('cluster-resume-scan').listeners.get('click')();
  assert.equal(JSON.parse(h.store.get('session:mission-meme-cluster-pending-v1')).id,jobId);
  assert.equal(h.requests.filter(x=>x.url.includes('b'.repeat(32))).length,0);
});

test('resumed report visibly retains its historical source epoch',()=>{
  const h=harness();
  h.context.renderClusterReport({...fixture,collection_checkpoint:{mode:'RESUMED_HISTORICAL_JOB'}});
  assert.match(h.element('cluster-completeness').innerHTML,/保留原始来源时间/);
  assert.match(h.element('cluster-completeness').innerHTML,/不代表余额或行情已更新到当前/);
});

test('startup historical load labels the remembered CA as unverified and uses GET only',async()=>{
  const store=new Map([['local:mission-meme-last-cluster-ca',mint]]);
  const h=harness({store,responseFor:async url=>url.startsWith('/api/cluster-latest?')
    ? {ok:true,status:200,json:async()=>fixture} : new Promise(()=>{})});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(h.element('cluster-mint').value,mint);
  assert.equal(h.element('cluster-result').hidden,false);
  assert.match(h.element('cluster-status').innerHTML,/历史报告/);
  assert.match(h.element('cluster-status').innerHTML,/历史报告/);
  assert.deepEqual(h.requests.filter(x=>x.url.startsWith('/api/cluster-latest?')),
    [{url:'/api/cluster-latest?mint='+mint,method:'GET'}]);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
});

test('startup prefilled CA takes precedence over the previous CA cache',async()=>{
  const selected='33333333333333333333333333333333';
  const store=new Map([['local:mission-meme-last-cluster-ca',mint]]);
  const h=harness({store,initialMint:selected,responseFor:async url=>url.startsWith('/api/cluster-latest?')
    ? {ok:true,status:200,json:async()=>({...fixture,mint:selected})} : new Promise(()=>{})});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(h.element('cluster-mint').value,selected);
  assert.deepEqual(h.requests.filter(x=>x.url.startsWith('/api/cluster-latest?')),
    [{url:'/api/cluster-latest?mint='+selected,method:'GET'}]);
  assert.match(h.element('cluster-status').innerHTML,/历史报告/);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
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
  assert.match(h.element('cluster-metrics').innerHTML,/cluster-metric/);
  assert.match(h.element('cluster-coverage').innerHTML,/覆盖|RPC/);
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
  assert.match(h.element('cluster-status').innerHTML,/历史报告/);
});

const secondJob='bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb';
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
  restored.element('cluster-reports').value=jobId;
  restored.setResponse(async url=>({ok:true,status:200,json:async()=>
    url.startsWith('/api/cluster-analysis?') ? {job_id:jobId,mint,status:'DONE'} :
      {...fixture,ca_job_id:jobId,market:{...fixture.market,name:'REPORT_A'}}}));
  await restored.element('cluster-read-report').listeners.get('click')();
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
  assert.deepEqual(Object.keys(saved[0]).sort(),['id','mint','observed_at']);
  const bad=harness({store:new Map([['local:'+historyKey,JSON.stringify([{id:'<script>',mint,observed_at:1}])]])});
  assert.equal(bad.element('cluster-read-report').disabled,true);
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
  h.element('cluster-reports').value=jobId;
  h.setResponse(async url=>({ok:true,status:200,json:async()=>
    url.startsWith('/api/cluster-analysis?') ? {job_id:jobId,mint,status:'DONE'} :
      {...fixture,ca_job_id:jobId,market:{...fixture.market,name:'REPORT_A'}}}));
  await h.element('cluster-read-report').listeners.get('click')();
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
  h.element('cluster-reports').value=jobId;
  h.setResponse(async()=>({ok:false,status:404}));
  await h.element('cluster-read-report').listeners.get('click')();
  assert.equal(h.store.get(pendingKey),pending);
  assert.equal(h.element('cluster-recovery').hidden,false);
  assert.equal(h.element('cluster-result').hidden,true);
});

for (const control of ['cluster-read-cached','cluster-read-report']) {
  test(control+' during POST cannot discard its eventual acknowledged job',async()=>{
    const h=harness();await finish(h,jobId);
    const ack=deferred();
    h.setResponse(async(url,options)=>options.method==='POST' ? ack.promise :
      {ok:true,status:200,json:async()=>url.startsWith('/api/cluster-analysis?') ?
        {job_id:secondJob,mint:pendingMint,status:'RUNNING',query_scope:'overview'} : {...fixture,ca_job_id:jobId}});
    h.element('cluster-mint').value=pendingMint;h.element('cluster-preset').value='quick';
    h.element('cluster-reports').value=jobId;
    const submitting=h.element('cluster-form').listeners.get('submit')({preventDefault(){}});
    const requestCount=h.requests.length;
    await h.element(control).listeners.get('click')();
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
    h.element('cluster-reports').value=jobId;
    h.setResponse(async()=>({ok:true,status:200,json:async()=>({...fixture,ca_job_id:jobId,...wrong})}));
    await h.element('cluster-read-report').listeners.get('click')();
    assert.equal(h.element('cluster-result').hidden,true);
    assert.equal(h.store.get(pendingKey),pending);
    assert.match(h.element('cluster-status').innerHTML,/核对失败/);
  });
}

test('late saved report cannot overwrite the resumed pending task',async()=>{
  const h=harness();await finish(h,jobId);setPending(h);
  h.element('cluster-reports').value=jobId;
  const report=deferred();
  h.setResponse(async url=>url.startsWith('/api/cluster-latest?') ? report.promise :
    {ok:true,status:200,json:async()=>({job_id:secondJob,mint:pendingMint,status:'RUNNING'})});
  const loading=h.element('cluster-read-report').listeners.get('click')();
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
  assert.equal(h.element('cluster-read-report').disabled,false);
  assert.equal(h.requests.filter(x=>x.method==='POST').length,1);
  assert.match(h.element('cluster-status').innerHTML,/未确认查询是否开始/);
});

test('blocked localStorage reads do not prevent CA controls from initializing',()=>{
  const h=harness({storageReadError:true});
  assert.equal(typeof h.element('cluster-form').listeners.get('submit'),'function');
  assert.equal(typeof h.element('cluster-read-cached').listeners.get('click'),'function');
  assert.equal(h.element('cluster-read-report').disabled,true);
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


test('CA legacy normalization flag cannot expose exact metrics without ranks and slots',()=>{
  const h=harness();
  h.context.renderClusterReport({...fixture,market:{...fixture.market,status:'OK'},coverage:{special_normalization_complete:true},metrics:{EX_LP_TOP10_PCT:'98.7654',DEV_LINKED_CLUSTER_PCT:'87.6543',KNOWN_EX_LP_TOP10_PCT:'12.34'}});
  const metrics=h.element('cluster-metrics').innerHTML;
  assert.ok(!metrics.includes('98.7654'));
  assert.ok(!metrics.includes('87.6543'));
  assert.match(metrics,/已解析样本/);
  assert.match(metrics,/12.34/);
  assert.match(h.element('cluster-coverage').innerHTML,/完整持有人排名/);
  assert.match(h.element('cluster-coverage').innerHTML,/同一 slot/);
});

test('CA exact concentration remains available with verified labels ranks and slots',()=>{
  const h=harness();
  h.context.renderClusterReport({...fixture,coverage:{special_normalization_complete:true,eligible_owner_rank_complete:true,snapshot_consistent:true},metrics:{EX_LP_TOP10_PCT:'42.1234',DEV_LINKED_CLUSTER_PCT:'12.1234'}});
  assert.match(h.element('cluster-metrics').innerHTML,/42.1234/);
  assert.match(h.element('cluster-metrics').innerHTML,/12.1234/);
});

test('CA zero probable groups describe bounded evidence instead of absence of hidden control',()=>{
  const h=harness();
  for (const zero of [0,'0','0.0000']) {
    h.context.renderClusterReport({...fixture,metrics:{
      LARGEST_PROBABLE_CONTROL_CLUSTER_PCT:zero,
      LARGEST_PROBABLE_EXECUTION_CLUSTER_PCT:zero,
    }});
    const html=h.element('cluster-metrics').innerHTML;
    assert.match(html,/已覆盖样本中未建立共同控制证据/);
    assert.match(html,/不代表不存在隐蔽控制/);
    assert.match(html,/已覆盖样本中未建立共同执行证据/);
    assert.doesNotMatch(html,/<strong>0%<\/strong>/);
  }
});

test('CA unknown probable control stays unknown and positive estimates retain their percentage',()=>{
  const h=harness();
  for (const value of [null,undefined,'UNRESOLVED']) {
    h.context.renderClusterReport({...fixture,metrics:{LARGEST_PROBABLE_CONTROL_CLUSTER_PCT:value}});
    const html=h.element('cluster-metrics').innerHTML;
    assert.match(html,/最大 probable 控制集群<\/span><strong><span class="unresolved">未确认/);
    assert.doesNotMatch(html,/已覆盖样本中未建立共同控制证据/);
  }
  h.context.renderClusterReport({...fixture,metrics:{LARGEST_PROBABLE_CONTROL_CLUSTER_PCT:'12.3456'}});
  assert.match(h.element('cluster-metrics').innerHTML,/12.3456%/);
});

test('CA coverage shows specific bounded gaps without echoing untrusted codes',()=>{
  const h=harness();
  h.context.renderClusterReport({...fixture,coverage:{...fixture.coverage,gaps:['OWNER_HISTORY_NOT_SCANNED','TOP_ACCOUNT_RESOLUTION_GAPS','MULTIPLE_TOKEN_ACCOUNTS_PER_OWNER','TRANSACTION_READ_GAPS','http://private.example/SECRET']}});
  const coverage=h.element('cluster-coverage').innerHTML;
  assert.match(coverage,/部分钱包历史尚未扫描/);
  assert.match(coverage,/部分 Top20 账户尚未解析/);
  assert.match(coverage,/同一钱包存在多个代币账户/);
  assert.match(coverage,/历史交易存在读取缺口/);
  assert.ok(!coverage.includes('SECRET'));
});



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


test('CA report exposes per-address page window, bound and continuation without completeness claim',()=>{
  const h=harness();
  h.context.renderClusterReport({...fixture,coverage:{...fixture.coverage,holder_history_pages:4,funding_history_pages:5,gaps:['HISTORY_PAGINATION_INCOMPLETE'],history_windows:[{owner:mint,address:mint,phase:'holder',page_size:30,pages:4,signature_count:120,oldest_block_time:1792683606,next_before:'public-cursor',stop_reason:'PAGE_LIMIT',history_complete:false}]}});
  const html=h.element('cluster-coverage').innerHTML;
  assert.match(html,/目标币账户历史/);
  assert.match(html,/120/);
  assert.match(html,/达到本轮页数上限/);
  assert.match(html,/分页游标/);
  assert.match(html,/来源空页也不证明完整钱包历史/);
});

test('CA history progress and unknown stop reason never echo raw provider errors',()=>{
  const h=harness();
  assert.match(h.context.clusterProgressDetail({progress:{stage:'HISTORY_PAGE',phase:'holder',pages:2,signature_count:60}}),/历史交易/);
  h.context.renderClusterReport({...fixture,coverage:{...fixture.coverage,history_windows:[{owner:mint,phase:'holder',pages:1,stop_reason:'https://private.invalid/SECRET'}]}});
  assert.ok(!h.element('cluster-coverage').innerHTML.includes('SECRET'));
});


test('full mint Owner rank is separate from raw Top20 account history and unavailable legacy ranks hide',()=>{
  const h=harness();
  h.context.renderClusterReport({...fixture,coverage:{...fixture.coverage,special_normalization_complete:true,snapshot_consistent:true,eligible_owner_rank_complete:true,sample_owner_rank_complete:false},metrics:{EX_LP_TOP10_PCT:'99.8765'},holder_rankings:{requested:true,status:'COMPLETE_SNAPSHOT',snapshot_slot:100,supply_slot:100,account_count:30,nonzero_owner_count:11,normalization_complete:true,metrics:{GLOBAL_OWNER_TOP10_PCT:'98.0000',GLOBAL_EX_LP_OWNER_TOP10_PCT:'20.0000'},owners:[{owner:mint,raw:'800',account_count:20,role:'LP',supply_pct:'80.0000',history_scanned:false}],decimals:0}});
  assert.equal(h.element('cluster-rankings-panel').hidden,false);
  const html=h.element('cluster-rankings').innerHTML;
  assert.match(html,/全局 Owner Top10/);
  assert.match(html,/98%/);
  assert.match(html,/20%/);
  assert.match(html,/30/);
  assert.match(html,/本轮未覆盖历史/);
  assert.ok(!h.element('cluster-metrics').innerHTML.includes('99.8765'));
  h.context.renderClusterReport(fixture);
  assert.equal(h.element('cluster-rankings-panel').hidden,true);
});

test('incomplete global snapshot masks exact metrics and maps safe source reason',()=>{
  const h=harness();
  h.context.renderClusterReport({...fixture,holder_rankings:{requested:true,status:'INCOMPLETE_EVIDENCE',reason:'SUPPLY_SUM_MISMATCH',metrics:{GLOBAL_OWNER_TOP10_PCT:'99.8765'},owners:[]}});
  assert.match(h.element('cluster-rankings').innerHTML,/余额总和与供给未对上/);
  assert.ok(!h.element('cluster-rankings').innerHTML.includes('99.8765'));
  h.context.renderClusterReport({...fixture,holder_rankings:{requested:true,status:'UNAVAILABLE',reason:'https://private.invalid/SECRET',owners:[]}});
  assert.ok(!h.element('cluster-rankings').innerHTML.includes('SECRET'));
});

test('complete holder flags and PASS permissions never imply complete analysis',()=>{
  const h=harness();
  const report=structuredClone(fixture);
  Object.assign(report.coverage,{special_normalization_complete:true,eligible_owner_rank_complete:true,sample_owner_rank_complete:true,snapshot_consistent:true,gaps:[]});
  report.assessment.chain_permission_status='PASS';
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:report}));
  assert.match(h.element('cluster-completeness').innerHTML,/完整性尚未评估/);
  assert.doesNotMatch(h.element('cluster-status').className,/done/);
});

test('coverage details keep product gaps and omit optional independent deep checks',()=>{
  const h=harness();const report=structuredClone(fixture);
  report.analysis_completeness={version:1,status:'INCOMPLETE_EVIDENCE',requirements:[
    {id:'holder_balances',status:'VERIFIED_SNAPSHOT'},
    {id:'wallet_history',status:'PARTIAL'},
    {id:'narrative',status:'NOT_COLLECTED'},
    {id:'independent_sources',status:'NOT_COLLECTED'},
  ]};
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:report}));
  const html=h.element('cluster-completeness').innerHTML;
  assert.match(html,/证据不完整/);assert.match(html,/完整历史/);assert.match(html,/外部叙事/);
  assert.match(html,/查看来源覆盖/);assert.match(html,/下一来源/);
  assert.doesNotMatch(html,/独立来源对照|尚缺哪些必需证据/);
  assert.equal(h.element('cluster-status').hidden,true);
});

test('unsupported complete claims and source text cannot turn completeness green or inject markup',()=>{
  const h=harness();const report=structuredClone(fixture);
  report.analysis_completeness={version:1,status:'ANALYSIS_COMPLETE',requirements:[{id:'<img src=x onerror=alert(1)>',status:'VERIFIED_SNAPSHOT',cause:'SECRET_PROVIDER_TEXT'}]};
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:report}));
  assert.match(h.element('cluster-completeness').innerHTML,/完整性状态无法核实/);
  assert.doesNotMatch(h.element('cluster-completeness').innerHTML,/<img|SECRET_PROVIDER_TEXT/);
  assert.doesNotMatch(h.element('cluster-status').className,/done/);
});

test('owner multi-account history shows each selected address and never claims lifetime completion',()=>{
  const h=harness();const report=structuredClone(fixture);
  report.coverage.owner_account_history=[{owner:mint,account_source_status:'VERIFIED_CURRENT_MINT_ACCOUNTS',current_accounts_observed:3,accounts_selected:['11111111111111111111111111111112','11111111111111111111111111111113'],accounts_with_windows:['11111111111111111111111111111112','11111111111111111111111111111113'],accounts_not_selected:1,account_selection_complete:false,selection_stop_reason:'REPORT_EXTRA_ACCOUNT_LIMIT',history_complete:false}];
  report.coverage.history_windows=[{owner:mint,address:'11111111111111111111111111111113',phase:'holder',pages:1,signature_count:1,page_size:12,stop_reason:'PAGE_LIMIT'}];
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:report}));
  const html=h.element('cluster-coverage').innerHTML;
  assert.match(html,/Owner 逐账户历史覆盖/);
  assert.match(html,/11111111111111111111111111111113/);
  assert.match(html,/本轮额外账户上限/);
  assert.match(html,/已关闭账户.*未枚举/);
  assert.match(html,/不证明完整经济历史/);
});

test('verified current account selection and source empty pages do not turn history complete',()=>{
  const h=harness();const report=structuredClone(fixture);
  report.coverage.owner_account_history=[{owner:mint,account_source_status:'VERIFIED_CURRENT_MINT_ACCOUNTS',current_accounts_observed:1,accounts_selected:[mint],accounts_with_windows:[mint],accounts_not_selected:0,account_selection_complete:true,selection_stop_reason:'ALL_OBSERVED_SELECTED',history_complete:false}];
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:report}));
  assert.match(h.element('cluster-coverage').innerHTML,/当前来源账户均已选择/);
  assert.match(h.element('cluster-coverage').innerHTML,/不证明完整经济历史/);
  report.coverage={};
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:report}));
  assert.doesNotMatch(h.element('cluster-coverage').innerHTML,/当前来源账户均已选择/);
});

test('historical account proof keeps phase, close-at-transaction time and unscanned frontier visible',()=>{
  const h=harness();const report=structuredClone(fixture);
  report.historical_account_evidence=[{owner:mint,account:'11111111111111111111111111111112',signature:'PROOF_SIGNATURE',slot:100,block_time:1000,raw:'10',decimals:0,balance_phase:'pre',closure_at_transaction_end:'CONFIRMED_CLOSED_AT_TRANSACTION_END',response_sha256:'a'.repeat(64)}];
  report.coverage.historical_account_history=[{owner:mint,account:'11111111111111111111111111111112',selected:false,stop_reason:'FRONTIER_LIMIT'}];
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:report}));
  const html=h.element('cluster-coverage').innerHTML;
  assert.match(html,/交易前余额/);assert.match(html,/该交易结束时关闭/);
  assert.match(html,/PROOF_SIGNATURE/);assert.match(html,/本轮只补查一轮/);
  assert.match(html,/不能证明当前仍关闭/);
  report.historical_account_evidence=[];report.coverage={};
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:report}));
  assert.doesNotMatch(h.element('cluster-coverage').innerHTML,/该交易结束时关闭<\/td>|PROOF_SIGNATURE/);
  assert.match(h.element('cluster-coverage').innerHTML,/本轮没有可核实/);
});

test('missing historical proof context never upgrades a close string to confirmed current closure',()=>{
  const h=harness();const report=structuredClone(fixture);
  report.historical_account_evidence=[{owner:mint,account:mint,closure_at_transaction_end:'CONFIRMED_CLOSED_AT_TRANSACTION_END',balance_phase:'pre',signature:'<script>bad</script>'}];
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:report}));
  const html=h.element('cluster-coverage').innerHTML;
  assert.match(html,/关闭状态未证明/);
  assert.doesNotMatch(html,/<script>|该交易结束时关闭<\/td>/);
});

test('market comparison displays same-pool source values and differences without a parity PASS',()=>{
  const h=harness();const report=structuredClone(fixture);const pool='11111111111111111111111111111112',quote='11111111111111111111111111111113';
  report.token_profile={status:'OK',is_initialized:true};
  report.market={status:'OK',chain:'solana',mint,source:'DEXSCREENER_API',observed_at:100,price_usd:'2',main_pair:{pair_address:pool,base_address:mint,quote_address:quote,liquidity_usd:'1000'},independent_market:{status:'OK',source:'GECKOTERMINAL_PUBLIC_API',attempted:true,pool_address:pool,mint,quote_address:quote,observed_at:102},comparison:{status:'INDEXER_SNAPSHOTS_COMPARED',pool_address:pool,mint,quote_address:quote,retrieval_gap_seconds:2,same_chain_snapshot:false,provider_asof:'UNVERIFIED',metrics:{price_usd:{status:'COMPARED',primary:'2',independent:'2.5',difference:'0.5',difference_pct_of_primary:'25.0000'},pool_liquidity_usd:{status:'COMPARED',primary:'1000',independent:'900',difference:'-100',difference_pct_of_primary:'-10.0000'}}}};
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:report}));
  const html=h.element('cluster-market').innerHTML;
  assert.match(html,/GeckoTerminal/);assert.match(html,/25.0000%/);assert.match(html,/-10.0000%/);
  assert.match(html,/读取时间.*行情观测时间/);assert.match(html,/未核对链上池子储备/);
  assert.doesNotMatch(html,/PARITY_PASS|交叉验证通过/);
  report.market={status:'UNAVAILABLE',independent_market:{status:'UNAVAILABLE',attempted:true,reason:'SECRET_PROVIDER_TEXT'},comparison:{status:'INCOMPLETE_EVIDENCE',metrics:{}}};
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:report}));
  assert.doesNotMatch(h.element('cluster-market').innerHTML,/25.0000%|SECRET_PROVIDER_TEXT/);
});

test('mismatched comparison identity masks metrics even when its status claims compared',()=>{
  const h=harness();const report=structuredClone(fixture);
  report.token_profile={status:'OK',is_initialized:true};
  report.market={status:'OK',chain:'solana',mint,main_pair:{pair_address:'11111111111111111111111111111112',base_address:mint,quote_address:'11111111111111111111111111111113'},independent_market:{status:'OK'},comparison:{status:'INDEXER_SNAPSHOTS_COMPARED',mint:'OTHER',pool_address:'OTHER',metrics:{price_usd:{status:'COMPARED',primary:'2',independent:'2.5',difference_pct_of_primary:'999.1234'}}}};
  vm.runInContext('renderClusterReport(__report)',Object.assign(h.context,{__report:report}));
  assert.match(h.element('cluster-market').innerHTML,/独立来源身份未核实/);
  assert.doesNotMatch(h.element('cluster-market').innerHTML,/999.1234/);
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

test('raw vault balances show actual batch slot and precision while prices remain unverified',()=>{
  const h=harness(),pool='POOL',quote='QUOTE';
  const r={...fixture,market:{status:'OK',source:'DEXSCREENER_API',mint,main_pair:{pair_address:pool,base_address:mint,quote_address:quote}},pool_vaults:{status:'VAULT_BALANCE_SNAPSHOT',mint,pool_address:pool,snapshot_slot:101,discovery_slot:100,raw_vault_quote_per_target:'2',target:{mint,vault:'A',authority:pool,raw:'100',decimals:6,quantity:'0.000100'},quote:{mint:quote,vault:'B',authority:pool,raw:'200',decimals:6,quantity:'0.000200'},flags:['<unsafe>']}};
  h.context.renderClusterReport(r);
  let html=h.element('cluster-market').innerHTML;
  assert.match(html,/finalized slot 101/);assert.match(html,/0.000100/);assert.match(html,/不作为市场价格/);
  assert.match(html,/美元价格、美元流动性、可执行报价与索引同快照对齐均未核实/);assert.doesNotMatch(html,/<unsafe>/);
  r.pool_vaults.pool_address='WRONG';h.context.renderClusterReport(r);html=h.element('cluster-market').innerHTML;
  assert.doesNotMatch(html,/0.000100|finalized slot 101/);assert.match(html,/证据不完整/);
});

test('unsupported raw pool never displays provider exception text or old balance rows',()=>{
  const h=harness();h.context.renderClusterReport({...fixture,pool_vaults:{status:'UNSUPPORTED',reason:'UNSUPPORTED_POOL_PROGRAM'}});
  assert.match(h.element('cluster-market').innerHTML,/未读取其他池子/);
  h.context.renderClusterReport({...fixture,pool_vaults:{status:'INCOMPLETE_EVIDENCE',reason:'SECRET_RAW_ERROR'}});
  assert.doesNotMatch(h.element('cluster-market').innerHTML,/SECRET_RAW_ERROR/);
});

function reserveReportForUi() {
  const pool='POOL',quote='QUOTE';
  return {...fixture,market:{status:'OK',source:'DEXSCREENER_API',mint,main_pair:{pair_address:pool,base_address:mint,quote_address:quote}},pool_vaults:{status:'VAULT_BALANCE_SNAPSHOT',mint,pool_address:pool,snapshot_slot:101,discovery_slot:100,raw_vault_quote_per_target:'2',target:{mint,vault:'A',authority:pool,raw:'100',decimals:0,quantity:'100'},quote:{mint:quote,vault:'B',authority:pool,raw:'200',decimals:0,quantity:'200'},flags:[],effective_reserves:{version:1,status:'DERIVED_PROTOCOL_RESERVES',formula:'PUMPSWAP_SIGNED_VQR_V1',protocol_base_mint:mint,protocol_quote_mint:quote,target_mint:mint,quote_mint:quote,base_decimals:0,quote_decimals:0,base_raw:'100',base_quantity:'100',quote_vault_raw:'200',quote_vault_quantity:'200',waiting_fees_raw:'15',waiting_fees_quantity:'15',virtual_quote_raw:'-15',real_quote_raw:'185',real_quote_quantity:'185',effective_quote_raw:'185',effective_quote_quantity:'185',boost_component_raw:'0',boost_component_quantity:'0',effective_quote_per_target:'1.85',documented_zero_defaults:[],deployed_binary_semantics:'UNVERIFIED'}}};
}

test('signed protocol reserve model is separate from raw balance and excludes waiting fees once',()=>{
  const h=harness(),report=reserveReportForUi();h.context.renderClusterReport(report);
  const html=h.element('cluster-market').innerHTML;
  assert.match(html,/cluster-pool-reserves/);assert.match(html,/有效储备 = 金库余额 \+ 有符号虚拟储备/);
  assert.match(html,/-15/);assert.match(html,/185/);assert.match(html,/1.85/);
  assert.match(html,/不再重复减去待提取费用/);assert.match(html,/美元价格、美元流动性、可执行报价与索引同快照对齐均未核实/);
  assert.match(html,/已部署程序二进制/);
});

test('legacy reports and inconsistent or unsupported reserve models never inherit a computed ratio',()=>{
  const h=harness(),report=reserveReportForUi();h.context.renderClusterReport(report);
  report.pool_vaults.effective_reserves.status='INCOMPLETE_EVIDENCE';report.pool_vaults.effective_reserves.reason='SECRET';
  h.context.renderClusterReport(report);assert.doesNotMatch(h.element('cluster-market').innerHTML,/1.85|SECRET/);
  delete report.pool_vaults.effective_reserves;h.context.renderClusterReport(report);
  assert.match(h.element('cluster-market').innerHTML,/此报告未计算协议储备/);assert.doesNotMatch(h.element('cluster-market').innerHTML,/1.85/);
  report.pool_vaults.effective_reserves=reserveReportForUi().pool_vaults.effective_reserves;
  report.pool_vaults.effective_reserves.protocol_quote_mint='WRONG';h.context.renderClusterReport(report);
  assert.doesNotMatch(h.element('cluster-market').innerHTML,/1.85|185/);
});

test('documented default zeros are identified and Token-2022 arithmetic does not display a ratio',()=>{
  const h=harness(),report=reserveReportForUi();report.pool_vaults.effective_reserves.documented_zero_defaults=['virtual_quote_reserves'];
  report.pool_vaults.effective_reserves.status='ARITHMETIC_ONLY';report.pool_vaults.effective_reserves.ratio_reason='TOKEN_ECONOMICS_UNVERIFIED';
  report.pool_vaults.effective_reserves.effective_quote_per_target='UNRESOLVED';h.context.renderClusterReport(report);
  const html=h.element('cluster-market').innerHTML;
  assert.match(html,/文档约定的零默认值/);assert.match(html,/Token-2022 或冻结状态/);assert.doesNotMatch(html,/1.85/);
});

test('reserve model rejects inconsistent arithmetic and preserves reversed protocol direction',()=>{
  const h=harness(),report=reserveReportForUi(),m=report.pool_vaults.effective_reserves;
  m.effective_quote_raw='170';h.context.renderClusterReport(report);assert.doesNotMatch(h.element('cluster-market').innerHTML,/1.85|185/);
  m.effective_quote_raw='185';m.protocol_base_mint='QUOTE';m.protocol_quote_mint=mint;
  m.base_raw='200';m.quote_vault_raw='100';m.waiting_fees_raw='10';m.virtual_quote_raw='-10';m.real_quote_raw='90';m.effective_quote_raw='90';m.boost_component_raw='0';m.effective_quote_per_target='2.2222222222';
  h.context.renderClusterReport(report);assert.match(h.element('cluster-market').innerHTML,/2.2222222222/);
});

function unitRatioReportForUi() {
  const r=reserveReportForUi(),pool=r.pool_vaults,m=r.pool_vaults.effective_reserves;
  pool.response_sha256='a'.repeat(64);pool.observed_at=103;
  r.market.independent_market={status:'OK',attempted:true,observed_at:101,source:'GECKOTERMINAL_PUBLIC_API',mint,quote_address:'QUOTE',pool_address:'POOL',target_orientation:'BASE',price_quote_units:'1.9',price_quote_units_field:'base_token_price_quote_token',response_sha256:'b'.repeat(64)};
  pool.market_comparison={version:1,status:'UNALIGNED_RATIO_COMPARISON',mint,quote_address:'QUOTE',pool_address:'POOL',model_quote_per_target:m.effective_quote_per_target,indexer_quote_per_target:'1.9',indexer_field:'base_token_price_quote_token',snapshot_slot:101,same_chain_snapshot:false,provider_asof:'UNVERIFIED',price_basis_alignment:'UNVERIFIED',chain_response_sha256:'a'.repeat(64),indexer_response_sha256:'b'.repeat(64),chain_result_received_at:103,indexer_result_received_at:101,retrieval_gap_seconds:2,difference_indexer_minus_model:'0.05',difference_pct_of_model:'2.7027'};
  return r;
}

test('pool and indexer ratio comparison preserves explicit units and unaligned timing',()=>{
  const h=harness();h.context.renderClusterReport(unitRatioReportForUi());const html=h.element('cluster-market').innerHTML;
  assert.match(html,/cluster-pool-ratio-comparison/);assert.match(html,/1.9/);assert.match(html,/0.05/);assert.match(html,/2.7027%/);
  assert.match(html,/QUOTE \/ 222222/);assert.match(html,/相同数值也不能证明同一行情快照/);
  assert.match(html,/读取结果可能来自缓存/);assert.match(html,/美元估值和可执行报价未核实/);
});

test('ratio comparison clears mismatched identities, forged alignment and legacy report values',()=>{
  const h=harness(),r=unitRatioReportForUi();h.context.renderClusterReport(r);
  r.pool_vaults.market_comparison.pool_address='WRONG';h.context.renderClusterReport(r);
  assert.doesNotMatch(h.element('cluster-market').innerHTML,/2.7027%/);
  r.pool_vaults.market_comparison=unitRatioReportForUi().pool_vaults.market_comparison;
  r.pool_vaults.market_comparison.same_chain_snapshot=true;h.context.renderClusterReport(r);
  assert.doesNotMatch(h.element('cluster-market').innerHTML,/2.7027%/);
  delete r.pool_vaults.market_comparison;h.context.renderClusterReport(r);
  assert.doesNotMatch(h.element('cluster-market').innerHTML,/cluster-pool-ratio-comparison|2.7027%/);
});

test('missing pair-denominated field never turns USD or native currency into a pool ratio',()=>{
  const h=harness(),r=unitRatioReportForUi();r.pool_vaults.market_comparison={status:'UNAVAILABLE',reason:'DIRECT_QUOTE_RATIO_UNAVAILABLE'};
  h.context.renderClusterReport(r);const html=h.element('cluster-market').innerHTML;
  assert.match(html,/直接币对报价字段缺失或无效/);assert.doesNotMatch(html,/2.7027%/);
});

function binaryHolderReportForUi() {
  const owner='11111111111111111111111111111112',account='11111111111111111111111111111113';
  return {...fixture,holder_rankings:{requested:true,status:'INCOMPLETE_EVIDENCE',snapshot_slot:100,response_sha256:'a'.repeat(64),owners:[],metrics:{},raw_balance_check:{version:1,status:'RECONCILED_NONZERO_BALANCE_MASS',mint,program_id:'TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA',full_positive_mass_reconciled:true,all_selected_accounts_decoded:true,independent_provider:false,roles_verified:false,enumeration_membership_independently_verified:false,enumeration_slot:100,snapshot_slot:101,enumeration_relation:'DIFFERENT_FINALIZED_SLOTS',enumeration_response_sha256:'a'.repeat(64),response_sha256:'b'.repeat(64),mint_supply_raw:'100',selected_total_raw:'100',decimals:0,selected_account_count:1,selected_accounts:[account],enumeration_account_count:1,accounts_not_selected:0,owner_top10_pct:'100.0000',records:[{token_account:account,mint,owner,raw:'100',status:'MATCH'}],owners:[{owner,raw:'100',observed_account_count:1,supply_pct:'100.0000'}]}}};
}

test('binary holder proof shows actual bank and unfiltered mass without independent-provider or role claim',()=>{
  const h=harness();h.context.renderClusterReport(binaryHolderReportForUi());const html=h.element('cluster-rankings').innerHTML;
  assert.match(html,/cluster-holder-binary/);assert.match(html,/同批非零余额已覆盖/);assert.match(html,/原始 Owner Top10/);
  assert.match(html,/100%/);assert.match(html,/100.*101/);assert.match(html,/同一 RPC/);assert.match(html,/独立提供方/);
});

test('Token-2022 percentages require the new TLV proof and a recognized extension list',()=>{
  const h=harness(),r=binaryHolderReportForUi(),c=r.holder_rankings.raw_balance_check;
  c.program_id='TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb';
  c.token_2022_mass_semantics='NO_WITHHELD_FEE_OR_CONFIDENTIAL_EXTENSION';
  c.token_2022_extension_types=[18];
  h.context.renderClusterReport(r);
  assert.doesNotMatch(h.element('cluster-rankings').innerHTML,/同批非零余额已覆盖|100%/);
  c.token_2022_tlv_version=1;
  h.context.renderClusterReport(r);
  assert.match(h.element('cluster-rankings').innerHTML,/同批非零余额已覆盖/);
  for(const fields of [[18,18],[32767],[{}],[1]]) {
    c.token_2022_extension_types=fields;
    h.context.renderClusterReport(r);
    assert.doesNotMatch(h.element('cluster-rankings').innerHTML,/同批非零余额已覆盖|100%/);
  }
});

test('archived inconclusive Pump response and finalized absence have distinct display',()=>{
  const h=harness(), report={launch_identity:{version:1,pump:{status:'NOT_PUMP_LAUNCH',reason:'BONDING_CURVE_ACCOUNT_ABSENT'}}};
  assert.match(h.context.renderLaunchIdentity(report),/发射台身份读取未完成/);
  report.launch_identity.pump.slot=777;
  report.launch_identity.pump.account_present=false;
  assert.match(h.context.renderLaunchIdentity(report),/该槽位未找到.*历史发射身份仍待核实/);
});

test('partial, malformed and legacy binary proofs cannot retain a precise mass percentage',()=>{
  const h=harness(),r=binaryHolderReportForUi();h.context.renderClusterReport(r);
  r.holder_rankings.raw_balance_check.selected_total_raw='99';h.context.renderClusterReport(r);
  assert.doesNotMatch(h.element('cluster-rankings').innerHTML,/同批非零余额已覆盖|100%/);
  r.holder_rankings.raw_balance_check.status='OBSERVED_SAMPLE_ONLY';r.holder_rankings.raw_balance_check.reason='TOKEN_2022_MASS_SEMANTICS_UNVERIFIED';h.context.renderClusterReport(r);
  assert.match(h.element('cluster-rankings').innerHTML,/Token-2022/);assert.doesNotMatch(h.element('cluster-rankings').innerHTML,/100%/);
  delete r.holder_rankings.raw_balance_check;h.context.renderClusterReport(r);
  assert.doesNotMatch(h.element('cluster-rankings').innerHTML,/cluster-holder-binary|100%/);
});

test('equal binary balances use ASCII address order consistently with the backend',()=>{
  const h=harness(),r=binaryHolderReportForUi(),c=r.holder_rankings.raw_balance_check;
  const addresses=['11111111111111111111111111111113','11111111111111111111111111111114'],owners=['1111111111111111111111111111111Z','1111111111111111111111111111111a'];
  c.selected_accounts=addresses;c.selected_account_count=2;c.records=addresses.map((token_account,i)=>({token_account,mint,owner:owners[i],raw:'50',status:'MATCH'}));
  c.owners=owners.map(owner=>({owner,raw:'50',observed_account_count:1,supply_pct:'50.0000'}));
  h.context.renderClusterReport(r);assert.match(h.element('cluster-rankings').innerHTML,/同批非零余额已覆盖/);
});

function selectedVaultReportForUi() {
  const r=binaryHolderReportForUi(),h=r.holder_rankings.raw_balance_check;
  const authority=h.owners[0].owner,vault=h.records[0].token_account;
  h.records[0].raw='60';h.records.push({token_account:'11111111111111111111111111111114',mint,owner:authority,raw:'40',status:'MATCH'});
  h.selected_accounts.push(h.records[1].token_account);h.selected_account_count=2;
  h.owners[0].observed_account_count=2;
  r.pool_vaults={status:'VAULT_BALANCE_SNAPSHOT',source:'SOLANA_FINALIZED_RAW_ACCOUNTS',pool_program:'pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA',mint,pool_address:authority,snapshot_slot:101,response_sha256:'c'.repeat(64),target:{mint,vault,authority,raw:'60',decimals:0,token_program:'TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA',mint_supply_raw:'100'}};
  r.pool_holder_roles={version:1,pool_program:'pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA',status:'SELECTED_VAULT_BOUND',metric_status:'SINGLE_VAULT_DEDUCTION_ONLY',mint,pool_address:authority,vault_address:vault,authority,
    pool_slot:101,holder_slot:101,pool_response_sha256:'c'.repeat(64),holder_response_sha256:'b'.repeat(64),vault_raw:'60',mint_supply_raw:'100',remaining_raw:'40',pool_owner_raw_before:'100',pool_owner_raw_after:'40',top10_raw_after:'40',top10_pct_of_mint_supply:'40.0000',top10_pct_of_remaining:'100.0000',owners_after:[{owner:authority,raw:'40'}],independent_provider:false,all_special_roles_normalized:false};
  return r;
}

test('selected target-vault deduction keeps auxiliary balances and labels both denominators',()=>{
  const h=harness();h.context.renderClusterReport(selectedVaultReportForUi());const html=h.element('cluster-rankings').innerHTML;
  assert.match(html,/cluster-pool-holder-roles/);assert.match(html,/仅扣所选池目标币金库/);
  assert.match(html,/占全部 Mint 供给/);assert.match(html,/占扣除后剩余余额/);assert.match(html,/40%/);assert.match(html,/100%/);
  assert.match(html,/同一 Owner 的其他余额仍保留/);assert.match(html,/全部 LP/);
});

test('different slot and malformed role proofs cannot retain deduction percentages',()=>{
  const h=harness(),r=selectedVaultReportForUi();h.context.renderClusterReport(r);
  r.pool_holder_roles.holder_slot=102;h.context.renderClusterReport(r);
  assert.doesNotMatch(h.element('cluster-rankings').innerHTML,/占全部 Mint 供给/);
  r.pool_holder_roles.status='OBSERVED_AT_DIFFERENT_SLOTS';h.context.renderClusterReport(r);
  assert.match(h.element('cluster-rankings').innerHTML,/slot 尚未对齐/);
  delete r.pool_holder_roles;h.context.renderClusterReport(r);
  assert.doesNotMatch(h.element('cluster-rankings').innerHTML,/cluster-pool-holder-roles/);
});

test('known selected-vault identity stays visible when whole-holder mass is incomplete',()=>{
  const h=harness(),r=selectedVaultReportForUi();r.holder_rankings.raw_balance_check.status='OBSERVED_SAMPLE_ONLY';
  r.holder_rankings.raw_balance_check.full_positive_mass_reconciled=false;r.pool_holder_roles.metric_status='UNRESOLVED';
  h.context.renderClusterReport(r);const html=h.element('cluster-rankings').innerHTML;
  assert.match(html,/所选池目标币金库身份已核对/);assert.match(html,/未计算扣除比例/);
  assert.doesNotMatch(html,/占全部 Mint 供给/);
});

function specialRoleReportForUi() {
  const r=selectedVaultReportForUi(),c=r.holder_rankings.raw_balance_check,p=r.pool_vaults;
  const records=c.records.map((row,i)=>({token_account:row.token_account,owner:row.owner,raw:row.raw,role:i?'UNKNOWN':'PROTOCOL_VAULT',classification:i?'UNVERIFIED':'CHAIN_ACCOUNT_ROLE',pools:i?[]:[p.pool_address]}));
  const metric={status:'EXACT_KNOWN_EXCLUSION_ARITHMETIC',deducted_raw:'60',remaining_raw:'40',top10_raw:'40',unknown_role_raw:'40',registry_attributed_raw:'0',top10_pct_of_mint_supply:'40.0000',top10_pct_of_remaining:'100.0000',global_exhaustive_top10:'UNRESOLVED',owners:[{owner:c.owners[0].owner,raw:'40'}]};
  r.special_address_roles={version:1,mint,snapshot_slot:101,all_special_roles_normalized:false,pools:[{pool_address:p.pool_address,status:'POOL_IDENTITY_BOUND',snapshot_slot:101,decoded:{protocol:'PUMPSWAP',authority:p.pool_address,base_mint:mint,base_vault:p.target.vault}}],balance_check:c,rankings:{version:1,mint,holder_snapshot_slot:101,holder_response_sha256:c.response_sha256,all_special_roles_normalized:false,independent_provider:false,conflicts:[],records,metrics:{known_ex_lp:structuredClone(metric),known_ex_special:structuredClone(metric)}}};return r;
}

test('multi-pool known-exclusion arithmetic retains unknown balance and both denominators',()=>{
  const h=harness(),r=specialRoleReportForUi();h.context.renderClusterReport(r);const html=h.element('cluster-rankings').innerHTML;
  assert.match(html,/cluster-special-roles/);assert.match(html,/已知排除口径已复算/);assert.match(html,/未知角色余额/);assert.match(html,/40%/);assert.match(html,/覆盖范围有限/);
});

test('multi-pool forged mass, deduction, slot or exhaustive flag cannot retain exact filtered ranks',()=>{
  for(const bad of ['mass','metric','slot','exhaustive','duplicate','authority']) {
    const h=harness(),r=specialRoleReportForUi(),a=r.special_address_roles;
    if(bad==='mass')a.balance_check.selected_total_raw='99';
    if(bad==='metric')a.rankings.metrics.known_ex_special.deducted_raw='61';
    if(bad==='slot')a.pools[0].snapshot_slot=102;
    if(bad==='exhaustive')a.rankings.all_special_roles_normalized=true;
    if(bad==='duplicate')a.rankings.records[1]=a.rankings.records[0];
    if(bad==='authority')a.pools[0].decoded.authority='bad';
    h.context.renderClusterReport(r);const html=h.element('cluster-rankings').innerHTML;
    assert.doesNotMatch(html,/已知排除口径已复算/);assert.match(html,/未展示精确排除后比例/);
  }
});

test('loading legacy report clears the multi-pool evidence panel',()=>{
  const h=harness();h.context.renderClusterReport(specialRoleReportForUi());
  h.context.renderClusterReport(fixture);assert.doesNotMatch(h.element('cluster-rankings').innerHTML,/cluster-special-roles/);
});


test('Owner-derived pool discovery is visible without implying a complete reverse index',()=>{
  const h=harness(),r=specialRoleReportForUi(),a=r.special_address_roles;
  a.owner_pool_hints_available=1;a.rejected_owner_pool_hints=2;a.pools[0].candidate_sources=['HOLDER_OWNER_ACCOUNT'];
  h.context.renderClusterReport(r);const html=h.element('cluster-rankings').innerHTML;
  assert.match(html,/已读 Owner 账户/);assert.match(html,/有效 Owner 池线索 1/);assert.match(html,/拒绝的 Owner 线索 2/);
  assert.match(html,/合并池候选 1 个/);assert.match(html,/已知排除口径已复算/);
});

test('unknown pool candidate source never echoes arbitrary provider text',()=>{
  const h=harness(),r=specialRoleReportForUi();r.special_address_roles.pools[0].candidate_sources=['https://private.invalid/SECRET'];
  h.context.renderClusterReport(r);const html=h.element('cluster-rankings').innerHTML;
  assert.match(html,/未核实来源/);assert.doesNotMatch(html,/private.invalid|SECRET/);
});

test('shared authority filtered program discovery shows bounded query coverage and safe source label',()=>{
  const h=harness(),r=specialRoleReportForUi(),a=r.special_address_roles;
  a.pools[0].candidate_sources=['MINT_FILTERED_PROGRAM_QUERY'];
  a.program_pool_discovery={version:1,logical_queries:2,attempts:[{program:'CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C',mint_side:'BASE',status:'OBSERVED_QUERY_RESULT',matching_rows:2,eligible_rows:1,snapshot_slot:101},{program:'CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C',mint_side:'QUOTE',status:'UNAVAILABLE',reason:'https://private.invalid/SECRET'}]};
  h.context.renderClusterReport(r);const html=h.element('cluster-rankings').innerHTML;
  assert.match(html,/Mint 过滤程序查询/);assert.match(html,/本轮 2 个过滤查询/);assert.match(html,/最多4个/);assert.match(html,/256 KiB/);assert.match(html,/来源仍有缺口/);assert.doesNotMatch(html,/private.invalid|SECRET/);
});

test('legacy role report does not invent a program-query count',()=>{
  const h=harness();h.context.renderClusterReport(specialRoleReportForUi());
  assert.doesNotMatch(h.element('cluster-rankings').innerHTML,/本轮 0 个过滤查询/);
});

function holderOnlyReportForUi() {
  const r=specialRoleReportForUi(),a=r.special_address_roles,c=a.balance_check;
  delete r.pool_vaults;delete r.pool_holder_roles;
  a.audit_path='HOLDER_ONLY_NO_BOUND_POOL';a.pools=[];
  const row=a.rankings.records[0];Object.assign(row,{role:'LOCK',classification:'ATTRIBUTION_CLAIM',basis:'DATED_REGISTRY_ATTRIBUTION',scope:'TOKEN_ACCOUNT',valid_from_slot:100,valid_until_slot:102,label_version:'QA1',evidence_url:'https://synthetic.example/lock',evidence_sha256:'a'.repeat(64)});delete row.pools;
  a.rankings.metrics.known_ex_special.registry_attributed_raw='60';
  a.rankings.metrics.known_ex_lp={...a.rankings.metrics.known_ex_lp,deducted_raw:'0',remaining_raw:'100',top10_raw:'100',top10_pct_of_mint_supply:'100.0000',top10_pct_of_remaining:'100.0000',registry_attributed_raw:'60',owners:[{owner:c.owners[0].owner,raw:'100'}]};
  return r;
}

test('holder-only report separates zero known LP from scoped attribution and auxiliary balance',()=>{
  const h=harness(),r=holderOnlyReportForUi();h.context.renderClusterReport(r);const html=h.element('cluster-rankings').innerHTML;
  assert.match(html,/本轮未核实池身份/);assert.match(html,/不能证明没有池/);
  assert.match(html,/已知排除口径已复算/);assert.match(html,/带日期的归属声明/);
  assert.match(html,/仅此 token 账户/);assert.match(html,/slot 100 至 102/);assert.match(html,/版本 QA1/);
  assert.match(html,/40%/);assert.doesNotMatch(html,/同批链上角色/);
});

for(const bad of ['expired','tampered_mass','tampered_metric']) test('holder-only '+bad+' withholds exact exclusion arithmetic',()=>{
  const h=harness(),r=holderOnlyReportForUi(),a=r.special_address_roles;
  if(bad==='expired')a.rankings.records[0].valid_until_slot=100;
  if(bad==='tampered_mass')a.balance_check.full_positive_mass_reconciled=false;
  if(bad==='tampered_metric')a.rankings.metrics.known_ex_special.deducted_raw='59';
  h.context.renderClusterReport(r);const html=h.element('cluster-rankings').innerHTML;
  assert.match(html,/未展示精确排除后比例/);assert.doesNotMatch(html,/已知排除口径已复算/);
});

function attachCoverageForUi(report) {
  const a=report.special_address_roles,c=a.balance_check;
  a.rankings.role_coverage={version:1,status:'EXACT_OBSERVED_ROLE_PARTITION',scope:'PER_TOKEN_ACCOUNT_EVIDENCE_NOT_WHOLE_OWNER_IDENTITY',holder_snapshot_slot:c.snapshot_slot,holder_response_sha256:c.response_sha256,all_special_roles_normalized:false,observed_account_count:2,observed_raw:'100',chain_role_raw:'60',attribution_claim_raw:'0',unknown_role_raw:'40',unknown_positive_account_count:1,unknown_nonzero_owner_count:1,unknown_pct_of_mint_supply:'40.0000',owners:[{owner:c.owners[0].owner,raw:'100',account_count:2,chain_role_raw:'60',attribution_claim_raw:'0',unknown_role_raw:'40',chain_roles:['PROTOCOL_VAULT'],claimed_roles:[],mixed_evidence:true}]};
  return report;
}

test('coverage exposes same Owner mixed balances and unknown priority without whole Owner identity',()=>{
  const h=harness(),r=attachCoverageForUi(specialRoleReportForUi());h.context.renderClusterReport(r);
  const html=h.element('cluster-rankings').innerHTML;
  assert.match(html,/身份覆盖分解/);assert.match(html,/未知余额占 Mint 供给 40%/);
  assert.match(html,/1 个正余额账户 \/ 1 个 Owner/);assert.match(html,/混合证据，只按账户归类/);
  assert.match(html,/待核查 Owner/);assert.match(html,/未核实账户不能标为普通用户/);
});

for(const bad of ['amount','owner','scope']) test('tampered role coverage '+bad+' withholds only unsupported coverage claim',()=>{
  const h=harness(),r=attachCoverageForUi(specialRoleReportForUi()),c=r.special_address_roles.rankings.role_coverage;
  if(bad==='amount')c.unknown_role_raw='39';
  if(bad==='owner')c.owners[0].unknown_role_raw='39';
  if(bad==='scope')c.scope='ALL_OWNER_IDENTITIES_VERIFIED';
  h.context.renderClusterReport(r);const html=h.element('cluster-rankings').innerHTML;
  assert.match(html,/覆盖分解未通过同批余额核对/);assert.doesNotMatch(html,/未知余额占 Mint 供给/);
  assert.match(html,/已知排除口径已复算/);
});

test('legacy report without coverage cannot invent an unknown count or coverage fraction',()=>{
  const h=harness();h.context.renderClusterReport(specialRoleReportForUi());
  assert.doesNotMatch(h.element('cluster-rankings').innerHTML,/cluster-role-coverage|未知余额占 Mint 供给/);
});

test('source account and legacy identity labels remain unverified outside the account audit',()=>{
  const h=harness();
  assert.match(h.context.holderRole({role:'ORDINARY'}),/账户结构标签，归属未核实/);
  assert.doesNotMatch(h.context.holderRole({role:'ORDINARY'}),/普通地址/);
  assert.match(h.context.holderRole({role:'LP'}),/来源标签：LP（身份待核对）/);
  assert.match(h.context.holderRole({role:'UNRECOGNIZED_PRIVATE_VALUE'}),/身份未核实/);
  assert.doesNotMatch(h.context.holderRole({role:'UNRECOGNIZED_PRIVATE_VALUE'}),/UNRECOGNIZED_PRIVATE_VALUE/);
});

test('uncollected completeness domains never label capability paths as used sources',()=>{
  const h=harness();
  h.context.renderClusterReport({...fixture,analysis_completeness:{version:1,
    status:'INCOMPLETE_EVIDENCE',requirements:['market','independent_sources','narrative']
      .map(id=>({id,status:'NOT_COLLECTED'}))}});
  const html=h.element('cluster-completeness').innerHTML;
  assert.equal((html.match(/已用来源：无（尚未采集）/g)||[]).length,2);
  assert.doesNotMatch(html,/已用来源：市场参考|已用来源：同池索引来源|已用来源：有界发射台/);
  assert.match(html,/全局持有人余额排名/,'unrecorded required domains stay visible');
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

function retainedHistoryReport() {
  const report=structuredClone(fixture);
  report.historical_account_evidence=[{owner:mint,account:mint,mint,slot:100,signature:'proof',response_sha256:'a'.repeat(64),
    balance_phase:'pre',raw:'1',decimals:0,closure_at_transaction_end:'CONFIRMED_CLOSED_AT_TRANSACTION_END'}];
  report.coverage={...report.coverage,historical_account_retention:{version:1,mode:'OLDEST_VALID_PER_OWNER_ACCOUNT_PHASE_CLOSURE_STATUS',raw_valid_observations:5,retained_observations:1,compacted_observations:4,limit_rejected_observations:0,represented_owner_accounts:1,max_observations:200,complete_history:false}};
  return report;
}

test('historical representative coverage explains compression without implying full history or current closure',()=>{
  const h=harness();h.context.renderClusterReport(retainedHistoryReport());const html=h.element('cluster-coverage').innerHTML;
  assert.match(html,/有效来源观察 5 条，保留 1 条代表证据，覆盖 1 个 Owner／账户身份/);
  assert.match(html,/压缩 4 条/);assert.match(html,/不等于完整账户历史或真实首买/);
  assert.match(html,/该交易结束时关闭/);assert.match(html,/不能证明当前仍关闭/);
});

for(const change of ['sum','complete','cap','count','hash','mint','duplicate_group','post_closed','negative_raw','uint64_overflow','unicode_raw','fractional_decimals','excess_decimals','report_decimals']) test('invalid historical retention metadata is not presented as verified coverage '+change,()=>{
  const report=retainedHistoryReport(),c=report.coverage.historical_account_retention;
  const row=report.historical_account_evidence[0];
  if(change==='sum') c.raw_valid_observations=99;
  if(change==='complete') c.complete_history=true;
  if(change==='cap') c.max_observations=201;
  if(change==='count') c.represented_owner_accounts=2;
  if(change==='hash') report.historical_account_evidence[0].response_sha256='bad';
  if(change==='mint') report.historical_account_evidence[0].mint='wrong';
  if(change==='duplicate_group') {report.historical_account_evidence.push({...report.historical_account_evidence[0],signature:'other'});c.retained_observations=2;c.compacted_observations=3;}
  if(change==='post_closed') row.balance_phase='post';
  if(change==='negative_raw') row.raw='-1';
  if(change==='uint64_overflow') row.raw='18446744073709551616';
  if(change==='unicode_raw') row.raw='１';
  if(change==='fractional_decimals') row.decimals=0.5;
  if(change==='excess_decimals') row.decimals=999;
  if(change==='report_decimals') report.decimals=6;
  const h=harness();h.context.renderClusterReport(report);const html=h.element('cluster-coverage').innerHTML;
  assert.match(html,/历史证据保留摘要未通过核对/);assert.doesNotMatch(html,/有效来源观察 5 条/);
  if(change==='post_closed') assert.doesNotMatch(html,/<td>该交易结束时关闭<\/td>/);
});

test('historical retention accepts backend-valid uint64 boundaries and leading zeroes',()=>{
  for(const raw of ['0','0001','18446744073709551615']) {
    const report=retainedHistoryReport();report.decimals=255;
    Object.assign(report.historical_account_evidence[0],{raw,decimals:255});
    const h=harness();h.context.renderClusterReport(report);
    assert.match(h.element('cluster-coverage').innerHTML,/有效来源观察 5 条/);
  }
});

test('legacy history does not acquire fabricated retention counts',()=>{
  const report=retainedHistoryReport();delete report.coverage.historical_account_retention;
  const h=harness();h.context.renderClusterReport(report);const html=h.element('cluster-coverage').innerHTML;
  assert.match(html,/此历史报告未记录代表证据保留策略/);assert.doesNotMatch(html,/有效来源观察 5 条/);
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
    h.element('cluster-reports').value=report.ca_job_id;
    await h.element('cluster-read-report').listeners.get('click')();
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


test('Top20 context conflict visibly withholds a trusted ratio',()=>{
  const h=harness(),report=structuredClone(fixture);
  report.coverage.gaps=['TOP_ACCOUNT_CONTEXT_CONFLICT'];
  report.coverage.snapshot_consistent=false;
  h.context.renderClusterReport(report);
  assert.match(h.element('cluster-coverage').innerHTML,/Top20 账户身份、精度或同 slot 金额未通过核对；相关精确比例已撤下/);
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

test('holder rankings describe a supply bracket without claiming a same-slot snapshot',()=>{
  const h=harness();
  h.context.renderHolderRankings({holder_rankings:{requested:true,status:'COMPLETE_SNAPSHOT',
    snapshot_slot:20,supply_slot:10,supply_bracket:{before_slot:10,after_slot:30,mint_authority_slot:9,method:'NO_MINT_AUTHORITY_MONOTONIC_SUPPLY_BRACKET'},
    metrics:{GLOBAL_OWNER_TOP10_PCT:'58.9540'},owners:[]}});
  const html=h.element('cluster-rankings').innerHTML;
  assert.match(html,/跨 slot 供给夹逼/);
  assert.match(html,/权限 slot 9/);
  assert.match(html,/前 10.*账户 20.*后 30/);
  assert.doesNotMatch(html,/账户余额总和与同 slot 供给已核对/);
  assert.match(html,/58.954%/);
});

test('holder rankings only use same-slot wording for recorded equal slots',()=>{
  const h=harness();
  for(const slots of [{snapshot_slot:20,supply_slot:10},{snapshot_slot:null,supply_slot:null},
    {snapshot_slot:20,supply_slot:10,supply_bracket:{before_slot:10,after_slot:15,mint_authority_slot:9,method:'NO_MINT_AUTHORITY_MONOTONIC_SUPPLY_BRACKET'}},
    {snapshot_slot:20,supply_slot:10,supply_bracket:{before_slot:10,after_slot:30,method:'NO_MINT_AUTHORITY_MONOTONIC_SUPPLY_BRACKET'}},
    {snapshot_slot:20,supply_slot:10,supply_bracket:{before_slot:10,after_slot:30,mint_authority_slot:11,method:'NO_MINT_AUTHORITY_MONOTONIC_SUPPLY_BRACKET'}}]) {
    h.context.renderHolderRankings({holder_rankings:{requested:true,status:'COMPLETE_SNAPSHOT',...slots,metrics:{GLOBAL_OWNER_TOP10_PCT:'58.9540'},owners:[]}});
    assert.doesNotMatch(h.element('cluster-rankings').innerHTML,/账户余额总和与同 slot 供给已核对/);
    assert.match(h.element('cluster-rankings').innerHTML,/slot 关系未记录或未核实/);
    assert.doesNotMatch(h.element('cluster-rankings').innerHTML,/58.954%/);
  }
  h.context.renderHolderRankings({holder_rankings:{requested:true,status:'COMPLETE_SNAPSHOT',snapshot_slot:20,supply_slot:20,metrics:{},owners:[]}});
  assert.match(h.element('cluster-rankings').innerHTML,/账户余额总和与同 slot 供给已核对/);
});

test('Pump complete flag does not claim a verified migration',()=>{
  const h=harness();
  const html=h.context.renderLaunchIdentity({launch_identity:{version:1,pump:{status:'VERIFIED_CHAIN_STATE',complete:true}}});
  assert.match(html,/曲线完成标记为真/);
  assert.match(html,/迁移状态尚未核实/);
  assert.doesNotMatch(html,/已完成并迁移/);
});

test('classification gaps show deduplicated contexts without calling observations RPC failures',()=>{
  const h=harness(),r=structuredClone(fixture);
  r.transaction_errors=[{error:'CLASSIFICATION_UNRESOLVED'}];
  r.coverage.holder_classification_gaps={version:1,observation_records:298,unique_owner_signatures:271,
    unique_signatures:265,affected_owners:5,unscoped_records:0,reason_counts:{WALLET_NOT_SIGNER_AUTHORITY_UNPROVEN:223,AMBIGUOUS_USER_EXCHANGE_ASSETS:29,WALLET_NOT_REFERENCED:15,INSUFFICIENT_MARKET_EXCHANGE_EVIDENCE:4}};
  h.context.renderClusterReport(r);
  const html=h.element('cluster-coverage').innerHTML;
  assert.match(html,/298 条观察记录/);assert.match(html,/271 个 Owner／签名组合/);assert.match(html,/265 个不同签名/);
  assert.match(html,/5 个 Owner/);assert.match(html,/Owner 未出现在消息键中/);
  assert.doesNotMatch(html,/笔历史交易读取\/解析失败/);
});

test('invalid classification coverage cannot fabricate complete or zero-gap counts',()=>{
  const h=harness();
  const html=h.context.renderHolderClassificationGaps({coverage:{holder_classification_gaps:{version:1,
    observation_records:2,unique_owner_signatures:3,unique_signatures:1,affected_owners:1,unscoped_records:0,
    reason_counts:{'https://private.invalid/SECRET':3}}}});
  assert.match(html,/统计尚未核实/);assert.doesNotMatch(html,/SECRET|3 个/);
  assert.equal(h.context.renderHolderClassificationGaps(fixture),'');
});

test('independent failure separates the stopping budget from a safe last source code',()=>{
  const h=harness();
  let html=h.context.renderIndependentCheck({independent_balance_check:{version:1,status:'UNAVAILABLE',
    reason:'RPC_JOB_WIRE_BUDGET_EXHAUSTED',last_source_error:'HTTP_403'}});
  assert.match(html,/RPC_JOB_WIRE_BUDGET_EXHAUSTED/);assert.match(html,/最后来源错误：HTTP_403/);
  html=h.context.renderIndependentCheck({independent_balance_check:{version:1,status:'UNAVAILABLE',
    reason:'RPC_JOB_WIRE_BUDGET_EXHAUSTED',last_source_error:'https://private.invalid/SECRET'}});
  assert.doesNotMatch(html,/SECRET/);
});

test('owner coverage renders every selected current account and its actual count',()=>{
  const h=harness();
  const accounts=Array.from({length:7},(_,i)=>String(i+1)+mint);
  const html=h.context.renderOwnerAccountHistory({owner_account_history:[{
    owner:mint,current_accounts_observed:7,accounts_selected:accounts,accounts_with_windows:accounts,
    accounts_not_selected:0,account_selection_complete:true,account_source_status:'VERIFIED_CURRENT_MINT_ACCOUNTS',
    selection_stop_reason:'ALL_OBSERVED_SELECTED',
  }]});
  assert.match(html,/7 \/ 7 \/ 7/);
  assert.ok(html.includes(encodeURIComponent(accounts[6])));
});

test('a long source-end query exposes its read interval without claiming all data fresh at completion',()=>{
  const h=harness();
  h.context.renderClusterCompleteness({...fixture,collection_checkpoint:{version:1,source_epoch_started_at:1700000000,last_source_read_at:1700003600}});
  assert.match(h.element('cluster-completeness').innerHTML,/本轮读取区间/);
  assert.match(h.element('cluster-completeness').innerHTML,/任务结束不代表全部数据已刷新到结束时点/);
  h.context.renderClusterCompleteness({...fixture,collection_checkpoint:{version:1,source_epoch_started_at:1700003600,last_source_read_at:1700000000}});
  assert.doesNotMatch(h.element('cluster-completeness').innerHTML,/本轮读取区间/);
});


test('CA history refinements and batching are explained without quote valuation or full-history claims',()=>{
  const h=harness();
  const report=structuredClone(fixture);
  report.coverage.holder_classification_resolutions=[{owner:mint,mint,signature:'s1',reason:'PASSIVE_TOKEN_OWNER_RECEIPT',raw_transaction_sha256:'a'.repeat(64)},
    {owner:mint,mint,signature:'s2',reason:'TARGET_MINT_TWO_TOKEN_EXCHANGE',raw_transaction_sha256:'b'.repeat(64)}];
  report.coverage.transaction_batch_transport={http_batch_attempts:2,transaction_subrequests:8,fallbacks:0};
  h.context.renderClusterReport(report);
  const html=h.element('cluster-coverage').innerHTML;
  assert.match(html,/代币 Owner 的被动转入 1 条/);
  assert.match(html,/目标币与另一代币的交换 1 条/);
  assert.match(html,/减少网络往返，不减少历史范围/);
  assert.match(html,/不作为精确买入成本/);
  report.coverage.holder_classification_resolutions[0].reason='<img src=x onerror=alert(1)>';
  h.context.renderClusterReport(report);
  assert.match(h.element('cluster-coverage').innerHTML,/补充分类记录尚未核实/);
  assert.doesNotMatch(h.element('cluster-coverage').innerHTML,/<img/);
});

test('nonstandard token exchange first-buy amount is explicitly a net boundary observation',()=>{
  const h=harness();
  const html=h.context.acquisitionCell({first_acquisition:{status:'CONFIRMED_ACCOUNT_COMPLETE',quote_quantity:'12',quote_asset:mint,
    quote_amount_semantics:'NET_WALLET_PAIR_NOT_EXACT_FINAL_TARGET_COST'}});
  assert.match(html,/账户净交换量/);assert.match(html,/不等于精确买入成本/);
});


test('the first view shows a sourced story independently of exact CA recognition',()=>{
  const h=harness(), report=storyReport();
  report.narrative.origin={version:1,recognition:{status:'NO_VERIFIABLE_CLAIM',mint}};
  h.context.renderClusterPreview({mint,query_scope:'overview',status:'RUNNING',preview:{
    narrative:report.narrative, token_status:'OK', market_status:'OK', market_cap_usd:123456,
  }});
  const view=h.element('cluster-preview').innerHTML;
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
  const fullId='cccccccccccccccccccccccccccccccc';
  const posts=[];
  const h=harness({responseFor:async(url,options)=>{
    if (options.method==='POST') {
      const body=JSON.parse(options.body);posts.push(body);
      const binding=body.scope==='wallet' ? {focus_owner:owner,base_job_id:jobId} : {base_job_id:jobId};
      return {ok:true,status:202,json:async()=>({mint,job_id:body.scope==='wallet'?secondJob:fullId,query_scope:body.scope,...binding})};
    }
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
  await click({target:{closest:()=>({dataset:{clusterOwner:owner}})}});
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(posts,[{mint,preset:'standard',scope:'wallet',owner,base_job_id:jobId}]);
  assert.equal(h.element('cluster-wallet-panel').hidden,false);
  assert.match(h.element('cluster-wallet-detail').innerHTML,/1\.91/);
  assert.equal(h.element('cluster-summary').innerHTML,summary);
  await h.element('cluster-full-query').listeners.get('click')();
  assert.deepEqual(posts[1],{mint,preset:'standard',scope:'full',base_job_id:jobId});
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
  assert.match(html,/1\.23456789 SOL 钱包净支出/);
  assert.match(html,/9007199\.254740993 WSOL 可核对支付/);
  assert.match(html,/2\.500001 USDC 钱包净交换量/);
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

test('full report defers funding to wallet details and legacy observations remain readable',()=>{
  const h=harness(),owner='3'.repeat(32),source='4'.repeat(32);
  const holders=[{rank:1,owner,deep_scanned:true,funding:{source,sol:'1.25'}}];
  const report={...fixture,query_scope:'full',ca_job_id:jobId,holders,
    coverage:{...fixture.coverage,funding_scope:'SELECTED_WALLET_ONLY',history_scan_mode:'SOURCE_END'}};
  h.context.renderClusterReport(report);
  assert.match(h.element('cluster-holders').innerHTML,/在钱包明细核对/);
  assert.match(h.element('cluster-holders').innerHTML,/查询钱包明细/);
  assert.doesNotMatch(h.element('cluster-holders').innerHTML,/1\.25 SOL/);
  assert.match(h.element('cluster-coverage').innerHTML,/按选中钱包核对本币买入交易/);
  assert.doesNotMatch(h.element('cluster-coverage').innerHTML,/初查每页资金历史数/);
  assert.match(h.element('cluster-completeness').innerHTML,/目标币账户历史按来源分页结束采集/);

  h.context.renderClusterReport({...report,coverage:fixture.coverage});
  assert.match(h.element('cluster-holders').innerHTML,/1\.25 SOL/);
  assert.match(h.element('cluster-coverage').innerHTML,/初查每页资金历史数/);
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
  assert.match(h.element('frank-buy-rows').innerHTML,/\$1\.2E-8/);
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

function buyUsdTestResult(rows,next_cursor=null,usd_pending=false) {
  return {ok:true,json:async()=>({status:'LOCAL_EVIDENCE_ONLY',rows,next_cursor,usd_pending})};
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
    buyUsdTestResult([first],'next',true),
    buyUsdTestResult([second],null,true),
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
  assert.match(firstRow.cells[0].innerHTML,/≈\$55\.00/);
  assert.match(firstRow.cells[1].innerHTML,/≈\$5\.5</);
  assert.equal(secondRow.cells[0].innerHTML,'');
  await timers.shift()();
  assert.match(secondRow.cells[0].innerHTML,/≈\$28\.00/);
  assert.match(secondRow.cells[1].innerHTML,/≈\$1\.4</);
  assert.deepEqual(queries,[
    '/api/frank-buys?days=7','/api/frank-buys?days=7&cursor=next',
    '/api/frank-buys?days=7','/api/frank-buys?days=7&cursor=next',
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

test('Frank USD same-second market conversions are visibly approximate and not exact fills',()=>{
  const h=harness(), row={mint,signature:mint,at:1792683606,spent_usd:null,entry_price_usd:null,
    estimated_spent_usd:'0.4935',estimated_entry_price_usd:'0.24675',
    usd_estimate_basis:'PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND'};
  const rendered=h.context.frankBuyRow(row);
  assert.equal((rendered.match(/并非美元实付/g)||[]).length,2);
  assert.ok(rendered.includes('≈$0.49') && rendered.includes('≈$0.25'));
  assert.match(h.context.frankBuyRow({...row,spent_usd:'0.30'}),/data-buy-usd>\$0\.30<\/span>/);
  assert.doesNotMatch(h.context.frankBuyRow({...row,usd_estimate_basis:'UNKNOWN'}),/≈/);
  assert.doesNotMatch(h.context.frankBuyRow({...row,estimated_spent_usd:'<script>'}),/<script>/);
});

test('CA and buy unit prices round to two significant digits end to end',async()=>{
  const h=harness(),pool='11111111111111111111111111111112',peer='11111111111111111111111111111113';
  const at=1792683600;
  const reference='0.008319757381390525';
  const tiny='0.000000012345';
  const large='1245.6379321';
  const volume='123.456789';
  h.element('cluster-mint').value=mint;
  h.context.renderClusterPreview({mint,query_scope:'overview',status:'RUNNING',preview:{
    token_status:'OK',market_bound:true,price_usd:reference,
  }});
  assert.match(h.element('cluster-preview').innerHTML,/\$0\.0083</);

  const row=h.context.frankBuyRow({mint,signature:mint,at,entry_price_usd:large,spent_usd:'19.315'});
  assert.match(row,/data-buy-usd>\$19\.32</);
  assert.match(row,/data-buy-usd>\$1,200</);
  assert.doesNotMatch(row,/1245\.6379321/);
  assert.match(h.context.frankBuyRow({mint,signature:mint,at,entry_price_usd:'1.349999999999999999'}),/data-buy-usd>\$1\.3</);
  assert.match(h.context.frankBuyRow({mint,signature:mint,at,entry_price_usd:'1.350000000000000001'}),/data-buy-usd>\$1\.4</);

  const report={...fixture,ca_job_id:jobId,query_scope:'overview',
    token_profile:{status:'OK',is_initialized:true},
    market:{status:'OK',chain:'solana',mint,price_usd:reference,
      main_pair:{pair_address:pool,base_address:mint,quote_address:peer}}};
  h.context.renderClusterReport(report);
  const visible=['cluster-summary','cluster-conclusion','cluster-market'].map(id=>h.element(id).innerHTML).join('');
  assert.match(visible,/\$0\.0083</);
  assert.doesNotMatch(visible,/0\.008319757381390525/);

  const payload={mint,job_id:jobId,pool,period:'5m',source:'GECKOTERMINAL_PUBLIC_API',currency:'USD',
    chart:{status:'OK',rows:[[at,reference,'0.00836666666','0.00811111111','0.00822222222',volume]]},
    trades:{status:'OK',rows:[
      {wallet:peer,side:'BUY',quantity:'8300.12345678',price_usd:tiny,at,signature:'1'.repeat(64)},
      {wallet:peer,side:'SELL',quantity:volume,price_usd:reference,at,signature:'2'.repeat(64)},
    ]}};
  const original=JSON.stringify(payload);
  h.setResponse(async()=>({ok:true,json:async()=>payload}));
  await h.context.loadClusterSeries();
  const chart=h.element('cluster-series-chart').innerHTML,trades=h.element('cluster-series-trades').innerHTML;
  assert.match(chart,/开 0\.0083 · 高 0\.0084 · 低 0\.0081 · 收 0\.0082/);
  assert.match(chart,/<td>0\.0083<\/td><td>0\.0084<\/td><td>0\.0081<\/td><td>0\.0082<\/td><td>123\.456789<\/td>/);
  assert.match(chart,/<text[^>]*>\$0\.0084<\/text>/);
  assert.match(trades,/<td>8300\.12345678<\/td><td>1\.2E-8<\/td>/);
  assert.match(trades,/<td>123\.456789<\/td><td>0\.0083<\/td>/);
  assert.doesNotMatch(chart+trades,/0\.008319757381390525|0\.000000012345/);
  assert.equal(JSON.stringify(payload),original);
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

test('explicit market panel discards responses after a pool switch and keeps scoped close, trades and actors', async()=>{
  const h=harness(), pool='11111111111111111111111111111112', peer='11111111111111111111111111111113',
    otherPool='11111111111111111111111111111114';
  const report={...fixture,ca_job_id:jobId,query_scope:'overview',
    token_profile:{status:'OK',is_initialized:true},
    market:{status:'OK',chain:'solana',mint,pool_candidates:[
      {pair_address:pool,base_address:peer,quote_address:mint},
      {pair_address:otherPool,base_address:mint,quote_address:peer},
    ]}};
  const market=(resolvedPool)=>({mint,job_id:jobId,pool:resolvedPool,period:'5m',source:'GECKOTERMINAL_PUBLIC_API',currency:'USD',
    chart:{status:'OK',observed_at:1792683606,rows:[[1792683600,'1','2','1','1.7','55']]},
    trades:{status:'OK',coverage:{scope:'FIRST_PAGE_LAST_24H_ONLY'},rows:[
      {wallet:peer,side:'BUY',quantity:'42',price_usd:'1.7',at:1792683600,signature:'1'.repeat(64)},
      {wallet:null,side:'SELL',quantity:'7',price_usd:null,at:1792683600,signature:'2'.repeat(64)},
    ]}});
  h.element('cluster-mint').value=mint;
  h.context.renderClusterReport(report);
  assert.equal(h.element('cluster-series-panel').hidden,false);
  assert.equal(h.requests.filter(x=>x.url.includes('/api/cluster-market-series')).length,0);
  h.element('cluster-series-pool').value=pool;
  h.element('cluster-series-period').value='5m';
  const old=deferred();
  h.setResponse(url=>url.includes(pool)?old.promise:Promise.resolve({ok:true,json:async()=>market(otherPool)}));
  const pending=h.context.loadClusterSeries();
  h.element('cluster-series-pool').value=otherPool;
  h.element('cluster-series-pool').listeners.get('change')();
  await h.context.loadClusterSeries();
  old.resolve({ok:true,json:async()=>market(pool)});
  await pending;
  assert.equal(h.element('cluster-series-pool').value,otherPool);
  assert.doesNotMatch(h.element('cluster-series-status').textContent,new RegExp(pool));
  assert.match(h.element('cluster-series-chart').innerHTML,/逐根 K 线数据/);
  assert.match(h.element('cluster-series-trades').innerHTML,/>42<.*未知/s);
  assert.match(h.element('cluster-series-actors').innerHTML,/本池近期交易者/);
  h.element('cluster-series-side').value='SELL';
  h.element('cluster-series-side').listeners.get('change')();
  assert.doesNotMatch(h.element('cluster-series-trades').innerHTML,/>42</);
  assert.ok(h.requests.every(r=>r.method==='GET'));
});

test('CA market refresh preserves the same selection on failure and clears a changed selection',async()=>{
  const h=harness(),pool='11111111111111111111111111111112',peer='11111111111111111111111111111113';
  const latest=1792683600,older=latest-300;
  const report={...fixture,ca_job_id:jobId,query_scope:'overview',
    token_profile:{status:'OK',is_initialized:true},
    market:{status:'OK',chain:'solana',mint,main_pair:{pair_address:pool,base_address:mint,quote_address:peer}}};
  function result(price,{period='5m',job_id=jobId,before}={}) {
    return {ok:true,json:async()=>({mint,job_id,pool,period,before,
      source:'GECKOTERMINAL_PUBLIC_API',currency:'USD',
      chart:{status:'OK',observed_at:latest,rows:[[before?older:latest,price,price,price,price,'5']],
        coverage:{before:before||null,next_before:before?older:latest}},
      trades:{status:'OK',observed_at:latest,rows:[{wallet:peer,side:'BUY',quantity:price+'42',at:latest,signature:'1'.repeat(64)}]},
    })};
  }
  h.element('cluster-mint').value=mint;
  h.context.renderClusterReport(report);
  h.setResponse(async url=>url.includes('before=') ? result('3',{before:latest}) : result('7'));
  await h.context.loadClusterSeries();
  await h.context.loadClusterSeries(true);
  const chart=h.element('cluster-series-chart'),trades=h.element('cluster-series-trades');
  const cachedChart=chart.innerHTML,cachedTrades=trades.innerHTML;
  assert.match(cachedChart,/>3\.0</);
  assert.match(cachedTrades,/>742</);

  const failed=deferred();
  h.setResponse(()=>failed.promise);
  const refreshing=h.context.loadClusterSeries(false,true);
  assert.equal(chart.innerHTML,cachedChart);
  assert.equal(trades.innerHTML,cachedTrades);
  failed.reject(new Error('fixture unavailable'));
  await refreshing;
  assert.match(h.element('cluster-series-status').textContent,/显示上次行情/);
  assert.equal(chart.innerHTML,cachedChart);
  assert.equal(trades.innerHTML,cachedTrades);
  assert.equal(h.element('cluster-series-newer').disabled,false);

  h.setResponse(async()=>result('6',{job_id:'b'.repeat(32)}));
  await h.context.loadClusterSeries(false,true);
  assert.match(h.element('cluster-series-status').textContent,/显示上次行情/);
  assert.equal(chart.innerHTML,cachedChart);
  assert.equal(trades.innerHTML,cachedTrades);
  h.setResponse(async()=>result('8'));
  await h.context.loadClusterSeries(false,true);
  assert.match(chart.innerHTML,/>8\.0</);
  assert.match(trades.innerHTML,/>842</);
  assert.equal(h.element('cluster-series-newer').disabled,true);

  const delayed=deferred();
  h.setResponse(url=>url.includes('period=5m') ? delayed.promise : Promise.resolve(result('9',{period:'1h'})));
  const previousPeriod=h.context.loadClusterSeries(false,true);
  h.element('cluster-series-period').value='1h';
  const nextPeriod=h.context.loadClusterSeries();
  assert.equal(chart.innerHTML,'');
  assert.equal(trades.innerHTML,'');
  await nextPeriod;
  delayed.resolve(result('6'));
  await previousPeriod;
  assert.match(chart.innerHTML,/>9\.0</);
  assert.match(trades.innerHTML,/>942</);
  assert.equal(h.element('cluster-series-status').textContent,'');
});

test('older candle pages preserve trades and navigate back without a second source call', async () => {
  const h=harness(), pool='11111111111111111111111111111112', peer='11111111111111111111111111111113';
  const report={...fixture,ca_job_id:jobId,query_scope:'overview',
    token_profile:{status:'OK',is_initialized:true},
    market:{status:'OK',chain:'solana',mint,main_pair:{pair_address:pool,base_address:mint,quote_address:peer}}};
  const latest=1792683600, ancient=latest-300;
  const result=(before, stamp, price)=>({
    mint,job_id:jobId,pool,period:'5m',source:'GECKOTERMINAL_PUBLIC_API',currency:'USD',
    ...(before ? {before} : {trades:{status:'OK',coverage:{},rows:[
      {wallet:peer,side:'BUY',quantity:'42',at:latest,signature:'1'.repeat(64)}
    ]}}),
    chart:{status:'OK',observed_at:latest,rows:stamp?[[stamp,price,price,price,price,'5']]:[],
      coverage:{before:before||null,next_before:stamp||null}}
  });
  h.element('cluster-mint').value=mint;
  h.context.renderClusterReport(report);
  h.element('cluster-series-pool').value=pool;
  h.element('cluster-series-period').value='5m';
  h.setResponse(url=>{
    const before=Number(new URL(url,'http://localhost').searchParams.get('before'));
    return Promise.resolve({ok:true,json:async()=>!before?result(null,latest,'7'):
      before===latest?result(before,ancient,'3'):result(before,null,null)});
  });
  await h.context.loadClusterSeries();
  assert.match(h.element('cluster-series-chart').innerHTML,/>7\.0</);
  assert.match(h.element('cluster-series-trades').innerHTML,/>42</);
  await h.context.loadClusterSeries(true);
  assert.match(h.element('cluster-series-chart').innerHTML,/>3\.0</);
  assert.match(h.element('cluster-series-trades').innerHTML,/>42</);
  await h.context.loadClusterSeries(true);
  assert.match(h.element('cluster-series-status').textContent,/来源未返回更早/);
  assert.equal(h.element('cluster-series-older').disabled,true);
  h.element('cluster-series-newer').listeners.get('click')();
  assert.match(h.element('cluster-series-chart').innerHTML,/>7\.0</);
  await h.context.loadClusterSeries(true);
  assert.match(h.element('cluster-series-chart').innerHTML,/>3\.0</);
  assert.equal(h.requests.filter(r=>r.url.includes('/api/cluster-market-series')).length,3);
});

test('a priced reverse fallback becomes the initial chart and trade pool, without hiding the first candidate',()=>{
  const h=harness();
  const first='11111111111111111111111111111112', peer='11111111111111111111111111111113';
  const priced='11111111111111111111111111111114';
  const report={...fixture,ca_job_id:jobId,query_scope:'overview',token_profile:{status:'OK',is_initialized:true},
    market:{status:'UNAVAILABLE',reason:'NO_BASE_TOKEN_PAIR',chain:'solana',mint,pool_candidates:[
      {pair_address:first,base_address:peer,quote_address:mint},
      {pair_address:priced,base_address:peer,quote_address:mint},
    ],reverse_market:{status:'OK',source:'GECKOTERMINAL_PUBLIC_API',response_sha256:'a'.repeat(64),mint,
      pool_address:priced,quote_address:peer,target_orientation:'QUOTE',price_usd:'0.007'}}};
  h.element('cluster-mint').value=mint;
  h.context.clusterPresentReport(report);
  const select=h.element('cluster-series-pool');
  assert.equal(select.value,priced);
  assert.ok(select.innerHTML.includes(first) && select.innerHTML.includes(priced));
  assert.match(h.element('cluster-summary').innerHTML,/\$0\.007/);
  assert.ok(h.requests.some(({url,method})=>method==='GET' && url.includes('pool='+priced)));
});

test('same-key combined source reads are distinguished from a separate fetch and cache',()=>{
  const h=harness();
  const state={status:'OK',observed_at:1796000000,source_attempted:false,source_coalesced:true};
  assert.match(h.context.clusterSeriesReadNotice(state),/共用同一来源读取.*本数据读取于/);
  assert.doesNotMatch(h.context.clusterSeriesReadNotice(state),/本次访问来源|本机缓存/);
  assert.match(h.context.clusterSeriesReadNotice({...state,status:'STALE'}),/共用的来源读取未返回可用数据，显示上次数据/);
  assert.match(h.context.clusterSeriesReadNotice({...state,status:'UNAVAILABLE'}),/共用的来源读取未取得数据/);
});

test('market refresh explicitly attempts the source and labels cache and throttled fallback separately', async()=>{
  const h=harness(), pool='11111111111111111111111111111112', peer='11111111111111111111111111111113';
  const report={...fixture,ca_job_id:jobId,query_scope:'overview',
    token_profile:{status:'OK',is_initialized:true},
    market:{status:'OK',chain:'solana',mint,main_pair:{pair_address:pool,base_address:mint,quote_address:peer}}};
  h.element('cluster-mint').value=mint;
  h.context.renderClusterReport(report);
  h.element('cluster-series-pool').value=pool;
  h.element('cluster-series-period').value='5m';
  const seen=[];
  h.setResponse(url=>{
    const refresh=new URL(url,'http://localhost').searchParams.get('refresh');
    seen.push(refresh);
    const common={observed_at:1792683606};
    return {ok:true,json:async()=>({mint,job_id:jobId,pool,period:'5m',
      source:'GECKOTERMINAL_PUBLIC_API',currency:'USD',
      chart:{...common,status:'OK',cache:refresh?undefined:'FRESH',source_attempted:!!refresh,
        rows:[[1792683600,'1','2','1','1.7','55']]},
      trades:{...common,status:refresh?'STALE':'OK',cache:refresh?'STALE':'FRESH',
        source_attempted:false,reason:refresh?'RATE_LIMIT':undefined,rows:[]},
    })};
  });
  await h.context.loadClusterSeries();
  assert.match(h.element('cluster-series-chart').innerHTML,/本次读取本机缓存/);
  h.element('cluster-series-load').listeners.get('click')();
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(seen,[null,'1']);
  assert.match(h.element('cluster-series-chart').innerHTML,/本次访问来源.*本数据读取于/);
  assert.match(h.element('cluster-series-trades').innerHTML,/本次未访问来源，显示上次数据/);
  assert.ok(h.requests.every(r=>r.method==='GET'));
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
test('per-batch equal slots keep their own match totals and never imply one holder-and-pool snapshot',()=>{
  const h=harness();
  const report={independent_balance_check:pairedBatchesFixture()};
  const html=h.context.renderIndependentCheck(report);
  assert.match(html,/双方报告同槽的批次：2 批，15 项/);
  assert.match(html,/一致 13，差异 2，缺失 0/);
  assert.match(html,/各批次按自己的槽位统计，仅覆盖所列账户/);
  assert.match(html,/比对 25 项/);
});
test('partial independent reads keep only the successful pairs and malformed slots are not promoted',()=>{
  const h=harness();
  const sample=pairedBatchesFixture('PARTIAL');
  sample.batches=sample.batches.slice(0,1);sample.batches_completed=1;sample.accounts_compared=10;
  sample.matches=9;sample.differences=1;sample.missing=0;
  const report={independent_balance_check:sample};
  assert.match(h.context.renderIndependentCheck(report),/双方报告同槽的批次：1 批，10 项/);
  sample.batches[0].address_offset=5;
  assert.doesNotMatch(h.context.renderIndependentCheck(report),/双方报告同槽的批次/);
  sample.batches[0].address_offset=0;sample.batches[0].secondary_slot='400';
  assert.doesNotMatch(h.context.renderIndependentCheck(report),/双方报告同槽的批次/);
  sample.batches[0].secondary_slot=400;sample.matches=10;
  assert.doesNotMatch(h.context.renderIndependentCheck(report),/双方报告同槽的批次/);
});
test('legacy reports and no equal batch slot do not produce a same-slot subset line',()=>{
  const h=harness();
  const sample=pairedBatchesFixture();
  sample.batches.forEach((b)=>b.secondary_slot=b.primary_slot+1);
  const report={independent_balance_check:sample};
  assert.doesNotMatch(h.context.renderIndependentCheck(report),/双方报告同槽的批次/);
  delete sample.batches;
  assert.doesNotMatch(h.context.renderIndependentCheck(report),/双方报告同槽的批次/);
});

function jointPoolSampleFixture(changes={}) {
  const pool='33333333333333333333333333333333';
  const sample={version:1,status:'SAME_SLOT_ALL_MATCH',mint,pool_address:pool,
    holder_account_count:3,primary_slot:425,secondary_slot:425,matches:3,differences:0,missing:0,pool_match:true,
    ...changes};
  return {mint,pool_vaults:{status:'VAULT_BALANCE_SNAPSHOT',mint,pool_address:pool,snapshot_slot:400},
    independent_balance_check:{...pairedBatchesFixture(),pool_holder_same_slot:sample}};
}

test('joint pool and holder sample renders separately from the ranking and old pool snapshot',()=>{
  const h=harness();
  const report=jointPoolSampleFixture();
  const requests=h.requests.length;
  let html=h.context.renderIndependentCheck(report);
  assert.match(html,/池与持有人同槽抽样：槽位 425，3 个持有人账户及所选池两侧金库，两来源一致/);
  assert.match(html,/独立枚举结果尚未取得/);
  report.independent_balance_check.status='PARTIAL';
  html=h.context.renderIndependentCheck(report);
  assert.match(html,/本轮未完成/);
  assert.match(html,/池与持有人同槽抽样：槽位 425，3 个持有人账户及所选池两侧金库，两来源一致/);
  assert.equal(h.requests.length,requests);
});

test('joint sample preserves a same-slot conflict and labels cross-slot coverage accurately',()=>{
  const h=harness();
  const conflict=jointPoolSampleFixture({status:'SAME_SLOT_DIFFERENCE',matches:1,differences:1,missing:1,pool_match:false});
  assert.match(h.context.renderIndependentCheck(conflict),/槽位 425，持有人账户一致 1，差异 1，缺失 1；所选池证据有差异/);
  const cross=jointPoolSampleFixture({status:'DIFFERENT_SLOTS',secondary_slot:426});
  const html=h.context.renderIndependentCheck(cross);
  assert.match(html,/主来源槽位 425，第二来源槽位 426（未同槽）/);
  assert.doesNotMatch(html,/池与持有人同槽抽样/);
});

test('joint sample omits unavailable, contradictory, or unrelated embedded claims',()=>{
  const h=harness();
  for (const invalid of [
    {status:'UNAVAILABLE'}, {status:'SAME_SLOT_DIFFERENCE'}, {status:'DIFFERENT_SLOTS'},
    {version:2}, {secondary_slot:426}, {primary_slot:'425'}, {primary_slot:399,secondary_slot:399}, {matches:4}, {pool_match:false},
    {holder_account_count:0,matches:0}, {holder_account_count:6,matches:6},
    {mint:'44444444444444444444444444444444'}, {pool_address:'44444444444444444444444444444444'},
  ]) assert.doesNotMatch(h.context.renderIndependentCheck(jointPoolSampleFixture(invalid)),/池与持有人(?:同槽)?抽样/);
  const report=jointPoolSampleFixture();
  report.pool_vaults.status='UNAVAILABLE';
  assert.doesNotMatch(h.context.renderIndependentCheck(report),/池与持有人(?:同槽)?抽样/);
});

function abortedJointFixture(phase,patch={}){
  const report=jointPoolSampleFixture();
  const c=report.independent_balance_check;
  c.pool_holder_same_slot={version:1,mint:report.mint,pool_address:report.pool_vaults.pool_address,
    holder_account_count:2,status:'UNAVAILABLE',failure_phase:phase,
    ...(phase==='SECONDARY'?{primary_slot:425,primary_response_sha256:'a'.repeat(64)}:{}),...patch};
  return report;
}
test('a bound attempted joint read shows the source phase and a safe error, not a same-slot success',()=>{
  const h=harness();
  const first=h.context.renderIndependentCheck(abortedJointFixture('PRIMARY',{reason:'JOINT_POOL_IDENTITY_INVALID'}));
  assert.match(first,/联合读取未完成：主来源（JOINT_POOL_IDENTITY_INVALID）/);
  const other=h.context.renderIndependentCheck(abortedJointFixture('SECONDARY',{reason:'RPCError',last_source_error:'HTTP_429'}));
  assert.match(other,/联合读取未完成：第二来源（HTTP_429）/);
  assert.doesNotMatch(other,/池与持有人同槽抽样/);
});
test('joint unavailable reason never exposes transport secrets or contradicts accepted counters',()=>{
  const h=harness();
  const ugly='https://private.invalid/PRIVATE_KEY';
  const fallback=h.context.renderIndependentCheck(abortedJointFixture('SECONDARY',{reason:ugly,last_source_error:ugly}));
  assert.match(fallback,/第二来源（来源未返回可核验数据）/);
  assert.doesNotMatch(fallback,/PRIVATE_KEY|private\.invalid/);
  for(const patch of [{primary_response_sha256:'missing'}, {primary_response_sha256:['a'.repeat(64)]}, {pool_match:true}, {secondary_slot:425}, {primary_slot:399}])
    assert.doesNotMatch(h.context.renderIndependentCheck(abortedJointFixture('SECONDARY',patch)),/联合读取未完成/);
});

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

test('first-use local translation does not require a detector, model or network before a click', async()=>{
  const h=harness(),c=h.context, report={mint};
  const button=h.element('cluster-story-translate'), language=h.element('cluster-story-language');
  const block=h.element('cluster-story-translation'), status=h.element('cluster-story-translate-status');
  block.setAttribute=()=>{};
  let inClick=false,creates=0,progress,resolve;
  c.Translator={availability:async()=>assert.fail('explicit activation must not wait for availability'),
    create:opts=>{
      assert.equal(inClick,true);
      creates++;
      if (creates===1) return Promise.reject(new Error('unsupported pair'));
      assert.equal(opts.sourceLanguage,'ja');
      assert.equal(opts.targetLanguage,'zh');
      opts.monitor({addEventListener(event,callback){assert.equal(event,'downloadprogress');progress=callback;}});
      return new Promise(r=>{resolve=r;});
    }};
  c.localTranslationReport=report;
  vm.runInContext('clusterVisibleReport=localTranslationReport',c);
  c.bindClusterStoryTranslation(report,'地域の有志が作った公共プロジェクトです。');
  const click=()=>{
    inClick=true;
    const pending=button.listeners.get('click')();
    inClick=false;
    return pending;
  };
  assert.equal(h.element('cluster-story-translate-controls').hidden,false);
  assert.equal(creates,0);
  await click();
  assert.match(status.textContent,/选择原文语言/);
  assert.equal(creates,0);
  language.value='__proto__';
  await click();
  assert.equal(creates,0);
  language.value='ja';
  await click();
  assert.match(status.textContent,/未能完成/);
  assert.equal(button.disabled,false);
  assert.equal(block.hidden,true);
  const waiting=click();
  progress({loaded:0.42});
  assert.match(status.textContent,/42%/);
  await click();
  assert.equal(creates,2);
  let disposed=false;
  resolve({translate:async()=> '这是由当地志愿者创建的公共项目。', destroy:()=>{disposed=true;}});
  await waiting;
  assert.equal(disposed,true);
  assert.equal(block.textContent,'这是由当地志愿者创建的公共项目。');
  assert.equal(h.element('cluster-story-translation-label').hidden,false);
  assert.match(status.textContent,/已在本机翻译/);
  assert.equal(h.requests.length,0);
});

test('Japanese text containing four Han characters still offers translation and links the original',()=>{
  const h=harness(),c=h.context;
  c.Translator={create:()=>assert.fail('render must not download')};
  let original;
  const source='地域の有志が作った公共プロジェクトです。';
  const html=c.clusterNarrativeHeadline({mint,narrative:{evidence:[{
    classification:'THIRD_PARTY_CLAIM',source_url:'https://example.test/jp',response_sha256:'b'.repeat(64),excerpt:source,
  }]}},text=>{original=text;});
  assert.equal(original,source);
  assert.match(html,/在本机翻译/);
  assert.match(html,/https:\/\/example.test\/jp/);
  assert.doesNotMatch(html,/公共プロジェクト/);
});

test('a pending first-use translation cannot update a different CA or write stale progress', async()=>{
  const h=harness(),c=h.context, old={mint}, next={mint:'33333333333333333333333333333333'};
  const button=h.element('cluster-story-translate'), status=h.element('cluster-story-translate-status');
  let progress, finish, released=false;
  c.Translator={create:opts=>{
    opts.monitor({addEventListener(_event,handler){progress=handler;}});
    return new Promise(resolve=>{finish=resolve;});
  }};
  c.localTranslationReport=old;
  vm.runInContext('clusterVisibleReport=localTranslationReport',c);
  c.bindClusterStoryTranslation(old,'Public sample only.');
  h.element('cluster-story-language').value='en';
  const waiting=button.listeners.get('click')();
  assert.equal(button.disabled,true);
  c.localTranslationReport=next;
  vm.runInContext('clusterVisibleReport=localTranslationReport',c);
  status.textContent='新报告';
  progress({loaded:1});
  finish({translate:()=>assert.fail('stale report must not consume translator'),
    destroy:()=>{released=true;}});
  await waiting;
  assert.equal(released,true);
  assert.equal(status.textContent,'新报告');
  assert.equal(h.element('cluster-story-translation').hidden,true);
});

test('PumpSwap LP supply observation does not imply burn or lock and follows the selected pool',()=>{
  const h=harness(),r=reserveReportForUi(), pool=r.pool_vaults;
  pool.protocol='PUMPSWAP';
  pool.pool_program='pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA';
  pool.response_sha256='e'.repeat(64);
  const evidence={version:1,status:'SUPPLY_OBSERVED',pool_address:pool.pool_address,snapshot_slot:pool.snapshot_slot,
    response_sha256:pool.response_sha256, scope:'SAME_FINALIZED_SLOT_SUPPLY_OBSERVATION_NOT_BURN_OR_LOCK',
    layout_reference_blob:'d907b16a91f035aeb3c3182bfa0972a91bf23a86',burn_attribution:'UNVERIFIED',lock_status:'UNVERIFIED',
    lp_mint:'99999999999999999999999999999999',token_program:'TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb',
    pool_counter_raw:'901',mint_supply_raw:'300',counter_minus_mint_supply_raw:'601'};
  pool.lp_supply_evidence=evidence;
  let html=h.context.renderPoolVaults(r);
  assert.match(html,/池内计数：901；Mint 供应量：300；计数减供应量：601/);
  assert.match(html,/锁仓与销毁归因未核实/);
  assert.doesNotMatch(html,/601%/);
  for (const bad of [{pool_address:'WRONG'},{snapshot_slot:102},{response_sha256:'d'.repeat(64)},
    {lp_mint:r.mint},{counter_minus_mint_supply_raw:'602'},
    {lock_status:'LOCKED'},{mint_supply_raw:'<unsafe>'},{token_program:'WRONG'}]) {
    pool.lp_supply_evidence={...evidence,...bad};
    html=h.context.renderPoolVaults(r);
    assert.match(html,/缺少可绑定到本池、同一槽位的 LP Mint 供应量凭证/);
    assert.match(html,/池子原始金库余额/);
    assert.doesNotMatch(html,/池内计数：901|<unsafe>/);
  }
});

test('Meteora permanent locks use native pool units without implying vault, fees, or burn',()=>{
  const h=harness(),r=reserveReportForUi();
  const pool='4'.repeat(32), quote='3'.repeat(32);
  r.market.main_pair={pair_address:pool,base_address:r.mint,quote_address:quote};
  const program='cpamdpZCGKUy5JxQXB4dcpGPiikHawvSWAd6mEn1sGG';
  const lock={version:1,status:'PERMANENT_LOCK_AGGREGATE_OBSERVED',
    scope:'NATIVE_POOL_LIQUIDITY_UNITS_NOT_VAULT_BALANCES_OR_POSITION_RIGHTS',commitment:'finalized',
    pool_address:pool,pool_program:program,target_mint:r.mint,quote_mint:quote,
    snapshot_slot:101,response_sha256:'a'.repeat(64),layout_reference_blob:'2a9ab1d5f48a485c946d786a5ea9d324d94752eb',
    layout_version:1,liquidity_raw:'143634367777540396383832646846',permanent_lock_liquidity_raw:'8589934592000000001'};
  r.pool_vaults={status:'INCOMPLETE_EVIDENCE',reason:'VAULTS_NOT_VERIFIED_FOR_METEORA_DAMM_V2',mint:r.mint,pool_address:pool,
    discovery_slot:101,protocol:'METEORA_DAMM_V2',pool_program:program,pool_lock_evidence:lock};
  let html=h.context.renderPoolVaults(r);
  assert.match(html,/永久锁定流动性：8589934592000000001；池流动性字段：143634367777540396383832646846/);
  assert.match(html,/协议原生整数单位/);
  assert.match(html,/未核实各仓位、费用权利、代币销毁或金库余额/);
  assert.doesNotMatch(html,/class="holder-table"/);
  lock.permanent_lock_liquidity_raw='0';
  assert.match(h.context.renderPoolVaults(r),/永久锁定流动性：0；/);
  for (const bad of [{pool_address:'WRONG'},{snapshot_slot:102},{pool_program:'WRONG'},{quote_mint:r.mint},
    {commitment:'confirmed'},{layout_version:2},{permanent_lock_liquidity_raw:'-1'},
    {permanent_lock_liquidity_raw:'143634367777540396383832646847'},{liquidity_raw:'340282366920938463463374607431768211456'}]) {
    r.pool_vaults.pool_lock_evidence={...lock,...bad};
    html=h.context.renderPoolVaults(r);
    assert.doesNotMatch(html,/永久锁定流动性|Meteora DAMM v2 永久锁仓/);
  }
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


test('confirmed throttling is explicit without promoting history or ranking coverage',()=>{
  const h=harness(), r=structuredClone(fixture);
  r.coverage.history_windows=[
    {owner:mint,address:mint,phase:'holder',stop_reason:'SOURCE_UNAVAILABLE',source_error:'RATE_LIMITED',next_before:'last-verified-cursor'},
    {owner:mint,address:mint,phase:'holder',stop_reason:'SOURCE_UNAVAILABLE',source_error:'https://private.invalid/SECRET'},
  ];
  r.holder_rankings={requested:true,status:'INCOMPLETE_EVIDENCE',reason:'SOURCE_UNAVAILABLE',source_error:'RATE_LIMITED',metrics:{GLOBAL_OWNER_TOP10_PCT:'99.8765'},owners:[]};
  h.context.renderClusterReport(r);
  const history=h.element('cluster-coverage').innerHTML, ranks=h.element('cluster-rankings').innerHTML;
  assert.match(history,/来源限流，历史未读全/);
  assert.match(history,/来源读取失败/);
  assert.match(history,/last-verified-cursor/);
  assert.doesNotMatch(history,/SECRET/);
  assert.match(ranks,/来源限流，未取得完整持有人排名/);
  assert.doesNotMatch(ranks,/99\.8765/);
});
