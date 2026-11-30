// Actual Chrome, shipped static assets, synthetic same-origin GET responses.
// No external requests, POSTs, listening port, production files, or active profile.
const assert = require('node:assert/strict');
const { chromium } = require(process.env.FRANK_PLAYWRIGHT_MODULE || 'playwright');
const { readFile } = require('node:fs/promises');
const { join } = require('node:path');

const origin = 'http://127.0.0.254:8766';
const assetRoot = join(__dirname, '../mission_agent/mission_control/static');
const a = '1'.repeat(31)+'2', b = '1'.repeat(31)+'3';
const pool = '1'.repeat(31)+'4', peer = '1'.repeat(31)+'5', alternate = '1'.repeat(31)+'6';
const jobs = {[a]:'a'.repeat(32),[b]:'b'.repeat(32)};
const t = 1792683600;
const avatarUrl='https://cdn.dexscreener.com/cms/images/isolated-fixture.png';
const avatarPng=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jFT0AAAAASUVORK5CYII=', 'base64');
const report = mint => ({mint, ca_job_id:jobs[mint], observed_at:t, query_scope:'overview',
  coverage:{}, metrics:{}, assessment:{}, holders:[], limitations:[], transaction_errors:[],
  narrative:mint===a?{evidence:[{classification:'THIRD_PARTY_CLAIM',
    source_url:'https://example.test/translation-fixture',response_sha256:'f'.repeat(64),
    excerpt:'This public park opens at nine in the morning.'}]}:undefined,
  token_profile:{status:'OK',is_initialized:true},
  token_avatar:{mint: a,url:avatarUrl,source:'DEXSCREENER_API'},
  market:{status:'OK',chain:'solana',mint,name:mint===a?'合成样本甲':'合成样本乙',
    main_pair:{pair_address:pool,base_address:mint,quote_address:peer},
    pool_candidates:[{pair_address:alternate,base_address:mint,quote_address:peer}]}});
const trades = (mint,selectedPool) => ({mint,job_id:jobs[mint],pool:selectedPool,
  source:'GECKOTERMINAL_PUBLIC_API',currency:'USD',
  trades:{status:'OK',observed_at:t,coverage:{},rows:[
    {wallet:peer,side:'BUY',quantity:'1000.002333',usd_amount:mint===a?'42':'71',price_usd:'0.008319757381',
      at:t,signature:'1'.repeat(64)},
  ]}});
const buy = {mint:a,name:'已核实样例',signature:'1'.repeat(64),at:t,
  quantity:'1234567.12345',paid:'0.00000001',currency:'USDC',spent_usd:'120.125',entry_price_usd:'0.0000001234'};
const unpriced = {mint:b,name:'无美元价格样例',signature:'2'.repeat(64),at:t-10,quantity:'700',paid:'2',currency:'SOL'};

const estimated = {mint:a,name:'同秒换算样例',signature:'3'.repeat(64),at:t-15,
  spent_usd:null,entry_price_usd:null,estimated_spent_usd:'0.4935',estimated_entry_price_usd:'0.24675',
  usd_estimate_basis:'PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND'};
const pendingUsd = {mint:b,name:'补齐价格样例',signature:'4'.repeat(64),at:t-20,quantity:'10',paid:'1',currency:'SOL',
  usd_row_key:'a'.repeat(64)};
const pendingTwin = {...pendingUsd,name:'同笔另一交易行',quantity:'5',paid:'2',usd_row_key:'b'.repeat(64)};
const replenishedUsd = {...pendingUsd,estimated_spent_usd:'48.25',estimated_entry_price_usd:'4.825',
  usd_estimate_basis:'PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND'};
const replenishedTwin = {...pendingTwin,estimated_spent_usd:'96.50',estimated_entry_price_usd:'19.30',
  usd_estimate_basis:'PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND'};

(async () => {
  const chrome = await chromium.launch({executablePath: process.env.FRANK_CHROME ||
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    args:['--disable-background-networking','--disable-sync','--host-resolver-rules=MAP * ~NOTFOUND']});
  try {
    const page = await chrome.newPage({viewport:{width:1390,height:930}});
    const errors=[], forbidden=[], marketRequests=[], apiRequests=[], buyRefreshHeaders=[];
    page.on('pageerror', error=>errors.push(String(error)));
    await page.addInitScript(seed=>{
      localStorage.setItem('mission-meme-cluster-reports-v1',JSON.stringify(seed));
      globalThis.translationActivations=[];
      globalThis.LanguageDetector=undefined;
      globalThis.Translator={
        create:opts=>{
          translationActivations.push({active:navigator.userActivation.isActive,trusted:globalThis.storyClickTrusted,source:opts.sourceLanguage,target:opts.targetLanguage});
          opts.monitor({addEventListener:(event,callback)=>{
            if (event==='downloadprogress') callback({loaded:0.42});
          }});
          return new Promise(resolve=>{globalThis.releaseTranslation=()=>resolve({
            translate:async text=>text==='This public park opens at nine in the morning.'?'公园早上九点开门。':'',
          });});
        }
      };
    },[a,b].map(mint=>({id:jobs[mint],mint,observed_at:t,scope:'overview'})));
    await page.route('**/*', async route => {
      const req=route.request(), u=new URL(req.url()), path=u.pathname;
      if (req.url()===avatarUrl && req.method()==='GET')
        return route.fulfill({contentType:'image/png',body:avatarPng});
      if (u.origin!==origin || req.method()!=='GET') {
        forbidden.push([req.method(),u.origin,path]); return route.abort();
      }
      const json=data=>route.fulfill({json:data});
      if (path.startsWith('/api/')) apiRequests.push(path);
      if (path==='/api/frank-buys') {
        const initial=buyRefreshHeaders.length===0;
        buyRefreshHeaders.push(req.headers()['x-frank-usd-refresh']);
        return json({status:'LOCAL_EVIDENCE_ONLY',next_cursor:null,usd_pending:initial,
          rows:u.searchParams.has('mint')?[]:[buy,unpriced,estimated,
            ...(initial?[pendingUsd,pendingTwin]:[replenishedTwin,replenishedUsd])]});
      }
      if (path==='/api/cluster-latest') {
        const mint=u.searchParams.get('mint');
        return json(u.searchParams.get('job_id')===jobs[mint] && jobs[mint] ? report(mint):null);
      }
      if (path==='/api/cluster-market-trades') {
        const mint=u.searchParams.get('mint'), selectedPool=u.searchParams.get('pool');
        assert.deepEqual([...u.searchParams.keys()].sort(),['job_id','mint','pool']);
        marketRequests.push({mint,pool:selectedPool});
        return json(trades(mint,selectedPool));
      }
      if (path==='/' || /^\/static\/[\w.-]+$/.test(path)) {
        const type=path==='/'?'text/html':path.endsWith('.js')?'application/javascript':path.endsWith('.css')?'text/css':'text/plain';
        return route.fulfill({contentType:type,body:await readFile(join(assetRoot,path==='/'?'index.html':path.split('/').at(-1)))});
      }
      return route.fulfill({status:404,body:''});
    });
    const waitText = (selector, text, exact=false) => page.waitForFunction(([selector,text,exact]) =>
      [...document.querySelectorAll(selector)].some(el=>exact?el.textContent.trim()===text:el.textContent.includes(text)),
      [selector,text,exact],{timeout:6000});

    await page.goto(origin+'/',{waitUntil:'domcontentloaded'});
    await waitText('#frank-buy-rows','$120.13');
    await waitText('#frank-buy-rows','$0.00000012');
    const buyText=await page.locator('#buys-view').innerText();
    assert.match(buyText,/已核实样例/);
    assert.doesNotMatch(buyText,/仅展示|证据齐全|枚数|USDC|SOL\b|滑点|路由|来源信号/);
    assert.equal(await page.getByRole('row',{name:/无美元价格样例/}).locator('.buy-value').filter({hasText:/—/}).count(),2);
    const estimates=page.getByRole('row',{name:/同秒换算样例/}).locator('.buy-usd-estimate');
    assert.deepEqual(await estimates.allTextContents(),['≈$0.49','≈$0.25']);
    assert.match(await estimates.first().getAttribute('title'),/并非美元实付/);
    const replenished=page.getByRole('row',{name:/补齐价格样例/});
    const twin=page.getByRole('row',{name:/同笔另一交易行/});
    await waitText('#frank-buy-rows','≈$48.25');
    assert.deepEqual(await replenished.locator('.buy-usd-estimate').allTextContents(),['≈$48.25','≈$4.83']);
    assert.deepEqual(await twin.locator('.buy-usd-estimate').allTextContents(),['≈$96.5','≈$19.3']);
    assert.equal(await page.locator('#frank-buy-rows tr').count(),5);
    assert.deepEqual(buyRefreshHeaders,['1','1']);
    assert.deepEqual(apiRequests,['/api/frank-buys','/api/frank-buys']);
    assert.deepEqual(await page.locator('.view-tab').allTextContents(),['买入记录','CA 查询']);
    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(()=>document.activeElement.matches(':focus-visible')),true);
    await page.locator('#frank-buy-rows').getByRole('button',{name:'查 CA'}).first().click();
    assert.equal(await page.locator('#cluster-mint').inputValue(),a);
    assert.equal(await page.locator('h1').innerText(),'Meme 研究台');
    const choose=async mint=>{
      const history=page.locator('.workspace-history');
      if (!await history.evaluate(el=>el.open)) await history.locator('summary').click();
      await page.locator(`#cluster-reports [data-cluster-report="${jobs[mint]}"]`).click();
      await page.locator('#cluster-series-panel').waitFor({state:'visible',timeout:6000});
      assert.equal(await page.locator('#cluster-mint').inputValue(),mint);
      assert.equal(await page.locator('#cluster-series-panel').evaluate(el=>el.open),false);
    };
    await choose(a);
    await page.waitForFunction(()=>document.querySelector('#cluster-summary .ca-token-avatar img')?.naturalWidth>0);
    assert.equal(await page.locator('#cluster-series-chart').count(),0);
    assert.deepEqual(marketRequests,[]);
    const historyLabel=page.locator('.workspace-history > summary');
    await historyLabel.click();
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('.workspace-history').evaluate(el=>el.open),false);
    assert.equal(await historyLabel.evaluate(el=>el===document.activeElement),true);
    const openTrades=()=>page.locator('#cluster-series-panel > summary').click();
    await openTrades();
    await waitText('#cluster-series-trades td','$42',true);
    assert.deepEqual(marketRequests,[{mint:a,pool}]);
    const translate=page.getByRole('button',{name:'在本机翻译'});
    const original=page.locator('#cluster-story a[href="https://example.test/translation-fixture"]');
    assert.equal(await original.isVisible(),true);
    assert.deepEqual(await page.evaluate(()=>translationActivations),[]);
    await translate.evaluate(el=>el.addEventListener('click',event=>{globalThis.storyClickTrusted=event.isTrusted;},{capture:true}));
    await page.getByLabel('原文语言').selectOption('en');
    await translate.click();
    await waitText('#cluster-story-translate-status','42%');
    assert.equal(await translate.isDisabled(),true);
    assert.deepEqual(await page.evaluate(()=>translationActivations),[{active:true,trusted:true,source:'en',target:'zh'}]);
    await page.evaluate(()=>releaseTranslation());
    await waitText('#cluster-story-translation','公园早上九点开门。',true);
    assert.equal(await page.locator('#cluster-story-translation-label').isVisible(),true);
    assert.equal(await original.isVisible(),true);
    const sourceLabel=page.locator('.ca-source-popover > summary');
    await sourceLabel.click();
    assert.equal(await page.locator('#cluster-narrative').isVisible(),true);
    await page.locator('h1').click();
    assert.equal(await page.locator('#cluster-narrative').isVisible(),false);
    await page.locator('#cluster-series-side').selectOption('SELL');
    await waitText('#cluster-series-trades','当前范围没有可展示的成交');
    await page.locator('#cluster-series-side').selectOption('ALL');
    await page.locator('#cluster-series-trades [data-trade-wallet]').click();
    assert.equal(await page.locator('#cluster-series-wallet').inputValue(),peer);
    assert.equal(marketRequests.length,1);

    await page.locator('#cluster-series-pool').selectOption(alternate);
    await waitText('#cluster-series-trades td','$42',true);
    assert(marketRequests.some(row=>row.pool===alternate && row.mint===a));
    await choose(b);
    assert.equal(await page.locator('#cluster-summary .ca-token-avatar img').count(),0);
    assert.equal(marketRequests.length,2);
    await openTrades();
    await waitText('#cluster-series-trades td','$71',true);
    assert(!((await page.locator('#cluster-series-trades').textContent()).includes('$42')));
    await choose(a);
    assert.equal(marketRequests.length,3);
    await openTrades();
    await waitText('#cluster-series-trades td','$42',true);
    assert.equal(marketRequests.length,4);
    assert.equal(apiRequests.filter(path=>path==='/api/cluster-market-series').length,0);
    for (const width of [390,320]) {
      await page.setViewportSize({width,height:844});
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
      await page.getByRole('button',{name:'买入记录'}).click();
      await waitText('#frank-buy-rows','$120.13');
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
      await page.getByRole('button',{name:'CA 查询'}).click();
    }
    assert.deepEqual(forbidden,[]);
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({chrome:chrome.version(),evidence:'synthetic browser requests intercepted, no TCP listener',
      unique_ca:2,frank_default:'PASS',usd_estimate_label:'PASS',trade_on_demand_no_charts:'PASS',avatar_binding:'PASS',history_popover:'PASS',A_B_A:'PASS',local_translation_mock_activation:'PASS',market_GET:marketRequests.length,mobile_320_390:'PASS',keyboard_focus:'PASS',external_or_POST:0,page_errors:0}));
  } finally { await chrome.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
