// Actual Chrome acceptance, localhost and synthetic data only. Explicitly opt-in.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {mkdtempSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join} = require('node:path');
const {once} = require('node:events');
const readline = require('node:readline');
const {chromium} = require(process.env.FRANK_PLAYWRIGHT_MODULE || 'playwright');

// Start with a pre-scope session and two jobs for the same CA. Only the
// fixture's CA requests are intercepted to control failure and response order.
async function verifyTaskSelection(page, origin, mint) {
  const pending='mission-meme-cluster-pending-v1', parked='mission-meme-cluster-parked-v1';
  const history='mission-meme-cluster-reports-v1';
  const [a,b,older,newer,base]=['a','b','c','d','e'].map(key=>key.repeat(32));
  const digest='1'.repeat(64), cached='f'.repeat(32);
  let byMint=null;
  const saved=id=>({id,mint,scope:'full',baseJobId:base,baseReportSha256:digest,
    name:'同一代币',observed_at:1792683600});
  await page.evaluate(({pending,parked,history,legacy,other,rows})=>{
    sessionStorage.setItem(pending,JSON.stringify(legacy));
    sessionStorage.setItem(parked,JSON.stringify([other]));
    localStorage.setItem(history,JSON.stringify(rows));
  },{pending,parked,history,legacy:{id:a,mint},other:saved(b),rows:[saved(newer),saved(older)]});
  const status=page.locator('#cluster-status'), select=page.locator('#cluster-pending-select');
  const scan=page.locator('#cluster-resume-scan'), read=page.locator('#cluster-resume-get');
  const summary=page.locator('#cluster-summary'), result=page.locator('#cluster-result');
  const toggle=page.locator('.workspace-history summary');
  const choose=async id=>{
    await toggle.click();
    await page.locator('[data-cluster-report="'+id+'"]').click();
  };
  const reads=[],posts=[];
  const fields={mint,query_scope:'full',base_job_id:base,base_report_sha256:digest};
  let wrongParent=false, anonymous=false, expired=false, delayed, release;
  const arrival=new Promise(resolve=>{delayed=resolve;});
  const gate=new Promise(resolve=>{release=resolve;});
  await page.route(origin+'/api/cluster-analysis*',async route=>{
    const req=route.request(), id=new URL(req.url()).searchParams.get('job_id');
    if (req.method()==='POST') {
      posts.push(req.postDataJSON());
      return route.fulfill({status:202,json:{...fields,job_id:b,status:'QUEUED'}});
    }
    reads.push(['status',id]);
    if (expired) return route.fulfill({status:404,json:{}});
    const done=(id===b && posts.length>0) || anonymous;
    return route.fulfill({json:{...fields,job_id:id,status:done?'DONE':'PAUSED',resume_available:!done}});
  });
  await page.route(origin+'/api/cluster-latest?*',async route=>{
    const requested=new URL(route.request().url()).searchParams.get('job_id');
    reads.push(['report',requested]);
    const id=requested ?? byMint;
    if (id===b) { delayed(); await gate; }
    const name=id===cached?'缓存报告':id===newer?'新报告':id===older?'旧报告':id===b?'迟到的任务':'旧版无编号';
    return route.fulfill({json:{...fields,ca_job_id:anonymous?undefined:id,
      base_report_sha256:wrongParent?'2'.repeat(64):digest,observed_at:1792683600,
      market:{mint,name},holders:[],metrics:{},coverage:{},assessment:{},token_profile:{}}});
  });
  await page.reload();
  await scan.waitFor();
  assert.deepEqual(reads,[['status',a]]);
  await select.selectOption(b);
  assert.equal(await scan.isVisible(),false,'selecting B must revoke the permission to continue A');
  await read.click();
  await scan.waitFor();
  assert.deepEqual(reads,[['status',a],['status',b]]);
  assert.deepEqual(posts,[]);
  expired=true;
  await read.click();
  await status.getByText(/任务状态暂时无法读取/).waitFor();
  assert.equal(await scan.isVisible(),false,'a failed GET must revoke the previous PAUSED permission');
  assert.equal(await result.isVisible(),false);
  expired=false;
  await read.click();
  await scan.waitFor();
  await scan.click();
  await arrival;
  assert.deepEqual(posts,[{mint,resume_job_id:b}]);
  await page.setViewportSize({width:360,height:800});
  await choose(older);
  await summary.getByText('旧报告',{exact:true}).first().waitFor();
  await choose(newer);
  await summary.getByText('新报告',{exact:true}).first().waitFor();
  const late=page.waitForResponse(r=>r.url().endsWith('job_id='+b));
  release();
  await (await late).finished();
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  assert.match(await summary.innerText(),/新报告/);
  assert.equal(await scan.isVisible(),false);
  const beforeReload=reads.length;
  await page.reload();
  await summary.getByText('新报告',{exact:true}).first().waitFor();
  assert.deepEqual(reads.slice(beforeReload),[['report',newer]]);
  await toggle.click();
  const rows=await page.locator('[data-cluster-report]').allInnerTexts();
  assert.equal(new Set(rows).size,2,'same CA, time, name and scope require a visible job distinction');
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await toggle.click();
  wrongParent=true;
  await choose(older);
  await status.getByText(/选中报告读取或核对失败/).waitFor();
  assert.equal(await result.isVisible(),false);
  wrongParent=false;
  await select.selectOption(a);
  anonymous=true;
  await read.click();
  await status.getByText(/另一任务/).waitFor();
  assert.equal(await result.isVisible(),false);
  assert.equal(await page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)).id,pending),a);
  assert.deepEqual(reads.slice(-2),[['status',a],['report',a]]);
  // A is still pending. Mint lookup resolves to an unseen report, and the
  // mint-level pointer moves again before reload. Restore only the selected ID.
  anonymous=false;
  byMint=cached;
  const fromCache=reads.length;
  await toggle.click();
  await page.locator('#cluster-read-cached').click();
  await summary.getByText('缓存报告',{exact:true}).first().waitFor();
  assert.ok(await page.locator('#cluster-submit').isEnabled());
  assert.equal(await scan.isVisible(),false);
  byMint=older;
  await page.reload();
  await summary.getByText('缓存报告',{exact:true}).first().waitFor();
  assert.deepEqual(reads.slice(fromCache),[['report',null],['report',cached]]);
  assert.equal(await page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)).id,pending),a);
  assert.equal(await scan.isVisible(),false);
  anonymous=true;
  byMint=null;
  await toggle.click();
  await page.locator('#cluster-read-cached').click();
  await summary.getByText('旧版无编号',{exact:true}).first().waitFor();
  assert.match(await status.innerText(),/任务编号未核实/);
  assert.deepEqual(reads.at(-1),['report',null]);
  assert.deepEqual(posts,[{mint,resume_job_id:b}]);
  console.log('PASS: same-CA selection, explicit continuation, delayed completion, exact reload and unbound legacy history');
}

// Open the saved parent through its recent shortcut. Use the response digest,
// not the mint's latest pointer, to identify the only permissible child.
async function selectParent(page, key) {
  const loaded=page.waitForResponse(r=>r.url().includes('/api/cluster-latest?') &&
    new URL(r.url()).searchParams.get('job_id')===key);
  await page.locator('.workspace-history summary').click();
  await page.locator('[data-cluster-report="'+key+'"]').click();
  const report=await (await loaded).json();
  assert.equal(report.ca_job_id,key);
  assert.match(report.saved_report_sha256,/^[a-f0-9]{64}$/);
  await page.locator('#cluster-full-query').waitFor();
  return report;
}

async function lookupFull(page, parent) {
  const pending=page.waitForResponse(r=>r.url().includes('/api/cluster-full?'));
  await page.locator('#cluster-full-query').click();
  const response=await pending;
  assert.equal(response.request().method(),'GET');
  assert.equal(response.status(),200);
  const params=new URL(response.url()).searchParams;
  assert.equal(params.get('mint'),parent.mint);
  assert.equal(params.get('base_job_id'),parent.ca_job_id);
  const result=await response.json();
  assert.equal(result.base_report_sha256,parent.saved_report_sha256);
  return result.job;
}

async function verifyFullLookupFailures(page, first, other) {
  const button=page.locator('#cluster-full-query');
  const parent=await selectParent(page,first.job_id);
  const delayed='**/api/cluster-full?*';
  // An unavailable lookup and a changed file are neither proof of absence
  // nor permission to POST. Re-enable the button for a deliberate retry.
  for (const reply of [{status:503,json:{}},
      {json:{job:null,base_report_sha256:'0'.repeat(64)}}]) {
    await page.route(delayed,route=>route.fulfill(reply),{times:1});
    const lookup=page.waitForResponse(r=>r.url().includes('/api/cluster-full?'));
    await button.click();
    await (await lookup).finished();
    await page.locator('#cluster-status.error').waitFor();
    assert(await button.isEnabled());
  }
  // Two reports for one mint. A delayed miss from A may not submit new work
  // once the user has selected B, even though the mint input still matches.
  let capture;
  const hold=new Promise(resolve=>{capture=resolve;});
  await page.route(delayed,route=>capture(route),{times:1});
  await button.click();
  const route=await hold;
  assert.equal(new URL(route.request().url()).searchParams.get('base_job_id'),parent.ca_job_id);
  const selected=await selectParent(page,other.job_id);
  assert.equal(selected.mint,parent.mint);
  assert.notEqual(selected.ca_job_id,parent.ca_job_id);
  const late=page.waitForResponse(r=>r.url()===route.request().url());
  await route.fulfill({json:{job:null,base_report_sha256:parent.saved_report_sha256}});
  await (await late).finished();
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  assert(await button.isEnabled());
  assert.match(await page.locator('#cluster-status').innerText(),/历史报告/);
}

async function run() {
  console.log('FRANK_CASE parallel_ca start');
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
    const miss=first.waitForResponse(r=>r.url().includes('/api/cluster-full?'));
    const start=first.waitForRequest(r=>r.method()==='POST');
    const full=await submit(first,first.locator('#cluster-full-query'),
      {mint:mint_a,query_scope:'full',base_job_id:overviewA.job_id});
    const preflight=await (await miss).json();
    assert.equal(preflight.job,null);
    assert.match(preflight.base_report_sha256,/^[a-f0-9]{64}$/);
    assert.equal(full.base_report_sha256,preflight.base_report_sha256);
    assert.deepEqual((await start).postDataJSON(),{mint:mint_a,preset:'standard',scope:'full',
      base_job_id:overviewA.job_id,base_report_sha256:preflight.base_report_sha256});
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
    const reuse=await pageFor(mint_a);
    const parent=await selectParent(reuse,overviewA.job_id);
    assert.equal(parent.saved_report_sha256,preflight.base_report_sha256);
    const join=await lookupFull(reuse,parent);
    assert.equal(join.job_id,full.job_id);
    assert.equal(join.status,'RUNNING');
    await reuse.locator('#cluster-detail-status').getByText(/完整尽调进行中/).waitFor();
    assert.equal(requests.filter(x=>x.method==='POST').length,4);
    await reuse.close();
    await read('/__fixture/release');
    await first.locator('#cluster-full-query-controls').waitFor({state:'hidden'});
    assert.equal((await read(jobPath(full.job_id))).status,'DONE');
    await checkWallet();
    assert.equal(requests.filter(request=>request.method==='POST').length,4);
    assert.deepEqual(denied,[]);
    assert.deepEqual(pages,[]);
    const saved=await pageFor(mint_a);
    const sameParent=await selectParent(saved,overviewA.job_id);
    const beforeReuse=requests.length;
    const savedBody=saved.waitForResponse(r=>r.url().includes('/api/cluster-latest?'));
    const hit=await lookupFull(saved,sameParent);
    assert.equal(hit.status,'DONE');
    assert.equal(hit.job_id,full.job_id);
    const originalFull=await (await savedBody).json();
    assert.equal(originalFull.ca_job_id,full.job_id);
    assert.equal(originalFull.base_report_sha256,sameParent.saved_report_sha256);
    await saved.locator('#cluster-status').getByText(/完整尽调历史报告/).waitFor();
    const observed=await saved.evaluate(at=>new Date(at*1000).toLocaleString('zh-CN'),originalFull.observed_at);
    assert.equal(await saved.locator('#cluster-status span').textContent(),observed);
    assert.deepEqual(requests.slice(beforeReuse).filter(x=>x.path==='/api/cluster-latest')
      .map(x=>new URLSearchParams(x.query).get('job_id')),[full.job_id]);
    assert.ok(requests.slice(beforeReuse).every(x=>x.method==='GET'));
    await saved.close();
    console.log('PASS: full lookup reuses a running and a committed child without POST and preserves observation time');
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
    const staleLookup=await pageFor(mint_b);
    await verifyFullLookupFailures(staleLookup,overviewB,sourceOverview);
    assert.equal(requests.filter(x=>x.method==='POST').length,9);
    assert.deepEqual(await read('/__fixture/full-runs'),{runs:1});
    await staleLookup.close();
    console.log('PASS: failed lookup, changed digest and delayed same-mint lookup cannot resubmit full analysis');
    // A different tab with no recent shortcuts can still select an exact
    // earlier task from disk. Filtering must never issue another query.
    const archive=await pageFor(mint_b);
    await archive.evaluate(()=>localStorage.removeItem('mission-meme-cluster-reports-v1'));
    await archive.reload();
    const anchor=archive.locator('.workspace-history summary');
    await anchor.click();
    const rows=archive.locator('#cluster-reports [data-cluster-report]');
    assert.equal(await rows.count(),0);
    assert.equal(requests.filter(x=>x.path==='/api/cluster-history').length,0);
    await archive.locator('#cluster-history-all').click();
    const exact=archive.locator('[data-cluster-report="'+overviewB.job_id+'"]');
    await exact.waitFor();
    const filter=archive.locator('#cluster-history-filter');
    await filter.fill(mint_b);
    assert.ok(await rows.count()>=3);
    await filter.fill(overviewB.job_id);
    assert.equal(await rows.count(),1);
    const loaded=archive.waitForResponse(r=>r.url().endsWith('job_id='+overviewB.job_id));
    await exact.click();
    const selected=await (await loaded).json();
    assert.equal(selected.ca_job_id,overviewB.job_id);
    assert.equal(selected.mint,mint_b);
    await archive.locator('#cluster-full-query').waitFor();
    await anchor.click();
    await archive.locator('#cluster-history-recent').click();
    assert.equal(await rows.count(),1);
    assert.equal(requests.filter(x=>x.method==='POST').length,9);
    assert.equal(requests.filter(x=>x.path==='/api/cluster-history').length,1);
    // An archived wallet is opened without a visible parent. Its balances
    // must disappear as soon as the user types another CA, before any submit.
    const beforeWallet=requests.length;
    await archive.locator('#cluster-history-all').click();
    const walletRow=archive.locator('[data-cluster-report="'+wallet.job_id+'"]');
    await walletRow.waitFor();
    await filter.fill(owner);
    assert.equal(await rows.count(),1);
    await walletRow.click();
    const archivedWallet=archive.locator('#cluster-wallet-panel .cluster-wallet-identity');
    await archivedWallet.waitFor();
    assert.equal(await archivedWallet.locator('code').textContent(),mint_b);
    assert.equal(await archivedWallet.locator('a.ca-evidence-address').getAttribute('href'),
      'https://solscan.io/account/'+owner);
    await archive.locator('#cluster-mint').fill(mint_a);
    assert.equal(await archive.locator('#cluster-wallet-panel').isVisible(),false);
    assert.equal(await archive.locator('#cluster-result').isVisible(),false);
    assert.deepEqual(requests.slice(beforeWallet).filter(x=>x.path==='/api/cluster-latest')
      .map(x=>new URLSearchParams(x.query).get('job_id')),[wallet.job_id]);
    assert.ok(requests.slice(beforeWallet).every(x=>x.method==='GET'));
    require('./fixtures/frank_browser_proof.cjs')('parallel_ca', requests.slice(beforeWallet).filter(x=>x.path==='/api/cluster-latest').map(x=>new URLSearchParams(x.query).get('job_id')), [wallet.job_id]);
    await archive.close();
    console.log('PASS: manual on-disk history, CA filter, exact selection and separate recent shortcuts');
    const resumed=await pageFor(mint_b);
    await verifyTaskSelection(resumed,origin,mint_b);
    await resumed.close();
    assert.deepEqual(denied,[]);assert.deepEqual(pages,[]);

  console.log('FRANK_CASE parallel_ca done');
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
