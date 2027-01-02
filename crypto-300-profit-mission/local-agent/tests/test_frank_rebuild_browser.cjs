// Actual Chrome, shipped static assets, synthetic same-origin GET responses.
// No external requests, POSTs, listening port, production files, or active profile.
const assert = require('node:assert/strict');
const { chromium } = require(process.env.FRANK_PLAYWRIGHT_MODULE || 'playwright');
const { readFile, mkdir } = require('node:fs/promises');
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
    excerpt:'This public park opens at nine in the morning.'}]}:{origin:{version:1,creator_metadata:{links:{
      createdOn:'https://pump.fun/coin/'+mint,website:'https://project.example.org/'+mint}}},
    evidence:[{classification:'THIRD_PARTY_CLAIM',source_url:'https://pump.fun/coin/'+mint,
      response_sha256:'1'.repeat(64),excerpt:'Wrong launchpad.'}]},
  token_profile:{status:'OK',is_initialized:true},
  launch_identity:mint===a ? {version:1,pump:{status:'VERIFIED_CHAIN_STATE',creator:peer,bonding_curve:pool}}
    : {version:1,pump:{status:'NOT_APPLICABLE'},platform:'METEORA_DBC'},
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
const precisionReceipt = {...estimated, quantity:'0.'+'1'.repeat(50), currency:'SOL',paid:'0.4935',
  estimated_spent_usd:'0.'+'1234567890'.repeat(5), estimated_entry_price_usd:'0.'+'0'.repeat(49)+'7'};
const splitReceipt = fee => ({...buy,direction:'BUY',currency:null,paid:null,spent_usd:null,entry_price_usd:null,
  quantity:'5312504.872862',route_payment:{
    currency:'USDC',route_amount:'4979.75',wallet_amount:'5000',other_outflow:'20.25',
    matched_legs:[{paid:'680.029832',quantity:'746449.507882'}],residuals:[{mint:peer,quantity:'0.174779'}],
    residual_legs:[{input_amount:'4298.226243',via_mint:peer,via_received:'18.627688',via_spent:'18.452909',
      via_retained:'0.174779',quantity:'4566055.36498'}],
    dflow_fee_amount:fee,unassigned_route_outflow:'1.493925'}});
const pendingUsd = {mint:b,name:'补齐价格样例',signature:'4'.repeat(64),at:t-20,quantity:'10',paid:'1',currency:'SOL',
  usd_row_key:'a'.repeat(64)};
const pendingTwin = {...pendingUsd,name:'同笔另一交易行',quantity:'5',paid:'2',usd_row_key:'b'.repeat(64)};
const replenishedUsd = {...pendingUsd,estimated_spent_usd:'48.25',estimated_entry_price_usd:'4.825',
  usd_estimate_basis:'PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND'};
const replenishedTwin = {...pendingTwin,estimated_spent_usd:'96.50',estimated_entry_price_usd:'19.30',
  usd_estimate_basis:'PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND'};

(async () => {
  console.log('FRANK_CASE buys_and_ca start');
  const chrome = await chromium.launch({executablePath: process.env.FRANK_CHROME ||
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    args:['--disable-background-networking','--disable-sync','--host-resolver-rules=MAP * ~NOTFOUND']});
  try {
    const page = await chrome.newPage({viewport:{width:1390,height:930}});
    const clockStart = new Date('2026-01-01T12:00:00Z');
    await page.clock.install({time:clockStart});
    await page.clock.pauseAt(new Date(clockStart.getTime()+1000));
    const errors=[], forbidden=[], marketRequests=[], apiRequests=[], buyRefreshHeaders=[],buyRefreshCursors=[];
    const styleEvidence=process.env.FRANK_STYLE_EVIDENCE;
    if(styleEvidence) await mkdir(styleEvidence,{recursive:true});
    const captureStyle=async name=>{if(styleEvidence) await page.screenshot({path:join(styleEvidence,name+'.png'),animations:'disabled'});};
    page.on('pageerror', error=>errors.push(String(error)));
    await page.addInitScript(seed=>{
      localStorage.setItem('mission-meme-cluster-reports-v1',JSON.stringify(seed));
      localStorage.setItem('mission-meme-last-cluster-ca',seed[1].mint);
      globalThis.translationActivations=[];
      globalThis.LanguageDetector={
        availability:async()=> 'available',
        create:async()=>({detect:async()=>[{detectedLanguage:'en',confidence:1}]}),
      };
      globalThis.Translator={
        availability:async()=> 'available',
        create:async opts=>{
          translationActivations.push({source:opts.sourceLanguage,target:opts.targetLanguage,downloads:'monitor' in opts});
          return {translate:async text=>text==='This public park opens at nine in the morning.'?'公园早上九点开门。':''};
        },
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
        buyRefreshCursors.push(u.searchParams.get('cursor'));
        return json({status:'LOCAL_EVIDENCE_ONLY',next_cursor:null,usd_pending:initial,usd_refresh_cursor:initial ? 'usd.visible' : undefined,usd_retry_after_seconds:initial ? 124 : undefined,
          rows:u.searchParams.has('mint')?[]:[buy,unpriced,estimated,
            ...(initial?[pendingUsd,pendingTwin]:[replenishedTwin,replenishedUsd])]});
      }
      if (path==='/api/frank-buy-timeline') {
        assert.equal(u.searchParams.get('mint'),a);
        return json({status:'LOCAL_EVIDENCE_ONLY',mint:a,next_cursor:null,rows:[
          {...buy,direction:'BUY',paid:'1000.002333',swap_amounts:{
            currency:'USDC',dex_amount:'1000.002333',other_outflow:'0.000167',wallet_amount:'1000.0025'}},
          {...buy,direction:'SELL',received:'4',swap_amounts:{
            currency:'USDC',route_inflow:'4.05',route_outflow:'0.05',dex_amount:'4',other_outflow:'0.25',wallet_amount:'3.75'}},
          {...buy,direction:'BUY',currency:'SOL',paid:'0.01',swap_amounts:{
            currency:'SOL',dex_amount:'0.01',other_outflow:'0.000075001',wallet_amount:'0.010075001'}},
          {...buy,direction:'BUY',currency:null,paid:null,route_payment:{
            currency:'USDT',route_amount:'10',other_outflow:'0.075001',wallet_amount:'10.075001',
            residuals:[{mint:peer,quantity:'0.007831'}],matched_legs:[{paid:'4.203',quantity:'2.444979'}]}},
          {...precisionReceipt,direction:'BUY'},
          splitReceipt('1.493925'),splitReceipt('1.493924'),
          {...buy,direction:'SELL',received:null},
        ]});
      }
      if (path==='/api/frank-watch-metadata') return json({rows:[{mint:a,revision:0}]});
      if (path==='/api/frank-watch-metadata-events') return json({rows:[]});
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
    await page.locator('#frank-buy-rows tr').first().waitFor({state:'attached'});
    const pendingRow=page.getByRole('row',{name:/补齐价格样例/});
    const initialRow=await pendingRow.elementHandle();
    assert.equal(new URL(page.url()).hash,'#buys');
    require('./fixtures/frank_browser_proof.cjs')('buys_and_ca', await pendingRow.locator('[data-buy-usd]').allTextContents(), ['—','—']);
    assert.deepEqual(await pendingRow.locator('[data-buy-usd]').allTextContents(),['—','—']);
    await page.clock.fastForward(123_999);
    assert.deepEqual(buyRefreshHeaders,['1']);
    assert.equal(await page.locator('[data-frank-buy-key] .buy-usd-estimate').count(),0);
    await page.clock.runFor(1);
    await page.clock.resume();
    await waitText('#frank-buy-rows','$120.13');
    await waitText('#frank-buy-rows','$0.00000012');
    const buyText=await page.locator('#buys-view').innerText();
    assert.match(buyText,/已核实样例/);
    assert.doesNotMatch(buyText,/仅展示|证据齐全|枚数|USDC|SOL\b|滑点|路由|来源信号/);
    assert.equal(await page.getByRole('row',{name:/无美元价格样例/}).locator('.buy-value').filter({hasText:/—/}).count(),2);
    const estimates=page.getByRole('row',{name:/同秒换算样例/}).locator('.buy-usd-estimate');
    assert.deepEqual(await estimates.allTextContents(),['$0.49','$0.25']);
    assert.match(await estimates.first().getAttribute('title'),/并非美元实付/);
    const replenished=page.getByRole('row',{name:/补齐价格样例/});
    const twin=page.getByRole('row',{name:/同笔另一交易行/});
    await waitText('#frank-buy-rows','$48.25');
    assert.equal(new URL(page.url()).hash,'#buys');
    assert.equal(await initialRow.evaluate(el=>el.isConnected && el.textContent.includes('$48.25')),true);
    assert.deepEqual(await replenished.locator('.buy-usd-estimate').allTextContents(),['$48.25','$4.83']);
    assert.deepEqual(await twin.locator('.buy-usd-estimate').allTextContents(),['$96.5','$19.3']);
    assert.equal(await page.locator('#frank-buy-rows tr').count(),5);
    // The presentation-only theme must be visible on the real rendered DOM.
    assert.equal(await page.locator('.buy-ledger').evaluate(el=>getComputedStyle(el).borderRadius),'12px');
    assert.equal(await page.locator('.workspace-bar .view-tab.active').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 255, 255)');
    assert.equal(await page.locator('#frank-buy-filter .primary-btn').evaluate(el=>getComputedStyle(el).borderRadius),'8px');
    assert.equal(await page.evaluate(()=>getComputedStyle(document.body).backgroundImage),'none');
    assert.equal(await page.locator('.workspace-bar h1').evaluate(el=>getComputedStyle(el,'::before').content),'none');
    const checkFigures = async cells=>{
      assert.ok(await cells.count()>0);
      assert.ok(await cells.evaluateAll(els=>els.every(el=>{
        const css=getComputedStyle(el);
        return css.textAlign==='right' && css.fontVariantNumeric.includes('tabular-nums') &&
          ['400','500','600'].includes(css.fontWeight) && parseFloat(css.fontSize)>=13;
      })));
    };
    await checkFigures(page.locator('.buy-table .buy-value'));
    await page.emulateMedia({reducedMotion:'reduce'});
    assert.equal(await page.locator('#frank-buy-filter .primary-btn').evaluate(el=>getComputedStyle(el).transitionDuration),'0s');
    await page.emulateMedia({reducedMotion:'no-preference'});
    await captureStyle('buy-desktop');
    assert.deepEqual(buyRefreshHeaders,['1','1']);
    assert.deepEqual(buyRefreshCursors,[null,'usd.visible']);
    assert.deepEqual(apiRequests,['/api/frank-buys','/api/frank-buys']);
    assert.deepEqual(await page.locator('.view-tab').allTextContents(),['买入记录','CA 查询']);
    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(()=>document.activeElement.matches(':focus-visible')),true);
    await page.locator('#frank-buy-rows .buy-token-detail').first().click();
    const swaps=page.locator('#frank-buy-detail-rows tr');
    await swaps.last().waitFor();
    assert.equal(await swaps.count(),8);
    assert.match(await swaps.nth(0).innerText(),/兑换付 1,000\.0023 USDC\s+另转出 0\.00017 USDC\s+钱包净付 1,000\.0025 USDC/);
    assert.match(await swaps.nth(1).innerText(),/兑换收 4 USDC\s+另转出 0\.25 USDC\s+钱包净收 3\.75 USDC/);
    assert.match(await swaps.nth(2).innerText(),/兑换付 0\.01 SOL\s+另转出 0\.000075 SOL\s+钱包净付 0\.01 SOL/);
    const saleReceipt=swaps.nth(1).locator('details.trade-raw');
    await saleReceipt.locator('summary').click();
    assert.deepEqual(await saleReceipt.locator('dt').allInnerTexts(),
      ['路由内转入','路由内转出','兑换收','另转出','钱包净收','卖出数量']);
    assert.deepEqual((await saleReceipt.locator('dd').allInnerTexts()).slice(0,5),
      ['4.05 USDC','0.05 USDC','4 USDC','0.25 USDC','3.75 USDC']);
    await saleReceipt.locator('summary').click();
    const retained=await swaps.nth(3).innerText();
    assert.match(retained,/整笔兑换 10 USDT[\s\S]*钱包净付 10\.075 USDT[\s\S]*其中 4\.2 USDT → 2\.44 枚[\s\S]*单币成本 —/);
    assert.doesNotMatch(retained,/USDC|\$/);
    const feeRow=swaps.nth(5);
    assert.match(await feeRow.innerText(),/路由费 1\.49 USDC[\s\S]*单币成本 —/);
    assert.doesNotMatch(await feeRow.innerText(),/未分摊|\$/);
    await feeRow.locator('summary').click();
    assert.match(await feeRow.locator('details.trade-raw').innerText(),/路由费 1\.493925 USDC/);
    await feeRow.locator('summary').click();
    assert.match(await swaps.nth(6).innerText(),/未分摊 1\.49 USDC[\s\S]*单币成本 —/);
    assert.doesNotMatch(await swaps.nth(6).innerText(),/路由费|\$/);
    const missing=swaps.last().locator('td').nth(2);
    assert.equal(await missing.innerText(),'—\n原值');
    assert.deepEqual(await missing.locator('dt').allTextContents(),['卖出数量']);
    assert.deepEqual(await missing.locator('dd').allTextContents(),[buy.quantity+' 枚']);
    const receipt=swaps.first().locator('details.trade-raw');
    await receipt.locator('summary').click();
    assert.deepEqual(await receipt.locator('dd').allInnerTexts(),
      ['1000.002333 USDC','0.000167 USDC','1000.0025 USDC',buy.quantity+' 枚','120.125 USD','0.0000001234 USD/枚']);
    await checkFigures(page.locator('#frank-buy-detail-table :is(th,td):nth-child(3)'));
    const precise=swaps.nth(4).locator('details.trade-raw');
    await precise.locator('summary').click();
    assert.deepEqual((await precise.locator('dd').allTextContents()).slice(-3),[
      precisionReceipt.quantity+' 枚', precisionReceipt.estimated_spent_usd+' USD',
      precisionReceipt.estimated_entry_price_usd+' USD/枚']);
    assert.deepEqual(await precise.locator('[data-copy]').evaluateAll(nodes=>nodes.map(n=>n.dataset.copy)),
      [precisionReceipt.quantity,precisionReceipt.estimated_spent_usd,precisionReceipt.estimated_entry_price_usd]);
    for (const width of [320,390,620,1390]) {
      await page.setViewportSize({width,height:844});
      assert.ok(await page.locator('#frank-buy-detail').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
      assert.ok(await swaps.evaluateAll(els=>els.every(el=>[...el.cells].every(cell=>cell.scrollWidth<=cell.clientWidth+1))));
      assert.ok(await precise.locator('dd').evaluateAll(values=>values.every(value=>{
        const range=document.createRange();
        range.selectNodeContents(value);
        const rects=[...range.getClientRects()].filter(rect=>rect.width>0);
        return value.clientWidth>0 && new Set(rects.map(rect=>Math.round(rect.y))).size===1;
      })), 'raw decimals and units must stay together at width '+width);
      if(width===390 || width===1390) await captureStyle(width===390?'buy-detail-mobile':'buy-detail-desktop');
    }
    await page.locator('#frank-buy-detail-close').click();
    await page.setViewportSize({width:1390,height:930});
    await page.getByRole('button',{name:'CA 查询',exact:true}).click();
    assert.equal(await page.locator('#cluster-mint').inputValue(),'');
    assert.equal(await page.locator('#cluster-result').isVisible(),false);
    assert.equal(apiRequests.some(path=>path.startsWith('/api/cluster-')),false);
    await page.getByRole('button',{name:'买入记录',exact:true}).click();
    await page.locator('#frank-buy-rows').getByRole('button',{name:'查 CA'}).first().click();
    assert.equal(apiRequests.some(path=>path.startsWith('/api/cluster-')),false);
    assert.equal(await page.locator('#cluster-mint').inputValue(),a);
    assert.equal(await page.locator('h1').innerText(),'Meme 研究台');
    const choose=async mint=>{
      const history=page.locator('.workspace-history');
      if (!await history.evaluate(el=>el.open)) await history.locator('summary').click();
      await page.locator(`#cluster-reports [data-cluster-report="${jobs[mint]}"]`).click();
      await page.locator('#cluster-series-panel').waitFor({state:'visible',timeout:6000});
      assert.equal(await page.locator('#cluster-mint').inputValue(),mint);
      assert.equal(await page.locator('#cluster-series-panel').evaluate(el=>el.open),true);
      assert.equal(await page.locator('#cluster-holder-title').evaluate(el=>el.closest('details').open),true);
      assert.equal(await page.getByText('合约与交易池',{exact:true}).evaluate(el=>el.closest('details').open),true);
      assert.equal(await page.locator('#cluster-series-load').innerText(),'读取成交');
    };
    await choose(a);
    await page.waitForFunction(()=>document.querySelector('#cluster-summary .ca-token-avatar img')?.naturalWidth>0);
    assert.equal(await page.locator('#cluster-series-chart').count(),0);
    assert.deepEqual(marketRequests,[]);
    await captureStyle('ca-desktop');
    const launch=page.locator('.ca-launch-evidence');
    const launchLinks=launch.locator('a.ca-evidence-address');
    assert.equal(await launchLinks.count(),2);
    assert.equal(await launch.locator('.link-btn').count(),0);
    assert.equal(await launchLinks.first().getAttribute('href'),'https://solscan.io/account/'+pool);
    const linkStyle=await launchLinks.first().evaluate(el=>{
      const css=getComputedStyle(el);
      const brightness=rgb=>rgb.match(/[0-9]+/g).slice(0,3)
        .map((value,i)=>{
          const channel=Number(value)/255;
          const linear=channel<=0.04045 ? channel/12.92 : ((channel+0.055)/1.055)**2.4;
          return linear*[0.2126,0.7152,0.0722][i];
        }).reduce((sum,value)=>sum+value,0);
      const text=brightness(css.color);
      const surface=brightness(getComputedStyle(el.closest('.ca-launch-evidence')).backgroundColor);
      const contrast=(Math.max(text,surface)+0.05)/(Math.min(text,surface)+0.05);
      return {contrast,opacity:css.opacity,height:el.getBoundingClientRect().height};
    });
    assert.ok(linkStyle.contrast>=4.5);
    assert.equal(linkStyle.opacity,'1');
    assert.ok(linkStyle.height<28);
    assert.equal(await page.locator('#cluster-control').evaluate(el=>el.closest('section').hidden),true);
    const historyLabel=page.locator('.workspace-history > summary');
    await historyLabel.click();
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('.workspace-history').evaluate(el=>el.open),false);
    assert.equal(await historyLabel.evaluate(el=>el===document.activeElement),true);
    const loadTrades=()=>page.locator('#cluster-series-load').click();
    const story=page.locator('#cluster-narrative-popover');
    const storyLabel=story.locator('summary').first();
    const original=story.locator('#cluster-story a[href="https://example.test/translation-fixture"]');
    assert.equal(await page.locator('h2').filter({hasText:/^叙事$/}).count(),0);
    assert.equal(await page.locator('#cluster-story-language').count(),0);
    assert.equal(await page.getByRole('button',{name:'在本机翻译'}).count(),0);
    assert.equal(await original.isVisible(),false);
    assert.equal(await story.evaluate(el=>el.open),false);
    const visibleClosedFolds=await page.locator('#cluster-result details:not(.cluster-popover):visible:not([open])').count();
    assert.equal(visibleClosedFolds,0);
    const readSummaryStyle=locator=>locator.evaluate(el=>{
      const css=getComputedStyle(el), arrow=getComputedStyle(el,'::after');
      const node=[...el.childNodes].find(node=>node.nodeType===Node.TEXT_NODE&&node.textContent.trim());
      const range=document.createRange();
      range.selectNodeContents(node);
      const label=range.getBoundingClientRect(), target=el.getBoundingClientRect();
      return {centerError:Math.abs((label.left+label.right-target.left-target.right)/2),color:css.color,
        height:target.height,opacity:css.opacity,arrowWidth:arrow.width,arrowHeight:arrow.height,
        arrowColor:arrow.borderRightColor,arrowDirection:arrow.transform};
    });
    for (const locator of [historyLabel,page.locator('#cluster-series-panel > summary')]) {
      const style=await readSummaryStyle(locator);
      assert.ok(style.height>=36 && style.centerError<=2, JSON.stringify(style));
      assert.equal(style.opacity,'1');
      assert.match(style.color,/^rgb\(/);
      assert.equal(style.arrowWidth,'8px');
      assert.equal(style.arrowHeight,'8px');
      assert.equal(style.arrowColor,style.color);
    }
    const market=page.locator('#cluster-summary');
    const indicators=page.locator('#cluster-quick-check .ca-risk-indicators');
    const card=story.locator('.ca-narrative-body');
    const riskPosition=()=>indicators.evaluate(el=>[el,el.closest('.ca-notes')].map(n=>n.getBoundingClientRect().top+scrollY));
    const separated=(a,b)=>a.x+a.width<=b.x || b.x+b.width<=a.x || a.y+a.height<=b.y || b.y+b.height<=a.y;
    async function checkPosition(before) {
      assert.deepEqual(await riskPosition(),before);
      const panel=await card.boundingBox();
      assert.ok(panel && panel.width>100 && panel.height>60, JSON.stringify(panel));
      assert.ok(separated(panel,await market.boundingBox()),'market remains readable');
      assert.ok(separated(panel,await indicators.boundingBox()),'risk indicators remain readable');
    }
    const closedArrow=(await readSummaryStyle(storyLabel)).arrowDirection;
    assert.deepEqual(await page.evaluate(()=>translationActivations),[]);
    const riskBefore=await riskPosition();
    await storyLabel.hover();
    await original.waitFor({state:'visible'});
    await waitText('#cluster-story-translation','公园早上九点开门。',true);
    await checkPosition(riskBefore);
    await card.hover();
    await original.waitFor({state:'visible'});
    await page.locator('h1').hover();
    await card.waitFor({state:'hidden'});
    await storyLabel.click();
    await page.locator('h1').hover();
    assert.equal(await original.isVisible(),true);
    await checkPosition(riskBefore);
    assert.notEqual((await readSummaryStyle(storyLabel)).arrowDirection,closedArrow);
    await page.keyboard.press('Escape');
    assert.equal(await story.evaluate(el=>el.open),false);
    assert.equal(await storyLabel.evaluate(el=>el===document.activeElement),true);
    await page.keyboard.press('Enter');
    await original.waitFor({state:'visible'});
    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(()=>document.activeElement.id),'cluster-close-story');
    await page.keyboard.press('Enter');
    assert.equal(await storyLabel.evaluate(el=>el===document.activeElement),true);
    await storyLabel.click();
    await page.locator('h1').click();
    assert.equal(await story.evaluate(el=>el.open),false);
    assert.deepEqual(await page.evaluate(()=>translationActivations),[{source:'en',target:'zh',downloads:false}]);
    assert.deepEqual(marketRequests,[]);
    const tradesLabel=page.locator('#cluster-series-panel > summary');
    await tradesLabel.click();
    await tradesLabel.click();
    assert.deepEqual(marketRequests,[]);
    const directionPicker=page.locator('#cluster-series-side');
    assert.equal(await directionPicker.evaluate(el=>getComputedStyle(el).textAlignLast),'center');
    await loadTrades();
    await waitText('#cluster-series-trades td','$42',true);
    assert.equal(await page.locator('#cluster-series-load').innerText(),'刷新成交');
    assert.deepEqual(marketRequests,[{mint:a,pool}]);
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
    assert.doesNotMatch(await story.textContent(),/公园早上九点开门/);
    const nonPumpBefore=await riskPosition();
    await storyLabel.click();
    await story.locator('a[href="https://project.example.org/'+b+'"]').waitFor({state:'visible'});
    assert.equal(await story.locator('a[href*="pump.fun"]').count(),0);
    assert.doesNotMatch(await story.innerText(),/Wrong launchpad/);
    await checkPosition(nonPumpBefore);
    await page.keyboard.press('Escape');
    const risk=page.locator('#cluster-quick-check .ca-risk-indicators');
    await risk.waitFor({state:'visible'});
    for (const label of ['前十持仓','开盘买家','狙击','合约检查']) {
      assert.equal(await risk.getByText(label,{exact:true}).count(),1);
    }
    const riskText=await risk.innerText();
    assert.equal(await risk.getByText('无数据',{exact:true}).count(),3);
    assert.equal(await risk.locator('.ca-risk-indicator').filter({hasText:'合约检查'}).locator('dd').innerText(),'待核实');
    assert.doesNotMatch(riskText,/(?:^|\D)0(?:%|\s*个|\s*位|\s*人)/);
    assert.equal(await risk.evaluate(el=>Boolean(
      el.compareDocumentPosition(document.querySelector('#cluster-series-panel')) & Node.DOCUMENT_POSITION_FOLLOWING
    )),true);
    assert.equal(marketRequests.length,2);
    await loadTrades();
    await waitText('#cluster-series-trades td','$71',true);
    assert(!((await page.locator('#cluster-series-trades').textContent()).includes('$42')));
    await choose(a);
    assert.equal(marketRequests.length,3);
    await loadTrades();
    await waitText('#cluster-series-trades td','$42',true);
    assert.equal(marketRequests.length,4);
    assert.equal(apiRequests.filter(path=>path==='/api/cluster-market-series').length,0);
    for (const width of [390,320]) {
      await page.setViewportSize({width,height:844});
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
      await page.getByRole('button',{name:'买入记录'}).click();
      await waitText('#frank-buy-rows','$120.13');
      if(width===390) await captureStyle('buy-mobile');
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
      await page.getByRole('button',{name:'CA 查询'}).click();
      if(width===390) await captureStyle('ca-mobile');
      const before=await riskPosition();
      await storyLabel.click();
      await checkPosition(before);
      const popup=await story.locator('.ca-narrative-body').boundingBox();
      assert.ok(popup && popup.x>=0 && popup.x+popup.width<=width, JSON.stringify(popup));
      await page.keyboard.press('Escape');
    }
    const painted=()=>page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
    const view={width:740,height:350};
    await page.setViewportSize(view);
    await storyLabel.evaluate(el=>el.scrollIntoView({block:'center'}));
    await storyLabel.focus();
    const shortRisk=await riskPosition();
    await page.keyboard.press('Enter');
    await painted();
    await checkPosition(shortRisk);
    const visiblePanel=await card.boundingBox();
    assert.ok(visiblePanel.y>=0 && visiblePanel.y+visiblePanel.height<=view.height+1,JSON.stringify(visiblePanel));
    await page.keyboard.press('Escape');
    // Keep the popover pinned while the four values move into view in landscape.
    await storyLabel.click();
    await indicators.evaluate(el=>el.scrollIntoView({block:'end'}));
    await painted();
    await checkPosition(shortRisk);
    await page.keyboard.press('Escape');
    assert.deepEqual(forbidden,[]);
    assert.deepEqual(errors,[]);

  console.log('FRANK_CASE buys_and_ca done');
    await require('./test_frank_signals_browser.cjs')(chrome);
    await require('./test_frank_pending_browser.cjs')(chrome);
    await require('./test_frank_live_list_browser.cjs')(chrome);
    console.log(JSON.stringify({chrome:chrome.version(),evidence:'synthetic browser requests intercepted, no TCP listener',
      workspace_presentation:'PASS',signals_lazy_retry_and_polling:'PASS',precision_receipt_50_places:'PASS',reduced_motion:'PASS',frank_pending_scope:'PASS',non_pump_no_pump_link:'PASS',ca_notes_no_shift:'PASS',usd_original_row_updated:'PASS',
      unique_ca:2,frank_default:'PASS',usd_124_second_auto_recovery:'PASS',usd_estimate_label:'PASS',trade_on_demand_no_charts:'PASS',avatar_binding:'PASS',history_popover:'PASS',A_B_A:'PASS',narrative_popover:'PASS',manual_history_only:'PASS',default_folds_without_source:'PASS',installed_translation_only:'PASS',market_GET:marketRequests.length,mobile_320_390:'PASS',landscape_740x350:'PASS',control_label_alignment:'PASS',compact_ca_risk:'PASS',arrow_size_contrast:'PASS',keyboard_focus:'PASS',external_or_POST:0,page_errors:0}));
  } finally { await chrome.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
