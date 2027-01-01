"""Two exact public fills, real worker state, no quote parity assumption."""
from datetime import datetime, timezone
from fractions import Fraction
import json
import os
import subprocess
import sys
from urllib.error import HTTPError

import pytest

from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.mission_control.frank_usd_source import FrankUSDSource
from mission_agent.signals.store import Ledger
from test_frank_rebuild_buys import AS_OF, config, put

SEC = AS_OF-64
FIRST = [{"a": 888, "T": SEC*1000+998, "p": "1.0001", "q": "72"}]
LAST = {"trades": [{"time": datetime.fromtimestamp(SEC, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.125Z'),
                    "trade_id": "12", "product_id": "USDT-USD", "exchange": "coinbase",
                    "price": "0.9998", "size": "41"}], "best_bid": "100"}
ROW = dict(at=SEC, currency="USDC", paid="0.5")


def test_buy_projection_restores_quotes_across_processes(tmp_path):
    cfg = tmp_path/'assets'
    config(cfg)
    db = tmp_path/'forward.sqlite'
    ledger = Ledger(db)
    put(ledger, 8000, at=SEC)
    ledger.db.close()
    def page():
        return read_buys(db, cfg, as_of=AS_OF, usd_source=FrankUSDSource(tmp_path))['rows'][0]
    assert not page().get('estimated_spent_usd')
    def restart(offset):
        subprocess.run([sys.executable, '-c', """
from mission_agent.mission_control.frank_public_markets import refresh_markets
from pathlib import Path
from urllib.error import HTTPError
import sys,json
offset=int(sys.argv[1]); root=Path(sys.argv[2])
def wire(url):
    with (root/'calls').open('a') as f:print(url,file=f)
    if 'binance' in url:return sys.argv[3].encode()
    if 'coinbase' in url:
        if not offset:raise HTTPError(url,429,'',{'Retry-After':'90'},None)
        return sys.argv[4].encode()
    if 'kraken' in url:return b'{"error":[],"result":{"count":0,"trades":[]}}'
    raise ValueError('unexpected request')
row=json.loads(sys.argv[5])
refresh_markets(root/'frank-public-coverage-v1',[row,row],int(sys.argv[6])+offset,fetch=wire)
""",str(offset),str(tmp_path), json.dumps(FIRST),json.dumps(LAST),json.dumps(ROW),str(AS_OF)],
                       check=True, env={**os.environ,'PYTHONPATH':os.getcwd()})
    restart(0)
    restart(33)
    assert (tmp_path/'calls').read_text().count('coinbase') == 1
    assert not page().get('estimated_spent_usd')
    restart(95)
    got = page()
    assert got['estimated_spent_usd'] == got['estimated_entry_price_usd'] == '0.49994999'
    assert got['spent_usd'] is got['entry_price_usd'] is None
    assert got['usd_estimate_venues'] == ['Binance', 'Coinbase']
    raw = next(p for p in tmp_path.rglob('*.capture') if b'coinbase' in p.read_bytes())
    raw.write_bytes(b'damaged')
    assert not page().get('estimated_spent_usd')
    restart(200)
    assert page() == got
    assert any(p.read_bytes()==b'damaged' for p in raw.parent.glob('*.bad-*'))
    calls = (tmp_path/'calls').read_text()
    restart(300)
    assert (tmp_path/'calls').read_text() == calls and calls.count('binance')==1


@pytest.mark.parametrize('fault',['adjacent','wrong_pair','wrong_exchange','conflict','cap','zero','no_paid','other_asset'])
def test_no_cross_when_evidence_invalid(tmp_path,fault):
    from mission_agent.mission_control.frank_public_markets import refresh_markets, read_market
    last=json.loads(json.dumps(LAST))
    trade=last['trades'][0]
    row=dict(ROW)
    if fault=='adjacent':trade['time']=datetime.fromtimestamp(SEC+1, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    if fault=='wrong_pair':trade['product_id']='USDC-USD'
    if fault=='wrong_exchange':trade['exchange']='elsewhere'
    if fault=='zero':trade['size']='0'
    if fault=='conflict':last['trades'].append(dict(trade,price='1.001',trade_id='13'))
    if fault=='cap':last['trades']*=1000
    if fault=='no_paid':row['paid']=None
    if fault=='other_asset':row['currency']='SOL'
    calls=[]
    def wire(url):
        calls.append(url)
        if 'symbol=USDCUSDT' in url:return json.dumps(FIRST).encode()
        if 'USDT-USD' in url:return json.dumps(last).encode()
        raise TimeoutError
    refresh_markets(tmp_path,[row],AS_OF,fetch=wire)
    assert not read_market(tmp_path,SEC)
    assert bool(calls) == (fault not in ('no_paid','other_asset'))


def test_degraded_public_quote_recovers_from_rendered_buys_and_retracts_conflict(tmp_path):
    from mission_agent.mission_control.frank_public_markets import refresh_markets, market_pending
    root = tmp_path/'frank-public-coverage-v1'
    cfg = tmp_path/'assets'
    config(cfg)
    db = tmp_path/'forward.sqlite'
    ledger = Ledger(db)
    put(ledger, 9001, at=SEC)
    ledger.db.close()
    def actual_page():
        return read_buys(db, cfg, as_of=AS_OF, usd_source=FrankUSDSource(tmp_path))['rows']
    calls = []
    def wire(url):
        calls.append(url)
        if 'binance' in url:
            return json.dumps(FIRST).encode()
        if 'coinbase' in url:
            if sum('coinbase' in item for item in calls) == 1:
                raise HTTPError(url,429,'',{'Retry-After':'110'},None)
            return json.dumps(LAST).encode()
        tick = dict(trade_id='T1', trade_ts=LAST['trades'][0]['time'], price='0.9997',
                    symbol='USDT/USD',base_asset='USDT',quote_asset='USD',quantity='13',trade_venue='PDSL')
        return json.dumps(dict(error=[],result=dict(count=1,trades=[tick]))).encode()
    refresh_markets(root,actual_page(),AS_OF,wire)
    assert actual_page()[0]['usd_estimate_venues']==['Binance','Kraken']
    assert market_pending(root,SEC)
    refresh_markets(root,actual_page(),AS_OF+60,wire)
    assert len(calls)==3
    refresh_markets(root,actual_page(),AS_OF+111,wire)
    from mission_agent.mission_control.frank_public_markets import market_url
    assert len(calls)==5 and 'coinbase' in calls[-2]
    assert calls[-1] == market_url('Binance_USDC_USD', SEC)
    assert actual_page()[0]['usd_evidence_gap']=='IN_SECOND_PRICES_DISAGREE'
    assert not market_pending(root,SEC)
    assert actual_page()[0].get('estimated_spent_usd') is None


@pytest.mark.parametrize('dollars,expected',[('99',None),('99.989998','0.49994999')])
def test_independent_bridges_must_agree_on_full_precision_rate(tmp_path,dollars,expected):
    from mission_agent.mission_control.frank_public_markets import refresh_markets
    from test_frank_usd_recovery import seed, kraken, EMPTY
    from mission_agent.signals.historical_usd_tick import BRIDGES
    cfg = tmp_path/'assets'
    config(cfg)
    db = tmp_path/'forward.sqlite'
    ledger = Ledger(db)
    put(ledger, 9002, at=SEC)
    ledger.db.close()
    key=('USDC',SEC)
    source=FrankUSDSource(tmp_path,enable_supplements=True,verify_supplements=True)
    seed(source,key,EMPTY)
    for venue in ('binance_us','bitfinex'):
        seed(source,key,[],venue)
    for first,second in BRIDGES:
        if first=='ETH/USDC':
            seed(source,key,kraken(SEC,first,['100']),first)
            seed(source,key,kraken(SEC,second,[dollars]),second)
        else:
            seed(source,key,EMPTY,first)
    def wire(url):
        return json.dumps(FIRST if 'binance' in url else LAST).encode()
    refresh_markets(tmp_path/'frank-public-coverage-v1',[ROW],AS_OF,wire)
    row,=read_buys(db,cfg,as_of=AS_OF,usd_source=source)['rows']
    assert row.get('estimated_spent_usd') == expected
    if expected is None:
        assert row.get('usd_evidence_gap') == 'IN_SECOND_PRICES_DISAGREE'


def test_permanent_damage_does_not_consume_next_seconds_turn(tmp_path):
    from mission_agent.mission_control.frank_public_markets import refresh_markets
    calls=[]
    def wire(url):
        calls.append(url)
        # A clean Bitvavo window ends at the damaged second's start.
        if 'startTime='+str(SEC)+'000' in url:
            return b'{'
        if 'history.deribit.com' in url:
            return b'{"jsonrpc":"2.0","testnet":false,"result":{"has_more":false,"trades":[]}}'
        return b'[]'
    for offset in (0,60,120):
        refresh_markets(tmp_path,[ROW,dict(ROW,at=SEC-1)],AS_OF+offset,wire)
    # Keep all four original probes and verify every fallback exactly once.
    # No USD market is read without a first leg.
    from mission_agent.mission_control.frank_public_markets import market_url
    healthy = [market_url(venue, SEC-1) for venue in
               ('Binance', 'Binance_BTC', 'Binance_ETH', 'Binance_SOL')]
    extras = ['Deribit_BTC','Deribit_ETH','Binance_XRP','HitBTC_XRP','Binance_ADA',
              'HitBTC_ADA','Binance_LTC','HitBTC_LTC','Binance_DOGE']
    extras += ['Binance_'+a for a in 'ZEC SUI NEAR PEPE LINK BNB HYPE AVAX WLD ENA STRK AAVE PUMP UNI TAO'.split()]
    all_healthy = healthy + [market_url(v, SEC-1) for v in extras]
    assert len(all_healthy)==len(set(all_healthy))==28
    assert [url for url in calls if url in healthy] == healthy
    assert [url for url in calls if url in all_healthy] == all_healthy
    assert calls.count(market_url('Binance', SEC)) == 3
    reserve = [market_url('Binance_'+asset, SEC-1)
               for asset in 'ALGO HBAR OP ARB BCH SHIB PENGU INJ'.split()]
    extended = [market_url('Binance_'+asset, SEC-1)
                for asset in 'SYRUP BIO RED MINA XPL TON TIA ETHFI PROVE RENDER FLOKI ICP PNUT PAXG VET TRUMP ASTER TURBO'.split()]
    assert [u for u in calls if u not in all_healthy and u != market_url('Binance', SEC)] == [
        market_url('Binance_USDC_USD', SEC-1), market_url('Bitvavo_EUR', SEC-1),
        market_url('Binance_EUR', SEC-1), *reserve, *extended]
    assert len(calls) == 8 + len(extras) + 2 + len(reserve) + len(extended)


@pytest.mark.parametrize("other, expected", [
    ([], "0.499995"),
    ([[800, SEC * 1000 + 251, 2, 0.99999]], "0.499995"),
    ([[801, SEC * 1000 + 540, 3, 0.99998]], None),
])
def test_late_direct_fill_after_conflicting_crosses_survives_restart(tmp_path, other, expected):
    """An exact USDC/USD fill outranks crosses, never another direct USDC/USD fill."""
    from mission_agent.mission_control import frank_public_markets as markets
    from test_frank_usd_recovery import EMPTY, kraken, pack, seed

    cfg = tmp_path / "assets"
    config(cfg)
    db = tmp_path / "forward.sqlite"
    ledger = Ledger(db)
    put(ledger, 9421, at=SEC, token_raw="2000000")
    ledger.db.close()
    root = tmp_path / markets.DIRECTORY
    markets.install(root, "Binance", SEC, pack(FIRST))
    markets.install(root, "Coinbase", SEC, pack(LAST))
    markets.install(root, "Kraken", SEC, pack(kraken(SEC, "USDT/USD", ["0.99973"])))
    assert markets.market_result(root, SEC) == "IN_SECOND_PRICES_DISAGREE"

    def reopened_page():
        reader = FrankUSDSource(tmp_path, enable_supplements=True, verify_supplements=True)
        row, = read_buys(db, cfg, as_of=AS_OF, usd_source=reader)["rows"]
        return row

    before = reopened_page()
    assert before["usd_evidence_gap"] == "IN_SECOND_PRICES_DISAGREE"
    assert not before.get("estimated_spent_usd") and not before.get("estimated_entry_price_usd")
    key = ("USDC", SEC)
    writer = FrankUSDSource(tmp_path)
    seed(writer, key, EMPTY)
    seed(writer, key, [{"a": 802, "T": SEC * 1000 + 470, "p": "0.99999000", "q": "3"}], "binance_us")
    seed(writer, key, other, "bitfinex")
    after = reopened_page()
    assert after["signature"] == before["signature"]
    assert after["spent_usd"] is None and after["entry_price_usd"] is None
    assert after.get("estimated_spent_usd") == expected
    if expected is None:
        assert after["usd_evidence_gap"] == "IN_SECOND_PRICES_DISAGREE"
        assert after.get("estimated_entry_price_usd") is None
    else:
        assert "usd_evidence_gap" not in after
        assert after["estimated_entry_price_usd"] == "0.2499975"
        assert after["usd_estimate_basis"] == "PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND"
        assert after["usd_receipt_venues"] == ["Binance US"]
