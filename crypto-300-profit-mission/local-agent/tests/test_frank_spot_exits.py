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


@pytest.mark.parametrize("asset", "ALGO HBAR OP ARB BCH SHIB PENGU INJ SYRUP BIO RED MINA XPL TON TIA ETHFI PROVE RENDER FLOKI ICP PNUT PAXG VET TRUMP ASTER TURBO".split())
@pytest.mark.parametrize("exit_venue", ["Coinbase", "Kraken"])
def test_last_resort_binds_both_books_without_using_live_bid_or_ask(tmp_path, asset, exit_venue):
    pair = asset + ("-USD" if exit_venue == "Coinbase" else "/USD")
    end = prints(pair, "0.09231")
    if exit_venue == "Coinbase":
        end.update(best_bid="0.04311", best_ask="0.04313")
    data = {**multi(), asset+"USDC": prints(asset+"USDC", "0.09232000"), pair: end}
    calls = []
    for delay in (0, 61):
        m.refresh_markets(tmp_path, [BUY, BUY], AS_OF+delay, wire(data, calls))
        assert m.read_market(tmp_path, SEC) == (asset, Fraction(9231, 9232), ["Binance", exit_venue])
        assert not m.market_pending(tmp_path, SEC)
    assert calls.count(asset+"USDC") == calls.count(asset+"-USD") == 1
    assert calls.count(asset+"/USD") == int(exit_venue == "Kraken")


@pytest.mark.parametrize("case", ["bad_second", "unpaid", "ambiguous", "conflict", "incomplete",
                                  "other_second", "same", "prior", "damaged", "full"])
def test_last_resort_recovers_only_complete_unambiguous_seconds(tmp_path, case):
    calls = []
    data = {**multi(), "HBARUSDC": prints("HBARUSDC", "2"), "HBAR-USD": prints("HBAR-USD", "1.998")}
    if case == "prior":
        data["USDCUSD"] = prints("USDCUSD", "0.998")
    if case == "other_second":
        data["HBARUSDC"][0]["T"] -= 1
    if case == "bad_second":
        data["HBAR-USD"]["trades"][0]["time"] = _second(SEC+1)+".000000Z"
    if case == "ambiguous":
        data["HBAR-USD"] = prints("HBAR-USD", "1.998", "1.998000001")
    if case in ("conflict", "same"):
        data["OPUSDC"] = prints("OPUSDC", "1")
        data["OP-USD"] = prints("OP-USD", "0.999" if case == "same" else "0.9990000001")
    if case == "incomplete":
        data["INJUSDC"] = HTTPError("test", 429, "", {"Retry-After": "121"}, None)
    if case == "full":
        data["INJUSDC"] = prints("INJUSDC", *(["3"]*1000))
    row = dict(BUY, paid=None) if case == "unpaid" else BUY
    m.refresh_markets(tmp_path, [row], AS_OF, wire(data, calls))
    if case == "prior":
        assert "HBARUSDC" not in calls and m.read_market(tmp_path, SEC)[1] == Fraction(499, 500)
    elif case == "same":
        assert m.read_market(tmp_path, SEC)[1] == Fraction(999, 1000)
    elif case == "damaged":
        path, = tmp_path.rglob("Coinbase_HBAR-*.capture")
        path.write_bytes(path.read_bytes().replace(b"1.998", b"1.997"))
        assert m.market_pending(tmp_path, SEC) and m.read_market(tmp_path, SEC) is None
        calls.clear()
        m.refresh_markets(tmp_path, [row], AS_OF+60, wire(data, calls))
        assert calls == ["HBAR-USD"] and m.read_market(tmp_path, SEC)[1] == Fraction(999, 1000)
    else:
        assert m.read_market(tmp_path, SEC) is None
        if case == "conflict":
            assert m.market_result(tmp_path, SEC) == m._CONFLICT
        if case == "incomplete":
            assert m.market_pending(tmp_path, SEC)
            calls.clear()
            data.pop("INJUSDC")
            m.refresh_markets(tmp_path, [row], AS_OF+120, wire(data, calls))
            assert not calls
            m.refresh_markets(tmp_path, [row], AS_OF+121, wire(data, calls))
            assert calls == ["INJUSDC"] and m.read_market(tmp_path, SEC)[1] == Fraction(999, 1000)
        if case == "unpaid":
            assert calls == []


@pytest.mark.parametrize("case", ["earlier", "disagree", "partial", "two_prices", "wrong_second", "unpaid"])
def test_extended_usd_paths_are_last_and_never_choose_a_convenient_rate(tmp_path, case):
    data = {**multi(), "TONUSDC": prints("TONUSDC","17"), "TON-USD": prints("TON-USD","17.003")}
    row = BUY
    if case == "earlier":
        data.update(OPUSDC=prints("OPUSDC","2"))
        data["OP-USD"] = prints("OP-USD","1.999")
    elif case == "disagree":
        data["VETUSDC"] = prints("VETUSDC","17")
        data["VET-USD"] = prints("VET-USD","17.003000001")
    elif case == "partial":
        data["FLOKIUSDC"] = HTTPError("test",429,"",{"Retry-After":"144"},None)
    elif case == "two_prices":
        data["TON-USD"] = prints("TON-USD","17.003","17.004")
    elif case == "wrong_second":
        data["TONUSDC"][0]["T"] = (SEC+1)*1000
    else:
        row = dict(BUY,paid=None)
    calls=[]
    m.refresh_markets(tmp_path, [row,row], AS_OF, wire(data,calls))
    result=m.read_market(tmp_path,SEC)
    if case == "earlier":
        assert result == ("OP",Fraction(1999,2000),["Binance","Coinbase"]) and "TONUSDC" not in calls
        return
    assert result is None
    if case == "disagree":
        assert m.market_result(tmp_path,SEC)==m._CONFLICT
    if case == "partial":
        assert m.market_pending(tmp_path,SEC)
        data.pop("FLOKIUSDC")
        retry=[]
        m.refresh_markets(tmp_path,[row],AS_OF+143,wire(data,retry))
        assert not retry
        m.refresh_markets(tmp_path,[row],AS_OF+144,wire(data,retry))
        assert set(retry)==set(missing for missing in [s+"USDC" for s in m.EXTENDED_USD_ASSETS]
                               if missing not in calls or missing=="FLOKIUSDC")
        assert m.read_market(tmp_path,SEC)[1]==Fraction(17003,17000)
    if case=="unpaid":
        assert not calls
