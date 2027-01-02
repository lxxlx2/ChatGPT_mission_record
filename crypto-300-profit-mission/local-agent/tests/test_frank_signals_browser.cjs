// No listener or live dashboard. All requests are intercepted in a fresh Chrome context.
const assert = require('node:assert/strict');
const {readFile} = require('node:fs/promises');
const {join} = require('node:path');

module.exports = async function testSignalsRoute(chrome) {
  console.log('FRANK_CASE signals start');
  const origin = 'http://127.0.0.254:8766';
  const root = join(__dirname, '../mission_agent/mission_control/static');
  const page = await chrome.newPage({viewport:{width:390,height:844}});
  const errors=[], unexpected=[], files=[], reads=[];
  const count=(list,name)=>list.filter(x=>x===name).length;
  const feeds = {
    runtime:{status:'OK'}, 'control-health':{status:'OK'},
    candidates:[], trades:[], 'review-activity':[], decisions:[], coverage:{status:'OK'},
    'frank-observed-watchlist':{rows:[]},
    'follow-opportunities':{status:'SOURCE_ONLY',schema_version:2,
      scope:'FRANK_LOCAL_INDEX_SOURCE_ONLY_NO_EXECUTION_QUOTE',
      as_of_epoch:1792683600,source_recent_count:0,source_recent:[],eligible_count:0,eligible:[]},
    'frank-signed-activity':{status:'INDEXED_LOCAL_ONLY',rows:[]},
    'frank-intelligence':{status:'LOCAL_SOURCE_RESEARCH_ONLY',rows:[]},
    'frank-activity-watch':{status:'LOCAL_SOURCE_ACTIVITY_RESEARCH_ONLY',rows:[]},
  };
  const lazy=['signals.html','signals.css','frank_signals.js','frank_signal_activity.js',
    'frank_research.js','frank_evidence_manifests.js','frank_history_coverage.js',
    'frank_wallet_cost.js','frank_risk_and_quote.js','frank_notification_audit.js'];
  const retryFile='frank_signal_activity.js';
  let release;
  const hold = new Promise(resolve=>{release=resolve;});
  page.on('pageerror',error=>errors.push(String(error)));
  page.setDefaultTimeout(6000);
  await page.route('**/*',async route=>{
    const req=route.request(), {origin:host,pathname:path}=new URL(req.url());
    if (host===origin && req.method()==='GET') {
      if (path==='/' || /^\/static\/[\w.-]+$/.test(path)) {
        const name=path==='/'?'index.html':path.split('/').at(-1);
        files.push(name);
        if (name===retryFile) {
          if (count(files,name)===1) return route.fulfill({status:503,body:''});
          await hold;
        }
        const contentType=name.endsWith('.js')?'application/javascript':name.endsWith('.css')?'text/css':'text/html';
        return route.fulfill({contentType,body:await readFile(join(root,name))});
      }
      const key=path.slice('/api/'.length);
      if (path.startsWith('/api/') && Object.hasOwn(feeds,key)) {
        reads.push(key);
        return route.fulfill({json:feeds[key]});
      }
    }
    unexpected.push([req.method(),host,path]);
    return route.abort();
  });
  const go=async hash=>{
    await page.evaluate(hash=>{location.hash=hash;},hash);
    await page.locator('#'+hash+'-view.active').waitFor();
  };
  try {
    const epoch=new Date(1792683599000);
    await page.clock.install({time:epoch});
    await page.clock.pauseAt(new Date(epoch.getTime()+1000));
    await page.goto(origin+'/#cluster');
    assert.equal(await page.locator('#signals-view').count(),0);
    assert.deepEqual(files.filter(name=>lazy.includes(name)),[]);
    assert.deepEqual(reads,[]);

    await page.evaluate(()=>{location.hash='signals';});
    const retry=page.getByRole('button',{name:'重新载入'});
    await retry.waitFor();
    assert.deepEqual(reads,[]);
    const pending=page.waitForRequest(origin+'/static/'+retryFile);
    await retry.click();
    await pending;
    await go('cluster');
    release();
    await page.waitForFunction(()=>typeof refreshSignedActivity==='function');
    await page.clock.fastForward(65000);
    assert.deepEqual(reads,[],'late assets on the CA view cannot start background reads');

    feeds['follow-opportunities'].as_of_epoch+=65;
    await go('signals');
    await page.getByText('近期来源信号 0 条',{exact:false}).waitFor();
    await page.getByText('已显示 0 条 / 本地索引匹配 0 条').waitFor();
    assert.equal(await page.locator('#signals-view').count(),1);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    for (const key of Object.keys(feeds)) assert.equal(count(reads,key),1,key);
    await page.locator('#frank-intelligence-search').fill('remember');
    await page.locator('#frank-watch-metadata-editor summary').first().click();
    await page.locator('#frank-watch-meta-mint').fill('draft');
    assert.match(await page.locator('#frank-watch-meta-status').innerText(),/代币已改变/);
    await go('cluster');
    await page.clock.fastForward(65000);
    for (const key of Object.keys(feeds)) assert.equal(count(reads,key),1,key);
    feeds['follow-opportunities'].as_of_epoch+=65;
    const resumed=page.waitForResponse(origin+'/api/candidates');
    await go('signals');
    await resumed;
    assert.equal(await page.locator('#frank-intelligence-search').inputValue(),'remember');
    assert.equal(await page.locator('#frank-watch-meta-mint').inputValue(),'draft');
    const tick=page.waitForResponse(origin+'/api/candidates');
    await page.clock.fastForward(5000);
    await tick;
    assert.equal(count(reads,'candidates'),3);
    for (const name of lazy) assert.equal(count(files,name),name===retryFile?2:1,name);
    await page.getByText('跟单引擎正常',{exact:false}).waitFor();
    feeds['control-health']={status:'HISTORICAL',historical_status:'STALE',manual_review_total_count:2};
    // A bookmarked hash must also work on a completely fresh document.
    await page.reload();
    await page.locator('#signals-view.active').waitFor();
    await page.getByText('近期来源信号 0 条',{exact:false}).waitFor();
    assert.equal(await page.locator('#runtime').isVisible(),true);
    assert.equal(count(files,'signals.html'),2);
    const runtimeText=await page.locator('#runtime').innerText();
    assert.doesNotMatch(runtimeText,/跟单引擎|心跳过期/);
    assert.match(runtimeText,/Frank 监控正常/);
    assert.match(runtimeText,/待复核 2/);

    await page.locator('#signed-activity-summary').getByText('已显示 0 条',{exact:false}).waitFor();
    feeds['frank-signed-activity'].rows=['OUT','IN',null].map((direction,index)=>({
      sig:String(index+1).repeat(64), at:1792683600, class:'PASSIVE_TRANSFER',
      transfer_direction:direction, trades:[], trade_match_status:'NOT_APPLICABLE',
    }));
    const transfers=page.waitForRequest(req=>{
      const url=new URL(req.url());
      return url.pathname==='/api/frank-signed-activity' && url.searchParams.get('kind')==='PASSIVE_TRANSFER';
    });
    await page.locator('#signed-activity-kind').selectOption('PASSIVE_TRANSFER');
    await transfers;
    await page.locator('#signed-activity-summary').getByText('已显示 3 条',{exact:false}).waitFor();
    assert.match(await page.locator('#signed-activity-kind option:checked').textContent(),/转入和转出/);
    const types=page.locator('#signed-activity-rows td:nth-child(3)');
    assert.deepEqual(await types.allTextContents(),['转出','转入','转账（方向待核）']);
    require('./fixtures/frank_browser_proof.cjs')('signals', await types.allTextContents(), ['转出','转入','转账（方向待核）']);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    assert.deepEqual(errors,[]);
    assert.deepEqual(unexpected,[]);
  console.log('FRANK_CASE signals done');

  } finally {
    release();
    await page.close();
  }
};
