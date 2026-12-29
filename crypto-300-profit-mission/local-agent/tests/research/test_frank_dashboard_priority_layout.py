"""Frank Dashboard navigation and DOM priority only; no live trading or API calls."""
from html.parser import HTMLParser
from pathlib import Path


STATIC = Path(__file__).resolve().parents[2] / "mission_agent/mission_control/static"


class HTMLIds(HTMLParser):
    def __init__(self):
        super().__init__()
        self.identifiers = []
        self.section_ids = []
        self.errors = []

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        ident = data.get("id")
        if ident:
            self.identifiers.append(ident)
            if tag in {"section", "details"}:
                self.section_ids.append(ident)


def parsed():
    markup = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'id="signals-view"' not in markup
    assert 'id="signals-slot"' in markup
    signals = (STATIC / "signals.html").read_text(encoding="utf-8")
    slot_end = markup.index('</div>', markup.index('id="signals-slot"'))
    markup = markup[:slot_end] + signals + markup[slot_end:]
    page = HTMLIds()
    page.feed(markup)
    return markup, page


def test_follow_opportunities_before_overview_trades_and_watch_pool():
    markup, page = parsed()
    expected = [
        "follow-opportunities",
        "stats",
        "frank-watch-panel",
        "decision-history",
        "coverage-details",
    ]
    order = page.identifiers
    assert all(order.count(name) == 1 for name in expected)
    # "trades" is an inner feed div; its section must precede the watch table.
    assert order.index("follow-opportunities") < order.index("stats")
    assert order.index("stats") < order.index("trades")
    assert order.index("trades") < order.index("frank-watch-panel")
    assert order.index("frank-watch-panel") < order.index("decision-history")
    assert order.index("decision-history") < order.index("coverage-details")
    assert 'id="signals-view"' in markup
    assert 'id="cluster-view"' in markup


def test_no_duplicate_dom_ids_and_all_runtime_bindings_retained():
    _markup, page = parsed()
    assert len(page.identifiers) == len(set(page.identifiers))
    for ident in (
        "candidates", "updated", "stats", "trades", "watch-search", "watch-filter",
        "watch-rows", "watch-summary", "watch-total-count", "watch-scope",
        "decisions", "ended", "review-activity", "coverage", "runtime",
        "cluster-form", "cluster-mint", "cluster-submit",
    ):
        assert ident in page.identifiers


def test_priority_panel_states_are_explanatory_not_executable():
    markup, _page = parsed()
    css = (STATIC / "signals.css").read_text(encoding="utf-8")
    js = (STATIC / "frank_signals.js").read_text() + (STATIC / "frank_signal_activity.js").read_text()
    assert 'id="follow-opportunities"' in markup
    assert "WAIT / NO_BUY 保留在历史判断里" in markup
    assert "观察池不触发提醒或交易" in markup
    assert ".priority-panel" in css
    assert "function renderCandidates(rows)" in js
    assert "function renderTrades(rows)" in js
    assert "function renderFrankWatchlist(payload)" in js
    assert "当前没有已核实的近期来源信号" in js


def test_ca_research_form_and_history_sections_not_removed():
    markup, page = parsed()
    assert "CA 查询" in markup
    assert "历史判断记录" in markup
    assert "最近结束" in markup
    assert "待复核链上行为" in markup
    assert "数据来源与覆盖范围" in markup
    assert "Frank 最近买卖" in markup
    assert "Frank 持续观察池" in markup
    assert "Frank 近期来源信号（只读）" in markup
    assert "f01-history" in page.identifiers
    assert "cluster-form" in page.identifiers


def test_nonactionable_sell_moves_to_history_with_model_and_historical_payment():
    import subprocess
    js = (STATIC / "frank_signals.js").read_text() + (STATIC / "frank_signal_activity.js").read_text()
    assert "MULTIPLE:'多次强加仓（本轮历史模型记录）'" in js
    assert "Frank 最近一次买入支付（历史）" in js
    script = r"""
const fs=require('fs'), vm=require('vm'), assert=require('assert');
const js=process.argv.slice(1).map(file=>fs.readFileSync(file,'utf8')).join('\n');
const extract=(a,b)=> {
  const i=js.indexOf(a), j=js.indexOf(b,i+1);
  assert(i>=0 && j>i,'source function missing');
  return js.slice(i,j);
};
const elements={candidates:{innerHTML:''},'f01-history-cards':{innerHTML:''},
  'f01-history-count':{textContent:''}};
const ctx={
  '$':id=>elements[id],
  esc:x=>String(x??''),
  translated:(dict,key,defaultValue)=>dict[key]||key||defaultValue,
  decisionLabel:{NO_BUY:'不跟',BUY:'可跟'},
  patternLabel:{MULTIPLE:'多次强加仓（本轮历史模型记录）'},
  stateLabel:{INVENTORY_UNDETERMINED:'仓位不明'},
  sideLabel:{SELL:'卖出'},
  badge:x=>String(x),
  age:()=> '5分钟前',
  reasonFor:()=> 'Frank 最新动作是卖出',
  tokenIdentity:()=> 'CA',
  copyButton:()=> '',
  metric:(label,value)=>'<p>'+label+': '+value+'</p>',
  n:x=>String(x),
  quoteAsset:()=> 'USDC',
  frankPriceText:()=> '参考价未确认',
  quoteUnavailableText:()=> '未请求',
};
vm.createContext(ctx);
vm.runInContext(extract('function decimalDisplay','function formatUnitPrice'),ctx);
vm.runInContext(extract('function frankQuote(x) {','function reasonFor(x) {'),ctx);
vm.runInContext(extract('function renderCandidates(rows) {','function withinHours('),ctx);
ctx.renderCandidates([]);
ctx.renderF01History([{
  mint:'mint-test',pattern:'MULTIPLE',decision:'NO_BUY',
  position_state:'INVENTORY_UNDETERMINED',latest_side:'SELL',
  latest_at:1700000000, latest_buy_at:1699999000,
  latest_buy_original_quote_asset:'USDC',latest_buy_original_quote_quantity:'15000',
  buy_count:3,sell_count:1,metrics:{},decision_quote:{}
}]);
const html=elements['f01-history-cards'].innerHTML;
assert(!elements.candidates.innerHTML.includes('mint-test'));
assert(elements.candidates.innerHTML.includes('当前没有已核实的近期来源信号'));
assert(html.includes('历史模型判断：不跟'));
assert(html.includes('Frank模型仓位：仓位不明'));
assert(html.includes('历史记录，非当前链上余额'));
assert(html.includes('Frank 最近一次买入支付（历史）'));
assert(html.includes('15,000 USDC'));
assert(html.includes('最近动作：卖出'));
assert(!html.includes('当前跟单结论：“可跟”'));
assert(!html.includes('近期来源信号（仅观察）'));
"""
    subprocess.run(["node", "-e", script, str(STATIC / "app.js"), str(STATIC / "frank_signals.js")],
                   check=True, text=True, timeout=10)



def test_quote_certainty_with_real_js_formatting_and_timestamp():
    import subprocess
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const js=process.argv.slice(1).map(file=>fs.readFileSync(file,'utf8')).join('\n');
const cut=(a,b)=> {
  const i=js.indexOf(a), j=js.indexOf(b,i+1);
  assert(i>=0 && j>i,'source function missing');
  return js.slice(i,j);
};
const constants=js.slice(0,js.indexOf('const esc ='));
const ctx={Date,Intl};
vm.createContext(ctx);
vm.runInContext(constants+cut('const esc =','const sideLabel'),ctx);
vm.runInContext(cut('function quoteAsset(asset)','function reasonFor(x) {'),ctx);
function rendered(fields) {
  return vm.runInContext('frankQuote('+JSON.stringify({
    latest_buy_original_quote_asset:'EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v',
    latest_buy_at:1699999000,
    ...fields
  })+')',ctx);
}
const direct=rendered({latest_buy_original_quote_quantity:'15000',
  latest_buy_amount_predicate:'USDC_DIRECT_NUMERIC'});
assert(direct.startsWith('15,000 USDC<') && !direct.includes('未确认'));
assert(direct.includes('已识别买入时间：'));
const multi=rendered({latest_buy_original_quote_quantity:'10000',
  latest_buy_amount_predicate:'UNDETERMINED',latest_buy_amount_predicate_reason:'COMPOSITE_QUOTE_LEGS'});
assert(multi.includes('未确认（已识别资金腿：10,000 USDC'));
assert(multi.includes('复合报价可能含其他资金腿'));
const routed=rendered({latest_buy_original_quote_quantity:'2500',
  latest_buy_amount_predicate:'UNDETERMINED',latest_buy_amount_predicate_reason:'ROUTED_RESIDUAL_ASSETS'});
assert(routed.includes('未确认（已识别资金腿：2,500 USDC'));
assert(routed.includes('最终目标成本不可核实'));
const fallback=rendered({latest_buy_original_quote_quantity:'',
  latest_buy_quote_quantity:'7000',latest_buy_amount_predicate:'USDC_DIRECT_NUMERIC'});
assert(fallback.startsWith('7,000 USDC<') && !fallback.includes('暂无'));
const missing=rendered({latest_buy_original_quote_quantity:null,
  latest_buy_quote_quantity:null,latest_buy_amount_predicate:'USDC_DIRECT_NUMERIC'});
assert(missing.includes('未确认（原始支付数据不足）') && !missing.includes('0 USDC'));
"""
    subprocess.run(["node", "-e", script, str(STATIC / "app.js"), str(STATIC / "frank_signals.js")],
                   check=True, text=True, timeout=10)


def test_watch_pool_stays_secondary_and_defaults_to_high_priority_rows():
    markup, page = parsed()
    js = (STATIC / "frank_signals.js").read_text() + (STATIC / "frank_signal_activity.js").read_text()
    css = (STATIC / "signals.css").read_text(encoding="utf-8")
    assert page.identifiers.index("trades") < page.identifiers.index("frank-watch-panel")
    assert '<option value="WATCH_NOW" selected>' in markup
    assert "['MODEL_OPEN', 'NEEDS_INVENTORY_REVIEW', 'WATCH_UNRESOLVED'].includes(x.watch_state)" in js
    assert "const filter = $('watch-filter')?.value || 'WATCH_NOW'" in js
    assert ".frank-watch-table{border-collapse:collapse;width:100%;min-width:840px;font-size:13px;line-height:1.5}" in css
    assert ".frank-watch-table code{font-size:12px}" in css
    assert '<option value="ALL">全部本地账户活动</option>' in markup
