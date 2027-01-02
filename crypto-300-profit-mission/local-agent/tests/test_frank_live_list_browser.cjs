// Real Chrome / actual static UI / isolated synthetic read-only page snapshots.
const assert=require('node:assert/strict');
const {readFile}=require('node:fs/promises');
const {join}=require('node:path');
module.exports=async function testFrankLiveList(chrome) {
  console.log('FRANK_CASE live_list start');
  const origin='http://127.0.0.254:8766',assets=join(__dirname,'../mission_agent/mission_control/static');
  const mint='2'.repeat(32),at=1792683600;
  const make=(key,name,offset=0,signature='3'.repeat(64))=>({mint,name,at:at+offset,signature,paid:'1',currency:'USDC',
    spent_usd:'1',entry_price_usd:'1',list_row_key:key.repeat(64),usd_row_key:key.repeat(64)});
  const A=make('a','同秒甲'),B=make('b','同秒乙'),C=make('c','较早丙',-1),D=make('d','较早丁',-2),N=make('e','新增',1),X=make('f','不可发布部分',2);
  let phase=0, pendingGate=null;const requests=[],errors=[],forbidden=[];
  const page=await chrome.newPage({viewport:{width:1390,height:930}});
  page.on('pageerror',e=>errors.push(String(e)));
  await page.route('**/*',async route=>{
    const request=route.request(),u=new URL(request.url());
    if(u.origin!==origin||request.method()!=='GET'){forbidden.push(request.method());return route.abort()}
    if(u.pathname==='/'||/^\/static\/[\w.-]+$/.test(u.pathname))return route.fulfill({contentType:u.pathname==='/'?'text/html':u.pathname.endsWith('.js')?'application/javascript':'text/css',body:await readFile(join(assets,u.pathname==='/'?'index.html':u.pathname.split('/').at(-1)))});
    if(u.pathname!=='/api/frank-buys'){forbidden.push(u.pathname);return route.abort()}
    const scope=u.searchParams.get('scope'),cursor=u.searchParams.get('cursor'),refresh=request.headers()['x-frank-usd-refresh'];requests.push({scope,cursor,refresh,phase});
    const answer=(rows,next=null)=>route.fulfill({json:{status:'LOCAL_EVIDENCE_ONLY',list_refresh_supported:true,as_of:at+phase,rows,next_cursor:next, ...(scope?{scope}:{})}});
    if(scope==='pending') {
      if(pendingGate && !refresh){await pendingGate;}
      return answer(phase>=2?[{...B,pending_reason:'分类待核'}]:[]);
    }
    if(phase===5) return answer([A,A]);
    if(phase===6) return route.fulfill({json:{status:'LOCAL_EVIDENCE_ONLY',list_refresh_supported:true,
      as_of:at+6,scanner_notice:'RECHECK_PENDING',rows:[N,{...A,spent_usd:'3'},C,D]}});
    if(phase===7) return route.fulfill({json:{status:'LOCAL_EVIDENCE_ONLY',list_refresh_supported:true,
      as_of:at+7,scanner_coverage:'CATCHING_UP',rows:[N,A,C,D]}});
    if(phase===0) return cursor?answer([C,D]):answer([A,B],'old-page');
    if(phase===1) return cursor==='new-2'?answer([B,C],'new-3'):cursor==='new-3'?answer([D]):answer([N,A],'new-2');
    if(phase===2) return cursor?answer([C,D]):answer([N,A],'new-2');
    if(phase===3) return cursor?route.fulfill({status:503,json:{error:'LOCAL_BUY_SOURCE_UNAVAILABLE'}}):answer([X,N],'broken-next');
    return cursor?answer([C,D]):answer([N,A],'new-2');
  });
  const rows=page.locator('#frank-buy-rows tr');const keys=()=>rows.evaluateAll(rs=>rs.map(r=>r.dataset.frankListKey));
  const chunk=async n=>page.waitForFunction(count=>document.querySelectorAll('#frank-buy-rows tr').length===count,n);
  try {
    await page.clock.install();await page.goto(origin+'/');await chunk(2);
    const oldA=await rows.first().elementHandle();
    await page.locator('#frank-buy-more').click();await chunk(4);
    const firstRead=requests.length;phase=1;
    await page.clock.fastForward(30000);await chunk(5);
    assert.deepEqual(await keys(),[N,A,B,C,D].map(x=>x.list_row_key));
    assert.equal(await oldA.evaluate(el=>el.isConnected),true);
    assert.deepEqual(requests.slice(firstRead).map(x=>x.cursor),[null,'new-2','new-3']);
    assert.ok(requests.slice(firstRead).every(x=>x.refresh===undefined));
    await page.evaluate(()=>refreshFrankBuyList());
    assert.deepEqual(await keys(),[N,A,B,C,D].map(x=>x.list_row_key));
    phase=2;await page.evaluate(()=>refreshFrankBuyList());await chunk(4);
    assert.deepEqual(await keys(),[N,A,C,D].map(x=>x.list_row_key));
    phase=3;await page.evaluate(()=>refreshFrankBuyList());
    assert.deepEqual(await keys(),[N,A,C,D].map(x=>x.list_row_key),'failed subsequent page must not replace old snapshot');
    const status=page.locator('#frank-buy-status');
    assert.match(await status.innerText(),/更新中断 · 上次成功 .+/);
    phase=5;await page.evaluate(()=>refreshFrankBuyList());
    assert.deepEqual(await keys(),[N,A,C,D].map(x=>x.list_row_key));
    assert.match(await status.innerText(),/更新中断/);
    await page.locator('.buy-token-detail').nth(1).focus();
    phase=6;await page.evaluate(()=>refreshFrankBuyList());
    assert.match(await status.innerText(),/延迟签名复查/);
    assert.equal(await page.evaluate(()=>document.activeElement.closest('tr')?.dataset.frankListKey),A.list_row_key);
    phase=7;await page.evaluate(()=>refreshFrankBuyList());
    assert.match(await status.innerText(),/尚未追平/);
    phase=4;await page.getByRole('button',{name:'待核',exact:true}).click();await chunk(1);
    assert.deepEqual(await keys(),[B.list_row_key]);
    assert.equal(await status.textContent(),'');
    require('./fixtures/frank_browser_proof.cjs')('live_list', await keys(), [B.list_row_key]);
    let release,arrived;pendingGate=new Promise(resolve=>release=resolve);
    const observed=page.waitForRequest(req=>req.url().includes('scope=pending'));
    const oldPoll=page.evaluate(()=>refreshFrankBuyList());await observed;
    await page.getByRole('button',{name:'已确认 Meme',exact:true}).click();await chunk(2);
    release();await oldPoll;pendingGate=null;
    assert.deepEqual(await keys(),[N,A].map(x=>x.list_row_key),'out-of-order pending poll must not alter confirmed filter');
    assert.deepEqual(errors,[]);assert.deepEqual(forbidden,[]);
    assert.ok(requests.filter(x=>x.scope==='pending').every(x=>x.refresh===undefined));
  console.log('FRANK_CASE live_list done');

    console.log('PASS: live list stable same-second rows, new buy, scope migration, complete paging, partial snapshot rejection and delayed scope isolation; cached GET only');
  } finally {await page.close()}
};
if(require.main===module){const {chromium}=require(process.env.FRANK_PLAYWRIGHT_MODULE||'playwright');(async()=>{
 const browser=await chromium.launch({executablePath:process.env.FRANK_CHROME||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',args:['--disable-background-networking','--disable-sync','--host-resolver-rules=MAP * ~NOTFOUND']});try{await module.exports(browser)}finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1})}
