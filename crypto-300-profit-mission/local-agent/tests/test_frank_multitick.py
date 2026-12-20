"""A multi-print USDC/USDT second may only be priced by independent evidence."""
from datetime import datetime, timezone
from fractions import Fraction
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit

import pytest

from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.mission_control.frank_public_markets import (
    DIRECTORY, audit_markets, market_pending, read_market, refresh_markets,
)
from mission_agent.mission_control.frank_usd_source import FrankUSDSource
from mission_agent.signals.store import Ledger
from test_frank_rebuild_buys import AS_OF, config, put
from test_frank_usd_recovery import kraken

SEC = AS_OF - 318
BUY = dict(at=SEC, currency='USDC', paid='0.5')


def prints(pair, *prices):
    if pair.endswith('-USD'):
        stamp = datetime.fromtimestamp(SEC, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000001Z')
        return {'trades': [dict(time=stamp, product_id=pair, trade_id=str(i),
                                exchange='coinbase', price=p, size='0.015') for i, p in enumerate(prices)]}
    if pair.endswith('/USD'):
        return kraken(SEC, pair, prices)
    return [dict(s=pair, a=i, T=SEC*1000+i, p=p, q='0.4') for i, p in enumerate(prices)]


def transport(data, calls):
    def fetch(url):
        parts = urlsplit(url)
        symbol = (parse_qs(parts.query)['symbol'][0] if 'symbol=' in url
                  else parts.path.split('/')[-2])
        calls.append(symbol)
        if symbol in ('USDT-USD', 'USDT/USD'):
            # Only a terminal USD leg after all direct routes were exhausted.
            assert {'BTCUSDC','ETHUSDC','SOLUSDC','XRPUSDC','ADAUSDC','LTCUSDC','DOGEUSDC'} <= set(calls)
            assert any(key.endswith('USDC') and len({r['p'] for r in rows})==1
                       for key,rows in data.items() if isinstance(rows, list))
            assert calls.count('USDCUSDT') == 1
        else:
            assert 'USDT-USD' not in url and 'USDT%2FUSD' not in url
        if 'binance' in url:
            assert f'startTime={SEC}000&endTime={SEC}999&limit=1000' in url
        if 'coinbase' in url:
            assert f'start={SEC}&end={SEC+1}' in url
        value = data.get(symbol, prints(symbol))
        if isinstance(value, Exception):
            raise value
        return json.dumps(value).encode()
    return fetch


def multi():
    return {'USDCUSDT': prints('USDCUSDT', '0.999', '1.003', '1.003')}


@pytest.mark.parametrize('asset', ['SOL', 'BTC', 'ETH'])
@pytest.mark.parametrize('last', ['Coinbase', 'Kraken'])
def test_complete_independent_inverse_pair_reaches_both_buy_fields(tmp_path, asset, last):
    db, cfg = tmp_path/'forward.sqlite', tmp_path/'cfg'
    config(cfg)
    ledger = Ledger(db)
    put(ledger, 3331, at=SEC)
    ledger.db.close()
    left = asset+'USDC'
    right = asset+('-USD' if last == 'Coinbase' else '/USD')
    data = {**multi(), left: prints(left, '512', '512.00'), right: prints(right, '511.9')}
    root, calls = tmp_path/DIRECTORY, []
    refresh_markets(root, [BUY, BUY], AS_OF, transport(data, calls))
    assert read_market(root, SEC) == (asset, Fraction(5119, 5120), ['Binance', last])
    source = FrankUSDSource(tmp_path)
    row, = read_buys(db, cfg, as_of=AS_OF, usd_source=source)['rows']
    assert row['estimated_spent_usd'] == row['estimated_entry_price_usd'] == '0.49990234375'
    assert row['spent_usd'] is row['entry_price_usd'] is None
    assert row['usd_estimate_bridge'] == asset and row['usd_estimate_venues'] == ['Binance', last]
    assert len(calls) == len(set(calls)) == (5 if last == 'Coinbase' else 6)
    assert not {'USDT-USD', 'USDT/USD'} & set(calls)
    assert not market_pending(root, SEC)
    assert audit_markets(root)['invalid'] == 0


@pytest.mark.parametrize('case', ['first_multi', 'second_multi', 'adjacent', 'wrong_asset', 'duplicate',
                                  'saturated', 'bad_exchange', 'missing_leg', 'zero', 'wrong_second',
                                  'pair_mismatch', 'has_next', 'different_ratios', 'different_assets'])
def test_unresolved_seconds_cannot_borrow_or_average(tmp_path, case):
    left, right = prints('SOLUSDC', '100'), prints('SOL-USD', '101')
    data = {**multi(), 'SOLUSDC': left, 'SOL-USD': right}
    if case == 'first_multi':
        left.append(dict(left[0], a=2, p='101'))
    if case == 'second_multi':
        right['trades'].append(dict(right['trades'][0], trade_id='2', price='102'))
    if case == 'adjacent':
        left[0]['T'] -= 1
    if case == 'wrong_asset':
        left[0]['s'] = 'BTCUSDC'
    if case == 'duplicate':
        right['trades'] *= 2
    if case == 'saturated':
        data['SOLUSDC'] = prints('SOLUSDC', *(['100']*1000))
    if case == 'bad_exchange':
        right['trades'][0]['exchange'] = 'other'
    if case == 'missing_leg':
        del data['SOL-USD']
    if case == 'zero':
        left[0]['q'] = '0'
    if case == 'wrong_second':
        right['trades'][0]['time'] = '2020-09-14T09:00:01Z'
    if case == 'pair_mismatch':
        right['trades'][0]['product_id'] = 'SOL-USDT'
    if case == 'has_next':
        right['has_next'] = True
    if case == 'different_ratios':
        data.update({'BTCUSDC': prints('BTCUSDC', '200'), 'BTC-USD': prints('BTC-USD', '202.000000001')})
    if case == 'different_assets':
        data['ETH-USD'] = data.pop('SOL-USD')
        data['ETH-USD']['trades'][0]['product_id'] = 'ETH-USD'
    calls = []
    refresh_markets(tmp_path, [BUY], AS_OF, transport(data, calls))
    assert 'SOLUSDC' in calls
    assert read_market(tmp_path, SEC) is None
    if case == 'second_multi':
        assert 'SOL/USD' not in calls


def test_same_fraction_two_paths_and_unrelated_missing_venue(tmp_path):
    data = {**multi(), 'BTCUSDC': prints('BTCUSDC','12500'), 'BTC-USD': prints('BTC-USD','12499'),
            'ETHUSDC': prints('ETHUSDC','1000'), 'ETH-USD': prints('ETH-USD','999.92'),
            'SOLUSDC': TimeoutError()}
    calls = []
    refresh_markets(tmp_path, [BUY], AS_OF, transport(data, calls))
    assert read_market(tmp_path, SEC)[1] == Fraction(12499,12500)
    assert market_pending(tmp_path, SEC)
    path = next(p for p in (tmp_path/'markets').glob('*.capture') if b'BTCUSDC' in p.read_bytes())
    # A valid receipt swapped between paths cannot bind BTC to the ETH rate.
    path.write_bytes(next(p for p in (tmp_path/'markets').glob('*.capture') if b'ETHUSDC' in p.read_bytes()).read_bytes())
    assert read_market(tmp_path, SEC)[0] == 'ETH'
    assert audit_markets(tmp_path)['invalid'] == 1


def test_conflict_recovery_across_processes_with_rate_limit_and_damage(tmp_path):
    def restart(offset):
        script = """
from test_frank_multitick import *
from urllib.error import HTTPError
root=Path(sys.argv[1])
offset=int(sys.argv[2])
calls=[]
data={**multi(), 'BTCUSDC':prints('BTCUSDC','30000'), 'ETHUSDC':prints('ETHUSDC','1800'),
      'BTC-USD':HTTPError('unused',429,'pause',{'Retry-After':'100'},None)
        if offset==0 else prints('BTC-USD','29999'),
      'ETH-USD':prints('ETH-USD','1800'), 'ETH/USD':prints('ETH/USD','1800')}
row=BUY if not offset else {**BUY,'estimated_spent_usd':'0.5','usd_estimate_venues':['Binance','Kraken']}
refresh_markets(root,[row],AS_OF+offset,transport(data,calls))
print(json.dumps(calls))
"""
        env = {**os.environ, 'PYTHONPATH': os.pathsep.join([os.getcwd(), str(Path(__file__).parent)])}
        return json.loads(subprocess.check_output([sys.executable, '-B', '-c', script, str(tmp_path),
                                                   str(offset)], env=env))
    first = restart(0)
    assert 'BTC-USD' in first and 'ETH-USD' not in first and 'ETH/USD' in first
    assert read_market(tmp_path, SEC)[1] == 1 and market_pending(tmp_path, SEC)
    assert restart(62) == []
    damaged = next(p for p in (tmp_path/'markets').glob('*.capture') if b'ETHUSDC' in p.read_bytes())
    damaged.write_bytes(b'poison')
    assert read_market(tmp_path, SEC) is None
    assert restart(82) == ['ETHUSDC']
    assert list(damaged.parent.glob(damaged.name+'.bad-*'))[0].read_bytes() == b'poison'
    recovered = restart(101)
    assert set(recovered) == {'BTC-USD','ETH-USD','USDCUSD'}
    assert len(recovered) == 3 and recovered[-1] == 'USDCUSD'
    assert read_market(tmp_path, SEC) is None and not market_pending(tmp_path, SEC)
    assert restart(200) == [] and audit_markets(tmp_path)['invalid'] == 0


def test_truncated_dollar_response_cannot_stop_an_independent_second_leg(tmp_path):
    from http.client import IncompleteRead
    data = {**multi(), 'SOLUSDC': prints('SOLUSDC', '100'), 'SOL-USD': IncompleteRead(b'{'),
            'SOL/USD': prints('SOL/USD', '99.91')}
    refresh_markets(tmp_path, [BUY], AS_OF, transport(data, []))
    assert read_market(tmp_path, SEC) == ('SOL', Fraction(9991, 10000), ['Binance', 'Kraken'])
    assert market_pending(tmp_path, SEC)


def test_recover_damaged_dollar_fallback_after_first_source_resumes(tmp_path):
    data = {**multi(), 'SOLUSDC': prints('SOLUSDC', '120'), 'SOL-USD': TimeoutError(),
            'SOL/USD': prints('SOL/USD', '119')}
    refresh_markets(tmp_path, [BUY], AS_OF, transport(data, []))
    damaged, = (tmp_path/'markets').glob('Kraken*.capture')
    damaged.write_bytes(b'bad-fallback')
    data['SOL-USD'] = prints('SOL-USD', '120')
    refresh_markets(tmp_path, [BUY], AS_OF+61, transport(data, []))
    assert audit_markets(tmp_path)['invalid'] == 0
    assert list(damaged.parent.glob('*.bad-*'))[0].read_bytes() == b'bad-fallback'
    assert not market_pending(tmp_path, SEC)
    assert read_market(tmp_path, SEC) is None


@pytest.mark.parametrize("gap", ["multiple","no_first","no_dollars","additional","alternate_exit","spot_gap"])
def test_new_multi_price_buy_recovers_through_automatic_http_service(tmp_path, monkeypatch, gap):
    """The first client GET happens only after background discovery has finished."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    import time
    from urllib.parse import unquote
    from mission_agent.signals.historical_usd_tick import BRIDGES
    from test_frank_usd_recovery import EMPTY, seed
    from test_server_feature_wiring import dashboard

    prod, control = tmp_path/'prod', tmp_path/'control'
    prod.mkdir()
    control.mkdir()
    now = int(time.time())
    second = now-80
    config(control/'frank-buy-qualifications.json', as_of=now)
    ledger = Ledger(prod/'forward.sqlite')
    signature = put(ledger, 8302, at=second, token_raw='4000000')
    ledger.db.close()
    source = FrankUSDSource(control)
    seed(source, ('USDC',second), EMPTY)
    for venue in ('binance_us', 'bitfinex'):
        seed(source, ('USDC',second), [], venue)
    for pair, _ in BRIDGES:
        seed(source, ('USDC',second), EMPTY, pair)
    stamp = datetime.fromtimestamp(second, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.15Z')
    cases = {
        'USDCUSDT': [dict(a=i,T=second*1000+i,p=p,q='2') for i,p in enumerate(('0.991','0.997'))],
        'BTCUSDC': [], 'ETHUSDC': [], 'SOLUSDC': [dict(a=8,T=second*1000+9,p='80',q='90')],
        'SOL-USD': {'trades':[dict(time=stamp,trade_id='300',product_id='SOL-USD',
                                   price='79.96',size='3',exchange='coinbase')]},
    }
    calls = []

    if gap == 'no_first':
        cases['USDCUSDT'] = []
    if gap == 'no_dollars':
        cases['USDCUSDT'] = [dict(a=5,T=second*1000+3,p='1.01',q='25')]
        cases['USDT-USD'] = {'trades': []}
        cases['BTCUSDT'] = cases['ETHUSDT'] = cases['SOLUSDC'] = []
        cases['SOLUSDT'] = [dict(a=9,T=second*1000+51,p='80.8',q='2')]
        # USDT/USD is already archived as empty by the main USD worker.
        cases['USDT/USD'] = EMPTY

    if gap in ('additional','alternate_exit'):
        cases['SOLUSDC'] = []
        cases.pop('SOL-USD')
        cases.update({'XRPUSDC': [], 'ADAUSDC': [], 'LTCUSDC': [], 'DOGEUSDC': [],
                      'hit:ADAUSDC': [], 'hit:LTCUSDC': [],
                      'hit:XRPUSDC':[dict(id=34,timestamp=stamp,price='2',qty='100',side='sell')],
                      'XRP-USD':{'trades':[dict(time=stamp,trade_id='422',product_id='XRP-USD',
                                               price='1.999',size='8',exchange='coinbase')]}})

    if gap == 'alternate_exit':
        cases['XRP-USD']['trades'].append(dict(cases['XRP-USD']['trades'][0],trade_id='423',price='2'))
        cases['XRPUSDT'] = [dict(a=11,T=second*1000+33,p='1.999',q='2')]
        cases['USDT-USD'] = {'trades':[dict(time=stamp,trade_id='424',product_id='USDT-USD',
                                               price='1',size='10',exchange='coinbase')]}

    if gap == 'spot_gap':
        cases.pop('SOL-USD')
        cases['SOLUSDC'] = []
        for a in ('XRP ADA LTC DOGE ZEC SUI NEAR PEPE LINK BNB HYPE AVAX WLD ENA STRK AAVE PUMP UNI TAO').split():
            cases[a+'USDC'] = []
        for a in ('XRP','ADA','LTC'):
            cases['hit:'+a+'USDC'] = []
        for a in ('BTC','ETH'):
            cases[a+'_USDC'] = dict(jsonrpc='2.0',testnet=False,result=dict(trades=[],has_more=False))
        cases['NEARUSDC'] = [dict(a=8,T=second*1000+13,p='2',q='29')]
        cases['NEAR-USD'] = {'trades':[dict(time=stamp,trade_id='420',product_id='NEAR-USD',
                                            price='1.999',size='9',exchange='coinbase')]}

    class Upstream(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            url = unquote(self.path[1:])
            symbol = parse_qs(urlsplit(url).query).get('symbol', [url.split('/')[-2]])[0]
            if urlsplit(url).hostname == 'api.hitbtc.com':
                symbol = 'hit:' + urlsplit(url).path.split('/')[-1]
            if urlsplit(url).hostname == 'history.deribit.com':
                symbol = parse_qs(urlsplit(url).query)['instrument_name'][0]
            calls.append(symbol)
            raw = json.dumps(cases.get(symbol, {})).encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(('127.0.0.1', 0), Upstream) as upstream:
        thread = Thread(target=upstream.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            with dashboard(monkeypatch, prod, control, {'usd_mode':'automatic'}, upstream) as read:
                deadline = time.monotonic()+5
                while market_pending(control/DIRECTORY, second) and time.monotonic()<deadline:
                    time.sleep(0.02)
                assert sorted(calls) == sorted(cases)
                assert not market_pending(control/DIRECTORY, second)
                row = read()
                assert row['signature'] == signature and row['paid'] == '0.5'
                assert row['estimated_spent_usd'] == '0.49975'
                assert row['estimated_entry_price_usd'] == '0.1249375'
                assert row['usd_estimate_bridge'] == {'spot_gap':'NEAR','no_dollars':'USDT → SOL','additional':'XRP','alternate_exit':'XRP → USDT'}.get(gap,'SOL')
                assert row['spent_usd'] is row['entry_price_usd'] is None
        finally:
            upstream.shutdown()
            thread.join(2)
