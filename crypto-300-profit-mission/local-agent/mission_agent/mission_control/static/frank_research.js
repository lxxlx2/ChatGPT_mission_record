/* Explicit user-triggered research; no startup fetch, timer or source polling. */
(() => {
  'use strict';
  const el = id => document.getElementById('frank-source-' + id);
  if (!el('balance')) return;
  let next = null, lastBalance = null, busy = false, viewEpoch = 0;
  let sourceClock = null;
  const amount = value => formatMoney(value, {missing:'—'});
  const count = value => Number.isSafeInteger(value) && value >= 0 ? value.toLocaleString('zh-CN') : '—';
  const usd = value => formatMoney(value, {prefix:'$',compact:true,missing:'—'});
  function priceLabel(mark, now) {
    if (!mark) return '未采集行情';
    const observed = Number(mark.observed_at);
    if (!Number.isFinite(observed) || observed <= 0 || observed > now) return '来源时间异常';
    const age = now - observed;
    if (age > 60) return '参考价已过期';
    if (mark.status !== 'OK') return esc(mark.reason || '无价');
    const price = formatUnitPrice(mark.price_usd, {prefix:'$',missing:''});
    if (!price) return '—';
    return '<span title="' + esc(mark.price_usd) + ' USD/token">' + price +
      '/枚（' + Math.floor(age) + '秒前）</span>';
  }
  function refreshAge() {
    if (!sourceClock) return;
    const now = Date.now()/1000;
    const age = now - sourceClock.observed;
    el('age').textContent = age < 0 || !Number.isFinite(age) ? '来源时间异常，当前余额未知' :
      '当前来源年龄 ' + Math.floor(age) + '秒；' +
      (age <= 300 && sourceClock.verified ? '捕获余额仍在300秒有效期内' : '已过期或未核实时点，当前余额未知；可手动刷新');
    // Reuse the dashboard clock. Only update this page's price cells, never refetch.
    sourceClock.prices.forEach((mark, i) => {
      const cell = el('price-' + i);
      const label = priceLabel(mark, now);
      if (cell && cell.innerHTML !== label) cell.innerHTML = label;
    });
  }
  if (typeof window !== 'undefined') window.frankSourceRefreshAge = refreshAge;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  async function request(path, body) {
    const options = body ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)}
      : {headers:{'X-Frank-Research-Read':'1'}};
    const response = await fetch(path, {...options, cache:'no-store'});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'HTTP_' + response.status);
    return result;
  }
  function controls(value) {
    busy = value;
    el('balance').disabled = value;
    el('market').disabled = value;
    el('signals').disabled = value;
    el('resume').disabled = value || !lastBalance;
  }
  async function read(cursor = null) {
    const epoch = ++viewEpoch;
    sourceClock = null;
    el('age').textContent = '';
    el('rows').innerHTML = '<tr><td colspan="5">正在读取固定来源结果…</td></tr>';
    el('summary').textContent = '正在读取，先前结果不代表本次查询。';
    el('next').disabled = true;
    let url = '/api/frank-positions?limit=100';
    const mint = el('mint').value.trim();
    if (mint) url += '&mint=' + encodeURIComponent(mint);
    if (cursor) url += '&cursor=' + encodeURIComponent(cursor);
    const p = await request(url);
    if (epoch !== viewEpoch) return;
    const persisted = p.latest_refresh_attempt;
    if (persisted && ['PAUSED','ERROR','PARTIAL'].includes(persisted.state)) {
      lastBalance = persisted.job_id;
      el('status').textContent = '上次余额任务 ' + persisted.job_id + '：' + persisted.state + '；可显式恢复';
    } else if (persisted && persisted.state === 'DONE') lastBalance = null;
    controls(busy);
    next = p.next_cursor || null;
    el('next').disabled = !next;
    if (!p.rows) {
      el('summary').textContent = '余额未知：' + (p.reason || p.status);
      el('rows').innerHTML = '<tr><td colspan="5">尚无完整全钱包快照，请手动刷新</td></tr>';
      return;
    }
    const markets = new Map();
    let murl = '/api/frank-market-observations?limit=1000';
    while (murl) {
      const part = await request(murl);
      if (epoch !== viewEpoch) return;
      for (const r of part.rows || []) markets.set(r.mint, r);
      murl = part.next_cursor ? '/api/frank-market-observations?limit=1000&cursor=' + encodeURIComponent(part.next_cursor) : null;
    }
    const observed = Number(p.observed_at) > 0 ? Number(p.observed_at) : NaN;
    const time = Number.isFinite(observed) ? new Date(observed*1000).toLocaleString('zh-CN') : '未知';
    sourceClock = {observed, verified:p.current_balance_verified === true, prices:[]};
    refreshAge();
    const programs = (p.programs || []).map(r => r.program_id.slice(0,8) + ' slot ' + r.slot + ' / ' + count(r.account_count) + '账户').join('；');
    const failure = p.latest_refresh_attempt && p.latest_refresh_attempt.state === 'ERROR'
      ? '；最近刷新失败：' + JSON.stringify(p.latest_refresh_attempt.errors) : '';
    el('summary').textContent = '余额快照 ' + time + '；总计 ' + count(p.account_count) + '账户 / ' + count(p.mint_count) +
      ' Mint；本页 ' + count(p.returned) + ' / 匹配 ' + count(p.total_matching) + '；原生SOL ' + amount(p.native_sol?.ui_amount) + '；' + programs + failure;
    const now = Date.now()/1000;
    el('rows').innerHTML = p.rows.map((r,i) => {
      const mark = markets.get(r.mint);
      sourceClock.prices.push(mark);
      return '<tr><td><code>' + esc(r.mint) + '</code></td><td title="' + esc(r.ui_amount) + '">' + amount(r.ui_amount) + '</td><td>' +
        esc(count(r.account_count)) + '</td><td id="frank-source-price-' + i + '">' + priceLabel(mark,now) + '</td><td>' + esc(r.model_state) + ' / ' + esc(r.chain_state) + '</td></tr>';
    }).join('') || '<tr><td colspan="5">该完整快照中没有匹配Mint；未发现开放账户不等于从未持有</td></tr>';
    // Capture valuation remains explicit about unpriced coverage; never display a
    // partial subtotal as the full wallet value.
    if (p.valuation) el('summary').textContent += '；读取时估值 · 有价 ' + count(p.valuation.covered_positions) +
      ' / 无价 ' + count(p.valuation.unpriced_positions) + '；已估值部分 ' + usd(p.valuation.priced_subtotal_usd) +
      '；非零Token合计 ' + usd(p.valuation.total_value_usd) +
      '；原生SOL参考估值 ' + usd(p.valuation.native_sol_valuation?.total_value_usd);
    const cards = document.getElementById('frank-intelligence-reload');
    if (cards) cards.click(); // Existing read-only analysis; no market/quote fetch.
  }
  async function run(kind, resume = false, scope = 'positions') {
    if (busy) return;
    controls(true);
    try {
      let job;
      if (resume) job = await request('/api/frank-balance-refresh/resume', {refresh_id:lastBalance, idempotency_key:crypto.randomUUID()});
      else job = await request('/api/frank-' + kind + '-refresh', {
        idempotency_key:crypto.randomUUID(), ...(kind === 'market' ? {scope} : {})
      });
      if (kind === 'balance') lastBalance = job.job_id;
      while (true) {
        el('status').textContent = '任务 ' + job.job_id + '：' + job.state + '；' + JSON.stringify(job.progress || {});
        if (!['QUEUED','RUNNING'].includes(job.state)) break;
        await new Promise(resolve => setTimeout(resolve, 1000));
        job = await request('/api/frank-' + kind + '-refresh?refresh_id=' + encodeURIComponent(job.job_id));
      }
      el('status').textContent = '任务 ' + job.job_id + '：' + job.state +
        ((job.errors || []).length ? '；' + JSON.stringify(job.errors) : '；来源结果已保留');
      await read();
    } catch (e) {
      el('status').textContent = '请求未完成：' + e.message + '；已保留任务，可重新读取或恢复。';
    } finally { controls(false); }
  }
  el('balance').addEventListener('click', () => run('balance'));
  el('market').addEventListener('click', () => run('market'));
  el('signals').addEventListener('click', () => run('market', false, 'signals'));
  el('resume').addEventListener('click', () => run('balance', true));
  el('read').addEventListener('click', () => read().catch(e => { el('status').textContent = e.message; }));
  el('find').addEventListener('click', () => read().catch(e => { el('status').textContent = e.message; }));
  el('next').addEventListener('click', () => { if (next) read(next).catch(e => { el('status').textContent = e.message; }); });
})();
