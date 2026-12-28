"""Check independent prints after earlier same-second paths failed to yield a rate."""
from fractions import Fraction
import json
from urllib.error import HTTPError

import pytest

from mission_agent.mission_control import frank_public_markets as m
from mission_agent.signals.historical_usd_tick import _second
from test_frank_spot_fallback import AS_OF, BUY, SEC, multi, prints, wire


def euro(value='0.91', **changes):
    return {**dict(id='00000000-0000-0590-0000-000000427fb1', price=value, timestamp=SEC*1000,
                   amount='12.8', side='buy'), **changes}


def dollar(value='123', **changes):
    return {**dict(tradeId='100123451234512345', symbol='BTCUSD', createdAtTimestamp=str(SEC*1000+999),
                   createdAtDatetime=_second(SEC)+'.999Z', quantity='0.0024', price=value, side='BUY'), **changes}


@pytest.mark.parametrize('venue,trade,cap,invalid',[
    ('Bitvavo_EUR', euro, 1000, [dict(timestamp=SEC*1000-1),dict(timestamp=SEC*1000+1001),
                                dict(timestamp=True),dict(amount='0'),dict(id=''),dict(market='BTC-EUR')]),
    ('Bullish_BTC', dollar, 25, [dict(createdAtTimestamp=str(SEC*1000)),
                                 dict(createdAtDatetime=_second(SEC+1)+'.999Z'),
                                 dict(symbol='BTCPERP'),dict(quantity='-1'),dict(tradeId='')])
])
def test_bounded_exact_spot_seconds(venue, trade, cap, invalid):
    def parse(rows):
        return m.interpret(venue, SEC, json.dumps(rows).encode())
    key = 'id' if venue=='Bitvavo_EUR' else 'tradeId'
    assert parse([])==m._MISS
    assert parse([trade()]*cap)==m._FULL
    assert parse([trade('0.00123')])==Fraction(123,100000)
    another={key:'00000000-0000-0590-0000-000000427fb2' if key=='id' else '124'}
    assert parse([trade('2.01'),trade('2.010',**another)])==Fraction(201,100)
    assert parse([trade('2.01'),trade('2.010000001',**another)])==m._CONFLICT
    for bad in [*invalid,dict(price='0'),dict(price=1),dict(side='')]:
        with pytest.raises(ValueError):
            parse([trade(**bad)])
    with pytest.raises(ValueError):
        parse([trade(),trade()])
    if venue=='Bitvavo_EUR':
        assert parse([trade(timestamp=(SEC+1)*1000)])==m._MISS


@pytest.mark.parametrize('case',['kraken','bullish','euro','reciprocal','disagreement','cross_disagreement',
                                 'earlier','no_cost','no_trade','incomplete','multiple','same'])
def test_reconcile_all_complete_paths_and_preserve_older_results(tmp_path,case):
    data={**multi(),'BTCUSDC':prints('BTCUSDC','125'), 'BTC-USD':prints('BTC-USD','122','126')}
    expected=None
    if case in ('kraken','same','disagreement','cross_disagreement','incomplete'):
        data['BTC/USD']=prints('BTC/USD','123')
        expected=('BTC',Fraction(123,125),['Binance','Kraken'])
    if case in ('bullish','same','disagreement'):
        data['bull:BTCUSD']=[dollar('123.000' if case=='same' else '124')]
        if case=='bullish':
            expected=('BTC',Fraction(124,125),['Binance','Bullish'])
    if case in ('euro','cross_disagreement','reciprocal'):
        data['EUR/USD']=prints('EUR/USD','1.10')
        if case=='reciprocal':
            data['EURUSDC']=prints('EURUSDC','1.11')
            expected=('EUR',Fraction(110,111),['Binance','Kraken'])
        else:
            data['USDC-EUR']=[euro()]
            expected=('EUR',Fraction(1001,1000),['Bitvavo','Kraken'])
    if case=='incomplete':
        data['USDC-EUR']=TimeoutError()
    if case=='multiple':
        data['BTC/USD']=prints('BTC/USD','124','125')
    if case in ('disagreement','cross_disagreement','incomplete'):
        expected=None
    if case=='earlier':
        data['USDCUSD']=prints('USDCUSD','0.999')
        expected=(None,Fraction(999,1000),['Binance'])
    row=dict(BUY,paid=None) if case=='no_cost' else BUY
    calls=[]
    for offset in (0,2):
        m.refresh_markets(tmp_path,[row,row],AS_OF+offset,wire(data,calls))
        assert m.read_market(tmp_path,SEC)==expected
    if case=='no_cost':
        assert not calls
        return
    assert ('USDC-EUR' in calls)==(case!='earlier')
    assert ('bull:BTCUSD' in calls)==(case!='earlier')
    assert m.market_pending(tmp_path,SEC)==(case=='incomplete')
    if case in ('cross_disagreement','disagreement'):
        assert m.market_result(tmp_path,SEC)==m._CONFLICT


def test_new_buy_recovers_on_background_sweep_then_reuses_receipts(tmp_path,monkeypatch):
    rows=[]
    def page(**kw):
        assert kw['scope']=='verified'
        return dict(status='LOCAL_EVIDENCE_ONLY',rows=rows,next_cursor=None)
    now=[AS_OF]
    data={**multi(),'USDC-EUR':HTTPError('test',429,'',{'Retry-After':'121'},None),
          'EUR/USD':prints('EUR/USD','1.1')}
    calls=[]
    monkeypatch.setattr(m,'time',type('Clock',(),{'time':lambda:now[0]}))
    monkeypatch.setattr(m,'fetch_url',wire(data,calls))
    def sweep(offset):
        now[0]=AS_OF+offset
        m.PublicCoverage(page,tmp_path).run_once()
    root=tmp_path/m.DIRECTORY
    sweep(0)
    assert calls==[]
    rows.extend([BUY,dict(BUY,paid='0.1')])
    sweep(1)
    sweep(62)
    assert 'USDC-EUR' in calls and not m.read_market(root,SEC)
    calls.clear()
    data['USDC-EUR']=[euro()]
    sweep(130)
    assert not calls
    sweep(184)
    assert calls==['USDC-EUR','EUR/USD']
    assert m.read_market(root,SEC)==('EUR',Fraction(1001,1000),['Bitvavo','Kraken'])
    calls.clear()
    sweep(250)
    assert not calls and not m.market_pending(root,SEC)


def test_doge_only_accepts_the_kraken_asset_alias_with_matching_symbol():
    row = prints('DOGE/USD','0.4')
    fill = row['result']['trades'][0]
    fill['base_asset'] = 'XDG'
    assert m.interpret('Kraken_DOGE', SEC, json.dumps(row).encode()) == Fraction(2,5)
    for field, value in [('base_asset','XBT'),('symbol','BTC/USD'),('quote_asset','USDT')]:
        with pytest.raises(ValueError):
            m.interpret('Kraken_DOGE', SEC, json.dumps(
                {'result':dict(count=1,trades=[{**fill,field:value}])}).encode())
