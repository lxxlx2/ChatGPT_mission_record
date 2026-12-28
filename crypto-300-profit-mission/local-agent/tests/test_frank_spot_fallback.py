"""Extra spot evidence for both missing and ambiguous seconds. No real network."""
from fractions import Fraction
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError
from urllib.parse import urlsplit, parse_qs

import pytest

from mission_agent.mission_control import frank_public_markets as m
from test_frank_multitick import AS_OF, BUY, SEC, prints, multi

EXTRA = 'ZEC SUI NEAR PEPE LINK BNB HYPE AVAX WLD ENA STRK AAVE PUMP UNI TAO'.split()


def trade(value=100):
    return dict(instrument_name='BTC_USDC', timestamp=SEC*1000+999, amount=0.001,
                price=value, index_price=701, mark_price=702,
                direction='sell', trade_id='BTC_USDC-3456', trade_seq=123)


def book(*trades):
    return dict(jsonrpc='2.0', testnet=False, result=dict(has_more=False, trades=trades))


def wire(data, calls):
    def get(url):
        req = urlsplit(url)
        q = parse_qs(req.query)
        key = q.get('symbol',[req.path.split('/')[-2]])[0]
        if req.hostname == 'history.deribit.com':
            assert req.path == '/api/v2/public/get_last_trades_by_instrument_and_time'
            assert q['start_timestamp']==[str(SEC*1000)] and q['end_timestamp']==[str(SEC*1000+999)]
            assert q['count']==['1000'] and q['sorting']==['asc']
            key = q['instrument_name'][0]
        if req.hostname == 'api.exchange.bullish.com':
            assert req.path.startswith('/trading-api/v1/history/markets/')
            key = 'bull:' + key
        if req.hostname == 'api.hitbtc.com':
            key = 'hit:'+req.path.split('/')[-1]
        if req.hostname == 'api.binance.us':
            key = 'us:'+key
        assert key not in calls
        calls.append(key)
        value = data.get(key, book() if key.endswith('_USDC') else prints(key))
        if isinstance(value,Exception):
            raise value
        return json.dumps(value).encode()
    return get


@pytest.mark.parametrize('asset',EXTRA)
@pytest.mark.parametrize('primary',['empty','ambiguous','usdt'])
def test_unpriced_buys_all_use_independent_markets(tmp_path, asset, primary):
    data = multi() if primary=='ambiguous' else {}
    pair = asset+'USDC'
    if primary=='usdt':
        data['USDCUSDT'] = prints('USDCUSDT','1.01')
        pair = asset+'USDT'
    data[pair] = prints(pair,'28.00','28')
    data[asset+'-USD'] = prints(asset+'-USD','27.96')
    calls = []
    m.refresh_markets(tmp_path,[BUY,BUY],AS_OF,wire(data,calls))
    result = m.read_market(tmp_path,SEC)
    if primary=='usdt':
        assert result==('USDT → '+asset,Fraction(2796*101,280000),['Binance','Binance','Coinbase'])
    else:
        assert result==(asset,Fraction(2796,2800),['Binance','Coinbase'])
        assert not any(p.endswith('USDT') and p!='USDCUSDT' for p in calls)
    assert not m.market_pending(tmp_path,SEC)
    m.refresh_markets(tmp_path,[BUY],AS_OF+90,wire(data,calls))


@pytest.mark.parametrize('fault',['valid','testnet','wrong','price','amount','side','window','next','repeat',
                                  'block','page','count','id','different','rpc','error','prior','string'])
def test_deribit_requires_one_complete_live_spot_window(tmp_path,fault):
    row=trade()
    data=book(row)
    if fault=='testnet': data['testnet']=True
    if fault=='error': data['error']={'code':-1}
    if fault=='rpc': data.pop('jsonrpc')
    if fault=='page': data['result']['has_more']=True
    if fault=='window': data['result'].pop('has_more')
    if fault=='repeat': data=book(row,row)
    if fault=='count': data=book(*[dict(row,trade_id='BTC_USDC-'+str(n),trade_seq=n) for n in range(1000)])
    if fault=='different':data=book(row,dict(trade(101),trade_id='BTC_USDC-3457',trade_seq=124))
    row.update(dict(wrong={'instrument_name':'ETH_USDC'}, block={'block_trade_id':'X'}, id={'trade_id':''},
                    side={'direction':'mark'}, string={'amount':'1'}, price={'price':0},amount={'amount':-1},
                    prior={'timestamp':SEC*1000-1},next={'timestamp':(SEC+1)*1000}).get(fault,{}))
    calls=[]
    m.refresh_markets(tmp_path,[BUY],AS_OF,wire({'BTC_USDC':data,'BTC/USD':prints('BTC/USD','99.95')},calls))
    assert 'BTC_USDC' in calls and 'BTC-USD' not in calls
    if fault=='valid':
        assert m.read_market(tmp_path,SEC)==('BTC',Fraction(1999,2000),['Deribit','Kraken'])
    else:
        assert m.read_market(tmp_path,SEC) is None


@pytest.mark.parametrize('issue',['equals','diff','blocked','multi','wrong'])
def test_compare_full_ratios_even_if_display_would_round_them_equal(tmp_path,issue):
    values={**multi(),'AVAXUSDC':prints('AVAXUSDC','30'),'AVAX-USD':prints('AVAX-USD','29.97'),
            'SUIUSDC':prints('SUIUSDC','2'),'SUI-USD':prints('SUI-USD','1.998')}
    if issue=='diff': values['SUI-USD']=prints('SUI-USD','1.998000000000000011')
    if issue=='blocked': values['SUIUSDC']=TimeoutError()
    if issue=='wrong': values['SUI-USD']=prints('SOL-USD','1.998')
    if issue=='multi':
        values['AVAX-USD']=prints('AVAX-USD','29.97','29.98')
        values['SUIUSDC']=prints('SUIUSDC','2','2.1')
    calls=[]
    m.refresh_markets(tmp_path,[BUY],AS_OF,wire(values,calls))
    assert 'AVAXUSDC' in calls and 'SUIUSDC' in calls
    if issue=='equals':assert m.read_market(tmp_path,SEC)[1]==Fraction(999,1000)
    else:assert m.read_market(tmp_path,SEC) is None
    if issue=='diff':assert m.market_result(tmp_path,SEC)=='IN_SECOND_PRICES_DISAGREE'
    if issue in ('blocked','wrong'):assert m.market_pending(tmp_path,SEC)


def test_new_spot_throttle_then_restart_repair_single_damaged_window(tmp_path):
    code="""
from test_frank_spot_fallback import *
offset=int(sys.argv[2])
data={**multi(),'SUIUSDC':prints('SUIUSDC','5'),'SUI-USD':prints('SUI-USD','4.99')}
if offset==0: data['SUI-USD']=HTTPError('x',429,'wait',{'Retry-After':'130'},None)
calls=[]
m.refresh_markets(Path(sys.argv[1]),[BUY],AS_OF+offset,wire(data,calls))
print(json.dumps(calls))
"""
    def run(n):
        env=dict(os.environ,PYTHONPATH=os.pathsep.join([os.getcwd(),str(Path(__file__).parent)]))
        return json.loads(subprocess.check_output([sys.executable,'-B','-c',code,str(tmp_path),str(n)],env=env))
    assert 'SUI-USD' in run(0) and not m.read_market(tmp_path,SEC)
    assert [run(n) for n in (60,90,120)]==[[],[],[]]
    assert run(131)==['SUI-USD'] and m.read_market(tmp_path,SEC)[1]==Fraction(499,500)
    damaged,=(tmp_path/'markets').glob('Binance_SUI-*.capture')
    damaged.write_bytes(b'damaged')
    assert m.market_pending(tmp_path,SEC) and not m.read_market(tmp_path,SEC)
    assert run(220)==['SUIUSDC']
    assert run(300)==[] and m.audit_markets(tmp_path)['invalid']==0
    assert next(damaged.parent.glob('*.bad-*')).read_bytes()==b'damaged'


@pytest.mark.parametrize('case', ['valid','conflict','wrong','out_of_range','prior_conflict'])
def test_independent_usd_exit_only_after_two_empty_books(tmp_path,case):
    data={**multi(),'ETHUSDC':prints('ETHUSDC','4'),
          'us:ETHUSD':prints('ETHUSD','3.996'),'tETHUSD':[[8,SEC*1000,1,3.996]]}
    if case=='conflict':data['tETHUSD'][0][-1]=3.9961
    if case=='wrong':data['us:ETHUSD'][0]['s']='BTCUSD'
    if case=='out_of_range':data['tETHUSD'][0][1]-=1
    if case=='prior_conflict':data['ETH-USD']=prints('ETH-USD','3.996','3.997')
    calls=[]
    m.refresh_markets(tmp_path,[BUY],AS_OF,wire(data,calls))
    if case=='prior_conflict':
        assert not {'tETHUSD','us:ETHUSD'} & set(calls)
    else:
        assert {'tETHUSD','us:ETHUSD'} <= set(calls)
    if case=='valid':
        assert m.read_market(tmp_path,SEC)==('ETH',Fraction(999,1000),['Binance','Binance.US'])
    else:
        assert not m.read_market(tmp_path,SEC)


def test_original_market_conflict_reaches_the_buy_row(tmp_path):
    from mission_agent.mission_control.frank_buys import read_buys
    from mission_agent.mission_control.frank_usd_source import FrankUSDSource
    from mission_agent.signals.store import Ledger
    from test_frank_rebuild_buys import config, put
    from test_frank_usd_recovery import kraken, seed

    cfg=tmp_path/'assets'
    config(cfg)
    db=tmp_path/'forward.sqlite'
    ledger=Ledger(db)
    put(ledger,9205,at=SEC)
    ledger.db.close()
    source=FrankUSDSource(tmp_path)
    seed(source,('USDC',SEC),kraken(SEC,'USDC/USD',['1.01','1.02']))
    row,=read_buys(db,cfg,as_of=AS_OF,usd_source=source)['rows']
    assert not row.get('estimated_entry_price_usd') and not row.get('estimated_spent_usd')
    assert row.get('usd_evidence_gap')=='IN_SECOND_PRICES_DISAGREE'


@pytest.mark.parametrize('priced_by_primary', [True, False])
def test_public_worker_allows_concurrent_discovery_then_resumes_each_unpriced_second(tmp_path,monkeypatch,priced_by_primary):
    rows = [dict(BUY)]
    def page(**kw):
        assert kw['scope']=='verified' and not kw.get('refresh_usd')
        return dict(status='LOCAL_EVIDENCE_ONLY',rows=rows,next_cursor=None)
    calls=[]
    data={'TAOUSDC':prints('TAOUSDC','300'), 'TAO-USD':prints('TAO-USD','299.91')}
    monkeypatch.setattr(m,'fetch_url',wire(data,calls))
    monkeypatch.setattr(m,'time',type('Clock',(),{'time':lambda:AS_OF}))
    root=tmp_path/m.DIRECTORY
    m.PublicCoverage(page,tmp_path).run_once()
    assert calls==['USDCUSDT','BTCUSDC','ETHUSDC','SOLUSDC']
    assert m.market_pending(root,SEC)
    if priced_by_primary:
        rows[0]['estimated_spent_usd']='0.4997'
    # No refresh or UI action. Restart between automatic sweeps.
    m.PublicCoverage(page,tmp_path).run_once()
    if priced_by_primary:
        assert len(calls)==4
    else:
        assert not m.market_pending(root,SEC)
        assert m.read_market(root,SEC)==('TAO',Fraction(9997,10000),['Binance','Coinbase'])
        assert calls.count('TAOUSDC')==calls.count('TAO-USD')==1
        m.PublicCoverage(page,tmp_path).run_once()
