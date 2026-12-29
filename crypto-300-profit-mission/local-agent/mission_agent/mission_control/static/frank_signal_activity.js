// Wallet watchlist, signed activity, intelligence and manual D2 reads for #signals.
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
  PASSIVE_TRANSFER:'转账（方向待核）',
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
    const classification = x.class === 'PASSIVE_TRANSFER' && x.transfer_direction === 'OUT' ? '转出'
      : x.class === 'PASSIVE_TRANSFER' && x.transfer_direction === 'IN' ? '转入'
      : signedActivityClassLabel[x.class] || '其他';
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
