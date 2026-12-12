const test=require('node:test'),assert=require('node:assert/strict');
const {feeGate,classifySdkError}=require('./sdk_fee_guard.cjs');
test('SDK fee ceiling exact boundary and both heads',()=>{
 const u=10n**18n;
 assert.equal(feeGate(String(50n*u),String(u)).sdk_fee_gate,'READY');
 assert.equal(feeGate(String(u),String(51n*u)).sdk_fee_gate,'WAIT');
 assert.equal(feeGate(String(50n*u+1n),String(u)).sdk_fee_gate,'WAIT');
});
test('missing or malformed multiplier never admits',()=>{
 for(const x of [undefined,null,'0','-1','1.2','',1])assert.equal(feeGate(x,'1000000000000000000').sdk_fee_gate,'UNVERIFIED');
});
test('SDK error classification never returns raw message',()=>{
 assert.equal(classifySdkError(Error('chain fee multiplier 87 exceeds max')),'SDK_FEE_MULTIPLIER_REJECTED');
 assert.equal(classifySdkError(Error('calibration expired')),'SDK_CALIBRATION_REJECTED');
 assert.equal(classifySdkError(Error('arbitrary secret-like text')),'SDK_OR_RPC_ERROR');
});
