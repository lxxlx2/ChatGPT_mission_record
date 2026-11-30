const $ = (id) => document.getElementById(id);
const f01PageOpenedAtEpoch = Date.now() / 1000;
const f01FirstSeenKeys = new Set();
const f01ObservedLagSeconds = [];

const USDC_MINT = 'EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v';
const WSOL_MINT = 'So11111111111111111111111111111111111111112';

const esc = (v) => String(v ?? '').replace(/[&<>"']/g, c => ({
  '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
}[c]));

const n = (v, digits=4) => {
  if (v == null || v === '') return '暂无';
  const x = Number(v);
  return Number.isFinite(x)
    ? x.toLocaleString('zh-CN',{maximumFractionDigits:digits})
    : '暂无';
};

const money = (v, digits=8) => {
  if (v == null || v === '') return '暂无';
  const x = Number(v);
  if (!Number.isFinite(x)) return '暂无';
  return x.toLocaleString('zh-CN',{
    minimumFractionDigits: x > 0 && x < 0.01 ? Math.min(6,digits) : 0,
    maximumFractionDigits: digits,
  });
};

const priceDigits = {minimumSignificantDigits:2,maximumSignificantDigits:2};
const priceDecimal = new Intl.NumberFormat('en-US',priceDigits);
const priceScientific = new Intl.NumberFormat('en-US',{...priceDigits,notation:'scientific'});

function formatUnitPrice(value, {prefix='',missing='暂无',signed=false}={}) {
  if (typeof value!=='number' &&
      (typeof value!=='string' || !/^-?\d+(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(value))) return missing;
  const price=Number(value);
  if (!Number.isFinite(price) || (!signed && price<=0)) return missing;
  if (price===0) return prefix+'0';
  const magnitude=Math.abs(price);
  const formatter=magnitude<0.000001 || magnitude>=10000000 ? priceScientific : priceDecimal;
  return prefix+formatter.format(value);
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
  const observed = `${n(qty,6)} ${esc(quoteAsset(asset))}`;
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
    ? `<span class="subvalue">≈ ${n(x.latest_buy_usdc_equivalent,2)} USDC（历史换算）</span>` : '';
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
  try { r=await fetch(path,{cache:'no-store',...(path === '/api/frank-observed-watchlist?personal=1' ? {headers:{'X-Frank-Research-Read':'1'}} : {})}); }
  catch (_) { throw getReadFailure(path,'NETWORK'); }
  if (!r.ok) throw getReadFailure(path,'HTTP',r.status);
  try { return await r.json(); }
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
      ? '样本余额：' + esc(x.snapshot_token_quantity) + ' 代币'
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
      !Number.isFinite(doc.as_of_epoch) || now < doc.as_of_epoch ||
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
  const amount = n(qty,asset === USDC_MINT ? 2 : 4);
  if (asset === USDC_MINT) return amount + ' USDC';
  if (asset === WSOL_MINT || asset === 'SOL') return amount + ' SOL';
  return amount + ' ' + short(asset,6,4);
}

function fillPrice(x) {
  return formatUnitPrice(x.verified_fill_price_usdc,{prefix:'$',missing:'成交价不可核实'});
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
    const change = price.change_pct_vs_last_verified_buy;
    const delta = change == null
      ? '无法核实（' + esc(intelligencePriceLabel[price.status] || price.status || '缺少可靠市场行情') + '）'
      : esc(change) + '%（相对 Frank 核实买价，仅参考价变化）';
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

let clusterLastAutoLoaded=false;
const CLUSTER_PENDING_KEY = 'mission-meme-cluster-pending-v1';
let clusterCompletenessLabel = '完整性尚未评估';
const CLUSTER_GET_MAX_RETRIES = 3;
const CLUSTER_REPORTS_KEY = 'mission-meme-cluster-reports-v1';
let clusterPollTimer = null;
let clusterActiveJob = null;
let clusterPollVersion = 0;
let clusterReportLoadError = 'GET';
let clusterLastReportJobVerified = false;
let clusterSubmitting = false;
let clusterNarrativeSupplementEpoch = 0;
let clusterNarrativeSupplementReport = null;
let clusterCurrentView = null;
let clusterSeriesVersion=0, clusterSeries=null;
let clusterVisibleReport = null;

function clusterClearNarrativeSupplement(preserveReport=false) {
  clusterNarrativeSupplementEpoch += 1;
  if (!preserveReport) clusterNarrativeSupplementReport = null;
  const node=$('cluster-narrative-supplement');
  if (node) { node.hidden=true;node.innerHTML=''; }
}

function clusterHideReport() {
  clusterClearNarrativeSupplement();
  $('cluster-result').hidden=true;
  $('cluster-wallet-panel').hidden=true;
  clusterVisibleReport=null;
}

function clusterRememberMint(mint) {
  // This convenience hint must never block acknowledgement or task recovery.
  try { localStorage.setItem('mission-meme-last-cluster-ca',mint); } catch (_) {}
}

function clusterSavedReports() {
  try {
    const raw=localStorage.getItem(CLUSTER_REPORTS_KEY) || '[]';
    if (raw.length>20000) return [];
    const rows=JSON.parse(raw);
    if (!Array.isArray(rows)) return [];
    const seen=new Set();
    return rows.filter(row=>{
      if (!row || !/^[0-9a-f]{32}$/.test(row.id) ||
          !/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(row.mint) ||
          typeof row.observed_at!=='number' || !Number.isFinite(row.observed_at) ||
          row.observed_at<=0 || seen.has(row.id)) return false;
      seen.add(row.id);return true;
    }).slice(0,10);
  } catch (_) { return []; }
}

function clusterRenderSavedReports() {
  const rows=clusterSavedReports();
  $('cluster-reports').innerHTML=rows.length ? rows.map(row=>
    '<option value="'+esc(row.id)+'">'+esc(short(row.mint,6,4)+'　'+clusterScopeLabel(row.scope)+'　'+
      new Date(row.observed_at*1000).toLocaleString('zh-CN'))+'</option>'
  ).join('') : '<option value="">暂无已核对报告</option>';
  $('cluster-read-report').disabled=clusterSubmitting || !rows.length;
}

function clusterSetSubmitting(submitting) {
  clusterSubmitting=submitting;
  $('cluster-read-cached').disabled=submitting;
  clusterRenderSavedReports();
  clusterRefreshDetailActions();
}

function clusterRememberReport(report) {
  // Navigation hints only: never persist report contents or trust this as DONE.
  const row={id:report.ca_job_id,mint:report.mint,observed_at:report.observed_at,scope:report.query_scope};
  try {
    localStorage.setItem(CLUSTER_REPORTS_KEY,JSON.stringify(
      [row,...clusterSavedReports().filter(item=>item.id!==row.id)].slice(0,10)));
  } catch (_) { /* Storage unavailable must not turn a received report into failure. */ }
  clusterRenderSavedReports();
}

function clusterScopeLabel(scope) {
  return scope==='overview' ? '摘要' : scope==='wallet' ? '钱包明细' : '完整尽调';
}

function clusterRefreshDetailActions() {
  const busy=clusterSubmitting || !!clusterActiveJob;
  $('cluster-full-query').disabled=busy;
  for (const button of $('cluster-result').querySelectorAll?.('[data-cluster-owner]') || []) {
    button.disabled=busy;
  }
}

function clusterQueryMatches(payload, request) {
  if (!request?.scope) return true; // Sessions saved by the older unscoped client.
  return payload.query_scope===request.scope &&
    (!request.baseJobId || payload.base_job_id===request.baseJobId) &&
    (request.scope!=='wallet' || payload.focus_owner===request.owner);
}

function clusterPresentReport(report) {
  if (report.query_scope==='wallet') {
    renderClusterWalletReport(report);
    clusterStatus('ready','');
    return;
  }
  renderClusterReport(report);
  void loadClusterSeries();
  void loadClusterNarrativeSupplement(report);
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
      $('cluster-mint').value.trim()!==inputBefore ||
      report?.mint!==mint) return false;
  // Exact job recovery uses the durable by-ID artifact. Reject mismatches
  // even if a server or cache accidentally returns another job.
  if (expectedJob !== null && ((report.ca_job_id != null && report.ca_job_id !== expectedJob) ||
      !clusterQueryMatches(report,clusterActiveJob) || (clusterActiveJob?.scope && report.ca_job_id!==expectedJob))) {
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

let frankBuyLoadId=0, frankBuyFilterGeneration=0, frankBuyCursor=null, frankBuyQuery=null;
const frankBuyUsdRefreshDelays = [1000, 2500, 5000, 8000];
const buyUsdFormat = new Intl.NumberFormat('zh-CN', {
  style:'currency', currency:'USD', currencyDisplay:'narrowSymbol',
  minimumFractionDigits:2, maximumFractionDigits:2,
});
function buyUsd(value, unitPrice=false) {
  if (typeof value!=='string' || !/^[0-9]+(?:\.[0-9]+)?$/.test(value) ||
      !Number.isFinite(Number(value)) || Number(value)<=0) return '—';
  if (unitPrice) return formatUnitPrice(value,{prefix:'$',missing:'—'});
  return buyUsdFormat.format(value);
}

function buyUsdCell(item, unitPrice=false) {
  const exact = buyUsd(unitPrice ? item.entry_price_usd : item.spent_usd, unitPrice);
  if (exact !== '—' || item.usd_estimate_basis !== 'PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND') return esc(exact);
  const estimate = buyUsd(unitPrice ? item.estimated_entry_price_usd : item.estimated_spent_usd, unitPrice);
  return estimate === '—' ? estimate :
    `<span class="buy-usd-estimate" title="按成交同秒的支付币美元市价估算，并非美元实付">≈${esc(estimate)}</span>`;
}

function frankBuyKey(item) {
  return typeof item.usd_row_key==='string' && /^[0-9a-f]{64}$/.test(item.usd_row_key) ? item.usd_row_key : null;
}

function frankBuyRow(item) {
  const mint = String(item.mint || '');
  const label = item.name || (mint.length>13 ? mint.slice(0,6)+'…'+mint.slice(-5) : mint);
  const time = new Date(item.at*1000);
  const key = frankBuyKey(item);
  return `<tr role="row"${key?' data-frank-buy-key="'+key+'"':''}>
    <th scope="row" role="rowheader" class="buy-token"><strong>${esc(label)}</strong></th>
    <td role="cell" class="buy-time"><time datetime="${time.toISOString()}">${esc(time.toLocaleString('zh-CN'))}</time></td>
    <td role="cell" class="buy-value"><span class="buy-mobile-label" aria-hidden="true">花费</span><span data-buy-usd>${buyUsdCell(item)}</span></td>
    <td role="cell" class="buy-value"><span class="buy-mobile-label" aria-hidden="true">买入价</span><span data-buy-usd>${buyUsdCell(item,true)}</span></td>
    <td role="cell" class="buy-actions"><div>
      <button class="link-btn" type="button" data-cluster-ca="${esc(mint)}">查 CA</button>
      ${copyButton(mint,'复制 CA')}
      <a class="link-btn" href="https://solscan.io/tx/${encodeURIComponent(item.signature)}" target="_blank" rel="noreferrer">原交易</a>
    </div></td>
  </tr>`;
}

function frankBuyRequest(query) {
  return fetch('/api/frank-buys?' + query, {
    cache:'no-store', headers:{'X-Frank-Research-Read':'1', 'X-Frank-USD-Refresh':'1'},
  });
}

function refreshPendingFrankBuyUsd(query, filterGeneration, attempt=0) {
  if (attempt>=frankBuyUsdRefreshDelays.length) return;
  const active=()=>filterGeneration===frankBuyFilterGeneration && clusterCurrentView==='buys' && !document.hidden;
  setTimeout(async()=>{
    if (!active()) return;
    try {
      const response=await frankBuyRequest(query);
      if (!response.ok) return;
      const result=await response.json();
      if (!active() || result.status!=='LOCAL_EVIDENCE_ONLY' || !Array.isArray(result.rows)) return;
      const incoming=new Map(result.rows.map(item=>[frankBuyKey(item),item]).filter(([key])=>key));
      for (const row of $('frank-buy-rows').children) {
        const item=incoming.get(row.dataset.frankBuyKey);
        if (item) row.querySelectorAll('[data-buy-usd]').forEach((cell,index)=>{
          const amount=buyUsdCell(item,index===1);
          if (amount!=='—' && cell.textContent==='—') cell.innerHTML=amount;
        });
      }
      if (result.usd_pending===true) refreshPendingFrankBuyUsd(query,filterGeneration,attempt+1);
    } catch (_) {
      // The signed buy facts remain visible when the supplement is unavailable.
    }
  },frankBuyUsdRefreshDelays[attempt]);
}

async function loadFrankBuys(more=false) {
  const status=$('frank-buy-status'), rows=$('frank-buy-rows'), button=$('frank-buy-more');
  const table=$('frank-buy-table');
  if (more && !frankBuyCursor) return;
  const loadId=++frankBuyLoadId;
  const filterGeneration=more?frankBuyFilterGeneration:++frankBuyFilterGeneration;
  const oldCursor=frankBuyCursor;
  if (!more) {
    frankBuyCursor=null;
    if (table) table.hidden=true;
    frankBuyQuery=new URLSearchParams({days:$('frank-buy-days').value});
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
    if (result.status!=='LOCAL_EVIDENCE_ONLY' || !Array.isArray(result.rows)) throw new Error('LOCAL_BUY_READ_FAILED');
    rows.insertAdjacentHTML('beforeend',result.rows.map(frankBuyRow).join(''));
    frankBuyCursor=result.next_cursor;
    button.hidden=!frankBuyCursor;
    if (table) table.hidden=!rows.childElementCount;
    status.textContent=rows.childElementCount ? '' : result.scanner_coverage === 'CAUGHT_UP'
      ? '这段时间没有已核实的买入记录。'
      : result.scanner_coverage === 'CATCHING_UP' || result.scanner_caught_up === false
        ? '采集尚未追平，暂无已核实的买入记录。'
        : '暂无已核实的买入记录，采集进度待确认。';
    if (result.usd_pending===true) refreshPendingFrankBuyUsd(query,filterGeneration);
  } catch (_) {
    if (loadId!==frankBuyLoadId) return;
    button.hidden=!more;
    status.textContent='加载失败，请重试。';
  }
}

if ($('buys-view')) {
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
  clusterCurrentView=view;
  if (previousView==='buys' && view!=='buys') frankBuyLoadId++;
  if (view!=='cluster') {
    clusterClearNarrativeSupplement(true);
    if (previousView==='cluster' && $('cluster-series-panel')) prepareClusterSeries(clusterVisibleReport);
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
    if (view==='buys' && previousView!=='buys') void loadFrankBuys();
    if (view==='signals') startFrankAudit();
    else stopFrankAudit();
  }
  if (window.location.hash !== '#' + view) history.replaceState(null,'','#' + view);
  if (view==='cluster' && clusterNarrativeSupplementReport && !$('cluster-result').hidden)
    void loadClusterNarrativeSupplement(clusterNarrativeSupplementReport);
  if (view==='cluster' && previousView!=='cluster' && clusterVisibleReport && !$('cluster-result').hidden)
    void loadClusterSeries();
  if (view==='cluster' && !clusterLastAutoLoaded) {
    clusterLastAutoLoaded=true;
    let mint='';
    try { mint=localStorage.getItem('mission-meme-last-cluster-ca') || ''; } catch (_) {}
    // Pending session restoration takes precedence over a different last-CA cache.
    let pending=null;
    try { pending=JSON.parse(sessionStorage.getItem(CLUSTER_PENDING_KEY)||'null'); } catch (_) {}
    const validPending=pending && /^[0-9a-f]{32}$/.test(pending.id) &&
      /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(pending.mint);
    if (!validPending) {
      // An explicitly selected CA takes precedence over the convenience hint.
      mint=$('cluster-mint').value.trim() || mint;
      if (mint) {
        $('cluster-mint').value=mint;
        void clusterLoadHistoricalCache();
      }
    }
  }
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
  const x = Number(v);
  return Number.isFinite(x) ? n(x,4) + '%' : esc(v);
}


function usd(v,digits=2) {
  if (v == null || v === '') return '暂无';
  const x=Number(v);
  if (!Number.isFinite(x)) return '暂无';
  if (Math.abs(x)>=1000000) return '$' + n(x/1000000,2) + 'M';
  if (Math.abs(x)>=1000) return '$' + n(x/1000,2) + 'K';
  return '$' + n(x,digits);
}

function pctText(v) {
  if (v == null || v === '') return '暂无';
  const x=Number(v);
  return Number.isFinite(x) ? n(x,2) + '%' : '暂无';
}

function authorityText(value,status='OK') {
  if (status!=='OK') return '<span class="unresolved">未确认</span>';
  if (value == null || value==='') return '<span class="ok-text">已撤销 / null</span>';
  if (value==='UNAVAILABLE') return '<span class="unresolved">未自动确认</span>';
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
  if (a.status==='NOT_SCANNED') return '<span class="muted">未深扫</span>';
  if (a.history_scope==='EARLIEST_OBSERVED_SLOT_INTRA_SLOT_ORDER_UNVERIFIED') return '<span class="unresolved">同一 slot 内有多笔候选，首买顺序未确认</span>';
  if (a.status==='NOT_APPLICABLE_PROTOCOL_POOL') return '<div class="holder-evidence"><b>已核实协议池／金库</b><small>协议账户的余额流转不作为个人首次买入</small></div>';
  if (a.status==='NO_MARKET_BUY_IN_COMPLETE_ACCOUNT_HISTORY') return '<div class="holder-evidence"><b>非市场买入取得</b><small>当前代币账户全部历史已读完，未见市场买入（转入/空投等）</small></div>';
  if (a.status!=='CONFIRMED_BOUNDED' && a.status!=='CONFIRMED_ACCOUNT_COMPLETE') return '<span class="unresolved">未确认</span>';
  const scope=a.status==='CONFIRMED_ACCOUNT_COMPLETE' ? '<b>首次买入（账户历史已读完）</b>' : '<b>扫描范围内最早买入</b>';
  const pay=a.quote_quantity != null
    ? n(a.quote_quantity,6) + ' ' + quoteAssetLabel(a.quote_asset)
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
  if (!h.deep_scanned) return '<span class="muted">未深扫</span>';
  if (!f) return '<span class="unresolved">未确认</span>';
  const role=clusterRoleLabel[f.source_role] || f.source_role || '未确认';
  const link=f.source ? '<a class="link-btn compact" href="https://solscan.io/account/' + encodeURIComponent(f.source) + '" target="_blank" rel="noreferrer">查看 ↗</a>' : '';
  return '<div class="holder-evidence"><code>' + esc(short(f.source,7,5)) + '</code><span>' +
    esc(f.sol != null ? n(f.sol,6) + ' SOL' : '金额未解析') + '</span><small>' + esc(role) + ' ' + link + '</small></div>';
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
    const amount=frankD2Decimal(row.amount_raw,row.decimals);
    if (amount==='未知') return unknown;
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

const assessmentLabel = {
  'RISK / AUTHORITY_PRESENT':'风险 / 权限仍存在',
  'RISK / ACTIVE_CHAIN_PERMISSION':'风险 / 存在有效链上权限或扩展',
  'WATCH / CHAIN_PERMISSION_UNRESOLVED':'观察 / Token-2022 权限状态待核实',
  'WATCH / CONTROL_CLUSTER_RISK':'观察 / 存在可能共同控制集群',
  'WATCH / WALLET_CLUSTER_UNRESOLVED':'观察 / 钱包集群尚未完全确认',
  'WATCH / CHAIN_STRUCTURE_PASS':'观察 / 链上结构通过当前扫描',
};

function renderAssessmentHistory(rows) {
  rows=(rows || []).slice(-6).reverse();
  if (!rows.length) return '<div class="next-checks"><b>结论变化</b><span>暂无历史结论记录</span></div>';
  return '<div class="next-checks"><b>结论变化</b>' + rows.map(row => {
    const when=row.observed_at ? new Date(Number(row.observed_at)*1000).toLocaleString('zh-CN') : '时间未知';
    const risk=(row.new_risk || []).length ? ' · 新风险 ' + (row.new_risk || []).join(', ') : '';
    const cleared=(row.removed_uncertainty || []).length ? ' · 已消除不确定项 ' + (row.removed_uncertainty || []).join(', ') : '';
    return '<span><strong>' + esc(when) + '</strong> · ' +
      esc(row.structure_rating || 'UNRESOLVED') + ' / ' + esc(row.investment_rating || 'UNRESOLVED') +
      ' · ' + esc(row.reason || '') + esc(risk) + esc(cleared) + '</span>';
  }).join('') + '</div>';
}

function clusterProgressDetail(job) {
  const p=job.progress || {};
  const stage=p.stage || job.status || 'RUNNING';
  if (['HOLDER_BINARY','HOLDER_ENUMERATION','HOLDERS_READY','SPECIAL_ROLES'].includes(stage)) return '持有人';
  if (stage==='POOL_VAULTS') return '交易池';
  if (stage==='NARRATIVE_SOURCES' || stage==='NARRATIVE_READY') return '叙事';
  if (stage==='LAUNCH_FLOW' || stage==='LAUNCH_FLOW_READY') return '开盘买家';
  if (stage==='INDEPENDENT_BALANCE_BATCH') return '余额对照 '+(p.completed ?? 0)+' / '+(p.total ?? '—');
  if (stage==='OWNER_SCAN' || stage==='FUNDING_SCAN' || stage==='ADAPTIVE_DEEPEN') {
    return '钱包 '+(p.scanned ?? 0)+' / '+(p.target ?? '—');
  }
  if (stage==='HISTORY_PAGE') return '历史交易 '+(p.signature_count ?? 0)+' 笔';
  if (stage==='HISTORY_TRANSACTIONS') return '资金记录 '+(p.completed ?? 0)+' 笔';
  return '';
}


function renderClusterPreview(job) {
  const node=$('cluster-preview');
  const p=job?.preview;
  if (!node || !p || job.query_scope==='wallet' || (clusterVisibleReport?.mint===job.mint && !$('cluster-result').hidden)) {
    if (node) node.hidden=true;
    return;
  }
  const known=p.token_status==='OK';
  const authRisk=known && (p.mint_authority != null || p.freeze_authority != null);
  const extRisks=(p.active_extension_risks || []).length;
  const extUnknown=(p.unresolved_extension_risks || []).length;
  const authority=known && (authRisk || extRisks) ? '存在活动权限或扩展风险'
    : known && !extUnknown ? '已查权限无活动风险' : '';
  const ready=known && p.market_bound===true;
  const display=caDisplayIdentity(job.mint,p.launch_identity?.metadata,{mint:job.mint,name:p.name,symbol:p.symbol});
  const launch=p.launch_identity?.pump;
  const marketFacts=[
    ['参考价',p.price_usd,true],['全稀释估值',p.fdv_usd],['主池流动性',p.liquidity_usd],['24 小时成交额',p.volume_h24_usd],
  ].filter(([,value])=>ready && value!=null && Number.isFinite(Number(value)))
    .map(([label,value,unitPrice])=>fact(label,esc(unitPrice ? formatUnitPrice(value,{prefix:'$'}) : usd(value)))).join('');
  node.hidden=false;
  node.innerHTML=
    '<div class="cluster-preview-items">' +
    fact('代币',esc([display.name,display.symbol].filter(Boolean).join(' / ')),'<code>'+esc(job.mint || '')+'</code>') +
    marketFacts +
    (launch?.status==='VERIFIED_CHAIN_STATE' ? fact('发行','Pump.fun') : '') +
    (authority ? fact('权限',esc(authority)) : '') +
    (Number.isSafeInteger(p.holder_count) ? fact('持有人',esc(p.holder_count)) : '') +
    (p.adjusted_top10_pct != null && Number.isFinite(Number(p.adjusted_top10_pct))
      ? fact('排除已核实池后的 Top10',clusterMetricValue(p.adjusted_top10_pct)) : '') +
    '</div>' + (p.narrative ? '<div class="cluster-story">'+clusterNarrativeHeadline({mint:job.mint,narrative:p.narrative})+'</div>' : '') +
    (p.quick_check ? renderClusterOpeningSummary(p.quick_check,p.launch_flow,p.launch_identity) : '');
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

function holderRole(h) {
  const role=typeof h.role==='string'?h.role:'';
  const label=role==='ORDINARY' || role==='EOA'?'账户结构标签，归属未核实':clusterRoleLabel[role]?'来源标签：'+clusterRoleLabel[role]+'（身份待核对）':'身份未核实';
  return '<span class="role-pill unresolved-role">'+esc(label)+'</span>';
}

function ownerCell(owner) {
  return '<div class="owner-cell"><code>' + esc(short(owner,8,6)) + '</code>' +
    copyButton(owner,'复制') +
    '<a class="link-btn compact" href="https://solscan.io/account/' + encodeURIComponent(owner) + '" target="_blank" rel="noreferrer">查看 ↗</a></div>';
}

function renderClusterGroup(group, kind) {
  const confidence = group.confidence || kind;
  const evidence = Array.isArray(group.evidence) ? group.evidence : [];
  const edgeTypes = [...new Set(evidence.map(e => clusterEdgeLabel[e.type] || e.type))];
  const wallets = (group.wallets || []).map(w =>
    '<div class="cluster-wallet">' + ownerCell(w) + '<span>' +
    esc(n((group.wallet_balances_raw || {})[w],0)) + ' raw</span></div>'
  ).join('');
  return '<article class="cluster-card">' +
    '<div class="cluster-card-head"><div><span class="confidence ' + esc(String(confidence).toLowerCase()) + '">' +
      esc(confidence === 'CONFIRMED_RELATION' ? '确认关系' : confidence === 'PROBABLE_CONTROL_CLUSTER' ? '可能共同控制' : '可能共同执行') +
    '</span><strong>' + esc(group.cluster_id || '') + '</strong></div><b>' + esc(group.supply_pct || '0') + '%</b></div>' +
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
  const keys=(value,names)=>value && typeof value==='object' && !Array.isArray(value) &&
    Object.keys(value).length===names.length && names.every(key=>Object.hasOwn(value,key));
  const hash=value=>typeof value==='string' && /^[0-9a-f]{64}$/.test(value);
  const bound=record?.version===1 && record.job_id===report.ca_job_id && record.mint===report.mint && hash(record.report_sha256);
  const base=['version','status','job_id','mint','report_sha256'];
  const fields=[...base,'source_url','author_handle','published_at_utc','captured_at_utc','summary','source_text_sha256',
    'capture_method','official_recognition','interaction_status','earliest_origin'];
  const post=clusterNarrativePostIdentity(record?.source_url),published=clusterNarrativeUTC(record?.published_at_utc),captured=clusterNarrativeUTC(record?.captured_at_utc);
  const valid=bound && keys(record,fields) && record.status==='BROWSER_OBSERVED_ACCOUNT_CLAIM' &&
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


function renderLaunchIdentity(report) {
  const l=report.launch_identity;
  if (!l || l.version!==1) return '';
  const p=l.pump||{},m=l.metadata||{};
  const acct=a=>a?'<code>'+esc(short(a,6,5))+'</code> <a class="link-btn compact" href="https://solscan.io/account/'+encodeURIComponent(a)+'" target="_blank" rel="noreferrer">↗</a>':'未记录';
  const checkedSlot=Number.isSafeInteger(p.slot) && p.slot>0;
  const pump=p.status==='VERIFIED_CHAIN_STATE'
    ? '<p>Pump.fun 发射：bonding curve '+acct(p.bonding_curve)+'（由 Mint 推导的 PDA，链上状态已核对）；'+(p.complete?'曲线完成标记为真，迁移状态尚未核实':'仍在曲线阶段')+'。</p><p>链上创建者字段：'+acct(p.creator)+'（创建者手续费接收地址，不等于实际控制人）。</p>'
    : p.status==='NOT_PUMP_LAUNCH' && checkedSlot && p.account_present===false && p.reason==='BONDING_CURVE_ACCOUNT_ABSENT'
      ? '<p>该槽位未找到此 Mint 的 Pump.fun bonding curve 账户。历史发射身份仍待核实。</p>'
      : p.status==='NOT_PUMP_LAUNCH' && checkedSlot && p.account_present===true && p.reason==='BONDING_CURVE_OWNER_MISMATCH'
        ? '<p>该槽位的同地址账户属于其他程序。历史发射身份仍待核实。</p>' : '<p>发射台身份读取未完成。</p>';
  const meta=m.status==='VERIFIED_CHAIN_STATE'
    ? '<p>链上元数据：'+esc((m.name||'')+' / '+(m.symbol||''))+'；元数据'+(m.is_mutable===false?'不可修改':m.is_mutable===true?'仍可被更新权限修改':'可变性未知')+'；来源 '+esc(m.source==='TOKEN_2022_TOKEN_METADATA_EXTENSION'?'Token-2022 元数据扩展':'Metaplex 元数据账户')+'。</p>'
    : '<p>链上元数据未读取到。</p>';
  return '<div class="trust-box"><strong>发射与创建者（链上状态）</strong>'+pump+meta+'</div>';
}

function renderPairedHolderBatches(c) {
  if (c.scope!=='ALL_PROVIDED_TOKEN_ACCOUNTS_AND_MINT_SUPPLY; NOT_INDEPENDENT_ENUMERATION'
      || !Array.isArray(c.batches) || !c.batches.length) return '';
  const valid=(n,min=0)=>Number.isSafeInteger(n)&&n>=min;
  let covered=0, matches=0, differences=0, missing=0;
  let sameBatches=0, sameItems=0, sameMatches=0, sameDifferences=0, sameMissing=0;
  for (const [index,b] of c.batches.entries()) {
    // These are disjoint address batches; missing or malformed audit data
    // cannot be used to construct a more precise coverage claim.
    if (!b || b.index!==index || b.address_offset!==covered || !valid(b.address_count,1)
        || !valid(b.primary_slot,1) || !valid(b.secondary_slot,1)
        || !valid(b.matches) || !valid(b.differences) || !valid(b.missing)
        || b.matches+b.differences+b.missing!==b.address_count
        || !valid(covered+b.address_count,1)) return '';
    covered+=b.address_count;matches+=b.matches;differences+=b.differences;missing+=b.missing;
    if (b.primary_slot!==b.secondary_slot) continue;
    sameBatches++;
    sameItems+=b.address_count;
    sameMatches+=b.matches;
    sameDifferences+=b.differences;
    sameMissing+=b.missing;
  }
  if (!sameBatches || covered!==c.accounts_compared || c.batches.length!==c.batches_completed
      || matches!==c.matches || differences!==c.differences || missing!==c.missing) return '';
  return '<p>双方报告同槽的批次：'+sameBatches+' 批，'+sameItems+' 项（含该批次内适用的 Mint 供给）；一致 '+sameMatches+'，差异 '+sameDifferences+'，缺失 '+sameMissing+'。各批次按自己的槽位统计，仅覆盖所列账户。</p>';
}

function renderPoolHolderSameSlot(report,sample,safeCode) {
  const pool=report.pool_vaults;
  const integer=(value,min=0)=>Number.isSafeInteger(value) && value>=min;
  const address=value=>typeof value==='string' && /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(value);
  if (!sample || sample.version!==1 || pool?.status!=='VAULT_BALANCE_SNAPSHOT' ||
      !address(sample.mint) || sample.mint!==report.mint || sample.mint!==pool.mint ||
      !address(sample.pool_address) || sample.pool_address!==pool.pool_address ||
      !integer(sample.holder_account_count,1) || sample.holder_account_count>5 ||
      !integer(pool.snapshot_slot,1)) return '';
  // Surface only a completed attempt's validated failure phase. An old
  // unbound or contradictory unavailable object is not an attempt receipt.
  if (sample.status==='UNAVAILABLE') {
    const isPrimary=sample.failure_phase==='PRIMARY';
    const isSecondary=sample.failure_phase==='SECONDARY';
    if (!(isPrimary||isSecondary) || ['secondary_slot','matches','differences','missing','pool_match']
        .some(key=>Object.hasOwn(sample,key)) ||
        (isPrimary&&Object.hasOwn(sample,'primary_slot')) ||
        (isSecondary&&(!integer(sample.primary_slot,pool.snapshot_slot) ||
          typeof sample.primary_response_sha256!=='string' ||
          !/^[a-f0-9]{64}$/.test(sample.primary_response_sha256)))) return '';
    const approved=new Set(['JOINT_BANK_INVALID','JOINT_POOL_IDENTITY_INVALID',
      'JOINT_POOL_TOKEN_PROGRAM_CHANGED','JOINT_HOLDER_LAYOUT_INVALID']);
    const reason=(safeCode(sample.reason)||approved.has(sample.reason))
      ? sample.reason : '来源未返回可核验数据';
    const code=safeCode(sample.last_source_error)?sample.last_source_error:reason;
    return '<p>池与持有人联合读取未完成：'+(isPrimary?'主来源':'第二来源')+'（'+esc(code)+'）。本次不能给出同槽结论。</p>';
  }
  if (!integer(sample.primary_slot,pool.snapshot_slot) ||
      !integer(sample.secondary_slot,sample.primary_slot) ||
      !integer(sample.matches) || !integer(sample.differences) || !integer(sample.missing) ||
      sample.matches+sample.differences+sample.missing!==sample.holder_account_count ||
      typeof sample.pool_match!=='boolean') return '';
  if (sample.primary_slot!==sample.secondary_slot) {
    return sample.status==='DIFFERENT_SLOTS'
      ? '<p>池与持有人抽样：主来源槽位 '+sample.primary_slot+'，第二来源槽位 '+sample.secondary_slot+'（未同槽）。</p>' : '';
  }
  const heading='<p>池与持有人同槽抽样：槽位 '+sample.primary_slot+'，';
  const consistent=sample.matches===sample.holder_account_count && sample.pool_match;
  if (sample.status==='SAME_SLOT_ALL_MATCH' && consistent) {
    return heading+sample.holder_account_count+' 个持有人账户及所选池两侧金库，两来源一致。</p>';
  }
  if (sample.status==='SAME_SLOT_DIFFERENCE' && !consistent) {
    return heading+'持有人账户一致 '+sample.matches+'，差异 '+sample.differences+'，缺失 '+sample.missing+'；所选池证据'+(sample.pool_match?'一致':'有差异')+'。</p>';
  }
  return '';
}
function renderIndependentCheck(report) {
  const c=report.independent_balance_check;
  if (!c || c.version!==1 || c.status==='NOT_REQUESTED') return '';
  const paired=renderPairedHolderBatches(c);
  const safeCode=v=>typeof v==='string' && /^(?:HTTP_[0-9]{3}|RPC_-?[0-9]+|RPC_JOB_(?:TIME|WIRE)_BUDGET_EXHAUSTED|RPC_RATE_LIMITED|RPC_ENVELOPE_INVALID|RPC_POOL_RESPONSE_LIMIT|RPC_HOLDER_RANK_RESPONSE_LIMIT|RPC_ERROR|TimeoutError|URLError|OSError|ValueError|JSONDecodeError|RPCError)$/.test(v);
  const poolSample=renderPoolHolderSameSlot(report,c.pool_holder_same_slot,safeCode);
  if (c.status==='UNAVAILABLE' || c.status==='PARTIAL') {
    const last=safeCode(c.last_source_error)?'最后来源错误：'+c.last_source_error+'。':'';
    return '<div class="trust-box"><strong>第二提供方余额复核</strong><p>本轮未完成（'+esc(safeCode(c.reason)?c.reason:'来源不可用')+'）。'+esc(last)+'</p>'+
      (Number.isSafeInteger(c.accounts_compared) && c.accounts_compared>0 ? '<p>已完成 '+esc(c.accounts_compared)+' 项；后续读取失败，成功批次保留在报告中，未核对账户不视为一致。</p>' : '')+paired+poolSample+'</div>';
  }
  const label={SAME_SLOT_ALL_MATCH:'同一 slot 全部一致',NEAR_TIME_ALL_MATCH:'相邻时间读取全部一致',SAME_SLOT_MISMATCH:'同一 slot 出现不一致',NEAR_TIME_DIFFERENCES:'相邻时间读取存在差异（可能是期间成交）'}[c.status]||c.status;
  const diffs=(c.rows||[]).filter(r=>r.status!=='MATCH').slice(0,8).map(r=>'<li><code>'+esc(short(r.address,6,5))+'</code> 主 '+esc(r.primary_raw??'缺')+' / 第二 '+esc(r.secondary_raw??'缺')+'</li>').join('');
  const batched=c.scope==='ALL_PROVIDED_TOKEN_ACCOUNTS_AND_MINT_SUPPLY; NOT_INDEPENDENT_ENUMERATION';
  const scope=batched ? (c.supplied_set_origin==='PRIMARY_MINT_ENUMERATION'?'Mint 供给 + 主来源枚举的全部账户':'Mint 供给 + 本轮提供的地址') : 'Mint 供给 + 最大代币账户';
  const slots=batched ? '逐批实际 slot 见报告；各批次可能来自不同时点。' : 'slot '+esc(c.primary_slot)+' / '+esc(c.secondary_slot)+'。';
  const e=c.independent_account_set;
  const enumerationStatus={SAME_SLOT_MATCH:'同一 finalized slot 枚举一致',SAME_SLOT_DIFFERENCE:'同一 finalized slot 枚举冲突',DIFFERENT_SLOTS:'两次枚举来自不同 slot',UNAVAILABLE:'来源未返回可核验结果'};
  const enumeration=e && Object.hasOwn(enumerationStatus,e.status)
    ? '第二来源独立枚举：'+enumerationStatus[e.status]+(Number.isSafeInteger(e.secondary_slot)?'。主 / 第二 slot '+e.primary_slot+' / '+e.secondary_slot+'，仅主源 '+(e.only_primary||[]).length+'，仅第二源 '+(e.only_secondary||[]).length+'，余额或 Owner 有差异 '+(e.changed_owner_or_raw||[]).length:'')+(safeCode(e.last_source_error)?'（'+e.last_source_error+'）':'')+'。'
    : '当前结果来自逐地址复核，独立枚举结果尚未取得。';
  return '<div class="trust-box"><strong>第二提供方余额复核（'+esc(c.secondary_provider)+'）</strong><p>'+esc(label)+'：比对 '+esc(c.accounts_compared)+' 项（'+scope+'），一致 '+esc(c.matches)+'，差异 '+esc(c.differences)+'，缺失 '+esc(c.missing)+'；'+slots+'</p>'+paired+poolSample+'<p>'+esc(enumeration)+' 相邻时间一致不能证明原子同快照一致。</p>'+(diffs?'<ul>'+diffs+'</ul>':'')+'</div>';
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

function clusterNarrativePages(narrative) {
  const pages=Array.isArray(narrative?.evidence) ? narrative.evidence : [];
  return [...pages,narrative?.origin?.creator_website_evidence].filter(row=>
    row?.classification==='THIRD_PARTY_CLAIM' && typeof row.excerpt==='string' && row.excerpt.trim() &&
    clusterNarrativeDigest(row.response_sha256) && clusterPublicEvidenceUrl(row.source_url));
}

function clusterNarrativeHeadline(report, offerLocalTranslation) {
  const narrative=report.narrative;
  const origin=narrative?.origin?.version===1 ? narrative.origin : null;
  const posts=clusterNarrativePosts(origin);
  const pages=clusterNarrativePages(narrative);
  const creator=origin?.creator_metadata;
  const metadata=typeof creator?.description==='string' && clusterNarrativeDigest(creator.response_sha256)
    ? creator.description.trim() : '';
  const postSources=posts.filter(post=>[
    'LINKED_BY_CREATOR_METADATA','LINKED_BY_MARKET_SOCIAL','LINKED_BY_READ_PAGE',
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
    (translatable && globalThis.Translator?.create ? clusterStoryTranslationControls() : '')+interaction;
  return (story ? '<div>'+story+'</div>' : '')+
    '<p class="cluster-story-claim"><strong>CA 认领</strong> <span>'+(confirmed ? '已核实' : '未核实')+'</span>'+
    (confirmed ? ' '+clusterSourceLink(clusterPublicEvidenceUrl(claim.source_url),'认领原帖') : '')+'</p>';
}

// Explicit source-language choice also works when Chrome's detector is missing.
const CLUSTER_STORY_LANGUAGES={
  en:'英语',ja:'日语',ko:'韩语',th:'泰语',es:'西班牙语',fr:'法语',de:'德语',ru:'俄语',
  ar:'阿拉伯语',bg:'保加利亚语',bn:'孟加拉语',cs:'捷克语',da:'丹麦语',el:'希腊语',
  fi:'芬兰语',he:'希伯来语',hi:'印地语',hr:'克罗地亚语',hu:'匈牙利语',id:'印度尼西亚语',
  it:'意大利语',kn:'卡纳达语',lt:'立陶宛语',lv:'拉脱维亚语',mr:'马拉地语',ms:'马来语',
  nl:'荷兰语',no:'挪威语',pl:'波兰语',pt:'葡萄牙语',ro:'罗马尼亚语',sk:'斯洛伐克语',
  sl:'斯洛文尼亚语',sv:'瑞典语',ta:'泰米尔语',te:'泰卢固语',tr:'土耳其语',uk:'乌克兰语',
  vi:'越南语',
};

function clusterStoryTranslationControls() {
  const languages=Object.entries(CLUSTER_STORY_LANGUAGES).map(([code,label])=>
    '<option value="'+code+'">'+label+'</option>').join('');
  return '<div id="cluster-story-translate-controls" class="cluster-story-source" hidden>'+
    '<label for="cluster-story-language">原文语言</label> '+
    '<select id="cluster-story-language"><option value="">请选择</option>'+languages+'</select> '+
    '<button id="cluster-story-translate" class="link-btn compact" type="button">在本机翻译</button>'+
    '<p>首次使用可能下载 Chrome 语言包。原文不会发送给翻译服务。</p>'+
    '<p id="cluster-story-translate-status" role="status"></p></div>';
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

function bindClusterStoryTranslation(report, text) {
  const controls=$('cluster-story-translate-controls'), button=$('cluster-story-translate');
  const language=$('cluster-story-language'), status=$('cluster-story-translate-status');
  const headline=$('cluster-story-translation');
  if (!globalThis.Translator?.create || !controls || !button || !language || !status || !headline) return;
  // Compare the DOM node as well as the report: the same report may be rendered twice.
  const active=()=>clusterVisibleReport===report && $('cluster-story-translate')===button;
  let chosen=false;
  language.addEventListener('change',()=>{chosen=true;});
  button.addEventListener('click', async()=>{
    if (!active() || button.disabled) return;
    const sourceLanguage=language.value;
    if (!Object.hasOwn(CLUSTER_STORY_LANGUAGES,sourceLanguage)) {
      status.textContent='请先选择原文语言。';
      return;
    }
    chosen=true;
    button.disabled=language.disabled=true;
    status.textContent='正在准备本机翻译…';
    let translator;
    try {
      // Invoke create directly in the click event, before awaiting anything.
      translator=await globalThis.Translator.create({sourceLanguage,targetLanguage:'zh',monitor(m){
        m.addEventListener('downloadprogress',e=>{
          if (!active() || !button.disabled || !Number.isFinite(e.loaded)) return;
          const percent=Math.max(0,Math.min(100,Math.floor(e.loaded*100)));
          status.textContent='Chrome 语言包下载 '+percent+'%';
        });
      }});
      if (!active()) return;
      status.textContent='正在本机翻译…';
      const translated=await translator.translate(text);
      if (!active()) return;
      status.textContent=writeClusterStoryTranslation(headline,translated) ? '已在本机翻译。' : '未得到中文译文，可查看原文。';
    } catch (_) {
      if (active()) status.textContent='此浏览器未能完成本机翻译。可重试或查看原文。';
    } finally {
      try { translator?.destroy?.(); } catch (_) {}
      if (active()) button.disabled=language.disabled=false;
    }
  });
  controls.hidden=false;
  void translateClusterStory(report,text,{
    active:()=>active() && !chosen,
    onLanguage:code=>{if (!language.value && Object.hasOwn(CLUSTER_STORY_LANGUAGES,code)) language.value=code;},
    onTranslated:()=>{controls.hidden=true;},
  });
}

async function translateClusterStory(report, text, context={}) {
  const detection=globalThis.LanguageDetector, translation=globalThis.Translator;
  if (!detection || !translation) return;
  const active=context.active || (()=>clusterVisibleReport===report);
  let detector, translator;
  try {
    // Background translation is restricted to models already available.
    if (await detection.availability()!=='available' || !active()) return;
    detector=await detection.create();
    if (!active()) return;
    const [result]=await detector.detect(text);
    if (!result || !(result.confidence>=0.8) || typeof result.detectedLanguage!=='string' ||
        !/^[a-zA-Z]{2,3}(?:-[a-zA-Z]{2,8})?$/.test(result.detectedLanguage) ||
        /^zh(?:-|$)/i.test(result.detectedLanguage) || !active()) return;
    context.onLanguage?.(result.detectedLanguage);
    const options={sourceLanguage:result.detectedLanguage,targetLanguage:'zh'};
    if (await translation.availability(options)!=='available' || !active()) return;
    translator=await translation.create(options);
    if (!active()) return;
    const translated=await translator.translate(text);
    if (active() && writeClusterStoryTranslation($('cluster-story-translation'),translated)) {
      context.onTranslated?.();
    }
  } catch (_) {
    // Keep the original source link and any previously verified Chinese theme.
  } finally {
    try { detector?.destroy?.(); } catch (_) {}
    try { translator?.destroy?.(); } catch (_) {}
  }
}

function renderNarrativeOrigin(report) {
  const origin=report.narrative?.origin;
  if (origin?.version!==1) return '';
  const creator=origin.creator_metadata;
  const description=typeof creator?.description==='string' && clusterNarrativeDigest(creator.response_sha256)
    ? creator.description.trim() : '';
  const linkLabels={website:'项目网站',twitter:'社交账号',telegram:'社群',createdOn:'发行页面'};
  const links=Object.entries(creator?.links||{}).filter(([key])=>Object.hasOwn(linkLabels,key))
    .map(([key,url])=>clusterSourceLink(clusterPublicEvidenceUrl(url),linkLabels[key])).join(' ');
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
  const pages=clusterNarrativePages(report.narrative);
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

function renderNarrativeAttempts(report) {
  const attempts=Array.isArray(report.narrative?.attempts) ? report.narrative.attempts : [];
  if (!attempts.length) return '';
  const rows=attempts.map(row=>{
    const url=clusterPublicEvidenceUrl(row.source_url);
    const code=/^HTTP_[0-9]{3}$/.test(row.reason || '') ? row.reason.replace('_',' ') : '';
    return '<li>'+esc(url ? new URL(url).hostname : '来源')+'：'+
      esc(row.status==='CLAIM_READ' ? '已读取' : code || '未取得内容')+'</li>';
  }).join('');
  return '<details><summary>叙事来源读取记录</summary><ul>'+rows+'</ul></details>';
}

function renderPoolReserveModel(r) {
  const m=r.effective_reserves,t=r.target || {},q=r.quote || {};
  if (!m) return '<div class="cluster-pool-reserves"><p>此报告未计算协议储备；读取历史报告不会补算或重采。</p></div>';
  const heading='<div class="cluster-pool-reserves"><strong>按协议文档推导的储备</strong>';
  const integer=v=>typeof v==='string' && /^-?(0|[1-9][0-9]{0,38})$/.test(v);
  const number=v=>typeof v==='string' && v.length<=400 && /^(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:E[+-]?[0-9]+)?$/i.test(v);
  const identity=m.version===1 && m.formula==='PUMPSWAP_SIGNED_VQR_V1' && m.target_mint===t.mint && m.quote_mint===q.mint &&
    m.protocol_base_mint!==m.protocol_quote_mint && [t.mint,q.mint].includes(m.protocol_base_mint) && [t.mint,q.mint].includes(m.protocol_quote_mint);
  const base=m.protocol_base_mint===t.mint?t:q,quote=m.protocol_quote_mint===t.mint?t:q;
  const fields=['base_raw','quote_vault_raw','virtual_quote_raw','waiting_fees_raw','real_quote_raw','effective_quote_raw','boost_component_raw'];
  let arithmetic=false;
  if (identity && fields.every(k=>integer(m[k]))) {
    const n=k=>BigInt(m[k]),max=18446744073709551615n;
    arithmetic=m.base_raw===base.raw && m.quote_vault_raw===quote.raw &&
      m.base_decimals===base.decimals && m.quote_decimals===quote.decimals &&
      Number.isInteger(base.decimals) && base.decimals>=0 && base.decimals<=255 && Number.isInteger(quote.decimals) && quote.decimals>=0 && quote.decimals<=255 &&
      n('waiting_fees_raw')>=0n && n('real_quote_raw')>=0n && n('effective_quote_raw')>=0n && n('effective_quote_raw')<=max &&
      n('boost_component_raw')>=0n && n('real_quote_raw')===n('quote_vault_raw')-n('waiting_fees_raw') &&
      n('effective_quote_raw')===n('quote_vault_raw')+n('virtual_quote_raw') && n('boost_component_raw')===n('virtual_quote_raw')+n('waiting_fees_raw');
  }
  if (!identity || !arithmetic || !['DERIVED_PROTOCOL_RESERVES','ARITHMETIC_ONLY'].includes(m.status))
    return heading+'<p>协议储备证据不完整或不一致，未输出推导值与比值；原始余额另列。</p></div>';
  const scaled=raw=>{
    const negative=raw.startsWith('-'),digits=(negative?raw.slice(1):raw).padStart(m.quote_decimals+1,'0');
    return (negative?'-':'')+(m.quote_decimals?digits.slice(0,-m.quote_decimals)+'.'+digits.slice(-m.quote_decimals):digits);
  };
  const labels={quote_vault_raw:'计价币金库余额',waiting_fees_raw:'待提取协议及创建者费用',virtual_quote_raw:'有符号虚拟储备',real_quote_raw:'真实计价币储备',boost_component_raw:'boost 储备分量',effective_quote_raw:'有效计价币储备'};
  const rows=Object.entries(labels).map(([key,label])=>'<tr><td>'+label+'</td><td>'+esc(m[key])+'</td><td>'+esc(scaled(m[key]))+'</td></tr>').join('');
  const defaults=Array.isArray(m.documented_zero_defaults)?m.documented_zero_defaults.filter(k=>['virtual_quote_reserves','protocol_fees','creator_fees'].includes(k)):[];
  const ratio=m.status==='DERIVED_PROTOCOL_RESERVES' && BigInt(m.base_raw)>0n && BigInt(m.effective_quote_raw)>0n && number(m.effective_quote_per_target) && Number.isFinite(Number(m.effective_quote_per_target)) && Number(m.effective_quote_per_target)>0?m.effective_quote_per_target:null;
  const ratioText=m.status==='ARITHMETIC_ONLY'?'Token-2022 或冻结状态的经济影响未核实，只列算术，不展示储备比值':m.ratio_reason==='ZERO_POOL_SIDE'?'池子至少一侧为零，不展示储备比值':'储备比值未核实';
  return heading+'<p>有效储备 = 金库余额 + 有符号虚拟储备；不再重复减去待提取费用。真实储备 = 金库余额 - 待提取费用；boost 分量 = 虚拟储备 + 待提取费用。</p>'+
    '<p>协议基础币 '+esc(m.protocol_base_mint)+' / 协议计价币 '+esc(m.protocol_quote_mint)+'；计价币精度 '+esc(m.quote_decimals)+'。协议方向与报告目标币方向分别保留。</p>'+
    '<div class="holder-table-wrap"><table class="holder-table"><thead><tr><th>计价币口径</th><th>原始整数</th><th>数量</th></tr></thead><tbody>'+rows+'</tbody></table></div>'+
    (defaults.length?'<p>文档约定的零默认值：'+esc(defaults.join(' / '))+'；原始缺失字段仍保留为未知。</p>':'')+
    (ratio?'<p>协议储备比值（报告计价币 / 目标币）：'+esc(ratio)+'；不含下单规模、费用或价格冲击。</p>':'<p>'+ratioText+'</p>')+
    '<p>仅按固定协议文档推导，未独立验证已部署程序二进制、美元估值或索引同快照；本项不能作为可执行报价或流动性安全结论。</p>'+
    '<a class="link-btn compact" href="https://github.com/pump-fun/pump-public-docs/blob/main/docs/VIRTUAL_QUOTE_RESERVES_FEE_ADJUSTMENT.md" target="_blank" rel="noreferrer">官方费用与虚拟储备文档</a></div>';
}

function renderPoolQuoteComparison(r,market) {
  const c=r.market_comparison;
  if (!c) return '';
  const m=r.effective_reserves || {},i=market.independent_market || {},pair=market.main_pair || {};
  const heading='<div class="cluster-pool-ratio-comparison"><strong>同池币对报价参考对照</strong>';
  const fields={BASE:'base_token_price_quote_token',QUOTE:'quote_token_price_base_token'};
  const hash=v=>typeof v==='string' && /^[0-9a-f]{64}$/.test(v);
  const received=v=>typeof v==='number' && Number.isFinite(v) && v>0?v:null;
  const numeric=v=>typeof v==='string' && v.length<=800 && /^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:E[+-]?[0-9]+)?$/i.test(v);
  const valid=c.version===1 && c.status==='UNALIGNED_RATIO_COMPARISON' && c.mint===r.mint && c.pool_address===r.pool_address &&
    c.quote_address===r.quote.mint && c.pool_address===pair.pair_address && c.quote_address===pair.quote_address &&
    c.same_chain_snapshot===false && c.provider_asof==='UNVERIFIED' && c.price_basis_alignment==='UNVERIFIED' &&
    m.status==='DERIVED_PROTOCOL_RESERVES' && m.formula==='PUMPSWAP_SIGNED_VQR_V1' && m.target_mint===r.mint && m.quote_mint===r.quote.mint && c.model_quote_per_target===m.effective_quote_per_target &&
    i.status==='OK' && i.attempted===true && i.source==='GECKOTERMINAL_PUBLIC_API' && i.mint===r.mint && i.quote_address===r.quote.mint && i.pool_address===r.pool_address &&
    typeof c.indexer_field==='string' && ['base_token_price_quote_token','quote_token_price_base_token'].includes(c.indexer_field) && c.indexer_field===fields[i.target_orientation] && c.indexer_field===i.price_quote_units_field && c.indexer_quote_per_target===i.price_quote_units &&
    c.chain_result_received_at===received(r.observed_at) && c.indexer_result_received_at===received(i.observed_at) &&
    c.retrieval_gap_seconds===(received(r.observed_at)!==null && received(i.observed_at)!==null?Math.abs(r.observed_at-i.observed_at):null) &&
    c.snapshot_slot===r.snapshot_slot && hash(c.chain_response_sha256) && c.chain_response_sha256===r.response_sha256 &&
    hash(c.indexer_response_sha256) && c.indexer_response_sha256===i.response_sha256 &&
    [c.model_quote_per_target,c.indexer_quote_per_target,c.difference_indexer_minus_model,c.difference_pct_of_model].every(numeric);
  if (!valid) {
    const reasons={DIRECT_QUOTE_RATIO_UNAVAILABLE:'直接币对报价字段缺失或无效；未改用 USD 或 native currency 推算',MODEL_RATIO_UNVERIFIED:'协议储备比值尚未核实，未对照报价',INDEXER_UNIT_UNVERIFIED:'独立来源币对报价单位未核实'};
    return heading+'<p>'+esc(reasons[c.reason] || '池子、币对、来源或模型证据不完整，未展示差异')+'</p></div>';
  }
  const when=v=>typeof v==='number' && Number.isFinite(v) && v>0 ? new Date(v*1000).toLocaleString('zh-CN') : '未记录';
  return heading+'<p>单位 '+esc(c.quote_address)+' / '+esc(c.mint)+'；同一池子 '+esc(c.pool_address)+'。</p>'+
    '<div class="holder-table-wrap"><table class="holder-table"><thead><tr><th>协议储备比值</th><th>GeckoTerminal 直接币对报价</th><th>索引减协议</th><th>相对协议差异</th></tr></thead><tbody><tr><td>'+esc(c.model_quote_per_target)+'</td><td>'+esc(formatUnitPrice(c.indexer_quote_per_target))+'</td><td>'+esc(formatUnitPrice(c.difference_indexer_minus_model,{signed:true}))+'</td><td>'+esc(c.difference_pct_of_model)+'%</td></tr></tbody></table></div>'+
    '<p>链上账户结果 slot '+esc(c.snapshot_slot)+'；结果读取 '+esc(when(c.chain_result_received_at))+' / 索引结果读取 '+esc(when(c.indexer_result_received_at))+'；读取间隔 '+esc(typeof c.retrieval_gap_seconds==='number' && Number.isFinite(c.retrieval_gap_seconds)?c.retrieval_gap_seconds+' 秒':'未记录')+'。</p>'+
    '<p>读取结果可能来自缓存；区块时间、provider as-of 与价格计算口径未核实。相同数值也不能证明同一行情快照，差异不能直接判定来源错误。美元估值和可执行报价未核实。</p></div>';
}

function renderPumpLpSupply(r) {
  const lp=r.lp_supply_evidence;
  if (!lp || r.protocol!=='PUMPSWAP' || r.pool_program!=='pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA') return '';
  const u64=value=>typeof value==='string' && /^(0|[1-9][0-9]{0,19})$/.test(value) &&
    BigInt(value)<=18446744073709551615n;
  const valid=lp.version===1 && lp.status==='SUPPLY_OBSERVED' &&
    lp.scope==='SAME_FINALIZED_SLOT_SUPPLY_OBSERVATION_NOT_BURN_OR_LOCK' &&
    lp.pool_address===r.pool_address && lp.snapshot_slot===r.snapshot_slot &&
    clusterNarrativeDigest(lp.response_sha256) && lp.response_sha256===r.response_sha256 &&
    lp.layout_reference_blob==='d907b16a91f035aeb3c3182bfa0972a91bf23a86' &&
    lp.burn_attribution==='UNVERIFIED' && lp.lock_status==='UNVERIFIED' &&
    seriesAddress(lp.lp_mint) && ![r.pool_address,r.target.mint,r.quote.mint,r.target.vault,r.quote.vault].includes(lp.lp_mint) &&
    lp.token_program==='TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb' &&
    u64(lp.pool_counter_raw) && u64(lp.mint_supply_raw) &&
    (BigInt(lp.pool_counter_raw)-BigInt(lp.mint_supply_raw)).toString()===lp.counter_minus_mint_supply_raw;
  const details=valid ? '<p>LP Mint '+esc(lp.lp_mint)+'；同批 finalized slot '+esc(lp.snapshot_slot)+
    '。池内计数：'+esc(lp.pool_counter_raw)+'；Mint 供应量：'+esc(lp.mint_supply_raw)+
    '；计数减供应量：'+esc(lp.counter_minus_mint_supply_raw)+'。以上均为原始整数。</p>'
    : '<p>缺少可绑定到本池、同一槽位的 LP Mint 供应量凭证。</p>';
  return '<div class="cluster-pool-lp"><strong>PumpSwap LP 供应观测</strong>'+details+
    '<p>锁仓与销毁归因未核实。供应量差不能证明具体销毁、锁仓比例或 LP 持有人。</p></div>';
}

function renderMeteoraPoolLock(report) {
  const r=report.pool_vaults, m=report.market, pair=m?.main_pair, e=r?.pool_lock_evidence;
  const program='cpamdpZCGKUy5JxQXB4dcpGPiikHawvSWAd6mEn1sGG';
  if (!e || r.protocol!=='METEORA_DAMM_V2' || r.pool_program!==program ||
      r.status!=='INCOMPLETE_EVIDENCE' || r.reason!=='VAULTS_NOT_VERIFIED_FOR_METEORA_DAMM_V2') return '';
  const u128=value=>typeof value==='string' && /^(0|[1-9][0-9]{0,38})$/.test(value) && BigInt(value)<(1n<<128n);
  if (e.version!==1 || e.status!=='PERMANENT_LOCK_AGGREGATE_OBSERVED' ||
      e.scope!=='NATIVE_POOL_LIQUIDITY_UNITS_NOT_VAULT_BALANCES_OR_POSITION_RIGHTS' ||
      e.pool_program!==program || e.commitment!=='finalized' ||
      e.layout_reference_blob!=='2a9ab1d5f48a485c946d786a5ea9d324d94752eb' || ![0,1].includes(e.layout_version) ||
      !clusterNarrativeDigest(e.response_sha256) || m?.status!=='OK' || m?.source!=='DEXSCREENER_API' ||
      r.mint!==report.mint || m.mint!==report.mint || pair?.base_address!==report.mint ||
      r.pool_address!==pair?.pair_address || e.pool_address!==r.pool_address ||
      e.target_mint!==report.mint || e.quote_mint!==pair?.quote_address ||
      ![e.pool_address,e.target_mint,e.quote_mint].every(seriesAddress) ||
      new Set([e.pool_address,e.target_mint,e.quote_mint]).size!==3 ||
      !Number.isSafeInteger(e.snapshot_slot) || e.snapshot_slot<=0 || e.snapshot_slot!==r.discovery_slot ||
      !u128(e.liquidity_raw) || !u128(e.permanent_lock_liquidity_raw) ||
      BigInt(e.permanent_lock_liquidity_raw)>BigInt(e.liquidity_raw)) return '';
  return '<div class="trust-box cluster-pool-lp"><strong>Meteora DAMM v2 永久锁仓</strong>'+
    '<p>池账户记录的永久锁定流动性：'+esc(e.permanent_lock_liquidity_raw)+'；池流动性字段：'+esc(e.liquidity_raw)+
    '。均为协议原生整数单位。finalized slot '+esc(e.snapshot_slot)+'。</p>'+
    '<p>不是代币数量或金额，不代表金库中可提资金的比例。未核实各仓位、费用权利、代币销毁或金库余额。</p></div>';
}

function renderPoolVaults(report) {
  const r=report.pool_vaults;
  if (!r || r.status==='NOT_REQUESTED') return '';
  const market=report.market || {},pair=market.main_pair || {},t=r.target || {},q=r.quote || {};
  const valid=r.status==='VAULT_BALANCE_SNAPSHOT' && r.mint===report.mint && market.mint===report.mint &&
    market.status==='OK' && market.source==='DEXSCREENER_API' && r.pool_address===pair.pair_address &&
    t.mint===report.mint && t.mint===pair.base_address && q.mint===pair.quote_address && t.vault!==q.vault &&
    t.authority===(r.vault_authority || r.pool_address) && q.authority===(r.vault_authority || r.pool_address) && Number.isSafeInteger(r.snapshot_slot) && r.snapshot_slot>0;
  const reasons={UNSUPPORTED_POOL_PROGRAM:'所选池程序尚未支持，未读取其他池子',RPC_UNAVAILABLE:'链上账户读取失败',RESPONSE_LIMIT:'响应超过本轮上限',VAULTS_NOT_VERIFIED_FOR_METEORA_DAMM_V2:'此池未核实交易金库余额'};
  const rows=valid ? [t,q].map((v,i)=>'<tr><td>'+(i?'计价币':'目标币')+'</td><td>'+esc(v.mint)+'</td><td>'+esc(v.vault)+'</td><td>'+esc(v.raw)+'</td><td>'+esc(v.decimals)+'</td><td>'+esc(v.quantity)+'</td></tr>').join('') : '';
  return '<div class="trust-box cluster-pool-vaults"><strong>池子原始金库余额</strong><p>仅覆盖所选池。原始余额比值未扣累计费用、未纳入虚拟储备或 Token-2022 调整；美元价格、美元流动性、可执行报价与索引同快照对齐均未核实。</p>'+
    (valid ? '<p>finalized slot '+esc(r.snapshot_slot)+'；发现池 slot '+esc(r.discovery_slot)+'。minContextSlot 只设下界，批次实际 slot 另行记录。</p><div class="holder-table-wrap"><table class="holder-table"><thead><tr><th>方向</th><th>Mint</th><th>金库</th><th>原始整数余额</th><th>精度</th><th>数量</th></tr></thead><tbody>'+rows+'</tbody></table></div><p>计价币 / 目标币原始余额比值：'+esc(r.raw_vault_quote_per_target)+'；这项比值不作为市场价格。</p><p>状态限制：'+esc((r.flags || []).join(' / ') || '无附加状态标记')+'</p>' + renderPoolReserveModel(r) + renderPoolQuoteComparison(r,market) + renderPumpLpSupply(r) : '<p>'+esc(reasons[r.reason] || '池子或金库证据不完整，未输出余额比值')+'</p>')+'</div>'+renderMeteoraPoolLock(report);
}

function renderMarketComparison(market,mint) {
  const c=market.comparison;
  if (!c || typeof c!=='object') return '';
  const independent=market.independent_market || {},pair=market.main_pair || {};
  const valid=['INDEXER_SNAPSHOTS_COMPARED','PARTIAL_INDEXER_SNAPSHOTS'].includes(c.status) && independent.status==='OK' &&
    c.mint===mint && c.pool_address===pair.pair_address && c.quote_address===pair.quote_address &&
    independent.mint===mint && independent.pool_address===c.pool_address && independent.quote_address===c.quote_address;
  const labels={price_usd:'目标币 USD 价格',pool_liquidity_usd:'主池 USD 价值'};
  const rows=valid ? Object.entries(labels).map(([id,label])=>{
    const row=(c.metrics || {})[id] || {};
    const difference=row.status==='COMPARED' ? row.difference : null;
    const percent=row.status==='COMPARED' && row.difference_pct_of_primary!=='UNRESOLVED' ? row.difference_pct_of_primary : null;
    const display=(value,missing,signed=false)=>id==='price_usd'
      ? formatUnitPrice(value,{missing,signed}) : value ?? missing;
    return '<tr><td>'+label+'</td><td>'+esc(display(row.primary,'未提供'))+'</td><td>'+esc(display(row.independent,'未提供'))+'</td><td>'+esc(display(difference,'未核实',true))+'</td><td>'+esc(percent==null?'未核实':percent+'%')+'</td></tr>';
  }).join('') : '';
  const timeText=value=>{const n=Number(value);return Number.isFinite(n)&&n>0&&n<4102444800 ? new Date(n*1000).toLocaleString('zh-CN') : '未记录';};
  const reasons={PRIMARY_POOL_IDENTITY_UNVERIFIED:'主来源池子身份未核实，未请求第二来源',POOL_IDENTITY_MISMATCH:'第二来源返回另一池子',TOKEN_MEMBERSHIP_MISMATCH:'第二来源交易对成员不一致',RESPONSE_LIMIT:'第二来源响应超过本轮上限',NETWORK_OR_RESPONSE_INVALID:'第二来源读取或响应异常',IDENTITY_INVALID:'池子或代币地址无效'};
  const reason=reasons[independent.reason] || (/^HTTP_[0-9]{3}$/.test(independent.reason || '')?'第二来源返回 '+independent.reason:'独立来源身份未核实');
  const gap=Number(c.retrieval_gap_seconds);
  return '<div class="trust-box cluster-market-comparison"><strong>同池索引来源对照</strong><p>DexScreener / GeckoTerminal。读取时间不等于行情观测时间，尚未核对链上池子储备或独立持有人来源；差异不代表安全或可买。</p>'+
    (valid ? '<p>同池 '+esc(c.pool_address)+'；DexScreener 读取 '+esc(timeText(market.observed_at))+' / GeckoTerminal 读取 '+esc(timeText(independent.observed_at))+'；读取间隔 '+esc(c.retrieval_gap_seconds!=null&&Number.isFinite(gap)?gap+' 秒':'未记录')+'。市值/FDV、主池价值和多池合计不混用。</p><div class="holder-table-wrap"><table class="holder-table"><thead><tr><th>口径</th><th>DexScreener</th><th>GeckoTerminal</th><th>后者减前者</th><th>相对前者</th></tr></thead><tbody>'+rows+'</tbody></table></div>' : '<p>'+esc(reason)+'</p>')+'</div>';
}

function renderHolderClassificationGaps(report) {
  const c=report.coverage?.holder_classification_gaps;
  if (!c || c.version!==1) return '';
  const keys=['observation_records','unique_owner_signatures','unique_signatures','affected_owners','unscoped_records'];
  const reasons=c.reason_counts;
  const valid=keys.every(k=>Number.isSafeInteger(c[k]) && c[k]>=0) && c.observation_records>=c.unique_owner_signatures &&
    c.unique_owner_signatures>=c.unique_signatures && c.unique_owner_signatures>=c.affected_owners && c.unscoped_records===0 &&
    reasons && typeof reasons==='object' && !Array.isArray(reasons) &&
    Object.values(reasons).every(n=>Number.isSafeInteger(n) && n>=0) &&
    Object.values(reasons).reduce((a,b)=>a+b,0)===c.unique_owner_signatures;
  const title='<div class="trust-box"><strong>已读交易分类缺口</strong>';
  if (!valid) return title+'<p>分类缺口统计尚未核实，保留各账户的未知状态。</p></div>';
  if (!c.observation_records) return '';
  const labels={WALLET_NOT_SIGNER_AUTHORITY_UNPROVEN:'签名授权尚未证明',AMBIGUOUS_USER_EXCHANGE_ASSETS:'多资产交换含义未明确',
    WALLET_NOT_REFERENCED:'Owner 未出现在消息键中',INSUFFICIENT_MARKET_EXCHANGE_EVIDENCE:'市场交换证据不足'};
  const rows=Object.entries(reasons).map(([reason,n])=>'<li>'+esc(labels[reason] || '其他未分类原因')+'：'+esc(n)+'</li>').join('');
  return title+'<p>'+esc(c.observation_records)+' 条观察记录，去重为 '+esc(c.unique_owner_signatures)+' 个 Owner／签名组合、'+esc(c.unique_signatures)+' 个不同签名，涉及 '+esc(c.affected_owners)+' 个 Owner。</p><ul>'+rows+'</ul><p>分类不明不等于 RPC 失败；每个 Owner 独立保留缺口，未升级为完整首买。</p></div>';
}

function renderHistoryResolutions(report) {
  const rows=report.coverage?.holder_classification_resolutions;
  if (!Array.isArray(rows) || !rows.length) return '';
  const labels={PASSIVE_TOKEN_OWNER_RECEIPT:'代币 Owner 的被动转入',TARGET_MINT_TWO_TOKEN_EXCHANGE:'目标币与另一代币的交换'};
  const valid=rows.every(r=>r && Object.hasOwn(labels,r.reason) && r.mint===report.mint &&
    typeof r.owner==='string' && /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(r.owner) &&
    typeof r.signature==='string' && r.signature.length>0 && r.signature.length<=128 &&
    /^[a-f0-9]{64}$/.test(r.raw_transaction_sha256 || '')) &&
    new Set(rows.map(r=>r.owner+'|'+r.signature)).size===rows.length;
  if (!valid) return '<div class="trust-box"><p>补充分类记录尚未核实，保留原分类缺口。</p></div>';
  return '<div class="trust-box"><strong>已补充的账户历史分类</strong><p>'+Object.entries(labels).map(([reason,label])=>
    esc(label)+' '+rows.filter(r=>r.reason===reason).length+' 条').join('；')+
    '。被动转入不作为买入或授权；非标准币对不折算美元，也不作为精确买入成本。其余分类缺口继续单独列明。</p></div>';
}

function renderTransactionBatchEvidence(report) {
  const stats=report.coverage?.transaction_batch_transport;
  if (!stats || !['http_batch_attempts','transaction_subrequests','fallbacks'].every(k=>Number.isSafeInteger(stats[k]) && stats[k]>=0)) return '';
  return '<div class="trust-box"><strong>完整交易批量读取</strong><p>HTTP 批次 '+esc(stats.http_batch_attempts)+
    ' 次，交易子请求 '+esc(stats.transaction_subrequests)+' 项，回退 '+esc(stats.fallbacks)+
    ' 次。减少网络往返，不减少历史范围；每笔原始结果仍分别记录，失败项按原读取路径恢复。</p></div>';
}

function renderHistoricalAccountEvidence(report) {
  if (!Array.isArray(report.historical_account_evidence)) return '';
  const allEvidence=report.historical_account_evidence.filter(r=>r && typeof r==='object');
  const evidence=allEvidence.slice(0,20);
  const retention=report.coverage?.historical_account_retention;
  const countKeys=['raw_valid_observations','retained_observations','compacted_observations','limit_rejected_observations','represented_owner_accounts'];
  const validBalance=r=>typeof r.raw==='string' && /^[0-9]{1,20}$/.test(r.raw) && BigInt(r.raw)<=18446744073709551615n && Number.isInteger(r.decimals) && r.decimals>=0 && r.decimals<=255 &&
    (report.decimals==null || (Number.isInteger(report.decimals) && r.decimals===report.decimals)) &&
    (r.closure_at_transaction_end!=='CONFIRMED_CLOSED_AT_TRANSACTION_END' || r.balance_phase==='pre');
  const validRetention=retention && retention.version===1 && retention.mode==='OLDEST_VALID_PER_OWNER_ACCOUNT_PHASE_CLOSURE_STATUS' && retention.complete_history===false && retention.max_observations===200 &&
    countKeys.every(k=>Number.isSafeInteger(retention[k]) && retention[k]>=0) &&
    retention.raw_valid_observations===retention.retained_observations+retention.compacted_observations+retention.limit_rejected_observations &&
    retention.retained_observations<=200 && retention.retained_observations===allEvidence.length && allEvidence.length===report.historical_account_evidence.length &&
    (retention.limit_rejected_observations===0 || retention.retained_observations===200) &&
    allEvidence.every(r=>typeof r.owner==='string' && typeof r.account==='string' && /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(r.owner) && /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(r.account) && r.mint===report.mint && Number.isSafeInteger(r.slot) && r.slot>0 && /^[a-f0-9]{64}$/.test(r.response_sha256 || '') && typeof r.signature==='string' && r.signature.length>0 && r.signature.length<=128 && ['pre','post'].includes(r.balance_phase) && ['NOT_PROVEN','CONFIRMED_CLOSED_AT_TRANSACTION_END'].includes(r.closure_at_transaction_end) && validBalance(r)) &&
    retention.represented_owner_accounts===new Set(allEvidence.map(r=>r.owner+'|'+r.account)).size &&
    new Set(allEvidence.map(r=>[r.owner,r.account,r.balance_phase,r.closure_at_transaction_end].join('|'))).size===allEvidence.length;
  const retentionText=validRetention ? '<p>有效来源观察 '+retention.raw_valid_observations+' 条，保留 '+retention.retained_observations+' 条代表证据，覆盖 '+retention.represented_owner_accounts+' 个 Owner／账户身份；同类账户状态观察压缩 '+retention.compacted_observations+' 条，容量拒绝 '+retention.limit_rejected_observations+' 条，上限 200 条。较早绑定与关闭证明分别保留；代表样本不等于完整账户历史或真实首买。</p>' :
    retention ? '<p>历史证据保留摘要未通过核对，以下按原记录显示；历史完整性仍未核实。</p>' : '<p>此历史报告未记录代表证据保留策略，按原记录显示；不能补造压缩或覆盖统计。</p>';
  const plans=Array.isArray(report.coverage?.historical_account_history) ? report.coverage.historical_account_history.filter(r=>r && typeof r==='object').slice(0,40) : [];
  const reasons={CURRENT_ACCOUNT_ALREADY_SELECTED:'已在当前账户中选择',CURRENT_ACCOUNT_NOT_SELECTED:'当前账户尚未选择',OWNER_ACCOUNT_LIMIT:'达到单 Owner 账户上限',REPORT_EXTRA_ACCOUNT_LIMIT:'达到本轮额外账户上限',FRONTIER_LIMIT:'本轮只补查一轮',SELECTED_BOUNDED_HISTORY:'已选择有限历史补查'};
  const rows=evidence.map(r=>{
    const context=Number.isInteger(r.slot) && r.slot>0 && typeof r.response_sha256==='string' && /^[a-f0-9]{64}$/.test(r.response_sha256) && typeof r.signature==='string' && r.signature.length>0 && r.signature.length<=128;
    const closed=context && r.balance_phase==='pre' && r.closure_at_transaction_end==='CONFIRMED_CLOSED_AT_TRANSACTION_END';
    const stamp=Number(r.block_time);
    const when=Number.isFinite(stamp) && stamp>0 && stamp<4102444800 ? new Date(stamp*1000).toLocaleString('zh-CN') : '时间未记录';
    const signature=typeof r.signature==='string' ? '<a class="link-btn compact" href="https://solscan.io/tx/'+encodeURIComponent(r.signature)+'" target="_blank" rel="noreferrer">'+esc(short(r.signature,8,6))+'</a>' : '签名未记录';
    return '<tr><td>'+ownerCell(r.owner || '')+'</td><td>'+ownerCell(r.account || '')+'</td><td>'+esc(r.balance_phase==='pre'?'交易前余额':r.balance_phase==='post'?'交易后余额':'余额阶段未记录')+' '+esc(frankD2Decimal(r.raw,r.decimals))+'</td><td>'+esc(when)+' / slot '+esc(r.slot ?? '未记录')+'</td><td>'+(closed?'该交易结束时关闭':'关闭状态未证明')+'</td><td>'+signature+'</td></tr>';
  }).join('');
  const coverage=plans.map(r=>'<li>'+ownerCell(r.owner || '')+' · '+ownerCell(r.account || '')+'：'+esc(reasons[r.stop_reason] || '未核实补查状态')+'</li>').join('');
  return '<details class="cluster-historical-accounts"><summary>历史账户的交易证据与有限补查</summary><p>Owner 和余额只绑定所列交易的前后状态；该交易结束时关闭不能证明当前仍关闭，也不证明该 Owner 终生拥有此账户。新发现只补查一轮，账户限额与原任务硬上限共用。</p>'+retentionText+
    (rows?'<p>最多显示20条余额证据，完整记录与响应哈希保存在报告中。</p><div class="holder-table-wrap"><table class="holder-table"><thead><tr><th>当时 Owner</th><th>账户</th><th>余额阶段</th><th>时间 / slot</th><th>关闭证据</th><th>交易</th></tr></thead><tbody>'+rows+'</tbody></table></div>':'<p>本轮没有可核实的历史账户余额记录；元数据不足不等于从未持有。</p>')+
    (coverage?'<ul>'+coverage+'</ul>':'')+'</details>';
}

function renderOwnerAccountHistory(coverage) {
  const rows=Array.isArray(coverage.owner_account_history) ? coverage.owner_account_history.filter(r=>r && typeof r==='object') : [];
  if (!rows.length) return '';
  const sources={VERIFIED_CURRENT_MINT_ACCOUNTS:'本轮当前账户来源已核对',OBSERVED_TOP20_ACCOUNTS:'仅已解析 Top20 样本',SNAPSHOT_OWNER_CONFLICT:'账户快照 Owner 不一致'};
  const reasons={ALL_OBSERVED_SELECTED:'当前观察到的账户均已选择',OWNER_ACCOUNT_LIMIT:'达到单 Owner 账户上限',REPORT_EXTRA_ACCOUNT_LIMIT:'达到本轮额外账户上限'};
  const material=Object.entries(coverage.additional_material_owners||{});
  return '<details class="cluster-owner-accounts"><summary>Owner 逐账户历史覆盖</summary>'+
    '<p>包括所选当前零余额账户；已关闭账户的完整集合未枚举，历史 Owner 仅覆盖本轮发现证据。选择当前全部账户仍不证明完整经济历史，空页也不证明真实首买。</p>'+
    (material.length?'<p>全量余额识别出 Top20 账户样本之外的 '+esc(material.length)+' 个重要 Owner。'+
      (coverage.funding_scope==='SELECTED_WALLET_ONLY'?'其取得记录单列。':'其取得记录和资金证据单列。')+'</p><ul>'+
      material.map(([owner,data])=>'<li>'+ownerCell(owner)+' · '+esc(data.history_scanned?'已读取账户历史':'本轮暂未读取历史')+acquisitionCell(data)+fundingCell({...data,deep_scanned:data.history_scanned},coverage.funding_scope)+'</li>').join('')+'</ul>':'')+
    '<div class="holder-table-wrap"><table class="holder-table"><thead><tr><th>Owner</th><th>账户来源</th><th>观察 / 已选择 / 已请求</th><th>所选账户</th><th>未选及停止原因</th></tr></thead><tbody>'+rows.map(r=>{
      const selected=Array.isArray(r.accounts_selected) ? r.accounts_selected : [];
      const queried=Array.isArray(r.accounts_with_windows) ? r.accounts_with_windows : [];
      const selection=r.account_selection_complete===true && r.account_source_status==='VERIFIED_CURRENT_MINT_ACCOUNTS' ? '当前来源账户均已选择' : '账户集合覆盖仍有缺口';
      return '<tr><td>'+ownerCell(r.owner || '')+'</td><td>'+esc(sources[r.account_source_status] || '未核实来源')+'</td><td>'+esc(r.current_accounts_observed ?? '未记录')+' / '+esc(selected.length)+' / '+esc(queried.length)+'</td><td>'+selected.map(address=>ownerCell(address)).join('<br>')+'</td><td>'+esc(r.accounts_not_selected ?? '未记录')+' 个未选；'+esc(reasons[r.selection_stop_reason] || '未记录停止原因')+'；'+selection+'</td></tr>';
    }).join('')+'</tbody></table></div></details>';
}

function renderClusterHistoryWindows(coverage) {
  const windows=Array.isArray(coverage.history_windows) ? coverage.history_windows.filter(w=>w && typeof w==='object') : [];
  const reasons={PROVIDER_EMPTY_PAGE:'来源返回空页',PAGE_LIMIT:'达到本轮页数上限',
    SOURCE_UNAVAILABLE:'来源读取失败',CURSOR_STALLED:'来源游标未推进',
    SOURCE_PAGE_CONFLICT:'来源分页冲突',MALFORMED_SIGNATURE_PAGE:'来源页结构异常',
    JOB_BUDGET:'触及任务硬上限',INTERRUPTED:'读取中断',RUNNING:'读取中'};
  const rows=windows.map(w=>{
    const phase=w.phase==='holder' ? '目标币账户历史' : w.phase==='funding' ? '建仓前资金历史' : '未记录范围';
    const oldest=Number(w.oldest_block_time);
    const when=Number.isFinite(oldest) && oldest>0 ? new Date(oldest*1000).toLocaleString('zh-CN') : '未记录';
    const cursor=typeof w.next_before==='string' && w.next_before.length<=128
      ? '<code>'+esc(short(w.next_before,8,6))+'</code>'+copyButton(w.next_before,'复制游标') : '未记录';
    const stop=w.stop_reason==='SOURCE_UNAVAILABLE' && w.source_error==='RATE_LIMITED'
      ? '来源限流，历史未读全' : (reasons[w.stop_reason] || '未记录停止原因');
    return '<tr><td>'+ownerCell(w.owner || '')+'</td><td>'+ownerCell(w.address || '')+'</td><td>'+phase+'</td><td>'+esc(w.pages ?? 0)+
      ' 页 / '+esc(w.signature_count ?? 0)+' 条（每页上限 '+esc(w.page_size ?? '未记录')+'）</td><td>'+esc(when)+'</td><td>'+esc(stop)+
      '</td><td>'+cursor+'</td></tr>';
  }).join('');
  return '<details class="cluster-history-windows"><summary>历史分页与覆盖窗口</summary>'+
    '<p>来源空页也不证明完整钱包历史；最早可见记录仍是当前地址窗口内的观察。分页游标供核对，不自动发起续采。</p>'+
    (rows ? '<div class="holder-table-wrap"><table class="holder-table"><thead><tr><th>钱包</th><th>查询地址</th><th>采集范围</th><th>页数 / 签名数</th><th>最早可见时间</th><th>停止原因</th><th>分页游标</th></tr></thead><tbody>'+rows+'</tbody></table></div>'
      : '<p>此报告未记录分页窗口，不能补造历史覆盖证据。</p>')+'</details>';
}

function clusterExactPercent(raw,supply) {
  if (supply===0n) return 'UNRESOLVED';
  const numerator=raw*1000000n;let n=numerator/supply;const remainder=numerator%supply;
  if (remainder*2n>supply || (remainder*2n===supply && n%2n)) n+=1n;
  const digits=String(n).padStart(5,'0');return digits.slice(0,-4)+'.'+digits.slice(-4);
}

function holderBinaryMassView(c,mint,enumerationHash) {
  const uint=v=>typeof v==='string' && /^[0-9]{1,20}$/.test(v) && BigInt(v)<=18446744073709551615n;
  const hash=v=>typeof v==='string' && /^[0-9a-f]{64}$/.test(v);
  const owners=Array.isArray(c.owners)?c.owners:[],records=Array.isArray(c.records)?c.records:[],selected=Array.isArray(c.selected_accounts)?c.selected_accounts:[];
  const extensions=c.token_2022_extension_types;
  const verifiedToken2022=c.program_id==='TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb' && c.token_2022_tlv_version===1 &&
    c.token_2022_mass_semantics==='NO_WITHHELD_FEE_OR_CONFIDENTIAL_EXTENSION' && Array.isArray(extensions) &&
    extensions.every(kind=>Number.isInteger(kind) && kind>=1 && kind<=28 && ![1,2,4,5,16,17,24].includes(kind)) &&
    new Set(extensions).size===extensions.length;
  let verified=c.version===1 && c.status==='RECONCILED_NONZERO_BALANCE_MASS' && c.full_positive_mass_reconciled===true && c.all_selected_accounts_decoded===true &&
    (c.program_id==='TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA' || verifiedToken2022) && c.mint===mint && c.independent_provider===false &&
    hash(c.enumeration_response_sha256) && c.enumeration_response_sha256===enumerationHash && hash(c.response_sha256) &&
    Number.isSafeInteger(c.snapshot_slot) && c.snapshot_slot>0 && uint(c.mint_supply_raw) && BigInt(c.mint_supply_raw)>0n && c.selected_total_raw===c.mint_supply_raw &&
    (c.flags===undefined || Array.isArray(c.flags)) && records.length>0 && records.length<=99 && records.length===c.selected_account_count && selected.length===records.length && !(c.flags || []).includes('WRAPPED_NATIVE_ACCOUNT');
  const amounts=new Map(),seen=new Set();
  if (verified) for (const row of records) {
    if (!row || !['MATCH','DIFFERS'].includes(row.status) || row.mint!==mint || typeof row.owner!=='string' || typeof row.token_account!=='string' || seen.has(row.token_account) || !selected.includes(row.token_account) || !uint(row.raw)) { verified=false;break; }
    seen.add(row.token_account);const raw=BigInt(row.raw);
    if (raw>0n) amounts.set(row.owner,(amounts.get(row.owner)||0n)+raw);
  }
  const ranked=[...amounts].sort((a,b)=>a[1]===b[1]?(a[0]<b[0]?-1:a[0]>b[0]?1:0):a[1]>b[1]?-1:1);
  if (verified) verified=ranked.reduce((sum,row)=>sum+row[1],0n)===BigInt(c.mint_supply_raw) && owners.length===ranked.length && owners.every((row,i)=>row.owner===ranked[i][0] && row.raw===String(ranked[i][1]));
  const percent=raw=>clusterExactPercent(raw,BigInt(c.mint_supply_raw));
  if (verified) verified=percent(ranked.slice(0,10).reduce((sum,row)=>sum+row[1],0n))===c.owner_top10_pct;
  return {verified,owners,percent,ranked};
}

function independentSlotConflict(report,slot) {
  const e=report.independent_balance_check?.independent_account_set;
  return Number.isSafeInteger(slot) && slot>0 && e?.status==='SAME_SLOT_DIFFERENCE' &&
    e.primary_slot===slot && e.secondary_slot===slot;
}

function renderHolderBinary(report,ranks) {
  const c=ranks.raw_balance_check;
  if (!c || c.status==='NOT_REQUESTED') return '';
  const view=holderBinaryMassView(c,report.mint,ranks.response_sha256);
  const {owners,percent}=view;
  const verified=view.verified && !independentSlotConflict(report,c.snapshot_slot);
  const reasons={TOKEN_2022_MASS_SEMANTICS_UNVERIFIED:'Token-2022 扩展的余额计量尚未核实',SUPPLY_MASS_NOT_RECONCILED:'已读余额尚未覆盖同期供给',ZERO_SUPPLY:'供给为零，未计算百分比',NATIVE_BALANCE_MASS_UNVERIFIED:'原生包装币计量尚未核实',RESPONSE_LIMIT:'二进制响应超过本轮大小上限',RPC_UNAVAILABLE:'二进制账户读取不可用'};
  const rows=owners.filter(row=>row&&typeof row==='object').slice(0,10).map(row=>'<tr><td>'+ownerCell(row.owner || '')+'</td><td>'+esc(row.raw ?? '未核实')+'</td><td>'+esc(row.observed_account_count ?? '未记录')+'</td><td>'+clusterMetricValue(verified?percent(BigInt(row.raw)):'UNRESOLVED')+'</td></tr>').join('');
  return '<div class="trust-box cluster-holder-binary"><strong>同批二进制余额核验</strong><p>枚举 slot '+esc(c.enumeration_slot ?? '未记录')+' / 二进制批次实际 slot '+esc(c.snapshot_slot ?? '未记录')+'。minContextSlot 只设下界，读取结果可能来自缓存。</p>'+
    '<p>枚举地址 '+esc(c.enumeration_account_count ?? '未记录')+'，本批读取 '+esc(c.selected_account_count ?? '未记录')+'，未选 '+esc(c.accounts_not_selected ?? '未记录')+'；Mint 精度 '+esc(c.decimals ?? '未核实')+'。</p>'+
    (verified?'<p>同批非零余额已覆盖：已读原始整数之和 '+esc(c.selected_total_raw)+' = 同批 Mint 供给 '+esc(c.mint_supply_raw)+'；原始 Owner Top10 '+clusterMetricValue(c.owner_top10_pct)+'。</p>':'<p>'+esc(reasons[c.reason] || '二进制余额证明尚未完成或不一致，未展示精确 Owner 比例')+'</p>')+
    (c.enumeration_relation==='SAME_SLOT_CONTRADICTION'?'<p>同 slot 的两种表示存在矛盾，原枚举精确比例已撤下，原始来源记录保留。</p>':'')+
    '<p>复用同一 RPC 的二进制解码；独立提供方、完整账户枚举、地址角色、实际控制归属与全历史仍未核实。本项原始 Owner 包含池、Vault 等特殊地址，未做排除口径。</p>'+
    (rows?'<div class="holder-table-wrap"><table class="holder-table"><thead><tr><th>原始 Owner</th><th>已读整数余额</th><th>已读账户数</th><th>同批供给占比</th></tr></thead><tbody>'+rows+'</tbody></table></div>':'')+'</div>';
}

function renderPoolHolderRoles(report,ranks) {
  const c=report.pool_holder_roles;
  if (!c || c.status==='NOT_REQUESTED') return '';
  const p=report.pool_vaults || {},t=p.target || {},h=ranks.raw_balance_check || {};
  const heading='<div class="trust-box cluster-pool-holder-roles"><strong>所选池目标币金库角色核对</strong>';
  const uint=v=>typeof v==='string' && /^[0-9]{1,20}$/.test(v) && BigInt(v)<=18446744073709551615n;
  const identity=c.version===1 && c.status==='SELECTED_VAULT_BOUND' &&
    c.mint===report.mint && c.mint===p.mint && p.status==='VAULT_BALANCE_SNAPSHOT' && p.source==='SOLANA_FINALIZED_RAW_ACCOUNTS' && ['pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA','CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C','675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8','CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK','whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc','LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo'].includes(p.pool_program) && c.pool_program===p.pool_program && c.pool_address===p.pool_address && c.vault_address===t.vault && c.authority===(p.vault_authority || c.pool_address) && t.authority===c.authority &&
    c.pool_slot===c.holder_slot && c.pool_slot===p.snapshot_slot && c.holder_slot===h.snapshot_slot &&
    c.pool_response_sha256===p.response_sha256 && c.holder_response_sha256===h.response_sha256 &&
    c.vault_raw===t.raw && t.token_program===h.program_id && t.decimals===h.decimals && h.mint_supply_raw===t.mint_supply_raw &&
    c.independent_provider===false && c.all_special_roles_normalized===false && uint(c.vault_raw);
  const mass=identity && holderBinaryMassView(h,report.mint,ranks.response_sha256).verified && !independentSlotConflict(report,h.snapshot_slot);
  const records=Array.isArray(h.records)?h.records:[];
  const known=identity && (records.some(row=>row && ['MATCH','DIFFERS'].includes(row.status) && row.token_account===t.vault && row.mint===report.mint && row.owner===c.authority && row.raw===t.raw) || (mass && t.raw==='0' && c.vault_binding==='ZERO_VAULT_NOT_SAMPLED'));
  let verified=known && mass && c.metric_status==='SINGLE_VAULT_DEDUCTION_ONLY' && c.mint_supply_raw===h.mint_supply_raw;
  let expected=[];
  if (verified) {
    const amounts=new Map(h.owners.map(row=>[row.owner,BigInt(row.raw)])),before=amounts.get(c.authority)||0n,vault=BigInt(c.vault_raw),supply=BigInt(c.mint_supply_raw);
    if (before<vault || supply<vault) verified=false;
    else {
      amounts.set(c.authority,before-vault);expected=[...amounts].filter(row=>row[1]>0n).sort((a,b)=>a[1]===b[1]?(a[0]<b[0]?-1:a[0]>b[0]?1:0):a[1]>b[1]?-1:1);
      const top=expected.slice(0,10).reduce((sum,row)=>sum+row[1],0n);
      verified=c.pool_owner_raw_before===String(before) && c.pool_owner_raw_after===String(before-vault) && c.remaining_raw===String(supply-vault) && c.top10_raw_after===String(top) &&
        c.top10_pct_of_mint_supply===clusterExactPercent(top,supply) && c.top10_pct_of_remaining===clusterExactPercent(top,supply-vault) &&
        Array.isArray(c.owners_after) && c.owners_after.length===expected.length && c.owners_after.every((row,i)=>row.owner===expected[i][0] && row.raw===String(expected[i][1]));
    }
  }
  if (!verified) {
    const reason=c.status==='SAME_SLOT_CONTRADICTION'?'同 slot 池子与持有人记录存在矛盾，相关派生指标已撤下':c.status==='OBSERVED_AT_DIFFERENT_SLOTS'?'池子与持有人 slot 尚未对齐，未计算扣除指标':'角色或完整非零余额证明不足，未计算扣除指标';
    const fact=known?'<p>所选池目标币金库身份已核对：'+ownerCell(c.vault_address)+'，原始余额 '+esc(c.vault_raw)+'，authority '+ownerCell(c.authority)+'，slot '+esc(c.pool_slot)+'。完整非零余额尚未核实，未计算扣除比例。</p><p>本项只覆盖所选池金库，其他 LP、特殊地址与独立提供方仍未核实。</p>':'<p>'+reason+'</p>';
    return heading+fact+'</div>';
  }
  return heading+'<p>仅扣所选池目标币金库 '+ownerCell(c.vault_address)+'，原始整数余额 '+esc(c.vault_raw)+'；池子 '+ownerCell(c.pool_address)+'；同 slot '+esc(c.pool_slot)+'。</p>'+
    '<p>同一 Owner 的其他余额仍保留：扣除前 '+esc(c.pool_owner_raw_before)+'，扣除后 '+esc(c.pool_owner_raw_after)+'。</p>'+
    '<div class="holder-table-wrap"><table class="holder-table"><thead><tr><th>Top10 占全部 Mint 供给</th><th>Top10 占扣除后剩余余额</th></tr></thead><tbody><tr><td>'+clusterMetricValue(c.top10_pct_of_mint_supply)+'</td><td>'+clusterMetricValue(c.top10_pct_of_remaining)+'</td></tr></tbody></table></div>'+
    '<p>全部供给分母 '+esc(c.mint_supply_raw)+'，扣除后分母 '+esc(c.remaining_raw)+'；剩余分母为0时不计算集中度。扣除的是原始金库余额，含其费用，不把虚拟储备计入扣除额。</p>'+
    '<p>这项证据只覆盖所选池的一个目标币金库，不能代表已排除全部 LP、其他池、CEX、锁仓或所有特殊地址；独立提供方与归属仍未核实。</p></div>';
}

function renderRoleCoverage(audit,rows,valid) {
  const coverage=(audit.rankings || {}).role_coverage;
  if (!coverage) return '';
  const withheld='<div class="cluster-role-coverage"><strong>身份覆盖分解</strong><p>覆盖分解未通过同批余额核对，不展示精确覆盖比例或待核查排名。</p></div>';
  if (!valid || coverage.version!==1 || coverage.status!=='EXACT_OBSERVED_ROLE_PARTITION' || coverage.scope!=='PER_TOKEN_ACCOUNT_EVIDENCE_NOT_WHOLE_OWNER_IDENTITY' || coverage.holder_snapshot_slot!==audit.snapshot_slot || coverage.holder_response_sha256!==audit.balance_check.response_sha256 || coverage.all_special_roles_normalized!==false) return withheld;
  const keys=['chain_role_raw','attribution_claim_raw','unknown_role_raw'],groups=new Map(),totals=[0n,0n,0n];let unknownAccounts=0;
  for (const row of rows) {
    const n=BigInt(row.raw),index=row.classification==='CHAIN_ACCOUNT_ROLE'?0:row.classification==='ATTRIBUTION_CLAIM'?1:2;
    if (!groups.has(row.owner))groups.set(row.owner,{owner:row.owner,raw:0n,account_count:0,parts:[0n,0n,0n],chain_roles:new Set(),claimed_roles:new Set()});
    const g=groups.get(row.owner);g.raw+=n;g.account_count++;g.parts[index]+=n;totals[index]+=n;
    if(n>0n && index===2)unknownAccounts++;
    if(n>0n && index!==2)g[index===0?'chain_roles':'claimed_roles'].add(row.role);
  }
  const owners=[...groups.values()].filter(g=>g.raw>0n).sort((a,b)=>a.raw===b.raw?(a.owner<b.owner?-1:a.owner>b.owner?1:0):a.raw>b.raw?-1:1);
  const supply=BigInt(audit.balance_check.mint_supply_raw),unknownOwners=owners.filter(o=>o.parts[2]>0n);
  if (coverage.observed_account_count!==rows.length || coverage.observed_raw!==String(totals.reduce((a,b)=>a+b,0n)) || keys.some((k,i)=>coverage[k]!==String(totals[i])) || coverage.unknown_positive_account_count!==unknownAccounts || coverage.unknown_nonzero_owner_count!==unknownOwners.length || coverage.unknown_pct_of_mint_supply!==clusterExactPercent(totals[2],supply) || !Array.isArray(coverage.owners) || coverage.owners.length!==owners.length) return withheld;
  for (let i=0;i<owners.length;i++) {
    const g=owners[i],stored=coverage.owners[i];
    if (!stored || stored.owner!==g.owner || stored.raw!==String(g.raw) || stored.account_count!==g.account_count || keys.some((k,j)=>stored[k]!==String(g.parts[j])) || stored.mixed_evidence!==(g.parts.filter(n=>n>0n).length>1) || !['chain_roles','claimed_roles'].every(k=>Array.isArray(stored[k]) && JSON.stringify(stored[k])===JSON.stringify([...g[k]].sort()))) return withheld;
  }
  const pending=unknownOwners.sort((a,b)=>a.parts[2]===b.parts[2]?(a.owner<b.owner?-1:a.owner>b.owner?1:0):a.parts[2]>b.parts[2]?-1:1).slice(0,20);
  return '<div class="cluster-role-coverage"><strong>身份覆盖分解</strong><p>实际 slot '+esc(audit.snapshot_slot)+'；仅按本批 token 账户证据分解，不推断整个 Owner 的身份或实际控制人。未知余额占 Mint 供给 '+clusterMetricValue(coverage.unknown_pct_of_mint_supply)+'；'+esc(unknownAccounts)+' 个正余额账户 / '+esc(unknownOwners.length)+' 个 Owner 仍有未知余额。</p><table class="holder-table"><thead><tr><th>证据类别</th><th>原始整数余额</th></tr></thead><tbody><tr><td>同批链上角色账户</td><td>'+esc(String(totals[0]))+'</td></tr><tr><td>带来源的归属声明账户</td><td>'+esc(String(totals[1]))+'</td></tr><tr><td>身份仍未知的账户</td><td>'+esc(String(totals[2]))+'</td></tr></tbody></table><h4>待核查 Owner（按未知余额排序，最多20个）</h4><table class="holder-table"><thead><tr><th>Owner</th><th>已核实角色余额</th><th>归属声明余额</th><th>未知余额</th><th>证据范围</th></tr></thead><tbody>'+pending.map(g=>'<tr><td>'+ownerCell(g.owner)+'</td>'+g.parts.map(n=>'<td>'+esc(String(n))+'</td>').join('')+'<td>'+(g.parts.filter(n=>n>0n).length>1?'混合证据，只按账户归类':'未知身份，待核查')+'</td></tr>').join('')+'</tbody></table><p>分解算术精确不代表所有池、CEX、做市、锁仓等身份已识别；未核实账户不能标为普通用户。</p></div>';
}

function renderSpecialAddressRoles(report,ranks) {
  const audit=report.special_address_roles;
  if (!audit || audit.status==='NOT_REQUESTED') return '';
  const r=audit.rankings || {},c=audit.balance_check || {},pools=Array.isArray(audit.pools)?audit.pools:[];
  const title='<div class="trust-box cluster-special-roles"><strong>多池与特殊地址排除核对</strong>';
  const holderOnly=audit.audit_path==='HOLDER_ONLY_NO_BOUND_POOL'?'<p>本轮未核实池身份；已单独核对同批 Mint 与持仓余额。LP 扣除为0只表示没有已核对的金库，不能证明没有池。带日期的归属声明按实际批次 slot 核对，未识别余额仍保留。</p>':'';
  const footer='<p>只排除有记录的账户，按账户扣除后重新聚合 Owner；同 Owner 的其他余额保留。CEX、做市商、锁仓、桥等身份可能无法从链上结构辨认，未标注地址保持未知。已知排除后的精确算术不能代表全部特殊地址已识别。</p>';
  const mass=holderBinaryMassView(c,report.mint,ranks.response_sha256).verified && !independentSlotConflict(report,c.snapshot_slot);
  const uint=v=>typeof v==='string' && /^[0-9]{1,20}$/.test(v) && BigInt(v)<=18446744073709551615n;
  const specials=new Set(['LP','AMM_POOL','PROTOCOL_VAULT','ESCROW','VESTING','LOCK','BURN','CEX','BRIDGE','ROUTER','PUBLIC_INFRA','PUBLIC_PROGRAM','MARKET_MAKER']);
  const lp=new Set(['LP','AMM_POOL','PROTOCOL_VAULT']);
  let valid=mass && audit.version===1 && audit.mint===report.mint && r.mint===report.mint &&
    r.version===1 && r.holder_snapshot_slot===c.snapshot_slot && audit.snapshot_slot===c.snapshot_slot &&
    r.holder_response_sha256===c.response_sha256 && r.all_special_roles_normalized===false &&
    audit.all_special_roles_normalized===false && r.independent_provider===false &&
    Array.isArray(r.conflicts) && r.conflicts.length===0 && Array.isArray(r.records) && r.records.length===c.records.length;
  const original=new Map((c.records || []).map(row=>[row.token_account,row])),seen=new Set();
  const rows=Array.isArray(r.records)?r.records:[];
  if (valid) for (const row of rows) {
    const raw=original.get(row.token_account);
    if (!raw || seen.has(row.token_account) || row.owner!==raw.owner || row.raw!==raw.raw || !uint(row.raw)) {valid=false;break;}
    seen.add(row.token_account);
    if (row.role==='UNKNOWN') continue;
    if (row.classification==='CHAIN_ACCOUNT_ROLE' && row.role==='PROTOCOL_VAULT') {
      const bound=pools.filter(p=>p && p.status==='POOL_IDENTITY_BOUND' && p.snapshot_slot===c.snapshot_slot && p.decoded &&
        p.decoded.authority===row.owner && ((p.decoded.base_mint===report.mint && p.decoded.base_vault===row.token_account) || (p.decoded.quote_mint===report.mint && p.decoded.quote_vault===row.token_account)));
      if (!bound.length || !Array.isArray(row.pools) || !row.pools.every(a=>bound.some(p=>p.pool_address===a))) {valid=false;break;}
    } else if (row.classification==='ATTRIBUTION_CLAIM' && row.basis==='DATED_REGISTRY_ATTRIBUTION') {
      if (!['TOKEN_ACCOUNT','OWNER'].includes(row.scope) || !Number.isSafeInteger(row.valid_from_slot) || !Number.isSafeInteger(row.valid_until_slot) || !(row.valid_from_slot<=c.snapshot_slot && c.snapshot_slot<=row.valid_until_slot) || !row.label_version || !/^https:\/\//.test(row.evidence_url || '') || !/^[0-9a-f]{64}$/.test(row.evidence_sha256 || '')) {valid=false;break;}
    } else {valid=false;break;}
  }
  const rendered=[],rankTables=[];
  if (valid) for (const [key,excluded,label] of [['known_ex_lp',lp,'扣除已核对 LP 金库'],['known_ex_special',specials,'扣除已记录特殊账户']]) {
    const metric=(r.metrics || {})[key] || {},amounts=new Map();let deducted=0n,unknown=0n,claimed=0n;
    for (const row of rows) {
      const n=BigInt(row.raw);if(row.role==='UNKNOWN')unknown+=n;if(row.classification==='ATTRIBUTION_CLAIM')claimed+=n;
      if(excluded.has(row.role))deducted+=n;else amounts.set(row.owner,(amounts.get(row.owner)||0n)+n);
    }
    const owners=[...amounts].filter(x=>x[1]>0n).sort((a,b)=>a[1]===b[1]?(a[0]<b[0]?-1:a[0]>b[0]?1:0):a[1]>b[1]?-1:1),top=owners.slice(0,10).reduce((s,x)=>s+x[1],0n),supply=BigInt(c.mint_supply_raw),remaining=supply-deducted;
    if (remaining<0n || metric.status!=='EXACT_KNOWN_EXCLUSION_ARITHMETIC' || metric.deducted_raw!==String(deducted) || metric.remaining_raw!==String(remaining) || metric.top10_raw!==String(top) || metric.unknown_role_raw!==String(unknown) || metric.registry_attributed_raw!==String(claimed) || metric.top10_pct_of_mint_supply!==clusterExactPercent(top,supply) || metric.top10_pct_of_remaining!==clusterExactPercent(top,remaining) || metric.global_exhaustive_top10!=='UNRESOLVED' || !Array.isArray(metric.owners) || metric.owners.length!==owners.length || !metric.owners.every((o,i)=>o.owner===owners[i][0] && o.raw===String(owners[i][1]))) {valid=false;break;}
    rankTables.push('<h4>'+label+'的已知排除后 Top10 Owner</h4><table class="holder-table"><thead><tr><th>排名</th><th>Owner</th><th>保留整数余额</th></tr></thead><tbody>'+owners.slice(0,10).map((row,i)=>'<tr><td>'+(i+1)+'</td><td>'+ownerCell(row[0])+'</td><td>'+esc(String(row[1]))+'</td></tr>').join('')+'</tbody></table>');
    rendered.push('<tr><td>'+label+'</td><td>'+esc(metric.deducted_raw)+'</td><td>'+clusterMetricValue(metric.top10_pct_of_mint_supply)+'</td><td>'+clusterMetricValue(metric.top10_pct_of_remaining)+'</td><td>'+esc(metric.unknown_role_raw)+'</td><td>'+esc(metric.registry_attributed_raw)+'</td></tr>');
  }
  const discovery=audit.program_pool_discovery;
  const programNames={'CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C':'Raydium CPMM','675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8':'Raydium AMM v4'};
  const queryCount=discovery && Number.isSafeInteger(discovery.logical_queries) && discovery.logical_queries>=0 && discovery.logical_queries<=4?discovery.logical_queries:null;
  const sourceRows=discovery && Array.isArray(discovery.attempts)?discovery.attempts.slice(0,4).map(a=>'<li>'+esc(programNames[a.program] || '未识别程序')+' / '+esc(a.mint_side==='BASE'?'目标Mint在基础币侧':a.mint_side==='QUOTE'?'目标Mint在计价币侧':'方向未核实')+'：'+(a.status==='OBSERVED_QUERY_RESULT'?'已返回该过滤结果；账户 '+esc(Number.isSafeInteger(a.matching_rows)?a.matching_rows:'未记录')+'，可用线索 '+esc(Number.isSafeInteger(a.eligible_rows)?a.eligible_rows:'未记录')+'，实际slot '+esc(a.snapshot_slot):'来源仍有缺口')+'</li>').join(''):'';
  const programInfo=queryCount===null?'':'<p>共享 authority 程序发现：本轮 '+esc(queryCount)+' 个过滤查询，最多4个。源响应上限为 256 KiB，超过上限时该来源保留缺口。只有与持仓处于同一 finalized slot 的金库证据可用于扣除。</p>'+(sourceRows?'<ul>'+sourceRows+'</ul>':'<p>未发现触发条件或有效来源，未新增程序查询。</p>');
  const attempts=pools.map(p=>'<li>'+ownerCell(p.pool_address)+'：'+esc((p.decoded || {}).protocol || p.status)+'；'+esc(p.reason || p.status)+'；线索 '+esc((Array.isArray(p.candidate_sources)?p.candidate_sources:[]).map(x=>x==='HOLDER_OWNER_ACCOUNT'?'已读 Owner 账户':x==='DEXSCREENER_API'?'索引':x==='MINT_FILTERED_PROGRAM_QUERY'?'Mint 过滤程序查询':'未核实来源').join(' / ') || '旧报告未记录')+'</li>').join('');
  const facts=rows.filter(row=>row.role!=='UNKNOWN').slice(0,100).map(row=>'<tr><td>'+ownerCell(row.token_account)+'</td><td>'+esc(row.role)+'</td><td>'+esc(row.raw)+'</td><td>'+esc(row.classification==='CHAIN_ACCOUNT_ROLE'?'同批链上角色':'带日期的归属声明')+'</td><td>'+esc(row.evidence_url || (row.pools || []).join(', '))+(row.classification==='ATTRIBUTION_CLAIM'?'<br>'+esc(row.scope==='TOKEN_ACCOUNT'?'仅此 token 账户':row.scope==='OWNER'?'明确 Owner 范围':'范围未核实')+'；slot '+esc(row.valid_from_slot)+' 至 '+esc(row.valid_until_slot)+'；版本 '+esc(row.label_version):'')+'</td></tr>').join('');
  const candidateCount=Number.isSafeInteger(audit.candidate_count) ? audit.candidate_count : pools.length;
  const discoveryBatches=Array.isArray(audit.discovery_batches) ? audit.discovery_batches : [];
  const batchText=discoveryBatches.length?'，'+discoveryBatches.length+' 个查询批次，'+discoveryBatches.filter(b=>b?.status==='UNAVAILABLE').length+' 个批次未取得结果':'';
  return title+'<p>持仓 slot '+esc(audit.snapshot_slot || '未获得')+'；合并池候选 '+esc(candidateCount)+' 个'+esc(batchText)+'。候选来自现有索引、Owner 账户和 Mint 过滤程序查询，覆盖范围有限。未选线索 '+esc(audit.not_selected_pool_hints || 0)+'。</p><p>有效 Owner 池线索 '+esc(audit.owner_pool_hints_available || 0)+'；拒绝的 Owner 线索 '+esc(audit.rejected_owner_pool_hints || 0)+'。</p>'+
    holderOnly+(valid?'<p>已知排除口径已复算；未知角色仍保留在余额中。以下两列分别使用原 Mint 供给和扣除后剩余余额作分母。</p><table class="holder-table"><thead><tr><th>口径</th><th>扣除整数余额</th><th>Top10 / 原供给</th><th>Top10 / 剩余余额</th><th>未知角色余额</th><th>归属声明余额</th></tr></thead><tbody>'+rendered.join('')+'</tbody></table>'+rankTables.join(''):'<p>角色、余额或派生指标未通过完整核对，未展示精确排除后比例。</p>')+
    (facts?'<table class="holder-table"><thead><tr><th>账户</th><th>角色</th><th>原始余额</th><th>证据等级</th><th>依据</th></tr></thead><tbody>'+facts+'</tbody></table>':'')+
    (attempts?'<ul>'+attempts+'</ul>':'')+programInfo+renderRoleCoverage(audit,rows,valid)+footer+'</div>';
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

function renderHolderRankings(report) {
  const r=report.holder_rankings;
  const panel=$('cluster-rankings-panel');
  if (!r || !r.requested) { panel.hidden=true; $('cluster-rankings').innerHTML=''; return; }
  panel.hidden=false;
  const reasons={SOURCE_UNAVAILABLE:'当前 RPC 来源未返回可核验的完整排名',RESPONSE_LIMIT:'来源响应超过本轮大小上限',
    ACCOUNT_LIMIT:'来源账户数超过本轮上限',SUPPLY_SUM_MISMATCH:'来源余额总和与供给未对上',
    HOLDER_ENUMERATION_SLOT_CHANGED:'来源分页跨槽，无法给出同一时点的全量排名',
    HOLDER_ENUMERATION_CURSOR_INVALID:'来源分页游标异常，全量枚举未确认',
    SNAPSHOT_SLOT_UNRECONCILED:'账户与供给快照 slot 尚未对齐',TOP20_RECONCILIATION_MISMATCH:'同 slot 的全量来源与 Top20 账户数据不一致',
    TOP_ACCOUNT_CONTEXT_CONFLICT:'Top20 与同 slot 账户表示存在冲突，精确排名已撤下',
    MINT_IDENTITY_UNVERIFIED:'Mint 或 Token Program 身份未核实',ACCOUNT_ROW_INVALID:'来源账户结构未通过核对',
    MINT_SUPPLY_SAME_SLOT_CONFLICT:'同 slot 的 Mint 状态与供给来源冲突，精确排名已撤下',
    ENVELOPE_INVALID:'来源快照上下文不完整',OWNER_METADATA_INVALID:'Owner 身份来源未通过核对',SUPPLY_INVALID:'供给格式未核实',RAW_BINARY_REPRESENTATION_CONTRADICTION:'同 slot 二进制与解析表示存在矛盾，原枚举精确比例已撤下'};
  const b=r.supply_bracket;
  const basis=holderRankSupplyBasis(r);
  const bracketed=basis==='BRACKETED';
  const independentConflict=independentSlotConflict(report,r.snapshot_slot);
  const complete=r.status==='COMPLETE_SNAPSHOT' && basis!==null && !independentConflict;
  const supplyBasis=bracketed ? '账户余额总和与跨 slot 供给夹逼已核对（无增发权限，前后供给相等）；非同 slot 原子快照' :
    basis==='SAME_SLOT' ? '账户余额总和与同 slot 供给已核对' : '报告记录余额总和与供给相等，供给与账户的 slot 关系未记录或未核实';
  const intro=independentConflict ? '独立来源在同一 slot 的账户、Owner 或余额存在冲突，精确排名已撤下。' :
    r.status==='COMPLETE_SNAPSHOT' ? supplyBasis+'；钱包归因与历史仍须分别核实' : (r.reason==='SOURCE_UNAVAILABLE' && r.source_error==='RATE_LIMITED'
      ? '来源限流，未取得完整持有人排名' : (reasons[r.reason] || '完整排名来源尚未核实'));
  const labels={GLOBAL_OWNER_TOP10_PCT:'全局 Owner Top10',GLOBAL_EX_LP_OWNER_TOP10_PCT:'全局排除池/Vault 后 Owner Top10',GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT:'全局排除特殊地址后 Owner Top10',GLOBAL_EX_VERIFIED_POOLS_OWNER_TOP10_PCT:'排除已核实池后 Owner Top10（其他池/CEX/锁仓仍计入）'};
  const cards=Object.keys(labels).map(key=>'<div class="cluster-metric"><span>'+labels[key]+'</span><strong>'+clusterMetricValue(complete && (key==='GLOBAL_OWNER_TOP10_PCT' || key==='GLOBAL_EX_VERIFIED_POOLS_OWNER_TOP10_PCT' || r.normalization_complete===true || ((r.role_sufficient_top10||{}).metrics||{})[key]===(r.metrics||{})[key]) ? (r.metrics || {})[key] : 'UNRESOLVED')+'</strong></div>').join('');
  const owners=Array.isArray(r.owners) ? r.owners.filter(x=>x && typeof x==='object').slice(0,20) : [];
  const rows=owners.map((row,i)=>'<tr><td>'+esc(i+1)+'</td><td>'+ownerCell(row.owner || '')+'</td><td>'+esc(frankD2Decimal(row.raw,r.decimals))+'</td><td>'+esc(row.account_count ?? '未记录')+'</td><td>'+clusterMetricValue(complete ? row.supply_pct : 'UNRESOLVED')+'</td><td>'+holderRole(row)+'</td><td>'+(row.history_scanned===true ? '已读取持有人历史' : '本轮未覆盖历史')+' '+clusterWalletButton(report,row.owner)+'</td></tr>').join('');
  $('cluster-rankings').innerHTML='<p>'+esc(intro)+'</p><p>来源返回 '+esc(r.account_count ?? '未记录')+' 个账户 / '+esc(r.nonzero_owner_count ?? '未记录')+' 个非零 Owner；账户 slot '+esc(r.snapshot_slot ?? '未记录')+' / 供给 slot '+esc(r.supply_slot ?? '未记录')+'</p>'+
    (complete && bracketed ? '<p>权限 slot '+esc(b.mint_authority_slot)+'；供给夹逼 slot：前 '+esc(b.before_slot)+' / 账户 '+esc(r.snapshot_slot)+' / 后 '+esc(b.after_slot)+'。</p>' : '')+
    '<div class="cluster-metrics-extra">'+cards+'</div>'+ (r.normalization_complete===true ? '' : (r.role_sufficient_top10 ? '<p>排除口径按“前 10 名范围内身份已全部判定”计算：同次枚举核实的池与已登记特殊地址被排除；前缀中出现未判定程序地址时该项保持未确认。完整全表身份登记仍未完成。</p>' : '<p>身份标签或其快照 slot 尚未全部核实，排除口径保持未确认。</p>'))+'<p>页面最多展示前20个 Owner，完整来源排名保存在报告中。排除口径仍取决于已核实的身份标签。</p>'+
    '<div class="holder-table-wrap"><table class="holder-table"><thead><tr><th>#</th><th>Owner</th><th>代币数量</th><th>账户数</th><th>供给占比</th><th>身份</th><th>历史覆盖</th></tr></thead><tbody>'+(rows || '<tr><td colspan="7">完整排名未获得，原始Top20样本仍可查看</td></tr>')+'</tbody></table></div>'+renderIndependentCheck(report)+renderHolderBinary(report,r)+renderPoolHolderRoles(report,r)+renderSpecialAddressRoles(report,r);
}

const clusterRequiredEvidence = {
  contract:['合约控制与来源','Mint 解析未覆盖全部合约来源与控制','Mint 账户解析','核对元数据权限及适用程序控制证据'],
  holder_balances:['全局持有人余额排名','完整 Mint 账户来源或供给核对条件尚未核实','供给、Top20 及按需全 Mint 枚举','取得完整账户来源并核对实际 slot、总供给及适用的供给夹逼条件'],
  holder_roles:['特殊地址身份','特殊地址身份尚未全部核实','Owner 元数据和身份登记','逐项核对池、Vault、CEX 及金库证据'],
  wallet_history:['完整历史与资金','有界采样未覆盖全部 Owner 账户及经济历史','逐 Owner/代币账户及资金历史窗口','枚举重大 Owner 全部账户并核对买入、卖出和资金流'],
  control_attribution:['控制关系归因','样本关系未形成完整受益控制归因','已覆盖的转账、资金、签名及归集证据','补独立非公共关系证据并保留归属不确定性'],
  market:['市场与池子核对','索引行情尚未核对链上池子储备','市场参考及按需同池索引读取路径','核对指定池子的链上储备与独立市场定义'],
  narrative:['外部叙事','公开页面陈述仍缺官方归属与传播起源核对','有界发射台及市场提示公开页面，实际尝试见叙事明细','读取可访问的项目、发射台及社区来源并核对 exact CA'],
};
function renderClusterCompleteness(report) {
  const node=$('cluster-completeness');
  const contract=report.analysis_completeness;
  const valid=contract?.version===1 && contract.status==='INCOMPLETE_EVIDENCE' && Array.isArray(contract.requirements);
  clusterCompletenessLabel=valid ? '证据不完整' : contract ? '完整性状态无法核实' : '完整性尚未评估';
  const states={PARTIAL:'部分覆盖',UNAVAILABLE:'来源不可用',NOT_COLLECTED:'尚未采集'};
  const requirements=valid ? contract.requirements : [];
  const ranks=report.holder_rankings;
  const rankProof=ranks?.status==='COMPLETE_SNAPSHOT' && holderRankSupplyBasis(ranks)!==null;
  const balanceProof=!independentSlotConflict(report,ranks?.snapshot_slot) &&
    (rankProof || holderBinaryMassView(ranks?.raw_balance_check || {},report.mint,ranks?.response_sha256).verified);
  const reads=report.collection_checkpoint;
  const selectedFunding=report.coverage?.funding_scope==='SELECTED_WALLET_ONLY';
  const readInterval=reads?.version===1 && Number.isFinite(reads.source_epoch_started_at) && reads.source_epoch_started_at>0 &&
    Number.isFinite(reads.last_source_read_at) && reads.last_source_read_at>=reads.source_epoch_started_at
    ? '<p>本轮读取区间：'+esc(new Date(reads.source_epoch_started_at*1000).toLocaleString('zh-CN'))+' 至 '+
      esc(new Date(reads.last_source_read_at*1000).toLocaleString('zh-CN'))+'。各来源与缓存保留各自观测时点，任务结束不代表全部数据已刷新到结束时点。</p>' : '';
  // Fixed domain labels only. Unknown, duplicated or missing rows cannot hide a
  // coverage gap, and unsupported COMPLETE claims never produce a green state.
  const gaps=Object.entries(clusterRequiredEvidence).flatMap(([id,labels])=>{
    if (id==='wallet_history' && selectedFunding) labels=['目标币账户历史与资金','历史账户和买入证据仍可能有缺口','所选目标币账户的历史窗口','按所选钱包核对本币买入交易'];
    const rows=requirements.filter(r=>r && r.id===id);
    const recordedVerified=rows.length===1 && rows[0].status==='VERIFIED_SNAPSHOT';
    if (valid && recordedVerified && ((id==='holder_balances' && balanceProof)||(id==='holder_roles' && rankProof))) return [];
    const state=recordedVerified ? states.PARTIAL : rows.length===1 ? states[rows[0].status] : null;
    const sourceLabel=valid && rows.length===1 && rows[0].status==='NOT_COLLECTED'
      ? '无（尚未采集）' : valid ? labels[2] : '未记录，旧报告未做本轮来源复核';
    return ['<li><strong>'+esc(labels[0])+'</strong>：'+esc(state || '尚未评估')+'。'+esc(labels[1])+
      '。已用来源：'+esc(sourceLabel)+'；下一来源：'+esc(labels[3])+'。</li>'];
  });
  node.innerHTML='<h2>'+esc(clusterCompletenessLabel)+'</h2><p>任务执行结束与尽调完整性分别核实；余额排名已核实也不能证明完整历史或可买。</p>'+
    readInterval+
    (report.coverage?.history_scan_mode==='SOURCE_END' ? '<p>'+(selectedFunding?'目标币账户':'')+'历史按来源分页结束采集，不设固定分页数或账户数配额；来源失败、交易分类歧义和无法发现的历史账户仍分别保留缺口。</p>' : '')+
    (report.collection_checkpoint?.mode==='RESUMED_HISTORICAL_JOB' ? '<p>此报告从原任务继续完成，保留原始来源时间；任务完成时间不代表余额或行情已更新到当前。</p>' : '')+
    (!valid ? '<p>此报告没有受支持的完整性记录，保留原始证据，不补造已验收结论。</p>' : '')+
    '<details><summary>查看来源覆盖</summary><ul>'+gaps.join('')+'</ul></details>';
}

function renderClusterOpeningSummary(quick,flow,identity) {
  const q=quick || {};
  const dev=q.dev;
  const pump=identity?.pump;
  const owner=pump?.status==='VERIFIED_CHAIN_STATE' ? pump.creator : dev?.creator;
  const hasPct=value=>value!=null && value!=='' && Number.isFinite(Number(value));
  const devDetail=[
    hasPct(dev?.current_pct) ? '持有 '+pctText(dev.current_pct) : '',
    dev?.verified_sell ? '有已核实卖出' : '',
  ].filter(Boolean).join('　');
  const group=(row,label)=>Number.isSafeInteger(row?.count) ? fact(label,esc(row.count)+' 个钱包',esc([
    hasPct(row.bought_pct) ? '开盘买入 '+pctText(row.bought_pct) : '',
    hasPct(row.current_pct) ? '当前持有 '+pctText(row.current_pct) : '',
  ].filter(Boolean).join('　'))) : '';
  const risk=q.chain_permission_status==='RISK' ? fact('权限','存在活动权限或扩展风险')
    : q.chain_permission_status==='PASS' ? fact('权限','已查权限无活动风险') : '';
  const cards=risk+(hasPct(q.top10_ex_pool_program_pct) ?
    fact('前十持仓',clusterMetricValue(q.top10_ex_pool_program_pct),'排除已核实池') : '')+
    (seriesAddress(owner) ? fact('创建者',ownerCell(owner),esc(devDetail)) : '')+
    (flow?.status==='OK' ? group(q.snipers,'开盘狙击者')+group(q.bundles,'疑似捆绑')+group(q.first_buyers,'前 70 买家') : '');
  return cards ? '<div class="cluster-metrics">'+cards+'</div>' : '';
}

function renderClusterOpening(report) {
  const r=report.holder_rankings || {};
  const safeTop10=holderRankSupplyBasis(r) && !independentSlotConflict(report,r.snapshot_slot) ?
    r.metrics?.GLOBAL_EX_VERIFIED_POOLS_OWNER_TOP10_PCT : null;
  const prior=report.query_scope==='full' && report.overview_opening?.ca_job_id===report.base_job_id
    ? report.overview_opening : null;
  const view={...(report.quick_check || prior?.quick_check),
    top10_ex_pool_program_pct:safeTop10,
    chain_permission_status:report.assessment?.chain_permission_status,
  };
  const flow=report.launch_flow || prior?.launch_flow;
  const priorTime=prior ? clusterKnownTime(prior.observed_at) : '';
  const priorNote=priorTime ? '<p class="cluster-quick-note">开盘快照 '+esc(priorTime)+'</p>' : '';
  $('cluster-quick-check').innerHTML=priorNote+renderClusterOpeningSummary(view,flow,report.launch_identity);
  const rows=Array.isArray(flow?.buyers) ? flow.buyers : [];
  $('cluster-launch-buyers-details').hidden=!flow || flow.status==='NOT_REQUESTED';
  const panel=$('cluster-quick-check').closest?.('section');
  if (panel) panel.hidden=!$('cluster-quick-check').innerHTML && $('cluster-launch-buyers-details').hidden;
  const states={HOLDING:'持有',ADDED:'当前余额更多',PARTIAL_REDUCED:'当前余额减少',CLEARED:'当前余额为 0'};
  $('cluster-launch-buyers').innerHTML=rows.map(r=>{
    const date=clusterKnownTime(r.first_block_time);
    const tx=r.first_signature ? clusterSourceLink('https://solscan.io/tx/'+encodeURIComponent(r.first_signature),'原交易') : '';
    return '<tr><td>'+esc(r.rank)+'</td><td>'+ownerCell(r.owner)+'</td><td>'+esc(frankD2Decimal(r.bought_raw,report.decimals))+
      '</td><td>'+esc(frankD2Decimal(r.current_raw,report.decimals))+'</td><td>'+esc(states[r.status] || '未核实')+
      '</td><td>'+esc(date)+' '+tx+'</td></tr>';
  }).join('') || '<tr><td colspan="6" class="empty">'+(flow?.status==='OK' ? '在已验证的开盘窗口未检出买家' : '未取得可核实的开盘买家')+'</td></tr>';
}

function clusterWalletButton(report,owner) {
  if (!/^[0-9a-f]{32}$/.test(report.ca_job_id || '') || !/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(owner || '')) return '';
  return '<button class="link-btn compact" type="button" data-cluster-owner="'+esc(owner)+'">查询钱包明细</button>';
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
  return '<details class="cluster-detail-fold"><summary>默认代币账户历史补查（ATA）</summary>'+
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
  $('cluster-wallet-detail').innerHTML=
    '<p>钱包 '+ownerCell(owner)+' · CA <code>'+esc(report.mint)+'</code></p>'+
    '<div class="cluster-preview-items">'+fact('摘要快照余额',esc(frankD2Decimal(detail.raw,report.decimals)),esc(clusterMarketFreshness(null,detail.balance_observed_at)))+
    fact('占比',clusterMetricValue(detail.supply_pct))+fact('首次取得',acquisitionCell(detailRow))+
    funding+'</div>'+renderCanonicalAtaHistory(report)+
    '<details class="cluster-detail-fold"><summary>查看该钱包的关系证据与覆盖</summary>'+
    '<p>此明细仅核对选中的 Owner 和这个 CA。</p>'+(rows ? '<ul>'+rows+'</ul>' : '<p>已读范围未取得可展示的关系证据。</p>')+
    renderClusterHistoryWindows(report.coverage || {})+'</details>';
}

function seriesAddress(v) { return typeof v==='string' && /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(v); }
let clusterChartPages=[];
let clusterChartPage=0;
function clusterSeriesPools(report) {
  const m=report?.market;
  if (!report || report.token_profile?.status!=='OK' || report.token_profile?.is_initialized!==true ||
      m?.chain!=='solana' || m.mint!==report.mint || !seriesAddress(report.mint) ||
      !['overview','full'].includes(report.query_scope) || !/^[a-f0-9]{32}$/.test(report.ca_job_id||'')) return [];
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

function clearClusterSeries() {
  clusterSeriesVersion++;
  clusterSeries=null;
  clusterChartPages=[];
  clusterChartPage=0;
  $('cluster-series-pagination').hidden=true;
  $('cluster-series-chart').innerHTML='';
  $('cluster-series-trades').innerHTML='';
  $('cluster-series-actors').innerHTML='';
}

function prepareClusterSeries(report) {
  if (!$('cluster-series-panel')) return;
  clearClusterSeries();
  const pools=clusterSeriesPools(report);
  // Keep the initial chart and trades aligned with the pool that priced the summary.
  const reverse=report?.market?.reason==='NO_BASE_TOKEN_PAIR' ? verifiedReversedMarket(report) : null;
  if (reverse && Number.isFinite(Number(reverse.price_usd)) && Number(reverse.price_usd)>0) {
    const index=pools.indexOf(reverse.pool_address);
    if (index>0) pools.unshift(pools.splice(index,1)[0]);
  }
  $('cluster-series-panel').hidden=!pools.length;
  const select=$('cluster-series-pool');
  const market=report?.market;
  const candidates=[market?.main_pair,...(Array.isArray(market?.pool_candidates) ? market.pool_candidates : [])];
  select.innerHTML=pools.map((pool,i)=>{
    const candidate=candidates.find(row=>row?.pair_address===pool);
    const venue=typeof candidate?.dex_id==='string' && candidate.dex_id.trim() ? candidate.dex_id : '';
    const label=(venue ? venue+' ' : '')+short(pool,6,4);
    return '<option value="'+esc(pool)+'">'+esc((i===0 ? '主池 ' : '')+label)+'</option>';
  }).join('');
  select.value=pools[0] || '';
  if (!['5m','1h','1d'].includes($('cluster-series-period').value)) $('cluster-series-period').value='5m';
  $('cluster-series-load').disabled=false;
  $('cluster-series-status').textContent='';
  $('cluster-series-side').value='ALL';
  $('cluster-series-wallet').value='';
}

function clusterSeriesReadNotice(section) {
  if (!section || typeof section.source_attempted!=='boolean') return '';
  const time=clusterKnownTime(section.observed_at);
  const observed=time?' · 本数据读取于 '+time:'';
  let message='';
  if (section.source_coalesced===true) {
    if (section.status==='OK') message='共用同一来源读取'+observed;
    else if (section.status==='STALE') message='共用的来源读取未返回可用数据，显示上次数据'+observed;
    else message='共用的来源读取未取得数据';
  }
  else if (section.status==='STALE') message=(section.source_attempted?'本次来源未返回可用数据':'本次未访问来源')+'，显示上次数据'+observed;
  else if (section.cache==='FRESH') message='本次读取本机缓存'+observed;
  else if (section.source_attempted) message=section.status==='OK'?'本次访问来源'+observed:'本次访问来源，未取得数据';
  else if (section.reason==='RATE_LIMIT') message='来源限流，本次未访问来源';
  return message?'<p>'+esc(message)+'</p>':'';
}

function clusterSeriesChart(chart, chartWidth=760) {
  const notice=clusterSeriesReadNotice(chart);
  if (!chart || !['OK','STALE'].includes(chart.status)) return notice+'<p>价格走势暂未取得。</p>';
  const rows=(Array.isArray(chart.rows)?chart.rows:[]).filter(row=>Array.isArray(row)&&row.length===6 &&
    row.every((v,i)=>Number.isFinite(Number(v)) && (i===5?Number(v)>=0:Number(v)>0)));
  if (!rows.length) return notice+'<p>此池本窗口未返回 K 线。</p>';
  const high=Math.max(...rows.map(x=>+x[2])),low=Math.min(...rows.map(x=>+x[3]));
  const maxV=Math.max(...rows.map(x=>+x[5]),1e-100), first=+rows[0][0], last=+rows.at(-1)[0];
  const plotStart=12, plotEnd=chartWidth-84;
  const plotHeight=chartWidth>=600 ? 134 : 108;
  const plotBottom=plotHeight+15, volumeBottom=plotBottom+32, chartHeight=volumeBottom+26;
  const pos=at=>last===first ? (plotStart+plotEnd)/2 : plotStart+7+(at-first)/(last-first)*(plotEnd-plotStart-14);
  const y=p=>high===low ? plotBottom-plotHeight/2 : plotBottom-(p-low)/(high-low)*plotHeight;
  const width=Math.max(1,Math.min(8,(plotEnd-plotStart)/Math.max(rows.length,1)*0.58));
  const priceTick=value=>formatUnitPrice(value,{prefix:'$'});
  const timeTick = value => new Date(value*1000).toLocaleString('zh-CN',{
    month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false,
  });
  const levels=high===low ? [high] : [(high+low)/2,high,low];
  const labels=new Set();
  const grid=levels.map(price=>{
    const tick=priceTick(price), at=y(price);
    const line='<line class="chart-grid" x1="'+plotStart+'" x2="'+plotEnd+'" y1="'+at+'" y2="'+at+'"/>';
    if (labels.has(tick)) return line;
    labels.add(tick);
    return line+'<text class="chart-axis" x="'+(plotEnd+6)+'" y="'+(at+4)+'">'+esc(tick)+'</text>';
  }).join('');
  const times='<text class="chart-axis" x="'+plotStart+'" y="'+(chartHeight-8)+'">'+esc(timeTick(first))+'</text>'+
    (first===last ? '' : '<text class="chart-axis" x="'+plotEnd+'" y="'+(chartHeight-8)+'" text-anchor="end">'+esc(timeTick(last))+'</text>');
  const bars=rows.map((row)=>{
    const [at,o,h,l,c,v]=row.map(Number),x=pos(at),stroke=c>=o?'#37c593':'#ed7883';
    const label=clusterMarketFreshness(null,at)+' · 开 '+formatUnitPrice(row[1])+' · 高 '+formatUnitPrice(row[2])+
      ' · 低 '+formatUnitPrice(row[3])+' · 收 '+formatUnitPrice(row[4])+' · 成交额 '+row[5]+' USD';
    return '<g><title>'+esc(label)+'</title><line x1="'+x+'" y1="'+y(h)+'" x2="'+x+'" y2="'+y(l)+'" stroke="'+stroke+'"/>'+
      '<rect x="'+(x-width/2)+'" y="'+Math.min(y(o),y(c))+'" width="'+width+'" height="'+Math.max(1,Math.abs(y(o)-y(c)))+'" fill="'+stroke+'"/>'+
      '<rect x="'+(x-width/2)+'" y="'+(volumeBottom-v/maxV*22)+'" width="'+width+'" height="'+(v/maxV*22)+'" fill="'+stroke+'" opacity=".55"/></g>';
  }).join('');
  const values=rows.slice().reverse().map(row=>'<tr><td>'+esc(clusterMarketFreshness(null,row[0]))+'</td>'+
    row.slice(1,5).map(v=>'<td>'+esc(formatUnitPrice(v))+'</td>').join('')+'<td>'+esc(row[5])+'</td></tr>').join('');
  return (notice || (chart.status==='STALE' ? '<p>上次更新 '+esc(clusterKnownTime(chart.observed_at))+'</p>' : ''))+
    '<svg class="cluster-series-svg" viewBox="0 0 '+chartWidth+' '+chartHeight+'" role="img" aria-label="所选池美元价格 K 线及成交额">'+grid+bars+times+'</svg>'+
    '<details><summary>逐根 K 线数据</summary><div class="holder-table-wrap" tabindex="0" role="region" aria-label="K 线数据表"><table class="holder-table">'+
    '<thead><tr><th>时间</th><th>开盘</th><th>最高</th><th>最低</th><th>收盘</th><th>成交额（USD）</th></tr></thead><tbody>'+values+'</tbody></table></div></details>';
}

function renderClusterSeriesTrades() {
  const section=clusterSeries?.trades;
  const notice=clusterSeriesReadNotice(section);
  if (!section || !['OK','STALE'].includes(section.status)) {
    $('cluster-series-trades').innerHTML=notice+'<p>近期成交暂未取得。</p>';
    $('cluster-series-actors').innerHTML='';
    return;
  }
  const side=$('cluster-series-side').value,wallet=$('cluster-series-wallet').value.trim();
  const rows=Array.isArray(section.rows)?section.rows:[];
  const selected=rows.filter(r=>(side==='ALL'||r.side===side)&&(!wallet||r.wallet===wallet));
  const actors=new Map();
  for (const r of selected) {
    if (!r.wallet) continue;
    const counts=actors.get(r.wallet)||[0,0];
    counts[r.side==='BUY'?0:1]++;
    actors.set(r.wallet,counts);
  }
  const entries=[...actors].sort((a,b)=>(b[1][0]+b[1][1])-(a[1][0]+a[1][1])||a[0].localeCompare(b[0]));
  const coverage=section.coverage || {};
  const tx=/^[1-9A-HJ-NP-Za-km-z]{64,88}$/;
  const body=selected.map(r=>'<tr><td>'+esc(clusterMarketFreshness(null,r.at))+'</td><td>'+(r.side==='BUY'?'买入':'卖出')+
    '</td><td>'+esc(r.quantity)+'</td><td>'+esc(formatUnitPrice(r.price_usd,{missing:'未取得'}))+'</td><td>'+
    (seriesAddress(r.wallet)?ownerCell(r.wallet):'未知')+'</td><td>'+
    (tx.test(r.signature)?'<a href="https://solscan.io/tx/'+encodeURIComponent(r.signature)+'" target="_blank" rel="noreferrer">原交易 ↗</a>':'未核实')+'</td></tr>').join('');
  const first=clusterKnownTime(coverage.earliest), last=clusterKnownTime(coverage.latest);
  const window=first && last ? first+' 至 '+last : '';
  $('cluster-series-trades').innerHTML=notice+(window || (!notice && section.status==='STALE') ?
    '<p>'+esc([!notice && section.status==='STALE' ? '上次更新 '+clusterKnownTime(section.observed_at) : '',window].filter(Boolean).join('　'))+'</p>' : '')+
    (body?'<div class="holder-table-wrap" tabindex="0" role="region" aria-label="近期成交数据表"><table class="holder-table"><thead><tr><th>时间</th><th>方向</th><th>目标币数量</th><th>USD 单价</th><th>发起地址</th><th>交易</th></tr></thead><tbody>'+body+'</tbody></table></div>':'<p>当前范围没有可展示的成交。</p>');
  $('cluster-series-actors').innerHTML=entries.length ?
    '<details><summary>本池近期交易者</summary><ul>'+
    entries.map(([who,[buy,sell]])=>'<li>'+ownerCell(who)+'　买 '+buy+'　卖 '+sell+'</li>').join('')+'</ul></details>' : '';
}

function caChartWidth() {
  const chart=$('cluster-series-chart');
  if (!chart.clientWidth || typeof getComputedStyle!=='function') return 760;
  const style=getComputedStyle(chart);
  return Math.max(220,Math.round(chart.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight)));
}

let renderedCaChartWidth=0;
function paintClusterChart() {
  const page=clusterChartPages[clusterChartPage];
  const chart=$('cluster-series-chart'), open=chart.querySelector('details')?.open;
  renderedCaChartWidth=caChartWidth();
  chart.innerHTML=clusterSeriesChart(page,renderedCaChartWidth);
  if (open && chart.querySelector('details')) chart.querySelector('details').open=true;
}

function renderClusterChartPage() {
  const page=clusterChartPages[clusterChartPage];
  const older=clusterChartPages[clusterChartPage+1] || page?.coverage?.next_before;
  paintClusterChart();
  $('cluster-series-pagination').hidden=!page?.rows?.length || (!older && clusterChartPage===0);
  $('cluster-series-newer').disabled=clusterChartPage===0;
  $('cluster-series-older').disabled=!older;
}

if (typeof ResizeObserver==='function' && $('cluster-series-chart')) {
  new ResizeObserver(()=>{
    if (clusterCurrentView==='cluster' && clusterChartPages[clusterChartPage]?.rows?.length &&
        renderedCaChartWidth!==caChartWidth()) paintClusterChart();
  }).observe($('cluster-series-chart'));
}

async function loadClusterSeries(older=false,refresh=false) {
  const report=clusterVisibleReport,pool=$('cluster-series-pool').value,period=$('cluster-series-period').value;
  if (!clusterSeriesPools(report).includes(pool) || !['5m','1h','1d'].includes(period) ||
      $('cluster-mint').value.trim()!==report.mint || $('cluster-result').hidden || clusterCurrentView!=='cluster') return;
  older=older===true;
  const matchesSelection=series=>series?.mint===report.mint && series.job_id===report.ca_job_id &&
    series.pool===pool && series.period===period;
  const keepVisible=!older && refresh===true && matchesSelection(clusterSeries);
  let before;
  if (older) {
    if (clusterChartPages[clusterChartPage+1]) {
      clusterChartPage++;
      renderClusterChartPage();
      return;
    }
    before=clusterChartPages[clusterChartPage]?.coverage?.next_before;
    if (!Number.isSafeInteger(before) || before<=0) return;
  } else if (keepVisible) {
    clusterSeriesVersion++;
  } else clearClusterSeries();
  const generation=clusterSeriesVersion;
  const isCurrent=()=>generation===clusterSeriesVersion && report===clusterVisibleReport &&
    clusterCurrentView==='cluster' && pool===$('cluster-series-pool').value &&
    period===$('cluster-series-period').value && $('cluster-mint').value.trim()===report.mint &&
    !$('cluster-result').hidden;
  const status=$('cluster-series-status'),button=$('cluster-series-load');
  button.disabled=true;
  $('cluster-series-newer').disabled=true;
  $('cluster-series-older').disabled=true;
  status.textContent=older?'正在读取更早的 K 线…':'正在读取行情…';
  try {
    const query=new URLSearchParams({mint:report.mint,job_id:report.ca_job_id,pool,period});
    if (older) query.set('before',String(before));
    else if (refresh===true) query.set('refresh','1');
    const response=await fetch('/api/cluster-market-series?'+query,{cache:'no-store',headers:{'X-Frank-Research-Read':'1'}});
    const result=await response.json();
    if (!isCurrent()) return;
    if (!response.ok || !matchesSelection(result) ||
        result.source!=='GECKOTERMINAL_PUBLIC_API' || result.currency!=='USD') throw new Error();
    if (older) {
      const chart=result.chart;
      if (result.before!==before || chart?.coverage?.before!==before ||
          !['OK','STALE'].includes(chart.status) || !Array.isArray(chart.rows) ||
          chart.rows.some(row=>!Number.isSafeInteger(row[0]) || row[0]>=before) ||
          (chart.coverage.next_before!==null && chart.coverage.next_before!==chart.rows[0]?.[0])) throw new Error();
      if (!chart.rows.length) {
        clusterChartPages[clusterChartPage]={...clusterChartPages[clusterChartPage],
          coverage:{...clusterChartPages[clusterChartPage].coverage,next_before:null}};
        status.textContent='来源未返回更早的 K 线。';
        return;
      }
      clusterChartPages.push(chart);
      clusterChartPage++;
    } else {
      clusterSeries=result;
      clusterChartPages=result.chart ? [result.chart] : [];
      clusterChartPage=0;
      renderClusterSeriesTrades();
    }
    status.textContent='';
  } catch (_) {
    if (isCurrent()) status.textContent=older ? '暂时读不到更早的 K 线' :
      keepVisible ? '刷新失败，显示上次行情，可重试' : '行情暂不可用，可重试';
  } finally {
    if (isCurrent()) {
      button.disabled=false;
      renderClusterChartPage();
    }
  }
}

if ($('cluster-series-load')) {
  $('cluster-series-load').addEventListener('click',()=>void loadClusterSeries(false,true));
  $('cluster-series-older').addEventListener('click',()=>void loadClusterSeries(true));
  $('cluster-series-newer').addEventListener('click',()=>{
    if (clusterChartPage>0) {
      clusterChartPage--;
      renderClusterChartPage();
    }
  });
  for (const id of ['cluster-series-pool','cluster-series-period']) $(id).addEventListener('change',()=>void loadClusterSeries());
  $('cluster-series-side').addEventListener('change',renderClusterSeriesTrades);
  $('cluster-series-wallet').addEventListener('input',renderClusterSeriesTrades);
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

function caDisplayIdentity(mint, metadata, market) {
  const chain=metadata?.status==='VERIFIED_CHAIN_STATE' && metadata.mint===mint ? metadata : null;
  const index=market?.mint===mint ? market : null;
  const name=String(chain?.name || index?.name || '').trim();
  const symbol=String(chain?.symbol || index?.symbol || '').trim();
  return {name:name || symbol || '名称未核实',symbol:name && symbol && name.toLowerCase()!==symbol.toLowerCase() ? symbol : ''};
}

function renderClusterReport(report) {
  clusterClearNarrativeSupplement();
  clusterVisibleReport=report;
  $('cluster-result').hidden = false;
  $('cluster-preview').hidden = true;
  $('cluster-wallet-panel').hidden = true;
  $('cluster-full-query-controls').hidden=report.query_scope!=='overview' || !/^[0-9a-f]{32}$/.test(report.ca_job_id || '');
  let untranslated;
  $('cluster-story').innerHTML=clusterNarrativeHeadline(report,text=>{untranslated=text;});
  if (untranslated) bindClusterStoryTranslation(report,untranslated);
  prepareClusterSeries(report);
  renderClusterOpening(report);
  renderHolderRankings(report);
  const holderTitle=$('cluster-holder-title');
  if (holderTitle) holderTitle.textContent=report.query_scope==='overview' && report.holder_rankings?.status==='NOT_REQUESTED' ? '持有人样本' : '持有人';
  renderClusterCompleteness(report);
  const coverage = report.coverage || {};
  const metrics = report.metrics || {};
  const mint = report.mint || '';
  const strictComplete = coverage.special_normalization_complete === true &&
    (coverage.sample_owner_rank_complete ?? coverage.eligible_owner_rank_complete) === true && coverage.snapshot_consistent === true;
  const ctrl = report.probable_control_clusters || [];
  const exec = report.probable_execution_clusters || [];
  const rel = report.confirmed_relation_groups || [];
  const unresolvedEdges = report.unresolved_relation_edges || [];
  const errors = report.transaction_errors || [];
  const profile = report.token_profile || {};
  const market = report.market || {};
  const mainPair = market.main_pair || {};
  const assessment = report.assessment || {};

  const {name:tokenName,symbol:tokenSymbol}=caDisplayIdentity(mint,report.launch_identity?.metadata,market);
  const marketBound=profile.status==='OK' && profile.is_initialized===true && market.status==='OK' &&
    market.chain==='solana' && market.mint===mint && mainPair.base_address===mint &&
    /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(mainPair.pair_address || '') &&
    /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(mainPair.quote_address || '') &&
    new Set([mint,mainPair.pair_address,mainPair.quote_address]).size===3 &&
    (!Array.isArray(market.pool_candidates) || market.pool_candidates.filter(p=>p?.pair_address===mainPair.pair_address)
      .every(p=>(p.base_address===mint && p.quote_address===mainPair.quote_address) ||
        (p.quote_address===mint && p.base_address===mainPair.quote_address)));
  const reverse=marketBound ? null : verifiedReversedMarket(report);
  const price=marketBound ? market.price_usd : reverse?.price_usd;
  const liquidity=marketBound ? mainPair.liquidity_usd : reverse?.pool_liquidity_usd;
  const positive=v=>v!==null && v!==undefined && Number.isFinite(Number(v)) && Number(v)>0;

  $('cluster-summary').innerHTML = [
    ['代币', '<span>' + esc(tokenName) + '</span>' + (tokenSymbol ? '<span class="subvalue">' + esc(tokenSymbol) + '</span>' : '')],
    ['CA', '<code class="summary-ca">' + esc(mint) + '</code>' + copyButton(mint,'复制 CA')],
    ['参考价', positive(price) ? esc(formatUnitPrice(price,{prefix:'$'})) : '<span class="unresolved">不可用</span>'],
    ['全稀释估值（FDV）', esc(usd(marketBound ? (market.fdv_usd ?? mainPair.fdv_usd) : null))],
    ['流动性', esc(usd(liquidity))],
    ['24 小时成交额',esc(usd(marketBound ? mainPair.volume?.h24 : null))],
  ].map(([k,v]) => '<div class="cluster-summary-card"><span>' + k + '</span><strong>' + v + '</strong></div>').join('');

  const activeAuthorities = assessment.active_authorities || [];
  const activeExtensionRisks=assessment.active_extension_risks || [];
  const unresolvedExtensionRisks=assessment.unresolved_extension_risks || [];
  let chainConclusion = '合约权限未确认';
  if (assessment.chain_permission_status === 'PASS') {
    chainConclusion = 'Mint authority 与 Freeze authority 均未活动；已解析的敏感 Token-2022 扩展未发现活动风险。';
  } else if (assessment.chain_permission_status === 'RISK') {
    const risks=activeAuthorities.concat(activeExtensionRisks.map(x => 'Token-2022 ' + (x.name || '扩展') + ' / ' + (x.reason || 'ACTIVE_RISK')));
    chainConclusion = '存在活动链上权限/扩展风险：' + risks.join('、') + '。';
  } else if (assessment.chain_permission_status === 'UNRESOLVED' && unresolvedExtensionRisks.length) {
    chainConclusion = '存在 Token-2022 敏感扩展，但当前 RPC 解析信息不足以判断其是否活动：' +
      unresolvedExtensionRisks.map(x => (x.name || '扩展') + ' / ' + (x.reason || 'UNRESOLVED')).join('、') + '。';
  }

  let clusterConclusion = '钱包集群状态未确认';
  if (assessment.cluster_status === 'PROBABLE_CONTROL_CLUSTER_PRESENT') {
    clusterConclusion = '发现可能共同控制集群，最大占比 ' + (metrics.LARGEST_PROBABLE_CONTROL_CLUSTER_PCT || '未知') + '%。';
  } else if (assessment.cluster_status === 'WALLET_CLUSTER_UNRESOLVED') {
    const unknownShare = metrics.UNRESOLVED_MATERIAL_HOLDER_PCT;
    clusterConclusion = '当前未完成全部钱包归因；重大未确认持仓约 ' +
      (unknownShare == null || unknownShare === 'UNRESOLVED' ? '未确认' : unknownShare + '%') +
      '。不能写成“筹码已确认干净”。';
  } else if (assessment.cluster_status === 'NO_MATERIAL_CONTROL_CLUSTER_FOUND') {
    clusterConclusion = '当前 bounded scan 未发现重大 probable control cluster。';
  }

  if (rel.length) {
    const confirmedMax = Math.max(...rel.map(x=>Number(x.supply_pct)).filter(Number.isFinite));
    if (Number.isFinite(confirmedMax)) {
      clusterConclusion = '发现直接资金或代币关系，最大关联组约 ' + n(confirmedMax,2) +
        '%；这不能证明同一控制人。' + clusterConclusion;
    }
  }

  let marketConclusion = '当前市场数据未取到。';
  if (marketBound && positive(price)) {
    const h24 = (mainPair.volume || {}).h24;
    marketConclusion = '参考价 ' + formatUnitPrice(market.price_usd,{prefix:'$'}) +
      ' · 全稀释估值 ' + usd(market.fdv_usd) +
      ' · 主池流动性 ' + usd(mainPair.liquidity_usd) +
      ' · 24h 成交 ' + usd(h24) + '。';
  }

  const structureConclusion=assessmentLabel[assessment.trading_status] || assessment.trading_status || '等待数据';
  $('cluster-conclusion').innerHTML =
    '<div class="conclusion-leads">' +
      '<div class="conclusion-lead"><span>链上 / 市场结构结论</span><strong>' + esc(structureConclusion) + '</strong></div>' +
    '</div>' +
    '<div class="conclusion-grid">' +
      '<div><b>链上权限</b><p>' + esc(chainConclusion) + '</p></div>' +
      '<div><b>Holder / Cluster</b><p>' + esc(clusterConclusion) + '</p></div>' +
      '<div><b>市场状态</b><p>' + esc(marketConclusion) + '</p></div>' +
    '</div>' +
    '<details class="cluster-assessment-history"><summary>历史判断变化（仅供复核）</summary>' +
    renderAssessmentHistory(report.assessment_history) + '</details>';

  const supplyApprox = report.supply_raw == null || report.decimals == null
    ? NaN : Number(report.supply_raw) / (10 ** Number(report.decimals));
  $('cluster-token-profile').innerHTML =
    fact('名称 / Symbol','<span>' + esc(tokenName) + ' · ' + esc(tokenSymbol) + '</span>','名称来自市场元数据；权限来自链上') +
    fact('Token Program','<span>' + esc(profile.token_program || '未确认') + '</span>') +
    fact('Supply','<span>' + esc(Number.isFinite(supplyApprox) ? n(supplyApprox,2) : '暂无') + '</span>') +
    fact('Mint authority',authorityText(profile.mint_authority,profile.status)) +
    fact('Freeze authority',authorityText(profile.freeze_authority,profile.status)) +
    fact('Metadata update authority',authorityText(profile.metadata_update_authority,profile.metadata_update_authority_status==='CHAIN_PARSED' ? 'OK' : 'UNAVAILABLE')) +
    fact('Token-2022 扩展','<span>' + esc((profile.extensions || []).join(', ') || '无已解析扩展') + '</span>') +
    fact('活动扩展风险','<span>' + ((profile.active_extension_risks || []).length ? '<span class="warn-text">' + esc((profile.active_extension_risks || []).map(x => (x.name || '扩展') + ': ' + (x.reason || 'ACTIVE_RISK')).join(', ')) + '</span>' : '<span class="ok-text">未发现</span>') + '</span>') +
    fact('非活动敏感扩展','<span>' + esc((profile.inactive_sensitive_extensions || []).map(x => x.name || '扩展').join(', ') || '无') + '</span>') +
    fact('待核实敏感扩展','<span>' + ((profile.unresolved_sensitive_extensions || []).length ? '<span class="warn-text">' + esc((profile.unresolved_sensitive_extensions || []).map(x => x.name || '扩展').join(', ')) + '</span>' : '<span class="ok-text">无</span>') + '</span>');

  const h24tx=(mainPair.txns || {}).h24 || {};
  const h1tx=(mainPair.txns || {}).h1 || {};
  const safeMarketUrl=safeHttpUrl(mainPair.url);
  const marketUrl=safeMarketUrl
    ? '<a class="link-btn compact" href="' + esc(safeMarketUrl) + '" target="_blank" rel="noreferrer">市场页 ↗</a>'
    : '';
  const pairLink=mainPair.pair_address
    ? '<a class="link-btn compact" href="https://solscan.io/account/' + encodeURIComponent(mainPair.pair_address) + '" target="_blank" rel="noreferrer">Pool ↗</a>'
    : '';

  $('cluster-market').innerHTML = (marketBound ?
    fact('查询时参考价','<span>' + (positive(price) ? formatUnitPrice(price,{prefix:'$'}) : '<span class="unresolved">不可用</span>') + '</span>','DexScreener 参考价') +
    fact('全稀释估值（FDV）','<span>' + usd(market.fdv_usd) + '</span>') +
    fact('主池流动性','<span>' + (market.status==='OK' ? usd(mainPair.liquidity_usd) : '暂无') + '</span>') +
    fact('24h 成交额','<span>' + (market.status==='OK' ? usd((mainPair.volume || {}).h24) : '暂无') + '</span>') +
    fact('24h 买 / 卖','<span>' + esc((h24tx.buys ?? '—') + ' / ' + (h24tx.sells ?? '—')) + '</span>') +
    fact('1h 买 / 卖','<span>' + esc((h1tx.buys ?? '—') + ' / ' + (h1tx.sells ?? '—')) + '</span>') +
    fact('价格变化','<span>1h ' + esc(pctText((mainPair.price_change || {}).h1)) + ' · 24h ' + esc(pctText((mainPair.price_change || {}).h24)) + '</span>') +
    fact('主池 / DEX','<span>' + esc((mainPair.dex_id || '未确认') + ' · ' + short(mainPair.pair_address || '',7,5)) + '</span>',pairLink + ' ' + marketUrl) + renderMarketComparison(market,mint) :
    reverse ? fact('目标 CA 的参考价','<span>'+esc(formatUnitPrice(price,{prefix:'$'}))+'</span>', '独立索引提供的目标币美元字段') :
    '<p>未取得可绑定本代币与交易池的市场报价。</p>') + renderPoolVaults(report);

  const primary = [
    'RAW_TOP10_PCT','KNOWN_EX_LP_TOP10_PCT','DEV_LINKED_CLUSTER_PCT',
    'LARGEST_PROBABLE_CONTROL_CLUSTER_PCT','UNRESOLVED_MATERIAL_HOLDER_PCT'
  ];
  const extra = [
    'EX_LP_TOP10_PCT','EX_SPECIAL_TOP10_PCT','LARGEST_CONFIRMED_RELATION_GROUP_PCT',
    'LARGEST_PROBABLE_EXECUTION_CLUSTER_PCT','CLUSTER_ADJUSTED_TOP10_PCT'
  ];
  const renderConcentration = key => {
    const value = !strictComplete && ['EX_LP_TOP10_PCT','EX_SPECIAL_TOP10_PCT','DEV_LINKED_CLUSTER_PCT','CLUSTER_ADJUSTED_TOP10_PCT'].includes(key) ? 'UNRESOLVED' : metrics[key];
    let display = clusterMetricValue(value);
    // A zero is an empty result within covered evidence, not proof of absence.
    if ((typeof value === 'number' || (typeof value === 'string' && value.trim() !== '')) && Number(value) === 0) {
      if (key === 'LARGEST_PROBABLE_CONTROL_CLUSTER_PCT') display = '已覆盖样本中未建立共同控制证据（不代表不存在隐蔽控制）';
      if (key === 'LARGEST_PROBABLE_EXECUTION_CLUSTER_PCT') display = '已覆盖样本中未建立共同执行证据';
    }
    return '<div class="cluster-metric"><span>' + esc(clusterMetricLabel[key] || key) + '</span><strong>' + display + '</strong></div>';
  };
  $('cluster-metrics').innerHTML = primary.map(renderConcentration).join('') +
    '<details class="cluster-extra-metrics"><summary>查看其余集中度指标</summary><div class="cluster-metrics-extra">' +
    extra.map(renderConcentration).join('') + '</div></details>';

  $('cluster-holders').innerHTML = (report.holders || []).map(h =>
    '<tr><td>' + esc(h.rank) + '</td><td>' + ownerCell(h.owner) + '</td><td>' +
    clusterMetricValue(h.supply_pct) + '</td><td>' + holderRole(h) + '</td><td>' +
    fundingCell(h,coverage.funding_scope) + '</td><td>' + acquisitionCell(h) + '</td><td>'+clusterWalletButton(report,h.owner)+'</td></tr>'
  ).join('') || '<tr><td colspan="7" class="empty">没有已解析的持有人</td></tr>';
  clusterRefreshDetailActions();

  const rpcFailures=Object.values(coverage.rpc_endpoint_failures || {}).reduce((a,b)=>a+Number(b||0),0);
  const warnings = [];
  if (coverage.special_normalization_complete !== true) warnings.push('特殊地址身份归一化尚未完成。');
  if (coverage.eligible_owner_rank_complete !== true) warnings.push('完整持有人排名尚未核实；已解析样本排除池/Vault 后 Top10 仅代表样本，不能视为全局精确值。');
  if (coverage.snapshot_consistent !== true) warnings.push('原始 Top20 样本与供给尚未核对到同一 slot，该样本的严格集中度保持未确认。');
  const gapLabels = {
    NO_RESOLVED_HOLDERS:'没有已解析持有人', SUPPLY_UNAVAILABLE:'代币供给尚未核实',
    TOP_ACCOUNT_RESOLUTION_GAPS:'部分 Top20 账户尚未解析',
    TOP_ACCOUNT_CONTEXT_CONFLICT:'Top20 账户身份、精度或同 slot 金额未通过核对；相关精确比例已撤下',
    OWNER_HISTORY_NOT_SCANNED:'部分钱包历史尚未扫描',
    MULTIPLE_TOKEN_ACCOUNTS_PER_OWNER:'同一钱包存在多个代币账户，逐账户覆盖仍不证明全经济历史',
    OWNER_ACCOUNT_SELECTION_INCOMPLETE:'部分已发现账户因本轮账户上限未选择',
    OWNER_ACCOUNT_SNAPSHOT_CONFLICT:'Top20 与当前账户来源的 Owner 不一致，未合并为已核实账户集合',
    HISTORICAL_ACCOUNT_CONTEXT_GAPS:'部分交易的历史账户上下文无法核实',
    HISTORICAL_ACCOUNT_EVIDENCE_LIMIT:'历史账户余额记录达到本轮保存上限',
    HISTORICAL_ACCOUNT_SCAN_INCOMPLETE:'部分历史发现账户未补查，原因见逐账户记录',
    TRANSACTION_READ_GAPS:'历史交易存在读取缺口',
    HOLDER_ENUMERATION_INCOMPLETE:'完整持有人来源仍未核实',
    GLOBAL_OWNER_HISTORY_NOT_SCANNED:'完整来源中的部分重大 Owner 尚未覆盖历史',
    HISTORY_PAGINATION_INCOMPLETE:'部分历史窗口达到页数上限、来源失败或来源信息不足',
  };
  const gaps = Array.isArray(coverage.gaps) ? coverage.gaps : [];
  const gapMessages = Object.keys(gapLabels).filter(key => gaps.includes(key)).map(key => gapLabels[key]);
  if (gapMessages.length) warnings.push('尚缺证据：' + gapMessages.join('；') + '。');
  if (unresolvedEdges.length) warnings.push('存在 ' + unresolvedEdges.length + ' 条未确认共同 funder/signer/归集关系，未升级为共同控制。');
  if (errors.length) warnings.push('历史读取／分类缺口共 ' + errors.length + ' 条观察记录，可能含重复；分类不明不等于 RPC 失败，覆盖率不是 100%。');
  if (rpcFailures) warnings.push('免费 RPC 共出现 ' + rpcFailures + ' 次失败/限流，系统已尝试自动降速或切换备用节点。');
  if (market.status!=='OK') warnings.push('市场参考数据不可用：' + (market.reason || 'UNKNOWN') + '。链上 holder 结果仍可独立成立。');

  $('cluster-coverage').innerHTML =
    '<div class="coverage-grid">' +
      '<div><span>RPC 调用</span><strong>' + esc(coverage.rpc_calls ?? 0) + '</strong></div>' +
      '<div><span>本地缓存命中</span><strong>' + esc(coverage.rpc_cache_hits ?? 0) + '</strong></div>' +
      '<div><span>使用 RPC 节点</span><strong>' + esc(Object.keys(coverage.rpc_endpoint_calls || {}).length || 1) + '</strong></div>' +
      '<div><span>RPC 失败/限流</span><strong>' + esc(rpcFailures) + '</strong></div>' +
      '<div><span>初查每页目标币历史数</span><strong>' + esc(coverage.history_per_holder ?? 0) + '</strong></div>' +
      (coverage.funding_scope==='SELECTED_WALLET_ONLY'
        ? '<div><span>资金证据范围</span><strong>按选中钱包核对本币买入交易</strong></div>'
        : '<div><span>初查每页资金历史数</span><strong>' + esc(coverage.funding_lookback ?? 0) + '</strong></div>')+
    '</div>' +
    renderHolderClassificationGaps(report) +
    renderHistoryResolutions(report) +
    renderTransactionBatchEvidence(report) +
    renderHistoricalAccountEvidence(report) +
    renderOwnerAccountHistory(coverage) +
    renderClusterHistoryWindows(coverage) +
    renderLaunchIdentity(report) +
    renderNarrativeAttempts(report) +
    '<div class="trust-box">' + (warnings.map(x => '<p>⚠ ' + esc(x) + '</p>').join('') || '<p class="ok-text">当前自动分析未发现覆盖率警告。</p>') + '</div>';

  $('cluster-control').innerHTML =
    rel.map(g => renderClusterGroup(g,'relation')).join('') +
    ctrl.map(g => renderClusterGroup(g,'control')).join('') ||
    '<div class="empty">当前 bounded evidence 未形成确认关系组或 probable 控制集群</div>';

  $('cluster-execution').innerHTML =
    exec.map(g => renderClusterGroup(g,'execution')).join('') ||
    '<div class="empty">当前 bounded evidence 未形成 probable 执行集群</div>';

  const edges = report.edges || [];
  const grouped = {};
  edges.forEach(e => grouped[e.type] = (grouped[e.type] || 0) + 1);
  $('cluster-evidence').innerHTML =
    '<div class="evidence-counts">' +
      Object.entries(grouped).sort((a,b)=>b[1]-a[1]).map(([type,count]) =>
        '<div><span>' + esc(clusterEdgeLabel[type] || type) + '</span><strong>' + esc(count) + '</strong></div>'
      ).join('') +
    '</div>' +
    '<details class="cluster-raw-details"><summary>查看覆盖与限制说明</summary>' +
      '<div class="limitations">' + (report.limitations || []).map(x => '<p>' + esc(x) + '</p>').join('') + '</div>' +
    '</details>';

  const websites=(Array.isArray(market.websites) ? market.websites : []).map(url=>
    clusterSourceLink(clusterPublicEvidenceUrl(url),'网站')).filter(Boolean);
  const socials=(Array.isArray(market.socials) ? market.socials : []).map(row=>
    clusterSourceLink(clusterPublicEvidenceUrl(row?.url),'社交主页')).filter(Boolean);
  const related=renderNarrativeOrigin(report)+renderNarrativeSources(report,[...websites,...socials].join(' '));
  const narrativeNode=$('cluster-narrative');
  narrativeNode.innerHTML='<div id="cluster-narrative-supplement" class="cluster-browser-supplement" hidden></div>'+related;
  const sourceDetails=narrativeNode.closest?.('details');
  if (sourceDetails) sourceDetails.hidden=!related;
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
      decimals < 0 || decimals > 18) return '未知';
  let number = String(raw).replace(/^0+(?=\d)/, '');
  if (!decimals) return number;
  number = number.padStart(decimals + 1, '0');
  const integer = number.slice(0, -decimals);
  const fraction = number.slice(-decimals).replace(/0+$/, '');
  return fraction ? integer + '.' + fraction : integer;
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
    const balance = frankD2Decimal(row.raw_amount, row.decimals);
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
  $('cluster-recovery').hidden = !show;
  // A failed POST without an acknowledged job can show existing cache,
  // but must never offer a no-op "resume original task" button.
  $('cluster-resume-get').hidden = !show || !clusterActiveJob;
}

function clusterSetJob(jobId,mint,{scope,owner,baseJobId}={}) {
  clusterClearNarrativeSupplement();
  clearTimeout(clusterPollTimer);
  clusterPollVersion += 1;
  clusterActiveJob = {id:jobId,mint};
  if (scope==='overview' || scope==='full') clusterActiveJob.scope=scope;
  if (scope==='full' && baseJobId) clusterActiveJob.baseJobId=baseJobId;
  if (scope==='wallet') Object.assign(clusterActiveJob,{scope,owner,baseJobId});
  clusterRefreshDetailActions();
  $('cluster-continuation').hidden=true;
  try { sessionStorage.setItem(CLUSTER_PENDING_KEY,JSON.stringify(clusterActiveJob)); } catch (_) {}
  clusterShowRecovery(false);
}

function clusterFinishJob() {
  clearTimeout(clusterPollTimer);
  clusterPollVersion += 1;
  clusterActiveJob = null;
  clusterRefreshDetailActions();
  $('cluster-continuation').hidden=true;
  try { sessionStorage.removeItem(CLUSTER_PENDING_KEY); } catch (_) {}
  clusterShowRecovery(false);
}

function clusterGetErrorReason(error) {
  const message=String(error?.message || '');
  if (message.includes(' 404')) return '原任务当前不存在，可能已随服务重启或清理';
  if (message.includes(' 4') || message.includes(' 5')) return '本地服务返回错误，请检查任务状态';
  if (message==='CLUSTER_JOB_IDENTITY_MISMATCH') return '任务编号或代币与已提交任务不一致';
  return '读取本地服务时连接中断，不代表分析任务失败';
}

async function pollClusterJob(jobId, failures=0) {
  clearTimeout(clusterPollTimer);
  if (clusterActiveJob?.id!==jobId) return;
  const version=clusterPollVersion;
  try {
    const job=await get('/api/cluster-analysis?job_id='+encodeURIComponent(jobId));
    if (clusterPollVersion!==version) return;
    if (job.job_id!==jobId || job.mint!==clusterActiveJob.mint || !clusterQueryMatches(job,clusterActiveJob)) {
      throw new Error('CLUSTER_JOB_IDENTITY_MISMATCH');
    }
    if (job.status==='PAUSED' || (job.status==='ERROR' && job.resume_available===true)) {
      clusterActiveJob.status='PAUSED';
      clusterActiveJob.resumeAvailable=job.resume_available===true;
      $('cluster-continuation').hidden=!clusterActiveJob.resumeAvailable;
      $('cluster-resume-scan').disabled=false;
      $('cluster-submit').disabled=false;
      $('cluster-submit').textContent='开始新的分析';
      clusterShowRecovery(true);
      $('cluster-resume-get').textContent='重新读取任务状态';
      renderClusterPreview(job);
      clusterStatus('error',clusterActiveJob.resumeAvailable?'查询已暂停':'查询暂不能继续');
      return;
    }
    if (job.status==='DONE') {
      // Retain the exact identity until a matching report GET succeeds.
      // A failure must not force the user to submit another expensive POST.
      clusterActiveJob.status='DONE';
      const mint=clusterActiveJob.mint;
      $('cluster-submit').disabled=true;
      clusterShowRecovery(true);
      $('cluster-resume-get').textContent='重试读取报告';
      const loaded=await loadLatestCluster(mint,true,version,jobId);
      if (clusterPollVersion!==version || clusterActiveJob?.id!==jobId) return;
      if (!loaded) {
        clusterStatus('error',clusterReportLoadError==='IDENTITY'?'已有报告属于另一任务，未展示':
          clusterReportLoadError==='RENDER'?'任务已结束，报告显示失败':'任务已结束，报告读取中断',
          clusterReportLoadError==='IDENTITY'?'最新保存报告的任务编号与本次任务不一致；原任务已保留，不会重新扫描':
          clusterReportLoadError==='RENDER'?'报告已经收到，但页面显示异常，请保留此任务并检查浏览器错误':'可只重试读取已有报告，不会重新扫描');
      } else {
        clusterFinishJob();
        $('cluster-submit').disabled=false;
        $('cluster-submit').textContent='重新查询';
        clusterRememberMint(mint);
        // Completed-job report GET is scoped to its original job ID.
        if (!clusterLastReportJobVerified) clusterStatus('running','历史报告');
      }
      return;
    }
    if (job.status==='ERROR') {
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
    clusterShowRecovery(false);
    $('cluster-resume-get').textContent='继续读取原任务';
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
      clusterStatus('error','任务状态暂时无法读取',clusterGetErrorReason(e)+' · 自动重试已停止');
      $('cluster-submit').disabled=false;
      $('cluster-submit').textContent='开始新的分析';
    }
  }
}

async function clusterLoadHistoricalCache() {
  if (clusterSubmitting) return;
  const mint=$('cluster-mint').value.trim() || clusterActiveJob?.mint;
  if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(mint || '')) {
    clusterHideReport();
    $('cluster-preview').hidden=true;
    return clusterStatus('error','请输入完整的 Solana CA');
  }
  clusterPollVersion += 1;
  clearTimeout(clusterPollTimer);
  const version=clusterPollVersion;
  const jobId=clusterActiveJob?.id || null;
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
    if (report?.mint!==mint) throw new Error('CACHE_MINT_MISMATCH');
    // A successful report GET does not guarantee that the HTML renderer succeeded.
    phase='RENDER';
    clusterPresentReport(report);
    clusterStatus('running','历史报告',clusterKnownTime(report.observed_at));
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
      clusterShowRecovery(!!clusterActiveJob);
    }
  }
}

$('cluster-resume-get').addEventListener('click',()=>{
  if (!clusterActiveJob) return;
  clusterClearNarrativeSupplement();
  clusterPollVersion += 1;
  clearTimeout(clusterPollTimer);
  const version=clusterPollVersion, id=clusterActiveJob.id, mint=clusterActiveJob.mint;
  if (clusterVisibleReport && clusterVisibleReport.mint!==mint) clusterHideReport();
  $('cluster-mint').value=mint;
  clusterShowRecovery(false);
  $('cluster-submit').disabled=true;
  if (clusterActiveJob.status==='DONE') {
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
  if (!clusterActiveJob || clusterActiveJob.mint===mint) return;
  // The worker keeps its job. Stop only this view's polling while another CA is entered.
  clearTimeout(clusterPollTimer);
  clusterPollVersion++;
  $('cluster-preview').hidden=true;
  $('cluster-continuation').hidden=true;
  $('cluster-submit').disabled=false;
  $('cluster-submit').textContent='开始查询';
  $('cluster-resume-get').textContent='继续读取原任务';
  clusterShowRecovery(true);
  clusterStatus('ready','');
}
$('cluster-mint').addEventListener('input',clusterHandleMintChange);
$('cluster-read-cached').addEventListener('click',clusterLoadHistoricalCache);

function clusterRestorePending() {
  try {
    const j=JSON.parse(sessionStorage.getItem(CLUSTER_PENDING_KEY)||'null');
    if (!j || !/^[0-9a-f]{32}$/.test(j.id) || !/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(j.mint)) return;
    if (j.scope==='wallet' && (!/^[0-9a-f]{32}$/.test(j.baseJobId || '') || !/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(j.owner || ''))) return;
    clusterSetJob(j.id,j.mint,j);
    $('cluster-mint').value=j.mint;
    clusterStatus('running','恢复查询');
    pollClusterJob(j.id,0);
  } catch (_) {}
}

$('cluster-form').addEventListener('submit', async event => {
  event.preventDefault();
  await clusterStartQuery({mint:$('cluster-mint').value.trim(),scope:'overview'});
});

async function clusterStartQuery({mint,scope,owner,baseJobId}) {
  if (clusterSubmitting || (scope!=='overview' && clusterActiveJob)) return;
  if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(mint)) {
    clusterHideReport();
    $('cluster-preview').hidden=true;
    clusterStatus('error','请输入完整的 Solana CA');
    return;
  }
  // A request without an acknowledged ID must remain UNKNOWN, with no auto-repost.
  clusterFinishJob();
  clusterSetSubmitting(true);
  const submitVersion=clusterPollVersion;
  $('cluster-submit').disabled=true;
  $('cluster-submit').textContent='分析中…';
  if (scope==='overview') clusterHideReport();
  if (scope==='full') $('cluster-wallet-panel').hidden=true;
  if (scope==='wallet') {
    $('cluster-wallet-panel').hidden=false;
    $('cluster-wallet-detail').innerHTML='<p>正在查询钱包 '+ownerCell(owner)+' 的明细…</p>';
    $('cluster-wallet-panel').scrollIntoView?.({block:'nearest'});
  }
  $('cluster-preview').hidden=true;
  clusterStatus('running','查询中',scope==='overview'?'':clusterScopeLabel(scope));
  const request={mint,preset:'standard',scope};
  if (baseJobId) request.base_job_id=baseJobId;
  if (scope==='wallet') request.owner=owner;
  try {
    const r=await fetch('/api/cluster-analysis',{
      method:'POST',cache:'no-store',headers:{'Content-Type':'application/json'},body:JSON.stringify(request),
    });
    const payload=await r.json();
    if (clusterPollVersion!==submitVersion) return;
    if (!r.ok) throw new Error(payload.error || ('HTTP '+r.status));
    if (!/^[0-9a-f]{32}$/.test(payload.job_id || '') || payload.mint!==mint ||
        !clusterQueryMatches(payload,{scope,owner,baseJobId})) throw new Error('无有效任务编号或查询归属不符');
    clusterRememberMint(mint);
    clusterSetJob(payload.job_id,mint,{scope,owner,baseJobId});
    if ($('cluster-mint').value.trim()===mint) void pollClusterJob(payload.job_id,0);
    else clusterHandleMintChange();
  } catch (_) {
    if (clusterPollVersion!==submitVersion) return;
    $('cluster-submit').disabled=false;
    $('cluster-submit').textContent='开始新的分析';
    if (scope==='wallet') $('cluster-wallet-detail').textContent='未能确认钱包明细任务是否提交。';
    clusterStatus('error','未确认查询是否开始','请先查看已有查询');
    clusterShowRecovery(true);
  } finally {
    clusterSetSubmitting(false);
  }
}

$('cluster-full-query').addEventListener('click',()=>{
  const report=clusterVisibleReport;
  if (report?.query_scope==='overview' && report.mint===$('cluster-mint').value.trim()) {
    return clusterStartQuery({mint:report.mint,scope:'full',baseJobId:report.ca_job_id});
  }
});

$('cluster-result').addEventListener('click',event=>{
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
  if (clusterSubmitting || clusterActiveJob?.status!=='PAUSED' || !clusterActiveJob.resumeAvailable) return;
  const {id,mint}=clusterActiveJob;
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
    if (!response.ok) throw new Error('CA_RESUME_REJECTED');
    if (job.job_id!==id || job.mint!==mint || !clusterQueryMatches(job,clusterActiveJob)) throw new Error('CLUSTER_JOB_IDENTITY_MISMATCH');
    clusterSetJob(id,mint,clusterActiveJob);
    pollClusterJob(id,0);
  } catch (_) {
    if (clusterPollVersion!==version || clusterActiveJob?.id!==id) return;
    clusterStatus('error','未能确认原查询已继续','任务已保留，请重新读取状态；不会自动重发采集请求');
    clusterShowRecovery(true);
    $('cluster-submit').disabled=false;
  } finally {
    clusterSetSubmitting(false);
    $('cluster-resume-scan').disabled=false;
  }
});

$('cluster-read-report').addEventListener('click',async()=>{
  if (clusterSubmitting) return;
  const row=clusterSavedReports().find(item=>item.id===$('cluster-reports').value);
  if (!row) return;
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
    if (report?.mint!==row.mint || report?.ca_job_id!==row.id) throw new Error('SAVED_REPORT_IDENTITY_MISMATCH');
    clusterPresentReport(report);
    clusterRememberReport(report);
    clusterStatus('running','历史报告',clusterKnownTime(report.observed_at));
  } catch (_) {
    if (!current()) return;
    clusterHideReport();
    clusterStatus('error','选中报告读取或核对失败','可重试读取此报告；原待恢复任务已保留，不会重新扫描');
  } finally {
    if (clusterPollVersion===version) {
      $('cluster-submit').disabled=false;
      $('cluster-submit').textContent='开始新的分析';
      clusterShowRecovery(!!clusterActiveJob);
    }
  }
});
$('cluster-clear-reports').addEventListener('click',()=>{
  try { localStorage.removeItem(CLUSTER_REPORTS_KEY); } catch (_) {}
  clusterRenderSavedReports();
});
clusterRenderSavedReports();

