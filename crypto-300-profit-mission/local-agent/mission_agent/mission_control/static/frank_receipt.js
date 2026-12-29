// Keep ledger precision available without lengthening the trade columns.
function frankTradeReceipt(item,sold,split) {
  const lines=[];
  const line=(label,value,unit)=>{
    if (typeof value!=='string' || !/^\d+(?:\.\d+)?$/.test(value)) return;
    const long=value.length+unit.length>22;
    const copy=long ? copyButton(value,'复制数值') : '';
    const focus=long ? ' tabindex="0" title="可横向滚动查看完整数值"' : '';
    lines.push('<div><dt>'+label+copy+'</dt><dd'+focus+'>'+esc(value)+' '+esc(unit)+'</dd></div>');
  };
  const route=frankRoutePayment(item,true,x=>x);
  if (!route && ['USDC','USDT','SOL'].includes(item.currency)) {
    const swap=item.swap_amounts;
    if (swap?.route_inflow && swap.route_outflow) {
      line('路由内转入',swap.route_inflow,item.currency);
      line('路由内转出',swap.route_outflow,item.currency);
    }
    line(sold?'兑换收':'兑换付',sold?item.received:item.paid,item.currency);
    if (split) {
      line('另转出',item.swap_amounts.other_outflow,item.currency);
      line(sold?'钱包净收':'钱包净付',item.swap_amounts.wallet_amount,item.currency);
    }
  }
  line(sold?'卖出数量':'到账数量',item.quantity,'枚');
  const hint=!route && !sold && frankConversionHint(item);
  const estimated=hint && buyUsd(item.estimated_spent_usd)!=='—' && buyUsd(item.spent_usd)==='—';
  if (!route && !sold) {
    line(estimated?'同秒折算':'美元花费',estimated?item.estimated_spent_usd:item.spent_usd,'USD');
    line('买入单价',estimated?item.estimated_entry_price_usd:item.entry_price_usd,'USD/枚');
  }
  return lines.length || route ? '<details class="trade-raw"><summary>原值</summary>'+
    (estimated ? '<p>'+esc(hint)+'</p>' : '')+route+'<dl>'+lines.join('')+'</dl></details>' : '';
}

globalThis.frankTradeReceipt = frankTradeReceipt;
