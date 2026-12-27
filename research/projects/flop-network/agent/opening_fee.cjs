// Strict attribution to one successful channel opening. No estimates.
const norm=s=>String(s).replace(/[^a-z0-9]/gi,'').toLowerCase();
const hex=v=>typeof v==='string'&&/^0x[0-9a-f]{64}$/i.test(v);
function attribute(events,extrinsics,j,acct){
 if(!Array.isArray(events)||!Array.isArray(extrinsics)||!hex(j.channel)||typeof j.before_nonce!=='string'||!/^\d+$/.test(j.before_nonce))return null;
 const method=norm(j.open_method||'forceOpen');
 if(!['forceopen','openchannelwithoffer','openchannelwithprofiledoffer'].includes(method))return null;
 const event=method==='forceopen'?'forceopenrequested':'channelopened';
 const matched=events.filter(e=>norm(e.section)==='computechannel'&&norm(e.method)===event&&String(e.data?.[0]).toLowerCase()===j.channel.toLowerCase());
 if(matched.length!==1)return null;
 const index=matched[0].index;
 if(!Number.isSafeInteger(index)||index<0||index>=extrinsics.length)return null;
 const x=extrinsics[index],ev=events.filter(e=>e.index===index);
 if(!x||x.signed!==true||norm(x.section)!=='computechannel'||norm(x.method)!==method||x.nonce!==j.before_nonce||!hex(x.hash))return null;
 if(ev.filter(e=>norm(e.section)==='system'&&norm(e.method)==='extrinsicsuccess').length!==1||ev.some(e=>norm(e.section)==='system'&&norm(e.method)==='extrinsicfailed'))return null;
 const fee=ev.filter(e=>norm(e.section)==='transactionpayment'&&norm(e.method)==='transactionfeepaid');
 if(fee.length!==1||!Array.isArray(fee[0].data)||fee[0].data.length!==3)return null;
 const [payer,amount,tip]=fee[0].data;
 if(!/^\d+$/.test(amount)||!/^\d+$/.test(tip)||BigInt(amount)<=0n)return null;
 try{if(acct(x.signer)!==acct(j.wallet)||acct(payer)!==acct(j.wallet))return null;}catch{return null;}
 return {opening_tx:x.hash.toLowerCase(),opening_fee_raw:amount,opening_tip_raw:tip};
}
// Exact affordability: signed 1014058 keeps a separate wallet reserve and
// covers one opening plus the maximum currently quoted recovery fee. Older
// reviewed runtime policies retain the legacy duplicate reserve.
function requiredReserve(opening,recovery,adaptive=false){
 if(typeof opening!=='bigint'||typeof recovery!=='bigint'||opening<=0n||recovery<=0n)throw Error('FEE_QUOTE_UNVERIFIED');
 const fee=(adaptive?1n:2n)*(opening+recovery);
 return fee>50000000000000000n?fee:50000000000000000n;
}
module.exports={attribute,requiredReserve};
