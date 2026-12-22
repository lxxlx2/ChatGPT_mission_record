// Actual Chrome acceptance, localhost and synthetic data only. Explicitly opt-in.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {mkdtempSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join} = require('node:path');
const {once} = require('node:events');
const readline = require('node:readline');
const {chromium} = require(process.env.FRANK_PLAYWRIGHT_MODULE || 'playwright');

async function run() {
  const profile = mkdtempSync(join(tmpdir(), 'frank-parallel-ca-chrome-'));
  const child = spawn(process.env.FRANK_PYTHON || 'python3',
    ['-I', '-B', join(__dirname, 'fixtures/frank_parallel_ca_browser_server.py')],
    {env:{PATH:process.env.PATH, LANG:'en_US.UTF-8'}, stdio:['pipe','pipe','inherit']});
  child.stdin.on('error', ()=>{});
  const done = once(child, 'exit');
  const lines = readline.createInterface({input:child.stdout});
  const watchdog = setTimeout(()=>child.kill('SIGTERM'), 70000);
  let context;
  try {
    const [line] = await Promise.race([once(lines, 'line'), done.then(()=>{throw Error('fixture exited before ready');})]);
    const config = JSON.parse(line), {port, mint_a, mint_b, owner, pool_b} = config;
    assert.ok(port && ![8765,8766].includes(port));
    const origin = 'http://127.0.0.1:'+port;
    const read = async path=>{
      const response = await fetch(origin+path);
      assert.equal(response.status, 200);
      return response.json();
    };
    const denied = [], pages = [], requests = [];
    context = await chromium.launchPersistentContext(profile, {
      executablePath:process.env.FRANK_CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
      headless:true, serviceWorkers:'block',
      args:['--disable-background-networking','--disable-component-update','--disable-sync','--no-first-run',
        '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']
    });
    await context.route('**/*', route=>{
      const request=route.request(), url=new URL(request.url()), method=request.method();
      if (url.origin!==origin || !['GET','POST'].includes(method) ||
          (method==='POST' && url.pathname!=='/api/cluster-analysis')) {
        denied.push(method+':outside fixture');
        return route.abort();
      }
      requests.push({method,path:url.pathname,query:url.search});
      return route.continue();
    });
    async function pageFor(mint) {
      const page = await context.newPage();
      page.setDefaultTimeout(10000);
      page.on('pageerror', error=>pages.push(error.message));
      await page.goto(origin+'/#cluster');
      await page.locator('#cluster-submit').waitFor({state:'visible'});
      await page.locator('#cluster-mint').fill(mint);
      return page;
    }
    async function submit(page, locator, expectation) {
      const pending=page.waitForResponse(response=>response.url()===origin+'/api/cluster-analysis' &&
        response.request().method()==='POST');
      await locator.click();
      const response=await pending;
      assert.equal(response.status(),202);
      const job=await response.json();
      for(const [key,value] of Object.entries(expectation)) assert.equal(job[key],value);
      return job;
    }
    const first=await pageFor(mint_a);
    const second=await pageFor(mint_b);
    const overviewA=await submit(first,first.locator('#cluster-submit'),{mint:mint_a,query_scope:'overview'});
    await first.locator('#cluster-full-query').waitFor({state:'visible'});
    assert.equal(await first.locator('#cluster-series-panel').evaluate(el=>el.open),true);
    assert.deepEqual(await read('/__fixture/counts'),{chart:0,trades:0});
    assert.equal(await first.locator('#cluster-series-load').innerText(),'读取成交');
    await first.locator('#cluster-series-load').click();
    await first.locator('#cluster-series-trades').getByText(/当前范围没有可展示的成交.*不代表该时段没有成交/).waitFor();
    const full=await submit(first,first.locator('#cluster-full-query'),
      {mint:mint_a,query_scope:'full',base_job_id:overviewA.job_id});
    await first.locator('#cluster-detail-status').getByText(/正在提交完整尽调|完整尽调进行中/).waitFor();
    assert(await first.locator('#cluster-summary').isVisible());
    assert(await first.locator('#cluster-full-query').isDisabled());
    const jobPath=id=>'/api/cluster-analysis?job_id='+id;
    const overviewB=await submit(second,second.locator('#cluster-submit'),{mint:mint_b,query_scope:'overview'});
    await second.locator('#cluster-full-query').waitFor({state:'visible'});
    assert.equal((await read(jobPath(full.job_id))).status,'RUNNING');
    assert.equal((await read(jobPath(overviewB.job_id))).status,'DONE');
    assert.equal(await second.locator('#cluster-series-panel').evaluate(el=>el.open),true);
    assert.deepEqual(await read('/__fixture/counts'),{chart:0,trades:1});
    assert.equal(await second.locator('#cluster-series-load').innerText(),'读取成交');
    await second.locator('#cluster-series-load').click();
    await second.locator('#cluster-series-trades').getByText(/当前范围没有可展示的成交.*不代表该时段没有成交/).waitFor();
    const countsBefore=await read('/__fixture/counts');
    assert.deepEqual(countsBefore,{chart:0,trades:2});
    await read('/__fixture/throttle');
    const refreshResponse=second.waitForResponse(response=>{
      const url=new URL(response.url());
      return url.origin===origin && url.pathname==='/api/cluster-market-trades' && url.searchParams.get('refresh')==='1';
    });
    await second.locator('#cluster-series-load').click();
    const market=await (await refreshResponse).json();
    assert.equal(market.job_id,overviewB.job_id);
    assert.equal(market.pool,pool_b);
    assert.equal(market.trades.reason,'HTTP_429');
    assert.equal(market.trades.source_attempted,true);
    assert.equal(market.trades.status,'STALE');
    await second.locator('#cluster-series-trades').getByText('上次更新',{exact:false}).waitFor();
    const countsAfter=await read('/__fixture/counts');
    assert.deepEqual(countsAfter,{chart:0,trades:3});
    assert.ok(requests.every(request=>request.path!=='/api/cluster-market-series'));

    const ownerButton=second.locator('button[data-cluster-owner="'+owner+'"]').first();
    if (!(await ownerButton.isVisible())) await second.locator('#cluster-holder-title').click();
    const wallet=await submit(second,ownerButton,
      {mint:mint_b,query_scope:'wallet',focus_owner:owner,base_job_id:overviewB.job_id});
    const identity=second.locator('#cluster-wallet-detail .cluster-wallet-identity');
    async function checkWallet() {
      await identity.waitFor({state:'visible'});
      assert.equal(await identity.locator('code').textContent(),mint_b);
      assert.equal(await identity.locator('a.ca-evidence-address').getAttribute('href'),
        'https://solscan.io/account/'+owner);
    }
    await checkWallet();
    assert.equal((await read(jobPath(wallet.job_id))).status,'DONE');
    assert.equal((await read(jobPath(full.job_id))).status,'RUNNING');
    const report=await read('/api/cluster-latest?mint='+mint_b+'&job_id='+wallet.job_id);
    assert.equal(report.base_job_id,overviewB.job_id);
    assert.equal(report.ca_job_id,wallet.job_id);
    assert.equal(report.mint,mint_b);
    assert.equal(report.query_scope,'wallet');
    assert.equal(report.focus_owner,owner);
    assert.equal(report.wallet_detail.owner,owner);
    const crossed=await fetch(origin+'/api/cluster-latest?mint='+mint_a+'&job_id='+overviewB.job_id);
    assert.equal(crossed.status,404);
    assert.equal(requests.filter(request=>request.method==='POST').length,4);
    assert.deepEqual(denied,[]);
    assert.deepEqual(pages,[]);
    await read('/__fixture/release');
    await first.locator('#cluster-full-query-controls').waitFor({state:'hidden'});
    assert.equal((await read(jobPath(full.job_id))).status,'DONE');
    await checkWallet();
    assert.equal(requests.filter(request=>request.method==='POST').length,4);
    assert.deepEqual(denied,[]);
    assert.deepEqual(pages,[]);
    // Interrupt only the exact report GET. Browsing an older report in this
    // tab must not replace the pending job, even when another job has that CA.
    const interrupted=await pageFor(mint_b);
    assert.equal(await interrupted.locator('#cluster-result').isVisible(),false);
    let dropped;
    await interrupted.route('**/api/cluster-latest?*', async route=>{
      const url=new URL(route.request().url());
      if (!dropped && url.searchParams.has('job_id')) {
        dropped=url.searchParams.get('job_id');
        return route.abort('connectionreset');
      }
      return route.fallback();
    });
    const pending=await submit(interrupted,interrupted.locator('#cluster-submit'),
      {mint:mint_b,query_scope:'overview'});
    await interrupted.locator('#cluster-status').getByText(/报告读取中断/).waitFor();
    assert.equal(dropped,pending.job_id);
    assert.notEqual(dropped,overviewB.job_id);
    const afterDrop=requests.length;
    await interrupted.locator('.workspace-history summary').click();
    await interrupted.locator('[data-cluster-report="'+overviewA.job_id+'"]').click();
    await interrupted.locator('#cluster-summary').getByText('Stage A',{exact:true}).first().waitFor();
    assert.equal(await interrupted.locator('#cluster-mint').inputValue(),mint_a);
    await interrupted.locator('#cluster-resume-get').click();
    await interrupted.locator('#cluster-summary').getByText('Stage B',{exact:true}).first().waitFor();
    assert.equal(await interrupted.locator('#cluster-mint').inputValue(),mint_b);
    assert.deepEqual(requests.slice(afterDrop).filter(x=>x.path==='/api/cluster-latest')
      .map(x=>new URLSearchParams(x.query).get('job_id')),[overviewA.job_id,pending.job_id]);
    assert.ok(requests.slice(afterDrop).every(x=>x.method==='GET'));
    assert.equal(requests.filter(x=>x.method==='POST').length,5);
    await interrupted.close();

    // The report list is optional. A blocked localStorage and a mint edit
    // before the 202 acknowledgment must still leave the original job usable.
    const edited=await context.newPage();
    edited.setDefaultTimeout(9000);
    edited.on('pageerror',error=>pages.push(error.message));
    await edited.addInitScript(()=>Object.defineProperty(window,'localStorage',{
      get(){throw new DOMException('disabled','SecurityError');}
    }));
    await edited.goto(origin+'/#cluster');
    await edited.locator('#cluster-mint').fill(mint_a);
    await edited.route('**/api/cluster-analysis',async route=>{
      assert.equal(route.request().method(),'POST');
      assert.equal(await edited.locator('#cluster-read-cached').isDisabled(),true);
      await edited.locator('#cluster-mint').fill(mint_b);
      return route.fallback();
    });
    const original=await submit(edited,edited.locator('#cluster-submit'),{mint:mint_a,query_scope:'overview'});
    const afterEdit=requests.length;
    await edited.locator('#cluster-resume-get').waitFor({state:'visible'});
    assert.equal(await edited.locator('#cluster-mint').inputValue(),mint_b);
    assert.equal(await edited.locator('#cluster-result').isVisible(),false);
    // Edit again during the report GET. Its obsolete response must not paint
    // the newly entered mint, and retry must still use the original job_id.
    await edited.route('**/api/cluster-latest?*',async route=>{
      await edited.locator('#cluster-mint').fill(mint_b);
      return route.fallback();
    },{times:1});
    const stale=edited.waitForResponse(r=>r.url().includes('/api/cluster-latest?'));
    await edited.locator('#cluster-resume-get').click();
    await (await stale).finished();
    await edited.locator('#cluster-resume-get').waitFor({state:'visible'});
    assert.equal(await edited.locator('#cluster-mint').inputValue(),mint_b);
    assert.equal(await edited.locator('#cluster-result').isVisible(),false);
    await edited.locator('#cluster-resume-get').click();
    await edited.locator('#cluster-summary').getByText('Stage A',{exact:true}).first().waitFor();
    assert.equal(await edited.locator('#cluster-mint').inputValue(),mint_a);
    assert.deepEqual(requests.slice(afterEdit).filter(x=>x.path==='/api/cluster-latest')
      .map(x=>new URLSearchParams(x.query).get('job_id')),[original.job_id,original.job_id]);
    assert.ok(requests.slice(afterEdit).every(x=>x.method==='GET'));
    assert.equal(requests.filter(x=>x.method==='POST').length,6);
    assert.equal(requests.filter(x=>x.path==='/api/cluster-market-series').length,0);
    assert.deepEqual(denied,[]);
    assert.deepEqual(pages,[]);
    await edited.close();
    // A real isolated Handler stores the holders result separately. A later
    // failed opening must preserve the exact holder report and never resubmit.
    const scoped=await pageFor(mint_b);
    const sourceOverview=await submit(scoped,scoped.locator('#cluster-submit'),{mint:mint_b,query_scope:'overview'});
    await scoped.locator('#cluster-holders-query').waitFor({state:'visible'});
    const holding=await submit(scoped,scoped.locator('#cluster-holders-query'),
      {mint:mint_b,query_scope:'holders',base_job_id:sourceOverview.job_id});
    await scoped.locator('#cluster-opening-query').getByText('查开盘（复用持仓）',{exact:true}).waitFor();
    assert.equal((await read(jobPath(holding.job_id))).status,'DONE');
    assert.equal((await read('/api/cluster-latest?mint='+mint_b)).ca_job_id,holding.job_id);
    const unopened=await submit(scoped,scoped.locator('#cluster-opening-query'),
      {mint:mint_b,query_scope:'opening',base_job_id:holding.job_id});
    await scoped.locator('#cluster-status').getByText(/分析任务失败|查询已暂停|查询暂不能继续/).waitFor();
    assert.equal((await read(jobPath(unopened.job_id))).status,'ERROR');
    assert.equal((await read('/api/cluster-latest?mint='+mint_b)).ca_job_id,holding.job_id);
    assert(await scoped.locator('#cluster-holder-panel').isVisible());
    assert.equal(requests.filter(x=>x.method==='POST').length,9);
    assert.deepEqual(denied,[]);assert.deepEqual(pages,[]);
    await scoped.close();
    console.log('PASS: independently committed holder report remains readable after opening fails');
    console.log('PASS: scoped GET recovery after history navigation, disabled storage and pending submit edits');
    console.log('PASS: Chrome isolated overview and wallet while full is running; source-refresh throttle and scoped report readback');
  } finally {
    try { if(context) await context.close(); }
    finally {
      child.stdin.end();
      await done;
      clearTimeout(watchdog);
      lines.close();
      rmSync(profile,{recursive:true,force:true});
    }
  }
}
run().catch(error=>{ console.error(error);process.exitCode=1; });
