// Actual Chrome + actual product HTTP Handler/worker. Analyzer/RPC are synthetic.
// No production endpoints, wallets, keys or real scans. Browser profile is temporary.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdtempSync,rmSync,writeFileSync,mkdirSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
import {once} from 'node:events';
import {createConnection} from 'node:net';
const require=createRequire(import.meta.url);
const {chromium}=require(process.env.FRANK_PLAYWRIGHT_MODULE || 'playwright');
const root=mkdtempSync(join(tmpdir(),'frank-ca-browser-profile-'));
const output=process.env.FRANK_BROWSER_EVIDENCE;
if(output)mkdirSync(output,{recursive:true});
const python=process.env.FRANK_PYTHON || 'python3';
const env={PATH:process.env.PATH,LANG:'en_US.UTF-8',PYTHONDONTWRITEBYTECODE:'1'};
const child=spawn(python,['-I','-B',fileURLToPath(new URL('fixtures/frank_ca_browser_server.py',import.meta.url))],{env,stdio:['pipe','pipe','pipe']});
let context,port,stderr='',errors=[],blocked=[],requests=[],checks=[];
child.stderr.on('data',b=>{stderr+=b.toString();});
const exitPromise=once(child,'exit');
const timer=setTimeout(()=>{child.kill('SIGTERM');process.exitCode=1;},90000);
function check(name){checks.push(name);console.log('PASS '+name);}
async function snapshot(page,name){if(output){await page.screenshot({path:join(output,name+'.png'),fullPage:true});writeFileSync(join(output,name+'.txt'),await page.locator('#cluster-view').innerText());}}
try {
  console.log('FRANK_CASE ca_history start');
 const info=await Promise.race([once(child.stdout,'data').then(([b])=>JSON.parse(b.toString())),exitPromise.then(()=>{throw Error('fixture exited: '+stderr)}),new Promise((_,reject)=>setTimeout(()=>reject(Error('fixture startup timed out')),10000).unref())]);
 port=info.port;assert.notEqual(port,8766);assert.notEqual(port,8765);
 const origin='http://127.0.0.1:'+port;
 context=await chromium.launchPersistentContext(join(root,'profile'),{
   executablePath:process.env.FRANK_CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
   headless:true,serviceWorkers:'block',
   args:['--disable-background-networking','--disable-component-update','--disable-sync','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']});
 await context.route('**/*',route=>{
   const req=route.request(),url=new URL(req.url());
   if(url.origin!==origin || !['GET','POST'].includes(req.method()) ||
      (req.method()==='POST'&&url.pathname!=='/api/cluster-analysis')){
     blocked.push({method:req.method(),kind:'OUTSIDE_FIXTURE'});return route.abort();
   }
   requests.push({method:req.method(),path:url.pathname,query:url.search});
   return route.continue();
 });
 let page=context.pages()[0];
 page.on('pageerror',e=>errors.push(e.message));
 await page.goto(origin+'/#cluster');
 context.setDefaultTimeout(7000);
 const ready = () => page.locator('.workspace-history > summary').waitFor({state:'visible'});
 async function openHistory() {
   if (!await page.locator('.workspace-history').evaluate(el=>el.open))
     await page.locator('.workspace-history > summary').click();
   await page.locator('#cluster-read-cached').waitFor({state:'visible'});
 }
 async function readHistory(id) {
   await openHistory();
   await page.locator(id ? '[data-cluster-report="'+id+'"]' : '#cluster-read-cached').click();
 }
 const auditView=async()=>{
   await page.evaluate(()=>location.hash='signals');
   await page.locator('#signals-view.active').waitFor();
 };
 await ready();
 assert.equal(await page.locator('#cluster-read-cached').isVisible(),false);
 const mint='111111111111111111111111111111JF';
 async function submit(name,target=mint){
   await page.locator('#cluster-mint').fill(target);
   const reply=page.waitForResponse(r=>r.request().method()==='POST'&&r.url()===origin+'/api/cluster-analysis');
   await page.locator('#cluster-submit').click();
   const response=await reply;assert.equal(response.status(),202);
   const job=await response.json();
   assert.equal(job.preset,'standard');
   assert.equal(job.query_scope,'overview');
   if(name) await page.waitForFunction(label=>document.getElementById('cluster-summary').textContent.includes(label)&&!document.getElementById('cluster-submit').disabled,name);
   return job;
 }
 assert.equal(await page.locator('#cluster-preset').count(),0);
 assert.equal(await page.locator('#cluster-form button[type=submit]').count(),1);
 check('one standard overview request from the current query form');
 const a=await submit('SYNTHETIC_REPORT_1');
 // Technical sections removed from the compact UI are checked against the actual
 // persisted HTTP response, not a second hand-built report or simulated getter.
 const holders=page.locator('#cluster-holders tr');
 assert.equal(await holders.count(),11);
 assert.equal(await holders.first().locator('td').nth(3).innerText(),'80%');
 assert.equal(await holders.nth(1).locator('td').nth(3).innerText(),'2%');
 assert.match(await page.locator('#cluster-quick-check').innerText(),/前十持仓/);
 const saved=await (await page.request.get(origin+'/api/cluster-latest?mint='+mint+'&job_id='+a.job_id)).json();
 assert.equal(saved.ca_job_id,a.job_id);
 assert.equal(saved.holder_rankings.raw_balance_check.status,'RECONCILED_NONZERO_BALANCE_MASS');
 assert.equal(saved.holder_rankings.raw_balance_check.independent_provider,false);
 const binary=saved.holder_rankings.raw_balance_check;
 assert.equal(binary.full_positive_mass_reconciled,true);
 assert.equal(binary.roles_verified,false);
 assert.equal(binary.owner_top10_pct,'98.0000');
 assert.equal(saved.holder_rankings.metrics.GLOBAL_OWNER_TOP10_PCT,'98.0000');
 assert.ok(saved.holder_rankings.owners.every(o=>o.history_scanned===false));
 assert.equal(await holders.filter({hasText:'普通地址'}).count(),0);
 check('same-bank binary holder mass and raw Owner ranks persist without provider role or history parity claims');
 assert.equal(saved.pool_holder_roles.status,'SELECTED_VAULT_BOUND');
 assert.equal(saved.pool_holder_roles.pool_owner_raw_after,'700');
 assert.equal(saved.pool_holder_roles.top10_pct_of_mint_supply,'88.0000');
 assert.equal(saved.pool_holder_roles.top10_pct_of_remaining,'97.'+'7'.repeat(48));
 assert.equal(saved.pool_holder_roles.all_special_roles_normalized,false);
 assert.equal(saved.pool_holder_roles.vault_raw,'100');
 check('verified single target-vault deduction preserves auxiliary balance and both denominators without all-LP claim');
 assert.equal(saved.holder_rankings.normalization_complete,false);
 assert.equal(saved.holder_rankings.metrics.GLOBAL_EX_LP_OWNER_TOP10_PCT,'UNRESOLVED');
 assert.equal(saved.special_address_roles.pools.filter(p=>p.status==='POOL_IDENTITY_BOUND').length,3);
 assert.equal(saved.special_address_roles.pools.find(p=>p.decoded?.protocol==='ORCA_WHIRLPOOL').candidate_sources[0],'HOLDER_OWNER_ACCOUNT');
 assert.equal(saved.special_address_roles.owner_pool_hints_available,1);
 assert.equal(saved.special_address_roles.rankings.metrics.known_ex_lp.deducted_raw,'140');
 assert.equal(saved.special_address_roles.rankings.metrics.known_ex_lp.top10_pct_of_remaining,'100.0000');
 assert.equal(saved.special_address_roles.rankings.metrics.known_ex_lp.unknown_role_raw,'860');
 assert.equal(saved.special_address_roles.rankings.metrics.known_ex_lp.global_exhaustive_top10,'UNRESOLVED');
 assert.equal(saved.special_address_roles.rankings.metrics.known_ex_lp.owners[0].raw,'700');
 check('two actual decoded pool identities and same-bank holder ledger persist known-only exclusion ranks with auxiliary balances');
 assert.equal(saved.special_address_roles.rankings.metrics.known_ex_lp.top10_pct_of_mint_supply,'86.0000');
 check('off-index Orca pool is discovered from decoded Owner account hint and re-read with holder cohort before exclusion');
 assert.equal(saved.special_address_roles.program_pool_discovery.logical_queries,2);
 assert.equal(saved.special_address_roles.pools.find(p=>p.decoded?.protocol==='RAYDIUM_CPMM').candidate_sources[0],'MINT_FILTERED_PROGRAM_QUERY');
 assert.equal(saved.special_address_roles.pools.filter(p=>p.candidate_sources.includes('MINT_FILTERED_PROGRAM_QUERY')).length,1);
 check('shared authority triggers two bounded CPMM Mint-side queries and third pool is re-read before account deduction');
 assert.equal(saved.special_address_roles.rankings.role_coverage.chain_role_raw,'140');
 assert.equal(saved.special_address_roles.rankings.role_coverage.unknown_role_raw,'860');
 assert.equal(saved.special_address_roles.rankings.role_coverage.owners[0].unknown_role_raw,'700');
 assert.equal(saved.special_address_roles.rankings.role_coverage.owners[0].mixed_evidence,true);
 assert.equal(saved.special_address_roles.rankings.role_coverage.owners[0].chain_role_raw,'100');
 const top=page.locator('#cluster-quick-check .ca-risk-indicator').filter({hasText:'前十持仓'});
 assert.equal(await top.locator('dd').innerText(),'86%');
 assert.match(await top.innerText(),/排除已核实金库/);
 await top.getByRole('button',{name:'查看持仓明细'}).click();
 assert.equal(await holders.count(),9);
 assert.equal(await holders.first().locator('td').nth(3).innerText(),'70%');
 assert.doesNotMatch(await holders.first().innerText(),/来源标签：LP/);
 await page.locator('#cluster-holder-all').click();
 assert.equal(await holders.count(),11);
 assert.equal(await holders.first().locator('td').nth(3).innerText(),'80%');
 check('same-bank role coverage partitions chain and unknown balances and never labels auxiliary balance as whole Owner pool');


 assert.equal(saved.narrative.official_recognition,'UNVERIFIED');
 assert.equal(saved.market.comparison.status,'INDEXER_SNAPSHOTS_COMPARED');
 assert.equal(saved.market.comparison.metrics.price_usd.difference_pct_of_primary,'25.0000');
 assert.equal(saved.market.comparison.same_chain_snapshot,false);
 assert.equal(saved.market.comparison.retrieval_gap_seconds,2);
 check('same-pool indexer differences persist with source times and no chain parity claim');
 assert.equal(saved.pool_vaults.executable_quote,'NOT_COMPUTED');
 assert.equal(saved.pool_vaults.snapshot_slot,101);
 assert.equal(saved.pool_vaults.target.quantity,'0.000100');
 assert.equal(saved.pool_vaults.price_usd,'UNVERIFIED');
 assert.equal(saved.pool_vaults.liquidity_usd,'UNVERIFIED');
 check('raw vault snapshot survives job persistence with slot precision and no executable price claim');
 assert.equal(saved.pool_vaults.effective_reserves.effective_quote_raw,'185');
 assert.equal(saved.pool_vaults.effective_reserves.virtual_quote_raw,'-15');
 assert.equal(saved.pool_vaults.effective_reserves.real_quote_quantity,'0.000185');
 assert.equal(saved.pool_vaults.effective_reserves.effective_quote_per_target,'1.85');
 assert.equal(saved.pool_vaults.effective_reserves.deployed_binary_semantics,'UNVERIFIED');
 check('signed virtual reserves and waiting-fee separation persist without a double deduction or executable quote');
 assert.equal(saved.pool_vaults.market_comparison.same_chain_snapshot,false);
 assert.equal(saved.pool_vaults.market_comparison.indexer_quote_per_target,'1.9');
 assert.equal(saved.pool_vaults.market_comparison.difference_pct_of_model,'2.7027');
 assert.equal(saved.pool_vaults.market_comparison.price_basis_alignment,'UNVERIFIED');
 check('same-pool explicit quote-unit difference persists with unaligned time and no parity verdict');
 assert.equal(saved.analysis_completeness.status,'INCOMPLETE_EVIDENCE');
 assert.ok(saved.analysis_completeness.missing_required.includes('narrative'));
 assert.ok(saved.analysis_completeness.missing_required.includes('wallet_history'));
 assert.equal(await page.locator('#cluster-full-query').isVisible(),true);
 assert.doesNotMatch(await page.locator('#cluster-status').innerText(),/完整尽调已完成/);
 check('DONE overview retains incomplete outcome and offers explicit full query');
 const story=page.locator('#cluster-narrative-popover');
 assert.equal(await story.evaluate(el=>el.open),false);
 await story.locator('summary').first().click();
 assert.match(await story.innerText(),/A fictional cat/);
 assert.equal(saved.narrative.evidence[0].exact_ca_mentioned,false);
 assert.equal(saved.narrative.evidence[0].published_at_claim,null);
 await page.keyboard.press('Escape');
 assert.equal(await story.evaluate(el=>el.open),false);
 check('narrative opens on demand with unverified origin and no invented publication time');
 assert.equal(saved.historical_account_evidence[0].signature,'FIXTURE_HISTORICAL_PROOF');
 assert.equal(saved.historical_account_evidence[0].closure_at_transaction_end,'CONFIRMED_CLOSED_AT_TRANSACTION_END');
 const {historical_account_history:[closure], owner_account_history:[selected], history_windows:[window]}=saved.coverage;
 assert.equal(closure.stop_reason,'FRONTIER_LIMIT');
 assert.equal(closure.history_complete,false);
 assert.equal(selected.accounts_selected.length,2);
 assert.equal(selected.selection_stop_reason,'REPORT_EXTRA_ACCOUNT_LIMIT');
 assert.equal(selected.closed_account_history,'NOT_ENUMERATED');
 assert.equal(window.pages,4);
 assert.equal(window.next_before,'FIXTURE_PUBLIC_CURSOR');
 assert.equal(window.history_complete,false);
 check('closure, selection, bounded cursor and history gaps survive persistence');
 const b=await submit('SYNTHETIC_REPORT_2');
 assert.notEqual(a.job_id,b.job_id);
 check('single-mode submits -> distinct real worker persistence -> real report render');
 assert.equal(await page.locator('#cluster-reports [data-cluster-report]').count(),2);
 assert.equal(await page.locator('#cluster-detail-status').isVisible(),false);
 await page.request.get(origin+'/__fixture/reset-memory');
 const postsBefore=requests.filter(r=>r.method==='POST').length;
 // A genuinely fresh page has no prior sessionStorage; recent completed report hints persist.
 await page.close();page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
 await page.goto(origin+'/#cluster');
 await ready();
 assert.equal(await page.locator('#cluster-result').isVisible(),false);
 assert.equal(requests.filter(r=>r.method==='POST').length,postsBefore);
 await readHistory(b.job_id);
 await page.waitForFunction(()=>document.getElementById('cluster-summary').textContent.includes('SYNTHETIC_REPORT_2')&&!document.getElementById('cluster-submit').disabled);
 assert.match(await page.locator('#cluster-status').innerText(),/历史报告/);
 assert.equal(await page.locator('#cluster-mint').inputValue(),mint);
 assert.equal(requests.filter(r=>r.method==='POST').length,postsBefore);
 check('fresh page waits for explicit history selection and reads B by GET only');
 await readHistory(a.job_id);
 await page.waitForFunction(()=>document.getElementById('cluster-summary').textContent.includes('SYNTHETIC_REPORT_1')&&!document.getElementById('cluster-submit').disabled);
 assert.equal(requests.filter(r=>r.method==='POST').length,postsBefore);
 check('new page + empty backend memory -> select original A instead of latest B, GET only');
 await snapshot(page,'original-A-recovered');
 // Interrupt exactly the first report GET for the next real fixture submission.
 let failures=0;
 await page.route('**/api/cluster-latest?*',route=>{if(route.request().url().includes('job_id=')&&failures++===0)return route.abort('connectionreset');return route.fallback();});
 let releasePost,postArrived;
 const postGate=new Promise(resolve=>{releasePost=resolve;});
 const postSeen=new Promise(resolve=>{postArrived=resolve;});
 const postPattern='**/api/cluster-analysis';
 await page.route(postPattern,async route=>{postArrived();await postGate;return route.fallback();});
 const submitting=submit(null,'3'.repeat(32));
 await postSeen;
 try {
   assert.equal(await page.locator('#cluster-read-cached').isDisabled(),true);
   assert.equal(await page.locator('[data-cluster-report]:disabled').count(),2);
   const before=requests.length;
   await page.evaluate(()=>{
     for(const el of document.querySelectorAll('#cluster-read-cached, [data-cluster-report]'))
       el.dispatchEvent(new MouseEvent('click',{bubbles:true}));
   });
   assert.equal(requests.length,before);
 } finally { releasePost(); }
 const c=await submitting;
 await page.unroute(postPattern);
 check('history controls during pending POST cannot discard the acknowledged job');
 await page.getByRole('button',{name:'重试读取报告',exact:true}).waitFor({state:'visible'});
 await page.waitForFunction(()=>document.getElementById('cluster-status').textContent.includes('报告读取中断'));
 const pending=await page.evaluate(()=>sessionStorage.getItem('mission-meme-cluster-pending-v1'));
 assert.equal(JSON.parse(pending).id,c.job_id);
 const retryPosts=requests.filter(r=>r.method==='POST').length;
 const savedPattern='**/api/cluster-latest?*job_id='+a.job_id;
 await page.route(savedPattern,route=>route.abort('connectionreset'));
 await readHistory(a.job_id);
 await page.waitForFunction(()=>document.getElementById('cluster-status').textContent.includes('选中报告读取或核对失败'));
 assert.equal(await page.evaluate(()=>sessionStorage.getItem('mission-meme-cluster-pending-v1')),pending);
 assert.equal(await page.locator('#cluster-result').isVisible(),false);
 await page.unroute(savedPattern);
 check('failed saved-report read preserves the other pending job');
 await readHistory(a.job_id);
 await page.waitForFunction(()=>document.getElementById('cluster-result').hidden===false&&document.getElementById('cluster-status').textContent.includes('历史报告'));
 assert.match(await page.locator('#cluster-summary').innerText(),/SYNTHETIC_REPORT_1/);
 assert.equal(await page.evaluate(()=>sessionStorage.getItem('mission-meme-cluster-pending-v1')),pending);
 assert.equal(await page.locator('#cluster-mint').inputValue(),mint);
 check('view saved A while C awaits recovery without replacing C');
 await page.getByRole('button',{name:'重试读取报告',exact:true}).click();
 await page.waitForFunction(()=>document.getElementById('cluster-summary').textContent.includes('SYNTHETIC_REPORT_3')&&!document.getElementById('cluster-submit').disabled);
 assert.equal(await page.evaluate(()=>sessionStorage.getItem('mission-meme-cluster-pending-v1')),null);
 assert.equal(await page.locator('#cluster-mint').inputValue(),'3'.repeat(32));
 assert.equal(requests.filter(r=>r.method==='POST').length,retryPosts);
 check('unified DONE/report disconnect -> manual GET recovery -> real rendering and pending cleanup');
 await page.unroute('**/api/cluster-latest?*');
 const currentPosts=requests.filter(r=>r.method==='POST').length;
 await page.locator('#cluster-mint').fill('bad CA');await page.locator('#cluster-submit').click();
 assert.match(await page.locator('#cluster-status').innerText(),/完整.*Solana CA/);
 assert.equal(requests.filter(r=>r.method==='POST').length,currentPosts);
 check('invalid input is explained without submitting a scan');
 await page.locator('#cluster-mint').fill(mint);await readHistory();
 await page.waitForFunction(()=>document.getElementById('cluster-status').textContent.includes('历史报告')&&!document.getElementById('cluster-result').hidden);
 assert.match(await page.locator('#cluster-summary').innerText(),/SYNTHETIC_REPORT_2/);
 assert.equal(requests.filter(r=>r.method==='POST').length,currentPosts);
 check('visible existing-report entry reads partial historical cache without new POST');
 const missingMint='5'.repeat(32);
 await page.locator('#cluster-mint').fill(missingMint);
 await readHistory();
 await page.waitForFunction(()=>document.getElementById('cluster-status').textContent.includes('历史缓存读取失败'));
 assert.equal(await page.locator('#cluster-result').isVisible(),false);
 assert.equal(await page.locator('#cluster-preview').isVisible(),false);
 assert.equal(await page.locator('#cluster-mint').inputValue(),missingMint);
 assert.equal(requests.filter(r=>r.method==='POST').length,currentPosts);
 check('missing history for another CA hides the old report without a new POST');
 await submit(null,'4'.repeat(32));
 await page.waitForFunction(()=>document.getElementById('cluster-status').textContent.includes('分析任务失败'));
 assert.equal(await page.locator('#cluster-result').isVisible(),false);
 check('worker error remains error, no phantom successful report');
 await openHistory();
 await page.locator('#cluster-clear-reports').click();
 assert.equal(await page.locator('[data-cluster-report]').count(),0);
 assert.equal(await page.locator('#cluster-clear-reports').isDisabled(),true);
 assert.equal(await page.evaluate(()=>localStorage.getItem('mission-meme-cluster-reports-v1')),null);
 check('local report shortcuts can be cleared without changing backend reports');
 // Optional browser persistence may be blocked by privacy settings. Exercise
 // the complete app boot, POST acknowledgement and DONE recovery in that case.
 const regularPage=page;
 page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
 await page.addInitScript(()=>Object.defineProperty(window,'localStorage',{
   get(){throw new DOMException('Fixture storage access denied','SecurityError');}
 }));
 await page.goto(origin+'/#cluster');
 await ready();
 let storageFailures=0;
 await page.route('**/api/cluster-latest?*',route=>{
   if(route.request().url().includes('job_id=')&&storageFailures++===0)return route.abort('connectionreset');
   return route.fallback();
 });
 const noStorage=await submit(null);
 await page.getByRole('button',{name:'重试读取报告',exact:true}).waitFor({state:'visible'});
 await page.waitForFunction(()=>document.getElementById('cluster-status').textContent.includes('报告读取中断'));
 assert.equal(JSON.parse(await page.evaluate(()=>sessionStorage.getItem('mission-meme-cluster-pending-v1'))).id,noStorage.job_id);
 const noStoragePosts=requests.filter(r=>r.method==='POST').length;
 await page.getByRole('button',{name:'重试读取报告',exact:true}).click();
 await page.waitForFunction(()=>document.getElementById('cluster-summary').textContent.includes('SYNTHETIC_REPORT_5')&&!document.getElementById('cluster-submit').disabled);
 assert.equal(await page.evaluate(()=>sessionStorage.getItem('mission-meme-cluster-pending-v1')),null);
 assert.equal(requests.filter(r=>r.method==='POST').length,noStoragePosts);
 check('blocked localStorage still permits app boot, acknowledged job and GET-only DONE recovery');
 await page.close();page=regularPage;
 // A user can edit the CA while the server's POST receipt is still in flight.
 let releaseEditedPost,editedPostSeen;
 const editedPostGate=new Promise(resolve=>{releaseEditedPost=resolve;});
 const editedPostArrived=new Promise(resolve=>{editedPostSeen=resolve;});
 await page.route(postPattern,async route=>{editedPostSeen();await editedPostGate;return route.fallback();});
 const editedSubmit=submit(null);
 await editedPostArrived;
 try {await page.locator('#cluster-mint').fill('3'.repeat(32));}
 finally {releaseEditedPost();}
 const edited=await editedSubmit;
 await page.unroute(postPattern);
 await page.locator('#cluster-recovery').waitFor({state:'visible'});
 assert.equal(JSON.parse(await page.evaluate(()=>sessionStorage.getItem('mission-meme-cluster-pending-v1'))).id,edited.job_id);
 assert.equal(await page.locator('#cluster-mint').inputValue(),'3'.repeat(32));
 await page.getByRole('button',{name:'继续读取原任务',exact:true}).click();
 assert.equal(await page.locator('#cluster-mint').inputValue(),mint);
 await page.waitForFunction(()=>document.getElementById('cluster-summary').textContent.includes('SYNTHETIC_REPORT_6')&&!document.getElementById('cluster-submit').disabled);
 check('edited input during POST is restored to the acknowledged job CA');
 // Pause a RUNNING task with a slow historical GET, then edit the input.
 // Discarding that stale response must still expose the paused original task.
 const paused=await submit(null,'3'.repeat(32));
 await page.waitForFunction(()=>/排队中|查询中/.test(document.getElementById('cluster-status').textContent));
 let releaseHistory,historySeen;
 const historyGate=new Promise(resolve=>{releaseHistory=resolve;});
 const historyArrived=new Promise(resolve=>{historySeen=resolve;});
 const historyPattern=origin+'/api/cluster-latest?mint='+'3'.repeat(32);
 await page.route(historyPattern,async route=>{historySeen();await historyGate;return route.fallback();});
 await readHistory();
 await historyArrived;
 try {await page.locator('#cluster-mint').fill(mint);}
 finally {releaseHistory();}
 await page.locator('#cluster-recovery').waitFor({state:'visible'});
 await page.unroute(historyPattern);
 assert.equal(JSON.parse(await page.evaluate(()=>sessionStorage.getItem('mission-meme-cluster-pending-v1'))).id,paused.job_id);
 const pausedPosts=requests.filter(r=>r.method==='POST').length;
 await page.getByRole('button',{name:'继续读取原任务',exact:true}).click();
 await page.waitForFunction(()=>document.getElementById('cluster-summary').textContent.includes('SYNTHETIC_REPORT_7')&&!document.getElementById('cluster-submit').disabled);
 assert.equal(await page.locator('#cluster-mint').inputValue(),'3'.repeat(32));
 assert.equal(requests.filter(r=>r.method==='POST').length,pausedPosts);
 check('edited input during historical GET leaves the paused task reachable and recoverable');
 // The integrated source must preserve D2 manual loading and its local age
 // updates while the CA recovery code and source-only F01 refresh coexist.
 const d2ReadsBefore=requests.filter(r=>r.path==='/api/frank-d2-at-slot').length;
 assert.equal(d2ReadsBefore,0,'CA navigation must not auto-read D2');
 const combinedPosts=requests.filter(r=>r.method==='POST').length;
 await auditView();
 await page.waitForFunction(()=>document.getElementById('f01-source-status').textContent.includes('近期'));
 await page.locator('#frank-d2-read').click();
 await page.waitForFunction(()=>document.getElementById('frank-d2-rows').textContent.includes('12 枚'));
 assert.match(await page.locator('#frank-d2-summary').innerText(),/非原子快照/);
 const ageBefore=await page.locator('#frank-d2-summary').innerText();
 await page.waitForFunction(before=>document.getElementById('frank-d2-summary').textContent!==before,ageBefore,{timeout:10000});
 assert.match(await page.locator('#frank-d2-rows').innerText(),/12 枚/);
 assert.equal(requests.filter(r=>r.path==='/api/frank-d2-at-slot').length,d2ReadsBefore+1);
 assert.equal(requests.filter(r=>r.method==='POST').length,combinedPosts);
 await page.getByRole('button',{name:'CA 查询',exact:true}).click();
 assert.match(await page.locator('#cluster-summary').innerText(),/SYNTHETIC_REPORT_7/);
 check('combined CA/F01/D2 preserves manual snapshot reads, local source age and CA report');

 // Fault injection is confined to the CI fixture origin. Existing five-second
 // refresh performs recovery; no new timer, retry loop or scan is introduced.
 await auditView();
 const candidatesPattern=origin+'/api/candidates';
 for (const phase of ['NETWORK','JSON','HTTP']) {
   const failurePosts=requests.filter(r=>r.method==='POST').length;
   await page.route(candidatesPattern,route=>{
     if(phase==='NETWORK')return route.abort('connectionreset');
     return route.fulfill({status:phase==='HTTP'?503:200,
       contentType:'application/json',body:'private-fixture-body-token=fixture-secret'});
   });
   await page.waitForFunction(expected=>document.getElementById('runtime').textContent.includes('['+expected+']'),phase,{timeout:10000});
   const failedRuntime=await page.locator('#runtime').innerText();
   assert.match(failedRuntime,/GET \/api\/candidates/);
   assert.doesNotMatch(failedRuntime,/fixture-secret|private-fixture|Failed to fetch|SyntaxError/);
   assert.match(await page.locator('#f01-source-status').innerText(),/不展示可跟结论/);
   assert.equal(await page.locator('#candidates .candidate-card').count(),0);
   assert.match(await page.locator('#frank-d2-rows').innerText(),/12 枚/);
   assert.equal(requests.filter(r=>r.method==='POST').length,failurePosts);
   await snapshot(page,'safe-get-'+phase.toLowerCase());
   await page.unroute(candidatesPattern);
   await page.waitForFunction(()=>!document.getElementById('runtime').textContent.includes('控制台读取失败')&&document.getElementById('f01-source-status').textContent.includes('近期'),null,{timeout:10000});
   assert.equal(requests.filter(r=>r.method==='POST').length,failurePosts);
   check('GET '+phase+' is safely attributed, closes old F01 cards and recovers without POST');
 }
 await page.getByRole('button',{name:'CA 查询',exact:true}).click();
 assert.match(await page.locator('#cluster-summary').innerText(),/SYNTHETIC_REPORT_7/);

 // Overlapping observation refreshes must not replace a newer SELL with
 // an older BUY, nor resurrect cached rows when the user filters after failure.
 await auditView();
 await page.locator('#frank-activity-type').selectOption({label:'全部买卖'});
 const observationFeeds=[
   {kind:'intelligence',endpoint:'/api/frank-intelligence',reload:'frank-intelligence-reload',
    root:'frank-intelligence-cards',filter:'frank-intelligence-search',updated:'frank-intelligence-updated'},
   {kind:'activity',endpoint:'/api/frank-activity-watch',reload:'frank-activity-reload',
    root:'frank-activity-feed',filter:'frank-activity-search',updated:'frank-activity-updated'},
 ];
 function observationPayload(kind,target,side) {
   return kind==='intelligence'
     ? {status:'LOCAL_SOURCE_RESEARCH_ONLY',rows:[{mint:target,latest_side:side,
         latest_action_at:1,source_signal_id:'FIXTURE_'+side,facts:[],missing:[],price:{}}]}
     : {status:'LOCAL_SOURCE_ACTIVITY_RESEARCH_ONLY',source_rows_considered:1,counts:{},
         rows:[{mint:target,source_side:side,signature:'5'.repeat(64),block_time:1}]};
 }
 for(const feed of observationFeeds) {
   const beforePosts=requests.filter(r=>r.method==='POST').length;
   const endpoint=origin+feed.endpoint,newerMint='3'.repeat(32);
   let releaseOld,oldArrived,calls=0;
   const oldGate=new Promise(resolve=>{releaseOld=resolve;});
   const oldSeen=new Promise(resolve=>{oldArrived=resolve;});
   await page.locator('#'+feed.filter).fill('');
   await page.route(endpoint,async route=>{
     if(++calls===1) {
       oldArrived();await oldGate;
       return route.fulfill({status:200,contentType:'application/json',
         headers:{'X-Fixture-Response':'OLDER_BUY'},
         body:JSON.stringify(observationPayload(feed.kind,mint,'BUY'))});
     }
     return route.fulfill({status:200,contentType:'application/json',
       body:JSON.stringify(observationPayload(feed.kind,newerMint,'SELL'))});
   });
   await page.locator('#'+feed.reload).click();
   await oldSeen;
   await page.locator('#'+feed.reload).click();
   await page.waitForFunction(({root,target})=>document.getElementById(root).innerHTML.includes(target),
     {root:feed.root,target:newerMint});
   const oldReply=page.waitForResponse(r=>r.url()===endpoint&&r.headers()['x-fixture-response']==='OLDER_BUY');
   releaseOld();
   await (await oldReply).finished();
   await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
   assert.equal(await page.locator('#'+feed.root+' [data-copy]').first().getAttribute('data-copy'),newerMint);
   await page.locator('#'+feed.filter).fill(newerMint);
   assert.equal(await page.locator('#'+feed.root+' [data-copy]').first().getAttribute('data-copy'),newerMint);
   assert.equal(requests.filter(r=>r.method==='POST').length,beforePosts);
   await snapshot(page,'observation-'+feed.kind+'-newer-sell-retained');
   await page.unroute(endpoint);
   check(feed.kind+' keeps newer SELL and filter snapshot after delayed older BUY');
 }
 const intelligence=observationFeeds[0],intelEndpoint=origin+intelligence.endpoint;
 const filterFailurePosts=requests.filter(r=>r.method==='POST').length;
 await page.locator('#'+intelligence.filter).fill('');
 await page.route(intelEndpoint,route=>route.fulfill({status:200,contentType:'application/json',
   body:JSON.stringify(observationPayload('intelligence',mint,'BUY'))}));
 await page.locator('#'+intelligence.reload).click();
 await page.waitForFunction(target=>document.getElementById('frank-intelligence-cards').innerHTML.includes(target),mint);
 await page.unroute(intelEndpoint);
 await page.route(intelEndpoint,route=>route.fulfill({status:503,contentType:'application/json',body:'{}'}));
 await page.locator('#'+intelligence.reload).click();
 await page.waitForFunction(()=>document.getElementById('frank-intelligence-updated').textContent==='来源不可用');
 await page.locator('#'+intelligence.filter).fill(mint);
 assert.equal(await page.locator('#frank-intelligence-cards article').count(),0);
 assert.match(await page.locator('#frank-intelligence-summary').innerText(),/来源不可用/);
 assert.match(await page.locator('#frank-d2-rows').innerText(),/12 枚/);
 assert.equal(requests.filter(r=>r.method==='POST').length,filterFailurePosts);
 await snapshot(page,'intelligence-failed-refresh-filter-remains-unavailable');
 await page.unroute(intelEndpoint);
 check('intelligence filter cannot resurrect cached BUY after failed refresh; D2 remains independent');
 await page.getByRole('button',{name:'CA 查询',exact:true}).click();
 assert.match(await page.locator('#cluster-summary').innerText(),/SYNTHETIC_REPORT_7/);
 const noPoolJob=await submit('SYNTHETIC_REPORT_8','111111111111111111111111111111JG');
 const noPoolSaved=await (await page.request.get(origin+'/api/cluster-latest?mint='+noPoolJob.mint+'&job_id='+noPoolJob.job_id)).json();
 assert.equal(noPoolSaved.special_address_roles.audit_path,'HOLDER_ONLY_NO_BOUND_POOL');
 assert.equal(noPoolSaved.special_address_roles.pools.length,0);
 assert.equal(noPoolSaved.special_address_roles.rankings.metrics.known_ex_lp.deducted_raw,'0');
 assert.equal(noPoolSaved.special_address_roles.rankings.metrics.known_ex_special.deducted_raw,'100');
 assert.equal(noPoolSaved.special_address_roles.rankings.metrics.known_ex_special.unknown_role_raw,'900');
 const known=noPoolSaved.special_address_roles.rankings.metrics.known_ex_special;
 assert.equal(known.top10_pct_of_remaining,'97.'+'7'.repeat(48));
 assert.equal(known.global_exhaustive_top10,'UNRESOLVED');
 assert.equal(noPoolSaved.analysis_completeness.status,'INCOMPLETE_EVIDENCE');
 await snapshot(page,'no-bound-pool-dated-account-claim');
 check('no pool hints still persist holder-only same-bank audit and scoped dated attribution without LP or exhaustive identity claim');
 assert.equal(noPoolSaved.special_address_roles.rankings.role_coverage.chain_role_raw,'0');
 assert.equal(noPoolSaved.special_address_roles.rankings.role_coverage.attribution_claim_raw,'100');
 assert.equal(noPoolSaved.special_address_roles.rankings.role_coverage.unknown_role_raw,'900');
 assert.equal(noPoolSaved.special_address_roles.rankings.role_coverage.owners.length,11);
 assert.equal(noPoolSaved.special_address_roles.rankings.role_coverage.owners[0].attribution_claim_raw,'100');
 assert.equal(await page.locator('#cluster-holders tr').count(),11);
 check('holder-only coverage preserves dated attribution separately from chain role and ranks remaining unknown Owner balances');

 assert.deepEqual(errors,[]);
 assert.deepEqual(blocked,[]);
 assert.equal(requests.filter(r=>r.method==='POST').length,8);
    require('./fixtures/frank_browser_proof.cjs')('ca_history', requests.filter(r=>r.method==='POST').length, 8);
 const result={port,checks,page_errors:errors,blocked,requests,fixture_posts:requests.filter(r=>r.method==='POST').length,real_rpc:0,production_requests:0,real_ca_posts:0,browser:context.browser()?.version()};
 if(output)writeFileSync(join(output,'result.json'),JSON.stringify(result,null,2));

  console.log('FRANK_CASE ca_history done');
 console.log(JSON.stringify(result));
} finally {
 clearTimeout(timer);
 if(context)await context.close();
 child.stdin.end();
 await Promise.race([exitPromise,new Promise(resolve=>setTimeout(()=>{child.kill('SIGTERM');resolve();},5000).unref())]);
 rmSync(root,{recursive:true,force:true});
 if(port){const listening=await new Promise(resolve=>{const s=createConnection({host:'127.0.0.1',port});s.on('connect',()=>{s.destroy();resolve(true)});s.on('error',()=>resolve(false));});assert.equal(listening,false,'fixture port released');}
 console.log('CLEANUP: browser profile removed, fixture exited, port released');
}

