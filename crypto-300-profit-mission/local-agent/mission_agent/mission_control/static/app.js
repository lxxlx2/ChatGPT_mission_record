const $ = (id) => document.getElementById(id);
const f01PageOpenedAtEpoch = Date.now() / 1000;
const f01FirstSeenKeys = new Set();
const f01ObservedLagSeconds = [];

const USDC_MINT = 'EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v';
const WSOL_MINT = 'So11111111111111111111111111111111111111112';
// Older reports can label the protocol's global pool_authority PDA as system-owned.
const METEORA_DAMM_V2_AUTHORITY = 'HLnpSz9h2S4hiLQ43rnSD9XkcUThA7B8hQMKmDaiTLcC';
const globalPoolVaults = new Map([
  ['7s1da8DduuBFqGra5bJBjpnvL5E9mGzCuMk1Qkh4or2Z','Jupiter 借贷金库'],
  ['GpMZbSM2GgvTKHJirzeGfMFoaZ8UR2X7F4v8vHTvxFbL','Raydium CPMM 金库'],
  ['5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1','Raydium AMM V4 金库'],
  ['WLHv2UAZm6z4KyaaELi5pjdbJh6RESMva1Rnn8pJVVh','Raydium LaunchLab 金库'],
  ['FhVo3mqL8PW5pH5U2CN4XE33DokiyZnUwuGpH2hmHLuM','Meteora DBC 金库'],
  [METEORA_DAMM_V2_AUTHORITY,'Meteora DAMM V2 金库'],
]);
const PUMP_MAYHEM_VAULT = 'BwWK17cbHxwWBKZkUYvzxLcNQ1YVyaFezduWbtm2de6s';

const esc = (v) => String(v ?? '').replace(/[&<>"']/g, c => ({
  '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
}[c]));

function decimalDisplay(digits,point,compactUnit) {
  const whole=(point>0 ? digits.slice(0,point).padEnd(point,'0') : '0').replace(/^0+(?=\d)/,'');
  const decimals=point<0 ? '0'.repeat(-point)+digits : digits.slice(point);
  const first=decimals.search(/[1-9]/);
  if (first<0) return whole;

  // Keep leading zeros for place value and round on decimal digits.
  const places=compactUnit ? 2 : first+2;
  let display=whole+decimals.slice(0,places).padEnd(places,'0');
  if (decimals[places]>='5') display=(BigInt(display)+1n).toString().padStart(places+1,'0');
  const tail=display.slice(-places).replace(/0+$/,'');
  return display.slice(0,-places)+(tail ? '.'+tail : '');
}

const compactNumberUnits=['','K','M','B','T'];

function formatMoney(value, {prefix='',missing='暂无',signed=false,zero=true,compact=false,plus=false}={}) {
  if (typeof value!=='number' && typeof value!=='string') return missing;
  const parts=/^(-?)(\d+)(?:\.(\d+))?(?:e([+-]?\d{1,3}))?$/i.exec(String(value));
  if (!parts || !Number.isFinite(Number(value)) || (parts[1] && !signed)) return missing;
  const [,sign,integer,fraction='',exponent='0']=parts;
  const digits=integer+fraction;
  const first=digits.search(/[1-9]/);
  if (first<0) return zero ? prefix+'0' : missing;

  const point=integer.length+Number(exponent);
  const maxUnit=compactNumberUnits.length-1;
  let unit=compact ? Math.max(0,Math.min(maxUnit,Math.floor((point-first-1)/3))) : 0;
  let amount=decimalDisplay(digits,point-unit*3,unit>0);
  if (compact && amount==='1000' && unit<maxUnit) {
    unit+=1;
    amount='1';
  }
  const [whole,decimal]=amount.split('.');
  const grouped=whole.replace(/\B(?=(\d{3})+(?!\d))/g,',');
  return (sign || (plus ? '+' : ''))+prefix+grouped+(decimal ? '.'+decimal : '')+compactNumberUnits[unit];
}

function formatUnitPrice(value, {prefix='',missing='暂无',signed=false}={}) {
  return formatMoney(value,{prefix,missing,signed,zero:signed});
}

const short = (value, left=6, right=4) =>
  value ? `${value.slice(0,left)}…${value.slice(-right)}` : '暂无';

const age = (ts) => {
  if (!ts) return '时间未知';
  const sec = Math.max(0, Math.floor(Date.now()/1000 - Number(ts)));
  if (sec < 60) return `${sec}秒前`;
  if (sec < 3600) return `${Math.floor(sec/60)}分钟前`;
  if (sec < 86400) return `${Math.floor(sec/3600)}小时前`;
  return `${Math.floor(sec/86400)}天前`;
};

const decisionLabel = {
  BUY:'可跟',
  SMALL_BUY:'小仓跟',
  WAIT:'等待',
  NO_BUY:'不跟',
  UNASSESSED:'未评估',
};

const patternLabel = {
  ACCUMULATION:'持续建仓',
  MULTIPLE:'多次强加仓（本轮历史模型记录）',
  REENTRY_WATCH:'重新建仓观察',
  NONE:'无跟单模式',
};

const stateLabel = {
  OPEN:'模型标记持有（未独立核实）',
  CLOSED:'模型标记已退出',
  INVENTORY_UNDETERMINED:'仓位不明',
};

const sideLabel = {
  BUY:'买入',
  ADD:'加仓',
  REENTRY:'重新建仓',
  SELL:'卖出',
  EXIT:'退出仓位',
  SELL_POSITION_UNRESOLVED:'卖出待确认',
  ACTIVE_TRADE:'主动交易',
  REVIEW:'待复核',
};

const runtimeLabel = {
  LIVE:'正常',
  RUNNING:'正常',
  OK:'正常',
  STARTING:'启动中',
  DEGRADED:'异常降级',
  OFFLINE:'离线',
  STOPPED:'已停止',
  STALE:'心跳过期',
  UNKNOWN:'未知',
};

const reasonText = {
  FRANK_RUNTIME_NOT_LIVE:'Frank 实时监控当前不在线，先不跟。',
  POSITION_STATE_CLOSED:'Frank 已经退出该仓位，不跟。',
  POSITION_STATE_INVENTORY_UNDETERMINED:'无法确认 Frank 当前仓位，不跟。',
  INVENTORY_UNDETERMINED:'无法确认 Frank 当前持仓数量，不跟。',
  ZERO_OR_NEGATIVE_INVENTORY:'Frank 当前已没有可确认持仓，不跟。',
  LATEST_ACTION_SELL:'Frank 最新动作是卖出，等待新的买入序列。',
  NO_FOLLOW_PATTERN:'目前还没有形成可跟随的建仓模式。',
  FRANK_BUY_SIGNAL_STALE_OR_UNKNOWN:'Frank 最近有效买入已经过期或时间未知，当前不追。',
  CRITICAL_DATA_INCOMPLETE:'关键价格或执行数据不完整，等待数据恢复。',
  QUOTE_METRICS_INVALID:'Jupiter 报价缺少有效成交价或价格冲击数据。',
  NO_EXECUTABLE_JUPITER_ROUTE:'Jupiter 当前没有可执行的跟单路径，不跟。',
  PRICE_TOO_FAR_FROM_FRANK:'当前价格已经离 Frank 买入价太远，暂时不追。',
  EXECUTION_IMPACT_TOO_HIGH:'指定交易金额下预计价格冲击超过阈值，不应视为可执行建议。',
  EXECUTION_NOT_ASSESSED_USER_AMOUNT_MISSING:'Frank 的链上行为已单独记录；没有用户指定的金额，未评估执行价格和冲击。',
  FRANK_MULTIPLE_ACTIVE:'Frank 已观察到多次强加仓模型事件；是否可以跟随以本次结论为准。',
  PRICE_STILL_CLOSE_TO_FRANK:'当前成交价仍接近 Frank 的参考买入价。',
  EXECUTION_IMPACT_ACCEPTABLE:'当前预计价格冲击在可接受范围。',
  FRANK_PATTERN_ACTIVE:'Frank 当前仍处于可跟随建仓模式。',
  FRANK_REENTRY_WATCH_ACTIVE:'Frank 清仓后重新建仓，已进入观察；目前还没有形成持续建仓或多次强加仓信号。',
  FOLLOWABLE_WITH_SMALL_SIZE:'当前条件只适合小仓跟随。',
  ACCUMULATION_NOT_MULTIPLE:'目前只是持续建仓，还没有升级到强 MULTIPLE。',
  PRICE_DEVIATION_ABOVE_BUY_LIMIT:'价格偏离超过“正常跟随”阈值，只适合小仓。',
  PRICE_IMPACT_ABOVE_BUY_LIMIT:'价格冲击超过“正常跟随”阈值，只适合小仓。',
};

const missingText = {
  FRESH_FRANK_BUY:'缺少 10 分钟内的新鲜 Frank 买入。',
  LIVE_FRANK_RUNTIME:'Frank 实时监控不在线。',
  QUOTE_TIMESTAMP:'Jupiter 报价没有有效时间戳。',
  QUOTE_STALE:'Jupiter 报价已过期。',
  EXECUTION_PRICE_OR_IMPACT:'缺少当前成交价或价格冲击。',
  TOKEN_DECIMALS_UNKNOWN:'Token decimals 未确认。',
  JUPITER_QUOTE_UNAVAILABLE:'Jupiter 当前报价不可用。',
  USER_ORDER_AMOUNT_NOT_SPECIFIED:'未指定用户交易金额，因此没有请求执行报价。',
};

function translated(map, raw, fallback='未知') {
  if (raw == null || raw === '') return fallback;
  return map[raw] || String(raw);
}

function badge(value, labelMap=decisionLabel) {
  const cls = String(value || 'unknown').toLowerCase().replaceAll('_','-');
  const label = translated(labelMap,value,String(value || '未知'));
  return `<span class="badge ${esc(cls)}" title="原始状态：${esc(value || 'UNKNOWN')}">${esc(label)}</span>`;
}

function quoteAsset(asset) {
  if (asset === USDC_MINT) return 'USDC';
  if (asset === WSOL_MINT) return 'SOL';
  return asset || '未知资产';
}

function frankQuote(x) {
  const asset = x.latest_buy_original_quote_asset || x.latest_buy_quote_asset;
  const qty = x.latest_buy_original_quote_quantity || x.latest_buy_quote_quantity;
  const parsed = Number(qty);
  const hasAmount = Boolean(asset) && qty != null && qty !== '' && Number.isFinite(parsed) && parsed > 0;
  const predicate = x.latest_buy_amount_predicate;
  const verified = (predicate === 'USDC_DIRECT_NUMERIC' && asset === USDC_MINT) ||
    (predicate === 'SOL_EVENT_TIME_USDC_VERIFIED' && x.latest_buy_quote_was_normalized === true);
  const at = Number(x.latest_buy_at);
  const when = x.latest_buy_at != null && x.latest_buy_at !== '' && Number.isFinite(at) && at > 0
    ? new Date(at * 1000).toLocaleString('zh-CN') : '时间未确认';
  const timestamp = `<span class="subvalue">已识别买入时间：${esc(when)}</span>`;
  if (!hasAmount) return `未确认（原始支付数据不足）${timestamp}`;
  const observed = `${formatMoney(qty)} ${esc(quoteAsset(asset))}`;
  if (!verified) {
    const explanation = ({
      COMPOSITE_QUOTE_LEGS:'复合报价可能含其他资金腿',
      ROUTED_RESIDUAL_ASSETS:'多资产路线的最终目标成本不可核实',
      ROUTE_EVIDENCE_UNVERIFIED:'交易路线证据不足',
      NON_USDC_QUOTE:'非 USDC 报价尚未确认完整成本'
    })[x.latest_buy_amount_predicate_reason] || '完整支付成本缺少验证';
    return `未确认（已识别资金腿：${observed}；${esc(explanation)}，不代表完整支付）${timestamp}`;
  }
  const conversion = x.latest_buy_quote_was_normalized && x.latest_buy_usdc_equivalent != null
    ? `<span class="subvalue">${formatMoney(x.latest_buy_usdc_equivalent)} USDC（历史换算）</span>` : '';
  return `${observed}${conversion}${timestamp}`;
}

function reasonFor(x) {
  const reasons = Array.isArray(x.reasons) ? x.reasons : [];
  const missing = Array.isArray(x.missing) ? x.missing : [];
  const pieces = [];
  for (const r of reasons) pieces.push(reasonText[r] || r);
  for (const m of missing) pieces.push(missingText[m] || m);
  const unique = [...new Set(pieces.filter(Boolean))];
  if (unique.length) return unique.join(' ');
  if (x.decision === 'UNASSESSED') return '等待 Mission Control 完成首次评估。';
  return '当前没有额外说明。';
}

function copyButton(value, label='复制') {
  if (!value) return '';
  return `<button class="copy-btn" type="button" data-copy="${esc(value)}">${esc(label)}</button>`;
}

function researchLinks(mint) {
  if (!mint) return '';
  const encoded = encodeURIComponent(mint);
  return `<a class="link-btn" href="https://solscan.io/token/${encoded}" target="_blank" rel="noreferrer">Solscan ↗</a> <a class="link-btn" href="https://gmgn.ai/sol/token/${encoded}" target="_blank" rel="noreferrer">GMGN 图表 ↗</a>`;
}

function tokenIdentity(mint) {
  if (!mint) return '<span class="muted">CA 未知</span>';
  return `
    <div class="ca-row">
      <span class="ca-label">CA</span>
      <code class="ca-full">${esc(mint)}</code>
      ${copyButton(mint,'复制 CA')}
      <button class="link-btn" type="button" data-cluster-ca="${esc(mint)}">链上查询</button>
    </div>`;
}

async function copyText(value, button) {
  try {
    await navigator.clipboard.writeText(value);
  } catch (_) {
    const area = document.createElement('textarea');
    area.value = value;
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    document.execCommand('copy');
    area.remove();
  }
  const old = button.textContent;
  button.textContent = '已复制';
  button.classList.add('copied');
  showToast('已复制到剪贴板');
  setTimeout(() => {
    button.textContent = old;
    button.classList.remove('copied');
  }, 1200);
}

function showToast(text) {
  const toast = $('toast');
  toast.textContent = text;
  toast.classList.add('show');
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => toast.classList.remove('show'), 1400);
}

document.addEventListener('click', (event) => {
  const clusterButton = event.target.closest('[data-cluster-ca]');
  if (clusterButton) {
    const mint=clusterButton.dataset.clusterCa;
    $('cluster-mint').value=mint;
    clusterHandleMintChange();
    setView('cluster');
    $('cluster-mint').focus();
    showToast('已带入 CA，可直接开始查询');
    return;
  }
  const button = event.target.closest('[data-copy]');
  if (!button) return;
  copyText(button.dataset.copy,button);
});

function getReadFailure(path, phase, status=null) {
  // Only fixed local endpoint names are safe for the page. Never include
  // query identifiers, response bodies or the browser's exception text.
  const endpoint=String(path).split('?')[0];
  const known=["/api/frank-signed-activity","/api/frank-intelligence","/api/frank-activity-watch","/api/runtime","/api/control-health","/api/candidates","/api/trades","/api/review-activity","/api/decisions","/api/coverage","/api/frank-observed-watchlist","/api/follow-opportunities","/api/cluster-latest","/api/cluster-analysis"];
  const label=known.includes(endpoint) ? endpoint : '本地接口';
  const http=Number.isInteger(status)&&status>=100&&status<=599 ? ' '+status : '';
  return new Error('GET '+label+http+' ['+phase+']');
}

async function get(path) {
  let r;
  const headers=path==='/api/frank-observed-watchlist?personal=1' || path==='/api/cluster-history' || path.startsWith('/api/cluster-full?')
    ? {'X-Frank-Research-Read':'1'} : path.startsWith('/api/cluster-latest?') ? {'X-Frank-Report-Digest':'1'} : undefined;
  try { r=await fetch(path,{cache:'no-store',headers}); }
  catch (_) { throw getReadFailure(path,'NETWORK'); }
  if (!r.ok) throw getReadFailure(path,'HTTP',r.status);
  try {
    const data=await r.json();
    if (path.startsWith('/api/cluster-latest?') && r.headers?.get?.('X-Frank-Recover-Holders')==='1')
      data.can_recover_holders=true;
    return data;
  }
  catch (_) { throw getReadFailure(path,'JSON',r.status); }
}

function renderRuntime(runtime, control) {
  const rawStatus = runtime.status || 'UNKNOWN';
  const heartbeat = Number(runtime.heartbeat_age_seconds);
  const heartbeatText = Number.isFinite(heartbeat)
    ? `上次心跳 ${Math.round(heartbeat)} 秒前`
    : '心跳时间未知';
  const controlText = translated(runtimeLabel,control?.status,'未知');
  const hasBreakdown = control?.manual_review_breakdown_available === true;
  const actionable = Number(hasBreakdown
    ? control?.manual_review_actionable_count
    : control?.manual_review_total_count);
  const expired = Number(hasBreakdown ? control?.manual_review_expired_unsent_count : 0);
  const pending = Number(hasBreakdown ? control?.manual_review_pending_count : 0);
  const reviewParts = [];
  if (!hasBreakdown && control?.manual_review_breakdown_error) {
    reviewParts.push('<span>· 通知分类暂不可用，需核查数据库</span>');
  }
  if (Number.isFinite(pending) && pending > 0) {
    const gmail = Number(control?.manual_review_pending_gmail_count) || 0;
    const local = Number(control?.manual_review_pending_local_count) || 0;
    const other = Number(control?.manual_review_pending_other_count) || 0;
    reviewParts.push('<span title="可能已发送，等待 Gmail Sent 或本地投递结果核验；不得自动重发">· 投递结果待确认 ' +
      esc(pending) + '（邮件 ' + esc(gmail) + '，本地 ' + esc(local) +
      '，其他 ' + esc(other) + '）</span>');
  }
  if (Number.isFinite(actionable) && actionable > 0) {
    const gmail = Number(hasBreakdown
      ? control?.manual_review_actionable_gmail_count
      : control?.manual_review_gmail_count) || 0;
    const local = Number(hasBreakdown
      ? control?.manual_review_actionable_local_count
      : control?.manual_review_local_count) || 0;
    const other = Number(hasBreakdown ? control?.manual_review_actionable_other_count : 0) || 0;
    reviewParts.push(`<span title="人工复核队列（不包括另外单列的投递待确认记录）">· 通知异常待复核 ${esc(actionable)}（邮件 ${esc(gmail)}，本地 ${esc(local)}，其他 ${esc(other)}）</span>`);
  }
  if (Number.isFinite(expired) && expired > 0) {
    const gmail = Number(control?.manual_review_expired_unsent_gmail_count) || 0;
    const local = Number(control?.manual_review_expired_unsent_local_count) || 0;
    reviewParts.push(`<span title="SQLite 记录显示首次投递前已过期、未记录发送尝试；未独立核实 Gmail Sent；审计记录保留，不会自动重发">· 历史过期拦截 ${esc(expired)}（邮件 ${esc(gmail)}，本地 ${esc(local)}；数据库无发送尝试记录）</span>`);
  }
  const reviewText = reviewParts.join('');

  $('runtime').className = `runtime ${String(rawStatus).toLowerCase()}`;
  $('runtime').innerHTML = `
    <div class="runtime-main">
      ${badge(rawStatus,runtimeLabel)}
      <strong>Frank 监控${translated(runtimeLabel,rawStatus,'未知')}</strong>
      <span>· ${esc(heartbeatText)}</span>
      <span>· 跟单引擎${esc(controlText)}</span>
      ${reviewText}
    </div>`;
}

function renderStats(candidates, runtime, coverage, f01Verified) {
  const w = coverage?.windows?.['24h'] || {};
  const action = f01Verified ? 0 : '待核实';
  const items = [
    ['Frank状态', translated(runtimeLabel,runtime.status,'未知')],
    ['24h已索引签名', w.indexed_signatures ?? '—'],
    ['本地已识别买入', w.recognized_buys ?? '—'],
    ['本地已识别卖出', w.recognized_sells ?? '—'],
    ['24h待复核', w.unknown_needs_review ?? '—'],
    ['当前可跟候选', action],
  ];
  $('stats').innerHTML = items.map(([key,value]) =>
    `<div class="stat"><span>${esc(key)}</span><strong>${esc(value)}</strong></div>`
  ).join('');
}

const watchLabels = {
  MODEL_OPEN:'模型标记持有（未独立核实）',
  NEEDS_INVENTORY_REVIEW:'持仓待核实',
  HISTORICAL_EXIT:'历史退出',
  WATCH_UNRESOLVED:'有买入，后续状态待核',
  HISTORY_SELL_ONLY:'历史卖出，原仓位待核',
  MODEL_STATE_ONLY:'仅有模型记录',
  PASSIVE_RECEIPT_ONLY:'仅有被动转入，未见本地买卖',
  OTHER_ACCOUNT_ACTIVITY:'仅有账户活动，缺少买卖证据',
  USER_ONLY:'用户添加，尚无本地链上记录',
};

let walletWatchData = {status:'LOADING',rows:[],summary:{}};

function renderFrankWatchlist(payload) {
  walletWatchData = payload || {status:'UNAVAILABLE',rows:[],summary:{}};
  const all = Array.isArray(walletWatchData.rows) ? walletWatchData.rows : [];
  const summary = walletWatchData.summary || {};
  const reconciliation = walletWatchData.snapshot_reconciliation || null;
  const filter = $('watch-filter')?.value || 'WATCH_NOW';
  const search = ($('watch-search')?.value || '').trim().toLowerCase();
  const rows = all.filter(x =>
    (filter === 'ALL' || (
      filter === 'WATCH_NOW' ? (x.user_metadata?.watch_override !== 'HIDE' &&
        (x.user_metadata?.watch_override === 'FOLLOW' || ['MODEL_OPEN', 'NEEDS_INVENTORY_REVIEW', 'WATCH_UNRESOLVED'].includes(x.watch_state))) :
      filter === 'USER_FOLLOW' ? x.user_metadata?.watch_override === 'FOLLOW' :
      filter === 'USER_HIDDEN' ? x.user_metadata?.watch_override === 'HIDE' :
      filter === 'USER_PINNED' ? x.user_metadata?.pinned === true :
      filter === 'PRIMARY' ? x.origin_scope !== 'SIGNATURE_TOKEN_DELTA_ONLY' :
      filter === 'SNAPSHOT_NONZERO' ? x.snapshot_inventory_state === 'NONZERO_AT_SLOT' :
      filter === 'MODEL_MISMATCH' ? !!x.model_chain_disagreement :
      x.watch_state === filter
    )) &&
    (!search || String(x.mint || '').toLowerCase().includes(search))
  );
  const sortWeight = (x) => x.snapshot_inventory_state === 'NONZERO_AT_SLOT'
    ? (x.watch_state === 'MODEL_OPEN' ? 0 : 1)
    : (x.watch_state === 'MODEL_OPEN' ? 2 : 3);
  rows.sort((a,b) => Number(b.user_metadata?.pinned === true)-Number(a.user_metadata?.pinned === true) || sortWeight(a)-sortWeight(b) ||
    (Number(b.last_event_time || 0)-Number(a.last_event_time || 0)));
  $('watch-total-count').textContent = String(summary.total_observed ?? all.length);
  const datedSnapshot = walletWatchData.snapshot_status === 'DATED_POINT_IN_TIME_NOT_LIVE';
  const sourceDate = datedSnapshot
    ? String(walletWatchData.snapshot_date_bangkok || '未提供日期')
    : '';
  $('watch-scope').textContent = walletWatchData.status === 'SOURCE_UNAVAILABLE'
    ? '本地索引暂不可读'
    : datedSnapshot
      ? '历史链上余额核验：' + sourceDate + '，非实时'
      : '仅本地索引，链上余额未核实';
  $('watch-summary').textContent = '已观察 ' + String(summary.total_observed ?? all.length) +
    ' · 重点待观察 ' + String(all.filter(x =>
      ['MODEL_OPEN', 'NEEDS_INVENTORY_REVIEW', 'WATCH_UNRESOLVED'].includes(x.watch_state)).length) +
    ' · 模型持有 ' + String(summary.model_open ?? '—') +
    ' · 待核 ' + String(summary.inventory_needs_review ?? '—') +
    ' · 历史退出 ' + String(summary.historical_exit ?? '—') +
    ' · 仅被动转入 ' + String(summary.passive_receipt_only ?? 0) +
    ' · 其他账户活动 ' + String(summary.other_account_activity_only ?? 0) +
    (reconciliation
      ? ' · 样本核验非零 ' + String(reconciliation.nonzero_at_snapshot ?? '—') +
        ' · 模型冲突 ' + String(
          Number(reconciliation.model_closed_with_remaining_tokens || 0) +
          Number(reconciliation.model_unknown_with_remaining_tokens || 0) +
          Number(reconciliation.model_open_with_zero_tokens || 0) +
          Number(reconciliation.model_uncertain_nonzero || 0))
      : ' · 尚无链上余额样本') +
    ' · 当前筛选 ' + rows.length;
  if (walletWatchData.status === 'SOURCE_UNAVAILABLE') {
    $('watch-rows').innerHTML = '<tr><td colspan="6">本地 Frank 历史库不可读取，未知状态没有按零仓位处理。</td></tr>';
    return;
  }
  $('watch-rows').innerHTML = rows.map(x => {
    const mint = x.mint || '';
    const signatureIsLatest = Number(x.last_signature_activity_time || 0) >
      Number(x.last_event_time || 0);
    const sig = (signatureIsLatest ? x.last_signature_activity_signature : x.last_event_signature)
      || x.last_signature_activity_signature || '';
    const lastTime = signatureIsLatest ? x.last_signature_activity_time
      : (x.last_event_time || x.last_signature_activity_time);
    const last = lastTime
      ? new Date(Number(lastTime) * 1000).toLocaleString('zh-CN')
      : '时间未核实';
    const txLink = sig
      ? '<a href="https://solscan.io/tx/' + encodeURIComponent(sig) +
        '" target="_blank" rel="noreferrer">交易 ↗</a>'
      : '无交易签名';
    const chainState = x.snapshot_inventory_state;
    const balance = chainState === 'NONZERO_AT_SLOT'
      ? '样本余额：' + esc(formatMoney(x.snapshot_token_quantity)) + ' 代币'
      : chainState === 'ZERO_AT_SLOT'
        ? '样本余额：0'
        : '链上余额未核实';
    const proof = x.snapshot_verified_slot
      ? ' · slot ' + esc(x.snapshot_verified_slot)
      : '';
    const mismatch = x.model_chain_disagreement
      ? '<div class="watch-mismatch">模型与链上记录有差异，需追溯</div>'
      : '';
    const queryLink = 'https://gmgn.ai/sol/token/' + encodeURIComponent(mint);
    return '<tr>' +
      '<td><code title="' + esc(mint) + '">' + esc(short(mint,9,6)) + '</code> ' +
        copyButton(mint,'复制 CA') + '</td>' +
      '<td>' + esc(watchLabels[x.watch_state] || x.watch_state || '待核') +
        (x.user_metadata?.pinned ? '<div>用户收藏</div>' : '') +
        (x.user_metadata?.watch_override === 'FOLLOW' ? '<div>用户关注</div>' : x.user_metadata?.watch_override === 'HIDE' ? '<div>用户隐藏</div>' : '') +
        mismatch +
        (x.owner_index_gap_status === 'DATED_ATA_VS_OWNER_INDEX_SCOPE'
          ? '<div class="watch-mismatch">ATA 与主钱包账户键索引覆盖范围不同：' +
            '窗口前 ' + esc(x.ata_outside_index_window_signatures) + ' 条，窗口内 ' +
            esc(x.ata_inside_index_window_signatures) + ' 条；窗口内失败 ' +
            esc(x.ata_inwindow_failed_signatures) + ' 条、成功未验证 ' +
            esc(x.ata_inwindow_success_unverified) + ' 条。' +
            '以上均不直接代表买卖或索引故障（证据日期 ' +
            esc(x.ata_gap_source_date || '未确认') + '）</div>'
          : x.owner_index_gap_status === 'LEGACY_UNSPLIT_ATA_INDEX_EVIDENCE'
          ? '<div class="watch-mismatch">旧版 ATA 签名对比 ' +
            esc(x.owner_index_missing_signatures) +
            ' 条（未区分窗口内外，不能判为索引故障）</div>' : '') +
        '</td>' +
      '<td>' + (x.watch_state === 'USER_ONLY' ? '尚无本地买卖记录' : '买 ' + esc(x.local_recognized_buys ?? 0) +
        ' / 卖 ' + esc(x.local_recognized_sells ?? 0)) + '</td>' +
      '<td>' + (x.watch_state === 'USER_ONLY' ? '用户选择，无来源交易' : x.last_event_side && !signatureIsLatest
        ? esc(translated(sideLabel,x.last_event_side,'未知'))
        : '本地账户余额变动（未必是买卖）') +
        ' · ' + esc(last) + '<div class="watch-tx">' + txLink +
        (x.passive_receipt_events
          ? '<div>本地主钱包被动转入 ' + esc(x.passive_receipt_events) + ' 笔</div>' : '') +
        (['DATED_ATA_VS_OWNER_INDEX_SCOPE', 'LEGACY_UNSPLIT_ATA_INDEX_EVIDENCE']
          .includes(x.owner_index_gap_status)
          ? '<div>另有 ATA 验证被动转入 ' + esc(x.ata_verified_extra_passive_receipts) +
            ' 笔（不计为主动买入，成本未知）</div>' : '') +
        '</div></td>' +
      '<td>' + balance + '<div class="watch-tx">美元价值未核实' + proof +
        (x.passive_receipt_events && !x.transfer_counterparty_verified
          ? '<div>转入方与成本未核实</div>' : '') +
        '</div></td>' +
      '<td><a href="https://solscan.io/token/' + encodeURIComponent(mint) +
        '" target="_blank" rel="noreferrer">Solscan ↗</a> ' +
        '<a href="' + queryLink + '" target="_blank" rel="noreferrer">GMGN ↗</a></td>' +
    '</tr>';
  }).join('') || '<tr><td colspan="6">当前筛选没有记录。尝试选择「全部观察」。</td></tr>';
}

// D1: source-indexed signed wallet facts from PR #111. Independent of decision refresh.
let signedActivity = {status:'LOADING', rows:[]};
let signedActivityLastFetch = 0;
let signedActivityRequest = 0;
let signedActivityQuery = null;
let signedActivityReadingMore = false;
let signedActivityPaged = false;

const signedActivityClassLabel = {
  ACTIVE_TRADE:'主动交易',
  PASSIVE_TRANSFER:'被动转入',
  ATA_CREATE:'创建账户',
  FAILED_TX:'失败',
  UNKNOWN_NEEDS_REVIEW:'待核实',
  OTHER_OR_UNKNOWN:'其他',
};

const signedActivityStatusLabel = {
  MATCHED_OR_NOT_APPLICABLE:'已核对',
  CLASS_TRADE_MISMATCH:'分类与交易不一致',
  ACTIVE_WITHOUT_TRADE_LEG:'交易明细缺失',
  UNRESOLVED:'待核实',
};

function renderSignedActivity() {
  const payload = signedActivity;
  const rows = Array.isArray(payload.rows) ? payload.rows : [];
  const more = $('signed-activity-more');
  if (more) {
    more.hidden = !payload.next_cursor;
    more.disabled = signedActivityReadingMore;
  }
  if (payload.status !== 'INDEXED_LOCAL_ONLY') {
    const loading = payload.status === 'LOADING';
    const message = loading ? '正在读取流水…' : payload.reason === 'INVALID_ACTIVITY_FILTER'
      ? '请输入完整的 Solana CA 或交易签名。' : '流水暂不可用。';
    $('signed-activity-summary').textContent = message;
    $('signed-activity-rows').innerHTML = '';
    return;
  }
  $('signed-activity-summary').textContent =
    '已显示 ' + rows.length + ' 条 / 本地索引匹配 ' + (payload.total_signatures ?? rows.length) + ' 条';
  $('signed-activity-rows').innerHTML = rows.map(x => {
    const sig = typeof x.sig === 'string' ? x.sig : '';
    const at = Number(x.at);
    const when = Number.isFinite(at) && at > 0
      ? new Date(at * 1000).toLocaleString('zh-CN')
      : '时间未核实';
    const signature = sig
      ? '<a href="https://solscan.io/tx/' + encodeURIComponent(sig) +
        '" target="_blank" rel="noopener noreferrer"><code>' + esc(short(sig,10,7)) + '</code> ↗</a>'
      : '签名未核实';
    const legs = Array.isArray(x.trades) ? x.trades : [];
    const tradeText = legs.length ? legs.map(t => {
      const mint = typeof t.mint === 'string' ? t.mint : '';
      const txLink = mint
        ? '<a href="https://solscan.io/token/' + encodeURIComponent(mint) +
          '" target="_blank" rel="noopener noreferrer">' + esc(short(mint,8,6)) + ' ↗</a>'
        : '代币地址不详';
      return '<div>' + esc(sideLabel[t.side] || '未知') + ' · ' + txLink + '</div>';
    }).join('') : '—';
    const classification = signedActivityClassLabel[x.class] || '其他';
    const state = x.trade_match_status === 'NOT_APPLICABLE' ? '—'
      : signedActivityStatusLabel[x.status] || '待核实';
    return '<tr><td>' + esc(when) + '</td><td>' + signature +
      '</td><td>' + esc(classification) + '</td><td>' +
      tradeText + '</td><td>' + esc(state) + '</td></tr>';
  }).join('') || '<tr><td colspan="5">当前筛选没有本地签名记录。</td></tr>';
}

function signedActivityFilters() {
  const query = new URLSearchParams({days:$('signed-activity-days').value || '1', limit:'100'});
  const kind = $('signed-activity-kind')?.value || 'ALL';
  if (kind !== 'ALL') query.set('kind', kind);
  const term = $('signed-activity-search').value.trim();
  if (/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(term)) query.set('mint', term);
  else if (/^[1-9A-HJ-NP-Za-km-z]{64,100}$/.test(term)) query.set('signature', term);
  else if (term) return null;
  return query;
}

async function refreshSignedActivity(force=false, more=false) {
  if (more && (!signedActivity.next_cursor || signedActivityReadingMore)) return;
  const now = Date.now();
  if (!force && (signedActivityPaged || now-signedActivityLastFetch < 55000)) return;
  const request = ++signedActivityRequest;
  const updated = $('signed-activity-updated');
  let query;
  if (more) {
    query = new URLSearchParams(signedActivityQuery);
    query.set('cursor', signedActivity.next_cursor);
    signedActivityReadingMore = true;
    signedActivityPaged = true;
    updated.textContent = '正在读取更早流水…';
  } else {
    signedActivityLastFetch = now;
    signedActivityReadingMore = signedActivityPaged = false;
    signedActivityQuery = force || !signedActivityQuery ? signedActivityFilters() : signedActivityQuery;
    query = signedActivityQuery;
    signedActivity = {status:query ? 'LOADING' : 'UNAVAILABLE',reason:'INVALID_ACTIVITY_FILTER',rows:[]};
    updated.textContent = '';
  }
  renderSignedActivity();
  if (!query) return;

  const days = query.get('days');
  query = new URLSearchParams(query);
  query.delete('days');
  try {
    const response = await get('/api/frank-signed-activity?days=' + encodeURIComponent(days) + '&' + query);
    if (request !== signedActivityRequest) return;
    if (response.status !== 'INDEXED_LOCAL_ONLY' || !Array.isArray(response.rows) ||
        (more && response.as_of !== signedActivity.as_of)) throw new Error('ACTIVITY_READ_UNAVAILABLE');
    signedActivity = more ? {...response,rows:signedActivity.rows.concat(response.rows)} : response;
    updated.textContent = Number.isFinite(response.as_of)
      ? '索引读取截至 ' + new Date(response.as_of * 1000).toLocaleString('zh-CN') : '';
  } catch (e) {
    if (request !== signedActivityRequest) return;
    if (more && e.message.includes(' 409 [HTTP]')) {
      signedActivity = {...signedActivity,next_cursor:null};
      updated.textContent = '账本已更换，请重新读取。';
    } else if (more) {
      updated.textContent = '读取更早流水失败，请重试。';
    } else {
      signedActivity = {status:'UNAVAILABLE',rows:[]};
      updated.textContent = '';
    }
  }
  signedActivityReadingMore = false;
  renderSignedActivity();
}

$('signed-activity-days').addEventListener('change', () => refreshSignedActivity(true));
$('signed-activity-kind')?.addEventListener('change', () => refreshSignedActivity(true));
$('signed-activity-reload').addEventListener('click', () => refreshSignedActivity(true));
$('signed-activity-search').addEventListener('keydown', event => {
  if (event.key === 'Enter') {
    event.preventDefault();
    void refreshSignedActivity(true);
  }
});
$('signed-activity-more')?.addEventListener('click', () => refreshSignedActivity(true, true));

function renderCoverage(coverage) {
  const node = $('coverage');
  if (!node) return;
  if (coverage?.status !== 'OK') {
    node.textContent = '本地索引覆盖率不可读取；当前不能判断链上交易是否漏报。';
    return;
  }
  const w=coverage.windows || {};
  const t=w['24h'] || {};
  const since=coverage.earliest_indexed_block_time
    ? new Date(Number(coverage.earliest_indexed_block_time)*1000).toLocaleString('zh-CN')
    : '未知';
  node.innerHTML =
    `<span>24h签名 ${esc(t.indexed_signatures ?? '—')} · 已分类 ${esc(t.recognized_trades ?? '—')} · 待核 ${esc(t.unknown_needs_review ?? '—')}</span>` +
    `<span>7d ${esc(w['7d']?.recognized_trades ?? '—')} · 30d ${esc(w['30d']?.recognized_trades ?? '—')} · 最早 ${esc(since)}</span>` +
    '<span>已索引分类数量，完整性仍须与独立链上数据对账。</span>';
}

function metric(label,value,help='') {
  return `<div class="metric" ${help ? `title="${esc(help)}"` : ''}>
    <span>${esc(label)}</span>
    <strong>${value}</strong>
  </div>`;
}

function quoteUnavailableText(x, q) {
  const reason = q?.reason;
  if (reason === 'POSITION_NOT_FOLLOWABLE') return '未请求（Frank 已退出）';
  if (reason === 'LATEST_ACTION_SELL') return '未请求（Frank 最新动作是卖出）';
  if (reason === 'FRANK_RUNTIME_NOT_LIVE') return '未请求（Frank 监控不在线）';
  if (reason === 'TOKEN_DECIMALS_UNKNOWN') return '无法报价（Token decimals 未知）';
  if (q?.status === 'UNAVAILABLE') return `报价不可用（${reason || 'Jupiter 异常'}）`;
  if (q?.status === 'OK' && q?.route_exists === false) return '无可执行路径';
  return '暂无可用报价';
}

function frankPriceText(x, m) {
  const value = m.frank_latest_buy_price_usdc ?? x.latest_buy_price_usdc;
  if (value != null) return formatUnitPrice(value);
  if (x.latest_buy_price_status === 'SOL_EVENT_TIME_USDC_UNAVAILABLE') return '无法计算（缺历史 SOL/USD）';
  if (x.latest_buy_price_status === 'QUOTE_PRICE_UNAVAILABLE') return '无法从原始交易计算';
  return '暂无参考价';
}

function renderCandidates(rows) {
  $('candidates').innerHTML = rows.map(x => {
    const m = x.metrics || {};
    const decision = x.decision || 'UNASSESSED';
    const reason = reasonFor(x);
    const frankPrice = frankPriceText(x,m);
    const buys = x.buy_count ?? 0;
    const sells = x.sell_count ?? 0;
    const historyNote = '近期已索引来源 BUY，仅供观察。模型仓位尚未确认为当前链上余额；没有用户指定的交易金额，也没有验证可执行报价。';

    return `<article class="candidate-card decision-${esc(decision.toLowerCase().replaceAll('_','-'))}">
      <div class="candidate-head">
        <div class="candidate-title">
          <span class="badge wait">近期来源信号（仅观察）</span>
          <strong>${esc(translated(patternLabel,x.pattern,'未形成模式'))}</strong>
          <span class="state-text">Frank模型仓位：${esc(translated(stateLabel,x.position_state,'未知'))}</span>
        </div>
        <div class="candidate-time">最近动作：${esc(translated(sideLabel,x.latest_side,'未知'))} · ${esc(age(x.latest_at))}</div>
      </div>

      ${tokenIdentity(x.mint)}

      <div class="decision-reason">
        <span>历史模型判断：“${esc(translated(decisionLabel,decision,decision))}”；当前执行资格：未评估</span>
        <strong>${esc(reason)} ${esc(historyNote)}</strong>
      </div>

      <div class="metrics-grid">
        ${metric('Frank 买/卖次数',`买 ${esc(buys)} · 卖 ${esc(sells)}`,'当前观察到的建仓序列内买入/卖出次数，不代表钱包终身累计。')}
        ${metric('Frank 最近动作',`${esc(translated(sideLabel,x.latest_side,'未知'))} · ${esc(age(x.latest_at))}`)}
        ${metric('Frank 最近一次买入支付（历史）',frankQuote(x),'仅对应本轮最近一笔已识别买入事件；金额是否为完整支付由原始资金腿证据决定。不代表 Frank 当前持仓、当前市值、全部建仓成本或净投入。')}
        ${metric('Frank 参考买入价',frankPrice,'直接来自 Frank 最近买入事件；即使当前 Decision 因超时提前结束，也尽量展示。')}
      </div>
    </article>`;
  }).join('') || '<div class="empty">当前没有已核实的近期来源信号；历史候选仍可在下方查看。</div>';
}

function verifiedF01SourceView(doc, candidates, now=Date.now()/1000) {
  if (!doc || doc.schema_version !== 2 || doc.status !== 'SOURCE_ONLY' ||
      doc.scope !== 'FRANK_LOCAL_INDEX_SOURCE_ONLY_NO_EXECUTION_QUOTE' ||
      // Date.now() drops sub-millisecond fractions returned by the local API.
      !Number.isFinite(now) || !Number.isFinite(doc.as_of_epoch) ||
      Math.floor(doc.as_of_epoch * 1000) > Math.floor(now * 1000) ||
      now - doc.as_of_epoch >= 8 || !Array.isArray(doc.source_recent) ||
      doc.source_recent_count !== doc.source_recent.length ||
      !Array.isArray(doc.eligible) || doc.eligible.length !== 0 ||
      doc.eligible_count !== 0 || !Array.isArray(candidates)) return null;
  const key = row => JSON.stringify([row.person_id,row.mint,row.episode_id,
    row.source_signal_id,row.latest_signature,row.latest_buy_at,row.latest_at,row.latest_side,
    row.position_state,row.pattern,row.decision,row.candidate_source]);
  const actual = new Map();
  for (const row of candidates) {
    if (!row || typeof row !== 'object') return null;
    const k = key(row);
    if (actual.has(k)) return null;
    actual.set(k,row);
  }
  const selected = new Set();
  for (const row of doc.source_recent) {
    const k = key(row);
    if (selected.has(k) || !actual.has(k) ||
        row.f01_source_state !== 'RECENT_SOURCE_BUY_ONLY' ||
        row.execution_eligibility !== 'NOT_ASSESSED_USER_AMOUNT_MISSING' ||
        row.person_id !== 'frank' || !row.source_signal_id) return null;
    selected.add(k);
  }
  return {recent:doc.source_recent, historical:candidates.filter(x=>!selected.has(key(x)))};
}

function f01EventEpoch(value) {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value !== 'string' || !value.trim()) return null;
  if (/^\d+(?:\.\d+)?$/.test(value)) {
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  }
  if (!/^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:\d{2})$/.test(value)) return null;
  const valueMs = Date.parse(value);
  return Number.isFinite(valueMs) ? valueMs / 1000 : null;
}

function recordF01PageObservation(view, now=Date.now()/1000) {
  if (!view || !Number.isFinite(now)) return null;
  const rows = [...view.recent, ...view.historical];
  for (const row of rows) {
    if (!row || row.person_id !== 'frank' || !row.source_signal_id ||
        row.candidate_source === 'MISSION_CONTROL_OVERLAY' ||
        !['BUY','ADD','REENTRY'].includes(row.latest_side)) continue;
    const eventAt = f01EventEpoch(row.latest_buy_at);
    // Preexisting events cannot measure passive observation delay. Old open
    // pages also cannot prove DB ingest time, only event-to-first-browser-view.
    if (eventAt === null || eventAt < f01PageOpenedAtEpoch || eventAt > now) continue;
    const key = JSON.stringify([row.person_id,row.mint,row.episode_id,
      row.source_signal_id,row.latest_signature,row.latest_buy_at,row.latest_at]);
    if (f01FirstSeenKeys.has(key)) continue;
    f01FirstSeenKeys.add(key);
    f01ObservedLagSeconds.push(now-eventAt);
  }
  const samples = f01ObservedLagSeconds;
  if (!samples.length) return '本页尚无打开后发生的新 BUY 观察样本；索引延迟不可测。';
  const maximum = Math.max(...samples);
  const overdue = samples.filter(seconds => seconds > 600).length;
  return `本页新 BUY 初见样本 ${samples.length} 条；事件到页面首次观察最长 ${maximum.toFixed(1)} 秒，${overdue} 条超过10分钟。该数值包含链上确认、索引、轮询和页面刷新，不能拆分为纯索引延迟，也不代表成交速度。`;
}

function f01ExcludedReasonCount(doc, reason) {
  const counts = doc?.excluded_reason_counts;
  if (!counts || typeof counts !== 'object' || Array.isArray(counts)) return '未知';
  const value = counts[reason] ?? 0;
  return Number.isSafeInteger(value) && value >= 0 ? value : '未知';
}

function renderF01History(rows) {
  const box = $('f01-history-cards');
  if (!box) return;
  box.innerHTML = rows.map(x => `<div class="ended-row">
    <div class="ended-main"><span class="badge no-buy">历史判断</span>
      <strong>${esc(translated(patternLabel,x.pattern,'来源待核'))}</strong>
      <span>最近动作：${esc(translated(sideLabel,x.latest_side,'未知'))} · ${esc(age(x.latest_at))}</span>
    </div>
    <div class="ended-ca"><code>${esc(x.mint || '未知')}</code>${copyButton(x.mint,'复制 CA')}</div>
    <div class="ended-note">历史模型判断：${esc(translated(decisionLabel,x.decision,'未评估'))}；历史说明（不代表当前）：${esc(reasonFor(x))} 本行不可当作当前跟单资格。</div>
    <div class="ended-note">Frank模型仓位：${esc(translated(stateLabel,x.position_state,'未知'))}（历史记录，非当前链上余额） · Frank 最近一次买入支付（历史）：${frankQuote(x)}</div>
  </div>`).join('') || '<div class="empty">本次没有历史候选；钱包活动账本仍独立可查。</div>';
  $('f01-history-count').textContent = rows.length;
}

function withinHours(ts,hours) {
  const value = Number(ts);
  if (!Number.isFinite(value)) return false;
  const ageSeconds = Date.now()/1000 - value;
  return ageSeconds >= 0 && ageSeconds <= hours * 3600;
}

function renderEnded(rows) {
  const recent = rows
    .filter(x => x.position_state === 'CLOSED' && withinHours(x.latest_at,24))
    .sort((a,b) => Number(b.latest_at || 0) - Number(a.latest_at || 0));

  const panel = $('ended-panel');
  $('ended-count').textContent = recent.length;
  panel.hidden = recent.length === 0;

  $('ended').innerHTML = recent.map(x => `
    <div class="ended-row">
      <div class="ended-main">
        ${badge(x.decision || 'NO_BUY')}
        <strong>${esc(translated(patternLabel,x.pattern,'未形成模式'))}</strong>
        <span>${esc(age(x.latest_at))}退出</span>
      </div>
      <div class="ended-ca">
        <code>${esc(x.mint)}</code>
        ${copyButton(x.mint,'复制 CA')}
        ${researchLinks(x.mint)}
      </div>
      <div class="ended-note">${esc(reasonFor(x))}</div>
    </div>
  `).join('');
}

function tradeHint(side) {
  const hints = {
    BUY:'Frank 新买入。',
    ADD:'Frank 在已有仓位上继续加仓。',
    REENTRY:'Frank 退出后重新建立仓位。',
    SELL:'Frank 有卖出动作。',
    EXIT:'Frank 已退出该观察仓位。',
    SELL_POSITION_UNRESOLVED:'检测到卖出，但无法精确重建卖出后的剩余仓位；这条只作为风险提示。',
  };
  return hints[side] || `原始事件：${side || 'UNKNOWN'}`;
}

function tradeAmount(x) {
  const asset = x.observed_quote_asset;
  const qty = x.observed_quote_quantity;
  if (qty == null || !asset) return '交易资金腿金额待核实';
  if (x.body?.amount_predicate === 'UNDETERMINED' && !x.body?.original_quote) return '多资产路线的目标成本未确认';
  const amount = formatMoney(qty);
  if (asset === USDC_MINT) return amount + ' USDC';
  if (asset === WSOL_MINT || asset === 'SOL') return amount + ' SOL';
  return amount + ' ' + short(asset,6,4);
}

function fillPrice(x) {
  const amount=formatUnitPrice(x.verified_fill_price_usdc,{missing:''});
  return amount ? amount+' USDC' : '—';
}

function renderTrades(rows) {
  $('trades').innerHTML = rows.slice(0,50).map(x => {
    const side = x.side || 'UNKNOWN';
    const isBuy=['BUY','ADD','REENTRY'].includes(side);
    const tx=x.signature
      ? `<a class="link-btn compact" href="https://solscan.io/tx/${encodeURIComponent(x.signature)}" target="_blank" rel="noreferrer">链上原始交易 ↗</a>`
      : '';
    return `<div class="feed-row trade-row">
      <div class="feed-badge">${badge(side,sideLabel)}</div>
      <div class="feed-main">
        <div class="feed-token"><code>${esc(short(x.mint,8,6))}</code> ${copyButton(x.mint,'复制 CA')}</div>
        <div class="trade-core"><strong>${esc(isBuy?'买入':'卖出')}：${esc(tradeAmount(x))}</strong><span>成交 ${esc(fillPrice(x))}</span></div>
        <small>${esc(tradeHint(side))}</small>
        <div class="hash-row">${copyButton(x.signature,'复制 Tx')}</div>
      </div>
      <time>${new Date(Number(x.block_time)*1000).toLocaleString('zh-CN')}</time>
    </div>`;
  }).join('') || '<div class="empty">本地尚无可识别交易；这不代表钱包没有链上活动</div>';
}

function renderReviewActivity(rows) {
  const panel=$('review-activity-panel');
  const count=$('review-activity-count');
  if (!panel || !count) return;
  count.textContent=rows.length;
  panel.hidden=rows.length===0;
  $('review-activity').innerHTML=rows.slice(0,30).map(x => {
    const mints=(x.candidate_mints || []);
    const mintHtml=mints.length
      ? mints.map(m => `<code>${esc(short(m,8,6))}</code> ${copyButton(m,'复制 CA')}`).join(' ')
      : '<span>目标资产未能唯一确定</span>';
    const solscan=x.signature
      ? `<a class="link-btn compact" href="https://solscan.io/tx/${encodeURIComponent(x.signature)}" target="_blank" rel="noreferrer">交易 ↗</a>`
      : '';
    const residual=(x.residual_flow_candidates || []);
    const reason=x.review_scope==='SIGNED_OPPOSING_FLOW_MARKET_UNPROVEN'
      ? 'Frank 已签名且存在相反资产流，但市场程序/指令证据不足；未进入跟随模型。'
      : x.classification_reason==='AMBIGUOUS_USER_EXCHANGE_ASSETS' && residual.length
        ? '检测到新建资产账户存在 receive→spend 守恒残余，但无法证明该支出与另一目标资产属于同一路由；保持待复核，不进入跟随模型。'
        : x.classification_reason==='AMBIGUOUS_USER_EXCHANGE_ASSETS'
          ? '多资产/多结算腿，无法安全归约成单一买卖；未进入跟随模型。'
          : `未归约原因：${x.classification_reason || 'UNKNOWN'}`;
    return `<div class="feed-row trade-row">
      <div class="feed-badge">${badge('REVIEW',sideLabel)}</div>
      <div class="feed-main">
        <div class="feed-token">${mintHtml}</div>
        <small>${esc(reason)}</small>
        <div class="hash-row"><span>Tx ${esc(short(x.signature,10,8))}</span> ${copyButton(x.signature,'复制 Tx')} ${solscan}</div>
      </div>
      <time>${new Date(Number(x.block_time)*1000).toLocaleString('zh-CN')}</time>
    </div>`;
  }).join('') || '<div class="empty">暂无待复核行为</div>';
}

function renderDecisions(rows) {
  $('decisions').innerHTML = rows.slice(0,30).map(x => {
    const b = x.body || {};
    const previous = b.previous_decision || 'NONE';
    const previousLabel = previous === 'NONE' ? '首次评估' : translated(decisionLabel,previous,previous);
    const nowLabel = translated(decisionLabel,x.decision,x.decision);
    return `<div class="feed-row decision-row">
      <div class="feed-badge">${badge(x.decision)}</div>
      <div class="feed-main">
        <div class="feed-token"><code>${esc(short(x.mint,8,6))}</code> ${copyButton(x.mint,'复制 CA')}</div>
        <small>${esc(previousLabel)} → ${esc(nowLabel)}</small>
      </div>
      <time>${new Date(x.created_at).toLocaleString('zh-CN')}</time>
    </div>`;
  }).join('') || '<div class="empty">暂无判断变化</div>';
}

const intelligenceEvidenceLabel = {
  V1_SOURCE_ACCUMULATION: '已有原始持续建仓信号',
  V1_SOURCE_MULTIPLE: '已有原始多次买入信号',
  REENTRY_OBSERVE_ONLY: '重新建仓，仅观察',
  REENTRY_UNCONFIRMED: '重新建仓待核实',
  FRANK_LATEST_ACTION_BUY: 'Frank 最新已识别动作：买入',
  FRANK_LATEST_ACTION_SELL: 'Frank 最新已识别动作：卖出',
  FRANK_SELL_OBSERVED_REVIEW_RISK: 'Frank 已卖出，需复核原观察结论',
  PRICE_ABOVE_VERIFIED_FRANK_BUY_REFERENCE: '参考价格高于 Frank 核实买价',
  PRICE_BELOW_VERIFIED_FRANK_BUY_REFERENCE: '参考价格低于 Frank 核实买价',
  PRICE_EQUAL_TO_VERIFIED_FRANK_BUY_REFERENCE: '参考价格接近 Frank 核实买价',
  CANDIDATE_EVENT_AFTER_AS_OF: '事件发生在本次查看时点之后，未采用',
  LATEST_ACTION_NOT_PROVEN: '最新主动买卖动作未核实',
  V1_SOURCE_SIGNAL_NOT_VERIFIED: '尚无已核实的原始买入信号',
  POSITION_STATE_UNKNOWN: '模型仓位状态不明',
  VERIFIED_COMPARABLE_FRANK_BUY_PRICE_UNAVAILABLE: 'Frank 买入参考价缺少可靠同口径数据',
  MARKET_REFERENCE_MISSING: '未提供独立可核实的市场价格',
  COMPARABLE_CURRENCY_CONVERSION_UNAVAILABLE: 'USD参考价与USDC买入价之间缺少时效合格的换算来源',
  MARKET_REFERENCE_MINT_OR_CHAIN_MISMATCH: '市场价格币种或网络不匹配',
  MARKET_REFERENCE_UNVERIFIABLE: '市场价格来源或数值不可核实',
  MARKET_REFERENCE_AFTER_AS_OF: '市场数据晚于查看时点，不允许使用',
  MARKET_REFERENCE_STALE: '市场价格资料已过期'
};
function intelligenceExplain(raw) {
  const count = String(raw).match(/^OBSERVED_(BUY|SELL)_COUNT_(\d+)$/);
  if (count) return '本轮已识别' + (count[1] === 'BUY' ? '买入' : '卖出') + ' ' + count[2] + ' 次';
  return intelligenceEvidenceLabel[raw] || String(raw);
}

const intelligencePriceLabel = {
  PRICE_UNAVAILABLE: '缺少可靠市场行情',
  PRICE_STALE: '市场行情过期',
  PRICE_FROM_FUTURE: '价格时间晚于查看时点',
  PRICE_SOURCE_MISMATCH: '价格币种或链不符',
  PRICE_SOURCE_UNVERIFIED: '市场参考价无法核实',
  VERIFIED_BUY_REFERENCE_MISSING: '缺少可比较的 Frank 买价',
  COMPARABLE_REFERENCE_CHANGE: '仅显示参考价变化'
};

let frankIntelligenceSnapshot = null;
let frankIntelligenceRequest = 0;

function frankIntelligenceTimestamp(ts) {
  const n = Number(ts);
  return Number.isFinite(n) && n > 0
    ? new Date(n*1000).toLocaleString('zh-CN')
    : '未核实时间';
}

function renderFrankIntelligence(snapshot) {
  const root = $('frank-intelligence-cards');
  if (!snapshot || snapshot.status !== 'LOCAL_SOURCE_RESEARCH_ONLY') {
    $('frank-intelligence-summary').textContent =
      'Frank 原始事实来源不可用；不能把接口失败当成“没有交易”。';
    root.innerHTML = '<div class="empty">数据暂不可核实。原有钱包活动与买入提醒不受本面板影响。</div>';
    return;
  }
  const raw = Array.isArray(snapshot.rows) ? snapshot.rows : [];
  const q = $('frank-intelligence-search').value.trim().toLowerCase();
  const visible = raw.filter(x => [
    x.mint, x.pattern, x.latest_side, ...(x.facts || []), ...(x.missing || [])
  ].join(' ').toLowerCase().includes(q));
  const shown = visible.slice(0,40);
  $('frank-intelligence-summary').textContent =
    '已索引研究条目 ' + raw.length + ' 个；当前筛选 ' + visible.length +
    ' 个，展示 ' + shown.length +
    ' 个。事件仅代表 Frank 本地已索引范围；' +
    (snapshot.market_reference === 'CAPTURED_LOCAL_REFERENCES' ? '行情使用已捕获来源，保留原始时间与币种。' : '尚无已捕获行情。');
  root.innerHTML = shown.map(x => {
    const facts = Array.isArray(x.facts) ? x.facts : [];
    const missing = Array.isArray(x.missing) ? x.missing : [];
    const risk = facts.includes('FRANK_SELL_OBSERVED_REVIEW_RISK')
      ? '已核实 Frank 最近有卖出，先复核之前的观察结论'
      : (x.latest_side === 'UNVERIFIED' ? '最近真实买卖行为未核实' : '尚无额外已证实卖出风险');
    const price = x.price || {};
    const change = pctText(price.change_pct_vs_last_verified_buy,'',true);
    const delta = !change
      ? '无法核实（' + esc(intelligencePriceLabel[price.status] || price.status || '缺少可靠市场行情') + '）'
      : esc(change) + '（相对 Frank 核实买价，仅参考价变化）';
    const side = x.latest_side === 'BUY' ? '买入' :
      x.latest_side === 'SELL' ? '卖出' : '未核实';
    const tx = typeof x.latest_signature === 'string' &&
      /^[1-9A-HJ-NP-Za-km-z]{32,88}$/.test(x.latest_signature)
      ? '<a class="link-btn" href="https://solscan.io/tx/' +
        encodeURIComponent(x.latest_signature) +
        '" target="_blank" rel="noopener noreferrer">交易证据 ↗</a>' : '';
    return `<article class="candidate-card">
      <div class="candidate-head"><div class="candidate-title">
        <strong>${esc(translated(patternLabel,x.pattern,'未核实模式'))}</strong>
        <span class="state-text">研究提醒：${esc(risk)}</span>
      </div><span class="candidate-time">最近动作：${esc(side)} · ${esc(frankIntelligenceTimestamp(x.latest_action_at))}</span></div>
      ${tokenIdentity(x.mint)}
      <p>来源信号：<code>${esc(x.source_signal_id || '未核实')}</code> ${tx}</p>
      <div class="metrics-grid">
        ${metric('模型本轮仓位（非链上余额）', esc(translated(stateLabel,x.model_episode_position_state,'尚未核实')))}
        ${metric('来源已核实的行为', facts.length ? esc(facts.map(intelligenceExplain).join(' / ')) : '无可证明事件')}
        ${metric('无法核实的内容', missing.length ? esc(missing.map(intelligenceExplain).join(' / ')) : '本研究范围内无其他缺口声明')}
        ${metric('Frank 已核实买入参考价', price.buy_price_usdc != null
          ? esc(formatUnitPrice(price.buy_price_usdc)) + ' USDC/token · ' +
            esc(frankIntelligenceTimestamp(price.buy_observed_at))
          : '无法核实（交易成本来源不足）')}
        ${metric('与 Frank 已核实买价相比', delta,
          '只有同币种、同计价单位和有效时点的行情才比较；不代表实际可执行收益或用户盈亏。')}
        ${metric('参考行情来源与时间',
          esc(price.reference_source || price.market_source || '未采集') + ' · ' +
          esc(frankIntelligenceTimestamp(price.reference_observed_at || price.market_observed_at)))}
        ${price.market_price_usd != null ? metric('独立 USD 参考价',
          esc(formatUnitPrice(price.market_price_usd)) + ' USD/token · ' + esc(price.reference_status === 'FRESH_CAPTURE' ? '读取时有效' : '已过期或不可用'),
          price.conversion_evidence ? '已使用有出处的USDC美元参考换算，仅比较参考价，不代表成交或收益。' : '美元参考不等同USDC；缺少汇率时不计算买价变化。') : ''}
      </div>
      <p class="frank-watch-footnote">不自动交易；未提供用户交易金额，因此未做路由、滑点或可执行评估。</p>
    </article>`;
  }).join('') || '<div class="empty">当前筛选没有可展示的已索引研究条目。</div>';
}

async function refreshFrankIntelligence() {
  const request = ++frankIntelligenceRequest;
  try {
    const snapshot = await get('/api/frank-intelligence');
    if (request !== frankIntelligenceRequest) return;
    frankIntelligenceSnapshot = snapshot;
    renderFrankIntelligence(frankIntelligenceSnapshot);
    $('frank-intelligence-updated').textContent = '本地读取于 ' +
      new Date().toLocaleTimeString('zh-CN');
  } catch (e) {
    if (request !== frankIntelligenceRequest) return;
    frankIntelligenceSnapshot = null;
    renderFrankIntelligence(null);
    $('frank-intelligence-updated').textContent = '来源不可用';
  }
}

$('frank-intelligence-search').addEventListener('input',
  () => renderFrankIntelligence(frankIntelligenceSnapshot));
$('frank-intelligence-reload').addEventListener('click', refreshFrankIntelligence);

const frankActivityLabels = {
  BUY: 'Frank 买入（已索引）',
  ADD: 'Frank 继续买入（已索引）',
  REENTRY: 'Frank 重新买入（已索引）',
  SELL: 'Frank 已卖出；剩余仓位未核实',
  EXIT: '本地索引标记退出；当前余额未核实',
  SELL_POSITION_UNRESOLVED: 'Frank 已卖出；剩余仓位无法确定'
};
let frankActivitySnapshot = null;
let frankActivityRequest = 0;

function renderFrankActivity(snapshot) {
  const summary = $('frank-activity-summary');
  const root = $('frank-activity-feed');
  if (!snapshot || snapshot.status !== 'LOCAL_SOURCE_ACTIVITY_RESEARCH_ONLY') {
    summary.textContent = '本地交易数据暂不可用，不能解释为 Frank 没有交易。';
    root.innerHTML = '<div class="empty">无法核实；原买入信号和正式监控不受本研究面板影响。</div>';
    return;
  }
  const rows = Array.isArray(snapshot.rows) ? snapshot.rows : [];
  const type = $('frank-activity-type').value;
  const query = $('frank-activity-search').value.trim().toLowerCase();
  const filtered = rows.filter(x => {
    const side = x.source_side;
    const isSell = ['SELL','EXIT','SELL_POSITION_UNRESOLVED'].includes(side);
    if (type === 'SELL' && !isSell) return false;
    if (type === 'BUY' && isSell) return false;
    if (type === 'UNRESOLVED' && side !== 'SELL_POSITION_UNRESOLVED') return false;
    return [x.mint, x.signature, side].join(' ').toLowerCase().includes(query);
  });
  const visible = filtered.slice(0,15);
  const counts = snapshot.counts || {};
  summary.textContent = '本地最近 ' + (snapshot.source_rows_considered || 0) +
    ' 条记录：买类 ' + (counts.buy_category ?? '未知') +
    '、卖类 ' + (counts.sell_category ?? '未知') +
    '；卖类中有 ' + (counts.sell_outside_current_candidate_mint_set ?? '未知') +
    ' 条不属于当前候选币种；仓位不明的卖出 ' +
    (counts.sell_position_unresolved ?? '未知') +
    '。筛选命中 ' + filtered.length + ' 条，展示前 ' + visible.length + ' 条。';
  root.innerHTML = visible.map(x => {
    const mint = typeof x.mint === 'string' ? x.mint : '';
    const signature = typeof x.signature === 'string' ? x.signature : '';
    const side = x.source_side;
    const isSell = ['SELL','EXIT','SELL_POSITION_UNRESOLVED'].includes(side);
    const tag = isSell ? '卖' : '买';
    const sourceRelation = x.in_current_candidate_mint_set
      ? '当前候选包含同币种，非同轮次证明'
      : '当前候选无此币种，仍有已索引交易';
    const validSignature = /^[1-9A-HJ-NP-Za-km-z]{32,88}$/.test(signature);
    const tx = validSignature
      ? '<a class="link-btn" href="https://solscan.io/tx/' +
        encodeURIComponent(signature) +
        '" target="_blank" rel="noopener noreferrer">交易证据 ↗</a>'
      : '交易签名尚不可核实';
    return '<div class="feed-row">' +
      '<div class="feed-badge">' + esc(tag) + '</div>' +
      '<div class="feed-main"><div class="feed-token"><code>' +
      esc(short(mint,8,6)) + '</code> ' + copyButton(mint,'复制 CA') +
      '</div><small>' + esc(frankActivityLabels[side] || '分类未核实') +
      ' · ' + esc(sourceRelation) + '</small>' +
      '<small>与此前买入提醒的关联：未核实；当前链上仓位：未核实</small>' +
      '<small>' + tx + '</small></div>' +
      '<time>' + esc(frankIntelligenceTimestamp(x.block_time)) + '</time>' +
      '</div>';
  }).join('') || '<div class="empty">当前筛选没有可核实的本地交易记录。</div>';
}

async function refreshFrankActivity() {
  const request = ++frankActivityRequest;
  try {
    const snapshot = await get('/api/frank-activity-watch');
    if (request !== frankActivityRequest) return;
    frankActivitySnapshot = snapshot;
    renderFrankActivity(frankActivitySnapshot);
    $('frank-activity-updated').textContent = '本地读取于 ' +
      new Date().toLocaleTimeString('zh-CN');
  } catch (e) {
    if (request !== frankActivityRequest) return;
    frankActivitySnapshot = null;
    renderFrankActivity(null);
    $('frank-activity-updated').textContent = '来源不可用';
  }
}
$('frank-activity-search').addEventListener('input',
  () => renderFrankActivity(frankActivitySnapshot));
$('frank-activity-type').addEventListener('change',
  () => renderFrankActivity(frankActivitySnapshot));
$('frank-activity-reload').addEventListener('click',refreshFrankActivity);

let refreshGeneration = 0;
async function refresh() {
  const generation = ++refreshGeneration;
  try {
    const [runtime,control,candidates,trades,reviewActivity,decisions,coverage,watch,f01] = await Promise.all([
      get('/api/runtime'),
      get('/api/control-health'),
      get('/api/candidates'),
      get('/api/trades'),
      get('/api/review-activity'),
      get('/api/decisions').catch(() => null),
      get('/api/coverage'),
      get('/api/frank-observed-watchlist?personal=1').catch(() => ({status:'SOURCE_UNAVAILABLE',rows:[],summary:{}})),
      get('/api/follow-opportunities').catch(() => null)
    ]);
    if (generation !== refreshGeneration) return;
    const activeCandidates = candidates.filter(x => x.position_state !== 'CLOSED');
    const endedCandidates = candidates.filter(x => x.position_state === 'CLOSED');
    const view = verifiedF01SourceView(f01, candidates);
    const recent = view?.recent || [];
    const history = view?.historical || candidates;
    const newestAge = Number(f01?.newest_indexed_buy_age_seconds);
    const ageLabel = f01?.newest_indexed_buy_age_seconds != null &&
      Number.isFinite(newestAge) ? `买类候选记录的最近链上 BUY 距今 ${Math.round(newestAge)} 秒；`
      : '买类候选记录的 BUY 事件时间未知；';
    const staleCount = f01ExcludedReasonCount(f01, 'SOURCE_BUY_STALE_OR_UNVERIFIED');
    $('f01-source-status').textContent = view
      ? `近期来源信号 ${recent.length} 条；过期或时间待核 ${staleCount} 条；${ageLabel}来源窗口 10 分钟。`
      : 'F01 来源暂不可核实或已过期，不展示可跟结论。';
    $('f01-timing-status').textContent = view
      ? recordF01PageObservation(view)
      : '当前来源核验失败；不产生延迟观测样本。本地首次入库时间尚无可靠数据。';

    renderRuntime(runtime,control);
    renderStats(activeCandidates,runtime,coverage,!!view);
    renderCoverage(coverage);
    renderFrankWatchlist(watch);
    renderCandidates(recent);
    renderF01History(history);
    { const note = $('f01-history-cache-note'); if (note) note.textContent = ''; }
    renderEnded(endedCandidates);
    renderTrades(trades);
    renderReviewActivity(reviewActivity);
    if (decisions !== null) {
      renderDecisions(decisions);
    } else {
      $('decisions').innerHTML = '<div class="empty">历史判断记录暂时不可用，不影响钱包活动及观察池。</div>';
    }
    $('updated').textContent = `更新于 ${new Date().toLocaleTimeString('zh-CN')}`;
  } catch (e) {
    if (generation !== refreshGeneration) return;
    $('runtime').className = 'runtime offline';
    $('runtime').innerHTML = `<strong>控制台读取失败</strong><span>${esc(e.message)}</span>`;
    invalidateF01OnFailure(e);
  }
}

// A failed required F01 feed must not leave any last-good "current" F01 evidence
// on screen. Only F01-owned surfaces are touched; D1, watchlist, trades, ledger
// and decisions are rendered by their own functions and are left alone here.
function invalidateF01OnFailure(e) {
  const reason = esc(e?.message || 'UNKNOWN');
  $('f01-source-status').textContent =
    'F01 来源暂不可核实（本轮读取失败，旧结果已作废），不展示可跟结论。';
  $('f01-timing-status').textContent = '本轮来源核验失败；不产生延迟观测样本。';
  $('candidates').innerHTML =
    `<div class="empty">近期来源信号已失效：本轮 F01 数据读取失败（${reason}），不得作为当前机会。</div>`;
  const note = $('f01-history-cache-note');
  if (note) note.textContent = '以下历史内容为上次成功读取的缓存，本轮未核实，不代表当前状态。';
  const stats = $('stats');
  if (stats) {
    stats.querySelectorAll('.stat').forEach(node => {
      const label = node.querySelector('span')?.textContent || '';
      if (label === 'Frank状态' || label === '当前可跟候选') {
        const value = node.querySelector('strong');
        if (value) value.textContent = '待核实';
      }
    });
  }
}

function refreshFrankAudit() {
  void refresh();
  void refreshSignedActivity(true);
  void refreshFrankIntelligence();
  void refreshFrankActivity();
}

let frankAuditTimers=[];
function startFrankAudit() {
  if (frankAuditTimers.length) return;
  refreshFrankAudit();
  frankAuditTimers=[
    setInterval(refreshSignedActivity,60000),
    setInterval(refreshFrankIntelligence,60000),
    setInterval(refreshFrankActivity,60000)
  ];
}
function stopFrankAudit() {
  frankAuditTimers.forEach(timer => clearInterval(timer));
  frankAuditTimers=[];
}
if (!$('buys-view')) startFrankAudit();
const isAuditView = () => !$('buys-view') || window.location.hash === '#signals';
setInterval(() => {
  frankD2RefreshAge();
  if (typeof window !== 'undefined' && typeof window.frankSourceRefreshAge === 'function') window.frankSourceRefreshAge();
  if (isAuditView()) void refresh();
},5000);

const clusterMetricLabel = {
  RAW_TOP10_PCT:'原始 Top10',
  EX_LP_TOP10_PCT:'排除 LP 后 Top10',
  EX_SPECIAL_TOP10_PCT:'排除特殊地址后 Top10',
  LARGEST_CONFIRMED_RELATION_GROUP_PCT:'最大确认关系组',
  LARGEST_PROBABLE_CONTROL_CLUSTER_PCT:'最大 probable 控制集群',
  LARGEST_PROBABLE_EXECUTION_CLUSTER_PCT:'最大 probable 执行集群',
  DEV_LINKED_CLUSTER_PCT:'Dev 关联集群',
  CLUSTER_ADJUSTED_TOP10_PCT:'集群调整后 Top10',
  UNRESOLVED_MATERIAL_HOLDER_PCT:'重大未确认持仓',
  KNOWN_EX_LP_TOP10_PCT:'已解析样本排除池/Vault 后 Top10',
  KNOWN_EX_SPECIAL_TOP10_PCT:'已知标签下排除特殊地址 Top10',
  KNOWN_CLUSTER_ADJUSTED_TOP10_PCT:'已知证据下集群调整 Top10',
};

const clusterRoleLabel = {
  ORDINARY:'普通地址',
  UNRESOLVED:'未确认',
  SELF_OWNED_TOKEN_ACCOUNT:'自持代币账户',
  TOKEN_ACCOUNT_OWNER_UNRESOLVED:'Token Program 地址，角色未确认',
  PROGRAM_OWNED_UNRESOLVED:'程序控制地址，角色未确认',
  PROTOCOL_VAULT:'协议/DEX Vault',
  PUBLIC_PROGRAM:'公共程序',
  PUBLIC_INFRA:'公共基础设施',
  AMM_POOL:'AMM 池',
  LP:'LP',
  CEX:'CEX',
  BRIDGE:'跨链桥',
  ROUTER:'路由',
  MARKET_MAKER:'做市',
  DEV:'Dev',
  CREATOR:'创建者',
  TREASURY:'金库',
  ESCROW:'托管',
  VESTING:'锁仓',
  LOCK:'锁定',
  BURN:'销毁',
};

const clusterEdgeLabel = {
  DIRECT_TOKEN_TRANSFER:'直接目标币转账',
  DIRECT_QUOTE_TRANSFER:'直接 SOL/USDC/WSOL 转账',
  COMMON_FUNDER_EOA:'已确认 EOA 共同资金源',
  COMMON_FUNDER_CEX:'共同 CEX 资金源（不作为共同控制）',
  COMMON_FUNDER_UNRESOLVED:'共同资金源，身份未确认',
  BATCH_FUNDING:'同一笔批量 funding',
  COMMON_SIGNER:'共同已确认 signer',
  COMMON_SIGNER_UNRESOLVED:'共同 signer，身份未确认',
  COMMON_CONSOLIDATION:'向同一已确认 EOA/Dev 地址归集',
  COMMON_CONSOLIDATION_UNRESOLVED:'向同一未确认地址归集',
  SYNC_BUY:'同步买入',
  SYNC_SELL:'同步卖出',
  IDENTICAL_SIZE:'相同下单金额',
  SAME_EXECUTION_PROGRAM:'相同非公共执行程序',
  REPEATED_SYNC_BEHAVIOR:'重复同步行为',
  SHARED_INFRA:'共享公共基础设施（不代表共同控制）',
  COMMON_FUNDER_CEX:'共同 CEX 资金源（不代表共同控制）',
};

const CLUSTER_PENDING_KEY = 'mission-meme-cluster-pending-v1';
const CLUSTER_PARKED_KEY = 'mission-meme-cluster-parked-v1';
const CLUSTER_GET_MAX_RETRIES = 3;
const CLUSTER_REPORTS_KEY = 'mission-meme-cluster-reports-v1';
let clusterPollTimer = null;
let clusterActiveJob = null;
let clusterForegroundJobId = null;
const clusterParkedJobs = new Map();
let clusterPollVersion = 0;
let clusterReportLoadError = 'GET';
let clusterLastReportJobVerified = false;
let clusterSubmitting = false;
let clusterNarrativeSupplementEpoch = 0;
let clusterNarrativeSupplementReport = null;
let clusterCurrentView = null;
let clusterTradeVersion=0, clusterTrades=null, clusterTradeLoading=false;
let clusterVisibleReport = null;

function clusterClearNarrativeSupplement(preserveReport=false) {
  clusterNarrativeSupplementEpoch += 1;
  if (!preserveReport) clusterNarrativeSupplementReport = null;
  const node=$('cluster-narrative-supplement');
  if (node) { node.hidden=true;node.innerHTML=''; }
}

function clusterHideReport() {
  closeClusterPopover($('cluster-narrative-popover'),false);
  clusterClearNarrativeSupplement();
  $('cluster-result').hidden=true;
  $('cluster-wallet-panel').hidden=true;
  clusterVisibleReport=null;
  prepareClusterTrades(null);
  clusterDetailStatus('');
}

function clusterSetSubmitting(submitting) {
  clusterSubmitting=submitting;
  $('cluster-read-cached').disabled=submitting;
  clusterRenderSavedReports();
  clusterRefreshDetailActions();
}

function clusterDetailStatus(message) {
  const status=$('cluster-detail-status');
  if (status) {
    status.textContent=message;
    status.hidden=!message;
  }
}
async function loadLatestCluster(mint, silent=false, expectedVersion=clusterPollVersion, expectedJob=clusterActiveJob?.id||null) {
  if (!mint) return false;
  const inputBefore=$('cluster-mint').value.trim();
  let report;
  try {
    report=await get('/api/cluster-latest?mint=' + encodeURIComponent(mint) +
      (expectedJob !== null ? '&job_id=' + encodeURIComponent(expectedJob) : ''));
  } catch (_) {
    if (clusterPollVersion===expectedVersion) clusterReportLoadError='GET';
    return false;
  }
  if (clusterPollVersion!==expectedVersion ||
      (clusterActiveJob?.id||null)!==expectedJob ||
      (clusterActiveJob && clusterActiveJob.mint!==mint) ||
      $('cluster-mint').value.trim()!==inputBefore) return false;
  // Exact job recovery uses the durable by-ID artifact. Reject mismatches
  // even if a server or cache accidentally returns another job.
  if (report?.mint!==mint || !clusterSolana(report) || (expectedJob!==null &&
      (report.ca_job_id!==expectedJob || !clusterQueryMatches(report,clusterActiveJob)))) {
    clusterReportLoadError='IDENTITY';
    return false;
  }
  clusterLastReportJobVerified = expectedJob !== null && report.ca_job_id === expectedJob;
  try {
    clusterPresentReport(report);
    if (clusterLastReportJobVerified) clusterRememberReport(report);
    if (!silent) showToast('已加载上次查询结果');
    return true;
  } catch (e) {
    clusterReportLoadError='RENDER';
    console.error('CA_REPORT_RENDER_FAILED', {kind:String(e?.name||'Error')});
    return false;
  }
}

let frankBuyLoadId=0, frankBuyCursor=null, frankBuyQuery=null;
let frankListTimer=null, frankListPages=0, frankListEnabled=false, frankListRunning=false, frankBuyManualLoading=false;
const FRANK_LIST_REFRESH_MS=30000;
let frankPending=false;
const frankBuyFilters = new Map([[true, {days:'all', mint:''}]]);
function switchFrankScope(pending) {
  const days=$('frank-buy-days'), mint=$('frank-buy-mint');
  frankBuyFilters.set(frankPending, {days:days.value, mint:mint.value});
  frankPending=pending;
  const saved=frankBuyFilters.get(pending);
  days.value=saved.days;
  mint.value=saved.mint;
  document.querySelectorAll('[data-buy-scope]').forEach(button => {
    button.setAttribute('aria-pressed', String((button.dataset.buyScope==='pending')===pending));
  });
  const table=$('frank-buy-table');
  table.classList.toggle('pending',pending);
  table.setAttribute('aria-label',pending ? '待核买入' : '买入记录');
  $('frank-buy-paid-heading').textContent=pending ? '兑换实付' : '花费（USD）';
  $('frank-buy-price-heading').textContent=pending ? '待核原因' : '买入价（USD/枚）';
  $('frank-buy-price-heading').classList.toggle('buy-value',!pending);
}

function frankScopeMatches(result) {
  return frankPending ? result.scope==='pending' : result.scope==null || result.scope==='verified';
}

const frankUsdPages = new Set();
const frankBuyUsdRefreshDelays = [1000, 2500, 5000, 8000];
function buyUsd(value) {
  if (typeof value!=='string' || !/^[0-9]+(?:\.[0-9]+)?$/.test(value)) return '—';
  return formatMoney(value,{prefix:'$',missing:'—',zero:false});
}

function frankConversionHint(item) {
  const sources=item.usd_estimate_venues || item.usd_receipt_venues;
  const venues=Array.isArray(sources) && sources.length ? sources.join(' × ')+' · ' : '';
  if (item.usd_estimate_basis==='PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND')
    return venues+'按成交同秒的支付币美元市价估算，并非美元实付';
  if (item.usd_estimate_basis!=='PAYMENT_ASSET_CROSS_SAME_SECOND' || item.currency!=='USDC') return '';
  const path=item.usd_estimate_bridge?.split?.(' → ') || [];
  if (![1,2].includes(path.length) || !path.every(x=>/^[A-Z0-9]{2,16}$/.test(x)) ||
      (path.length===2 && !path.includes('USDT')) || (venues && sources.length!==path.length+1)) return '';
  return venues+'按成交同秒的'+(path.length===2?'三':'两')+'笔市场报价经 '+item.usd_estimate_bridge+' 交叉估算';
}

function buyUsdCell(item, unitPrice=false) {
  const exact = buyUsd(unitPrice ? item.entry_price_usd : item.spent_usd);
  if (exact !== '—') return esc(exact);
  const hint=frankConversionHint(item);
  if (!hint) return '—';
  const estimate = buyUsd(unitPrice ? item.estimated_entry_price_usd : item.estimated_spent_usd);
  return estimate === '—' ? estimate :
    `<span class="buy-usd-estimate" title="${esc(hint)}">${esc(estimate)}</span>`;
}

function frankBuyKey(item) {
  return typeof item.usd_row_key==='string' && /^[0-9a-f]{64}$/.test(item.usd_row_key) ? item.usd_row_key : null;
}

function frankPayment(value,currency) {
  const amount=formatMoney(value,{missing:'—',zero:false});
  return amount==='—' || !['SOL','USDC','USDT'].includes(currency) ? '—' : amount+' '+currency;
}

// Route-wide payment is shown separately, never in the target's USD fields.
function frankRoutePayment(item, detail=false, fmt=formatMoney) {
  const route=item.route_payment;
  const positive=x=>typeof x==='string' && /^\d+(?:\.\d+)?$/.test(x) && /[1-9]/.test(x);
  if (!route || item.direction==='SELL' || item.paid!=null || item.currency!=null ||
      !['SOL','USDT','USDC'].includes(route.currency) || !positive(route.route_amount) || !positive(route.wallet_amount) ||
      !(route.other_outflow==='0' || positive(route.other_outflow)) ||
      !Array.isArray(route.residuals) || !route.residuals.length ||
      !route.residuals.every(r=>r && /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(r.mint) && positive(r.quantity))) return '';
  const line=text=>'<small class="buy-settlement">'+esc(text)+'</small>';
  const summary='整笔兑换 '+fmt(route.route_amount)+' '+route.currency;
  if (!detail) return line(summary);
  const legs=(Array.isArray(route.matched_legs) ? route.matched_legs : [])
    .filter(l=>l && positive(l.paid) && positive(l.quantity));
  const traced=frankRetainedLegs(route,legs,positive,fmt);
  return esc(summary)+
    (route.other_outflow==='0' ? '' : line('另转出 '+fmt(route.other_outflow)+' '+route.currency))+
    line('钱包净付 '+fmt(route.wallet_amount)+' '+route.currency)+
    (traced ? '' : route.residuals.map(r=>'<small class="buy-settlement">中间币留存 '+esc(fmt(r.quantity))+
      ' <code title="'+esc(r.mint)+'">'+esc(short(r.mint))+'</code></small>').join(''))+
    legs.map(l=>line('其中 '+fmt(l.paid)+' '+route.currency+' → '+fmt(l.quantity)+' 枚')).join('')+
    traced+
    line('单币成本 —');
}

// Check retained legs against the unrounded debit in its original asset.
function frankRetainedLegs(route, matched, positive, fmt) {
  const split=route.residual_legs, rest=route.unassigned_route_outflow;
  const fixed=(x,n)=>{ const [a,b='']=x.split('.'); return b.length>n ? null : BigInt(a+b.padEnd(n,'0')); };
  const units=x=>fixed(x,route.currency==='SOL'?9:6);
  if (!Array.isArray(split) || !split.length || !(rest==='0' || positive(rest)) ||
      matched.length!==(Array.isArray(route.matched_legs) ? route.matched_legs.length : 0) ||
      split.length!==route.residuals.length ||
      !split.every(l=>l && ['input_amount','via_received','via_spent','via_retained','quantity'].every(k=>positive(l[k])) &&
        route.residuals.filter(r=>r.mint===l.via_mint && r.quantity===l.via_retained).length===1 &&
        fixed(l.via_received,18)!==null && fixed(l.via_spent,18)!==null && fixed(l.via_retained,18)!==null &&
        fixed(l.via_received,18)===fixed(l.via_spent,18)+fixed(l.via_retained,18)) ||
      new Set(split.map(l=>l.via_mint)).size!==split.length) return '';
  const parts=[route.route_amount,rest,...matched.map(l=>l.paid),...split.map(l=>l.input_amount)].map(units);
  if (parts.includes(null) || parts[0]!==parts.slice(1).reduce((a,b)=>a+b,0n)) return '';
  const line=text=>'<small class="buy-settlement">'+text+'</small>';
  return split.map(l=>line('另有 '+esc(fmt(l.input_amount))+' '+route.currency+' 换入中间币 <code title="'+esc(l.via_mint)+'">'+
      esc(short(l.via_mint))+'</code>')+
    line('中间币 转入 '+esc(fmt(l.via_received))+' · 转出 '+esc(fmt(l.via_spent))+' · 留存 '+esc(fmt(l.via_retained)))+
    line('这部分到账 '+esc(fmt(l.quantity))+' 枚（含留存，不能折成单币成本）')).join('')+
    (rest==='0' ? '' : line('未分摊 '+esc(fmt(rest))+' '+route.currency));
}

function frankBuyRow(item) {
  const mint = String(item.mint || '');
  const label = String(item.name || '').trim() || (mint.length>13 ? mint.slice(0,6)+'…'+mint.slice(-5) : mint);
  const time = new Date(item.at*1000);
  const key = !frankPending && frankBuyKey(item);
  const listKey=frankListKey(item);
  const values = frankPending ? `
    <td role="cell" class="buy-value"><span class="buy-mobile-label" aria-hidden="true">兑换实付</span>${esc(frankPayment(item.paid,item.currency))}${frankRoutePayment(item)}</td>
    <td role="cell" class="buy-reason"><span class="buy-mobile-label" aria-hidden="true">待核原因</span>${esc(item.pending_reason || '分类待核')}</td>` : `
    <td role="cell" class="buy-value"><span class="buy-mobile-label" aria-hidden="true">花费</span><span data-buy-usd>${buyUsdCell(item)}</span>${frankRoutePayment(item)}</td>
    <td role="cell" class="buy-value"><span class="buy-mobile-label" aria-hidden="true">买入价</span><span data-buy-usd>${buyUsdCell(item,true)}</span></td>`;
  return `<tr role="row"${key?' data-frank-buy-key="'+key+'"':''}${listKey?' data-frank-list-key="'+listKey+'" data-frank-list-at="'+item.at+'"':''}>
    <th scope="row" role="rowheader" class="buy-token"><button type="button" class="buy-token-detail"
      data-frank-buy-detail="${esc(mint)}" data-frank-buy-label="${esc(label)}"
      aria-haspopup="dialog" aria-label="查看 ${esc(label)} 的买卖与付款">${esc(label)}</button></th>
    <td role="cell" class="buy-time"><time datetime="${time.toISOString()}">${esc(time.toLocaleString('zh-CN'))}</time></td>
    ${values}
    <td role="cell" class="buy-actions"><div>
      ${frankPending ? '' : `<button class="link-btn" type="button" data-cluster-ca="${esc(mint)}">查 CA</button>`}
      ${copyButton(mint,'复制 CA')}
      <a class="link-btn" href="https://solscan.io/tx/${encodeURIComponent(item.signature)}" target="_blank" rel="noreferrer">原交易</a>
    </div></td>
  </tr>`;
}

function frankBuyRequest(query, refresh=true, signal) {
  const headers={'X-Frank-Research-Read':'1'};
  if (refresh && !query.has('scope')) headers['X-Frank-USD-Refresh']='1';
  return fetch('/api/frank-buys?' + query, {cache:'no-store',headers, ...(signal?{signal}:{})});
}

function cancelFrankUsdPages() {
  for (const page of frankUsdPages) clearTimeout(page.timer);
  frankUsdPages.clear();
}

function armFrankUsdTimer(page, wait = Math.max(0, page.due - Date.now())) {
  clearTimeout(page.timer);
  if (!frankUsdPages.has(page) || document.hidden || page.running) return;
  // Browser timers accept at most a signed 32-bit delay.
  const maxDelay = 2147483647;
  page.timer = wait > maxDelay
    ? setTimeout(() => armFrankUsdTimer(page), maxDelay)
    : setTimeout(() => pollFrankBuyUsd(page), wait);
}

function scheduleFrankBuyUsd(page, retryAfter) {
  const wait = Number.isSafeInteger(retryAfter) && retryAfter > 0 ? retryAfter * 1000
    : frankBuyUsdRefreshDelays[Math.min(page.attempt++, frankBuyUsdRefreshDelays.length - 1)];
  page.due = Date.now() + wait;
  armFrankUsdTimer(page, wait);
}

async function pollFrankBuyUsd(page) {
  if (!frankUsdPages.has(page) || page.running || document.hidden) return;
  if (frankListRunning) { scheduleFrankBuyUsd(page,1); return; }
  page.running = true;
  let result;
  try {
    const response = await frankBuyRequest(page.query);
    if (!response.ok) {
      if (response.status === 429 || response.status >= 500) throw new Error('BUY_READ_UNAVAILABLE');
      frankUsdPages.delete(page);
      return;
    }
    result = await response.json();
    if (!frankUsdPages.has(page)) return;
    if (!frankScopeMatches(result) || result.status !== 'LOCAL_EVIDENCE_ONLY' || !Array.isArray(result.rows)) {
      frankUsdPages.delete(page);
      return;
    }
    const incoming = new Map(result.rows.map(item => [frankBuyKey(item), item]).filter(([key]) => key));
    for (const row of $('frank-buy-rows').children) {
      const item = incoming.get(row.dataset.frankBuyKey);
      if (item) row.querySelectorAll('[data-buy-usd]').forEach((cell,index) => {
        const amount = buyUsdCell(item,index === 1);
        if (cell.textContent === '—' || cell.querySelector('.buy-usd-estimate')) cell.innerHTML = amount;
      });
    }
  } catch (_) {
    // Retry a temporary Dashboard read error while this page is still displayed.
    result = {usd_pending: true, usd_retry_after_seconds: 15};
  } finally {
    page.running = false;
  }
  if (!frankUsdPages.has(page)) return;
  if (result.usd_pending === true) scheduleFrankBuyUsd(page, result.usd_retry_after_seconds);
  else frankUsdPages.delete(page);
}

function frankListKey(item) {
  return item && typeof item.list_row_key==='string' && /^[0-9a-f]{64}$/.test(item.list_row_key) &&
    Number.isSafeInteger(item.at) && item.at>0 ? item.list_row_key : null;
}
function frankListPageValid(result) {
  return result?.list_refresh_supported===true && Number.isSafeInteger(result.as_of) && result.as_of>0 && frankScopeMatches(result) && result.status==='LOCAL_EVIDENCE_ONLY' &&
    Array.isArray(result.rows) && result.rows.every(frankListKey) &&
    new Set(result.rows.map(frankListKey)).size===result.rows.length;
}
function stopFrankListTimer() {
  clearTimeout(frankListTimer); frankListTimer=null;
}
function armFrankListTimer() {
  stopFrankListTimer();
  if (!frankListEnabled || frankBuyManualLoading || frankListRunning || document.hidden || clusterCurrentView!=='buys') return;
  frankListTimer=setTimeout(()=>void refreshFrankBuyList(),FRANK_LIST_REFRESH_MS);
}
function frankListStatus(result, count) {
  const records=frankPending ? '待核买入记录' : '已核实的买入记录';
  if(result.scanner_notice==='CURSOR_GAP') return '采集尚未追平，签名列表未接上上次记录。';
  if(result.scanner_notice==='REFERENCE_GAP') return '独立对账发现签名差异，采集记录待核。';
  if(result.scanner_notice==='REFERENCE_STALE') return '独立对账已超时，采集完整性待确认。';
  if(result.scanner_notice==='REFERENCE_UNAVAILABLE') return '独立对账暂不可用，采集完整性待确认。';
  if(result.scanner_notice==='RAW_PENDING') return '采集尚未追平，交易原件待补。';
  if(['POLL_FAILED','CATCHING_UP'].includes(result.scanner_notice)) return '采集尚未追平。';
  if(result.scanner_notice==='RAW_RETRY') return '正在补取交易原件，提醒暂缓。';
  if(result.scanner_notice==='MODEL_BLOCKED') return '交易顺序或原件待核，提醒已暂停。';
  return count ? '' : result.scanner_coverage==='CAUGHT_UP' ? '这段时间没有'+records+'。' :
    result.scanner_coverage==='CATCHING_UP' || result.scanner_caught_up===false ? '采集尚未追平，暂无'+records+'。' :
      '暂无'+records+'，采集进度待确认。';
}
function reconcileFrankBuyRows(items) {
  const rows=$('frank-buy-rows'), prior=[...rows.children];
  const anchor=window.scrollY>0 ? prior.find(row=>row.getBoundingClientRect().bottom>0) : null;
  const offset=anchor?.getBoundingClientRect().top;
  const focused=document.activeElement;
  const existing=new Map(prior.map(row=>[row.dataset.frankListKey,row]));
  const fresh=document.createElement('tbody');
  fresh.innerHTML=items.map(frankBuyRow).join('');
  const wanted=new Set();
  let next=rows.firstElementChild;
  for (const candidate of [...fresh.children]) {
    const key=candidate.dataset.frankListKey;
    wanted.add(key);
    let node=existing.get(key);
    if (node) {
      // Retain stable row nodes for scroll anchors, keyboard focus and pending USD cells.
      if(node.innerHTML!==candidate.innerHTML) node.innerHTML=candidate.innerHTML;
      node.dataset.frankListAt=candidate.dataset.frankListAt;
      if(candidate.dataset.frankBuyKey) node.dataset.frankBuyKey=candidate.dataset.frankBuyKey;
      else delete node.dataset.frankBuyKey;
    } else node=candidate;
    if(node!==next) rows.insertBefore(node,next);
    next=node.nextElementSibling;
  }
  for(const row of prior) if(!wanted.has(row.dataset.frankListKey)) row.remove();
  if(focused?.isConnected && focused!==document.activeElement) focused.focus?.({preventScroll:true});
  if(anchor?.isConnected && Number.isFinite(offset)) window.scrollBy(0,anchor.getBoundingClientRect().top-offset);
}
async function refreshFrankBuyList() {
  if(!frankListEnabled || frankBuyManualLoading || frankListRunning || document.hidden || clusterCurrentView!=='buys') return;
  if($('frank-buy-detail')?.open || [...frankUsdPages].some(page=>page.running)) {armFrankListTimer();return;}
  const version=frankBuyLoadId, base=new URLSearchParams(frankBuyQuery), rows=$('frank-buy-rows');
  const old=[...rows.children], tail=old.at(-1), tailKey=tail?.dataset.frankListKey, tailAt=Number(tail?.dataset.frankListAt);
  if(old.some(row=>!row.dataset.frankListKey)) { frankListEnabled=false; return; }
  const active=()=>version===frankBuyLoadId && !document.hidden && clusterCurrentView==='buys';
  const items=[], seen=new Set(), cursors=new Set();
  let pages=0,cursor=null,first=null,oldest=Infinity;
  frankListRunning=true;
  try {
    do {
      const query=new URLSearchParams(base);
      if(cursor) query.set('cursor',cursor);
      const response=await frankBuyRequest(query,false,AbortSignal.timeout(12000));
      if(!response.ok || !active()) return;
      const result=await response.json();
      if(!active() || !frankListPageValid(result)) return;
      if(!first) first=result;
      if(result.as_of!==first.as_of || result.rows.some(row=>seen.has(frankListKey(row)))) return;
      for(const row of result.rows) {
        if(row.at>oldest) return;
        oldest=row.at; seen.add(frankListKey(row)); items.push(row);
      }
      pages++; cursor=result.next_cursor || null;
      if(cursor && (cursors.has(cursor) || !result.rows.length)) return;
      if(cursor) cursors.add(cursor);
      // Re-read the complete visible range; add a page when new rows push the
      // previous tail out, or its classification changes. Cursor binds one snapshot.
    } while(cursor && (pages<Math.max(1,frankListPages) || (tailKey && !seen.has(tailKey) && oldest>=tailAt)));
    if(!active() || !first) return;
    reconcileFrankBuyRows(items);
    frankListPages=pages; frankBuyCursor=cursor;
    $('frank-buy-more').hidden=!cursor; $('frank-buy-table').hidden=!items.length;
    $('frank-buy-status').textContent=frankListStatus(first,items.length);
  } catch (_) { /* Keep the last complete snapshot; never display partial page failures. */ }
  finally { frankListRunning=false; armFrankListTimer(); }
}

document.addEventListener('visibilitychange', () => {
  for (const page of frankUsdPages) armFrankUsdTimer(page);
  armFrankListTimer();
});

async function loadFrankBuys(more=false) {
  const status=$('frank-buy-status'), rows=$('frank-buy-rows'), button=$('frank-buy-more');
  const table=$('frank-buy-table');
  if (more && !frankBuyCursor) return;
  const loadId=++frankBuyLoadId;
  stopFrankListTimer();
  const oldCursor=frankBuyCursor;
  if (!more) {
    cancelFrankUsdPages();
    frankListEnabled=false; frankListPages=0;
    frankBuyCursor=null;
    if (table) table.hidden=true;
    frankBuyQuery=new URLSearchParams({days:$('frank-buy-days').value});
    if (frankPending) frankBuyQuery.set('scope','pending');
    const mint=$('frank-buy-mint').value.trim();
    if (mint) {
      if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(mint)) {
        rows.replaceChildren();
        button.hidden=true;
        status.textContent='请输入完整的 Solana CA。';
        return;
      }
      frankBuyQuery.set('mint',mint);
    }
    rows.replaceChildren();
  }
  const query=new URLSearchParams(frankBuyQuery);
  if (more) query.set('cursor',oldCursor);
  button.hidden=true;
  status.textContent='正在加载…';
  frankBuyManualLoading=true;
  try {
    const response=await frankBuyRequest(query);
    const result=await response.json();
    if (loadId!==frankBuyLoadId) return;
    if (!response.ok) {
      if (result.error==='INVALID_BUY_QUERY') {
        status.textContent='请输入完整的 Solana CA。';
        return;
      }
      if (result.error==='INVALID_OR_STALE_CURSOR') {
        frankBuyCursor=null;
        status.textContent='记录已更新，请重新筛选。';
        return;
      }
      throw new Error('LOCAL_BUY_READ_FAILED');
    }
    if (result.status==='QUALIFICATION_UNAVAILABLE') {
      status.textContent='买入记录暂不可用。';
      return;
    }
    if (!frankScopeMatches(result) || result.status!=='LOCAL_EVIDENCE_ONLY' || !Array.isArray(result.rows)) throw new Error('LOCAL_BUY_READ_FAILED');
    rows.insertAdjacentHTML('beforeend',result.rows.map(frankBuyRow).join(''));
    frankBuyCursor=result.next_cursor;
    button.hidden=!frankBuyCursor;
    if (table) table.hidden=!rows.childElementCount;
    frankListPages=more?frankListPages+1:1;
    frankListEnabled=frankListPageValid(result);
    status.textContent=frankListStatus(result,rows.childElementCount);
    if (!frankPending && result.usd_pending === true) {
      if (result.usd_refresh_cursor) query.set('cursor', result.usd_refresh_cursor);
      const page = {query, attempt: 0, running: false};
      frankUsdPages.add(page);
      scheduleFrankBuyUsd(page, result.usd_retry_after_seconds);
    }
  } catch (_) {
    if (loadId!==frankBuyLoadId) return;
    button.hidden=!more;
    status.textContent='加载失败，请重试。';
  } finally {
    if(loadId===frankBuyLoadId) { frankBuyManualLoading=false;armFrankListTimer(); }
  }
}

let frankBuyDetailMint, frankBuyDetailCursor, frankBuyDetailVersion = 0;

function frankBuyDetailRow(item) {
  const time = new Date(item.at * 1000);
  const sold = item.direction === 'SELL';
  const direction = sold ? '卖出' : item.reentry === true ? '再买' : '买入';
  const value = frankPayment(sold ? item.received : item.paid,item.currency);
  const payment = value === '—' ? '—' : (sold ? '收 ' : '付 ') + value;
  const swap=item.swap_amounts;
  const split=payment!=='—' && swap?.currency===item.currency &&
    swap.dex_amount===(sold ? item.received : item.paid) &&
    [swap.other_outflow,swap.wallet_amount].every(x=>typeof x==='string' && /^\d+(?:\.\d+)?$/.test(x) && /[1-9]/.test(x));
  const amounts=split ? '兑换'+esc(payment)+
    '<small class="buy-settlement">另转出 '+esc(formatMoney(swap.other_outflow))+' '+esc(item.currency)+'</small>'+
    '<small class="buy-settlement">钱包净'+(sold?'收 ':'付 ')+esc(formatMoney(swap.wallet_amount))+' '+esc(item.currency)+'</small>'
    : frankRoutePayment(item,true) || esc(payment);
  return `<tr><td><time datetime="${time.toISOString()}">${esc(time.toLocaleString('zh-CN'))}</time></td>
    <td>${direction}</td><td>${amounts}${globalThis.frankTradeReceipt?.(item,sold,split) || ''}</td><td>
      <a class="link-btn" href="https://solscan.io/tx/${encodeURIComponent(item.signature)}" target="_blank" rel="noreferrer">原交易</a>
    </td></tr>`;
}

async function loadFrankBuyDetail(more=false) {
  const mint=frankBuyDetailMint, dialog=$('frank-buy-detail');
  if (!mint || !dialog.open || (more && !frankBuyDetailCursor)) return;
  const version=++frankBuyDetailVersion;
  const rows=$('frank-buy-detail-rows'), table=$('frank-buy-detail-table');
  const status=$('frank-buy-detail-status'), button=$('frank-buy-detail-more');
  const current=()=>version===frankBuyDetailVersion && dialog.open;
  const query=new URLSearchParams({mint});
  if (frankPending) query.set('scope','pending');
  if (more) query.set('cursor',frankBuyDetailCursor);
  status.hidden=false;
  status.textContent='正在读取同币买卖…';
  button.disabled=true;
  try {
    const response=await fetch('/api/frank-buy-timeline?' + query, {
      headers:{'X-Frank-Research-Read':'1'}, cache:'no-store',
    });
    if (!response.ok) throw new Error('LOCAL_BUY_DETAIL_UNAVAILABLE');
    const result=await response.json();
    if (!current()) return;
    if (!frankScopeMatches(result) || result.status!=='LOCAL_EVIDENCE_ONLY' || result.mint!==mint || !Array.isArray(result.rows)
        || result.rows.some(row=>row.mint!==mint || !['BUY','SELL'].includes(row.direction))) {
      throw new Error('LOCAL_BUY_DETAIL_UNAVAILABLE');
    }
    rows.insertAdjacentHTML('beforeend',result.rows.map(frankBuyDetailRow).join(''));
    frankBuyDetailCursor=result.next_cursor;
    table.hidden=!rows.childElementCount;
    button.hidden=!frankBuyDetailCursor;
    status.hidden=!table.hidden;
    status.textContent=table.hidden ? '暂无已核实的同币买卖记录。' : '';
  } catch (_) {
    if (!current()) return;
    status.textContent=more ? '较早记录读取失败，可以重试。' : '同币记录暂不可用。';
  } finally {
    if (current()) button.disabled=false;
  }
}

function openFrankBuyDetail(mint=null, label='') {
  const dialog=$('frank-buy-detail');
  if (!dialog) return;
  frankBuyDetailVersion++;
  frankBuyDetailMint=mint;
  frankBuyDetailCursor=null;
  $('frank-buy-detail-title').textContent=mint ? label + ' · 同币买卖' : '收藏与备注';
  $('frank-buy-detail-trades').hidden=!mint;
  $('frank-buy-watch-heading').hidden=!mint;
  $('frank-buy-detail-more').hidden=true;
  $('frank-buy-detail-status').hidden=true;
  $('frank-buy-detail-table').hidden=true;
  $('frank-buy-detail-rows').replaceChildren();
  if (!dialog.open) dialog.showModal();
  $('frank-buy-watch-panel').dispatchEvent(new CustomEvent('frank-watch-open',{detail:{mint}}));
  if (mint) void loadFrankBuyDetail();
}

if ($('buys-view')) {
  document.querySelectorAll('[data-buy-scope]').forEach(button => {
    button.addEventListener('click',()=>setView(button.dataset.buyScope));
  });
  $('frank-buy-detail-close')?.addEventListener('click',()=> $('frank-buy-detail').close());
  $('frank-buy-detail-more')?.addEventListener('click',()=> void loadFrankBuyDetail(true));
  $('frank-buy-open-watch')?.addEventListener('click',()=> openFrankBuyDetail());
  $('frank-buy-rows').addEventListener('click', event => {
    const button=event.target.closest('[data-frank-buy-detail]');
    if (button) openFrankBuyDetail(button.dataset.frankBuyDetail,button.dataset.frankBuyLabel);
  });
  $('frank-buy-filter').addEventListener('submit', event => {
    event.preventDefault();
    void loadFrankBuys();
  });
  $('frank-buy-more').addEventListener('click', () => void loadFrankBuys(true));
}

function setView(name) {
  const hasBuyView=!!$('buys-view');
  const view = name === 'cluster' ? 'cluster' : name === 'signals' || !hasBuyView ? 'signals' : 'buys';
  const previousView=clusterCurrentView;
  const scopeChanged=view==='buys' && frankPending!==(name==='pending');
  clusterCurrentView=view;
  if (hasBuyView && (scopeChanged || view!=='buys') && $('frank-buy-detail')?.open) {
    frankBuyDetailVersion++;
    $('frank-buy-detail').close();
  }
  if (scopeChanged) switchFrankScope(name==='pending');
  if (previousView==='buys' && view!=='buys') {
    frankBuyLoadId++;
    frankBuyManualLoading=false; frankListEnabled=false; stopFrankListTimer();
    cancelFrankUsdPages();
  }
  if (view!=='cluster') {
    if (previousView==='cluster' && clusterFullLookupVersion===clusterPollVersion) {
      clusterPollVersion++;
      clusterDetailStatus('');
      clusterRefreshDetailActions();
    }
    closeClusterPopover($('cluster-narrative-popover'),false);
    clusterClearNarrativeSupplement(true);
    if (previousView==='cluster' && clusterTradeLoading) {
      clusterTradeVersion++;
      clusterTradeLoading=false;
      $('cluster-series-status').textContent='';
      $('cluster-series-load').disabled=false;
    }
  }
  document.querySelectorAll('.view-tab').forEach(btn => {
    const selected=btn.dataset.view===view;
    btn.classList.toggle('active',selected);
    btn.setAttribute?.('aria-pressed',String(selected));
  });
  $('signals-view').classList.toggle('active', view === 'signals');
  $('cluster-view').classList.toggle('active', view === 'cluster');
  if (hasBuyView) {
    $('buys-view').classList.toggle('active',view==='buys');
    $('runtime').hidden=view!=='signals';
    if (view==='buys' && (scopeChanged || previousView!=='buys')) void loadFrankBuys();
    if (view==='signals') startFrankAudit();
    else stopFrankAudit();
  }
  const hash = view==='buys' && frankPending ? '#pending' : '#'+view;
  if (window.location.hash !== hash) history.replaceState(null,'',hash);
  if (view==='cluster' && clusterNarrativeSupplementReport && !$('cluster-result').hidden)
    void loadClusterNarrativeSupplement(clusterNarrativeSupplementReport);

}

document.querySelectorAll('.view-tab').forEach(btn => {
  btn.addEventListener('click', () => setView(btn.dataset.view));
});

window.addEventListener('hashchange', () => setView(window.location.hash.slice(1)));
setView(window.location.hash.slice(1));

function clusterStatus(kind, title, detail='') {
  const el = $('cluster-status');
  el.hidden = !title;
  el.className = 'cluster-status ' + kind.toLowerCase();
  el.innerHTML = title ? '<strong>' + esc(title) + '</strong>' + (detail ? '<span>' + esc(detail) + '</span>' : '') : '';
}

function clusterMetricValue(v) {
  if (v === 'UNRESOLVED' || v == null) return '<span class="unresolved">未确认</span>';
  const display=pctText(v,'');
  return display || esc(v);
}

function marketMoney(value) {
  return formatMoney(value,{prefix:'$',missing:'—',compact:true});
}

function clusterMarketCap(market, pair={}) {
  const positiveMoney=value=>formatMoney(value,{prefix:'$',missing:'',zero:false,compact:true});
  const marketCap=positiveMoney(market.market_cap_usd) || positiveMoney(pair.market_cap_usd);
  return marketCap || '—';
}

function pctText(value, missing='—', plus=false) {
  const display=formatMoney(value,{missing:'',signed:true,plus});
  return display ? display+'%' : missing;
}

function authorityText(value,status='OK') {
  if (status!=='OK') return '<span class="unresolved">未确认</span>';
  if (value===null) return '<span class="ok-text">已撤销</span>';
  if (!seriesAddress(value)) return '<span class="unresolved">未确认</span>';
  return '<code>' + esc(short(String(value),8,6)) + '</code>' + copyButton(String(value),'复制');
}

function fact(label,value,sub='') {
  return '<div class="fact-card"><span>' + esc(label) + '</span><strong>' + value + '</strong>' +
    (sub ? '<small>' + sub + '</small>' : '') + '</div>';
}

function safeHttpUrl(value) {
  try {
    const u=new URL(String(value || ''));
    return (u.protocol==='http:' || u.protocol==='https:') ? u.href : '';
  } catch (_) {
    return '';
  }
}

function quoteAssetLabel(asset) {
  if (asset===WSOL_MINT || asset==='SOL') return 'SOL';
  if (asset===USDC_MINT || asset==='USDC') return 'USDC';
  return asset ? short(String(asset),6,4) : '未知';
}

function acquisitionCell(h) {
  const a=h.first_acquisition || {};
  if (a.status==='NOT_SCANNED') return '—';
  if (a.history_scope==='EARLIEST_OBSERVED_SLOT_INTRA_SLOT_ORDER_UNVERIFIED') return '<span class="unresolved">同一 slot 内有多笔候选，首买顺序未确认</span>';
  if (a.status==='NOT_APPLICABLE_PROTOCOL_POOL') return '<div class="holder-evidence"><b>已核实协议池／金库</b><small>协议账户的余额流转不作为个人首次买入</small></div>';
  if (a.status==='NO_MARKET_BUY_IN_COMPLETE_ACCOUNT_HISTORY') return '<div class="holder-evidence"><b>非市场买入取得</b><small>当前已读代币账户未见市场买入（关闭账户全集未证实）</small></div>';
  if (a.status!=='CONFIRMED_BOUNDED' && a.status!=='CONFIRMED_ACCOUNT_COMPLETE') return '<span class="unresolved">未确认</span>';
  const scope=a.status==='CONFIRMED_ACCOUNT_COMPLETE' ? '<b>已读账户最早买入</b>' : '<b>扫描范围内最早买入</b>';
  const pay=a.quote_quantity != null
    ? formatMoney(a.quote_quantity) + ' ' + quoteAssetLabel(a.quote_asset)
    : '支付额未解析';
  const when=a.block_time ? new Date(Number(a.block_time)*1000).toLocaleString('zh-CN') : '时间未知';
  const tx=a.signature ? '<a class="link-btn compact" href="https://solscan.io/tx/' + encodeURIComponent(a.signature) + '" target="_blank" rel="noreferrer">Tx ↗</a>' : '';
  const semantics=a.quote_amount_semantics==='NET_WALLET_PAIR_NOT_EXACT_FINAL_TARGET_COST'
    ? '<small>非标准币对的账户净交换量；未折算美元，不等于精确买入成本。</small>' : '';
  return '<div class="holder-evidence">' + scope + '<span>' + esc(pay) + '</span>'+semantics+'<small>' + esc(when) + ' ' + tx + '</small></div>';
}

function fundingCell(h,scope) {
  if (h.first_acquisition?.status==='NOT_APPLICABLE_PROTOCOL_POOL') return '<span class="muted">协议账户，个人建仓资金不适用</span>';
  if (scope==='SELECTED_WALLET_ONLY') return '<span class="muted">在钱包明细核对</span>';
  const f=h.funding;
  if (!h.deep_scanned) return '—';
  if (!f) return '<span class="unresolved">未确认</span>';
  const role=clusterRoleLabel[f.source_role] || f.source_role || '未确认';
  const link=f.source ? '<a class="link-btn compact" href="https://solscan.io/account/' + encodeURIComponent(f.source) + '" target="_blank" rel="noreferrer">查看 ↗</a>' : '';
  return '<div class="holder-evidence"><code>' + esc(short(f.source,7,5)) + '</code><span>' +
    esc(f.sol != null ? formatMoney(f.sol) + ' SOL' : '金额未解析') + '</span><small>' + esc(role) + ' ' + link + '</small></div>';
}

const walletFundingScope='MINT_WALLET_ACQUISITION_TRANSACTION';
function walletFundingEvidence(report,detail) {
  const f=detail.funding;
  const a=detail.first_acquisition;
  if (a?.status==='NOT_APPLICABLE_PROTOCOL_POOL') return fundingCell(detail);
  if (f?.status==='NO_VERIFIED_ACQUISITION') return '<span class="unresolved">未找到可核实的买入</span>';
  const unknown='<span class="unresolved">本笔买入资金未核实</span>';
  if (f?.scope!==walletFundingScope || f.status!=='ACQUISITION_TRANSACTION_VERIFIED' ||
      !seriesAddress(report.focus_owner) || detail.owner!==report.focus_owner ||
      !['CONFIRMED_BOUNDED','CONFIRMED_ACCOUNT_COMPLETE'].includes(a?.status) ||
      !Array.isArray(f.evidence) || !f.evidence.length) return unknown;
  const sameSlot=a.history_scope==='EARLIEST_OBSERVED_SLOT_INTRA_SLOT_ORDER_UNVERIFIED';
  const signatures=sameSlot && Array.isArray(a.same_slot_buy_signatures) ? a.same_slot_buy_signatures : [a.signature];
  const validSignature=v=>typeof v==='string' && /^[1-9A-HJ-NP-Za-km-z]{64,88}$/.test(v);
  if (signatures.length<(sameSlot ? 2 : 1) || !signatures.every(validSignature)) return unknown;
  const accepted=new Set(signatures);
  const bySignature=new Map();
  for (const row of f.evidence) {
    if (!row || row.source!==report.focus_owner || !accepted.has(row.signature) ||
        !(seriesAddress(row.asset) || row.asset==='SOL') || row.asset===report.mint ||
        typeof row.amount_raw!=='string' || !/^[0-9]*[1-9][0-9]*$/.test(row.amount_raw)) return unknown;
    const amount=formatMoney(frankD2Decimal(row.amount_raw,row.decimals),{missing:''});
    if (!amount) return unknown;
    const asset=row.asset===WSOL_MINT ? 'WSOL' : quoteAssetLabel(row.asset);
    const basis={WALLET_NET_OUTFLOW:'钱包净支出',INSTRUCTION_BOUND_PAYMENT:'可核对支付',NET_WALLET_PAIR:'钱包净交换量'};
    const label=asset+' '+(basis[row.amount_basis] || '已观察');
    if (!bySignature.has(row.signature)) bySignature.set(row.signature,{amounts:[],at:row.block_time});
    bySignature.get(row.signature).amounts.push('<span>'+esc(amount+' '+label)+'</span>');
  }
  const rows=[...bySignature].map(([signature,{amounts,at}])=>{
    const tx=clusterSourceLink('https://solscan.io/tx/'+encodeURIComponent(signature),sameSlot?'查看候选买入交易':'查看原买入交易');
    return '<div class="holder-evidence">'+amounts.join('')+'<small>'+esc(clusterKnownTime(at ?? a.block_time))+' '+tx+'</small></div>';
  });
  if (sameSlot) rows.unshift('<small>同一 slot 有多笔候选，首买顺序未核实'+
    (bySignature.size<accepted.size ? '，部分候选的资金未核实。' : '。')+'</small>');
  return rows.join('');
}

function clusterProgressDetail(job) {
  const p=job.progress || {};
  const stage=p.stage || job.status || 'RUNNING';
  if (['HOLDER_BINARY','HOLDER_ENUMERATION','HOLDERS_READY','SPECIAL_ROLES'].includes(stage)) return '持有人';
  if (stage==='POOL_VAULTS') return '交易池';
  if (stage==='NARRATIVE_SOURCES' || stage==='NARRATIVE_READY') return '叙事';
  if (stage==='LAUNCH_FLOW' && Number.isSafeInteger(p.completed) && p.completed>0) {
    return '开盘交易已核对 '+p.completed+' 笔';
  }
  if (stage==='LAUNCH_FLOW' || stage==='LAUNCH_FLOW_READY') return '开盘买家';
  if (stage==='INDEPENDENT_BALANCE_BATCH') return '余额对照 '+(p.completed ?? 0)+' / '+(p.total ?? '—');
  if (stage==='OWNER_SCAN' || stage==='FUNDING_SCAN' || stage==='ADAPTIVE_DEEPEN') {
    return '钱包 '+(p.scanned ?? 0)+' / '+(p.target ?? '—');
  }
  if (stage==='HISTORY_PAGE') return '历史交易 '+(p.signature_count ?? 0)+' 笔';
  if (stage==='HISTORY_TRANSACTIONS') return '资金记录 '+(p.completed ?? 0)+' 笔';
  return '';
}

// The backend evaluates the parsed Mint once. Both report views show the same
// findings, including unresolved extensions alongside known permissions.
function clusterContractCheck(profile) {
  profile=profile || {};
  const active=[];
  const gaps=[];
  const rows=value=>Array.isArray(value) ? value : [];
  if (seriesAddress(profile.mint_authority)) active.push('可增发');
  if (seriesAddress(profile.freeze_authority)) active.push('可冻结账户');
  const activeLabels=new Map([
    ['MINT_CLOSE_AUTHORITY_ACTIVE','供给为零时可关闭铸币账户'],
    ['NON_TRANSFERABLE','禁止转让'],
    ['TRANSFER_FEE_ACTIVE_OR_MUTABLE','有转账费或保留调费权限'],
    ['TRANSFER_HOOK_ACTIVE_OR_MUTABLE','转账钩子已启用或可更改'],
    ['PERMANENT_DELEGATE_ACTIVE','有永久代理'],
    ['PAUSABLE_ACTIVE_OR_MUTABLE','转账已暂停或可暂停'],
    ['DEFAULT_ACCOUNT_STATE_FROZEN','新账户默认冻结'],
    ['CONFIDENTIAL_TRANSFER_MUTABLE_AUTHORITY','保密转账配置可更改'],
  ]);
  for (const row of rows(profile.active_extension_risks)) {
    active.push(activeLabels.get(row?.reason) || row?.name || '存在扩展风险');
  }
  for (const row of [...rows(profile.unresolved_extension_risks), ...rows(profile.unresolved_sensitive_extensions)]) {
    switch (row?.reason) {
      case 'MINT_CLOSE_AUTHORITY_UNVERIFIED': gaps.push('铸币账户关闭权限待核实'); break;
      case 'EXTENSION_LIST_UNVERIFIED': gaps.push('扩展列表不完整'); break;
      case 'EXTENSION_UNPARSEABLE': gaps.push('扩展无法解析'); break;
      default: gaps.push(row?.name ? row.name+' 待核实' : '扩展待核实');
    }
  }
  const status=profile.chain_permission_status;
  const readable=(profile.token_status ?? profile.status)==='OK';
  if (status==='RISK' && !active.length) active.push('存在活动权限或扩展风险');
  const unique=items=>[...new Set(items)].join('、');
  const findings=unique(active), pending=unique(gaps);
  return {
    headline:findings || (pending || !readable || status!=='PASS' ? '待核实' : '未见活动权限'),
    note:pending,
    findings,
  };
}

function renderClusterPreview(job) {
  const node=$('cluster-preview');
  const p=job?.preview;
  if (!node || !p || job.query_scope==='wallet' || (clusterVisibleReport?.mint===job.mint && !$('cluster-result').hidden)) {
    if (node) node.hidden=true;
    return;
  }
  const known=p.token_status==='OK';
  const contract=clusterContractCheck(p);
  const ready=known && p.market_bound===true;
  const display=caDisplayIdentity(job.mint,p.launch_identity?.metadata,{mint:job.mint,name:p.name,symbol:p.symbol});
  const launch=p.launch_identity?.pump;
  const marketFacts=ready ? [
    ['参考价',formatUnitPrice(p.price_usd,{prefix:'$',missing:'—'})],
    ['市值',clusterMarketCap(p)],['主池流动性',marketMoney(p.liquidity_usd)],
    ['24 小时成交额',marketMoney(p.volume_h24_usd)],
  ].filter(([,value])=>value!=='—').map(([label,value])=>fact(label,esc(value))).join('') : '';
  node.hidden=false;
  node.innerHTML=
    '<div class="cluster-preview-items">' +
    fact('代币',caTokenAvatar(job.mint,p.token_status==='OK' && p.token_avatar,display.symbol || display.name)+esc([display.name,display.symbol].filter(Boolean).join(' / ')),
      '<code>'+esc(job.mint || '')+'</code>') +
    marketFacts +
    (launch?.status==='VERIFIED_CHAIN_STATE' ? fact('发行','Pump.fun') : verifiedPoolLaunch(p.launch_flow) ? fact('发行协议',verifiedPoolLaunch(p.launch_flow)) : '') +
    (!p.quick_check ? fact('合约检查',esc(contract.headline),esc(contract.note)) : '') +
    (Number.isSafeInteger(p.holder_count) ? fact('持有人',esc(p.holder_count)) : '') +
    '</div>' +
    (p.quick_check ? renderClusterOpeningSummary(p.quick_check,p.launch_flow,p.launch_identity,contract) : '');
  node.querySelector?.('.ca-token-avatar img')?.addEventListener('error',event=>event.currentTarget.remove());
}

function clusterReportTime(report) {
  const snapshot=clusterRecoveredAt(report);
  return snapshot==null ? clusterKnownTime(report.observed_at) : clusterKnownTime(snapshot);
}

function clusterKnownTime(stamp) {
  const at=Number(stamp);
  return Number.isFinite(at) && at>0 && at<4102444800 ? new Date(at*1000).toLocaleString('zh-CN') : '';
}

function clusterMarketFreshness(source,stamp) {
  const when=clusterKnownTime(stamp) || '时间未记录';
  return (typeof source==='string' && source ? source+' · ' : '')+when;
}

function clusterErrorMessage(error) {
  const raw=((error?.type || '') + ' ' + (error?.message || '')).toUpperCase();
  if (raw.includes('RPC_JOB_BUDGET_EXHAUSTED') || raw.includes('CLUSTER_ANALYSIS_INCOMPLETE_BUDGET_EXHAUSTED')) {
    return '本次查询超时';
  }
  if (raw.includes('429') || raw.includes('RATE_LIMIT')) {
    return '数据来源暂时限流，请稍后重试';
  }
  if (raw.includes('403')) {
    return '数据来源暂不可用';
  }
  return '请稍后重试';
}

function isMayhemVault(holder) {
  return holder?.owner===PUMP_MAYHEM_VAULT || holder?.role==='PUMP_MAYHEM_VAULT';
}

function holderRole(h) {
  if (globalPoolVaults.has(h?.owner)) return '<span class="role-pill">'+globalPoolVaults.get(h.owner)+'</span>';
  if (isMayhemVault(h)) return '<span class="role-pill">Mayhem 金库</span>';
  const role=typeof h.role==='string'?h.role:'';
  const label=role==='ORDINARY' || role==='EOA'?'账户结构标签，归属未核实':clusterRoleLabel[role]?'来源标签：'+clusterRoleLabel[role]+'（身份待核对）':'身份未核实';
  return '<span class="role-pill unresolved-role">'+esc(label)+'</span>';
}

function caEvidenceAddress(value, head=8, tail=6) {
  if (!seriesAddress(value)) return '—';
  return '<a class="ca-evidence-address" href="https://solscan.io/account/'+
    encodeURIComponent(value)+'" aria-label="在 Solscan 查看 '+esc(value)+'" target="_blank" rel="noreferrer">'+
    esc(short(value,head,tail))+'</a>';
}

function ownerCell(owner) {
  if (!seriesAddress(owner)) return '—';
  return '<span class="owner-cell">'+caEvidenceAddress(owner)+copyButton(owner,'复制')+'</span>';
}

// Group balances come from the sampled token accounts, not the separate
// all-Mint ranking. Old reports may contain a percentage from a different slot.
function clusterGroupShare(group,report,balances) {
  if (!sampleSupplyKnown(report) || !Array.isArray(group.wallets) || group.wallets.length<2 ||
      new Set(group.wallets).size!==group.wallets.length) return null;
  const supply=tokenU64(report.supply_raw);
  let total=0n;
  for (const owner of group.wallets) {
    const raw=tokenU64(group.wallet_balances_raw?.[owner]);
    if (raw===null || balances.get(owner)!==raw) return null;
    total+=raw;
  }
  return total===tokenU64(group.combined_raw) && total<=supply ? holderShare(total,supply) : null;
}

function renderClusterGroup(group, kind,report,balances,price) {
  const confidence = group.confidence || kind;
  const evidence = Array.isArray(group.evidence) ? group.evidence : [];
  const edgeTypes = [...new Set(evidence.map(e => clusterEdgeLabel[e.type] || e.type))];
  const wallets = (group.wallets || []).map(w =>
    '<div class="cluster-wallet">' + ownerCell(w) + '<span>' +
    esc(clusterHolderDisplay(group.wallet_balances_raw?.[w],report.decimals,price)) + '</span></div>'
  ).join('');
  return '<article class="cluster-card">' +
    '<div class="cluster-card-head"><div><span class="confidence ' + esc(String(confidence).toLowerCase()) + '">' +
      esc(confidence === 'CONFIRMED_RELATION' ? '确认关系' : confidence === 'PROBABLE_CONTROL_CLUSTER' ? '可能共同控制' : '可能共同执行') +
    '</span><strong>' + esc(group.cluster_id || '') + '</strong></div><b>' +
    esc(pctText(clusterGroupShare(group,report,balances),'—')) + '</b></div>' +
    '<div class="cluster-wallets">' + wallets + '</div>' +
    '<div class="cluster-evidence-tags">' + (edgeTypes.map(x => '<span>' + esc(x) + '</span>').join('') || '<span>无自动证据摘要</span>') + '</div>' +
  '</article>';
}

function clusterNarrativePostIdentity(value) {
  if (typeof value!=='string' || value.length>2048 ||
      !/^https:\/\/(?:www\.)?(?:x\.com|twitter\.com)(?::443)?\/[A-Za-z0-9_]{1,15}\/status\/[0-9]{1,25}\/?$/.test(value)) return null;
  try {
    const url=new URL(value),path=url.pathname.match(/^\/([A-Za-z0-9_]{1,15})\/status\/([0-9]{1,25})\/?$/);
    return path && !url.username && !url.password && !url.search && !url.hash && (!url.port || url.port==='443')
      ? {handle:path[1],url:value} : null;
  } catch (_) { return null; }
}

function clusterNarrativeUTC(value) {
  if (typeof value!=='string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value)) return null;
  const stamp=Date.parse(value);
  return Number.isFinite(stamp) && stamp>0 && new Date(stamp).toISOString().slice(0,19)===value.slice(0,19) ? stamp : null;
}

async function loadClusterNarrativeSupplement(report) {
  const sources=Array.isArray(report?.narrative?.evidence) ? report.narrative.evidence : [];
  if (!/^[0-9a-f]{32}$/.test(report?.ca_job_id || '') ||
      !/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(report?.mint || '') ||
      !sources.some(row=>clusterNarrativePostIdentity(row?.source_url))) return;
  const epoch=clusterNarrativeSupplementEpoch;
  const current=()=>clusterNarrativeSupplementEpoch===epoch && clusterNarrativeSupplementReport===report &&
    !$('cluster-result').hidden && clusterCurrentView==='cluster' && $('cluster-mint').value.trim()===report.mint;
  if (!current()) return;
  let record;
  try {
    record=await get('/api/cluster-narrative-supplement?mint='+encodeURIComponent(report.mint)+'&job_id='+encodeURIComponent(report.ca_job_id));
  } catch (_) { return; } // The original report remains usable when optional evidence is absent.
  if (!current()) return;
  const node=$('cluster-narrative-supplement');
  if (!node) return;
  const hash=value=>typeof value==='string' && /^[0-9a-f]{64}$/.test(value);
  const bound=record?.version===1 && record.job_id===report.ca_job_id && record.mint===report.mint && hash(record.report_sha256);
  const post=clusterNarrativePostIdentity(record?.source_url),published=clusterNarrativeUTC(record?.published_at_utc),captured=clusterNarrativeUTC(record?.captured_at_utc);
  const valid=bound && record.interaction_verified!==true && record.status==='BROWSER_OBSERVED_ACCOUNT_CLAIM' &&
    record.capture_method==='MANUAL_BROWSER_READ' && record.official_recognition==='UNVERIFIED' &&
    record.interaction_status==='UNVERIFIED' && record.earliest_origin==='UNVERIFIED' && post &&
    typeof record.author_handle==='string' && record.author_handle.toLowerCase()==='@'+post.handle.toLowerCase() &&
    sources.some(row=>row?.source_url===record.source_url) && hash(record.source_text_sha256) &&
    typeof record.summary==='string' && record.summary.trim().length>0 && [...record.summary].length<=800 &&
    !/[\p{Cc}\p{Cf}\p{Cs}]/u.test(record.summary) &&
    published!==null && captured!==null && published<=captured && captured<=Date.now()+60000 &&
    typeof report.observed_at==='number' && Number.isFinite(report.observed_at) && report.observed_at>0;
  if (!valid) return;
  node.innerHTML='<p class="cluster-story-source">'+clusterSourceLink(post.url,record.author_handle)+' '+
    esc(new Date(published).toLocaleString('zh-CN'))+'</p><p>'+esc(record.summary)+'</p>';
  node.hidden=false;
}

function verifiedPoolLaunch(flow) {
  const init=flow?.create;
  if (init?.create_instruction_observed!==true || !Number.isSafeInteger(init.slot) || init.slot<=0) return '';
  if (flow.address_kind==='METEORA_DBC_VIRTUAL_POOL' && init.basis==='METEORA_DBC_POOL_INITIALIZE') return 'Meteora DBC';
  if (flow.address_kind==='RAYDIUM_LAUNCHLAB_POOL' && init.basis==='RAYDIUM_LAUNCHLAB_POOL_INITIALIZE') return 'Raydium LaunchLab';
  return '';
}

function renderLaunchIdentity(report) {
  const launch=report.launch_identity;
  const flow=verifiedPoolLaunch(report.launch_flow) ? report.launch_flow : boundPriorOpening(report)?.launch_flow;
  const protocol=verifiedPoolLaunch(flow);
  if (launch?.version!==1 && !protocol) return '';
  const pump=launch?.pump || {}, metadata=launch?.metadata || {};
  const row=(label,value)=>'<div><dt>'+label+'</dt><dd>'+value+'</dd></div>';
  const checked=Number.isSafeInteger(pump.slot) && pump.slot>0;
  let rows;
  if (protocol) {
    rows=row('发行协议',protocol)+row('开盘池地址',caEvidenceAddress(flow.address,6,5))+
      row('创建者地址',caEvidenceAddress(flow.creator,6,5));
  } else if (pump.status==='VERIFIED_CHAIN_STATE') {
    rows=row('发射平台','Pump.fun · '+(pump.complete ? '曲线已完成，池迁移未核实' : '曲线进行中'))+
      row('曲线地址',caEvidenceAddress(pump.bonding_curve,6,5))+
      row('创建者手续费地址',caEvidenceAddress(pump.creator,6,5));
  } else if (pump.status==='NOT_PUMP_LAUNCH' && checked && pump.account_present===false && pump.reason==='BONDING_CURVE_ACCOUNT_ABSENT') {
    rows=row('Pump.fun 曲线','该槽位未找到，历史发射身份仍待核实');
  } else if (pump.status==='NOT_PUMP_LAUNCH' && checked && pump.account_present===true && pump.reason==='BONDING_CURVE_OWNER_MISMATCH') {
    rows=row('Pump.fun 曲线','该槽位账户属于其他程序，历史发射身份仍待核实');
  } else {
    rows=row('发射平台','发射台身份读取未完成');
  }
  if (metadata.status==='VERIFIED_CHAIN_STATE') {
    const token=[metadata.name,metadata.symbol].filter(Boolean).join(' / ');
    const source=metadata.source==='TOKEN_2022_TOKEN_METADATA_EXTENSION' ? 'Token-2022 扩展' : 'Metaplex';
    const mutable=metadata.is_mutable===false?'不可修改':metadata.is_mutable===true?'可更新':'可变性未知';
    rows+=row('链上元数据',esc([token,source,mutable].filter(Boolean).join(' · ')));
  }
  return '<div class="trust-box ca-launch-evidence"><strong>发射与创建者</strong>'+
    '<dl class="ca-launch-facts">'+rows+'</dl></div>';
}

function clusterPublicEvidenceUrl(value) {
  try {
    const url=new URL(value);
    return url.protocol==='https:' && !url.username && !url.password ? url.href : '';
  } catch (_) {
    return '';
  }
}

function clusterSourceLink(url,label) {
  return url ? '<a href="'+esc(url)+'" target="_blank" rel="noreferrer">'+esc(label)+'</a>' : '';
}

function clusterNarrativeDigest(value) {
  return typeof value==='string' && /^[a-f0-9]{64}$/.test(value);
}

function clusterNarrativePosts(origin) {
  return (Array.isArray(origin?.posts) ? origin.posts : []).filter(post=>{
    const url=clusterPublicEvidenceUrl(post?.url);
    const identity=clusterNarrativePostIdentity(url);
    return identity && typeof post.author==='string' && identity.handle.toLowerCase()===post.author.toLowerCase() &&
      new URL(url).pathname.split('/')[3]===String(post.id || '') && clusterNarrativeDigest(post.response_sha256) &&
      typeof post.text==='string' && post.text.trim();
  });
}

function clusterNarrativePages(report) {
  const narrative=report.narrative;
  const pages=Array.isArray(narrative?.evidence) ? narrative.evidence : [];
  const observed=new Set();
  return [...pages,narrative?.origin?.creator_website_evidence,narrative?.origin?.creator_launchpad_evidence].filter(row=>{
    if (row?.classification!=='THIRD_PARTY_CLAIM' || typeof row.excerpt!=='string' || !row.excerpt.trim() ||
        !clusterNarrativeDigest(row.response_sha256) || !narrativeProjectUrl(report,row.source_url,
          row.kind==='CREATOR_METADATA_LAUNCHPAD')) return false;
    const key=JSON.stringify([row.source_url,row.response_sha256,row.excerpt]);
    if (observed.has(key)) return false;
    observed.add(key);
    return true;
  });
}

function clusterNarrativeHeadline(report, offerLocalTranslation) {
  const narrative=report.narrative;
  const origin=narrative?.origin?.version===1 ? narrative.origin : null;
  const posts=clusterNarrativePosts(origin);
  const pages=clusterNarrativePages(report);
  const creator=origin?.creator_metadata;
  const metadata=typeof creator?.description==='string' && clusterNarrativeDigest(creator.response_sha256)
    ? creator.description.trim() : '';
  const postSources=posts.filter(post=>[
    'LINKED_BY_CREATOR_METADATA','LINKED_BY_CREATOR_DESCRIPTION','LINKED_BY_MARKET_SOCIAL','LINKED_BY_READ_PAGE',
  ].includes(post.relation));
  const primaryPost=postSources.find(post=>post.relation==='LINKED_BY_CREATOR_METADATA');
  const hasChinese=value=>typeof value==='string' && (value.match(/\p{Script=Han}/gu)||[]).length>=4 &&
    !/[\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/u.test(value);
  const sources=[
    {text:metadata,url:clusterPublicEvidenceUrl(creator?.uri),label:'项目资料'},
    ...[primaryPost,...postSources.filter(post=>post!==primaryPost)].filter(Boolean).map(post=>({
      text:post.text,url:clusterPublicEvidenceUrl(post.url),label:'@'+post.author,at:post.created_at,
    })),
    ...pages.map(row=>({
      text:row.excerpt,url:clusterPublicEvidenceUrl(row.source_url),
      label:new URL(row.source_url).hostname,
    })),
  ].filter(item=>item.text && item.url);
  const chinese=sources.find(item=>hasChinese(item.text));
  const themeNames=new Set(['AI／模型训练','爬虫／智能体','动物／社区模因','游戏／虚拟世界','文化／艺术','人物／事件关联说法']);
  const themed=pages.find(row=>clusterNarrativeDigest(row.content_sha256) && row.story?.version===1 &&
    row.story.interaction_status==='UNVERIFIED' && Array.isArray(row.story.themes) &&
    row.story.themes.some(theme=>themeNames.has(theme)));
  const source=chinese || (themed ? {
    label:new URL(themed.source_url).hostname,
    text:themed.excerpt,
    url:clusterPublicEvidenceUrl(themed.source_url),
  } : sources[0]);
  const clipped=chinese?.text.trim().replace(/\s+/g,' ') || '';
  const brief=chinese ? (clipped.length>220 ? clipped.slice(0,219).trimEnd()+'…' : clipped)
    : themed ? [...new Set(themed.story.themes.filter(theme=>themeNames.has(theme)))].join('、') : '';
  const postsByUrl=new Map(posts.map(post=>[clusterPublicEvidenceUrl(post.url),post]));
  const interactions=(Array.isArray(origin?.interactions) ? origin.interactions : []).filter(row=>
    row?.status==='API_REPORTED_STRUCTURAL_RELATION' && ['REPLY','QUOTE'].includes(row.type) &&
    postsByUrl.has(clusterPublicEvidenceUrl(row.from)) && postsByUrl.has(clusterPublicEvidenceUrl(row.to)));
  const relevant=interactions.find(row=>/^elonmusk$/i.test(row.author) || /^elonmusk$/i.test(row.target_author)) || interactions[0];
  let interaction='';
  if (relevant) {
    const from=postsByUrl.get(clusterPublicEvidenceUrl(relevant.from));
    const to=postsByUrl.get(clusterPublicEvidenceUrl(relevant.to));
    interaction='<p class="cluster-story-source">'+clusterSourceLink(clusterPublicEvidenceUrl(from.url),
      '@'+from.author+' '+(relevant.type==='QUOTE'?'引用':'回复')+' @'+to.author)+'</p>';
  }
  const recognition=origin?.recognition;
  const claim=recognition?.mint===report.mint ? recognition : null;
  const claimPost=postsByUrl.get(clusterPublicEvidenceUrl(claim?.source_url));
  const confirmed=claim?.status==='EXACT_CA_CLAIM_VERIFIED' && claim.basis==='CHAIN_LINKED_POST_AUTHOR_EXPLICIT_EXACT_MINT_CLAIM' &&
    claimPost?.relation==='LINKED_BY_CREATOR_METADATA' && claimPost.exact_ca_mentioned===true &&
    claimPost.author===claim.author && typeof claim.author_id==='string' && claim.author_id!=='' &&
    claimPost.author_id===claim.author_id && claimPost.response_sha256===claim.post_response_sha256 &&
    clusterNarrativeDigest(claim.metadata_response_sha256) && claim.metadata_response_sha256===creator?.response_sha256;
  let profileHandle=null;
  try {
    const link=new URL(creator?.links?.twitter);
    if (link.protocol==='https:' && !link.username && !link.password && !link.port && !link.search && !link.hash &&
        ['x.com','www.x.com','twitter.com','www.twitter.com'].includes(link.hostname) &&
        /^\/[A-Za-z0-9_]{1,30}\/?$/.test(link.pathname) &&
        claim?.profile_url===creator.links.twitter) profileHandle=link.pathname.split('/')[1].toLowerCase();
  } catch (_) { /* metadata does not bind an eligible profile */ }
  const associated=claim?.status==='LINKED_PROFILE_EXACT_CA_STATEMENT' &&
    claim.basis==='CHAIN_LINKED_PROFILE_AUTHOR_EXPLICIT_EXACT_MINT_STATEMENT_NOT_INDEPENDENT_OFFICIAL_IDENTITY' &&
    profileHandle && claimPost?.author?.toLowerCase()===profileHandle &&
    ['LINKED_BY_CREATOR_DESCRIPTION','LINKED_BY_MARKET_SOCIAL','LINKED_BY_READ_PAGE'].includes(claimPost.relation) &&
    claimPost.exact_ca_mentioned===true && claimPost.author===claim.author &&
    typeof claim.author_id==='string' && claim.author_id!=='' && claimPost.author_id===claim.author_id &&
    claimPost.response_sha256===claim.post_response_sha256 && clusterNarrativeDigest(claim.metadata_response_sha256) &&
    claim.metadata_response_sha256===creator?.response_sha256;
  const published=clusterKnownTime(source?.at);
  const translatable=!chinese && typeof offerLocalTranslation==='function' && source?.text;
  if (translatable) offerLocalTranslation(source.text);
  const headline=translatable
    ? '<p id="cluster-story-translation"'+(brief ? '' : ' hidden')+'>'+esc(brief)+'</p>'
      + '<p id="cluster-story-translation-label" class="cluster-story-source" hidden>浏览器本机翻译 · 原文见来源</p>'
    : brief ? '<p>'+esc(brief)+'</p>' : '';
  const story=headline+
    (source ? '<div class="cluster-story-source">'+clusterSourceLink(source.url,source.label)+
      (published ? ' <span>'+esc(published)+'</span>' : '')+'</div>' : '')+
    interaction;
  return (story ? '<div>'+story+'</div>' : '')+
    '<p class="cluster-story-claim"><strong>CA 认领</strong> <span>'+(confirmed ? '已核实' :
      associated ? '关联账号明确声明（独立官方身份未核实）' : '未核实')+'</span>'+
    (confirmed || associated ? ' '+clusterSourceLink(clusterPublicEvidenceUrl(claim.source_url),confirmed?'认领原帖':'声明原帖') : '')+'</p>';
}

function writeClusterStoryTranslation(headline, translated) {
  if (!headline || typeof translated!=='string') return false;
  const brief=translated.trim().replace(/\s+/g,' ');
  if (!/\p{Script=Han}/u.test(brief)) return false;
  headline.textContent=(brief.length>220 ? brief.slice(0,219).trimEnd()+'…' : brief);
  headline.setAttribute('title','浏览器本地翻译，原文见来源');
  headline.hidden=false;
  const label=$('cluster-story-translation-label');
  if (label) label.hidden=false;
  return true;
}

async function translateClusterStory(report, text) {
  const detection=globalThis.LanguageDetector, translation=globalThis.Translator;
  const headline=$('cluster-story-translation');
  if (!detection || !translation || !headline) return;
  const active=()=>clusterVisibleReport===report && $('cluster-story-translation')===headline;
  let detector, translator;
  try {
    if (await detection.availability()!=='available' || !active()) return;
    detector=await detection.create();
    if (!active()) return;
    const [result]=await detector.detect(text);
    if (!result || !(result.confidence>=0.8) || typeof result.detectedLanguage!=='string' ||
        !/^[a-zA-Z]{2,3}(?:-[a-zA-Z]{2,8})?$/.test(result.detectedLanguage) ||
        /^zh(?:-|$)/i.test(result.detectedLanguage) || !active()) return;
    const options={sourceLanguage:result.detectedLanguage,targetLanguage:'zh'};
    if (await translation.availability(options)!=='available' || !active()) return;
    translator=await translation.create(options);
    if (!active()) return;
    const translated=await translator.translate(text);
    if (active()) writeClusterStoryTranslation(headline,translated);
  } catch (_) {
    // Keep the original source and any existing Chinese summary.
  } finally {
    try { detector?.destroy?.(); } catch (_) {}
    try { translator?.destroy?.(); } catch (_) {}
  }
}

function narrativeProjectUrl(report,value,launchPage=false) {
  const safe=clusterPublicEvidenceUrl(value);
  if (!safe) return '';
  const url=new URL(safe);
  const pump=['pump.fun','www.pump.fun'].includes(url.hostname);
  if (pump && report.launch_identity?.pump?.status!=='VERIFIED_CHAIN_STATE') return '';
  if ((pump || launchPage) && !url.pathname.split('/').includes(report.mint)) return '';
  return safe;
}

function renderNarrativeOrigin(report) {
  const origin=report.narrative?.origin;
  if (origin?.version!==1) return '';
  const creator=origin.creator_metadata;
  const description=typeof creator?.description==='string' && clusterNarrativeDigest(creator.response_sha256)
    ? creator.description.trim() : '';
  const linkLabels={website:'项目网站',twitter:'社交账号',telegram:'社群',createdOn:'发行页面'};
  const links=Object.entries(creator?.links||{}).filter(([key])=>Object.hasOwn(linkLabels,key))
    .map(([key,url])=>clusterSourceLink(narrativeProjectUrl(report,url,key==='createdOn'),linkLabels[key])).filter(Boolean).join(' ');
  const posts=clusterNarrativePosts(origin).map(post=>{
    const when=clusterKnownTime(post.created_at);
    const source=clusterSourceLink(clusterPublicEvidenceUrl(post.url),'@'+post.author);
    return '<article class="cluster-card"><p class="cluster-story-source">'+source+
      (when ? ' <span>'+esc(when)+'</span>' : '')+'</p><p>'+esc(post.text)+'</p></article>';
  }).join('');
  return (description ? '<p>'+esc(description)+'</p>' : '')+
    (links ? '<div class="narrative-links">'+links+'</div>' : '')+posts;
}

function renderNarrativeSources(report,links) {
  const pages=clusterNarrativePages(report);
  const knownPosts=new Set(clusterNarrativePosts(report.narrative?.origin).map(row=>row.url));
  const referencedPosts=new Map();
  const cards=pages.map(row=>{
    const url=clusterPublicEvidenceUrl(row.source_url);
    const title=typeof row.title==='string' ? row.title.trim() : '';
    const mentioned=clusterNarrativeDigest(row.content_sha256) && Array.isArray(row.story?.post_links)
      ? row.story.post_links : [];
    for (const link of mentioned) {
      const post=clusterNarrativePostIdentity(link);
      if (post && !knownPosts.has(post.url)) referencedPosts.set(post.url,post.handle);
    }
    return '<article class="cluster-card"><p>'+clusterSourceLink(url,title || new URL(url).hostname)+
      '</p><p>'+esc(row.excerpt)+'</p></article>';
  }).join('');
  const related=[...referencedPosts].map(([url,handle])=>clusterSourceLink(url,'@'+handle+' 原帖')).join(' ');
  return cards+(links || related ? '<div class="narrative-links">'+[links,related].filter(Boolean).join(' ')+'</div>' : '');
}

function renderPumpLpSupply(report) {
  const r=report.pool_vaults, lp=r?.lp_supply_evidence, market=report.market, pair=market?.main_pair;
  const target=r?.target, quote=r?.quote;
  if (!lp || r.protocol!=='PUMPSWAP' || r.pool_program!=='pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA' ||
      r.status!=='VAULT_BALANCE_SNAPSHOT' || r.mint!==report.mint || market?.mint!==report.mint ||
      market.status!=='OK' || market.source!=='DEXSCREENER_API' || r.pool_address!==pair?.pair_address ||
      !target || !quote || target.mint!==report.mint || target.mint!==pair.base_address ||
      quote.mint!==pair.quote_address || target.vault===quote.vault ||
      target.authority!==(r.vault_authority || r.pool_address) || quote.authority!==(r.vault_authority || r.pool_address) ||
      !Number.isSafeInteger(r.snapshot_slot) || r.snapshot_slot<=0) return '';
  const u64=value=>typeof value==='string' && /^(0|[1-9][0-9]{0,19})$/.test(value) &&
    BigInt(value)<=18446744073709551615n;
  const valid=lp.version===1 && lp.status==='SUPPLY_OBSERVED' &&
    lp.scope==='SAME_FINALIZED_SLOT_SUPPLY_OBSERVATION_NOT_BURN_OR_LOCK' &&
    lp.pool_address===r.pool_address && lp.snapshot_slot===r.snapshot_slot &&
    clusterNarrativeDigest(lp.response_sha256) && lp.response_sha256===r.response_sha256 &&
    /^[a-f0-9]{40}$/.test(lp.layout_reference_blob) &&
    lp.burn_attribution==='UNVERIFIED' && lp.lock_status==='UNVERIFIED' &&
    seriesAddress(lp.lp_mint) && ![r.pool_address,r.target.mint,r.quote.mint,r.target.vault,r.quote.vault].includes(lp.lp_mint) &&
    lp.token_program==='TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb' &&
    u64(lp.pool_counter_raw) && u64(lp.mint_supply_raw) &&
    (BigInt(lp.pool_counter_raw)-BigInt(lp.mint_supply_raw)).toString()===lp.counter_minus_mint_supply_raw;
  if(!valid) return '';
  const decimals=lp.decimals;
  if(!Number.isInteger(decimals) || decimals<0 || decimals>255) return fact('LP 供应量','—',
    '精度未核实 · 原始数量 '+esc(lp.mint_supply_raw)+' · 锁仓与销毁未核实');
  return fact('LP 供应量',esc(formatMoney(frankD2Decimal(lp.mint_supply_raw,decimals),{compact:true,missing:'—'}))+' 枚',
    '锁仓与销毁未核实');
}

function renderMeteoraPoolLock(report) {
  const r=report.pool_vaults, m=report.market, pair=m?.main_pair, e=r?.pool_lock_evidence;
  const program='cpamdpZCGKUy5JxQXB4dcpGPiikHawvSWAd6mEn1sGG';
  const rawVaults=r?.status==='VAULT_BALANCE_SNAPSHOT' && r?.shared_vault_authority===true;
  if (!e || r.protocol!=='METEORA_DAMM_V2' || r.pool_program!==program ||
      (!rawVaults && (r.status!=='INCOMPLETE_EVIDENCE' || r.reason!=='VAULTS_NOT_VERIFIED_FOR_METEORA_DAMM_V2'))) return '';
  const u128=value=>typeof value==='string' && /^(0|[1-9][0-9]{0,38})$/.test(value) && BigInt(value)<(1n<<128n);
  if (e.version!==1 || e.status!=='PERMANENT_LOCK_AGGREGATE_OBSERVED' ||
      e.scope!=='NATIVE_POOL_LIQUIDITY_UNITS_NOT_VAULT_BALANCES_OR_POSITION_RIGHTS' ||
      e.pool_program!==program || e.commitment!=='finalized' ||
      !/^[a-f0-9]{40}$/.test(e.layout_reference_blob) || ![0,1].includes(e.layout_version) ||
      !clusterNarrativeDigest(e.response_sha256) || (rawVaults && e.response_sha256!==r.response_sha256) || m?.status!=='OK' || m?.source!=='DEXSCREENER_API' ||
      r.mint!==report.mint || m.mint!==report.mint || pair?.base_address!==report.mint ||
      r.pool_address!==pair?.pair_address || e.pool_address!==r.pool_address ||
      e.target_mint!==report.mint || e.quote_mint!==pair?.quote_address ||
      ![e.pool_address,e.target_mint,e.quote_mint].every(seriesAddress) ||
      new Set([e.pool_address,e.target_mint,e.quote_mint]).size!==3 ||
      !Number.isSafeInteger(e.snapshot_slot) || e.snapshot_slot<=0 || e.snapshot_slot!==(rawVaults?r.snapshot_slot:r.discovery_slot) ||
      !u128(e.liquidity_raw) || !u128(e.permanent_lock_liquidity_raw) ||
      BigInt(e.permanent_lock_liquidity_raw)>BigInt(e.liquidity_raw)) return '';
  return fact('永久锁仓',esc(formatMoney(e.permanent_lock_liquidity_raw,{compact:true})),
    'Meteora DAMM v2 · 流动性单位');
}

const poolReservePrograms={
  PUMPSWAP:'pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA',
  RAYDIUM_CPMM:'CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C',
  RAYDIUM_AMM_V4:'675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8',
  RAYDIUM_CLMM:'CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK',
  ORCA_WHIRLPOOL:'whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc',
  METEORA_DLMM:'LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo',
  METEORA_DAMM_V2:'cpamdpZCGKUy5JxQXB4dcpGPiikHawvSWAd6mEn1sGG',
};
const solanaTokenPrograms=new Set([
  'TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA',
  'TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb',
]);

function tokenU64(value) {
  const raw=holderRaw(value);
  return raw!==null && raw<=18446744073709551615n ? raw : null;
}

function renderPoolReserveSnapshot(report,pair,tokenSymbol) {
  const pool=report.pool_vaults, target=pool?.target, quote=pool?.quote, authority=pool?.vault_authority;
  if (pool?.version!==1 || pool.status!=='VAULT_BALANCE_SNAPSHOT' ||
      pool.source!=='SOLANA_FINALIZED_RAW_ACCOUNTS' || pool.commitment!=='finalized' ||
      pool.scope!=='RAW_VAULT_BALANCES_AND_DOCUMENTED_RESERVE_MODEL_NOT_MARKET_PRICE' ||
      !Object.hasOwn(poolReservePrograms,pool.protocol) || pool.pool_program!==poolReservePrograms[pool.protocol] ||
      pool.mint!==report.mint || pool.pool_address!==pair.pair_address ||
      target?.mint!==report.mint || quote?.mint!==pair.quote_address ||
      !seriesAddress(authority) || !Number.isSafeInteger(pool.discovery_slot) || pool.discovery_slot<=0 ||
      !Number.isSafeInteger(pool.snapshot_slot) || pool.snapshot_slot<pool.discovery_slot ||
      !clusterNarrativeDigest(pool.response_sha256)) return '';
  const addresses=[pool.pool_address,target.mint,quote.mint,target.vault,quote.vault];
  if (!addresses.every(seriesAddress) || new Set(addresses).size!==addresses.length ||
      (pool.protocol==='METEORA_DAMM_V2' ?
        authority!==METEORA_DAMM_V2_AUTHORITY || pool.shared_vault_authority!==true :
        ['RAYDIUM_CPMM','RAYDIUM_AMM_V4'].includes(pool.protocol)
          ? addresses.includes(authority) : authority!==pool.pool_address) ||
      (report.token_profile?.program_id && target.token_program!==report.token_profile.program_id) ||
      target.decimals!==report.decimals) return '';
  const rawAmounts=[target,quote].map(side=>
    side.authority===authority && solanaTokenPrograms.has(side.token_program) && tokenU64(side.raw)!==null
      ? clusterWalletDecimal(side.raw,side.decimals) : null);
  if (rawAmounts.some(amount=>amount===null)) return '';
  const symbol=(value,mint)=>typeof value==='string' && value.trim() && value.length<=16 ? value.trim() : short(mint);
  const labels=[symbol(tokenSymbol,target.mint),quote.mint===WSOL_MINT ? 'WSOL' : symbol(pair.quote_symbol,quote.mint)];
  const amounts=rawAmounts.map((raw,i)=>formatMoney(raw)+' '+labels[i]);
  return '<div data-pool-reserves>'+fact('链上储备',esc(amounts.join(' / ')),'槽位 '+pool.snapshot_slot)+'</div>';
}

function independentSlotConflict(report,slot) {
  const e=report.independent_balance_check?.independent_account_set;
  return Number.isSafeInteger(slot) && slot>0 && e?.status==='SAME_SLOT_DIFFERENCE' &&
    e.primary_slot===slot && e.secondary_slot===slot;
}

function holderRankSupplyBasis(r) {
  const slot=n=>Number.isSafeInteger(n) && n>0;
  const b=r?.supply_bracket;
  if (slot(r?.snapshot_slot) && r.snapshot_slot===r.supply_slot) return 'SAME_SLOT';
  if (b && b.method==='NO_MINT_AUTHORITY_MONOTONIC_SUPPLY_BRACKET' &&
      slot(r.snapshot_slot) && slot(r.supply_slot) && b.before_slot===r.supply_slot &&
      slot(b.mint_authority_slot) && b.mint_authority_slot<=b.before_slot &&
      slot(b.after_slot) && b.before_slot<r.snapshot_slot && r.snapshot_slot<=b.after_slot) return 'BRACKETED';
  return null;
}

const clusterHolderPageSize=25;
let clusterHolderPage=0;
let clusterHolderView='all';

function clusterRankedOwners(report) {
  const ranks=report.holder_rankings;
  return ranks?.status==='COMPLETE_SNAPSHOT' &&
    (ranks.source!=='ALCHEMY_FINALIZED_GET_TOKEN_HOLDERS_AT_SLOT' || ranks.snapshot_slot===ranks.supply_slot) &&
    holderRankSupplyBasis(ranks)!==null &&
    !independentSlotConflict(report,ranks.snapshot_slot) && Array.isArray(ranks.owners) && ranks.owners.length
    ? ranks.owners : null;
}

function holderRaw(value) {
  return typeof value==='string' && /^\d{1,40}$/.test(value) ? BigInt(value) : null;
}

function holderEvidenceConflict(report,slot) {
  return independentSlotConflict(report,slot) || report.coverage?.gaps?.some?.(gap=>
    ['TOP_ACCOUNT_CONTEXT_CONFLICT','POOL_HOLDER_SAME_SLOT_CONTRADICTION'].includes(gap));
}

function holderSnapshotConflict(report,slot) {
  return holderEvidenceConflict(report,slot) || (report.coverage?.gaps?.includes?.('SUPPLY_UNAVAILABLE') && !clusterHasSeparateSupply(report));
}

function clusterHolderSnapshotMatches(report,rows) {
  const ranks=report.holder_rankings;
  const acceptedSources=['SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS','ALCHEMY_FINALIZED_GET_TOKEN_HOLDERS_AT_SLOT'];
  if (!rows || !acceptedSources.includes(ranks?.source) || !seriesAddress(report.mint) ||
      ranks.mint!==report.mint || ranks.top20_reconciled===false || ranks.nonzero_owner_count!==rows.length ||
      !clusterNarrativeDigest(ranks.response_sha256) || holderSnapshotConflict(report,ranks.snapshot_slot)) return false;
  const supply=tokenU64(ranks.supply_raw);
  return supply>0n && supply===tokenU64(ranks.total_raw) && (supply===tokenU64(report.supply_raw) || clusterHasSeparateSupply(report));
}

function clusterVerifiedHolderCount(report) {
  const rows=clusterRankedOwners(report);
  if (!clusterHolderSnapshotMatches(report,rows)) return null;
  const supply=tokenU64(report.holder_rankings.supply_raw);
  let total=0n;
  const owners=new Set();
  for (const row of rows) {
    const raw=tokenU64(row?.raw);
    if (!(raw>0n) || !seriesAddress(row?.owner) || owners.has(row.owner)) return null;
    owners.add(row.owner);
    total+=raw;
  }
  return total===supply ? owners.size : null;
}

function clusterQuantityRankedOwners(report) {
  const ranks=report.holder_rankings, rows=ranks?.owners;
  // Older archives can prove the account enumeration but omit the mint
  // authority slot needed to use their supply bracket as a denominator.
  const quantityOnly=ranks?.status==='INCOMPLETE_EVIDENCE' &&
    ['SUPPLY_UNAVAILABLE','SUPPLY_SUM_MISMATCH','SNAPSHOT_SLOT_UNRECONCILED','MINT_SUPPLY_SAME_SLOT_CONFLICT'].includes(ranks.reason);
  const legacy=ranks?.status==='COMPLETE_SNAPSHOT' && holderRankSupplyBasis(ranks)===null &&
    ranks.source==='SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS' && ranks.decimals===report.decimals;
  if (!(quantityOnly || legacy) ||
      !['SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS','ALCHEMY_FINALIZED_GET_TOKEN_HOLDERS_AT_SLOT'].includes(ranks.source) || !seriesAddress(report.mint) || ranks.mint!==report.mint ||
      !Number.isSafeInteger(ranks.snapshot_slot) || ranks.snapshot_slot<=0 ||
      !clusterNarrativeDigest(ranks.response_sha256) || ranks.top20_reconciled===false ||
      holderEvidenceConflict(report,ranks.snapshot_slot) ||
      !Array.isArray(rows) || !rows.length || rows.length!==ranks.nonzero_owner_count) return null;
  let total=0n;
  const seen=new Set();
  for (const row of rows) {
    const raw=tokenU64(row?.raw);
    if (!(raw>0n) || !seriesAddress(row?.owner) || seen.has(row.owner)) return null;
    seen.add(row.owner);
    total+=raw;
  }
  return total===tokenU64(ranks.total_raw) ? rows : null;
}

function sampleSupplyKnown(report) {
  const slots=report.coverage?.snapshot_slots;
  const slot=slots?.account_batches?.[0];
  const supply=tokenU64(report.supply_raw);
  if (!Number.isSafeInteger(slot) || slot<=0 || slot!==slots.supply ||
      !(supply>0n) || holderSnapshotConflict(report,slot)) return false;
  let total=0n;
  for (const row of sampleAccountRows(report)) {
    const raw=tokenU64(row.raw);
    if (raw===null) return false;
    total+=raw;
  }
  return total<=supply;
}

function sampleAccountRows(report) {
  const accounts=new Map();
  for (const row of Array.isArray(report.holders) ? report.holders : []) {
    if (!row) continue;
    const key=seriesAddress(row.token_account) ? row.token_account : row;
    if (!accounts.has(key)) accounts.set(key,row);
    else {
      const previous=accounts.get(key);
      if (previous && (previous.owner!==row.owner || previous.raw!==row.raw)) accounts.set(key,null);
    }
  }
  return [...accounts.values()].filter(Boolean);
}

function sampleWalletBalances(report,partial=clusterQuantityRankedOwners(report)) {
  const balances=new Map();
  for (const row of sampleAccountRows(report)) {
    const raw=tokenU64(row.raw);
    if (raw===null || !seriesAddress(row.owner) || !seriesAddress(row.token_account)) continue;
    balances.set(row.owner,(balances.get(row.owner) ?? 0n)+raw);
  }
  // A mint enumeration can cover accounts outside the Top20. Never add the two snapshots.
  for (const row of partial || []) balances.set(row.owner,tokenU64(row.raw));
  return balances;
}

function holderShare(raw,supply) {
  const scale=10n**48n;
  const share=raw*100n*scale/supply;
  const fraction=(share%scale).toString().padStart(48,'0').replace(/0+$/,'').padEnd(4,'0');
  return (share/scale)+'.'+fraction;
}

function clusterHolderSummary(rows,supply,notes) {
  const top=rows.slice(0,10);
  const total=top.reduce((sum,{raw})=>sum+raw,0n);
  return top.length && total<=supply ? {
    rows:top.map(({holder,raw})=>({...holder,raw:String(raw),supply_pct:holderShare(raw,supply)})),
    share:holderShare(total,supply),
    basis:notes.join(' · '),
  } : null;
}

function clusterHolderQuantitySummary(rows,decimals,notes,title) {
  if (!rows.length || !Number.isInteger(decimals) || decimals<0 || decimals>255) return null;
  return {quantityOnly:true,title,decimals,basis:[...notes,'供应量未核实'].join(' · '),
    rows:rows.slice(0,10).map(({holder,raw})=>({...holder,raw:String(raw),supply_pct:null}))};
}

function sortHolderBalances(balances) {
  return [...balances.values()].sort((a,b)=>
    a.raw===b.raw ? (a.holder.owner<b.holder.owner ? -1 : 1) : a.raw>b.raw ? -1 : 1);
}

const poolHolderRoles=new Set(['LP','AMM_POOL','PROTOCOL_VAULT']);
const ordinaryHolderRoles=new Set(['ORDINARY','EOA','DEV','CREATOR','TREASURY']);
const specialHolderRoles=new Set(['LP','AMM_POOL','PROTOCOL_VAULT','ESCROW','VESTING','LOCK','BURN','SELF_OWNED_TOKEN_ACCOUNT',
  'CEX','BRIDGE','ROUTER','PUBLIC_INFRA','PUBLIC_PROGRAM','MARKET_MAKER']);

function clusterOrdinaryTopHolders(report,ranked,mayhem,supply) {
  const ranks=report.holder_rankings;
  const proof=ranks.role_sufficient_top10;
  const metric='GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT';
  const prefix=proof?.prefix?.[metric];
  const observedShare=proof?.metrics?.[metric];
  if (proof?.method!=='TOP10_PREFIX_ROLE_SUFFICIENT_SAME_ENUMERATION' || prefix?.blocker!==null ||
      !Number.isSafeInteger(prefix.owners_scanned) || prefix.owners_scanned<1 || prefix.owners_scanned>ranked.length ||
      !Array.isArray(prefix.excluded_owners) || typeof observedShare!=='string' || !/^\d{1,3}\.\d{4,48}$/.test(observedShare) ||
      !Number.isInteger(report.decimals) || report.decimals<0 || report.decimals>255 || ranks.decimals!==report.decimals ||
      !clusterHolderSnapshotMatches(report,ranked)) return null;
  const pools=new Set(Array.isArray(ranks.verified_pool_authorities) ? ranks.verified_pool_authorities : []);
  const excluded=[], rows=[];
  for (const holder of ranked.slice(0,prefix.owners_scanned)) {
    if (rows.length===10) return null;
    if (globalPoolVaults.has(holder.owner) || mayhem.has(holder.owner) || pools.has(holder.owner) || specialHolderRoles.has(holder.role)) excluded.push(holder.owner);
    else if (ordinaryHolderRoles.has(holder.role)) rows.push({holder,raw:tokenU64(holder.raw)});
    else return null;
  }
  if ((rows.length<10 && prefix.owners_scanned!==ranked.length) ||
      excluded.length!==prefix.excluded_owners.length ||
      excluded.some((owner,index)=>owner!==prefix.excluded_owners[index])) return null;
  const reported=BigInt(observedShare.replace('.',''));
  const total=rows.reduce((sum,{raw})=>sum+raw,0n);
  const precision=observedShare.split('.')[1].length;
  if (precision===4) {
    // Older evidence stores the rounded four-place share.
    const delta=reported*supply-total*1000000n;
    if (delta*2n>supply || delta*2n< -supply) return null;
  } else if (observedShare!==holderShare(total,supply)) return null;
  return rows.length ? clusterHolderSummary(rows,supply,['普通钱包','排除已识别特殊地址']) :
    {rows:[],share:'0',basis:'无普通钱包 · 已排除特殊地址'};
}

// Some historical LP tags described just one token account. Only use the
// separately reconciled snapshot when its partition and net ranking agree.
function legacyVaultTopHolders(report,ranked,mayhem,supply) {
  const ranks=report.holder_rankings, check=ranks.raw_balance_check;
  const audit=report.special_address_roles?.rankings, coverage=audit?.role_coverage;
  const net=audit?.metrics?.known_ex_lp;
  if (ranks.normalization_complete!==false || ranks.metrics?.GLOBAL_EX_LP_OWNER_TOP10_PCT!=='UNRESOLVED' ||
      ranks.role_sufficient_top10 || ranks.verified_pool_authorities?.length ||
      check?.status!=='RECONCILED_NONZERO_BALANCE_MASS' || check.full_positive_mass_reconciled!==true ||
      !clusterNarrativeDigest(check.response_sha256) || !clusterNarrativeDigest(ranks.response_sha256) ||
      check.enumeration_slot!==ranks.snapshot_slot || check.enumeration_response_sha256!==ranks.response_sha256 ||
      check.mint!==report.mint || ranks.mint!==report.mint || holderRaw(check.mint_supply_raw)!==supply ||
      !Number.isSafeInteger(check.snapshot_slot) || check.snapshot_slot<1 || holderSnapshotConflict(report,check.snapshot_slot) ||
      audit?.mint!==report.mint || audit.holder_mass_verified!==true || audit.conflicts?.length!==0 ||
      coverage?.status!=='EXACT_OBSERVED_ROLE_PARTITION' || coverage.attribution_claim_raw!=='0' ||
      [audit,coverage].some(r=>r.holder_snapshot_slot!==check.snapshot_slot || r.holder_response_sha256!==check.response_sha256) ||
      net?.status!=='EXACT_KNOWN_EXCLUSION_ARITHMETIC' || !Array.isArray(net.owners) ||
      !Array.isArray(coverage.owners) || coverage.owners.length!==ranked.length || holderRaw(coverage.observed_raw)!==supply)
    return null;
  const groups=new Map(coverage.owners.map(row=>[row?.owner,row]));
  const rows=[];
  let deducted=0n,mixed=false;
  for (const holder of ranked) {
    const group=groups.get(holder.owner);
    if (!group || group.raw!==holder.raw || mayhem.has(holder.owner)) return null;
    const vault=holderRaw(group.chain_role_raw),raw=holderRaw(group.unknown_role_raw);
    if (vault===null || raw===null || vault+raw!==holderRaw(group.raw) ||
        (vault && (group.chain_roles?.length!==1 || group.chain_roles[0]!=='PROTOCOL_VAULT'))) return null;
    if (holder.role==='LP' && group.mixed_evidence===true && vault && raw) mixed=true;
    else if (raw && (poolHolderRoles.has(holder.role) || globalPoolVaults.has(holder.owner))) return null;
    deducted+=vault;
    if (raw) rows.push({holder:vault ? {...holder,role:'UNKNOWN'} : holder,raw});
  }
  if (!mixed || deducted!==holderRaw(coverage.chain_role_raw) || deducted!==holderRaw(net.deducted_raw) ||
      supply-deducted!==holderRaw(net.remaining_raw) || rows.length!==net.owners.length) return null;
  const sorted=sortHolderBalances(rows);
  if (sorted.some(({holder,raw},i)=>holder.owner!==net.owners[i]?.owner || raw!==holderRaw(net.owners[i].raw)) ||
      sorted.slice(0,10).reduce((sum,row)=>sum+row.raw,0n)!==holderRaw(net.top10_raw)) return null;
  return clusterHolderSummary(sorted,supply,['按账户排除已核实金库']);
}

// Some older samples contain a validated target vault, but predate the
// AMM_POOL role. Match its own token account, never all balances belonging
// to that authority and never the amount from a later pool snapshot.
function selectedSampleVault(report,row) {
  const pool=report.pool_vaults, proof=report.pool_holder_roles;
  if (!pool || !proof || proof.status==='SAME_SLOT_CONTRADICTION' ||
      pool.status!=='VAULT_BALANCE_SNAPSHOT' || pool.source!=='SOLANA_FINALIZED_RAW_ACCOUNTS' ||
      pool.commitment!=='finalized' || !Object.hasOwn(poolReservePrograms,pool.protocol) ||
      pool.pool_program!==poolReservePrograms[pool.protocol] || proof.pool_program!==pool.pool_program ||
      !seriesAddress(report.mint) || report.mint!==proof.mint || report.mint!==pool.mint ||
      !clusterNarrativeDigest(pool.response_sha256) || pool.response_sha256!==proof.pool_response_sha256 ||
      !Number.isSafeInteger(pool.snapshot_slot) || pool.snapshot_slot<=0 || proof.pool_slot!==pool.snapshot_slot ||
      proof.role!=='SELECTED_POOL_TARGET_TOKEN_VAULT' || proof.role_basis!=='PROGRAM_DISCRIMINATOR_STORED_VAULT_AND_TOKEN_AUTHORITY' ||
      !seriesAddress(pool.pool_address) || proof.pool_address!==pool.pool_address) return false;
  return pool.target?.mint===report.mint && seriesAddress(row?.owner) && seriesAddress(row.token_account) &&
    row.owner===pool.vault_authority && row.owner===pool.target.authority && row.owner===proof.authority &&
    row.token_account===pool.target.vault && row.token_account===proof.vault_address;
}

function clusterTopHolders(report) {
  const ranks=report.holder_rankings || {};
  if (holderEvidenceConflict(report,ranks.snapshot_slot)) return null;
  const supply=holderRaw(report.supply_raw);
  const supplyUnavailable=report.coverage?.gaps?.includes?.('SUPPLY_UNAVAILABLE') && !clusterHasSeparateSupply(report);
  const ranked=clusterRankedOwners(report);
  const quantityRanked=ranked ? null : clusterQuantityRankedOwners(report);
  const quantityOnly=Boolean(quantityRanked) || !sampleSupplyKnown(report);
  const sample=quantityRanked || sampleAccountRows(report);
  const mayhem=new Set([PUMP_MAYHEM_VAULT]);
  for (const rows of [sample,ranked || []]) {
    for (const row of rows) if (seriesAddress(row?.owner) && isMayhemVault(row)) mayhem.add(row.owner);
  }
  if (ranked && !supplyUnavailable) {
    const supply=holderRaw(ranks.supply_raw);
    if (supply>0n) {
      const excluded=ranks.verified_pool_authorities;
      const poolAdjusted=Array.isArray(excluded) && excluded.length>0 && excluded.every(seriesAddress) &&
        /^\d+(?:\.\d+)?$/.test(ranks.metrics?.GLOBAL_EX_VERIFIED_POOLS_OWNER_TOP10_PCT || '');
      const pools=new Set(poolAdjusted ? excluded : []);
      const seen=new Set(), eligible=[];
      let total=0n, previousRaw=supply, excludesMayhem=false, excludesPool=false;
      let previousOwner='', tiedOwnersOrdered=true;
      for (const holder of ranked) {
        const raw=holderRaw(holder?.raw);
        if (!seriesAddress(holder?.owner) || !(raw>0n) || raw>previousRaw || seen.has(holder.owner)) break;
        if (raw===previousRaw && holder.owner<previousOwner) tiedOwnersOrdered=false;
        seen.add(holder.owner);
        total+=raw;
        previousRaw=raw;
        previousOwner=holder.owner;
        if (mayhem.has(holder.owner)) excludesMayhem=true;
        else if (globalPoolVaults.has(holder.owner) || pools.has(holder.owner) || poolHolderRoles.has(holder.role)) excludesPool=true;
        else if (!specialHolderRoles.has(holder.role) && eligible.length<10) eligible.push({holder,raw});
      }
      if (seen.size===ranked.length && total===supply) {
        const ordinary=tiedOwnersOrdered ? clusterOrdinaryTopHolders(report,ranked,mayhem,supply) : null;
        if (ordinary) return ordinary;
        const adjusted=legacyVaultTopHolders(report,ranked,mayhem,supply);
        if (adjusted) return adjusted;
        const notes=[excludesPool ? '排除已核实池' : '按钱包余额'];
        if (excludesMayhem) notes.push('排除 Mayhem 金库');
        return clusterHolderSummary(eligible,supply,notes);
      }
    }
  }
  const knownPools=new Set(quantityRanked && Array.isArray(ranks.verified_pool_authorities) ? ranks.verified_pool_authorities : []);
  const isPool=row=>globalPoolVaults.has(row?.owner) || poolHolderRoles.has(row?.role) || knownPools.has(row?.owner) ||
    (!quantityRanked && selectedSampleVault(report,row));
  const balances=new Map();
  for (const holder of sample) {
    if (!seriesAddress(holder?.owner) || mayhem.has(holder.owner) || isPool(holder) || holder.role==='SELF_OWNED_TOKEN_ACCOUNT') continue;
    const raw=quantityOnly ? tokenU64(holder.raw) : holderRaw(holder.raw);
    if (raw===null) return null;
    if (raw>0n) {
      const prior=balances.get(holder.owner);
      balances.set(holder.owner,{holder:prior?.holder || holder,raw:(prior?.raw || 0n)+raw});
    }
  }
  const notes=['已读样本'];
  if (sample.some(row=>isPool(row) && holderRaw(row.raw)>0n)) notes.push('排除已识别池');
  if (sample.some(row=>mayhem.has(row?.owner) && holderRaw(row.raw)>0n)) notes.push('排除 Mayhem 金库');
  const rows=sortHolderBalances(balances);
  return quantityOnly ? clusterHolderQuantitySummary(rows,report.decimals,notes,'前十持仓（钱包样本）') :
    clusterHolderSummary(rows,supply,notes);
}

function clusterPoolSampleTopHolders(report) {
  const ranks=report.holder_rankings;
  const supply=tokenU64(report.supply_raw);
  if (holderEvidenceConflict(report,ranks?.snapshot_slot)) return null;
  const quantityRanked=clusterQuantityRankedOwners(report);
  const quantityOnly=Boolean(quantityRanked) || !sampleSupplyKnown(report);
  const sample=quantityRanked || sampleAccountRows(report);
  const authorities=(quantityRanked || clusterRankedOwners(report)) && ranks.mint===report.mint &&
    Array.isArray(ranks.verified_pool_authorities)
    ? ranks.verified_pool_authorities : [];
  const pools=new Set(authorities), balances=new Map();
  let total=0n;
  for (const row of sample) {
    const raw=tokenU64(row?.raw);
    if (raw===null || !seriesAddress(row?.owner)) return null;
    if (raw===0n) continue;
    const mayhem=row.owner===PUMP_MAYHEM_VAULT ||
      (row.role==='PUMP_MAYHEM_VAULT' && row.role_source==='PUMP_MAYHEM_SOL_VAULT_PDA');
    const curve=row.role==='PROTOCOL_VAULT' && row.role_source==='PUMP_BONDING_CURVE_PDA_VERIFIED';
    const pool=(pools.has(row.owner) && ['LP','AMM_POOL','PROTOCOL_VAULT'].includes(row.role)) ||
      (!quantityRanked && selectedSampleVault(report,row));
    const poolLabel=globalPoolVaults.has(row.owner) ? globalPoolVaults.get(row.owner) : mayhem ? 'Mayhem 金库' : curve ? 'Pump 曲线金库' : pool ? '交易池' : '';
    if (!poolLabel) return null;
    const prior=balances.get(row.owner);
    balances.set(row.owner,{holder:{...row,poolLabel},raw:(prior?.raw || 0n)+raw});
    total+=raw;
  }
  if (!quantityOnly && total>supply) return null;
  const notes=['已读样本'];
  if (ranks?.source_error==='RATE_LIMITED') notes.push('全量限流');
  const rows=sortHolderBalances(balances);
  const top=quantityOnly ? clusterHolderQuantitySummary(rows,report.decimals,notes,'前十持仓（含金库）') :
    clusterHolderSummary(rows,supply,notes);
  return top ? {...top,poolSample:true,title:'前十持仓（含金库）',decimals:report.decimals} : null;
}

function clusterLargestAccountSample(report) {
  const sample=report.largest_account_sample, ranks=report.holder_rankings;
  if (holderEvidenceConflict(report,ranks?.snapshot_slot) || sample?.source!=='SOLANA_FINALIZED_GET_TOKEN_LARGEST_ACCOUNTS' ||
      !seriesAddress(report.mint) || sample.mint!==report.mint || !Number.isSafeInteger(sample.slot) || sample.slot<=0 ||
      !Number.isInteger(sample.decimals) || sample.decimals<0 || sample.decimals>255 ||
      !Array.isArray(sample.accounts)) return null;
  const seen=new Set(), rows=[];
  for (const row of sample.accounts) {
    const raw=tokenU64(row?.raw);
    if (!seriesAddress(row?.token_account) || seen.has(row.token_account) || raw===null) return null;
    seen.add(row.token_account);
    if (raw>0n) rows.push({token_account:row.token_account,raw});
  }
  if (!rows.length) return null;
  rows.sort((a,b)=>a.raw===b.raw ? a.token_account.localeCompare(b.token_account) : a.raw>b.raw ? -1 : 1);
  return {accountSample:true,title:'前十持仓（代币账户）',decimals:sample.decimals,
    basis:ranks?.source_error==='RATE_LIMITED' ? '已读样本 · 全量限流' : '已读样本',
    rows:rows.map(row=>({...row,raw:String(row.raw)}))};
}

function clusterVisibleTopHolders(report,accounts) {
  const top=clusterTopHolders(report) || clusterPoolSampleTopHolders(report);
  if (top) return top;
  const sample=accounts===undefined ? clusterLargestAccountSample(report) : accounts;
  return sample ? {...sample,rows:sample.rows.slice(0,10)} : null;
}

function holderLargestAccountsFailure(report) {
  const error=report.coverage?.largest_accounts_source_error;
  if (error==='RATE_LIMITED') return '来源限流';
  if (error==='SOURCE_UNAVAILABLE') return '持仓读取失败';
  return '';
}

function holderTopUnavailableNote(report) {
  const ranks=report.holder_rankings;
  if (holderEvidenceConflict(report,ranks?.snapshot_slot)) return '持仓数据冲突';
  return holderLargestAccountsFailure(report) || (ranks?.source_error==='RATE_LIMITED' ? '全量限流' : '');
}

function renderClusterHolders(report,price=clusterHolderUsdPrice(report)) {
  const body=$('cluster-holders');
  const title=$('cluster-holder-title');
  const ranks=report.holder_rankings;
  const verifiedRanked=clusterRankedOwners(report);
  const quantityRanked=clusterQuantityRankedOwners(report);
  const ranked=verifiedRanked || quantityRanked;
  const sample=sampleAccountRows(report);
  const byOwner=new Map(), resolvedAccounts=new Set();
  let hasWalletRows=Boolean(ranked);
  for (const row of sample) {
    if (!byOwner.has(row.owner)) byOwner.set(row.owner,row);
    if (seriesAddress(row.owner) && tokenU64(row.raw)>0n) {
      hasWalletRows=true;
      if (seriesAddress(row.token_account)) resolvedAccounts.add(row.token_account);
    }
  }
  const largestAccounts=clusterLargestAccountSample(report);
  const uncoveredAccounts=hasWalletRows && largestAccounts?.rows.some(row=>!resolvedAccounts.has(row.token_account));
  const checkShortProjection=hasWalletRows && !uncoveredAccounts && largestAccounts?.rows.length>=10;
  const projection=clusterHolderView==='top' || checkShortProjection
    ? clusterVisibleTopHolders(report,largestAccounts) : null;
  const top=clusterHolderView==='top' ? projection : null;
  const switchAccounts=uncoveredAccounts ||
    (checkShortProjection && (!projection || projection.accountSample || projection.rows.length<10));
  const unavailableShare=top?.quantityOnly || Boolean(quantityRanked) || holderSnapshotConflict(report,ranks?.snapshot_slot) ||
    (!verifiedRanked && !sampleSupplyKnown(report));
  const accountView=clusterHolderView==='accounts' && switchAccounts;
  const accounts=top?.accountSample ? top : accountView || (!top && !hasWalletRows) ? largestAccounts : null;
  const holders=top?.rows || accounts?.rows || ranked || sample;
  const tools=$('cluster-holder-tools');
  if (tools) {
    tools.hidden=!top && !switchAccounts;
    $('cluster-holder-basis').textContent=top?.basis || accounts?.basis || '';
    $('cluster-holder-all').hidden=!top;
    $('cluster-holder-all').textContent=accounts && !hasWalletRows ? '查看全部代币账户' : '查看全部持有人';
    $('cluster-holder-accounts').hidden=!switchAccounts;
    $('cluster-holder-accounts').textContent=accountView ? '返回持有人' : '查看代币账户样本';
  }
  const addressHeading=$('cluster-holder-panel').querySelector?.('thead th:nth-child(2)');
  if (addressHeading) addressHeading.textContent=accounts ? '代币账户' : '钱包';
  const offset=clusterHolderPage*clusterHolderPageSize;
  const last=Math.min(offset+clusterHolderPageSize,holders.length);
  if (title) title.textContent=top ? top.title || '前十持仓' : accounts ? '代币账户样本' : verifiedRanked ? '持有人' :
    ranks?.source_error==='RATE_LIMITED' ? '持有人样本 · 来源限流' : '持有人样本';
  body.innerHTML=holders.slice(offset,last).map((row,index)=>{
    if (accounts) return '<tr><td>'+esc(offset+index+1)+'</td><td>'+ownerCell(row.token_account)+
      '</td><td>'+esc(clusterHolderAmount(row.raw,accounts.decimals,price))+'</td><td>—</td><td>—</td><td>—</td><td>'+esc(clusterHolderQuantity(row.raw,accounts.decimals))+'</td></tr>';
    const evidence=ranked || top ? byOwner.get(row.owner) : row;
    const acquisition=evidence?.first_acquisition && evidence.first_acquisition.status!=='NOT_SCANNED'
      ? acquisitionCell(evidence) : '—';
    const role=top?.poolSample ? '<span class="role-pill">'+esc(row.poolLabel)+'</span>' :
      !ranked && !top && selectedSampleVault(report,row) ? '<span class="role-pill">交易池金库</span>' :
      holderRole(isMayhemVault(evidence) ? evidence : row.role ? row : evidence || row);
    const amount=clusterHolderAmount(row.raw,report.decimals,price);
    const supply=tokenU64(verifiedRanked ? ranks.supply_raw : report.supply_raw);
    const raw=tokenU64(row.raw);
    const share=!unavailableShare && supply>0n && raw!==null && raw<=supply &&
        typeof row.supply_pct==='string' && /^\d+(?:\.\d+)?$/.test(row.supply_pct) ? holderShare(raw,supply) : null;
    return '<tr><td>'+esc(ranked || top ? offset+index+1 : row.rank ?? offset+index+1)+'</td><td>'+
      clusterHolderAddress(report,row.owner)+'</td><td>'+esc(amount)+'</td><td>'+(share===null ? '—' : clusterMetricValue(share))+'</td><td>'+
      role+'</td><td>'+acquisition+'</td><td>'+esc(clusterHolderQuantity(row.raw,report.decimals))+'</td></tr>';
  }).join('') || '<tr><td colspan="7" class="empty">'+
    esc(top && verifiedRanked && !holders.length ? '排除特殊地址后无可列钱包' : holderLargestAccountsFailure(report) || '暂无持有人数据')+'</td></tr>';
  const pages=$('cluster-holder-pages');
  if (pages) {
    pages.hidden=holders.length<=clusterHolderPageSize;
    $('cluster-holder-range').textContent=holders.length ? (offset+1)+'–'+last+' / '+holders.length : '';
    $('cluster-holder-prev').disabled=clusterHolderPage===0;
    $('cluster-holder-next').disabled=last>=holders.length;
  }
  clusterRefreshDetailActions();
}

function openingCount(group) {
  return Number.isSafeInteger(group?.count) && group.count>=0 ? group.count : null;
}

function openingSample(flow) {
  if (flow?.status!=='PARTIAL' || flow.create?.create_instruction_observed!==true) return [];
  return [flow.buyers,flow.unranked_cutoff_buyers].flatMap(rows=>Array.isArray(rows) ? rows : [])
    .filter(row=>seriesAddress(row?.owner));
}

function openingMetric(snapshot,snipers) {
  const flow=snapshot?.launch_flow;
  const group=flow?.summary || snapshot?.quick_check || {};
  const exact=snipers ? group.snipers : group.first_buyers;
  const count=openingCount(exact);
  const window=flow?.sniper_window;
  let verified=flow?.status==='OK' || (!snipers && flow?.version===2 && flow.status==='PARTIAL' &&
    openingCount(flow.summary?.first_buyers)!==null);
  if (snipers && window) verified=window.status==='OK';
  // Older reports counted only the ranked buyers. When the cutoff falls inside the
  // sniper window, that value proves a lower bound, even on a finished report.
  const lastRankedSlot=flow?.buyers?.at(-1)?.first_slot;
  const legacyCapped=snipers && !window && openingCount(group.first_buyers)>=70 &&
    !(Number.isSafeInteger(flow?.create?.slot) && Number.isSafeInteger(lastRankedSlot) &&
      lastRankedSlot>flow.create.slot+3);
  if (verified && count!==null && !legacyCapped) return {count,exact:true,group:exact};
  const sample=new Set(openingSample(flow).filter(row=>!snipers || row.sniper===true).map(row=>row.owner));
  let observed=sample.size;
  if (legacyCapped && verified && count!==null) observed=Math.max(observed,count);
  if (snipers && window?.status==='PARTIAL' && Number.isSafeInteger(window.verified_count)) {
    observed=Math.max(observed,window.verified_count);
  }
  return {count:observed || null,exact:false};
}

function bestOpeningMetric(current,prior,snipers) {
  const fresh=openingMetric(current,snipers);
  if (!prior || fresh.exact) return {...fresh,snapshot:current};
  const saved=openingMetric(prior,snipers);
  if (saved.exact || (saved.count ?? -1)>(fresh.count ?? -1)) return {...saved,snapshot:prior};
  return {...fresh,snapshot:current};
}

function renderClusterOpeningSummary(quick,flow,identity,contract,topHolders,holderAction,missingTopNote,price,selection) {
  const current={launch_flow:flow,quick_check:quick};
  const buyers=selection?.buyers || openingMetric(current,false);
  const snipers=selection?.snipers || openingMetric(current,true);
  const dev=quick?.dev;
  const pump=identity?.pump;
  const venue=flow?.opening_scope==='POOL', owner=venue ? dev?.creator : pump?.status==='VERIFIED_CHAIN_STATE' ? pump.creator : dev?.creator;
  const hasPct=value=>value!=null && value!=='' && Number.isFinite(Number(value))
    && Number(value)>=0 && Number(value)<=100;
  const group=buyers.exact ? flow?.summary || quick || {} : {};
  const metric=(label,value,note='',action='')=>'<div class="ca-risk-indicator"><dt>'+esc(label)+'</dt><dd>'+
    esc(value ?? '无数据')+'</dd>'+(note?'<small>'+esc(note)+'</small>':'')+action+'</div>';
  const bundles=openingCount(group.bundles);
  const held=row=>hasPct(row?.current_pct) ? '现持有 '+pctText(row.current_pct) : '';
  const topCard=topHolders?.title
    ? '<div class="ca-risk-indicator"><dt>'+esc(topHolders.title)+'</dt><dd>'+
      topHolders.rows.slice(0,2).map(row=>{
        const kind=topHolders.accountSample ? 'account' : topHolders.poolSample ? 'pool' : 'wallet';
        const name=row.poolLabel || short(topHolders.accountSample ? row.token_account : row.owner,5,4);
        const amount=clusterHolderDisplay(row.raw,topHolders.decimals,price);
        const share=topHolders.poolSample && !topHolders.quantityOnly ? ' · '+pctText(row.supply_pct) : '';
        return '<div data-cluster-'+kind+'-holding>'+esc(name+' '+amount+share)+'</div>';
      }).join('')+
      '</dd><small>'+esc(topHolders.basis)+'</small>'+holderAction+'</div>'
    : metric('前十持仓',topHolders ? pctText(topHolders.share) : null,topHolders?.basis || missingTopNote,holderAction);
  const openingCard=(label,item)=>{
    const notes=[];
    if (item.count!==null) {
      if (item.exact) notes.push(held(item.group));
      else notes.push('已核实样本');
      if (selection?.prior && item.snapshot===selection.prior) {
        const when=clusterKnownTime(item.snapshot.observed_at);
        if (when) notes.push('开盘快照 '+when);
      }
    }
    return metric(label,item.count===null ? null : item.count+' 个地址',notes.filter(Boolean).join(' · '));
  };
  const cards=topCard+openingCard(venue?'本池首买':'开盘买家',buyers)+openingCard(venue?'本池狙击':'狙击',snipers)+
    metric('合约检查',contract.headline,contract.note);
  const devDetail=[
    hasPct(dev?.current_pct) ? '持有 '+pctText(dev.current_pct) : '',
    dev?.verified_sell ? '有已核实卖出' : '',
  ].filter(Boolean).join('　');
  const related=(venue ? fact(clusterVenueName(flow),ownerCell(flow.address),flow.reason==='TRADING_POOL_NOT_VERIFIED'?'池与代币未匹配':'') : '')+
    (seriesAddress(owner) ? fact(venue?'建池人':'创建者',ownerCell(owner),esc(devDetail)) : '')+
    (bundles===null ? '' : fact('疑似捆绑',esc(bundles)+' 个钱包'));
  return '<dl class="ca-risk-indicators">'+cards+'</dl>'+
    (related ? '<div class="cluster-metrics ca-risk-related">'+related+'</div>' : '');
}

function renderOpeningBuyerSales(sales,decimals) {
  if (!Array.isArray(sales) || !Number.isInteger(decimals) || decimals<0 || decimals>255) return '—';
  const bySignature=new Map();
  for (const sale of sales) {
    const raw=tokenU64(sale?.token_raw);
    if (!(raw>0n) || !Number.isSafeInteger(sale.slot) || sale.slot<=0 ||
        !/^[1-9A-HJ-NP-Za-km-z]{64,88}$/.test(sale.signature || '')) continue;
    const prior=bySignature.get(sale.signature);
    if (!bySignature.has(sale.signature)) bySignature.set(sale.signature,{signature:sale.signature,raw,slot:sale.slot});
    else if (prior && (prior.raw!==raw || prior.slot!==sale.slot)) bySignature.set(sale.signature,null);
  }
  const verified=[...bySignature.values()].filter(Boolean);
  if (!verified.length) return '—';
  const total=verified.reduce((sum,sale)=>sum+sale.raw,0n);
  const count=verified.length+' 笔';
  const tx=(sale,label)=>clusterSourceLink('https://solscan.io/tx/'+encodeURIComponent(sale.signature),label);
  const links=verified.length===1 ? tx(verified[0],count) :
    '<details class="trade-proof"><summary>'+esc(count)+'</summary><span>'+
    verified.map((sale,i)=>tx(sale,'原交易 '+(i+1))).join(' · ')+'</span></details>';
  return esc(formatMoney(total+'e-'+decimals))+' · '+links;
}

function renderClusterOpening(report,price=clusterHolderUsdPrice(report)) {
  const prior=boundPriorOpening(report);
  const buyers=bestOpeningMetric(report,prior,false);
  const snipers=bestOpeningMetric(report,prior,true);
  const flow=buyers.snapshot.launch_flow, view=buyers.snapshot.quick_check;
  const contract=clusterContractCheck(report.token_profile);
  const top=clusterVisibleTopHolders(report);
  const hasHolders=Boolean(top || clusterRankedOwners(report) || clusterQuantityRankedOwners(report) || report.holders?.length);
  const holderAction=hasHolders ? '<button class="ca-holder-shortcut" type="button" data-cluster-top-holders>查看持仓明细</button>' : '';
  $('cluster-quick-check').innerHTML=renderClusterOpeningSummary(view,flow,report.launch_identity,contract,
    top,holderAction,top ? '' : holderTopUnavailableNote(report),price,{buyers,snipers,prior});
  const rows=Array.isArray(flow?.buyers) ? flow.buyers : [];
  clusterOpeningHeading(flow);
  $('cluster-launch-buyers-details').hidden=!flow || flow.status==='NOT_REQUESTED';
  const panel=$('cluster-quick-check').closest?.('section');
  if (panel) panel.hidden=!$('cluster-quick-check').innerHTML && $('cluster-launch-buyers-details').hidden;
  const states={HOLDING:'持有',ADDED:'当前余额更多',PARTIAL_REDUCED:'当前余额减少',CLEARED:'当前余额为 0'};
  const samples=sampleWalletBalances(report);
  $('cluster-launch-buyers').innerHTML=rows.map(r=>{
    const date=clusterKnownTime(r.first_block_time);
    const tx=r.first_signature ? clusterSourceLink('https://solscan.io/tx/'+encodeURIComponent(r.first_signature),'原交易') : '';
    const sample=samples.get(r.owner);
    const holding=r.current_raw!=null ? formatTokenQuantity(r.current_raw,report.decimals)
      : sample!==undefined ? formatTokenQuantity(String(sample),report.decimals)+'（样本）' : '—';
    return '<tr><td>'+esc(r.rank)+'</td><td>'+ownerCell(r.owner)+'</td><td>'+esc(formatTokenQuantity(r.bought_raw,report.decimals))+
      '</td><td>'+esc(holding)+'</td><td>'+esc(states[r.status] || '未核实')+
      '</td><td class="ca-opening-sale">'+renderOpeningBuyerSales(r.verified_sales,report.decimals)+'</td><td>'+esc(date)+' '+tx+'</td></tr>';
  }).join('') || '<tr><td colspan="7" class="empty">'+(flow?.status==='OK' ? '在已验证的开盘窗口未检出买家' : '未取得可核实的开盘买家')+'</td></tr>';
}

function clusterHolderAddress(report,owner) {
  if (!/^[0-9a-f]{32}$/.test(report.ca_job_id || '') || !seriesAddress(owner)) return ownerCell(owner);
  return '<span class="owner-cell"><button class="cluster-holder-address" type="button" data-cluster-owner="'+esc(owner)+
    '" aria-label="查询钱包明细 '+esc(owner)+'">'+esc(short(owner,8,6))+'</button>'+copyButton(owner,'复制')+'</span>';
}

function clusterWalletDecimal(raw,decimals) {
  if (typeof raw!=='string' || !/^\d{1,20}$/.test(raw) ||
      !Number.isInteger(decimals) || decimals<0 || decimals>255) return null;
  return raw+'e-'+decimals;
}

function clusterWalletPnlAmount(value,mint,denomination,signed=false) {
  if (!seriesAddress(mint) || !/^[A-Z0-9_]{1,16}$/.test(denomination || '')) return '—';
  const amount=formatMoney(value,{missing:'—',signed,plus:signed});
  return amount==='—' ? amount : amount+' '+(denomination==='SPL_TOKEN' ? short(mint) : denomination);
}

function renderClusterWalletPnl(pnl,decimals) {
  const mark=clusterKnownTime(pnl.mark_observed_at);
  const groups=Array.isArray(pnl.by_quote) ? pnl.by_quote.filter(row=>row && seriesAddress(row.mint)) : [];
  const showGroups=groups.length>1 || groups.some(row=>
    ['avg_cost','realized','unrealized'].some(key=>row[key] && !pnl[key]));
  const groupedMetrics=showGroups ? '<div class="holder-table-wrap cluster-wallet-trades" tabindex="0" role="region" aria-label="分币种盈亏">'+
    '<table class="holder-table"><caption>分币种盈亏</caption><thead><tr><th scope="col">计价币</th>'+
    '<th scope="col">剩余币量（已知成本）</th><th scope="col">持仓均价</th><th scope="col">已实现毛盈亏</th>'+
    '<th scope="col">参考未实现盈亏</th></tr></thead><tbody>'+groups.map(row=>{
      const display=(key)=>row[key]?.mint===row.mint ?
        clusterWalletPnlAmount(row[key].value,row.mint,row.denomination,key!=='avg_cost') : '—';
      const stamp=row.unrealized && clusterKnownTime(row.mark_observed_at);
      return '<tr data-wallet-quote="'+esc(row.mint)+'"><th scope="row">'+esc(row.denomination==='SPL_TOKEN' ? short(row.mint) : row.denomination)+'</th>'+
        '<td>'+esc(formatMoney(clusterWalletDecimal(row.remaining_token_raw,decimals),{missing:'—'}))+'</td>'+
        '<td>'+esc(display('avg_cost'))+'</td><td>'+esc(display('realized'))+'</td><td>'+esc(display('unrealized'))+
        (stamp ? '<small>'+esc(stamp)+'</small>' : '')+'</td></tr>';
    }).join('')+'</tbody></table></div>' : '';
  const metrics=[
    ['avg_cost','持仓均价',''],
    ['realized','已实现毛盈亏',''],
    ['unrealized','参考未实现盈亏',mark],
  ].map(([key,label,sub])=>{
    const value=pnl[key];
    const amount=clusterWalletPnlAmount(value?.value,value?.mint,value?.denomination,key!=='avg_cost');
    return '<div data-wallet-pnl="'+key+'">'+fact(label,esc(amount),amount==='—' ? '' : esc(sub))+'</div>';
  }).join('');
  const transactions=pnl.transactions.filter(row=>
    row && ['BUY','SELL'].includes(row.side) && /^[1-9A-HJ-NP-Za-km-z]{64,88}$/.test(row.signature || ''));
  const coverage=pnl.coverage;
  const assessed=coverage && ['PARTIAL','COMPLETE'].includes(coverage.state);
  const coverageText=assessed ? ['已识别 '+transactions.length+' 笔买卖'] : [];
  if (assessed && coverage.state==='PARTIAL') {
    const {unclassified_target_movements:unclassified,unavailable_transactions:unavailable}=coverage;
    if (Number.isSafeInteger(unclassified) && unclassified>0) coverageText.push(unclassified+' 笔本币变动未识别');
    if (Number.isSafeInteger(unavailable) && unavailable>0) coverageText.push(unavailable+' 笔交易原件未取得');
    if (coverage.incomplete_history===true || coverageText.length===1) coverageText.push('本次交易记录不完整');
  }
  if (assessed) coverageText.push('仅已读本币账户，关闭账户全集未证实');
  const rows=transactions.reverse().map(row=>{
    const quote=row.quote;
    const payment=clusterWalletPnlAmount(clusterWalletDecimal(quote?.raw,quote?.decimals),quote?.mint,quote?.denomination);
    const link=clusterSourceLink('https://solscan.io/tx/'+encodeURIComponent(row.signature),'原交易');
    const when=clusterKnownTime(row.block_time) || '—';
    return '<tr><td>'+esc(when)+'</td><td>'+esc(sideLabel[row.side])+'</td><td>'+
      esc(formatMoney(clusterWalletDecimal(row.token_raw,decimals),{missing:'—'}))+'</td><td>'+esc(payment)+'</td><td>'+link+'</td></tr>';
  }).join('');
  const trades=rows ? '<div class="holder-table-wrap cluster-wallet-trades" tabindex="0" role="region" aria-label="本币买卖">'+
    '<table class="holder-table"><caption>本币买卖</caption><thead><tr><th scope="col">时间</th><th scope="col">方向</th>'+
    '<th scope="col">币量</th><th scope="col">付款 / 收款</th><th scope="col">交易</th></tr></thead><tbody>'+rows+'</tbody></table></div>' : '';
  return (groupedMetrics || '<div class="cluster-wallet-pnl">'+metrics+'</div>')+
    (assessed ? '<p class="cluster-wallet-coverage">'+esc(coverageText.join(' · '))+'</p>' : '')+trades;
}

function renderCanonicalAtaHistory(report) {
  const detail=report.wallet_detail, e=detail?.canonical_ata_history;
  const programs=['TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA','TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb'];
  const bounded=e?.scope==='ONE_DERIVED_ATA_BOUNDED_NOT_LIFETIME';
  const sourceWindow=e?.scope==='ONE_DERIVED_ATA_SOURCE_WINDOW_NOT_LIFETIME';
  if (!e || e.version!==1 || (!bounded && !sourceWindow) || e.history_complete!==false ||
      e.owner!==report.focus_owner || e.owner!==detail.owner || e.mint!==report.mint ||
      ![e.owner,e.mint,e.address].every(seriesAddress) || new Set([e.owner,e.mint,e.address]).size!==3 ||
      !programs.includes(e.token_program) || e.token_program!==report.token_profile?.program_id ||
      !Number.isSafeInteger(e.pages) || e.pages<1 ||
      !['bound_transactions','unverified_transactions','classification_gaps','unrelated_metadata_gaps'].every(k=>Number.isSafeInteger(e[k]) && e[k]>=0) ||
      (bounded && (e.pages>2 || e.bound_transactions+e.unverified_transactions>50)) ||
      e.classification_gaps>e.bound_transactions) return '';
  const reasons={PAGE_LIMIT:'到达本轮页数上限',PROVIDER_EMPTY_PAGE:'来源返回空页，不代表完整历史',SOURCE_UNAVAILABLE:'来源不可用',
    CURSOR_STALLED:'分页未能继续',SOURCE_PAGE_CONFLICT:'来源分页结果不一致',MALFORMED_SIGNATURE_PAGE:'来源签名页无法核实'};
  const txBound=x=>e.bound_transactions>0 && x && Number.isSafeInteger(x.slot) && x.slot>0 &&
    clusterNarrativeDigest(x.response_sha256) && typeof x.signature==='string' && /^[1-9A-HJ-NP-Za-km-z]{64,88}$/.test(x.signature);
  const buy=e.earliest_observed_buy, hasBuy=txBound(buy) && buy.type==='MARKET_BUY' &&
    buy.evidence_scope==='OWNER_BUY_WITH_POSITIVE_CANONICAL_ATA_DELTA';
  const line=hasBuy ? '<p>本次补查中最早核实的买入所在 slot：'+esc(buy.slot)+
    (Array.isArray(buy.same_slot_buy_signatures) ? '；同槽交易顺序未核实。' :
    '。 <a href="https://solscan.io/tx/'+encodeURIComponent(buy.signature)+'" target="_blank" rel="noreferrer">查看交易</a>')+'</p>'
    : '<p>本次补查未找到可核实的买入。</p>';
  const closure=e.observed_close;
  const closed=txBound(closure) ? '<p>slot '+esc(closure.slot)+' 的交易结束时已关闭，不能判断现在是否关闭。 '+
    '<a href="https://solscan.io/tx/'+encodeURIComponent(closure.signature)+'" target="_blank" rel="noreferrer">查看关户交易</a></p>' : '';
  return '<details class="cluster-detail-fold" open><summary>默认代币账户历史补查（ATA）</summary>'+
    '<p>补查地址 '+ownerCell(e.address)+'。推导出地址不证明该账户存在、曾关闭或一直归此钱包。</p>'+
    '<p>核对 '+esc(e.pages)+' 页；可绑定交易 '+esc(e.bound_transactions)+'，未绑定 '+esc(e.unverified_transactions)+
    '，归类未核实 '+esc(e.classification_gaps)+'；'+esc(reasons[e.stop_reason] || '停止原因未核实')+'。</p>'+line+closed+
    '<p>只看一个推导账户，未枚举其他已关闭账户；不能确定终身首买。</p></details>';
}

function renderClusterWalletReport(report) {
  const detail=report.wallet_detail || {};
  $('cluster-wallet-panel').hidden=false;
  $('cluster-preview').hidden=true;
  const owner=report.focus_owner;
  const edges=(report.edges || []).filter(edge=>edge.a===owner || edge.b===owner);
  const rows=edges.map(edge=>{
    const other=edge.a===owner ? edge.b : edge.a;
    const tx=edge.signature ? '<a class="link-btn compact" href="https://solscan.io/tx/'+encodeURIComponent(edge.signature)+'" target="_blank" rel="noreferrer">Tx ↗</a>' : '';
    return '<li>'+esc(clusterEdgeLabel[edge.type] || '链上证据')+' '+ownerCell(other)+' '+tx+'</li>';
  }).join('');
  const detailRow={...detail,deep_scanned:detail.deep_scanned===true || Boolean(detail.funding)};
  const scopedFunding=report.coverage?.funding_scope===walletFundingScope || detail.funding?.scope===walletFundingScope;
  const funding=scopedFunding
    ? fact('本币买入资金',walletFundingEvidence(report,detail),'按原买入交易核对，上游资金来源未核实。')
    : fact('首买前资金转入',fundingCell(detailRow));
  const windows=(Array.isArray(report.coverage?.history_windows) ? report.coverage.history_windows : [])
    .filter(row=>row?.owner===owner && ['holder','ata_history'].includes(row.phase));
  const historyStatus=windows.some(row=>row.source_error==='RATE_LIMITED') ? '本币交易 · 来源限流'
    : windows.some(row=>row.stop_reason==='SOURCE_UNAVAILABLE') ? '部分本币交易读取失败' : '';
  const pnl=detail.pnl;
  const hasPnl=pnl?.version===1 && pnl.owner===owner && pnl.mint===report.mint &&
    pnl.basis==='GROSS_FIFO_EXCLUDING_NETWORK_FEES' && Array.isArray(pnl.transactions);
  const balance=hasPnl && pnl.balance;
  const walletBalance=clusterWalletDecimal(balance?.raw,report.decimals);
  const balanceTime=walletBalance && clusterKnownTime(balance.observed_at);
  const partial=clusterQuantityRankedOwners(report);
  const rankedSample=partial?.find(row=>row.owner===owner);
  const sample=sampleWalletBalances(report,partial).get(owner);
  const sampleRaw=rankedSample?.raw ?? detail.sample_balance?.raw ?? (sample===undefined ? null : String(sample));
  const exactRaw=tokenU64(detail.raw);
  const hasSample=tokenU64(sampleRaw)!==null && exactRaw===null;
  const supply=tokenU64(report.supply_raw);
  const slot=detail.sample_balance?.slot;
  const linkedSample=!rankedSample && detail.sample_balance?.source!=='OBSERVED_MINT_ACCOUNTS' &&
    (slot==null || slot===report.coverage?.snapshot_slots?.supply) && sampleSupplyKnown(report);
  const ranked=clusterRankedOwners(report);
  const exactLinked=exactRaw!==null && clusterHolderSnapshotMatches(report,ranked) &&
    ranked.some(row=>row.owner===owner && tokenU64(row.raw)===exactRaw);
  const pctRaw=hasSample && linkedSample ? tokenU64(sampleRaw) : exactLinked ? exactRaw : null;
  const pct=pctRaw!==null && supply>0n && pctRaw<=supply ? holderShare(pctRaw,supply) : null;
  const snapshotBalance=hasSample ? sampleRaw : detail.raw;
  const snapshotTime=clusterMarketFreshness(null,detail.balance_observed_at);
  $('cluster-wallet-detail').innerHTML=
    '<p class="cluster-wallet-identity">钱包 '+ownerCell(owner)+' · CA <code>'+esc(report.mint)+'</code></p>'+
    (hasPnl ? renderClusterWalletPnl(pnl,report.decimals) : '')+
    '<div class="cluster-preview-items">'+(balanceTime
      ? fact('钱包余额快照',esc(formatMoney(walletBalance)),esc(balanceTime))
      : fact(hasSample ? '已读账户余额（样本）' : '摘要快照余额',esc(formatTokenQuantity(snapshotBalance,report.decimals)),esc(snapshotTime)))+
    (balanceTime && hasSample ? fact('已读账户余额（样本）',esc(formatTokenQuantity(sampleRaw,report.decimals)),esc(snapshotTime)) : '')+
    fact(hasSample ? '样本占比' : '摘要占比',pct===null ? '—' : clusterMetricValue(pct))+fact('首次取得',acquisitionCell(detailRow))+
    funding+'</div>'+renderCanonicalAtaHistory(report)+
    (historyStatus ? '<p>'+esc(historyStatus)+'</p>' : '')+
    (rows ? '<details class="cluster-detail-fold" open><summary>关联交易</summary><ul>'+rows+'</ul></details>' : '');
}


function clusterTradePools(report) {
  const m=report?.market;
  if (!report || report.token_profile?.status!=='OK' || report.token_profile?.is_initialized!==true ||
      m?.chain!=='solana' || m.mint!==report.mint || !seriesAddress(report.mint) ||
      !['overview','full','opening','holders'].includes(report.query_scope) || !/^[a-f0-9]{32}$/.test(report.ca_job_id||'')) return [];
  const candidates=[m.main_pair,...(Array.isArray(m.pool_candidates)?m.pool_candidates:[])].filter(Boolean);
  const bound=new Map();
  for (const p of candidates) {
    if (!seriesAddress(p.pair_address)) continue;
    const a=p.base_address,b=p.quote_address;
    const peer=seriesAddress(a) && seriesAddress(b) && new Set([a,b,p.pair_address]).size===3
      ? a===report.mint ? b : b===report.mint ? a : null : null;
    if (!bound.has(p.pair_address)) bound.set(p.pair_address,peer);
    else if (bound.get(p.pair_address)!==peer) bound.set(p.pair_address,null);
  }
  return [...bound].filter(([,peer])=>peer).map(([pool])=>pool);
}

function clearClusterTrades() {
  clusterTradeVersion++;
  clusterTrades=null;
  clusterTradeLoading=false;
  $('cluster-series-trades').innerHTML='';
  $('cluster-series-status').textContent='';
  $('cluster-series-load').disabled=false;
  $('cluster-series-load').textContent='读取成交';
}

function prepareClusterTrades(report) {
  const panel=$('cluster-series-panel');
  if (!panel) return;
  clearClusterTrades();
  const pools=clusterTradePools(report);
  panel.hidden=!pools.length;
  panel.open=pools.length>0;
  const market=report?.market;
  const reverse=market?.reason==='NO_BASE_TOKEN_PAIR' ? verifiedReversedMarket(report) : null;
  const main=reverse?.pool_address || market?.main_pair?.pair_address;
  const index=pools.indexOf(main);
  if (index>0) pools.unshift(pools.splice(index,1)[0]);
  const candidates=[market?.main_pair,...(Array.isArray(market?.pool_candidates) ? market.pool_candidates : [])];
  const select=$('cluster-series-pool');
  select.innerHTML=pools.map(pool=>{
    const venue=candidates.find(row=>row?.pair_address===pool)?.dex_id;
    const label=(pool===main?'主池 · ':'')+(typeof venue==='string'&&venue.trim()?venue+' · ':'')+short(pool,6,4);
    return '<option value="'+esc(pool)+'">'+esc(label)+'</option>';
  }).join('');
  select.value=pools[0] || '';
  $('cluster-series-side').value='ALL';
  $('cluster-series-wallet').value='';
}

function renderClusterTrades() {
  const section=clusterTrades?.trades;
  if (!section || !['OK','STALE'].includes(section.status)) return;
  const side=$('cluster-series-side').value,wallet=$('cluster-series-wallet').value.trim();
  const selected=section.rows.filter(row=>(side==='ALL' || row.side===side) && (!wallet || row.wallet===wallet));
  const signature=/^[1-9A-HJ-NP-Za-km-z]{64,88}$/;
  const body=selected.map(row=>{
    const address=seriesAddress(row.wallet)
      ? '<button class="trade-wallet" type="button" data-trade-wallet="'+esc(row.wallet)+'" aria-label="筛选地址 '+esc(row.wallet)+'" title="'+esc(row.wallet)+'"><code>'+esc(short(row.wallet,6,4))+'</code></button>'
      : '—';
    const tx=signature.test(row.signature)
      ? '<a href="https://solscan.io/tx/'+encodeURIComponent(row.signature)+'" target="_blank" rel="noreferrer">原交易 ↗</a>' : '—';
    const details=row.quantity==null?'':' <details class="trade-proof" open><summary>币量</summary><span>'+esc(formatMoney(row.quantity,{missing:'—'}))+'</span></details>';
    return '<tr><td>'+esc(clusterMarketFreshness(null,row.at))+'</td><td>'+(row.side==='BUY'?'买入':'卖出')+
      '</td><td>'+esc(formatMoney(row.usd_amount,{prefix:'$',missing:'—'}))+'</td><td>'+
      esc(formatUnitPrice(row.price_usd,{prefix:'$',missing:'—'}))+'</td><td>'+address+'</td><td>'+tx+details+'</td></tr>';
  }).join('');
  const first=clusterKnownTime(section.coverage?.earliest), last=clusterKnownTime(section.coverage?.latest);
  const window=first && last ? first+' 至 '+last : '';
  const c=section.coverage;
  const scope=['FIRST_PAGE_LAST_24H_ONLY','OVERLAPPING_OBSERVED_24H_PAGES'].includes(c?.scope) && Number.isSafeInteger(c.provider_rows) ?
    '本池近 24 小时 · 来源返回 '+c.provider_rows+' 笔'+
      (c.scope==='OVERLAPPING_OBSERVED_24H_PAGES' ? ' · 保留先前重叠观测 '+c.retained_rows+' 笔' :
        c.has_more ? ' · 仅显示来源首批' : '')+' · 不代表全量'+
      ' · 通过范围校验 '+section.rows.length+' 笔' : '';
  const counts=[['超出时间窗',c?.expired_rows],['晚于观测时间',c?.future_rows],
    ['无效或冲突',c?.unusable_rows],['跨次记录冲突',c?.cross_snapshot_conflicts],['重复',c?.duplicate_rows]]
    .filter(([,n])=>Number.isSafeInteger(n)&&n>0).map(([label,n])=>label+' '+n+' 笔').join(' · ');
  const coverage=[scope,counts,section.status==='STALE'?'上次更新 '+clusterKnownTime(section.observed_at):'',window].filter(Boolean).join('　');
  $('cluster-series-trades').innerHTML=(coverage?'<p>'+esc(coverage)+'</p>':'')+
    (body?'<div class="holder-table-wrap" tabindex="0" role="region" aria-label="近期成交数据表"><table class="holder-table"><thead><tr><th>时间</th><th>方向</th><th>成交额</th><th>单价</th><th>发起地址</th><th>证据</th></tr></thead><tbody>'+body+'</tbody></table></div>':(section.rows.length?'<p>当前范围没有可展示的成交。</p>':'<p>当前范围没有可展示的成交。本次来源未提供可展示的成交，不代表该时段没有成交。</p>'));
}

async function loadClusterTrades(refresh=false) {
  const report=clusterVisibleReport, pool=$('cluster-series-pool').value;
  const panel=$('cluster-series-panel');
  if (!panel.open || !clusterTradePools(report).includes(pool) || clusterCurrentView!=='cluster' ||
      $('cluster-result').hidden || $('cluster-mint').value.trim()!==report.mint || clusterTradeLoading) return;
  const matches=result=>result?.mint===report.mint && result.job_id===report.ca_job_id && result.pool===pool;
  if (!refresh && matches(clusterTrades)) return;
  const generation=++clusterTradeVersion;
  const current=()=>generation===clusterTradeVersion && report===clusterVisibleReport &&
    clusterCurrentView==='cluster' && pool===$('cluster-series-pool').value &&
    $('cluster-mint').value.trim()===report.mint && !$('cluster-result').hidden;
  const status=$('cluster-series-status'), button=$('cluster-series-load');
  clusterTradeLoading=true;
  button.disabled=true;
  status.textContent='正在读取成交…';
  try {
    const query=new URLSearchParams({mint:report.mint,job_id:report.ca_job_id,pool});
    if (refresh) query.set('refresh','1');
    const response=await fetch('/api/cluster-market-trades?'+query,{cache:'no-store',headers:{'X-Frank-Research-Read':'1'}});
    const result=await response.json();
    if (!current()) return;
    if (!response.ok || !matches(result) || result.source!=='GECKOTERMINAL_PUBLIC_API' ||
        result.currency!=='USD' || !Array.isArray(result.trades?.rows) ||
        !['OK','STALE'].includes(result.trades.status)) throw new Error();
    clusterTrades=result;
    button.textContent='刷新成交';
    status.textContent='';
    renderClusterTrades();
  } catch (_) {
    if (current()) status.textContent=matches(clusterTrades)
      ? '刷新失败，保留上次成交' : '近期成交暂不可用';
  } finally {
    if (current()) {
      clusterTradeLoading=false;
      button.disabled=false;
    }
  }
}

if ($('cluster-series-panel')) {
  $('cluster-series-load').addEventListener('click',()=>void loadClusterTrades(Boolean(clusterTrades)));
  $('cluster-series-pool').addEventListener('change',()=>{
    const alreadyRequested=Boolean(clusterTrades) || clusterTradeLoading;
    clearClusterTrades();
    if (alreadyRequested) void loadClusterTrades();
  });
  $('cluster-series-side').addEventListener('change',renderClusterTrades);
  $('cluster-series-wallet').addEventListener('input',renderClusterTrades);
  $('cluster-series-trades').addEventListener('click',event=>{
    const wallet=event.target?.closest?.('[data-trade-wallet]')?.dataset.tradeWallet;
    if (wallet) {
      $('cluster-series-wallet').value=wallet;
      renderClusterTrades();
      $('cluster-series-wallet').focus();
    }
  });
}

function verifiedReversedMarket(report) {
  const m=report.market || {}, r=m.reverse_market;
  if (report.token_profile?.status!=='OK' || report.token_profile?.is_initialized!==true ||
      m.chain!=='solana' || m.mint!==report.mint || r?.mint!==report.mint || r.status!=='OK' ||
      r.source!=='GECKOTERMINAL_PUBLIC_API' || !/^[a-f0-9]{64}$/.test(r.response_sha256 || '')) return null;
  const candidates=(Array.isArray(m.pool_candidates)?m.pool_candidates:[]).filter(p=>p?.pair_address===r.pool_address);
  return candidates.length && candidates.every(p=>p.quote_address===report.mint && p.base_address===r.quote_address &&
    [p.pair_address,p.base_address,p.quote_address].every(seriesAddress) &&
    new Set([p.pair_address,p.base_address,p.quote_address]).size===3) ? r : null;
}

function clusterReportMarket(report) {
  const mint=report.mint || '', profile=report.token_profile || {};
  const market=report.market || {}, mainPair=market.main_pair || {};
  const forwardPair=market.status==='OK' && market.mint===mint && mainPair.base_address===mint &&
    seriesAddress(mainPair.pair_address) && seriesAddress(mainPair.quote_address) &&
    new Set([mint,mainPair.pair_address,mainPair.quote_address]).size===3 &&
    (!Array.isArray(market.pool_candidates) || market.pool_candidates.filter(p=>p?.pair_address===mainPair.pair_address)
      .every(p=>(p.base_address===mint && p.quote_address===mainPair.quote_address) ||
        (p.quote_address===mint && p.base_address===mainPair.quote_address)));
  const marketBound=profile.status==='OK' && profile.is_initialized===true && market.chain==='solana' && forwardPair;
  const reverse=marketBound ? null : verifiedReversedMarket(report);
  return {market,mainPair,forwardPair,marketBound,reverse};
}

// A resumed CA report deliberately keeps its original start as observed_at.
// Only the hash-bound market read within the saved checkpoint interval may
// supply a later quote. That quote remains historical, not a same-slot mark.
function clusterResumedQuoteBound(report,snapshot) {
  const c=report.collection_checkpoint, ref=snapshot.source_ref;
  const at=snapshot.observed_at, received=Number(ref?.received_at);
  return c?.version===1 && c.mode==='RESUMED_HISTORICAL_JOB' &&
    Number.isSafeInteger(c.resume_count) && c.resume_count>0 &&
    c.source_epoch_started_at===report.observed_at &&
    Number.isFinite(c.last_source_read_at) && Number.isFinite(report.completed_at) &&
    report.observed_at<=at && at<=received && received<=c.last_source_read_at &&
    c.last_source_read_at<=report.completed_at &&
    ref?.schema_version===1 && ref.method==='GET' &&
    typeof ref.observed_at==='string' && /^\d+(?:\.\d+)?$/.test(ref.observed_at) &&
    Number(ref.observed_at)===at && typeof ref.received_at==='string' &&
    /^\d+(?:\.\d+)?$/.test(ref.received_at) &&
    /^[a-f0-9]{64}$/.test(ref.response_sha256 || '') &&
    /^[a-f0-9]{64}$/.test(ref.request_hash || '');
}

function clusterHolderUsdPrice(report,binding=clusterReportMarket(report)) {
  const snapshot=binding.marketBound ? binding.market : binding.reverse;
  const observed=snapshot?.observed_at;
  if (!seriesAddress(report.mint) || !snapshot ||
      (binding.marketBound && snapshot.source!=='DEXSCREENER_API') ||
      !Number.isFinite(observed) || observed<=0 || !Number.isFinite(report.observed_at) ||
      (observed>report.observed_at && !clusterResumedQuoteBound(report,snapshot))) return null;
  const price=snapshot.price_usd;
  if (typeof price!=='string' && typeof price!=='number') return null;
  const parts=/^(\d+)(?:\.(\d+))?(?:e([+-]?\d{1,3}))?$/i.exec(String(price));
  if (!parts || !Number.isFinite(Number(price)) || Number(price)<=0) return null;
  const [,whole,fraction='',exponent='0']=parts;
  return {digits:BigInt(whole+fraction),exponent:Number(exponent)-fraction.length,observedAt:observed};
}

function clusterHolderAmount(raw,decimals,price) {
  const balance=tokenU64(raw);
  if (balance===null || !Number.isInteger(decimals) || decimals<0 || decimals>255) return '—';
  if (!price) return '—';
  return marketMoney((balance*price.digits)+'e'+(price.exponent-decimals));
}

function clusterHolderQuantity(raw,decimals) {
  if (tokenU64(raw)===null) return '—';
  const quantity=formatTokenQuantity(raw,decimals);
  return quantity==='未知' ? '—' : quantity+' 枚';
}

function clusterHolderDisplay(raw,decimals,price) {
  const amount=clusterHolderAmount(raw,decimals,price);
  const quantity=clusterHolderQuantity(raw,decimals);
  return amount==='—' && quantity!=='—' ? '金额 — · 数量 '+quantity : amount;
}

function caDisplayIdentity(mint, metadata, market) {
  const chain=metadata?.status==='VERIFIED_CHAIN_STATE' && metadata.mint===mint ? metadata : null;
  const index=market?.mint===mint ? market : null;
  const name=String(chain?.name || index?.name || '').trim();
  const symbol=String(chain?.symbol || index?.symbol || '').trim();
  return {name:name || symbol || '名称未核实',symbol:name && symbol && name.toLowerCase()!==symbol.toLowerCase() ? symbol : ''};
}

function caTokenAvatarUrl(mint,avatar) {
  return avatar?.mint===mint && ['DEXSCREENER_API','CHAIN_METADATA_URI'].includes(avatar.source)
    ? clusterPublicEvidenceUrl(avatar.url) : '';
}

function caTokenAvatar(mint,avatar,label='') {
  const url=caTokenAvatarUrl(mint,avatar);
  const initials=Array.from(label.trim()).slice(0,2).join('').toUpperCase() || 'CA';
  return '<span class="ca-token-avatar" aria-hidden="true"><span class="ca-avatar-initials">'+
    esc(initials)+'</span>'+(url
    ? '<img src="'+esc(url)+'" alt="" width="38" height="38" referrerpolicy="no-referrer">' : '')+'</span>';
}

async function hydrateSavedTokenAvatar(report,avatar) {
  const node=$('cluster-summary')?.querySelector?.('.ca-token-avatar');
  if (!node) return;
  const supplied=node.querySelector('img');
  if (supplied) {
    supplied.addEventListener('error',()=>supplied.remove(),{once:true});
    if (supplied.complete && supplied.naturalWidth===0) supplied.remove();
    return;
  }
  const metadata=report.launch_identity?.metadata;
  const knownReads=report.narrative?.origin?.reads;
  if (avatar || metadata?.status!=='VERIFIED_CHAIN_STATE' || metadata.mint!==report.mint ||
      !/^[0-9a-f]{32}$/.test(report.ca_job_id || '') ||
      !Array.isArray(knownReads) || !knownReads.some(row=>row?.kind==='CREATOR_METADATA_JSON' && row.status==='OK')) return;
  try {
    const query=new URLSearchParams({mint:report.mint,job_id:report.ca_job_id});
    const response=await fetch('/api/cluster-token-avatar?'+query,{
      cache:'no-store',headers:{'X-Frank-Research-Read':'1'},
    });
    if (!response.ok) return;
    const result=await response.json();
    if (clusterVisibleReport!==report || result?.mint!==report.mint || result?.job_id!==report.ca_job_id ||
        !node.isConnected) return;
    const url=caTokenAvatarUrl(report.mint,result.token_avatar);
    if (!url) return;
    const img=document.createElement('img');
    img.alt='';img.width=38;img.height=38;img.referrerPolicy='no-referrer';
    img.addEventListener('error',()=>img.remove(),{once:true});
    img.src=url;
    node.append(img);
  } catch (_) { /* Keep the symbol visible when an image is unavailable. */ }
}

function renderClusterReport(report) {
  clusterClearNarrativeSupplement();
  closeClusterPopover($('cluster-narrative-popover'),false);
  clusterVisibleReport=report;
  $('cluster-result').hidden = false;
  $('cluster-preview').hidden = true;
  $('cluster-wallet-panel').hidden = true;
  const recover=clusterHolderRetry(report);
  $('cluster-full-query-controls').hidden=!!report.holder_recovery || !clusterValidId(report.ca_job_id) ||
    (!recover && !['overview','opening','holders'].includes(report.query_scope));
  $('cluster-full-query').hidden=recover;
  $('cluster-holders-query').hidden=!recover && report.query_scope!=='overview';
  $('cluster-holders-query').textContent=recover?'续查持仓':'查完整持仓';
  clusterVenueControl(report);
  $('cluster-opening-query').hidden=!['overview','holders'].includes(report.query_scope);
  $('cluster-opening-query').textContent=report.query_scope==='holders'?'查开盘（复用持仓）':'查开盘与持仓';
  clusterDetailStatus('');
  const observation=$('cluster-report-observed');
  const recoveredAt=clusterRecoveredAt(report);
  const resumedAt=report.holder_recovery ? (recoveredAt==null ? '' : clusterKnownTime(recoveredAt))
    : report.collection_checkpoint?.mode==='RESUMED_HISTORICAL_JOB'
    ? clusterKnownTime(report.collection_checkpoint.source_epoch_started_at ?? report.observed_at) : '';
  observation.textContent=resumedAt ? '原查询时间 '+resumedAt : '';
  observation.hidden=!resumedAt;
  const binding=clusterReportMarket(report);
  const holderPrice=clusterHolderUsdPrice(report,binding);
  const valuation=$('cluster-holder-valuation-time');
  valuation.textContent=holderPrice?'按 '+clusterKnownTime(holderPrice.observedAt)+' 的市场报价换算；非同槽持仓市值。':'持币金额缺报价证据，币量仍按原报告展示。';
  prepareClusterTrades(report);
  renderClusterOpening(report,holderPrice);
  const holderTotal=$('cluster-holder-total');
  const holderCount=clusterVerifiedHolderCount(report);
  holderTotal.textContent=holderCount===null ? '' : '持有人总数 '+holderCount.toLocaleString('zh-CN');
  holderTotal.hidden=holderCount===null;
  clusterHolderPage=0;
  clusterHolderView='all';
  renderClusterHolders(report,holderPrice);
  const mint = report.mint || '';
  const ctrl = report.probable_control_clusters || [];
  const exec = report.probable_execution_clusters || [];
  const rel = report.confirmed_relation_groups || [];
  const profile = report.token_profile || {};
  const {market,mainPair,forwardPair,marketBound,reverse}=binding;

  const {name:tokenName,symbol:tokenSymbol}=caDisplayIdentity(mint,report.launch_identity?.metadata,market);
  const poolReserves=forwardPair && market.source==='DEXSCREENER_API' && (market.chain==null || market.chain==='solana')
    ? renderPoolReserveSnapshot(report,mainPair,tokenSymbol) : '';
  const price=marketBound ? market.price_usd : reverse?.price_usd;
  const liquidity=marketBound ? mainPair.liquidity_usd : reverse?.pool_liquidity_usd;
  const pct=marketBound ? pctText(mainPair.price_change?.h24,'',true) : '';
  const change=pct ? ' <span class="ca-change" title="24 小时涨跌">'+esc(pct)+'</span>' : '';
  const tx=marketBound ? mainPair.txns?.h24 : null;
  const tradeCounts=Number.isSafeInteger(tx?.buys) && tx.buys>=0 && Number.isSafeInteger(tx?.sells) && tx.sells>=0
    ? '<small class="ca-trade-counts">买 '+esc(tx.buys)+' · 卖 '+esc(tx.sells)+'</small>' : '';
  const avatar=profile.status==='OK' && profile.is_initialized===true && report.token_avatar;
  const icon=caTokenAvatar(mint,avatar,tokenSymbol || tokenName);

  let untranslated;
  const story=clusterNarrativeHeadline(report,text=>{untranslated=text;});
  const identity=icon+'<span class="ca-token-name">'+esc(tokenName)+'</span>'+
    (tokenSymbol ? '<span class="subvalue">'+esc(tokenSymbol)+'</span>' : '');
  $('cluster-summary').innerHTML='<div class="cluster-summary-card"><span>代币</span>'+
    '<div class="ca-token-heading"><strong>'+identity+'</strong></div></div>'+[
    ['CA', '<code class="summary-ca" title="'+esc(mint)+'">' + esc(mint) + '</code>' + copyButton(mint,'复制 CA')],
    ['参考价', esc(formatUnitPrice(price,{prefix:'$',missing:'—'})) + change],
    ['市值', esc(marketBound ? clusterMarketCap(market,mainPair) : '—')],
    ['流动性', esc(marketMoney(liquidity))],
    ['24 小时成交额',esc(marketMoney(marketBound ? mainPair.volume?.h24 : null)),tradeCounts],
  ].map(([k,v,note]) => '<div class="cluster-summary-card"><span>' + k + '</span><strong>' + v + '</strong>'+(note || '')+'</div>').join('');
  void hydrateSavedTokenAvatar(report,avatar);
  $('cluster-story').innerHTML=story;
  const storyPopover=$('cluster-narrative-popover');
  if (storyPopover) storyPopover.ontoggle=null;
  if (untranslated && storyPopover) {
    const translateOnOpen=()=>{
      if (!storyPopover.open) return;
      storyPopover.ontoggle=null;
      void translateClusterStory(report,untranslated);
    };
    storyPopover.ontoggle=translateOnOpen;
  }

  const permissions=[
    ['增发权限',profile.mint_authority,profile.status],
    ['冻结权限',profile.freeze_authority,profile.status],
    ['元数据更新权限',profile.metadata_update_authority,profile.metadata_update_authority_status==='CHAIN_PARSED' ? 'OK' : 'UNAVAILABLE'],
  ];
  const contract=clusterContractCheck(profile);
  const closeRevoked=profile.inactive_sensitive_extensions?.some(row=>row?.reason==='MINT_CLOSE_AUTHORITY_REVOKED');
  $('cluster-token-profile').innerHTML=permissions.map(([label,value,status])=>
    fact(label,authorityText(value,status))).join('')+
    (closeRevoked ? fact('铸币账户关闭权限','已撤销') : '')+
    (contract.findings ? fact('权限与转账限制',esc(contract.findings)) : '')+
    (contract.note ? fact('待核实的权限',esc(contract.note)) : '');
  const marketFacts=[];
  if (marketBound || reverse || poolReserves) {
    const pool=reverse?.pool_address || mainPair.pair_address;
    const venue=reverse?.dex_id || mainPair.dex_id;
    const source=reverse?.source || market.source;
    const marketLink=clusterSourceLink(safeHttpUrl(mainPair.url),'市场页');
    if (seriesAddress(pool)) marketFacts.push(fact('交易池',caEvidenceAddress(pool),esc(venue || '')));
    if (marketLink) marketFacts.push(fact('行情来源',marketLink,esc(source==='DEXSCREENER_API'?'DexScreener':source || '')));
  }
  $('cluster-market').innerHTML=marketFacts.join('')+poolReserves+renderPumpLpSupply(report)+renderMeteoraPoolLock(report);
  $('cluster-market').hidden=!$('cluster-market').innerHTML;
  $('cluster-launch').innerHTML=renderLaunchIdentity(report);
  $('cluster-launch').hidden=!$('cluster-launch').innerHTML;

  const control=$('cluster-control'), execution=$('cluster-execution');
  const groupBalances=sampleWalletBalances(report,null);
  const renderGroups=(groups,kind)=>groups.map(g=>renderClusterGroup(g,kind,report,groupBalances,holderPrice)).join('');
  control.innerHTML=renderGroups(rel,'relation')+renderGroups(ctrl,'control');
  execution.innerHTML=renderGroups(exec,'execution');
  const controlPanel=control.closest?.('section'), executionPanel=execution.closest?.('section');
  if (controlPanel) controlPanel.hidden=!control.innerHTML;
  if (executionPanel) executionPanel.hidden=!execution.innerHTML;
  const relationships=controlPanel?.parentElement;
  if (relationships) relationships.hidden=!control.innerHTML && !execution.innerHTML;

  const websites=(Array.isArray(market.websites) ? market.websites : []).map(url=>
    clusterSourceLink(narrativeProjectUrl(report,url),'网站')).filter(Boolean);
  const socials=(Array.isArray(market.socials) ? market.socials : []).map(row=>
    clusterSourceLink(narrativeProjectUrl(report,row?.url),'社交主页')).filter(Boolean);
  const related=renderNarrativeOrigin(report)+renderNarrativeSources(report,[...websites,...socials].join(' '));
  const narrativeNode=$('cluster-narrative');
  narrativeNode.innerHTML='<div id="cluster-narrative-supplement" class="cluster-browser-supplement" hidden></div>'+related;
  clusterNarrativeSupplementReport=report;

  clusterStatus('ready','');
}

// D2: MANUAL/EXPLICIT local GET only. Never POST, poll RPC, write source, or
// replace legacy watchlist status. Race-safe against late prior page/Mint GETs.
let frankD2Epoch = 0;
let frankD2Page = 0;
let frankD2TotalPages = 0;
let frankD2AgeView = null;

function frankD2RefreshAge() {
  if (!frankD2AgeView) return;
  const view = frankD2AgeView;
  const elapsed = (Date.now() - view.observedAtMs) / 1000;
  const age = Number.isFinite(elapsed) && elapsed >= 0
    ? Math.floor(elapsed) + ' 秒' : '未知';
  $('frank-d2-summary').textContent = view.prefix + age + view.suffix;
}

function frankD2Decimal(raw, decimals) {
  // Exact decimal arithmetic: never convert on-chain base units to JS Number.
  if (!/^\d+$/.test(String(raw)) || !Number.isInteger(decimals) ||
      decimals < 0 || decimals > 255) return '未知';
  let number = String(raw).replace(/^0+(?=\d)/, '');
  if (!decimals) return number;
  number = number.padStart(decimals + 1, '0');
  const integer = number.slice(0, -decimals);
  const fraction = number.slice(-decimals).replace(/0+$/, '');
  return fraction ? integer + '.' + fraction : integer;
}

function formatTokenQuantity(raw,decimals) {
  return formatMoney(frankD2Decimal(raw,decimals),{missing:'未知'});
}

function frankD2Paint(payload) {
  const rows = Array.isArray(payload.rows) ? payload.rows : [];
  const observed = payload.observed_at_bangkok || payload.observed_at_utc || '未知';
  const coverage = Array.isArray(payload.program_coverage)
    ? payload.program_coverage.map(p => esc(p.program_id === 'TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA'
        ? 'SPL slot ' + p.slot : 'Token-2022 slot ' + p.slot)).join(' / ') : '来源 slot 未核实';
  const description = payload.lookup_mint
    ? (' · 精确查询 ' + esc(payload.lookup_state || '未知'))
    : (' · 第 ' + (Number(payload.page) + 1) + '/' + payload.total_pages + ' 页');
  // Recompute age from the declared UTC capture time using the existing page
  // refresh. No source reread or extra timer is added.
  const timestamp = payload.observed_at_utc;
  frankD2AgeView = {
    observedAtMs: typeof timestamp === 'string' && /(?:Z|[+-]\d{2}:\d{2})$/.test(timestamp)
      ? Date.parse(timestamp) : NaN,
    prefix: '来源采集时间 ' + observed + ' · 数据年龄 ',
    suffix: ' · ' + (payload.account_count ?? '—') + ' Token 账户 / ' +
    (payload.mint_count ?? '—') + ' Mint' +
    ' · 两个独立 finalized slot，非原子快照' +
    ' · 美元估值及盈亏均未核实' +
    ' · 当前余额不是自动持续核验' +
    (payload.lookup_mint ? ' · ' + (payload.lookup_state || 'UNKNOWN') :
    ' · 第 ' + (Number(payload.page) + 1) + '/' + payload.total_pages + ' 页'),
  };
  frankD2RefreshAge();
  if (typeof window !== 'undefined' && typeof window.frankSourceRefreshAge === 'function') window.frankSourceRefreshAge();
  $('frank-d2-updated').textContent = observed + ' · ' +
    (Array.isArray(payload.program_coverage)
     ? payload.program_coverage.map(p => String(p.slot)).join(' / ') : 'slot 未核实');
  $('frank-d2-rows').innerHTML = rows.map(row => {
    const historical = (walletWatchData.rows || []).find(w => w.mint === row.mint);
    const note = historical
      ? '本地模型 ' + esc(historical.local_model_state || 'UNKNOWN') +
        ' · 最后记录 ' + esc(historical.last_event_side || 'UNRESOLVED')
      : '不在本地观察池，历史信号未核实';
    const atSlot = row.raw_amount === '0' ? 'ZERO_AT_SLOT' : 'NONZERO_AT_SLOT';
    const balance = formatTokenQuantity(row.raw_amount,row.decimals);
    return '<tr><td><code title="' + esc(row.mint) + '">' +
      esc(short(row.mint,9,6)) + '</code> ' + copyButton(row.mint,'复制 Mint') +
      '</td><td>' + esc(balance) + ' 枚 · ' + atSlot +
      '</td><td>' + esc(row.account_count) + '</td><td>' +
      esc(String(row.slot_min) + (row.slot_min === row.slot_max
         ? '' : ' / ' + row.slot_max)) + '</td><td>' + note + '</td></tr>';
  }).join('') || (payload.lookup_mint
    ? '<tr><td colspan="5">该 Mint 在指定双程序观测 slot 没有活跃 owner Token Account；不是余额 0，也不代表从未持有。</td></tr>'
    : '<tr><td colspan="5">此页没有已观察到的 Token Account。</td></tr>');
  frankD2TotalPages = Number(payload.total_pages || 0);
  frankD2Page = Number(payload.page || 0);
  $('frank-d2-page-prev').disabled = !!payload.lookup_mint || frankD2Page <= 0;
  $('frank-d2-page-next').disabled = !!payload.lookup_mint ||
    frankD2Page + 1 >= frankD2TotalPages;
}

async function frankD2Read({mint=null, page=0}={}) {
  const epoch = ++frankD2Epoch;
  frankD2AgeView = null;
  $('frank-d2-read').disabled = true;
  $('frank-d2-find').disabled = true;
  $('frank-d2-page-prev').disabled = true;
  $('frank-d2-page-next').disabled = true;
  $('frank-d2-summary').textContent = '正在读取已手动导入的本机 D2 时点证据…（没有 RPC）';
  $('frank-d2-updated').textContent = '正在核验';
  $('frank-d2-rows').innerHTML =
    '<tr><td colspan="5">正在核验本次本机来源；尚无本次查询结果。</td></tr>';
  const path = '/api/frank-d2-at-slot' +
    (mint === null ? '?page=' + encodeURIComponent(String(page))
      : '?mint=' + encodeURIComponent(mint));
  try {
    const response = await fetch(path, {
      method:'GET',cache:'no-store',credentials:'same-origin',
      headers:{'X-Frank-D2-Read':'1'}
    });
    if (!response.ok) throw new Error('HTTP ' + response.status);
    const body = await response.json();
    if (epoch !== frankD2Epoch) return;
    if (body.status !== 'BALANCE_AT_OBSERVED_FINALIZED_SLOTS_NOT_LIVE') {
      $('frank-d2-summary').textContent =
        body.status === 'SOURCE_NOT_IMPORTED'
          ? '尚未经单独批准导入 D2 私有来源；当前余额未知'
          : '私有 D2 来源未通过校验，未展示任何余额（' +
            (body.reason || 'SOURCE_REJECTED') + '）';
      $('frank-d2-rows').innerHTML =
        '<tr><td colspan="5">没有可展示的经核实余额；不能按零仓位处理。</td></tr>';
      $('frank-d2-updated').textContent='未核实';
      frankD2Page=0; frankD2TotalPages=0;
      return;
    }
    frankD2Paint(body);
  } catch (_) {
    if (epoch !== frankD2Epoch) return;
    $('frank-d2-summary').textContent =
      '本地 D2 读取失败，余额保持未知；不会重试或发起链上采集';
    $('frank-d2-updated').textContent = '未核实';
    $('frank-d2-rows').innerHTML =
      '<tr><td colspan="5">本次 GET 无法核验数据来源。</td></tr>';
    frankD2Page=0;frankD2TotalPages=0;
  } finally {
    if (epoch === frankD2Epoch) {
      $('frank-d2-read').disabled = false;
      $('frank-d2-find').disabled = false;
      $('frank-d2-page-prev').disabled = frankD2Page <= 0 || frankD2TotalPages === 0;
      $('frank-d2-page-next').disabled = frankD2TotalPages === 0 ||
        frankD2Page + 1 >= frankD2TotalPages;
    }
  }
}
$('frank-d2-read').addEventListener('click', () => {
  $('frank-d2-mint').value='';
  void frankD2Read({page:0});
});
$('frank-d2-find').addEventListener('click', () => {
  const mint = $('frank-d2-mint').value.trim();
  if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(mint)) {
    ++frankD2Epoch;
    frankD2AgeView = null;
    frankD2Page=0; frankD2TotalPages=0;
    $('frank-d2-summary').textContent='请输入完整的 Solana Mint 地址';
    $('frank-d2-updated').textContent='未核实';
    $('frank-d2-rows').innerHTML=
      '<tr><td colspan="5">地址无效，本次没有可展示的经核实余额。</td></tr>';
    $('frank-d2-page-prev').disabled=true;
    $('frank-d2-page-next').disabled=true;
    $('frank-d2-read').disabled=false;
    $('frank-d2-find').disabled=false;
    return;
  }
  void frankD2Read({mint});
});
$('frank-d2-page-prev').addEventListener('click', () => {
  if (frankD2Page > 0) void frankD2Read({page:frankD2Page-1});
});
$('frank-d2-page-next').addEventListener('click', () => {
  if (frankD2Page+1 < frankD2TotalPages)
    void frankD2Read({page:frankD2Page+1});
});

$('watch-filter').addEventListener('change', () => renderFrankWatchlist(walletWatchData));
$('watch-search').addEventListener('input', () => renderFrankWatchlist(walletWatchData));

function clusterShowRecovery(show) {
  const pending=[...(clusterActiveJob?[clusterActiveJob]:[]),...clusterParkedJobs.values()];
  const select=$('cluster-pending-select');
  const chosen=select.value;
  select.innerHTML=pending.map(j=>'<option value="'+esc(j.id)+'">'+esc(j.mint.slice(0,7)+'…'+j.mint.slice(-5)+' · '+clusterScopeLabel(j.scope)+' · '+j.id.slice(0,8))+'</option>').join('');
  select.value=show && pending.some(j=>j.id===chosen)?chosen:(pending[0]?.id||'');
  select.hidden=!show || pending.length<2;
  $('cluster-recovery').hidden = !show;
  $('cluster-resume-get').hidden = !show || !pending.length;
  if (show && !clusterActiveJob && pending.length) $('cluster-resume-get').textContent='继续读取原任务';
  if (!clusterCanResumeScan()) $('cluster-continuation').hidden=true;
}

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

$('cluster-pending-select').addEventListener('change',()=>{
  $('cluster-continuation').hidden=!clusterCanResumeScan();
  $('cluster-resume-get').textContent='继续读取原任务';
});
$('cluster-resume-get').addEventListener('click',()=>{
  if (clusterSubmitting) return;
  const selected=clusterParkedJobs.get($('cluster-pending-select').value);
  if (selected) clusterSetJob(selected.id,selected.mint,selected);
  if (!clusterActiveJob) return;
  clusterHistoryView(null);
  clusterActiveJob.resumeAvailable=false;
  clusterForegroundJobId=clusterActiveJob.id;
  clusterClearNarrativeSupplement();
  clusterPollVersion += 1;
  clearTimeout(clusterPollTimer);
  const version=clusterPollVersion, id=clusterActiveJob.id, mint=clusterActiveJob.mint;
  if (clusterVisibleReport && (clusterVisibleReport.mint!==mint || clusterVisibleReport.ca_job_id!==id)) clusterHideReport();
  $('cluster-mint').value=mint;
  clusterRefreshDetailActions();
  clusterShowRecovery(false);
  $('cluster-submit').disabled=true;
  if (clusterActiveJob.status==='DONE') {
    const historical=clusterActiveJob.historical;
    clusterStatus('running','读取报告');
    void loadLatestCluster(mint,true,version,id).then(loaded=>{
      if (clusterPollVersion!==version || clusterActiveJob?.id!==id) return;
      if (!loaded) {
        clusterShowRecovery(true);
        clusterStatus('error',clusterReportLoadError==='IDENTITY'?'最新报告属于另一任务':
          clusterReportLoadError==='RENDER'?'报告显示仍然失败':'报告读取仍然中断',
          clusterReportLoadError==='IDENTITY'?'任务编号不匹配，已保留原任务；请仅查看历史缓存或稍后重试 GET':
          clusterReportLoadError==='RENDER'?'报告已收到，请检查页面显示异常':'可再次尝试读取已有报告');
      } else {
        clusterFinishJob();
        $('cluster-submit').disabled=false;
        $('cluster-submit').textContent='重新查询';
        if (!clusterLastReportJobVerified) clusterStatus('running','历史报告');
        else if (clusterVisibleReport?.query_scope==='full' && clusterVisibleReport.ca_job_id===id) clusterFullStatus(historical);
      }
    });
    return;
  }
  clusterStatus('running','读取原查询');
  pollClusterJob(id,0);
});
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
$('cluster-mint').addEventListener('input',clusterHandleMintChange);
$('cluster-read-cached').addEventListener('click',()=>{
  closeClusterPopover($('cluster-reports').closest?.('details'));
  return clusterLoadHistoricalCache();
});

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

$('cluster-form').addEventListener('submit', async event => {
  event.preventDefault();
  await clusterStartQuery({mint:$('cluster-mint').value.trim(),scope:'overview'});
});

async function clusterStartQuery({mint,scope,owner,baseJobId,openingPool}) {
  const full=scope==='full' && !!baseJobId;
  if (clusterSubmitting || (scope!=='overview' && clusterJobOwnsForeground() && !(full && clusterResumableFull()))) return;
  if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(mint)) {
    clusterHideReport();
    $('cluster-preview').hidden=true;
    clusterStatus('error','请输入完整的 Solana CA');
    return;
  }
  const version=clusterPollVersion;
  const prior=full ? await clusterFindFull(mint,baseJobId) :
    scope==='holders' && clusterHolderRetry(clusterVisibleReport) ? {baseReportSha256:clusterVisibleReport.saved_report_sha256} : null;
  if (full && (!prior || clusterPollVersion!==version || clusterSubmitting || $('cluster-mint').value.trim()!==mint)) return;
  if (prior?.job) {
    const job=prior.job;
    clusterSetJob(job.job_id,mint,clusterTaskBinding(job));
    $('cluster-wallet-panel').hidden=true;
    $('cluster-submit').disabled=true;
    return pollClusterJob(job.job_id,0,job);
  }
  clusterHistoryView(null);
  // Keep A recoverable even if the acknowledgment for B is lost.
  clearTimeout(clusterPollTimer);
  clusterPollVersion += 1;
  if (clusterActiveJob) clusterParkedJobs.set(clusterActiveJob.id,clusterActiveJob);
  clusterActiveJob=null;
  clusterLeaveForeground();
  clusterPersistPending();
  clusterSetSubmitting(true);
  const submitVersion=clusterPollVersion;
  $('cluster-submit').disabled=true;
  $('cluster-submit').textContent='分析中…';
  if (scope==='overview') clusterHideReport();
  if (clusterIsDetailScope(scope)) {
    $('cluster-wallet-panel').hidden=true;
    clusterDetailStatus('正在提交'+clusterScopeLabel(scope)+'…');
  }
  if (scope==='wallet') {
    $('cluster-wallet-panel').hidden=false;
    $('cluster-wallet-detail').innerHTML='<p>正在查询钱包 '+ownerCell(owner)+' 的明细…</p>';
    $('cluster-wallet-title')?.focus({preventScroll:true});
    $('cluster-wallet-panel').scrollIntoView?.({block:'nearest'});
  }
  $('cluster-preview').hidden=true;
  clusterStatus('running','查询中',scope==='overview'?'':clusterScopeLabel(scope));
  const request={mint,preset:'standard',scope};
  if (baseJobId) request.base_job_id=baseJobId;
  if (openingPool) request.opening_pool=openingPool;
  if (prior) request.base_report_sha256=prior.baseReportSha256;
  if (prior?.resumeId) request.full_job_id=prior.resumeId;
  if (scope==='wallet') request.owner=owner;
  try {
    const r=await fetch('/api/cluster-analysis',{
      method:'POST',cache:'no-store',headers:{'Content-Type':'application/json'},body:JSON.stringify(request),
    });
    const payload=await r.json();
    if (clusterPollVersion!==submitVersion) return;
    if (!r.ok) {
      if (r.status===400 && ['INVALID_CA_OVERVIEW_BASE','INVALID_CA_WALLET_BASE','CA_WALLET_NOT_IN_BASE_REPORT','INVALID_SOLANA_CA','CA_BASE_REPORT_CHANGED','CA_JOB_NOT_RESUMABLE'].includes(payload.error)) {
        const reason=payload.error==='INVALID_SOLANA_CA'?'请输入有效的 Solana CA':payload.error==='CA_WALLET_NOT_IN_BASE_REPORT'?'原报告没有这个钱包':'请重新打开原报告';
        throw Object.assign(new Error(reason),{rejected:true});
      }
      throw new Error('CA_SUBMISSION_UNCONFIRMED');
    }
    if (!/^[0-9a-f]{32}$/.test(payload.job_id || '') || payload.mint!==mint ||
        !clusterQueryMatches(payload,{scope,owner,baseJobId,openingPool,baseReportSha256:prior?.baseReportSha256,id:prior?.resumeId})) throw new Error('无有效任务编号或查询归属不符');
    clusterSetJob(payload.job_id,mint,clusterTaskBinding(payload));
    if ($('cluster-mint').value.trim()===mint) void pollClusterJob(payload.job_id,0,full && payload.status==='DONE'?payload:null);
    else { clusterLeaveForeground(); $('cluster-submit').disabled=false; $('cluster-submit').textContent='开始查询'; clusterShowRecovery(true); }
  } catch (error) {
    if (clusterPollVersion!==submitVersion) return;
    const reason=error?.rejected && error.message;
    $('cluster-submit').disabled=false;
    $('cluster-submit').textContent='开始新的分析';
    if (scope==='wallet') $('cluster-wallet-detail').textContent=reason || '未能确认钱包明细任务是否提交。';
    if (clusterIsDetailScope(scope)) clusterDetailStatus(reason || clusterScopeLabel(scope)+'未确认提交');
    clusterStatus('error',reason || '未确认查询是否开始',reason?'':'请先查看已有查询');
    clusterShowRecovery(!reason || clusterParkedJobs.size>0);
  } finally {
    clusterSetSubmitting(false);
  }
}

function clusterStartDetail(scope) {
  return clusterSubmitDetail(clusterVisibleReport,scope);
}

$('cluster-holders-query').addEventListener('click',()=>clusterStartDetail('holders'));
$('cluster-opening-query').addEventListener('click',()=>clusterStartDetail('opening'));
$('cluster-full-query').addEventListener('click',()=>clusterStartDetail('full'));

for (const [id,step] of [['cluster-holder-prev',-1],['cluster-holder-next',1]]) {
  $(id)?.addEventListener('click',()=>{
    if (!clusterVisibleReport) return;
    clusterHolderPage+=step;
    renderClusterHolders(clusterVisibleReport);
    const opposite=$('cluster-holder-'+(step<0?'next':'prev'));
    if ($(id).disabled) opposite?.focus();
  });
}

$('cluster-holder-all')?.addEventListener('click',()=>{
  if (!clusterVisibleReport) return;
  clusterHolderView='all';
  clusterHolderPage=0;
  renderClusterHolders(clusterVisibleReport);
  $('cluster-holder-title')?.focus();
});

$('cluster-holder-accounts')?.addEventListener('click',()=>{
  if (!clusterVisibleReport || $('cluster-holder-accounts').hidden) return;
  clusterHolderView=clusterHolderView==='accounts' ? 'all' : 'accounts';
  clusterHolderPage=0;
  renderClusterHolders(clusterVisibleReport);
  $('cluster-holder-title')?.focus();
});

$('cluster-result').addEventListener('click',event=>{
  if (event.target.closest?.('[data-cluster-top-holders]') && clusterVisibleReport) {
    clusterHolderView='top';
    clusterHolderPage=0;
    renderClusterHolders(clusterVisibleReport);
    const panel=$('cluster-holder-panel');
    if (panel) panel.open=true;
    const title=$('cluster-holder-title');
    title?.focus({preventScroll:true});
    title?.scrollIntoView?.({block:'start'});
    return;
  }
  const owner=event.target?.closest?.('button[data-cluster-owner]')?.dataset.clusterOwner;
  const report=clusterVisibleReport;
  if (!owner || !report || report.mint!==$('cluster-mint').value.trim()) return;
  const baseJobId=report.ca_job_id;
  if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(owner) || !/^[0-9a-f]{32}$/.test(baseJobId || '')) return;
  return clusterStartQuery({mint:report.mint,scope:'wallet',owner,baseJobId});
});

// A browser reload may only resume GET for an already submitted job
setTimeout(clusterRestorePending,0);

// Source collection is a separate explicit action, never a GET retry/reload.
$('cluster-resume-scan').addEventListener('click',async()=>{
  if (clusterSubmitting || !clusterCanResumeScan()) return;
  const {id,mint}=clusterActiveJob;
  if (clusterFullLookupVersion===clusterPollVersion) clusterPollVersion++;
  const version=clusterPollVersion;
  clusterSetSubmitting(true);
  $('cluster-resume-scan').disabled=true;
  $('cluster-submit').disabled=true;
  clusterStatus('running','继续原查询');
  try {
    const response=await fetch('/api/cluster-analysis',{
      method:'POST',cache:'no-store',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({mint,resume_job_id:id}),
    });
    const job=await response.json();
    if (clusterPollVersion!==version || clusterActiveJob?.id!==id) return;
    if (!response.ok && response.status===400 && job.error==='CA_JOB_ALREADY_DONE') {
      $('cluster-submit').disabled=false;
      if ($('cluster-mint').value.trim()===mint) return pollClusterJob(id,0);
      clusterLeaveForeground(); clusterShowRecovery(true); return;
    }
    if (!response.ok) throw new Error('CA_RESUME_REJECTED');
    if (job.job_id!==id || job.mint!==mint || !clusterQueryMatches(job,clusterActiveJob)) throw new Error('CLUSTER_JOB_IDENTITY_MISMATCH');
    clusterSetJob(id,mint,clusterActiveJob);
    if ($('cluster-mint').value.trim()===mint) pollClusterJob(id,0);
    else {
      clusterLeaveForeground();
      $('cluster-submit').disabled=false;
      $('cluster-submit').textContent='开始查询';
      $('cluster-resume-get').textContent='继续读取原任务';
      clusterShowRecovery(true);
    }
  } catch (_) {
    if (clusterPollVersion!==version || clusterActiveJob?.id!==id) return;
    // An uncertain acknowledgment must be resolved by GET before any further POST.
    clusterActiveJob.resumeAvailable=false;
    clusterPersistPending();
    clusterStatus('error','未能确认原查询已继续','任务已保留，请重新读取状态；不会自动重发采集请求');
    clusterShowRecovery(true);
    $('cluster-submit').disabled=false;
  } finally {
    clusterSetSubmitting(false);
    $('cluster-resume-scan').disabled=false;
  }
});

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
$('cluster-history-recent').addEventListener('click',()=>clusterListTasks(false));
$('cluster-history-all').addEventListener('click',()=>clusterListTasks(true));
$('cluster-history-filter').addEventListener('input',clusterRenderSavedReports);
$('cluster-reports').addEventListener('click',event=>{
  const report=event.target?.closest?.('[data-cluster-report]')?.dataset.clusterReport;
  if (report) return clusterReadSavedReport(report);
});
$('cluster-clear-reports').addEventListener('click',()=>{
  clusterHistoryView(null);
  try { localStorage.removeItem(CLUSTER_REPORTS_KEY); } catch (_) {}
  clusterRenderSavedReports();
});
clusterRenderSavedReports();

function closeClusterPopover(popover,restoreFocus=true) {
  if (!popover?.open) return;
  popover.open=false;
  if (restoreFocus) popover.querySelector('summary')?.focus();
}

// Anchor the reading pane outside the market and four risk metrics, including after scrolling.
function bindClusterStoryPopover() {
  const story=$('cluster-narrative-popover'), trigger=story?.querySelector('summary');
  if (!trigger) return;
  const panel=$('cluster-story-panel');
  let hoverPreview=false, leaveTimer;

  function position(reveal=false) {
    if (!story.open) return;
    const viewportHeight=document.documentElement.clientHeight;
    const viewportWidth=document.documentElement.clientWidth;
    const anchor=trigger.getBoundingClientRect();
    const market=$('cluster-summary').getBoundingClientRect();
    const risk=$('cluster-quick-check').querySelector('.ca-risk-indicators')?.getBoundingClientRect();
    const gap=8;
    const panelWidth=panel.getBoundingClientRect().width;
    const gutter=viewportWidth-market.right;
    const headerEnd=Math.max(gap,document.querySelector('.workspace-header').getBoundingClientRect().bottom+gap);
    let left=Math.max(gap,Math.min(viewportWidth-gap-panelWidth,anchor.right-panelWidth));
    let top,available,alignAbove=false;
    if (gutter>=panelWidth+gap*2) {
      left=market.right+gap;
      top=Math.max(headerEnd,Math.min(anchor.top,viewportHeight-180));
      available=viewportHeight-top-gap;
    } else {
      const upperEdge=Math.min(viewportHeight-gap, market.top-gap);
      const above=upperEdge-headerEnd;
      const belowStart=Math.max(headerEnd, market.bottom+gap, (risk?.bottom ?? 0)+gap);
      const below=viewportHeight-gap-belowStart;
      const readingHeight=Math.min(160, viewportHeight-headerEnd-gap);
      if (reveal===true && Math.max(above,below)<readingHeight) {
        // A click or keyboard activation may reveal space above or below the metrics.
        // Hover and manual scrolling never move the document.
        const roomAbove=readingHeight-above;
        window.scrollBy({top:window.scrollY>=roomAbove ? -roomAbove : readingHeight-below,behavior:'instant'});
        return position();
      }
      if (above>0 && (above>=below || above>=220)) {
        alignAbove=true;
        top=upperEdge;
        available=above;
      } else {
        top=belowStart;
        available=below>0 ? below : readingHeight;
      }
    }
    panel.style.left=left+'px';
    panel.style.maxHeight=Math.min(420,available)+'px';
    panel.style.top=(alignAbove ? top-panel.offsetHeight : top)+'px';
  }

  story.addEventListener('toggle',()=>{
    if (story.open) position();
    else { hoverPreview=false;clearTimeout(leaveTimer); }
  });
  story.addEventListener('pointerenter',event=>{
    clearTimeout(leaveTimer);
    if (event.pointerType==='mouse' && window.matchMedia('(hover: hover)').matches && !story.open) {
      hoverPreview=true;
      story.open=true;
      position();
    }
  });
  story.addEventListener('pointerleave',()=>{
    if (hoverPreview) leaveTimer=setTimeout(()=>{
      if (hoverPreview && !story.contains(document.activeElement)) closeClusterPopover(story,false);
    },400);
  });
  trigger.addEventListener('click',event=>{
    if (hoverPreview && story.open) { event.preventDefault();hoverPreview=false; }
    requestAnimationFrame(()=>position(true));
  });
  $('cluster-close-story').addEventListener('click',()=>closeClusterPopover(story,true));
  window.addEventListener('resize',position);
  window.addEventListener('scroll',position,{passive:true});
}
bindClusterStoryPopover();

document.addEventListener('click',event=>{
  for (const popover of document.querySelectorAll('#cluster-view .cluster-popover[open]')) {
    if (!popover.contains(event.target)) closeClusterPopover(popover,false);
  }
});
document.addEventListener('keydown',event=>{
  if (event.key!=='Escape') return;
  for (const popover of document.querySelectorAll('#cluster-view .cluster-popover[open]')) {
    closeClusterPopover(popover,popover.contains(document.activeElement));
  }
});

