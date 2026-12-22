'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),{peerEvent}=require('./peer_tape.cjs');
const opts={agentAsset:'a',minerAsset:'m',raw:BigInt,acct:String,reviewed:new Set(['miner'])};
const settle={section:'computeChannel',method:'Settled',data:['channel','1','0','2',true]};
const a={section:'assets',method:'Issued',data:['a','agent','2']};
const m={section:'assets',method:'Issued',data:['m','miner','1']};
test('accept only one cooperative settlement and exact positive paired issuance',()=>{
 assert.deepEqual(peerEvent([settle,a,m],opts),{settlement:true,match:['channel','agent',2n,'miner']});
 assert.equal(peerEvent([settle,settle,a,m],opts),null);
 assert.equal(peerEvent([settle,a,a,m],opts),null);
 assert.equal(peerEvent([settle,{...a,data:['a','agent','0']},m],opts),null);
 assert.equal(peerEvent([settle,a,m,m],opts).match,null);
 assert.equal(peerEvent([settle,a,{...m,data:['m','agent','1']}],opts).match,null);
});

test('a short quote on mailbox does not hide a valid long quote in the second indexer',()=>{
 const {chooseSignedCandidate}=require('./peer_tape.cjs');
 const first={indexer:'mailbox',top:{offer:{maxTurns:1,maxDuration:1200n}}};
 const second={indexer:'mesh',top:{offer:{maxTurns:1024,maxDuration:3600n}}};
 assert.equal(chooseSignedCandidate([first,second],true),second);
 assert.equal(chooseSignedCandidate([first,second],false),first);
 assert.equal(chooseSignedCandidate([first],true),first);
});
test('SDK minimum offer window is based on the actual runtime block period',()=>{
 const {nativeMinimumBlocks,chooseSignedCandidate}=require('./peer_tape.cjs');
 assert.equal(nativeMinimumBlocks(1500n),240n);
 assert.equal(nativeMinimumBlocks(2000n),180n);
 const a={top:{offer:{maxTurns:2,maxDuration:180n}}};
 const b={top:{offer:{maxTurns:2,maxDuration:720n}}};
 assert.equal(chooseSignedCandidate([a,b],true,nativeMinimumBlocks(1500n)),b);
});
test('unreasonably expensive long quote does not displace cheap short quote',()=>{
 const {chooseSignedCandidate}=require('./peer_tape.cjs');
 const a={top:{offer:{maxTurns:1,maxDuration:720n,minEscrow:1n}}};
 const b={top:{offer:{maxTurns:1024,maxDuration:720n,minEscrow:4n}}};
 const c={top:{offer:{maxTurns:3,maxDuration:720n,minEscrow:3n}}};
 assert.equal(chooseSignedCandidate([a,b],true,240n),a);
 assert.equal(chooseSignedCandidate([a,c],true,240n),c);
});
