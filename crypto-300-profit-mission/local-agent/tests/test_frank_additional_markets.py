"""Only unresolved multi-price seconds may use the additional spot pairs."""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from mission_agent.mission_control import frank_public_markets as market
from test_frank_multitick import AS_OF, BUY, SEC, multi, prints


def iso(second):
    return datetime.fromtimestamp(second, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')


def hit(*prices):
    return [dict(id=i+1, timestamp=iso(SEC)+'.999Z', price=p, qty='2.35', side='buy')
            for i, p in enumerate(prices)]


def wire(data, calls):
    def fetch(url):
        req = urlsplit(url)
        query = parse_qs(req.query)
        if req.hostname == 'api-pub.bitfinex.com':
            code = req.path.split('/')[-2]
            assert code in ('tUSTUSD','tXRPUSD','tBTCUSD','tDOGE:USD')
            key = 'bitfinex' if code=='tUSTUSD' else 'bitfinex:'+code
            assert req.path=='/v2/trades/'+code+'/hist'
            assert query==dict(start=[str(SEC*1000)],end=[str(SEC*1000+999)],limit=['1000'],sort=['1'])
        elif req.hostname == 'api.binance.us':
            symbol = query['symbol'][0]
            assert symbol in ('USDTUSD','XRPUSD','BTCUSD','DOGEUSD')
            key = 'binance_us' if symbol=='USDTUSD' else 'binance_us:'+symbol
            assert query == dict(symbol=[symbol],startTime=[str(SEC*1000)],
                                 endTime=[str(SEC*1000+999)],limit=['1000'])
        elif req.hostname == 'api.hitbtc.com':
            key = 'hit:' + req.path.split('/')[-1]
            assert req.path.startswith('/api/3/public/trades/')
            assert query == dict(by=['timestamp'], sort=['ASC'], limit=['1000'],
                                 **{'from':[iso(SEC)+'.000Z'], 'till':[iso(SEC+1)+'.000Z']})
        else:
            key = query.get('symbol', [req.path.split('/')[-2]])[0]
        calls.append(key)
        raw = data.get(key, prints(key))
        if isinstance(raw, Exception):
            raise raw
        return json.dumps(raw).encode()
    return fetch


@pytest.mark.parametrize('asset,provider', [('XRP','HitBTC'),('ADA','HitBTC'),('LTC','Binance'),('DOGE','Binance')])
@pytest.mark.parametrize('venue', ['Kraken','Coinbase'])
def test_new_pairs_are_independent_with_exact_units_and_no_repeat(tmp_path, asset, provider, venue):
    pair = asset+'USDC'
    usd = asset+('/USD' if venue=='Kraken' else '-USD')
    evidence = {'hit:'+pair:hit('17','17.00')} if provider=='HitBTC' else {pair:prints(pair,'17')}
    calls = []
    transport = wire({**multi(), **evidence, usd:prints(usd,'16.998')},calls)
    market.refresh_markets(tmp_path, [BUY,BUY], AS_OF, transport)
    assert market.read_market(tmp_path, SEC)==(asset,Fraction(8499,8500),[provider,venue])
    assert not market.market_pending(tmp_path, SEC)
    assert 'hit:DOGEUSDC' not in calls and 'USDT-USD' not in calls
    assert len(calls)==len(set(calls))==11+(2 if venue=='Kraken' else 1)
    market.refresh_markets(tmp_path,[BUY],AS_OF+200,transport)
    assert len(calls)==len(set(calls)) and market.audit_markets(tmp_path)['invalid']==0


@pytest.mark.parametrize('case',['prior_sec','next_sec','size','side','repeat','symbol','malformed',
                                 'overflow','id','timestamp','zero','first_disagree','different_feeds',
                                 'multi_usd','two_paths','unpaid','no_trade'])
def test_never_publish_partial_or_inconsistent_evidence(tmp_path, case):
    rows = hit('8')
    data = {**multi(),'hit:XRPUSDC': rows,'XRP-USD':prints('XRP-USD','7.999'),
            'DOGEUSDC':prints('DOGEUSDC','4'), 'DOGE-USD':prints('DOGE-USD','3.9995')}
    bad = dict(prior_sec=('timestamp',iso(SEC-1)+'.999Z'), next_sec=('timestamp',iso(SEC+1)+'.000Z'),
               size=('qty','-1'),side=('side','bid'),symbol=('symbol','ADAUSDC'),id=('id',True),
               timestamp=('timestamp',iso(SEC)+'Zx'),zero=('price','0'))
    if case in bad:
        field,value=bad[case]
        rows[0][field]=value
    elif case=='repeat': rows *= 2
    elif case=='malformed': data['hit:XRPUSDC']={'error':True}
    elif case=='overflow': data['hit:XRPUSDC']=hit(*(['8']*1000))
    elif case=='first_disagree': data['hit:XRPUSDC']=hit('8','8.01')
    elif case=='different_feeds': data['XRPUSDC']=prints('XRPUSDC','8.00000000000001')
    elif case=='multi_usd': data['XRP-USD']=prints('XRP-USD','7.999','8')
    elif case=='two_paths': data['DOGE-USD']=prints('DOGE-USD','3.999500000000001')
    elif case=='no_trade': data.pop('XRP-USD')
    if case in ('first_disagree','different_feeds','multi_usd','no_trade'):
        data.pop('DOGEUSDC')
    calls=[]
    market.refresh_markets(tmp_path, [BUY if case!='unpaid' else {**BUY,'paid':None}], AS_OF,wire(data,calls))
    assert market.read_market(tmp_path,SEC) is None
    if case=='two_paths':assert market.market_result(tmp_path,SEC)=='IN_SECOND_PRICES_DISAGREE'
    if case=='unpaid':assert not calls
    else: assert 'hit:XRPUSDC' in calls
    if case=='multi_usd':assert 'XRP/USD' not in calls
    if case in bad or case in ('repeat','malformed'):assert market.market_pending(tmp_path,SEC)


def test_rate_limit_restarts_only_pending_pairs_and_detects_swapped_bytes(tmp_path):
    def restart(offset):
        script = """
from test_frank_additional_markets import *
offset=int(sys.argv[2])
data={**multi(),'hit:XRPUSDC':HTTPError('unused',429,'wait',{'Retry-After':'120'},None)
          if not offset else hit('2'), 'XRP-USD':prints('XRP-USD','1.998'),
          'DOGEUSDC':prints('DOGEUSDC','1'), 'DOGE-USD':prints('DOGE-USD','0.999')}
calls=[]
market.refresh_markets(Path(sys.argv[1]),[BUY],AS_OF+offset,wire(data,calls))
print(json.dumps(calls))
"""
        env = {**os.environ, 'PYTHONPATH': os.pathsep.join([os.getcwd(), str(Path(__file__).parent)])}
        return json.loads(subprocess.check_output([sys.executable,'-B','-c',script,str(tmp_path),
                                                   str(offset)],env=env))
    assert 'hit:XRPUSDC' in restart(0)
    assert market.market_pending(tmp_path,SEC) and market.read_market(tmp_path,SEC) is None
    assert restart(80)==[]
    assert sorted(restart(121))==sorted(['hit:XRPUSDC','hit:ADAUSDC','hit:LTCUSDC','XRP-USD'])
    assert not market.market_pending(tmp_path,SEC) and market.read_market(tmp_path,SEC)[1]==Fraction(999,1000)
    a,b=[tmp_path/'markets'/f'HitBTC_{k}-{SEC}.capture' for k in ('ADA','LTC')]
    a.write_bytes(b.read_bytes())
    assert market.read_market(tmp_path,SEC) is None
    assert restart(200)==['hit:ADAUSDC']
    assert market.audit_markets(tmp_path)['invalid']==0
    assert restart(300)==[]


@pytest.mark.parametrize('asset', ['BTC','ETH','SOL','XRP','DOGE','ADA','LTC'])
@pytest.mark.parametrize('end', ['Coinbase','Kraken'])
def test_alternate_cross_never_consumes_the_ambiguous_usdc_usdt_pair(tmp_path, asset, end):
    pair = 'USDT-USD' if end=='Coinbase' else 'USDT/USD'
    cases={**multi(),asset+'USDC':prints(asset+'USDC','5.20'),
           asset+'-USD':prints(asset+'-USD','5.19','5.21'),
           asset+'USDT':prints(asset+'USDT','5.21'),pair:prints(pair,'0.999')}
    calls=[]
    market.refresh_markets(tmp_path,[BUY],AS_OF,wire(cases,calls))
    assert market.read_market(tmp_path,SEC)==(asset+' → USDT', Fraction(521*999,520*1000),
                                            ['Binance','Binance',end])
    assert not market.market_pending(tmp_path,SEC)
    assert asset+'/USD' not in calls and len(calls)==len(set(calls))
    market.refresh_markets(tmp_path,[BUY],AS_OF+3600,wire(cases,calls))
    assert len(calls)==len(set(calls))


@pytest.mark.parametrize('bad',['middle','last','other_asset','different','unavailable','adjacent','blocked'])
def test_alternate_cross_requires_a_single_complete_proof(tmp_path,bad):
    cases={**multi(),'BTCUSDC':prints('BTCUSDC','25'),
           'BTCUSDT':prints('BTCUSDT','25.01'), 'USDT-USD':prints('USDT-USD','0.999')}
    if bad=='middle':cases['BTCUSDT']=prints('BTCUSDT','25.01','25')
    if bad=='last':cases['USDT-USD']=prints('USDT-USD','0.999','0.998')
    if bad=='other_asset':cases['BTCUSDT']=prints('ETHUSDT','25.01')
    if bad=='different':
        cases.update(ADAUSDC=prints('ADAUSDC','25'),ADAUSDT=prints('ADAUSDT','25.010000000001'))
    if bad=='unavailable':cases['BTCUSDT']=TimeoutError()
    if bad=='adjacent':cases['BTCUSDT'][0]['T']+=1000
    if bad=='blocked':cases['hit:ADAUSDC']=TimeoutError()
    calls=[]
    market.refresh_markets(tmp_path,[BUY],AS_OF,wire(cases,calls))
    assert market.read_market(tmp_path,SEC) is None
    if bad=='different':assert market.market_result(tmp_path,SEC)=='IN_SECOND_PRICES_DISAGREE'
    if bad=='last':assert 'USDT/USD' not in calls and 'BTCUSDT' not in calls
    if bad in ('blocked','unavailable','adjacent','other_asset'):assert market.market_pending(tmp_path,SEC)


def test_preexisting_kraken_usdt_dollar_receipt_is_never_requested_again(tmp_path):
    from mission_agent.mission_control.frank_usd_source import FrankUSDSource
    from test_frank_usd_recovery import kraken, seed
    capture = seed(FrankUSDSource(tmp_path), ('USDC',SEC), kraken(SEC,'USDT/USD',['0.998']), 'USDT/USD')
    prior = capture.read_bytes()
    root = tmp_path/market.DIRECTORY
    data = {**multi(),'SOLUSDC':prints('SOLUSDC','10'), 'SOLUSDT':prints('SOLUSDT','10.01')}
    calls = []
    market.refresh_markets(root, [BUY], AS_OF, wire(data,calls))
    assert 'USDT/USD' not in calls and capture.read_bytes()==prior
    assert market.read_market(root,SEC)==('SOL → USDT',Fraction(1001*998,1000*1000),
                                          ['Binance','Binance','Kraken'])


@pytest.mark.parametrize('case',['bitfinex','binance_us','same','different','boundary','multi',
                                 'zero_size','wrong_symbol','incomplete','no_mixing','timeout'])
def test_unpriced_usdt_requires_bound_independent_dollars(tmp_path,case):
    cases={**multi(), 'DOGEUSDC':prints('DOGEUSDC','0.09'),
           'DOGEUSDT':prints('DOGEUSDT','0.091')}
    if case!='binance_us': cases['bitfinex']=[[100,SEC*1000+999,-18,1.0003]]
    if case!='bitfinex': cases['binance_us']=prints('USDTUSD','1.0003')
    if case=='different':cases['binance_us'][0]['p']='1.000300001'
    if case=='boundary':cases['bitfinex'][0][1]+=1
    if case=='multi':cases['bitfinex'].append([101,SEC*1000,20,1.00031])
    if case=='zero_size':cases['bitfinex'][0][2]=0
    if case=='wrong_symbol':cases['binance_us'][0]['s']='USDCUSD'
    if case=='incomplete':cases['bitfinex']*=1000
    if case=='timeout':cases['binance_us']=TimeoutError()
    if case=='no_mixing':cases['USDT-USD']=prints('USDT-USD','1.0003','1.00031')
    calls=[]
    fetch=wire(cases,calls)
    market.refresh_markets(tmp_path,[BUY],AS_OF,fetch)
    if case=='no_mixing':
        assert not {'bitfinex','binance_us','DOGEUSDT'} & set(calls)
    else:
        assert {'bitfinex','binance_us'}<=set(calls)
    if case in ('bitfinex','binance_us','same'):
        venue='Bitfinex' if case=='bitfinex' else 'Binance.US'
        assert market.read_market(tmp_path,SEC)==('DOGE → USDT',Fraction(91*10003,90*10000),
                                                 ['Binance','Binance',venue])
        assert not market.market_pending(tmp_path,SEC)
        market.refresh_markets(tmp_path,[BUY],AS_OF+60,fetch)
        assert len(calls)==len(set(calls))
    else:
        assert market.read_market(tmp_path,SEC) is None
