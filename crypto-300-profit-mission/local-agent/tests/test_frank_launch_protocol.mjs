import assert from 'node:assert/strict';
import test from 'node:test';
import {harness,fixture,mint} from './frank_ca_render_harness.mjs';

for (const [name,kind,basis] of [
  ['Raydium LaunchLab','RAYDIUM_LAUNCHLAB_POOL','RAYDIUM_LAUNCHLAB_POOL_INITIALIZE'],
  ['Meteora DBC','METEORA_DBC_VIRTUAL_POOL','METEORA_DBC_POOL_INITIALIZE'],
]) {
  test(name+' is labelled only by a matching pool and observed initialization',()=>{
    const h=harness();
    const launch_identity={version:1,pump:{status:'NOT_PUMP_LAUNCH',slot:80,account_present:false,reason:'BONDING_CURVE_ACCOUNT_ABSENT'}};
    const launch_flow={status:'OK',address_kind:kind,address:mint,creator:'N'.repeat(32),
      create:{basis,create_instruction_observed:true,slot:45}};
    const show=flow=>h.context.renderLaunchIdentity({...fixture,launch_identity,launch_flow:flow});
    assert.ok(show(launch_flow).includes(name));
    assert.ok(!show(launch_flow).includes('Pump.fun'));
    for (const diff of [{basis:'PUMP_MINT_AND_CURVE_CREATE'},{create_instruction_observed:false},{slot:0}]) {
      assert.ok(!show({...launch_flow,create:{...launch_flow.create,...diff}}).includes(name));
    }
  });
}
