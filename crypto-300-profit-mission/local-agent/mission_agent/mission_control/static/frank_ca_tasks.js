// The browser keeps navigation pointers, never report bodies or permission to
// collect. A v1 unscoped pointer learns its binding from the exact status GET.
function clusterValidId(value) {
  return typeof value==='string' && /^[0-9a-f]{32}$/.test(value);
}

function clusterValidDigest(value) {
  return typeof value==='string' && /^[0-9a-f]{64}$/.test(value);
}

function clusterHolderRetry(report) {
  return report?.query_scope==='full' && report.can_recover_holders===true && clusterValidDigest(report.saved_report_sha256);
}

function clusterRecoveredAt(report) {
  const slot=report.holder_recovery?.requested_slot, at=report.coverage?.snapshot_observed_at;
  if(report.query_scope==='holders' && Number.isSafeInteger(slot) && slot>0 &&
    slot===report.holder_rankings?.snapshot_slot && Number.isFinite(at) && at>0) return at;
  return null;
}

function clusterReportAt(report) {
  return clusterRecoveredAt(report) ?? report.observed_at;
}

function clusterSolana(record) {
  return !!record && (record.chain===undefined || ['solana','Solana','SOLANA'].includes(record.chain)) &&
    (record.network===undefined || ['mainnet','mainnet-beta','solana-mainnet'].includes(record.network));
}

function clusterTaskBinding(payload) {
  return {scope:payload.query_scope,baseJobId:payload.base_job_id,
    baseReportSha256:payload.base_report_sha256,owner:payload.focus_owner,openingPool:payload.opening_pool};
}

function clusterValidTask(row,history=false) {
  if (!clusterValidId(row?.id) || !seriesAddress(row.mint) || !clusterSolana(row)) return false;
  const {scope,baseJobId,baseReportSha256,owner}=row;
  if (scope!=null && !['overview','opening','holders','wallet','full'].includes(scope)) return false;
  if (baseJobId!=null && (!clusterValidId(baseJobId) || baseJobId===row.id || scope==='overview')) return false;
  if (baseReportSha256!=null && (!baseJobId || !clusterValidDigest(baseReportSha256))) return false;
  // Older history entries recorded a scope but omitted parent and owner.
  if (!history && ['opening','holders','wallet'].includes(scope) && !baseJobId) return false;
  if (row.openingPool!=null && (scope!=='opening' || !seriesAddress(row.openingPool) || row.mint===row.openingPool)) return false;
  if (owner!=null) return scope==='wallet' && seriesAddress(owner);
  return history || scope!=='wallet';
}

function clusterValidPending(row) {
  return clusterValidTask(row);
}

function clusterQueryMatches(payload,request) {
  if (!clusterSolana(payload)) return false;
  const id=payload.job_id ?? payload.ca_job_id;
  if ((request?.id!=null && id!==request.id) || (request?.mint!=null && payload.mint!==request.mint) ||
      (payload.ca_job_id!=null && id!==payload.ca_job_id)) return false;
  const actual=clusterTaskBinding(payload);
  // Before scoped reports, every saved job was a standalone full analysis.
  // A scoped response cannot use that compatibility rule to drop its parent.
  if (actual.scope===undefined) {
    if (actual.baseJobId!=null || ['CA_OVERVIEW_ONLY','CA_HOLDERS_ONLY','CA_OPENING_ONLY',
        'SINGLE_WALLET_ON_BOUND_CA'].includes(payload.coverage?.scope)) return false;
    actual.scope='full';
  }
  if (!clusterValidTask({id,mint:payload.mint,...actual})) return false;
  if (actual.scope==='wallet' && payload.wallet_detail?.owner!=null &&
      payload.wallet_detail.owner!==actual.owner) return false;
  if (actual.openingPool && payload.launch_flow &&
      (payload.launch_flow.address!==actual.openingPool || payload.launch_flow.opening_scope!=='POOL')) return false;
  if (request?.scope==='opening' && (request.openingPool??null)!==(actual.openingPool??null)) return false;
  return ['scope','baseJobId','baseReportSha256','owner','openingPool']
    .every(key=>request?.[key]==null || request[key]===actual[key]);
}

function boundPriorOpening(report) {
  const saved=report.overview_opening, base=report.base_job_id;
  if (report.query_scope!=='full' || !clusterValidId(base) || !clusterValidId(saved?.ca_job_id) ||
      !clusterSolana(report) || !clusterSolana(saved) || saved.ca_job_id===report.ca_job_id ||
      base===report.ca_job_id || (saved.mint!=null && saved.mint!==report.mint)) return null;
  // Old embedded parent snapshots did not include a mint or a digest.
  if (saved.opening_pool || saved.launch_flow?.opening_scope==='POOL') return null;
  if (saved.focus_owner!=null || (saved.query_scope!=null && saved.query_scope!=='opening')) return null;
  const holderLink=saved.holder_job_id!=null || saved.holder_report_sha256!=null;
  const ancestorLink=saved.ancestor_overview_id!=null || saved.ancestor_overview_sha256!=null;
  if (saved.ca_job_id===base) {
    if (holderLink || ancestorLink || saved.base_job_id!=null || saved.base_report_sha256!=null) return null;
    return saved;
  }
  if (saved.mint!==report.mint || !clusterValidDigest(report.base_report_sha256)) return null;
  // Full from a holder report can also carry its overview's direct opening.
  if (holderLink) {
    return !ancestorLink && saved.holder_job_id===base && saved.holder_report_sha256===report.base_report_sha256 &&
      clusterValidId(saved.base_job_id) && ![base,report.ca_job_id,saved.ca_job_id].includes(saved.base_job_id) &&
      clusterValidDigest(saved.base_report_sha256) ? saved : null;
  }
  if (saved.base_job_id===base) {
    return !ancestorLink && saved.base_report_sha256===report.base_report_sha256 ? saved : null;
  }
  // An indirect opening belongs to a distinct holder report. Require both
  // links, including the digest of the selected overview.
  return clusterValidId(saved.base_job_id) && saved.base_job_id!==saved.ca_job_id &&
    saved.base_job_id!==report.ca_job_id && clusterValidDigest(saved.base_report_sha256) &&
    saved.ancestor_overview_id===base && saved.ancestor_overview_sha256===report.base_report_sha256 ? saved : null;
}

const CLUSTER_HISTORY_VIEW_KEY='mission-meme-cluster-history-view-v1';

function clusterSessionValue(key) {
  try { return JSON.parse(sessionStorage.getItem(key) || 'null'); }
  catch (_) { return null; }
}

function clusterHistoryView(row) {
  try {
    if (row && (clusterActiveJob || clusterParkedJobs.size)) {
      sessionStorage.setItem(CLUSTER_HISTORY_VIEW_KEY,JSON.stringify({mint:row.mint,id:row.id}));
    } else sessionStorage.removeItem(CLUSTER_HISTORY_VIEW_KEY);
  } catch (_) { /* History remains usable without session storage. */ }
}

function seriesAddress(v) { return typeof v==='string' && /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(v); }

function clusterSavedReports() {
  try {
    const raw=localStorage.getItem(CLUSTER_REPORTS_KEY) || '[]';
    if (raw.length>20000) return [];
    const rows=JSON.parse(raw);
    if (!Array.isArray(rows)) return [];
    const seen=new Set();
    return rows.filter(row=>{
      if (!clusterValidTask(row,true) ||
          typeof row.observed_at!=='number' || !Number.isFinite(row.observed_at) ||
          row.observed_at<=0 || seen.has(row.id)) return false;
      seen.add(row.id);return true;
    }).slice(0,10);
  } catch (_) { return []; }
}

// The last ten shortcuts are intentionally separate from the local directory.
// Both lists contain navigation metadata only. A click always does a fresh GET.
let clusterDirectory=null, clusterDirectoryVersion=0;

function clusterDirectoryFilter(row,term) {
  return !term || [row.name,row.mint,row.owner,row.openingPool,row.id,clusterScopeLabel(row.scope)]
    .some(v=>typeof v==='string' && v.toLowerCase().includes(term));
}

function clusterRenderSavedReports() {
  const archive=clusterDirectory!==null;
  const filter=$('cluster-history-filter');
  filter.hidden=!archive;
  const term=archive ? filter.value.trim().toLowerCase() : '';
  const rows=archive ? clusterDirectory.rows.filter(row=>clusterDirectoryFilter(row,term)) : clusterSavedReports();
  const missing=clusterDirectory?.message || (term?'没有匹配的任务':'暂无历史报告');
  const list=$('cluster-reports');
  list.innerHTML=rows.length ? rows.map(row=>{
    const name=typeof row.name==='string' && row.name ? row.name : '';
    const owner=row.owner?' · '+short(row.owner,4,4):row.openingPool?' · 池 '+short(row.openingPool,4,4):'';
    const state={QUEUED:'排队中',RUNNING:'查询中',PAUSED:'已暂停',ERROR:'未完成'}[row.status];
    const label=(state?state+' · ':'')+clusterScopeLabel(row.scope)+' · '+row.id.slice(0,8);
    const title=(name?esc(name)+' ':'')+'<small>'+esc(short(row.mint,6,4)+owner)+'</small>';
    return '<button type="button" class="cluster-history-row" data-cluster-report="'+esc(row.id)+'"'+
      ' title="'+esc(row.mint+' · '+row.id)+'"'+(clusterSubmitting?' disabled':'')+'><strong>'+title+
      '</strong><span>'+esc(label)+'</span><time>'+esc(clusterKnownTime(row.observed_at))+'</time></button>';
  }).join('') : '<p>'+esc(missing)+'</p>';
  if (clusterDirectory?.unavailable) list.innerHTML+='<p>'+esc(clusterDirectory.unavailable)+' 份记录无法读取</p>';
  $('cluster-clear-reports').hidden=archive;
  $('cluster-clear-reports').disabled=archive || !rows.length;
  $('cluster-history-recent').setAttribute?.('aria-pressed',String(!archive));
  $('cluster-history-all').setAttribute?.('aria-pressed',String(archive));
}

async function clusterListTasks(all) {
  const version=++clusterDirectoryVersion;
  $('cluster-history-filter').value='';
  clusterDirectory=all?{rows:[],message:'正在读取本机任务…'}:null;
  clusterRenderSavedReports();
  $('cluster-reports').scrollTop=0;
  if (!all) return;
  try {
    const data=await get('/api/cluster-history');
    if (version!==clusterDirectoryVersion) return;
    if (!Array.isArray(data?.rows)) throw new Error('INVALID_HISTORY');
    const rows=data.rows.filter(row=>clusterValidTask(row,true) && Number.isFinite(row.observed_at) &&
      ['DONE','QUEUED','RUNNING','PAUSED','ERROR'].includes(row.status));
    clusterDirectory={rows,unavailable:(Number.isSafeInteger(data.unavailable)?data.unavailable:0)+data.rows.length-rows.length};
  } catch (_) {
    if (version!==clusterDirectoryVersion) return;
    clusterDirectory={rows:[],message:'本机任务读取失败，点击全部任务重试'};
  }
  clusterRenderSavedReports();
}

function clusterOpenDirectoryTask(row) {
  if (clusterSubmitting || !clusterValidPending(row)) return;
  closeClusterPopover($('cluster-reports').closest?.('details'));
  clusterSetJob(row.id,row.mint,row);
  clusterHideReport();
  $('cluster-mint').value=row.mint;
  $('cluster-preview').hidden=true;
  $('cluster-submit').disabled=true;
  clusterStatus('running','读取原查询');
  return pollClusterJob(row.id,0);
}

function clusterRememberReport(report) {
  // Navigation hints only: never persist report contents or trust this as DONE.
  const {name}=caDisplayIdentity(report.mint,report.launch_identity?.metadata,report.market);
  const row={id:report.ca_job_id,mint:report.mint,observed_at:clusterReportAt(report),...clusterTaskBinding(report),
    name:name==='名称未核实'?'':name.slice(0,120)};
  try {
    localStorage.setItem(CLUSTER_REPORTS_KEY,JSON.stringify(
      [row,...clusterSavedReports().filter(item=>item.id!==row.id)].slice(0,10)));
  } catch (_) { /* Storage unavailable must not turn a received report into failure. */ }
  clusterRenderSavedReports();
}

function clusterScopeLabel(scope) {
  return {overview:'摘要',holders:'完整持仓',opening:'开盘与持仓',wallet:'钱包明细',full:'完整尽调'}[scope] || '完整尽调';
}

function clusterPersistPending() {
  try {
    if (clusterActiveJob) sessionStorage.setItem(CLUSTER_PENDING_KEY,JSON.stringify(clusterActiveJob));
    else sessionStorage.removeItem(CLUSTER_PENDING_KEY);
    if (clusterParkedJobs.size) sessionStorage.setItem(CLUSTER_PARKED_KEY,JSON.stringify([...clusterParkedJobs.values()]));
    else sessionStorage.removeItem(CLUSTER_PARKED_KEY);
  } catch (_) { /* Browsing still works without session storage. */ }
}

// Resolving the current parent is a read. Let a different selection cancel
// this step, before any decision to start or resume a collector is made.
let clusterFullLookupVersion=null;

function clusterResumableFull() {
  return clusterCanResumeScan() && clusterActiveJob.scope==='full' &&
    clusterActiveJob.baseJobId===clusterVisibleReport?.ca_job_id;
}

async function clusterFindFull(mint,baseJobId) {
  const report=clusterVisibleReport, version=clusterPollVersion;
  if (clusterFullLookupVersion===version || !report || report.ca_job_id!==baseJobId ||
      report.mint!==mint || $('cluster-mint').value.trim()!==mint) return;
  const current=()=>clusterPollVersion===version && clusterVisibleReport===report &&
    !clusterSubmitting && $('cluster-mint').value.trim()===mint;
  const expectedId=clusterResumableFull()?clusterActiveJob.id:null;
  clusterFullLookupVersion=version;
  clusterRefreshDetailActions();
  clusterDetailStatus('正在读取完整尽调…');
  try {
    const data=await get('/api/cluster-full?mint='+encodeURIComponent(mint)+'&base_job_id='+encodeURIComponent(baseJobId));
    if (!current()) return;
    const {job,base_report_sha256:baseReportSha256}=data;
    if (!clusterValidDigest(baseReportSha256) ||
        (report.saved_report_sha256!==undefined && report.saved_report_sha256!==baseReportSha256))
      throw new Error('CA_BASE_REPORT_CHANGED');
    if (job===null && !expectedId) return {baseReportSha256};
    if (!clusterValidId(job?.job_id) || job.preset!=='standard' ||
        !clusterQueryMatches(job,{id:expectedId,mint,scope:'full',baseJobId,baseReportSha256}))
      throw new Error('CA_FULL_JOB_MISMATCH');
    if (job.status==='PAUSED' && job.resume_available===true)
      return {baseReportSha256,resumeId:job.job_id};
    if (['DONE','RUNNING','QUEUED'].includes(job.status)) return {baseReportSha256,job};
    throw new Error('CA_JOB_NOT_RESUMABLE');
  } catch (error) {
    if (current()) {
      clusterDetailStatus('');
      const message=error?.message==='CA_JOB_NOT_RESUMABLE'?'原尽调暂不能继续':
        error?.message==='CA_BASE_REPORT_CHANGED'?'请重新打开原报告':'完整尽调读取失败，请重试';
      clusterStatus('error',message);
    }
  } finally {
    if (clusterFullLookupVersion===version) {
      clusterFullLookupVersion=null;
      clusterRefreshDetailActions();
    }
  }
}

function clusterFullStatus(historical) {
  clusterStatus('ready',clusterReportTitle(clusterVisibleReport,historical),
    historical?clusterReportTime(clusterVisibleReport):'');
}

function clusterIsDetailScope(scope) { return ['full','opening','holders'].includes(scope); }

function clusterRefreshDetailActions() {
  const busy=clusterSubmitting || clusterJobOwnsForeground();
  $('cluster-full-query').disabled=clusterFullLookupVersion===clusterPollVersion || clusterSubmitting || (busy && !clusterResumableFull());
  const opening=$('cluster-opening-query');
  if (opening) opening.disabled=busy;
  const input=$('cluster-venue');
  if (input) input.disabled=busy;
  const holders=$('cluster-holders-query');
  if (holders) holders.disabled=busy;
  for (const button of $('cluster-result').querySelectorAll?.('[data-cluster-owner]') || []) {
    button.disabled=busy;
  }
}

function clusterJobOwnsForeground() {
  return !!clusterActiveJob && clusterForegroundJobId===clusterActiveJob.id &&
    $('cluster-mint').value.trim()===clusterActiveJob.mint;
}

function clusterCanResumeScan() {
  return clusterJobOwnsForeground() && clusterActiveJob.status==='PAUSED' && clusterActiveJob.resumeAvailable===true &&
    (!clusterParkedJobs.size || $('cluster-pending-select').value===clusterActiveJob.id);
}

function clusterLeaveForeground() {
  clusterForegroundJobId=null;
  $('cluster-continuation').hidden=true;
  clusterRefreshDetailActions();
}

function clusterPresentReport(report) {
  if (report.query_scope==='wallet') {
    // A wallet opened from the directory has no parent on screen. Track it
    // so switching the CA or returning to a pending job clears the panel.
    if (!clusterVisibleReport) clusterVisibleReport=report;
    renderClusterWalletReport(report);
    clusterStatus('ready','');
    return;
  }
  renderClusterReport(report);
  void loadClusterNarrativeSupplement(report);
}


function clusterVenueControl(report) {
  const label=$('cluster-venue-control'), input=$('cluster-venue');
  if (!label || !input) return;
  label.hidden=!['overview','holders'].includes(report.query_scope);
  input.value='';
  const choices=$('cluster-venues');
  if (choices) choices.innerHTML=(report.market?.pool_candidates || [])
    .filter(p=>['meteora','orca'].includes(p?.dex_id) && seriesAddress(p.pair_address))
    .map(p=>'<option value="'+esc(p.pair_address)+'">'+(p.dex_id==='orca'?'Orca':'Meteora')+'</option>').join('');
  input.oninput=()=>{
    $('cluster-opening-query').textContent=input.value.trim()?'查本池开盘':
      report.query_scope==='holders'?'查开盘（复用持仓）':'查开盘与持仓';
  };
}

function clusterVenueName(flow) {
  if (flow?.opening_scope!=='POOL') return '';
  return ({ORCA_WHIRLPOOL_POOL:'Orca Whirlpool',METEORA_DLMM_POOL:'Meteora DLMM'})[flow.address_kind] || '指定池';
}

function clusterOpeningHeading(flow) {
  const el=$('cluster-opening-heading');
  if (el) el.textContent=clusterVenueName(flow)?clusterVenueName(flow)+' · 本池首买':'开盘买家';
}

function clusterRequestedVenue(scope,mint) {
  if (scope!=='opening') return;
  const value=$('cluster-venue')?.value?.trim();
  if (!value) return;
  if (value===mint || !seriesAddress(value)) {
    clusterDetailStatus('请输入有效的交易池地址');
    return false;
  }
  return value;
}

function clusterSubmitDetail(report,scope) {
  const eligible=scope==='holders' ? report?.query_scope==='overview' || clusterHolderRetry(report) : scope==='opening' ? ['overview','holders'].includes(report?.query_scope)
    : ['overview','opening','holders'].includes(report?.query_scope);
  if (eligible && report.mint===$('cluster-mint').value.trim()) {
    const openingPool=clusterRequestedVenue(scope,report.mint);
    if (openingPool!==false) return clusterStartQuery({mint:report.mint,scope,openingPool,baseJobId:report.ca_job_id});
  }
}

function clusterHasSeparateSupply(report) {
  const h=report.holder_rankings;
  return h?.status==='COMPLETE_SNAPSHOT' && h.provider==='SOLANA_PUBLIC_MAINNET' &&
    h.source==='SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS' && h.same_slot_mint===true &&
    Number.isSafeInteger(h.snapshot_slot) && h.snapshot_slot>0 && h.supply_slot===h.snapshot_slot &&
    h.mint===report.mint && h.decimals===report.decimals && tokenU64(h.supply_raw)>0n &&
    h.supply_raw===h.total_raw && clusterNarrativeDigest(h.response_sha256);
}

// Task state, restoration and GET-only polling. DOM listeners stay in app.js.
function clusterSetJob(jobId,mint,{scope,owner,baseJobId,openingPool,baseReportSha256}={}) {
  clusterHistoryView(null);
  clusterClearNarrativeSupplement();
  clearTimeout(clusterPollTimer);
  clusterPollVersion += 1;
  if (clusterActiveJob && clusterActiveJob.id!==jobId) clusterParkedJobs.set(clusterActiveJob.id,clusterActiveJob);
  clusterParkedJobs.delete(jobId);
  clusterActiveJob = {id:jobId,mint,scope,owner,baseJobId,openingPool,baseReportSha256};
  clusterForegroundJobId=jobId;
  clusterRefreshDetailActions();
  $('cluster-continuation').hidden=true;
  clusterPersistPending();
  clusterShowRecovery(false);
}

function clusterFinishJob() {
  clearTimeout(clusterPollTimer);
  clusterPollVersion += 1;
  if(clusterActiveJob) clusterParkedJobs.delete(clusterActiveJob.id);
  clusterActiveJob = null;
  clusterLeaveForeground();
  clusterPersistPending();
  clusterShowRecovery(clusterParkedJobs.size>0);
}

function clusterReportTitle(report,historical=false) {
  const scope=clusterScopeLabel(report?.query_scope);
  const title=historical ? scope+'历史报告' : scope+'报告已生成';
  return ((report?.query_scope==='full' && report.analysis_completeness?.status==='INCOMPLETE_EVIDENCE') ||
    (report?.query_scope==='holders' && report.holder_rankings?.status!=='COMPLETE_SNAPSHOT'))
    ? title+' · 数据有缺项' : title;
}

function clusterGetErrorReason(error) {
  const message=String(error?.message || '');
  if (message.includes(' 404')) return '原任务当前不存在，可能已随服务重启或清理';
  if (message.includes(' 4') || message.includes(' 5')) return '本地服务返回错误，请检查任务状态';
  if (message==='CLUSTER_JOB_IDENTITY_MISMATCH') return '任务编号或代币与已提交任务不一致';
  return '读取本地服务时连接中断，不代表分析任务失败';
}

async function pollClusterJob(jobId, failures=0, existing=null) {
  clearTimeout(clusterPollTimer);
  if (clusterActiveJob?.id!==jobId) return;
  const version=clusterPollVersion;
  try {
    const job=existing || await get('/api/cluster-analysis?job_id='+encodeURIComponent(jobId));
    if (clusterPollVersion!==version) return;
    if (job.job_id!==jobId || job.mint!==clusterActiveJob.mint || !clusterQueryMatches(job,clusterActiveJob)) {
      throw new Error('CLUSTER_JOB_IDENTITY_MISMATCH');
    }
    Object.assign(clusterActiveJob,clusterTaskBinding(job));
    if (job.status==='PAUSED' || (job.status==='ERROR' && job.resume_available===true)) {
      if (clusterIsDetailScope(clusterActiveJob.scope)) clusterDetailStatus('查询已暂停');
      clusterActiveJob.status='PAUSED';
      clusterActiveJob.resumeAvailable=job.resume_available===true;
      clusterRefreshDetailActions();
      clusterPersistPending();
      $('cluster-resume-scan').disabled=false;
      $('cluster-submit').disabled=false;
      $('cluster-submit').textContent='开始新的分析';
      clusterShowRecovery(true);
      $('cluster-continuation').hidden=!clusterCanResumeScan();
      $('cluster-resume-get').textContent='重新读取任务状态';
      renderClusterPreview(job);
      clusterStatus('error',clusterActiveJob.resumeAvailable?'查询已暂停':'查询暂不能继续');
      return;
    }
    if (job.status==='DONE') {
      // Retain the exact identity until a matching report GET succeeds.
      // A failure must not force the user to submit another expensive POST.
      clusterActiveJob.status='DONE';
      const historical=!!existing || job.restored_from_saved_report===true;
      if (historical) clusterActiveJob.historical=true;
      clusterPersistPending();
      const mint=clusterActiveJob.mint;
      $('cluster-submit').disabled=true;
      clusterShowRecovery(true);
      $('cluster-resume-get').textContent='重试读取报告';
      const loaded=await loadLatestCluster(mint,true,version,jobId);
      if (clusterPollVersion!==version || clusterActiveJob?.id!==jobId) return;
      if (!loaded) {
        if (clusterIsDetailScope(clusterActiveJob.scope)) clusterDetailStatus('报告读取失败');
        clusterStatus('error',clusterReportLoadError==='IDENTITY'?'已有报告属于另一任务，未展示':
          clusterReportLoadError==='RENDER'?'任务已结束，报告显示失败':'任务已结束，报告读取中断',
          clusterReportLoadError==='IDENTITY'?'最新保存报告的任务编号与本次任务不一致；原任务已保留，不会重新扫描':
          clusterReportLoadError==='RENDER'?'报告已经收到，但页面显示异常，请保留此任务并检查浏览器错误':'可只重试读取已有报告，不会重新扫描');
      } else {
        clusterFinishJob();
        $('cluster-submit').disabled=false;
        $('cluster-submit').textContent='重新查询';
        // Completed-job report GET is scoped to its original job ID.
        if (!clusterLastReportJobVerified) clusterStatus('running','历史报告');
        else if (job.query_scope==='full') clusterFullStatus(historical);
      }
      return;
    }
    if (job.status==='ERROR') {
      if (clusterIsDetailScope(clusterActiveJob.scope)) clusterDetailStatus('查询失败，请重试');
      renderClusterPreview(job);
      clusterFinishJob();
      $('cluster-submit').disabled=false;
      $('cluster-submit').textContent='重新查询';
      clusterStatus('error','分析任务失败',clusterErrorMessage(job.error));
      return;
    }
    if (job.status!=='QUEUED' && job.status!=='RUNNING') {
      throw new Error('CLUSTER_JOB_STATUS_UNKNOWN');
    }
    clusterPersistPending();
    clusterShowRecovery(false);
    $('cluster-resume-get').textContent='继续读取原任务';
    if (clusterIsDetailScope(clusterActiveJob.scope)) {
      const stage=clusterProgressDetail(job);
      clusterDetailStatus(job.status==='QUEUED' ? '排队中…' :
        [clusterScopeLabel(clusterActiveJob.scope)+'进行中',stage,
          clusterVisibleReport && '当前显示'+clusterScopeLabel(clusterVisibleReport.query_scope)]
          .filter(Boolean).join(' · '));
    }
    renderClusterPreview(job);
    clusterStatus('running',job.status==='QUEUED'?'排队中':'查询中',clusterProgressDetail(job));
    clusterPollTimer=setTimeout(()=>pollClusterJob(jobId,0),1200);
  } catch (e) {
    if (clusterPollVersion!==version) return;
    const message=String(e?.message||'');
    // Only a short non-identifying job prefix is retained in browser diagnostics
    console.warn('CA_JOB_GET_READ_INTERRUPTED', {job:jobId.slice(0,8), at:new Date().toISOString(), detail:clusterGetErrorReason(e), failed_get_attempt:failures+1});
    const terminal=message.includes(' 404') || message==='CLUSTER_JOB_IDENTITY_MISMATCH' || message==='CLUSTER_JOB_STATUS_UNKNOWN';
    clusterShowRecovery(true);
    $('cluster-submit').disabled=true;
    if (!terminal && failures<CLUSTER_GET_MAX_RETRIES) {
      const ms=1500*(2**failures);
      clusterStatus('running','任务状态读取中断，正在恢复',clusterGetErrorReason(e));
      clusterPollTimer=setTimeout(()=>pollClusterJob(jobId,failures+1),ms);
    } else {
      if (clusterIsDetailScope(clusterActiveJob.scope)) clusterDetailStatus('任务状态暂不可读');
      clusterStatus('error','任务状态暂时无法读取',clusterGetErrorReason(e)+' · 自动重试已停止');
      $('cluster-submit').disabled=false;
      $('cluster-submit').textContent='开始新的分析';
    }
  }
}

async function clusterLoadHistoricalCache() {
  if (clusterSubmitting) return;
  const mint=$('cluster-mint').value.trim() || clusterActiveJob?.mint;
  clusterLeaveForeground();
  if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(mint || '')) {
    clusterHideReport();
    $('cluster-preview').hidden=true;
    return clusterStatus('error','请输入完整的 Solana CA');
  }
  clusterPollVersion += 1;
  clearTimeout(clusterPollTimer);
  const version=clusterPollVersion;
  const jobId=clusterActiveJob?.id || null;
  clusterHistoryView({mint});
  const input=$('cluster-mint').value.trim();
  clusterHideReport();
  $('cluster-preview').hidden=true;
  clusterStatus('running','读取历史报告');
  let phase='GET';
  try {
    const report=await get('/api/cluster-latest?mint='+encodeURIComponent(mint));
    if (clusterPollVersion!==version ||
        (clusterActiveJob?.id||null)!==jobId ||
        $('cluster-mint').value.trim()!==input) return;
    if (report?.mint!==mint || !clusterSolana(report) || (report.ca_job_id!==undefined &&
        !clusterQueryMatches(report,{mint,id:report.ca_job_id}))) throw new Error('CACHE_MINT_MISMATCH');
    // A successful report GET does not guarantee that the HTML renderer succeeded.
    phase='RENDER';
    clusterPresentReport(report);
    if (clusterValidId(report.ca_job_id)) {
      clusterRememberReport(report);
      clusterHistoryView({mint,id:report.ca_job_id});
    }
    const binding=clusterValidId(report.ca_job_id) ? '' : ' · 任务编号未核实';
    clusterStatus('ready',clusterReportTitle(report,true)+binding,clusterReportTime(report));
  } catch (_) {
    if (clusterPollVersion!==version ||
        (clusterActiveJob?.id||null)!==jobId ||
        $('cluster-mint').value.trim()!==input) return;
    if (phase==='RENDER') {
      console.error('CA_REPORT_RENDER_FAILED',{kind:'ReportDisplayError'});
      clusterStatus('error','历史报告显示失败','报告已收到，但页面无法显示');
    } else {
      clusterStatus('error','历史缓存读取失败','没有可核对的同 CA 报告');
    }
  } finally {
    // Editing the input invalidates this report, but the paused job must stay
    // reachable even when the response is discarded above.
    if (clusterPollVersion===version && (clusterActiveJob?.id||null)===jobId) {
      $('cluster-submit').disabled=false;
      $('cluster-submit').textContent='开始新的分析';
      clusterShowRecovery(!!clusterActiveJob || clusterParkedJobs.size>0);
    }
  }
}

function clusterHandleMintChange() {
  const mint=$('cluster-mint').value.trim();
  if (clusterVisibleReport && clusterVisibleReport.mint!==mint) {
    clusterHideReport();
    clusterStatus('ready','');
  } else {
    clusterClearNarrativeSupplement();
  }
  if (clusterSubmitting) return;
  clusterHistoryView(null);
  if (clusterActiveJob && clusterActiveJob.mint===mint && clusterJobOwnsForeground()) return;
  clusterLeaveForeground();
  // The worker keeps its job. Stop only this view's polling while another CA is entered.
  clearTimeout(clusterPollTimer);
  clusterPollVersion++;
  $('cluster-preview').hidden=true;
  $('cluster-continuation').hidden=true;
  $('cluster-submit').disabled=false;
  $('cluster-submit').textContent='开始查询';
  $('cluster-resume-get').textContent='继续读取原任务';
  clusterShowRecovery(!!clusterActiveJob || clusterParkedJobs.size>0);
  clusterStatus('ready','');
}

function clusterRestorePending() {
  const parked=clusterSessionValue(CLUSTER_PARKED_KEY);
  if (Array.isArray(parked)) for (const job of parked) if (clusterValidPending(job)) clusterParkedJobs.set(job.id,job);
  const j=clusterSessionValue(CLUSTER_PENDING_KEY);
  const view=clusterSessionValue(CLUSTER_HISTORY_VIEW_KEY);
  if (view && seriesAddress(view.mint) && (clusterValidPending(j) || clusterParkedJobs.size)) {
    if (clusterValidPending(j)) {
      clusterActiveJob=j;
      clusterParkedJobs.delete(j.id);
    }
    $('cluster-mint').value=view.mint;
    clusterShowRecovery(true);
    if (clusterSavedReports().some(row=>row.id===view.id && row.mint===view.mint)) void clusterReadSavedReport(view.id);
    return;
  }
  if (!clusterValidPending(j)) { clusterShowRecovery(clusterParkedJobs.size>0); return; }
  clusterSetJob(j.id,j.mint,j);
  $('cluster-mint').value=j.mint;
  clusterRefreshDetailActions();
  clusterStatus('running','恢复查询');
  pollClusterJob(j.id,0);
}

async function clusterReadSavedReport(id) {
  if (clusterSubmitting) return;
  const row=(clusterDirectory?.rows || clusterSavedReports()).find(item=>item.id===id);
  if (clusterDirectory && row && row.status!=='DONE') return clusterOpenDirectoryTask(row);
  if (!row) return;
  clusterLeaveForeground();
  clusterHistoryView(row);
  closeClusterPopover($('cluster-reports').closest?.('details'));
  // Browsing a saved report pauses polling, but never replaces the pending job.
  clearTimeout(clusterPollTimer);
  const version=++clusterPollVersion;
  $('cluster-mint').value=row.mint;
  clusterHideReport();
  $('cluster-preview').hidden=true;
  $('cluster-submit').disabled=true;
  clusterShowRecovery(false);
  clusterStatus('running','读取历史报告');
  const current=()=>clusterPollVersion===version && $('cluster-mint').value.trim()===row.mint;
  try {
    const report=await get('/api/cluster-latest?mint='+encodeURIComponent(row.mint)+'&job_id='+encodeURIComponent(row.id));
    if (!current()) return;
    if (report?.mint!==row.mint || report.ca_job_id!==row.id || !clusterQueryMatches(report,row))
      throw new Error('SAVED_REPORT_IDENTITY_MISMATCH');
    clusterPresentReport(report);
    clusterRememberReport(report);
    clusterStatus('ready',clusterReportTitle(report,true),clusterReportTime(report));
  } catch (_) {
    if (!current()) return;
    clusterHideReport();
    clusterStatus('error','选中报告读取或核对失败','可重试读取此报告；原待恢复任务已保留，不会重新扫描');
  } finally {
    if (clusterPollVersion===version) {
      $('cluster-submit').disabled=false;
      $('cluster-submit').textContent='开始新的分析';
      clusterShowRecovery(!!clusterActiveJob || clusterParkedJobs.size>0);
    }
  }
}
