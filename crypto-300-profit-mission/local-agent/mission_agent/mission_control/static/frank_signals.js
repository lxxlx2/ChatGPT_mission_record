// Source-only signals, history and refresh lifecycle. Loaded on the first #signals visit.
const f01PageOpenedAtEpoch = Date.now() / 1000;
const f01FirstSeenKeys = new Set();
const f01ObservedLagSeconds = [];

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
      ${control?.status === 'HISTORICAL' ? '' : `<span>· 跟单引擎${esc(controlText)}</span>`}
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
  const updateAge = () => {
    frankD2RefreshAge();
    window.frankSourceRefreshAge?.();
  };
  updateAge();
  frankAuditTimers=[
    setInterval(() => { updateAge(); void refresh(); },5000),
    setInterval(refreshSignedActivity,60000),
    setInterval(refreshFrankIntelligence,60000),
    setInterval(refreshFrankActivity,60000)
  ];
}
function stopFrankAudit() {
  frankAuditTimers.forEach(timer => clearInterval(timer));
  frankAuditTimers=[];
}
