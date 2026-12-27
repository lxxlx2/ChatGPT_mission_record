import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const tasks=vm.createContext({});
const source=readFileSync(new URL('../mission_agent/mission_control/static/frank_ca_tasks.js',import.meta.url),'utf8');
vm.runInContext(source,tasks);
const mint='1'.repeat(31)+'2', owner='1'.repeat(31)+'3';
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
