// Isolated main-page flow with intercepted GETs and no running dashboard.
const assert = require('node:assert/strict');
const { readFile } = require('node:fs/promises');
const { join } = require('node:path');

module.exports = async function testPendingScope(chrome) {
  console.log('FRANK_CASE pending start');
  const origin = 'http://127.0.0.254:8766';
  const assets = join(__dirname, '../mission_agent/mission_control/static');
  const mint = '2'.repeat(32), second = '3'.repeat(32);
  const buy = {at:1792683600, mint, signature:'2'.repeat(64), direction:'BUY', quantity:'123456.789012',
    paid:'1000.002333', currency:'USDC', name:null, pending_reason:'暂无收录，待补查'};
  const sale = {...buy, signature:'3'.repeat(64), direction:'SELL', received:'0.000046332'};
  const unknown = {...buy, mint:second, signature:'4'.repeat(64), name:'<未分类>',
    paid:null, currency:null, pending_reason:'缺少分类凭证'};
  const classified = {...buy, mint:'4'.repeat(32), name:'已确认样例', spent_usd:'1.23'};
  const base = {status:'LOCAL_EVIDENCE_ONLY', scanner_coverage:'CAUGHT_UP', next_cursor:null};
  const pending = {...base, scope:'pending'};
  const requests=[], unexpected=[], errors=[];
  let slow, wrongScope=false;
  const page = await chrome.newPage({viewport:{width:1300,height:780}});
  page.setDefaultTimeout(6000);
  page.on('pageerror',error=>errors.push(String(error)));
  await page.route('**/*',async route=>{
    const req=route.request(), url=new URL(req.url()), path=url.pathname;
    if (url.origin===origin && req.method()==='GET') {
      if (path==='/' || /^\/static\/[\w.-]+$/.test(path)) {
        const type = path==='/' ? 'text/html' : path.endsWith('.js') ? 'application/javascript' : 'text/css';
        return route.fulfill({contentType:type,body:await readFile(join(assets,path==='/'?'index.html':path.split('/').at(-1)))});
      }
      const query=Object.fromEntries(url.searchParams);
      requests.push({path,query,refresh:req.headers()['x-frank-usd-refresh']});
      const respond=json=>route.fulfill({json});
      if (path==='/api/frank-buys') {
        if (!query.scope || wrongScope) return respond({...base, rows:[classified],usd_pending:true,usd_retry_after_seconds:30});
        if (slow) { slow(route); return; }
        if (query.mint===second) return respond({...pending, rows:[]});
        if (query.cursor==='older') return respond({...pending, rows:[unknown]});
        // A stray price refresh hint must never arm a timer for pending rows.
        return respond({...pending, rows:[buy], next_cursor:'older', usd_pending:true});
      }
      if (path==='/api/frank-buy-timeline') {
        return respond({...pending, mint, ...(query.cursor==='history' ? {rows:[sale]} :
          {rows:[{...buy,entry_price_usd:'0.00081357913579135791357913579135791357913579135791357'}],next_cursor:'history'})});
      }
      if (path==='/api/frank-watch-metadata') return respond({rows:[{mint,revision:0}]});
    }
    unexpected.push([req.method(),path]);
    return route.abort();
  });
  const rows=page.locator('#frank-buy-rows tr'), history=page.locator('#frank-buy-detail-rows tr');
  const waiting=page.getByRole('button',{name:'待核',exact:true});
  const checked=page.getByRole('button',{name:'已确认 Meme',exact:true});
  const submit=page.getByRole('button',{name:'筛选',exact:true});
  const search=page.locator('#frank-buy-mint'), days=page.locator('#frank-buy-days');
  const paint=()=>page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
  try {
    await page.clock.install();
    await page.goto(origin+'/#pending');
    await rows.first().waitFor();
    await page.clock.fastForward(10000);
    await paint();
    assert.deepEqual(requests,[{path:'/api/frank-buys', query:{days:'all',scope:'pending'}, refresh:undefined}]);
    assert.equal(await waiting.getAttribute('aria-pressed'),'true');
    assert.equal(await rows.first().locator('.buy-token-detail').textContent(),'222222…22222');
    assert.match(await rows.first().innerText(),/1,000\.0023 USDC/);
    assert.match(await rows.first().innerText(),/暂无收录，待补查/);
    assert.equal(await rows.locator('[data-cluster-ca],[data-buy-usd]').count(),0);
    assert.equal(await rows.getByRole('link',{name:'原交易'}).getAttribute('href'),'https://solscan.io/tx/'+buy.signature);
    assert.equal(await rows.getByRole('button',{name:'复制 CA'}).count(),1);
    await page.locator('#frank-buy-more').click();
    await rows.nth(1).waitFor();
    assert.deepEqual(requests.at(-1).query,{scope:'pending',days:'all',cursor:'older'});
    assert.equal(await rows.nth(1).locator('.buy-token-detail').textContent(),'<未分类>');
    assert.equal(await rows.nth(1).locator('.buy-value').innerText(),'—');
    for (const width of [320,390,740,761,1300]) {
      await page.setViewportSize({width,height:810});
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    }
    const originLink=rows.first().getByRole('link',{name:'原交易'});
    await originLink.hover();
    const link = await originLink.evaluate(el=>{
      const {color,backgroundColor,opacity,fontSize}=getComputedStyle(el);
      return {color,backgroundColor,opacity,fontSize};
    });
    const luminance=rgb=>rgb.map(x=>x/255).reduce((sum,value,i)=>
      sum+[0.2126,0.7152,0.0722][i]*(value<=0.04045 ? value/12.92 : ((value+0.055)/1.055)**2.4),0);
    const contrast=(ink,surface)=>(luminance(surface)+.05)/(luminance(ink)+.05);
    assert.equal(link.opacity,'1');
    assert.ok(parseFloat(link.fontSize)>=13);
    assert.match(link.color,/^rgb\(/);
    assert.match(link.backgroundColor,/^rgb\(/);
    // Keep the actual text at least as readable as the previous hover state.
    assert.ok(contrast(link.color.match(/\d+/g),link.backgroundColor.match(/\d+/g))>=
      contrast([23,75,78],[245,246,243]),JSON.stringify(link));
    await rows.first().locator('.buy-token-detail').click();
    await history.first().waitFor();
    assert.match(await history.first().innerText(),/付 1,000\.0023 USDC/);
    await page.locator('#frank-buy-detail-more').click();
    await history.nth(1).waitFor();
    assert.match(await history.nth(1).innerText(),/收 0\.000046 USDC/);
    assert.deepEqual(requests.filter(x=>x.path==='/api/frank-buy-timeline').map(x=>x.query),
      [{scope:'pending',mint},{scope:'pending',mint,cursor:'history'}]);
    await history.first().locator('.trade-raw summary').click();
    for (const width of [1360, 601, 390, 320]) {
      await page.setViewportSize({width,height:810});
      const box=page.locator('#frank-buy-detail');
      assert.ok(await box.evaluate(e=>e.scrollWidth<=e.clientWidth+1), 'receipt exceeds dialog at '+width);
      const wrapped=await history.evaluateAll(trs=>trs.flatMap(tr=>[...tr.cells].slice(0,2)).some(cell=>{
        const range=document.createRange();
        range.selectNodeContents(cell.querySelector('time') || cell);
        return range.getClientRects().length>1;
      }));
      assert.equal(wrapped,false,'timestamp or direction wrapped at '+width);
    }
    await page.setViewportSize({width:1300,height:780});
    await page.keyboard.press('Escape');
    await days.selectOption('30');
    await search.fill(second);
    await submit.click();
    await page.getByText('这段时间没有待核买入记录。').waitFor();
    assert.deepEqual(requests.at(-1).query,{scope:'pending',days:'30',mint:second});
    await search.fill(mint);
    const delayed=new Promise(resolve=>{slow=resolve;});
    await submit.click();
    const late=await delayed;
    slow=null;
    await checked.click();
    await rows.filter({hasText:'已确认样例'}).waitFor();
    assert.deepEqual(requests.at(-1),{path:'/api/frank-buys',query:{days:'7'},refresh:'1'});
    assert.equal(await search.inputValue(),'');
    assert.match(await rows.first().innerText(),/\$1\.23/);
    const completed=page.waitForEvent('requestfinished',req=>req.url()===late.request().url());
    await late.fulfill({json:{...pending,rows:[buy]}});
    await completed;
    await paint();
    assert.equal(await rows.count(),1);
    assert.equal(await rows.locator('.buy-reason').count(),0);
    wrongScope=true;
    await waiting.click();
    await page.getByText('加载失败，请重试。',{exact:true}).waitFor();
    assert.equal(await rows.count(),0);
    wrongScope=false;
    await submit.click();
    await rows.first().waitFor();
    assert.deepEqual(requests.at(-1).query,{scope:'pending',days:'30',mint});
    require('./fixtures/frank_browser_proof.cjs')('pending', requests.at(-1).query, {scope:'pending',days:'30',mint});
    assert.ok(requests.filter(x=>x.query.scope==='pending').every(x=>x.refresh===undefined));
    assert.equal(new URL(page.url()).hash,'#pending');
    const settled=requests.length;
    await page.clock.fastForward(60000);
    await paint();
    assert.equal(requests.length,settled,'old verified timer must not fire after switching to pending');
    assert.match(await rows.first().innerText(),/暂无收录，待补查/);
    await page.close();
    assert.equal(page.isClosed(),true);
    assert.equal(requests.length,settled);
    assert.deepEqual(unexpected,[]);
    assert.deepEqual(errors,[]);
  console.log('FRANK_CASE pending done');

  } finally { if (!page.isClosed()) await page.close(); }
};
