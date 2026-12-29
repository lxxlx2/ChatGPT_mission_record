import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const app = readFileSync(new URL('../mission_agent/mission_control/static/app.js',import.meta.url),'utf8');
const context = vm.createContext({});
for (const [start,end] of [
  ['function decimalDisplay','const short'],
  ['function marketMoney','function authorityText'],
  ['function frankD2Decimal','function clusterShowRecovery'],
]) {
  const from = app.indexOf(start);
  const to = app.indexOf(end,from);
  assert.ok(from >= 0 && to > from);
  vm.runInContext(app.slice(from,to),context);
}

test('market aggregates choose a compact unit and round to two significant fractional digits',()=>{
  const cases = [
    ['100640.046','$100.64K'],
    ['1200000','$1.2M'],
    ['1.23456e9','$1.23B'],
    ['1000000000000.01','$1T'],
    ['0001000.002333','$1K'],
    ['999999.999','$1M'],
    ['100639.99999999999999','$100.64K'],
    ['100644.99999999999999','$100.64K'],
    ['100645.00000000000000','$100.65K'],
    ['999.002333','$999.0023'],
    ['0','$0'],
    [null,'—'],
    [' -1','—'],
  ];
  for (const [value,expected] of cases) assert.equal(context.marketMoney(value),expected);
});

test('市值 prefers sourced market cap and leaves FDV-only data blank',()=>{
  const {clusterMarketCap} = context;
  assert.equal(clusterMarketCap({market_cap_usd:'100640',fdv_usd:'1200000'}),'$100.64K');
  assert.equal(clusterMarketCap({fdv_usd:'1200000'},{market_cap_usd:'3456'}),'$3.46K');
  assert.equal(clusterMarketCap({market_cap_usd:'0',fdv_usd:'1200000'}),'—');
  assert.equal(clusterMarketCap({},{fdv_usd:'12345678'}),'—');
  assert.equal(clusterMarketCap({market_cap_usd:'Infinity',fdv_usd:'-1'}),'—');
});

test('prices, percentages, and token quantities preserve magnitude and source precision',()=>{
  assert.equal(context.formatUnitPrice('0.000000012345',{prefix:'$'}),'$0.000000012');
  assert.equal(context.pctText('1000.002333'),'1,000.0023%');
  assert.equal(context.pctText('-0.00098765'),'-0.00099%');
  assert.equal(context.pctText('1.344999999999999999'),'1.34%');
  assert.equal(context.pctText('1.345000000000000000'),'1.35%');
  assert.equal(context.pctText('0'),'0%');
  assert.equal(context.pctText('0','—',true),'0%');
  assert.equal(context.pctText('0.00004631','—',true),'+0.000046%');
  assert.equal(context.formatTokenQuantity('1',255),'0.'+'0'.repeat(254)+'1');
  assert.equal(context.formatTokenQuantity('1',256),'未知');
  assert.equal(context.pctText('UNRESOLVED','—'),'—');
  assert.equal(context.formatTokenQuantity('9007199254740993002333',6),'9,007,199,254,740,993.0023');
  assert.equal(context.formatTokenQuantity('42800',9),'0.000043');
  assert.equal(context.formatTokenQuantity('0',9),'0');
  assert.equal(context.formatTokenQuantity('1',19),'0.0000000000000000001');
  assert.equal(context.formatTokenQuantity(null,9),'未知');
});
