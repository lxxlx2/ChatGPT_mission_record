const test=require('node:test'),assert=require('node:assert/strict');
const {feeGate,classifySdkError,agentTerminalFee}=require('./sdk_fee_guard.cjs');
test('SDK fee ceiling exact boundary and both heads',()=>{
 const u=10n**18n;
 assert.equal(feeGate(String(100n*u),String(u)).sdk_fee_gate,'READY');
 assert.equal(feeGate(String(u),String(101n*u)).sdk_fee_gate,'WAIT');
 assert.equal(feeGate(String(100n*u+1n),String(u)).sdk_fee_gate,'WAIT');
});
test('missing or malformed multiplier never admits',()=>{
 for(const x of [undefined,null,'0','-1','1.2','',1])assert.equal(feeGate(x,'1000000000000000000').sdk_fee_gate,'UNVERIFIED');
});
test('SDK error classification never returns raw message',()=>{
 assert.equal(classifySdkError(Error('chain fee multiplier 87 exceeds max')),'SDK_FEE_MULTIPLIER_REJECTED');
 assert.equal(classifySdkError(Error('calibration expired')),'SDK_CALIBRATION_REJECTED');
 assert.equal(classifySdkError(Error('arbitrary secret-like text')),'SDK_OR_RPC_ERROR');
});

test('classify settlement stage errors without raw text',()=>{
 assert.equal(classifySdkError(Error('da.reconstruct failed')),'SDK_DA_OR_EVIDENCE_ERROR');
 assert.equal(classifySdkError(Error('computeChannel.AttestationStale')),'SDK_ATTESTATION_STALE');
 assert.equal(classifySdkError(Error('close.transcript failed')),'SDK_SETTLEMENT_ERROR');
});
test('terminal fee is exact payer and event scoped',()=>{
 const event={section:'transactionPayment',method:'TransactionFeePaid',data:['agent','123','0']};
 assert.equal(agentTerminalFee([event],'agent',x=>x),'123');
 assert.equal(agentTerminalFee([event],'other',x=>x),'0');
 assert.equal(agentTerminalFee([],'agent',x=>x),null);
 assert.equal(agentTerminalFee([event,event],'agent',x=>x),null);
 assert.equal(agentTerminalFee([{...event,data:['agent','bad','0']}],'agent',x=>x),null);
});

test('direct diagnostics preserve stage and recovery but never raw error fields',()=>{
 const {directDiagnostics}=require('./sdk_fee_guard.cjs');
 const failure={stage:'session',code:'UNCLASSIFIED'};
 const recovery={stage:'timeout',code:'TIMED_OUT_REFUNDED',outcome:'confirmed'};
 assert.deepEqual(directDiagnostics({getDirectSessionDiagnostics:()=>({version:1,failure:{...failure,message:'private'},recovery,cause:'private'})},Error('private')),{version:1,failure,recovery});
 assert.equal(directDiagnostics({getDirectSessionDiagnostics:()=>({version:1,failure:{...failure,code:'PRIVATE'},recovery})},Error()),undefined);
 assert.equal(directDiagnostics({},Error('private')),undefined);
 assert.equal(directDiagnostics({getDirectSessionDiagnostics:()=>{throw Error('private')}},Error()),undefined);
});

test('signed offer rotation is classified as an unpaid route result',()=>{
 const {classifySdkError}=require('./sdk_fee_guard.cjs');
 assert.equal(classifySdkError(Error('SIGNED_OFFER_NOT_READY')),'SDK_SIGNED_OFFER_UNAVAILABLE');
 assert.equal(classifySdkError(Error('no live signed offer matches the miner, model, escrow and duration')),'SDK_SIGNED_OFFER_UNAVAILABLE');
 assert.equal(classifySdkError(Error('payment settlement failed')),'SDK_SETTLEMENT_ERROR');
});
