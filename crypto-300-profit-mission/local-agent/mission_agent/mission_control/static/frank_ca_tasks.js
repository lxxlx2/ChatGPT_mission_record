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
