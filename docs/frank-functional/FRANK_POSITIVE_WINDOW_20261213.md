# Frank 主动买入样本和美元复核 · 2026-12-13

本机 8766 从 [869852733](https://github.com/lxxlx2/ChatGPT_mission_record/commit/86985273397ce046813f0dc5428e1aff61cbf292) 更新到 [88bb7dd59](https://github.com/lxxlx2/ChatGPT_mission_record/commit/88bb7dd59fc261229f6db87b116eb82f6de81daf)。本次分支基线为 [cc018aaa9](https://github.com/lxxlx2/ChatGPT_mission_record/commit/cc018aaa9e8e88f1a9340dd09c496d21944cfed3)。[上轮 120 笔参考窗口](FRANK_BUY_COVERAGE_20261213.md)没有应入列的买入。这次用另一段连续四天的保存原件检验正例。

## 独立识别与实际页面

曼谷时间 12 月 9 日至 12 日，按自然日选取 158、48、96、78 笔记录。先按时间和钱包选取全部签名，独立解析原始报文，未按既有分类、买入表或页面做预筛。检查相邻记录、保存目录与账本的签名对应、原始摘要、槽位、区块时间、签名人、代币账户所有者、余额和内外层指令。逐组核对中间币、兑换净额和另行转出，再用独立读取的完整 Mint 资格证据判定是否应入列。先固定预期文件及其摘要，随后比对交易表和浏览器。未对外重查历史 CA。

| 项目 | 结果 |
|---|---|
| 380 笔原件 | 5 买、4 卖、2 失败、231 代币转入、66 SOL 转入、68 代开空账户、3 笔纯 USDC 收付、1 笔无余额变化 |
| 账本 | 5 笔买入、4 笔卖出均在。旧分类中 4 笔待核分别为 2 笔 USDC 转入、1 笔 USDC 转出和 1 笔余额不变 |
| 已核实 Meme 的买入 | 2 笔均应显示，均在页面。漏行、多行、重复和字段不符均为 0 |
| 买入已证实、Meme 分类未证实 | 3 笔来源无记录，保留待核，当前规则下均未入列。未将其归为已确认的非 Meme |

独立原件回放结果两次一致，10 项篡改反例均被拒绝。[页面核对脚本](../../crypto-300-profit-mission/local-agent/scripts/audit_frank_buy_page.py)对本次单买入腿、USDC 付款样本核验全窗口数量、正例、翻页结束、页面行和 API 身份，再双向比较签名、Mint、时间、数量、兑换额、额外转出和钱包净额。删行、重复、替换代币、缺页、仅负例等会被拒绝或报差异。输入原件、分类凭证、预期和页面快照仅存本机。

这段证据可以检验已保存记录的独立识别和入列。原件与账本均来自本机，无法衡量采集前的链上漏失。两笔符合资格的交易都有页面正例，样本不足以推断其他时间段。分类凭证时间不代表首次页面显示时间。

## 31 个待补价成交秒

| 免费来源 | 已核对秒数 | 有可用同秒价格 | 核验方式 |
|---|---:|---:|---|
| [Binance.US](https://github.com/binance-us/binance-us-api-docs/blob/master/rest-api.md#compressedaggregate-trades-list) | 31 | 0 | USDCUSD 毫秒起止范围，聚合成交 |
| [Bitfinex](https://docs.bitfinex.com/reference/rest-public-trades) | 31 | 0 | 先核代码映射，再按 tUDCUSD 的毫秒范围查逐笔 |
| [Gemini](https://developer.gemini.com/trading/rest-api/market-data/list-trades) | 31 | 0 | 请求起点设在前一毫秒，逐笔按 timestampms 筛选。响应中的其他秒不采用 |
| [CEX.IO](https://trade.cex.io/docs/) | 31 | 0 | USDC-USD 指定 fromDateISO 与 toDateISO，限流退避后续查 |
| [Bullish](https://docs.exchange.bullish.com/rest/api/get-historical-market-trades/index.html) | 31 | 0 | 历史接口无匹配，当前市场配置显示现货未启用，不能据此认定历史市场无成交 |

五个来源共 155 组核对，没有得到能补入的同秒 USDC/USD 成交。原有 5 笔同秒美元估算保持不变，另外 31 笔美元金额、单价均空。不使用邻近时间、现价、稳定币面值或 USDC/USDT 替代。

本机补价读取新增 Binance.US 和 Bitfinex 已保存回执。两者有明确币对和毫秒双边界，均逐条核对请求与内容摘要。只补主来源已证实为空的秒，价格冲突、同秒多价、窗口饱和或损坏均不补数字。已核验并存入两家 62 份空回执。其他三家仅作本次独立对照。此次没有增加页面自动请求的来源。

## 验收与部署

- 本机 78 项针对性测试通过。全量 Python 通过 3,792 项，另 1 项本地 HTTP 浏览器测试单跑通过。统一验收的子集通过 3,205 项 Python、268 项 Node、3 组隔离浏览器和 168 笔保存的钱包交易。各组有重合，不相加。[GitHub 离线工作流](https://github.com/lxxlx2/ChatGPT_mission_record/actions/runs/49059919106)通过。
- 统一脚本仍保留原 120 笔独立参考、整体 PARTIAL 和退出码 2。新增 380 笔本机原件另行核验。没有新的外部全量签名清单、真实收件或实时 CA 时延证据。
- 安装前后均通过隔离 Chrome 对实际 8766 的核验。全量两页共 36 笔，8 枚币同币明细 57 条。核对 320、390、1360 宽度，无页面错误，浏览器未触发 CA 和外部请求。33 份报告、25 个检查点、36 笔买入保留。Scanner 进程和 RPC 配置未变，未发测试邮件，未更新远程服务器。
