import assert from 'node:assert/strict';
import test from 'node:test';
import {harness, fixture, mint} from './frank_ca_render_harness.mjs';

test('an archived owner table outlives an unverified supply bracket without borrowing prices or percentages',async()=>{
  const h=harness();
  const owners=Array.from('3456789ABCDEFGHJKLMNPQRSTUV', (ch,i)=>({
    owner:ch.repeat(32),raw:String(40-i),role:'ORDINARY',
  }));
  const total=String(owners.reduce((n,v)=>n+Number(v.raw),0));
  const ranks={status:'COMPLETE_SNAPSHOT',mint,source:'SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS',
    owners,nonzero_owner_count:owners.length,total_raw:total,supply_raw:total,decimals:0,
    response_sha256:'b'.repeat(64),snapshot_slot:101,supply_slot:100,
    supply_bracket:{method:'NO_MINT_AUTHORITY_MONOTONIC_SUPPLY_BRACKET',before_slot:100,after_slot:102}};
  const report={...fixture,decimals:0,supply_raw:total,holder_rankings:ranks,holders:[owners.at(-1)]};
  h.context.renderClusterReport(report);
  const body=h.element('cluster-holders');
  assert.equal(h.element('cluster-holder-total').hidden,true);
  assert.equal(h.element('cluster-holder-range').textContent,'1–25 / '+owners.length);
  assert.ok(body.innerHTML.includes(owners[0].owner));
  assert.doesNotMatch(body.innerHTML,/%|\$/);
  h.element('cluster-holder-next').listeners.get('click')();
  assert.ok(body.innerHTML.includes(owners.at(-1).owner));
  await h.element('cluster-result').listeners.get('click')({
    target:{closest:selector=>selector==='[data-cluster-top-holders]' ? {} : null},
  });
  assert.equal((body.innerHTML.match(/<tr>/g)||[]).length,10);
  assert.ok(body.innerHTML.includes(owners[9].owner));
  assert.ok(!body.innerHTML.includes(owners[10].owner));
  assert.doesNotMatch(body.innerHTML,/%|\$/);
  for (const wrong of [{total_raw:'1'},{mint:'9'.repeat(32)},{response_sha256:''},{top20_reconciled:false},
    {owners:[owners[1],...owners.slice(1)]},{nonzero_owner_count:1},{source:'UNKNOWN'}]) {
    assert.equal(h.context.clusterQuantityRankedOwners({...report,holder_rankings:{...ranks,...wrong}}),null);
  }
});
