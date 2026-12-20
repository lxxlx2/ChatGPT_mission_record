"""New USD spot books, separate from Binance.US, with no live transport."""
from fractions import Fraction
import json
from urllib.error import HTTPError

import pytest

from mission_agent.mission_control import frank_public_markets as m
from mission_agent.mission_control.frank_buys import read_buys
from mission_agent.mission_control.frank_usd_source import FrankUSDSource
from mission_agent.signals.store import Ledger
from test_frank_rebuild_buys import config, put
from test_frank_spot_fallback import AS_OF, BUY, SEC, wire, prints, multi


@pytest.mark.parametrize('asset', ['BTC','USDC','USDT','ETH','SOL'])
def test_bind_usd_pair_ids_and_whole_window(asset):
    key = 'Binance_'+asset+'_USD'
    pair = asset+'USD'
    assert m.market_url(key, SEC) == ('https://data-api.binance.vision/api/v3/aggTrades?symbol='+pair
                                     +f'&startTime={SEC}000&endTime={SEC}999&limit=1000')
    def parse(rows):
        return m.interpret(key, SEC, json.dumps(rows).encode())
    assert parse([]) == m._MISS
    assert parse(prints(pair, '1','1.0000')) == 1
    assert parse(prints(pair,'1','1.000000000000001')) == m._CONFLICT
    assert parse(prints(pair,*['1']*1000)) == m._FULL
    r, = prints(pair,'0.99999')
    assert parse([dict(r,T=SEC*1000+999)]) == Fraction(99999,100000)
    for bad in [dict(s='USDCUSDT'),dict(T=SEC*1000-1),dict(T=(SEC+1)*1000),
                dict(a=True),dict(p='0'),dict(q='0')]:
        with pytest.raises(ValueError):
            parse([dict(r,**bad)])
    with pytest.raises(ValueError,match='REPEATED_TRADE'):
        parse([r,r])


def test_automatic_direct_recovery_damage_and_idempotence(tmp_path,monkeypatch):
    cfg, db = tmp_path/'cfg', tmp_path/'forward.sqlite'
    config(cfg)
    ledger=Ledger(db)
    put(ledger, 4451, at=SEC)
    ledger.db.close()
    calls=[]
    data={**multi(),'USDCUSD':HTTPError('test',429,'',{'Retry-After':'90'},None)}
    now=[AS_OF]
    monkeypatch.setattr(m.time,'time',lambda:now[0])
    def page(**kw):
        assert kw['scope']=='verified'
        return dict(status='LOCAL_EVIDENCE_ONLY',rows=[BUY,BUY],next_cursor=None)
    root=tmp_path/m.DIRECTORY
    def sweep(offset):
        now[0]=AS_OF+offset
        seen=[]
        monkeypatch.setattr(m,'fetch_url',wire(data,seen))
        m.PublicCoverage(page,tmp_path).run_once()
        calls.extend(seen)
        return seen
    sweep(0)
    assert 'USDCUSD' in sweep(1)
    assert m.market_pending(root,SEC) and not m.read_market(root,SEC)
    data['USDCUSD']=prints('USDCUSD','0.99989','0.999890')
    assert sweep(88)==[]
    assert sweep(92)==['USDCUSD']
    assert not m.market_pending(root,SEC)
    row, = read_buys(db,cfg,as_of=AS_OF,usd_source=FrankUSDSource(tmp_path))['rows']
    assert row['estimated_spent_usd']==row['estimated_entry_price_usd']=='0.499945'
    assert row['spent_usd'] is row['entry_price_usd'] is row.get('usd_estimate_bridge') is None
    assert row['usd_estimate_venues']==['Binance']
    assert row['usd_estimate_basis']=='PAYMENT_ASSET_MARKET_TRADE_SAME_SECOND'
    assert sweep(192)==[]
    path=m._file(root,'Binance_USDC_USD',SEC)
    path.write_bytes(path.read_bytes()+b' ')
    assert m.market_pending(root,SEC) and not m.read_market(root,SEC)
    assert sweep(292)==['USDCUSD'] and sweep(392)==[]
    assert calls.count('USDCUSDT')==1 and calls.count('USDCUSD')==3
    assert m.read_market(root,SEC)==(None,Fraction(99989,100000),['Binance'])


@pytest.mark.parametrize('mode',['direct_multi','usdt','three','reverse','asset','disagree','timeout','old'])
def test_dollar_paths_never_average_or_override(tmp_path,mode):
    data={**multi()}
    expected=None
    if mode=='direct_multi':
        data['USDCUSD']=prints('USDCUSD','0.99','1.01')
    elif mode in ('usdt','reverse'):
        data['USDCUSDT']=prints('USDCUSDT','1.001')
        if mode=='usdt':
            data['USDTUSD']=prints('USDTUSD','0.999')
            expected=('USDT',Fraction(999999,1000000),['Binance']*2)
        else:
            data.update(ETHUSDT=prints('ETHUSDT','500'),ETHUSD=prints('ETHUSD','499'))
            expected=('USDT → ETH',Fraction(1001*499,500000),['Binance']*3)
    else:
        data['BTCUSDC']=prints('BTCUSDC','80000')
        if mode in ('asset','disagree','timeout'):
            data['BTCUSD']=prints('BTCUSD','79999')
        if mode in ('three','disagree','timeout'):
            data.update(BTCUSDT=prints('BTCUSDT','80000'), USDTUSD=prints('USDTUSD','0.99998'))
        if mode=='three': expected=('BTC → USDT',Fraction(99998,100000),['Binance']*3)
        if mode=='asset': expected=('BTC',Fraction(79999,80000),['Binance']*2)
        if mode=='timeout': data['USDTUSD']=TimeoutError()
        if mode=='old':
            data['BTC-USD']=prints('BTC-USD','80001')
            expected=('BTC',Fraction(80001,80000),['Binance','Coinbase'])
    calls=[]
    m.refresh_markets(tmp_path,[BUY,BUY],AS_OF,wire(data,calls))
    assert ('USDCUSD' in calls)==(mode!='old')
    assert m.read_market(tmp_path,SEC)==expected
    assert m.market_pending(tmp_path,SEC)==(mode=='timeout')
    if mode=='disagree':
        assert m.market_result(tmp_path,SEC)==m._CONFLICT
    m.refresh_markets(tmp_path,[BUY],AS_OF+1,wire(data,calls))
