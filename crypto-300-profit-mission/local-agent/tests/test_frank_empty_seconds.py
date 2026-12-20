"""Missing spot prints must not terminate an otherwise provable USDC conversion."""
from fractions import Fraction
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit

import pytest

from mission_agent.mission_control.frank_public_markets import (
    DIRECTORY, audit_markets, market_pending, market_result, read_market, refresh_markets,
)
from mission_agent.mission_control.frank_usd_source import FrankUSDSource
from test_frank_multitick import AS_OF, BUY, SEC, prints
from test_frank_usd_recovery import kraken, seed


def wire(data, calls):
    def fetch(url):
        parts = urlsplit(url)
        pair = parse_qs(parts.query).get('symbol', [parts.path.split('/')[-2]])[0]
        if parts.hostname == 'api.hitbtc.com':
            pair = 'hit:' + parts.path.split('/')[-1]
        if parts.hostname == 'history.deribit.com':
            pair = parse_qs(parts.query)['instrument_name'][0]
        calls.append(pair)
        value = data.get(pair, prints(pair))
        if isinstance(value, Exception):
            raise value
        return json.dumps(value).encode()
    return fetch


@pytest.mark.parametrize('side', ['first', 'dollars'])
@pytest.mark.parametrize('asset', ['BTC', 'ETH', 'SOL'])
def test_no_trade_independent_bridge_and_no_repeat(tmp_path, side, asset):
    calls = []
    data = {asset+'USDC': prints(asset+'USDC','50','50.0'),
            asset+'/USD': prints(asset+'/USD','49.99')}
    if side == 'dollars':
        data['USDCUSDT'] = prints('USDCUSDT','1.01')
    refresh_markets(tmp_path, [BUY, BUY], AS_OF, wire(data, calls))
    assert read_market(tmp_path, SEC) == (asset, Fraction(4999,5000), ['Binance','Kraken'])
    assert not market_pending(tmp_path, SEC)
    assert ('USDT/USD' in calls) == (side == 'dollars')
    assert len(calls) == len(set(calls)) == (6 if side == 'first' else 11)
    refresh_markets(tmp_path, [BUY], AS_OF+120, wire(data, calls))
    assert len(calls) == len(set(calls))


def secondary():
    return {'USDCUSDT': prints('USDCUSDT','1.002','1.0020'),
            'ETHUSDT': prints('ETHUSDT','2004'), 'ETH-USD': prints('ETH-USD','1999')}


@pytest.mark.parametrize('issue', ['valid','exact','conflict','multi','dollar_multi','adjacent',
                                   'pair_swap','primary_multi','primary_empty','exhausted','unpaid'])
def test_composed_rate_needs_all_three_unique_same_second_prints(tmp_path, issue):
    data = secondary()
    row = dict(BUY)
    if issue in ('exact', 'conflict'):
        data.update(BTCUSDC=prints('BTCUSDC','20000'))
        data['BTC-USD'] = prints('BTC-USD','19990' if issue == 'exact' else '19990.00000001')
    if issue == 'multi':
        data['ETHUSDT'] = prints('ETHUSDT','2004','2005')
    if issue == 'dollar_multi':
        data['ETH-USD'] = prints('ETH-USD','1999','1999.1')
    if issue == 'adjacent':
        data['ETHUSDT'][0]['T'] -= 1
    if issue == 'pair_swap':
        data['ETHUSDT'][0]['s'] = 'ETHUSDC'
    if issue == 'primary_multi':
        data['USDCUSDT'] = prints('USDCUSDT','1','1.002')
    if issue == 'primary_empty':
        data.pop('USDCUSDT')
    if issue == 'exhausted':
        data['ETHUSDT'] = prints('ETHUSDT', *(['2004']*1000))
    if issue == 'unpaid':
        row['paid'] = None
    calls = []
    refresh_markets(tmp_path, [row], AS_OF, wire(data,calls))
    if issue in ('valid','exact'):
        assert read_market(tmp_path,SEC)[1] == Fraction(1999,2000)
        if issue == 'valid':
            assert read_market(tmp_path, SEC) == ('USDT → ETH', Fraction(1999,2000),
                                                 ['Binance','Binance','Coinbase'])
        assert not market_pending(tmp_path,SEC)
    else:
        assert read_market(tmp_path,SEC) is None
        if issue == 'conflict':
            assert market_result(tmp_path,SEC) == 'IN_SECOND_PRICES_DISAGREE'
    assert ('ETHUSDT' in calls) == (issue not in ('primary_multi','primary_empty','unpaid'))
    assert len(calls) == len(set(calls))
    if issue == 'unpaid':
        assert not calls


def test_exact_saved_kraken_start_can_finish_on_independent_dollar_market(tmp_path):
    cache = FrankUSDSource(tmp_path)
    path = seed(cache, ('USDC',SEC), kraken(SEC,'BTC/USDC',['52314']), 'BTC/USDC')
    data = {'BTCUSDC': prints('BTCUSDC','52304','52305'), 'BTC-USD': prints('BTC-USD','52315')}
    root = tmp_path / DIRECTORY
    refresh_markets(root,[BUY],AS_OF,wire(data,[]))
    assert read_market(root,SEC) == ('BTC',Fraction(52315,52314),['Kraken','Coinbase'])
    path.write_bytes(path.read_bytes()+b' ')
    assert read_market(root,SEC) is None


def test_restart_while_dollar_market_is_throttled_then_corrupted(tmp_path):
    def run(offset):
        script = """
from test_frank_empty_seconds import *
from urllib.error import HTTPError
root, offset = Path(sys.argv[1]), int(sys.argv[2])
data, calls = secondary(), []
if not offset:
    data['ETH-USD'] = HTTPError('unused',429,'cool',{'Retry-After':'120'},None)
refresh_markets(root,[BUY],AS_OF+offset,wire(data,calls))
print(json.dumps(calls))
"""
        env = dict(os.environ,PYTHONPATH=os.pathsep.join([os.getcwd(), str(Path(__file__).parent)]))
        return json.loads(subprocess.check_output([sys.executable,'-B','-c',script,str(tmp_path),str(offset)],env=env))
    assert 'ETH-USD' in run(0)
    assert market_pending(tmp_path,SEC) and read_market(tmp_path,SEC) is None
    assert run(61) == []
    assert run(121) == ['ETH-USD']
    assert read_market(tmp_path,SEC)[1] == Fraction(1999,2000)
    damaged, = (tmp_path/'markets').glob('Binance_ETH_USDT-*.capture')
    damaged.write_bytes(b'corrupt')
    assert read_market(tmp_path,SEC) is None
    assert run(130) == ['ETHUSDT']
    assert next(damaged.parent.glob('*.bad-*')).read_bytes() == b'corrupt'
    assert not run(300) and audit_markets(tmp_path)['invalid'] == 0
