# Frank 买入、通知与查询联动回归

2026-11-25（Asia/Bangkok）。分支 `codex/frank-rebuild-spec-20261122`，比较基线 `42d5911a663c8d8219751abbf14e237f49e08101`。以下各轮以各自记录的固定源码为验收版本。当前口径见文末的[本机验收范围校正](#本机验收范围校正)。

| 反查编号 | 本次验证 | 还需实际验收 |
| --- | --- | --- |
| S01、S05–S07 | 默认页只读买入事实，按账本身份和筛选条件翻页。更换账本或资格变更会使旧游标失效，追加数据不会移入已打开的分页。金额以有效数字呈现，原始对价和时间可回查。Chrome 已核对界面和进入 CA 查询的动作。 | 用真实钱包与已同步的独立区间核对展示覆盖和追赶水位。 |
| S02–S04、S09–S10 | 同一准入判断用于候选 Scanner、Gmail 和本地提醒。以原始签名事件和完整 Mint 核实触发买入。合成交易分别走已核实 Meme、被误标 Meme 的 Backpack Mint 和未知 Mint。核对锁定的策略、出站队列、模拟发送和回执，未决发送只读回执。 | 复杂、多腿或委托买入仍需原件证明及补齐解析。真实钱包的漏报、误报、追平和送达缺独立样本。 |
| S08 | 在对账反例中，独立标签认为某笔应排除，但 Scanner 只掌握一次未定类别的买入。新版归为 `UNRESOLVED`，已核实排除的 BP 与这笔记录分开计。 | 独立标签的原件和账本仍需固定到同一真实区间。 |
| C04、C11 | K 线按报告、币、池和周期读取，向前翻页只读 K 线，保留已显示成交。页面能回到较新一页。来源返回空页时保留当前页和相应状态。冲突或不可解析的非空成交页不能覆盖同池有效缓存。 | 已有公开逐笔来源的 24 小时、300 笔边界依旧适用。需新 CA 的同池、同时段实源对照、流量与延迟数据。 |
| C01–C03、C12 | 既有中文首屏、认领分列、报价侧识别和原报告入口纳入 Node 回归。同一 Chrome 会话的两个不同合成 Mint 通过 A→B→A 切换且未提交新查询。 | 中文叙事须继续用不同真实情形核验来源、引用和认领。 |
| C05–C10、F05–F08 | 本轮证据覆盖买入、通知准入及分池行情继续读取。 | 独立同槽持有人及池全集、开盘买家和钱包深查的真实证据覆盖，服务器复原及多人物隔离仍按原反查要求验收。运行切换维持 NO_GO。 |

## 来源和发布依赖

- Dashboard 可从控制目录的 `frank-buy-qualifications.json` 读取。部署时给 Dashboard、Scanner 和独立 Gmail 进程配置同一个来源文件，使用绝对路径的 `FRANK_BUY_QUALIFICATIONS_PATH`。两个命令行服务也可显式给出 `--buy-qualifications`。文件不存在或无法采信时，新买入无法通过通知准入。现有签名原件、采集和游标仍可核对。
- 本机控制目录未找到该资格文件。资格数据需要来自可核查的真实 Mint 记录。合成记录仅用于隔离测试。缺乏同范围独立钱包快照，仍无法计算真实漏报率。
- 某个旧 BP 真实误报已有历史证据，见 [11 月 24 日回归](FRANK_REBUILD_CA_OVERVIEW_20261124.md#mac-chrome-隔离验收与-scanner-旧证据)。本次复核候选代码的拦截和队列恢复，无真实投递回执。新候选通知使用买入名称、时间、数量、实际支付和交易链接，历史内容仍可通过原回执核对。本地 Dashboard 的 8766 安装版本和 Scanner 服务均未切换。

## 复现

从本提交的 `crypto-300-profit-mission/local-agent` 运行。Chrome 用例使用本机 Chrome 和已安装的 Playwright，默认加载 Chrome 的常规安装路径。可按需设置 `FRANK_CHROME` 和 `FRANK_PLAYWRIGHT_MODULE`。

```sh
python -B -m pytest -q -p no:cacheprovider \
  tests/test_frank_rebuild_delivery.py tests/test_frank_rebuild_buys.py \
  tests/test_frank_gmail_delivery.py tests/test_frank_gmail_health.py \
  tests/test_frank_gmail_template_upgrade.py tests/test_frank_v1.py \
  tests/test_frank_configured_rpc.py tests/test_frank_local_signals.py \
  tests/test_frank_ca_market_series.py tests/test_frank_ca_scoped_analyzer.py \
  tests/test_meme_narrative_story.py
node --test tests/*_ui.mjs tests/test_frank_ca_get_resume.mjs tests/test_frank_ca_report_render.mjs
node tests/test_frank_rebuild_browser.cjs
```

Python 专项 224 通过，备用 Chromium 用例跳过。Node 257 通过。Mac Chrome 158.0.8127.38 单独运行浏览器脚本通过。两个合成 CA 共触发三次行情 GET，由测试脚本直接返回数据。外部请求、POST、页面异常和监听端口均为 0。

## Mac 本地证据重建

产品代码固定为 `1b9e2c05a973fcf0a621fa53cfc7fe882874fa50`。检索 Mac 的 Frank 验收目录、运行控制目录及可见 Git 分支历史，找到了旧的单代币账户归档、单页和派生转账审计。在检查范围内未找到来源可核的 Meme 正资格，或与当前 Scanner 槽位窗口匹配的完整独立逐笔参考。[旧单账户采集](https://github.com/lxxlx2/ChatGPT_mission_record/commit/3937b125d0dc358419ac73145053bc13012972f7)与[历史回放](https://github.com/lxxlx2/ChatGPT_mission_record/commit/9b101aac1cccda952366a587fa666978ab1a25ce)可用作定点反例。

- 从 Mac 正在运行的 Scanner 账本按 SQLite 只读模式创建独立备份，完整性校验通过。冻结文件只留本机，校验时哈希一致。此快照含 10,895 条已索引签名，125 条本地买入候选涉及 51 个 Mint。候选口径包含有待核对资格的买入。
- 按现有 Scanner 规则解码原件、复算交易哈希并绑定签名、槽位和时间，对快照内 6 笔 Backpack 买入逐笔复算。6 笔可核原件都与快照匹配，6 笔在故意模拟错误 Meme 资格时仍被拒绝。测试仅涉及准入。私有试验资格文件记录官方来源明确的 BP 排除，余下 50 个 Mint 保留为待核。当前控制目录和运行服务未使用该试验文件。
- 锁定一个有多个买入 Mint 的已落库窗口供后续逐笔对账。本地账本在该窗口有 95 条索引、3 条买入候选、2 个 Mint。窗口边界取自同一只读备份，独立侧须覆盖整个槽位区间并提供完整性证据后才能将它用于漏报率。私有文件固定了请求边界和快照摘要，独立参考状态仍是 `NOT_CAPTURED`。

实际执行 `python -B -m pytest -q -p no:cacheprovider tests/test_frank_rebuild_buys.py tests/test_frank_rebuild_delivery.py tests/test_frank_scanner_reconciliation.py -k 'not dashboard_endpoint and not browser'`，36 通过，2 筛除。独立对账和真实渠道验收仍待实际原件，运行切换保持 NO_GO。

### GMGN 钱包活动对照

在 Mac Chrome 打开同一钱包的 GMGN「活动」，通过页面类型筛选保留买卖。待对账窗口所见 9 行买卖对应 4 个唯一 Solana 交易签名，其中 3 笔买入、1 笔卖出。4 笔均能与冻结账本按完整签名匹配，并用本机归档重新绑定槽位、时间、哈希及钱包经济方向。窗口内本地记录的 3 个买入签名均出现于本次 GMGN 对照。GMGN 对同一签名有重复行和多资产行，不能用行数计算买入笔数。

这一结果覆盖本次实际读到的 GMGN 买卖。页面未提供完整槽位区间及总体覆盖凭据，95 条本地索引的独立验收仍未完成。代币是否属于 Meme 另看完整 Mint 的项目出处。公开记录使用汇总数据，逐笔签名和交易哈希留在 Mac。

## 2026-11-26 确认币种并恢复旧账本买入

本段以 `eb8c0f82c85004a822a356949cbfd3470e392923` 为比较基线。锁定窗口的 ANSEM 和 NIO 均按完整 Solana Mint 核对：The Black Bull 的发行页和 CoinMarketCap 的 Meme 分类指向同一地址。NIO 的 Pump 创建者资料说明源自在社交平台传播的图片和视频，Solscan 对同一地址标为 Meme。用这些证据制作的资格文件供隔离回放。 [ANSEM 发行页](https://pump.fun/coin/9cRCn9rGT8V2imeM2BaKs13yhMEais3ruM3rPvTGpump) · [CoinMarketCap](https://coinmarketcap.com/currencies/the-black-bull/) · [NIO 创建者资料](https://pump.fun/coin/7SL2VnfYsChvog5oQY9Nmtqu1wceaMiQzWoqoLQpump) · [Solscan 同 Mint](https://solscan.io/token/7SL2VnfYsChvog5oQY9Nmtqu1wceaMiQzWoqoLQpump)

旧账本的 3 笔真实买入缺少现版路由字段。加入来源已核实的资格后，基线买入页仍显示 0 笔。候选版本在旧记录有签署买入证据时从可信本机归档只读复算，核对原件哈希、签名、钱包、槽位、时间和同一 Mint，再按买入准入校验。窗口内由 0 笔恢复为 3 笔，其中 2 笔有可核支付金额。1 笔 ANSEM 的多跳原件能核实最终买入数量，支付金额仍未核实，页面省略该字段。该展示规则仅用于买入页。邮件和本地提醒继续使用原支付证明条件。

Solscan Chrome 的钱包原始交易表可以打开，时间列提供 UTC 自定义日期。浏览器操作未取得覆盖完整窗口的分页结果，当前的独立证据仍是此前 GMGN 对上的 3 笔买入和 1 笔卖出。原始证据、资格文件和备份留在 Mac 隔离目录，8766 切换仍待全范围验收。 [Solscan 原始历史说明](https://info.solscan.io/solscan-supports-full-historical-data-search/)

专项回归 `python -B -m pytest -q -p no:cacheprovider tests/test_frank_rebuild_buys.py tests/test_frank_rebuild_delivery.py tests/test_frank_scanner_reconciliation.py tests/test_frank_archived_wallet_facts.py` 为 60 通过、1 项备用浏览器测试跳过。Node 界面回归 257 通过。Mac Chrome 158 使用由 `DashboardState` 从冻结备份读出的 3 笔结果进行隔离回放，验证 2 笔显示原币支付、1 笔只显示数量，以及按完整 Mint 筛选。测试未监听端口，也无外部请求、POST 或页内异常。冻结账本哈希保持一致。

## 2026-11-26 全量原件复算与分类型查询

比较基线 `7d8fb155397155fb79141fbdc91999c479377deb`。按冻结账本的全部记录复算和对照结果使用以下口径。

| 项目 | 结果 |
| --- | --- |
| 买入原件和钱包流水 | 冻结的 10,895 条索引全部与本机归档核对签名、钱包、槽位、时间和标准化交易哈希。复算的 125 笔买入与索引逐笔一致，覆盖 51 个 Mint。另复算出 119 笔卖出、5,688 项普通转账、4,119 项创建代币账户、313 笔失败及 531 项未定。该比对覆盖账本已有记录。 |
| 真实资格与隔离分页 | 6 个 Mint 有公开来源支持 Meme 资格，2 个有明确排除依据，另有 43 个仍待核。真实资格文件在隔离账本上显示 34 笔，26 笔有直付证据；余 8 笔仅显示取得数量。分页压力场景暂按其余 43 个为合格并保留已知排除，Chrome 读完 49 个 Mint 的 117 笔、4 页，无重复缺页，并测了 3 个完整 Mint 筛选。 |
| 45 个不同 CA 的行情 | 排除可查验收归档已有的 CA 和此前已核实样本，使用已有 DexScreener 免费 GET 两批取回行情，42 个有基础侧主池、3 个无可用基础侧交易对。主池来源标记覆盖 PumpSwap 29、Raydium 7、Meteora 5、Orca 1。Mac Chrome 用冻结的原始行情和模拟已核 Mint 状态走 45 个报告回读，42 个有价、3 个不可用，无串币、页面异常或外部请求。链上持仓和合约状态未通过此行情回放验收。 [DexScreener 公开接口](https://docs.dexscreener.com/api/reference) |
| 迁移预检 | 在真实冻结备份跑现有 `check_snapshot`，数据库完整性、Frank 游标与模型版本衔接通过，备份哈希一致。目标服务器安装及运行切换未验收。 |

新核实的公开类别涵盖社区币、同名不同 CA 和明确的协议代币。示例可按原始发行资料核对。 [JEANPHIL 发行](https://pump.fun/coin/GTBxUiw6wJdmmkCGZgRHLyYxqu1vG4KtRpeox6yDpump) · [DCTY 合约](https://solscan.io/token/9hjBLBrc7WZW2H8UQvBAvG5WiTZotXUv2Bdcn4f4pump) · [另一个 Dacity 合约](https://solscan.io/token/nxPqZ4F7ux8Vph5NFu25rEP6Kx9Gr1U6Fmj36Rjpump) · [Metaplex 官方白皮书](https://whitepaper.metaplex.foundation/whitepaper.pdf#page=14)

跨协议离线回归后修正两处错误。Token-2022 二进制持仓核对会将截断扩展、零填充后的非零数据、重复或未知扩展类型保留为未核实，旧报告缺新校验字段时保留数据与来源，撤下由旧二进制证明生成的精确比例。Pump.fun 发行读取只有在收到明确带槽位的空账户或已核对的账户归属时才说明该槽位的状态，残缺响应保留为不可用。 [Token-2022 上游扩展定义](https://github.com/solana-program/token-2022/blob/main/interface/src/extension/mod.rs)

独立钱包参考的公开 GET 仍未补齐。Solscan 增强交易入口返回 HTTP 401，SolanaFM 返回 HTTP 403。待补范围仍包括同钱包完整交易分母、独立同槽持有人和池、复杂协议真实样本及端到端通知覆盖。运行切换保持 NO_GO。 [Solscan 增强交易入口](https://pro-api.solscan.io/pro-api-docs/v2.0/playground/v2-account-transactions-enhanced) · [SolanaFM 钱包交易说明](https://docs.solana.fm/reference/get_account_transactions)

复现命令为 `python -B -m pytest -q -p no:cacheprovider tests/test_meme_holder_binary.py tests/test_meme_launch_origin.py` 和 `node --test tests/*_ui.mjs tests/test_frank_ca_get_resume.mjs tests/test_frank_ca_report_render.mjs`，分别通过 56 和 259 项。全量 `pytest -q -p no:cacheprovider --tb=no tests` 在拦截外部网络的进程内完成，2,973 通过，1 项备用 Chromium 测试跳过。Mac Chrome 的 45 个市场卡和 117 笔买入分页验收单独执行，证据范围见上表。

## 2026-11-26 研究台界面重做

以 `744498c801a58913228c2dbcc513524f913bb9db` 为基线，完成反查 UI01–UI05 对应的页面和查询分流。操作审计保留旧地址，从主导航移除。普通 CA 摘要只读身份、行情、叙事及轻量持有人样本，样本不用来计算或展示全局 Top10。选定交易池后自动读取 K 线和近期成交；切池和周期仅重读相应市场数据。首次读取全 Mint、开盘和独立来源在完整尽调。现有单任务队列中，已开始的完整尽调仍可能占用队列。

买入页面不显示原币和数量。可选美元证据文件位于 Dashboard 控制目录的 `frank-buy-usd-evidence.json`。其版本为 `1`，记录键为钱包、交易签名、槽位、区块时间、交易原件哈希、目标 Mint 和支付币。证据同时记录来源、原件哈希和成交时点，并提供已核实美元花费或该时点的支付币美元折算价，二者填其一。美元花费和单价保持十进制原精度，页面才舍入。现有冻结账本的 125 笔候选主动买入都没有存入成交时点的美元字段，运行目录尚未导入这份外部证据。历史记录的两列对缺失数据留空，仍可进入原交易。

本轮离线 Python 全量 2,992 通过、1 项备用 Chromium 测试跳过。Node 界面与查询恢复 259 通过。Mac Chrome 158.0.8127.38 用两个合成 CA 走通默认 K 线、切池和周期、历史翻页、CA 切换、无美元证据、键盘焦点和 320／390 px 布局。1440／390／320 px 的独立预览复核同时检查关键控件对比度（5.13:1 以上）。两次浏览器验证都使用模拟响应，无真实外部请求、POST 或页面异常。真实美元原件和实时 CA 验收保持待完成，原 8766 运行切换保持 NO_GO。

## 2026-11-26 审核交接与隔离 HTTP 验收

基线 `737348a0fd272fdd8ecc25fa7abd63a1af62b46f`。将核实后的缺口和验收准则写入[技术方案第 6 节](FRANK_REBUILD_DESIGN_20261122.md#6-11-月-26-日审核后的实施顺序)及[审核反查表](FRANK_REBUILD_REQUIREMENTS_20261122.md#11-月-26-日审核反查)。报价侧反例使用两个绑定同一目标 Mint 的池，第一池失败、第二池有价，基线未访问第二池。当前概览单工作器、资格依赖与报价来源分别按源码核对。实链数据和生产切换门禁仍待完成。

更新并启用此前默认跳过的 `test_browser_default_entry_filters_and_prefills_ca`。Mac Chrome 通过真正的本地 Dashboard HTTP 服务读取隔离 SQLite 与合成美元证据，验证 USD 两列、BP 筛选、进入 CA 及钱包账本哈希不变。只放行隔离服务的预期 GET，运行结束关闭临时服务。测试使用合成交易与价格证据。

实际命令从 `crypto-300-profit-mission/local-agent` 执行。**140 通过，包含上述 Chrome 用例**。

```zsh
FRANK_TEST_CHROMIUM="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  uv run --isolated --offline --no-project --with pytest==8.3.5 --with playwright \
  python -B -m pytest -q -p no:cacheprovider \
  tests/test_frank_rebuild_buys.py tests/test_frank_rebuild_delivery.py \
  tests/test_frank_v1.py tests/test_frank_scanner_source_integrity.py \
  tests/test_frank_ca_market_series.py tests/test_frank_ca_scoped_analyzer.py \
  tests/test_frank_ca_launch_flow.py
```

## 2026-11-27 独立流水与真实美元报价

买入页和报价接入在集成分支固定源码 `ba44d31b96d8253056490a94e78ef77436095670` 上验证。对照的冻结账本 SHA-256 为 `c5353d07d6640a4f31845a5592c4104462006def1da953c00f26ad67cb607f71`。本节补充已有历史窗口的实证。新证据仅写入隔离暂存目录。

### S08 钱包签名覆盖

Mac Chrome 使用 Solscan 的 Transactions 页，筛选 UTC 2026-11-24 00:00:00 至 23:59:59。保留垃圾及失败交易，关闭额外 Token Account 展开。公开页面以 40 条每页返回 40、40、15 条，最后一页禁用下一页。首尾交易分别核实为 finalized，槽位 `473138616` 至 `473522449`，对应 UTC 00:10:48 至 23:06:10。 [Solscan 原始交易时间过滤](https://info.solscan.io/solscan-supports-full-historical-data-search/)

对两边完整签名按 ASCII 排序并用换行连接，无末尾换行，摘要均为 `4320c00a988d3fc6a3e0e7300b28f23dd18c0ee28841b9e840e1bf3362eb135d`。Solscan 95 个唯一签名与冻结账本 95 条索引完全相同。本机检测证据用账本内的 `signature_detections` 按钱包和签名连接，95 笔的槽位及区块时间也与索引相符，时钟数据齐全。

| 实证范围 | 样本数 | P50 | P95 |
| --- | ---: | ---: | ---: |
| 区块时间到本机首次检测 | 95 | 16.120 秒 | 31.420 秒 |
| 区块时间到本机入库 | 95 | 16.303 秒 | 31.610 秒 |

结论为该日公开源可见的 95 笔中漏入库 0，额外索引 0。本机时钟统计覆盖全部 95 笔。模型策略和收件端尚待独立证据。

同一 UTC 日的 Solscan Activities 页显示 7 笔 Swap。逐笔打开 Raw，展开交易签名数量对应的签署账户，核对完整 `signer` 标志。5 笔由 Frank 签署，均已入库。这 5 笔包括 3 笔已核实 Meme 买入、1 笔已核实 Meme 卖出、1 笔 WSOL 与 USDC 兑换。2 笔 PNP 活动由第三方签署。其中 1 笔在原始流水内并被本机识别为被动转入，另 1 笔仅由 Activities 索引到所属代币账户，本机直接签名窗口未收录。已入库 6 笔的本机交易原件按槽位、时间、签名和哈希复算，3 笔 Meme 买入、卖出与被动分类一致。报价资产兑换保留为待核，买入准入未通过。活动页所有可见候选中未发现遗漏的主动 Meme 买入，协议的全覆盖仍待证据。 [Solscan 交易详情字段说明](https://info.solscan.io/solscan-transaction-details/)

同样的排序和拼接规则下，Solscan 可见的 5 个由 Frank 签署的活动签名摘要为 `529dd1612452a3b47928d5b7833307a4b6b245e01da027ff2bd93f9d230e04d1`。与冻结窗口相交的 6 个活动签名摘要为 `b8db05fcc1d429a1e547c1bd40741bb22277dfe8039a88d128d403a1ccffb710`。两组摘要均从各自来源算出并逐组匹配。

### S07 成交秒 USD

以冻结账本内有原币支付证据的 26 笔为分母，使用已有 Kraken 公开 Spot PostTrade 获取 26 个不同的 USDC/USD 精确秒响应。26 次 GET 均为 HTTP 200，3 个成交秒有价格一致的成交观察，23 个该秒无成交。请求只传支付币种和对应 UTC 秒。原始响应和抓取清单在私有暂存区，清单 SHA-256 为 `6f16aa289358af0f53b6313dc012c052bc778427bbe5f07465b94a12663c5b07`。 [Kraken PostTrade 公开接口](https://docs.kraken.com/api/docs/rest-api/get-post-trade)

用新版本既有离线命令 `python -B -m scripts.frank_build_usd_evidence` 打包 3 份已核验原件。版本 2 的暂存文件权限为 `0600`，SHA-256 为 `2f11470b6bba568bcf422da6d64266426688d2329cb3e93e6f8db6aa2b6f8973`。用原币实付乘该秒汇率并除以代币数量，对三个结果分别复算。隔离 Mac Chrome 158 通过实际本机 HTTP 读取两页共 34 笔，看到 2 个 Mint 的 3 笔各显示两项 `≈$` 估算。31 笔缺估算，精确美元实付仍为 0 笔。页面无异常，隔离 Dashboard 无外部请求，冻结备份哈希一致。 [现有打包规范](../../crypto-300-profit-mission/local-agent/docs/FRANK_BUY_USD_EVIDENCE.md)

### C09 归档持有人与池

在 `dfa32dcb666abb8b3efff49af659c1643417d8e4` 上，从 3 枚不同 Mint 的 5 份已完成报告逐条反查已保存的主源和第二来源原始响应。用 DONE 标记核对报告哈希。检查点仅使用 finalized `getMultipleAccounts` 的成功 `jsonParsed` 响应，第二来源匹配最近未配对、顺序相同的主源地址批次。重算原始响应 SHA-256、目标 Mint、账户身份、所有者和原始余额。112,980 次地址观测中 112,977 次匹配，3 次缺失均发生在两边槽位不同的批次。实际同槽部分为 1,318 批的 13,180 次观测，覆盖 12,653 个唯一 Mint 与代币账户组合，全部匹配。各批次的槽位不同，3 次独立全 Mint 枚举仍收到 HTTP 403。

3 枚 Mint 的 PumpSwap 池原件都能重算绑定的池、两侧金库和余额。池观察分别比各自首批持有人快照晚 276、96、182 个槽位，完整同槽池与持有人证明仍待取证。六份池读取散列组合的 SHA-256 为 `db51d3f96a5fe8274873e2e3aa5e4dbec21d12e29a838dc12bbf1773f660c0f4`。

### 最新源码的回归

在 `crypto-300-profit-mission/local-agent` 执行以下测试，第一组 66 项通过、1 项 Chrome 个案筛除，另以真实数据运行隔离浏览器。第二组 48 项通过，涵盖执行器和来源预算。Node 定向回归 210 项通过。实际 Mac Chrome 并行夹具也通过，完整任务执行时另一 CA 的摘要和钱包明细完成，显式刷新遇到限流后保留旧观察，读取报告绑定正确。

```zsh
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -q -p no:cacheprovider \
  tests/test_frank_historical_usd_tick.py tests/test_frank_build_usd_evidence.py tests/test_frank_rebuild_buys.py \
  tests/test_frank_rebuild_delivery.py tests/test_frank_historical_holder_compare.py tests/test_frank_staged_person_scope.py \
  tests/test_frank_ca_series_single_flight.py tests/test_frank_shared_provider_pacing.py tests/test_frank_dex_market_pacing.py \
  -k 'not browser_default_entry'
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -q -p no:cacheprovider \
  tests/test_frank_parallel_ca_scopes.py tests/test_frank_ca_market_series.py tests/test_frank_ca_job_rpc_budget.py \
  tests/test_frank_ca_scoped_analyzer.py
node --test --test-reporter=tap tests/test_frank_ca_report_render.mjs tests/test_frank_ca_get_resume.mjs
node tests/test_frank_parallel_ca_browser.cjs
```

Chrome 入口使用本机已安装的 Node Playwright，可通过 `FRANK_PLAYWRIGHT_MODULE` 指定。它使用随机回环测试端口，数据来自隔离夹具。USD 实证的浏览器另用上述冻结账本和真实报价暂存文件。

### 仍待生产验收的范围

买入估算和指定 UTC 日的签名入库覆盖已有实证。新 CA 行情样本选取时，已有 DexScreener 的公开 profiles 入口实际返回一次 HTTP 403，未重试该入口。本轮没有实源完整 CA 查询的首屏或深查耗时。完整独立持有人全集、池和持有人同槽、覆盖更多日期的严格买入分类、真实通知送达仍待证据。整体 `PARTIAL`，本地 8766 未切换，生产 `NO_GO`。

## 2026-11-27 通知重放、独立钱包对账与新 CA 行情

通知修复源码为 `e0b754f557a74fcaa06b47c81693ed85e2e11e48`，直接基线为 `4cde54fe0ec6cb489235ea9cbb347c0170f31035`。故障在 `c5ec30c85f8e12168644731a89aeb8cc0dd4c3b4` 的隔离副本复现。从该故障基线到直接基线，运行代码的变更仅涉及持有人证据界面。

### 通知入队、发送前校验与恢复

- 用冻结账本和归档原件重新运行真实 Scanner、Engine、本地与 Gmail 队列，逐笔核对 Scanner 使用的规范化原件 SHA-256。共处理 10,895 笔，槽位 452750502–473771260。游标追到归档末端，第二次扫描及模型消费均为 0。归档账本 SHA-256 为 `c5353d07d6640a4f31845a5592c4104462006def1da953c00f26ad67cb607f71`。分类器识别 125 笔主动买入，26 笔（6 个 Mint）通过严格事实准入，8 笔（3 个 Mint）只有可列入历史的买入证据、缺少可归属买价，6 笔 BP 被硬排除，其余 85 笔未获准入。严格准入数字指买入事实，通知还受原策略与投递时效约束。
- 同一归档以实际验收时钟重放。故障版本把 3 个 PRECONFIRM、2 个 MULTIPLE 过期阶段写入通知队列，模拟投递实际接收 5 次本地调用、2 次 Gmail 调用。两个 MULTIPLE 阶段来自 UTC 11 月 11 日和 19 日。候选版本五个阶段均记录 `BUY_NOTIFICATION_EXPIRED`，队列为空，模拟调用均为 0。历史买入及原件继续可读。归档中的 5 条 Gmail 已验证回执与 17 条系统命令接收回执属于旧运行；本次真实归档重放使用替身发送器，拒绝外网及通知命令。
- 入队与首次投递都以绑定原始买入的链上时间计算上限。PRECONFIRM 使用 V1 的 60 分钟窗口，MULTIPLE 使用 V1 的 3 小时边界。恰好到边界可送，超过即停止。等待 Gmail 回执时过期的队列记录仍保留。已经接受但尚未落库的 Gmail 或本地通知继续走旧回执核对路径。
- 之前因过期或资格待核从未建队列的阶段，若同一轮有一笔更新的已核实主动买入且再满足原策略，旧拦截记录原样存入评估审计，新买入沿用原阶段身份生成一次通知。仅补资格或重跑旧事件不触发该路径。此前已有队列、邮件内容或 Gmail 记录的阶段不走这条准入路径。
- Mac 执行命令为 `PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 python3 /tmp/frank_offline_archive_FLeKN4oZ/replay.py`。离线运行器 SHA-256 `d5ea95a69616595ed54c791790e83abbca18593be558449fb4c80619177e6bc9`，基线汇总 `d60cc799ec8b66d660e04edd692de463f8cc243f68b0dd0439d7aaf821871a36`，候选汇总 `cd74d284530a6d976a7abd8082b5c2204cf1b61b2391553fcb522924cf6be2b0`。运行器和汇总副本存入 Mac 私有验收目录 `notification-replay-e0b754f5`，Git 仅记录汇总和原件散列。

### 11 月 19 日 UTC 整日独立对账

在 Mac Chrome 打开 Solscan 公开交易列表，关闭隐藏失败与代币账户扩展，取同一钱包 UTC 00:00:00–23:59:59 的九页，最后一页 22 笔且下一页禁用。342 个唯一签名、0 重复。本地冻结 Scanner 数据库独立 SQL 筛选得到相同的有序签名集合，逐集合 SHA-256 为 `5fae9605f04a66ff947ef3648c848922139c1c9fb3fc1994f629d89ace130387`。两个边界交易在详情均为 finalized，分别是 00:18:15 的槽 471132155 和 23:52:43 的槽 471526431。加上此前独立核对的 95 签名，两个整日窗口的直接钱包交易合计 437／437 入库。11 月 19 日的 342 笔均有同槽、同区块时间的本机检测记录，区块到首次检测 P50／P95 为 19.540／30.549 秒，区块到判定入库为 19.832／31.097 秒（最近秩）。这里的分母是直接钱包交易签名。完整买入分类、资格认定和实际送达各需自己的独立分母。

### 三枚未用于此前验收的新 CA

| 市场样本 | GeckoTerminal 公共 GET 实读 | 隔离 Mac Chrome 回放 |
| --- | --- | --- |
| Pump.fun | 5 分钟 K 线 2 根、近期成交 299 笔，两项冷读共 1.821 秒；热读 0 次外部请求 | 从 CA 查询表单到选池、K 线和成交通过 |
| PumpSwap | 5 分钟 K 线 1 根、近期成交 171 笔，两项冷读共 1.386 秒；热读 0 次外部请求 | 从 CA 查询表单到选池、K 线和成交通过 |
| Meteora DAMM v2 | K 线读取 0.143 秒返回 HTTP 429，共享限流短路后续成交 | 显示“来源限流，本次未访问来源”，无空结果误报 |

先从已有 GeckoTerminal 新池入口挑选三个不同协议的新 CA。实际访问共 5 次 HTTP 200 与 1 次 HTTP 429（含新池发现）。实源读取运行于 `abdc304ac23a17bc9bb1447f31f30d81fb6e8d57`；到候选源码，市场适配器和服务接口无变化。官方公开行情端点提供的是近期数据，计时只覆盖市场 K 线和成交读取。原件清单 SHA-256 为 `04a7729c77afe09c3012338474604ed471fcadc17bbf1f1dfdd4cfa50d27db82`。Mac Chrome 158.0.8127.38 用实际 CA 表单、任务管理与行情 HTTP 服务重放三个场景，使用存档原件和隔离链上分析响应，共 3 次 K 线与 2 次成交夹具响应，外部请求与页面异常均为 0。 [GeckoTerminal 公共 API](https://api.geckoterminal.com/docs/index.html)

### 候选版本实测命令

在 `crypto-300-profit-mission/local-agent` 执行。完整 Python 执行在进程内拦截外部 DNS 和套接字连接，允许隔离 HTTP 夹具使用回环地址。Chrome 个案单独启用实际 Mac Chrome。

```zsh
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -q -p no:cacheprovider \
  tests/test_frank_rebuild_delivery.py tests/test_frank_gmail_delivery.py tests/test_frank_v1.py \
  tests/test_frank_staged_person_scope.py tests/test_frank_independent_sample_identity.py \
  tests/test_meme_independent_check_lifecycle.py tests/test_meme_independent_error_evidence.py \
  tests/test_meme_launch_origin.py tests/test_frank_ca_market_series.py \
  tests/test_frank_ca_series_single_flight.py tests/test_frank_shared_provider_pacing.py
node --test tests/*_ui.mjs tests/test_frank_ca_get_resume.mjs tests/test_frank_ca_report_render.mjs
FRANK_TEST_CHROMIUM='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' \
  uv run --isolated --offline --no-project --with pytest==8.3.5 --with playwright python -B -m pytest \
  -q -p no:cacheprovider tests/test_frank_rebuild_buys.py::test_browser_default_entry_filters_and_prefills_ca
```

最终候选通过定向 Python 149 项和 Node 266 项。全量 Python 用 `uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy python -B -` 启动上面的网络护栏，调用 `pytest.main(["-q", "-p", "no:cacheprovider", "--tb=short", "tests"])`，3,051 项通过，1 项 Chrome 可选用例随后以真实 Mac Chrome 单独执行并通过。全量首次运行发现一个旧调用缺少新增的 Engine 参数，最终 SHA 恢复兼容默认值并重新跑完。真实归档在最终 SHA 重跑，汇总文件 SHA-256 与上文一致。

**结论。通知回归和两日签名覆盖通过，CA 行情验收为 PARTIAL，发布 NO_GO。** 实际收件、完整买入分类漏报率、完整独立持有人与池同槽证据，以及完整 CA 首屏和深查的实源耗时仍待证明。本地 8766 本轮没有切换。

## 2026-11-28 买入分类对账与发布前检查

候选源码固定为 `2b4ab7425bb359252b98eae76ac5b8e5a6fa4008`，直接基线 `066c5142dfb63beceb76267184ba2bb478933996`。候选增加了买入检测与入库的 P50／P95。当前候选的买入展示、通知及 CA 业务代码和上一次验收源码一致。

### S08 两个完整 UTC 日的买入对账

Mac Chrome 读取 Solscan 钱包 Activities，时间过滤为两个 UTC 整日，分页设为每页 100，两个窗口各在一页结束。11 月 19 日 13 笔兑换里有 8 笔符合范围的买入和 5 笔卖出。11 月 24 日 7 笔兑换里有 3 笔符合范围的买入、1 笔卖出、1 笔 SOL／USDC 换币和 2 笔由其他钱包发起的兑换。一笔第三方交易也在签名索引中，实际 Frank 钱包未签名。浏览器原始活动向量的 SHA-256 分别为 `8136d09120eafffd57aa83da49bb166d84478fa17d1b4da7b1de2056e6244e0c` 和 `3923861aac691756e94c97db01075f3a2178725bb65c0313e24679f36cd48f1f`。另用两个独立的交易日期签名集合绑定 437 份归档原件。 [Solscan 历史日期筛选](https://info.solscan.io/solscan-supports-full-historical-data-search/)

- **买入历史通过。** 对所有 437 份原件，独立按实际签名人、成功状态、钱包原始余额和兑换日志判断方向。已证实 Meme 的 11 笔买入均能在候选页面使用的 `read_buys` 分页入口查到，完整 Mint、方向和目标币原始数量一致。10 笔通过严格买入准入，另外 1 笔路由买入可见，金额留空。两日内这批独立可核买入漏 0、额外 0。另有 1 笔公开卖出在候选分类中待核，余额变化确认目标资产减少、稳定币增加，没有混进买入。
- **钱包扣款口径。** 11 笔买入的 Solscan 活动表输入金额均小于归档证实的钱包实际 USDC 扣款。逐笔解析内部代币转账，Solscan 输入金额对应其中一腿，其余同笔转账组成差额，全部有原始凭据。上述 1 笔路由买入能证明钱包总扣款，仍缺将总支出全部归属到目标 Mint 的证据，因此使用原有的留空规则。未将 USDC 当作成交时点的美元价格。
- **这 11 笔的采集耗时。** 区块至首次检测 P50／P95 为 18.824／30.441 秒，至判定入库为 20.692／30.623 秒。均使用冻结 Scanner 时钟，按最近秩计算。这个买入分母和 437 笔签名分母分别报告，实际投递时延另行核对。
- 同一冻结账本 SHA-256 固定为 `c5353d07d6640a4f31845a5592c4104462006def1da953c00f26ad67cb607f71`，资格证据 `39920968b6795f442b1d1f186f2d3558ec813b731cb8508eadfb9e69759a4e3d`。基于独立交易原件计算的两日摘要为 `c96f3fc1dab7ae66d756e654792c93f5d7b9c7a6e04723426ee00a8e8387eacf` 和 `66b55184a21ede5165f3b5404c9e8cea1611fb19af90c297031f81634e52d311`。复核浏览器活动、原件、展示以及时延的运行结果 SHA-256 为 `9346841fd8d7817ea7ffb3c097eea60ef90f188bbfca59d223dab741ed6df5e2`。原件及明细保留在 Mac 隔离证据目录。

### C09 持有人与池逐槽反查

在候选源码上重新验证 3 枚 Mint 的 21 份 DONE 报告及其检查点，18 份池快照能用两份绑定原始回执重算池和金库，1 份缺一侧原件，2 份没有发布池快照。16 份同时包含主来源完整持有人快照与池快照的报告，二者同槽计数为 0。独立来源 1,318 个同槽持有人批次中 13,180 次观测全部匹配。已验证的独立持有人槽位和归档池槽位交集为 0，最接近的一组仍差 10 个槽。三次独立全 Mint 枚举返回 HTTP 403。此证据支持批次核对，完整同槽快照仍为 `PARTIAL`。

报告及回执组合清单 SHA-256 为 `6dddad599ff4d92eb7f3143f2b547bd6afea0bea054f81b047ecc5bb0e409d35`。三份不同 Mint 的既有深查从来源开始至报告落盘的历史用时分别为 958.843、2,786.984 和 21,050.918 秒。这些是归档深查时钟。最新候选的实源首屏与完整深查用时仍待取证。

### 投递与运行前检查

只读使用候选 `check_snapshot` 和冻结策略检查独立备份。SQLite 完整性、外键、策略指纹均通过。1 个钱包游标在槽 473771260，模型待处理为 0，备份 SHA-256 前后一致。23 条旧 outbox 记录的信号哈希与原交易关联全部匹配，17 条本地命令回执和 5 条 Gmail Sent 回读可与原信号或冻结邮件内容核对，另 1 条为演练记录。Gmail 的观测 Message-ID 在 5 条历史记录里均有改写，既有验证以内容、信号标记和回执绑定。当前候选的收件验证仍待完成。

本机只读对照运行目录、已安装 Git blob 与 Scanner 源码指纹。8766 Dashboard 为 `fd06df4fbbc25721e0a87a3721571f0dc34cca75`，566 个文件匹配。唯一 Scanner 工作进程为 `1f2c6afc28b9988eaacdc896562ff9a71b78f801`，318 个文件和实际加载源码指纹匹配。已查明本机旧版本基线，候选的受控同机切换和回退仍待真实验收。

### 实际运行命令

以下命令均在固定源码的 `crypto-300-profit-mission/local-agent` 目录运行。两个只读取证脚本使用独立备份、浏览器收集的公开活动和既有归档回执。

```zsh
PYTHONPATH=. python3 -B "$private/two-day-buy-recount-066c5142/solscan-check.py"
PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 python3 -B "$private/joint-slot-2b4ab742/check.py"
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -q -p no:cacheprovider \
  tests/test_frank_buy_latency_percentiles.py tests/test_frank_scanner_reconciliation.py \
  tests/test_frank_rebuild_buys.py tests/test_frank_rebuild_delivery.py tests/test_frank_gmail_delivery.py
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -q -p no:cacheprovider \
  tests/test_frank_independent_sample_identity.py tests/test_meme_independent_check_lifecycle.py \
  tests/test_meme_independent_error_evidence.py tests/test_meme_independent_full_accounts.py \
  tests/test_meme_pool_holder_roles.py tests/test_meme_pool_vaults.py
```

两组 Python 分别 100 和 126 项通过。第一组的 1 项可选 Chrome 用例以真实 Mac Chrome 单独启动并通过。两日买入历史验收通过，完整同槽与当前实源深查、候选实际收件仍未通过门禁。整体 `PARTIAL`，本地切换和生产发布为 `NO_GO`。

## 2026-11-28 池与持有人联合抽样

候选源码 `72f1bc3b0c613535a5361f97175fa80efd817e6e`，直接基线 `e75376f66200815f6e7c94d000ec9f735f160dac`。上一轮归档的池快照和独立持有人复核来自不同请求，实测交集为 0。完整尽调在原有逐地址核对完成后，使用已核实主池和同一主／第二来源执行联合抽样。

每个来源读一个 finalized `getMultipleAccounts` 批次，地址按同一顺序发送。池、两侧金库和两侧 Mint 占 5 个地址，剩余地址用于抽样持有人，单批遵守现有免费第二来源的 10 地址限制。原全量枚举和逐批地址核对继续执行。只有两边实际返回的槽位相同才给出同槽一致或同槽差异。第二来源请求使用第一来源返回的槽位作为下界。池和金库按最新同批原件复验身份，抽样账户的 Token Program、完整 Mint、所有者、原始余额及状态须可重算。缺失账户计入缺失。报告记录两个响应 SHA-256 和实际槽位，页面在持有人证据内展示抽样结果。 [Solana getMultipleAccounts 接口](https://solana.com/developers/docs/rpc/http/getmultipleaccounts)

本机归档重新执行上一节 21 份 DONE 和回执重放。18 份池原件继续通过，独立持有人同槽槽位与已有池槽位交集仍为 0。组合清单 SHA-256 为 `6dddad599ff4d92eb7f3143f2b547bd6afea0bea054f81b047ecc5bb0e409d35`，归档重算结果 SHA-256 `93322b02fcd9e9d058cf570f15cdb72b0ee0917d6e401f8905bc128d1a02c460`。真实归档还没有池和抽样账户在同一批的双来源响应，联合抽样的正例由隔离回归覆盖。

在 `crypto-300-profit-mission/local-agent` 实际执行：

```zsh
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -q -p no:cacheprovider \
  tests/test_meme_pool_vaults.py tests/test_ca_secondary_checkpoint.py tests/test_ca_job_checkpoint.py \
  tests/test_frank_independent_sample_identity.py tests/test_meme_independent_check_lifecycle.py \
  tests/test_meme_independent_error_evidence.py tests/test_meme_independent_full_accounts.py \
  tests/test_meme_pool_holder_roles.py tests/test_meme_wallet_cluster.py
node --test tests/*_ui.mjs tests/test_frank_ca_get_resume.mjs tests/test_frank_ca_report_render.mjs
PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 python3 -B "$private/joint-slot-2b4ab742/check.py"
uv run --isolated --offline --no-project --with playwright python -B "$private/joint-slot-72f1bc3b/chrome.py"
```

Python 定向 215 项、Node 269 项通过。Mac Chrome 158.0.8127.38 打开真实前端并展开持有人面板，在四份独立的隔离报告中验证同槽一致、同槽差异、跨槽和矛盾字段省略。0 个页面异常及外部请求，浏览器请求由测试拦截器直接返回，未建监听端口。报告 SHA-256 `71ef01e976971f2a1180a4e132484f1a31528c114fda527f0ed07d6cb75dee79`。同版本检查点用原响应重放两次读取，外部调用为 0。

全量 Python 用 `uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy python -B -` 启动进程内外连护栏后执行 `pytest.main(["-q", "-p", "no:cacheprovider", "--tb=short", "tests"])`，3,069 通过，1 项 Chrome 用例从全量分开。用 `FRANK_TEST_CHROMIUM='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'` 和 `--with playwright` 运行 `tests/test_frank_rebuild_buys.py::test_browser_default_entry_filters_and_prefills_ca`，该用例通过。

联合抽样源码及隔离验收为 `PASS`。实际双来源联合响应、独立持有人全集、完整 CA 查询的实源时延和候选实际收件仍为待验。整体 `PARTIAL`，本地 8766 切换与生产发布为 `NO_GO`。


## 2026-11-28 Mac Chrome 路径复验与新样本预筛

复验基于 `f68e4490daa2fba246746d2cbd3e2d2639eefb57`。Mac 独立暂存目录的 508 个源码、脚本、测试及项目配置文件逐个与 Git 对象核对，0 个不符。隔离入口使用随机回环端口和已有 `tests/fixtures/frank_parallel_ca_browser_server.py`；只接受合成 CA，分析及行情使用本地预置响应，外连被测试夹具禁止。没有访问或切换生产 Dashboard。

在 Mac Chrome 158.0.8127.38 实际操作：合成 CA A 的摘要和行情来源先显示；把 A 的完整尽调保持在运行中，再提交合成 CA B。B 显示自己的代币身份和两处行情数据来源时，A 仍保留自己的身份且完整尽调继续运行。B 刷新后恢复同一份历史报告，K 线和成交都标记为本机缓存，保持原观测时间。解除夹具等待后，A 完成且没有被 B 的数据替换。此过程验证实际入口的并行、缓存和任务绑定，不是实源延迟测试。对同一暂存源码的定向 Python 139 项、非浏览器 Node 271 项通过。

另用 exact Mint `63jDWWFwp25ChLvsofbVRMprRbhiXuWoWVxrwFfypump`、候选 PumpSwap 池 `6h2yPTQ4CaXcUjMYr6B6MkDmLqTzuLkZuh25aT4thrbZ` 做新样本预筛。只读检查 22 个相关归档目录中的 255 份完成标记和配套报告（21 个唯一任务），未发现该 Mint 或池，范围之外不作保证。公共索引匹配是候选线索而非 finalized 链上证据；本轮测试环境无法直取行情原始响应，未通过另一通道绕过。未运行真实新 CA 提交，也未报告真实冷／热耗时。池与全体持有人同槽、实际双来源联合、候选通知真实送达仍待核实；整体 `PARTIAL`，生产 `NO_GO`。

扩展复验：在正确的仓库目录布局中，另核对 `local-agent` 全部 597 个文件及同级 `meme`、`state` 的 108 个已跟踪证据或状态文件，均与候选树相符。禁外连的全套 Pytest 通过 3,066 项、跳过 4 项。把独立读取确认的 `evidence/frank-ca-local` 固定到 `b9fb6e6df9032a0e6f49c1274bb4ba61c9e4c2da` 后，单独重跑 3 项历史 Git 证据回放，全部通过。合计 3,069 项通过；专用 Playwright 浏览器项未计入。这里不是 CI，也不改变发布门禁。

另在实际 Mac Chrome 的隔离报告中展开持有人面板，分别看到第二来源的已知错误 `HTTP_429` 和未识别错误的通用提示，并明确写明不能给出同槽结论。两个样本均没有显示原始传输地址、人工测试标记或成功的同槽结论。仍是本地合成证据，不代表任何真实来源本轮返回 429。

## 2026-11-28 主线合同复核

复核源码固定为 `544880ab71f1913290069a011b7537b2a8eec380`，按重做反查的 S01–S12、UI01–UI05、C01–C13、F01–F09 对照技术方案和前序 W14 记录。当前分支交付多项实现，仍有实现缺口和发布验收缺口。 [反查清单](FRANK_REBUILD_REQUIREMENTS_20261122.md) · [技术方案](FRANK_REBUILD_DESIGN_20261122.md)

| 编号 | 已有证据 | 未完成或待验收 |
| --- | --- | --- |
| S01–S03、S08–S10 | BP、非 Meme 和失败/被动事件的准入反例已测。两日 437 笔签名、其中 11 笔 Meme 买入独立对账一致。归档重放覆盖游标、过期拦截及回执恢复。 | 更广钱包窗口、复杂交易、不同来源限制下的漏报、链上到真实收件时延及当前候选真实送达待验。 |
| S04 | 分类器保留复杂路由的原件和未决原因，单笔单目标的买入可准入。 | 多个目标币净变化仍整笔进入 `AMBIGUOUS_USER_EXCHANGE_ASSETS`。交易存储以钱包和签名为主键，每签名仅一个交易条目。能逐条归因的同交易多笔独立买入仍无独立输出。已有真实样本表明净扣款与市场对价不同，普适的对价、费用和租金分列仍需逐腿证据。 |
| S05、UI01–UI02、UI05 | 统一「Meme 研究台」、两个主入口和美元格式在隔离 Mac Chrome 验过，旧审计入口可单独回查。 | 买入 HTTP 响应只有本地结果、时间和游标。未追平时的空结果仍写“这段时间没有买入记录”。 |
| S06–S07、S11–S12 | 买入页只显示原计划字段。存在一次性资格采集及历史 USD 旁车读写，未核实价格留空。 | Scanner 消费已存在的资格旁车，新 Mint 的发现和补证仍靠外部调用手动流程。美元批次 34 笔只有 3 笔为可复算的同秒估算，精确美元实付原件为 0，日常数据生成和覆盖验收仍未完成。 |
| C01、C04、C11–C13、UI04 | 精确地址绑定、切池和周期、缓存与回读、隔离的查询并行和反向行情均有证据。 | 已有真实样本的成绩只覆盖行情。新 CA 的首个可用页面、指定钱包及完整尽调仍缺实际实源时延和同池同口径对照。 |
| C02–C03、UI03 | 有中文原文时可以呈现摘要，有可核回帖和引用时分列，CA 认领与叙事分开。 | 仅有外语原件时可显示有限中文主题或来源入口，尚未形成可复核的通用中文摘要链路。真实认领、结构化互动与起源的代表样本待验。 |
| C05–C10 | 已实现若干池布局、原始金库、排名、开盘和钱包历史证据。双来源联合抽样已过隔离回归。 | LP 锁／烧归因、闭户账户全集和终身首买、六类池与不同规模 Mint 的真实代表矩阵、第二来源独立全集和池与持有人的同槽实证仍缺。独立全量来源曾返回 HTTP 403。 |
| F01–F04 | 原有钱包、余额、关注、备注和原币 FIFO 路径保留。索引接口已具备筛选和分页能力。 | 旧签名流水页仍只显示前 200 条，未接分页。真实整仓成本／估值和关闭账户覆盖仍须按证据范围验收。 |
| F05–F06 | 可显式指向既有 RPC 配置，冻结备份和单实例旧版本已核查。按人物与钱包分隔的读取、隔离演练和测试已实现。 | 目标服务器安装、完整状态恢复、续跑、唯一实例和回退无本候选端到端证据。生产 Scanner 与发件准入仍限定 Frank，现有轮询循环中的其他钱包失败可中断同轮后续钱包处理。 |
| F07–F09 | 源码、计划、测试及脱敏验收记录可从 Git 复查。三个草稿 PR 已建。 | 统一验收脚本只在草稿 #257。当前分支执行 `python3 -B -m scripts.accept_frank_rebuild --source-sha 544880ab71f1913290069a011b7537b2a8eec380` 返回缺少模块。同一 HEAD 无 GitHub check run，验证结论使用本机证据。 |

两项页面反例在 Node 中直接执行该版本的实际渲染函数。其一，传入空结果及未追平标记，页面仍写“这段时间没有买入记录”。其二，传入 201 条本地签名，页面渲染 200 行，入口无下一页。同一候选的定向 Python 124 项、CA 渲染与恢复 Node 218 项通过。Mac Chrome 和禁外连全量通过记录见上一节。8766 实际静态资源的 SHA-256 与旧候选一致。本次只补充状态与审计记录。

## 2026-11-28 固定版本验收入口与旧流水页修正

在固定干净检出中，从 `crypto-300-profit-mission/local-agent` 运行：

```sh
python -B -m scripts.accept_frank_rebuild --source-sha "$(git rev-parse HEAD)"
```

默认退出码 2 代表本地检查通过但真实验收仍不完整；退出码 1 代表失败。只在想单独运行本地检查时显式加 `--allow-partial`，这不会改变 JSON 中的 `release.status=NO_GO`，也不会跳过显式指定的窗口或时延门禁。此段是当时验收记录。现行本机发布按已确认功能、覆盖和 Chrome 使用验收。双来源全量同槽属于可选深查，持有人 429 仅标记字段覆盖。真实收件证据单列。可附独立已终结窗口、冻结 SQLite 快照和资格文件及其 SHA-256，以及可信绝对归档目录。旧买入仅按待审核原始证据与钱包、签名、槽位、交易时间及不可变摘要匹配后重放；未知成本继续不进严格准入。检测和入库仍各用原有最近秩 P50/P95 和独立未知分母。未发送实际通知。

买入结果为空时，页面说明本地暂无符合筛选的核实记录且不能推断链上没有买入。旧签名页改为每页最多 200 项，可前后翻页，搜索仍覆盖同一份已装载的本地时间窗口，不增加 RPC 或分页 HTTP 请求。405 条合成记录在隔离 Mac Chrome 验证可进入显示 201–400 条和 401–405 条的页面，并全范围查回第 405 条。校验命令在隔离干净 Git 检出中执行，364 项定向 Python、219 项定向 Node 通过，JSON `PARTIAL`、退出 2；独立 Node 扩展共 272 项通过。实际 Chrome 为人工隔离验证，不计为 runner 中的 `--chrome`。生产未切换。

F06 本地隔离补验：一钱包时钟失败时仍请求同轮其他钱包，扫描失败后仍保留其他钱包各自持久化结果。任何失败仍令整轮进入重试，不推进共享模型，不尝试通知，也不写成功首轮标记；全部成功才用最早的 finalized 时钟。真实 Scanner、临时 SQLite 与合成 RPC 复现首个钱包游标缺口、后一个钱包入库且 outbox 空；另测时钟失败与成功顺序。定向 Python 99 项通过。未更改启用人物范围、未运行服务或真实来源、未部署。

### S04 同签名多笔直接买入：一期证据

一期只认同一成功签名中多个独立的 Raydium CPMM 直接 swap 调用，且使用经典 SPL Token。逐条核对顶层指令 discriminator 和参数、签名付款人、对应的输入/输出金库、两条直接内部转账、各账户前后余额，以及精确目标 Mint。两笔可共用钱包报价账户，但每笔扣款必须能绑定到各自调用，账户合计必须守恒。不支持共用路由、Token-2022、关户/临时账户、缺原始角色或余额。只增加按签名和指令序号定位的离线研究凭据；不改原交易表、买入列表、持仓或通知。 [Raydium 原始指令源码](https://github.com/raydium-io/raydium-cp-swap/tree/3d69122790e97cd6aff24e8ba95940793773f58c/programs/cp-swap/src/instructions)

隔离夹具确认同签名第二笔也有自身支付与数量、原账本持久化仍只有一条签名和零笔交易/通知；通过路由、重复 CPI、错误金库、错签名、金额或余额不对、额外转账等反例。冻结原件 10,895 条逐条核对哈希后回放，本归档没有包含两个顶层 CPMM 调用的样本，真实正例覆盖为 0，不据此估计总体漏报率。定向 Python 152 项通过，1 项专用浏览器测试未运行。是否有足够真实正例，以及独立买入的投影、入库和页面，从本轮开始分别跟踪。

## 2026-11-28 优先缺口修复与统一验收

源码固定为 `b2e602ef201b21d7b1b77486df17fe5454d1f57f`。在当前集成分支并发更新 `a8a4b6d3cbc17502a517ae5daf656fd43464fe84` 上整合 #257 的验收入口与此前的 CPMM 研究证据，保留原来的历史提交。以下结论以该候选的测试和观测为准。

| 反查项 | 本次交付与证据 | 剩余 |
| --- | --- | --- |
| S04 同签名多笔买入 | 能核实的独立兑换按指令位置保存，每笔支付和到账绑定到同一个指令。重复扫描保持交易和信号幂等。同签名同 Mint 的各笔进入买入事实，V1 仍只计一个事件。覆盖两个 Mint、同 Mint 两笔、混合报价币、临时 WSOL、错误归属、旧账本迁移。无日志的直接 CPMM 窄证据仍留在研究记录。 | 无法从内层转账归属的原生 SOL、共享或不透明路由继续待核。缺少真实独立多买入正例以及更新钱包窗口的完整分类对账。 |
| S05、F01 未追平与流水 | 根据 Scanner 心跳、游标、待处理记录和钱包失败区分未追平、状态待确认、已追平空态。签名流水使用服务端游标和时间、类型、CA 或签名筛选。Chrome 读到 100、200、204 条，精确签名检索返回唯一结果。恢复失败保留当前行。全套回归发现旧归档流水调用共享筛选时缺签名参数而返回 503，已修，旧归档和流水相关 65 项通过。 | 事实范围取决于钱包是否完成采集。 |
| S11–S12 新币资格与通知 | Scanner 可配置已有 CoinGecko Demo 自动补证。待核 Mint 保存在账本，限流后按 Retry-After 续跑。测试覆盖九个不同 Mint、重启、精确 Mint 与散列、非 Meme/BP 排除及假发送器。人工排除优先。归档对账可以在指定观察截止时点读取通过校验的自动收据。 | 还未在本机运行服务启用自动补证，日常成交秒美元覆盖和候选真实收件待核。 |
| C02、C04、C09、C11–C13 | 海外原件可在具备已安装模型的 Chrome 中生成中文翻译，保留原始链接，CA 认领与叙事分列。模型缺失与切 CA 晚返回有回归。新 CA 公开行情证据见下。 | 隔离 Chrome 实测语言检测不可用、英译中模型为可下载，未运行真实本机模型翻译。仍缺多个新 CA 完整链上冷／热计时、全量持有人与池独立同槽、闭户历史及 LP 归因。 |
| F05 迁移 | 在 Mac 暂存目录模拟旧路径撤下，恢复账本和原件，核对 2 个游标、3 份归档、2 条信号、3 条 outbox，以及 Gmail 去重标识。无 RPC 凭据也能执行只读备份检查。从冻结的真实旧数据库迁移副本，再核对 10,895 笔签名、242 个交易条目、23 条 outbox 及 1 个游标的行内容、行号与 SQLite 完整性，原件散列不变。 | 没有目标服务器实例和切换、续跑、单实例、回退实测。 |
| F06 多候选人 | 两人各两地址使用同 Mint 和同签名的隔离测试通过。一个钱包超时或游标失联时，正常钱包仍归档入库；有缺口的轮次暂停共享模型和投递。 | 当前运行范围仍是 Frank。没有开启多候选人的真实采集或独立投递。 |
| F07–F09 统一验收 | #257 的完整 SHA、前后干净工作区、三段 Chrome、历史钱包可选输入和发布状态已接入同一入口。默认退出 2 表示隔离检查通过但真实发布条件未齐。 | 本轮结论 PARTIAL，发布 NO_GO。 |

### 三枚新 CA 的真实公开行情和 Chrome 回放

2026-11-28 20:44（Asia/Bangkok），使用既有免费 DexScreener 和 GeckoTerminal GET，候选代码解析供应商原始响应。三个 CA 在本轮均首次用于行情验收。市场原件清单 SHA-256 为 `1273d6a7c26873417a5e49092ee6354cf8863f554aabb4ee93eb06902e21b16f`，共 7 个 HTTP 200、1 个 HTTP 429。

| Mint | 实际观察 |
| --- | --- |
| `63jDWWFwp25ChLvsofbVRMprRbhiXuWoWVxrwFfypump` | 两个来源都绑定同一 PumpSwap 池。该池 5 分钟 K 线收到 120 根，近期成交收到 300 笔，Chrome 渲染全部 300 行。成交接口是提供方最近 24 小时窗口。 |
| `HppE7fZseCMD38cXgexi4ig2vHKLGMfp7Ze1yCUvBAp2` | 两个来源都绑定同一选中池。K 线请求实际返回 429，成交读取受现有来源退避约束，页面未出现上一币的记录。 |
| `CcCHDsGR2RjnUaA72DJnT1AM3uyVvjpCuV5XtdHWpump` | 主来源绑定 Pump.fun 池。GeckoTerminal 当时仍处于退避，保留主来源并显示对应 CA 与池。 |

Chrome `158.0.8127.38` 使用候选实际静态文件，读取上述实源行情快照和测试报告外层，按 A→B→C→A 回放。CA、池和相应成交行没有串样本，页面错误和 Chrome 外连或 POST 都为 0。回放摘要 SHA-256 为 `e2c8cf7c35d7450e5b7ff3ef6264f511329fc4e8c6bf3613797cccb4f86b830a`。实源行情抓取、隔离 UI 回放和链上查询的证据范围独立。未启动真实 CA 任务，未计量真实全流程耗时。

### 本次命令与结果

在 `crypto-300-profit-mission/local-agent` 的干净检出执行，`FRANK_PLAYWRIGHT_MODULE` 指向本机已安装的 Playwright：

```sh
uv run --isolated --offline --no-project --with pytest==8.3.5 --with playwright --with numpy \
  python -B -m scripts.accept_frank_rebuild \
  --source-sha b2e602ef201b21d7b1b77486df17fe5454d1f57f --chrome

uv run --isolated --offline --no-project --with pytest==8.3.5 \
  python -B -m pytest -q -p no:cacheprovider tests/test_frank_evidence_manifests.py \
  tests/test_frank_archived_wallet_facts.py tests/test_frank_activity_paging.py
```

统一入口 Python **577 通过**，Node **224 通过**，Mac Chrome 三段全部通过。Chrome 专用 Python 用例在独立阶段通过，常规 Python 阶段排除一次。原始验收 JSON SHA-256 为 `0be8d0dc84e3e30e23fd4f04ddcdbd7cda42183e7ba3f2224b791fbbb59aa274`。退出 2，`status=PARTIAL`，`release.status=NO_GO`。本次未在统一入口传入一个新的完整独立窗口。

禁外连全量回归使用相同候选，在同一目录执行：

```sh
uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy python -B - <<'PYTEST'
import sys
from scripts.accept_frank_rebuild import OFFLINE_PYTEST
sys.argv = ['pytest', '-q', '-p', 'no:cacheprovider', '--tb=short', 'tests']
exec(OFFLINE_PYTEST)
PYTEST
```

全量 Python **3,125 通过，1 跳过**。跳过项是前述已单独通过的 Chrome 专用用例。另有 14 条 Python 3.13 旧测试 `fork()` 弃用提示。

另在候选上执行已有的 `solscan-check.py`，禁外连回放同一冻结的独立两日来源和 437 份原件。11 笔已核买入仍均能在实际买入页读取入口找回，摘要 SHA-256 与既有证据相同，为 `9346841fd8d7817ea7ffb3c097eea60ef90f188bbfca59d223dab741ed6df5e2`。这两个旧窗口没有扩大本轮真实漏报分母。冻结旧 SQLite 恢复副本的汇总 SHA-256 为 `8a4ca5b7399facdb3deae177f6854a9fe2e45d60b08b935dc7c02f998116c578`。

只读请求现有 8766 的 `/static/app.js` 并与 Git 对照，SHA-256 `89eecdfc40e78741d106f319fdc6bc647798be4d002c3d7277f6482e5810bf94` 匹配旧源码 `fd06df4fbbc25721e0a87a3721571f0dc34cca75`。本轮没有切换 8766，没有启动运行服务或发送通知。

## 2026-11-28 新 CA 实源、钱包窗口和 Gmail 送达

本轮 Mac 实测入口固定在 `6ca06eddfe0a6ed2cf712ab0fb11ef3420dbb1ed`，产品源码与 `b2e602ef201b21d7b1b77486df17fe5454d1f57f` 一致。通过 Chrome 读取现有 Alchemy 控制台，显示 Free、月限额 3,000 万 CU，已用 18,432,644 CU。主请求只用现有 Alchemy；独立对照使用仓库已有的 PublicNode。抓取和通知均写入隔离目录。CA 浏览器桥使用 Unix socket，没有新增 TCP 监听。

### 本轮钱包和 Gmail

- 11 月 21 日和 22 日 UTC 整日由 Mac Chrome 在 Solscan 分别读取 4 页和 3 页，验证终页，独立签名集合分别为 123 和 98。与冻结 Scanner 逐笔匹配，221 份原件的身份、槽位、时间和摘要全部匹配。11 月 21 日独立活动有 1 笔合格 Meme 买入、1 笔卖出，候选买入记录为 1/1、额外 0，精确 Mint 及收到的数量一致。该笔历史检测耗时 28.906 秒，入库 29.245 秒。11 月 22 日候选回放为 52 笔建账户、46 笔被动转入，未出现买入。两日联合脱敏证据 SHA-256 为 `82f67eadcd5a28980a41a33c5d09fb5b1fc056e7fff78ccdccbd818e28688091`。
- 11 月 27 日 UTC 整日，PublicNode 返回一页 167 条 finalized 记录，覆盖 11 月 26 日 21:45:08 到 11 月 28 日 13:36:48。从完整日期范围取出 120 笔，Scanner 冻结副本也有 120 笔，缺漏、多记和槽／时间差均为 0。42 笔链上失败均匹配，签名集 SHA-256 为 `a59114fac812e188d23f334051a68ce7ada783906ef7e0b84f02bd2304b9386e`，原始页 SHA-256 为 `1e82c49ffdea872f5de95c338b7265b0f46e280dcbafcb196942aeb42dd4a86d`。该来源向前分页为空，不能独立覆盖 11 月 22 日。
- 11 月 27 日回放使用候选 `reconcile_snapshot` 与只读 SQLite Backup，检测、入库、模型消费各 120 笔匹配；42 笔失败分类匹配，其他成功记录的经济分类在该参考文件中未设期望。观察中的检测、入库 P95 都是 30.225 秒，样本来自当前运行 Scanner 的冻结账本。原账本未写入。唯一一笔本地分类待核交易另从独立 RPC 读取同一槽位原件，目标钱包未签名、仅有一项代币增加，不能作为 Frank 主动买入。该原件 SHA-256 为 `e0e80a3858cc662ddb2d4303c79dab07d7cc2d35cf22f282179fc7da20341af5`。
- 候选 `GmailOutbox` 通过既有 OAuth，用临时账本唯一 TEST 身份向当前账号自身发送一封明确标注的测试邮件。Gmail API 发出请求 1 次，发件箱和收件箱各匹配 1 封。核实 MIME、标识和内容摘要。只改隔离账本模拟恢复，回读同一封邮件，发送 0 次。脱敏结果 SHA-256 `5cdc624ad36b32c8c233b82f22d3b786d844daa67a14a6eeb259ab4488ca2e81`，回执 SHA-256 `10cd3239e392aeac1f20acaf17a013c63c3c5211b778b362dc6c98d0af53d93d`。这是候选 Gmail 通道的实收验收，链上自然发生合格买入直到收件的生产时延仍待核。


### 2026-11-29 最新候选的两枚新 CA

在干净 Git 检出 `93142f511ae8cdd4613720b4d395ca14bd057ac1` 上，以 Mac Google Chrome `158.0.8127.38` 打开候选 Dashboard。选择两个此前未在可查完成报告中出现的新地址，各提交一次概览和一次 `standard` 完整尽调。浏览器走真实 Handler、来源和报告持久化。按精确 CA、任务 ID、范围读回两份完成报告，页面脚本异常 0。试验没有增设时间或总请求上限，报告分别有 7 和 4 个历史窗口翻到来源空页。窗口结束仅覆盖已查询地址。

| 新 CA | Chrome 读回概览 | Chrome 完整报告 | 已知账户二源读数 | 全量持有人 |
| --- | ---: | ---: | --- | --- |
| `RpE4SdtT9SZVAjg5Q9PP5irXDim2GHg4keeGCWfpump` | 4.918 秒 | 287.117 秒，302 次主任务 wire 尝试 | 7/7，同槽 475060047。两个现有行情来源绑定同一池。 | 主来源 `getProgramAccounts` 返回 HTTP 429。 |
| `DgeJKpHrV9SbQCRqSu9EsJeH5BijbgPxtvYhnCCepump` | 4.870 秒 | 90.567 秒，31 次主任务 wire 尝试 | 5/5，相差 2 槽。两个现有行情来源绑定同一池。 | 主来源 `getProgramAccounts` 返回 HTTP 429。 |

两份完整报告是 `DONE`，覆盖评估均为 `INCOMPLETE_EVIDENCE`。报告原件 SHA-256 分别为 `70af725df208d75c3d98cd20359c982709e6b064a19bea20550b0409350a669b` 和 `59f1e08d11e7379045bc7f1c110d9b31e57bed3a973bb4e23ec0ca1ab5552e93`。浏览器、报告及检查点的脱敏汇总 SHA-256 为 `f204e4d4e0cbefa04e437525be71ec9d8b0d13830e1c2ba2cf88f87fe57854d9`。还在 11 月 28 日旧候选上以三个不同样本完成实源概览。其中一个旧版深查曾中断，按原 SHA 和同一 ID 续跑并保留检查点。最新候选的两份完整工作流结束后关闭了那套旧版隔离试验。实际首屏时间属于当前隔离 Chrome 和来源观察，不作为长期 SLA。

在另外一个新 Mint 上用同一已配置免费接入核查枚举替代。Alchemy 分页 `getProgramAccountsV2` 实际返回 HTTP 400／RPC `-32600`，响应明确表示免费档不可用。现有 PublicNode 的带 Mint 索引过滤 `getProgramAccounts` 实际返回 HTTP 403／RPC `-32602`，要求个人令牌。两份返回原件摘要为 `82504cf970a020046315150bfaecf3cfb326051a3de2f8e4557f451292cd32c9` 和 `5f1f1e692c3fcd7be98c2224b83eef807cf976516255d1e500882a20176c4345`。当前配置未发现该个人令牌。保持原有免费方案，不增加提供商或改计费。 [Alchemy 分页方法说明](https://www.alchemy.com/docs/chains/solana/solana-api-endpoints/get-program-accounts-v-2)

### 固定 SHA 复验和本机发布结论

在干净检出的 `crypto-300-profit-mission/local-agent` 中运行，Playwright 使用本机既有安装，`SNAP` 和 `REF` 分别指向上述 11 月 27 日的冻结 SQLite 与独立输入：

```sh
uv run --isolated --offline --no-project --with pytest==8.3.5 --with playwright --with numpy \
  python -B -m scripts.accept_frank_rebuild \
  --source-sha 93142f511ae8cdd4613720b4d395ca14bd057ac1 --chrome \
  --snapshot "$SNAP" --snapshot-sha256 b0dc3b1931d649afd3996da13cc3a16318bfe35d9e2267db3cdf5546e7485399 \
  --reference "$REF" --reference-sha256 c4d2d41d7502d4dddd1459581bc80d6e533d257c9afb321cbc39e6f4a557d1f6 \
  --scanner-source-id alchemy_scanner --require-wallet-window
```

Python **633 通过**，Node **230 通过**，3 段 Mac Chrome **通过**。常规 Python 排除 1 项 Chrome 专用测试，在相应阶段单独通过。JSON 摘要 SHA-256 为 `75ea37790c0a87a29fba7d8df78353dca2315eeae0cd68c41d7185e6e9b0640f`，退出码 2。11 月 27 日的 120 条输入独立提供签名和槽，42 项失败分类有期望；整窗口没有独立成功经济分类和通知期望。11 月 21 日的独立正例另用 Solscan 原件及候选买入读入口核对，不能补到没有独立槽位的 Solscan 其余行。Gmail 层从 11 月 28 日受验 commit 至最新 commit 没有源码差异。唯一真实 Gmail 自测回执继续适用于未变化的 Gmail 代码路径。

**结论 PARTIAL，8766 NO_GO。** 钱包签名独立核对 341/341，已观察的合格买入 1/1。候选 Gmail 自发自收通过。两枚新 CA 完整工作流完成，免费双源仍缺全量持有人与原始池同槽。另有选定钱包的历史 ATA 补查上限和自然触发到收件 SLA 尚无完整验收证据。只读核对 8766 实际静态资源，继续匹配 `fd06df4fbbc25721e0a87a3721571f0dc34cca75`。没有切换现有端口或服务。

## 本机验收范围校正

早期记录把双来源全量持有人和池的同槽核对列入本机切换结论。当前按用户已确认的功能验收常规 CA 查询和 8766 切换，包括关键字段、来源、覆盖、时效和 Chrome 交互。双来源全量同槽归入可选深度对账，已有实测结果和缺证范围仍按上文存档。常规 CA 查询使用既有主 RPC 和行情源，原自动第二链上 RPC 的持有人复核和池联合读取从交互查询路径移除。离线验收器以 `OUTSIDE_OFFLINE_ACCEPTANCE_SCOPE` 表明本机切换须按实际产品验收单独判断。

既有免费来源优先。按既定功能范围读取来源提供的全部分页，限流、来源拒绝和来源上限如实记入相应字段。每个确需实源验收的新场景使用此前未测的 CA，旧样本用冻结原件回归。需要增加功能、来源、取证或部署条件时，先向用户说明用途、时间与免费额度影响，由用户明确决定。先前报告的通过结果仍限定在原测试环境和固定源码。本节只修正验收范围，当前版本的 Chrome 实测与本机切换状态以当次实际记录为准。

从干净候选 `df707e44e61026af4f5bd6f6be39af058c3ce51e` 的 `local-agent` 目录运行 `uv run --isolated --offline --no-project --with pytest==8.3.5 --with playwright --with numpy python -B -m scripts.accept_frank_rebuild --source-sha df707e44e61026af4f5bd6f6be39af058c3ce51e --chrome --allow-partial`，Playwright 指向本机已有副本。649 项 Python、230 项 Node、3 段隔离 Mac Chrome 均通过。常规 Python 阶段排除的 1 项 Chrome 专用测试在独立阶段通过。本轮运行沿用已有离线数据，真实 RPC 调用为零。输出 `PARTIAL`，发布原因 `OUTSIDE_OFFLINE_ACCEPTANCE_SCOPE`。

## 2026-11-29 按已确认的功能反查

本轮基线 `27b3e42d0478a9ccfb3340a568ca7bc2c76db0f3`，受验源码 `1c8adeacd4692dc989eb34ee7bb5e58e776b525d`。用[需求反查](FRANK_REBUILD_REQUIREMENTS_20261122.md)逐项对照实现和既有证据。

| 契约 | 本轮确认与修复 | 尚待实际验证 |
| --- | --- | --- |
| S01–S12、UI01–UI05 | 买入页仅收录可确认的 Solana Meme 主动买入。测试覆盖 BP 在通知入队前拦截、同笔独立成交腿、迟到补证不追发、追赶空态、按时间和 CA 查找，以及精简中文页面与美元显示。 | 候选含自动分类路径和时点美元计算。当前 Scanner 仍运行旧 SHA，未启用自动分类。缺可靠成交时点美元证据的交易仍留空。尚无候选 Scanner 自然触发至实际收件的时延结果。 |
| C01–C07、C09–C10、C12 | 核对中文叙事、独立 CA 认领、分池 K 线、成交与交易者、风险和来源口径。全局前十依赖主来源的全量账户及适用供应分母。 | 既有实源报告的全量持有人请求遇 429，对这些报告不能给出精确全局排名。已有主源证据足够的字段按原口径交付。 |
| C08、C11、C13 | 标准钱包补查沿用主源签名游标，继续读取同一派生 ATA 的第三页及后续页，回归在第三页找到买入、第四页读到空。切换 CA 时旧卡消失、迟到结果不可回填，原任务编号仍可取回。正式 Dashboard 入口启用既有分开的概览及钱包执行资源，共用原来源节流。 | 派生 ATA 补查只覆盖该地址来源窗口。两 CA 并发通过隔离 HTTP Chrome 验收，实际免费来源的当前时延以已记录实源版本为准。 |
| F01–F09 | 核对流水稳定翻页、全钱包余额入口、收藏和备注、原币 FIFO、迁移校验、多候选人与多钱包隔离、统一验收。保留[多成交腿回退结果](FRANK_F05_MULTI_LEG_ROLLBACK_20261128.md)。 | 新写端升级后，旧读端会少显示同签名的部分成交；迁移代码与隔离回退已有验证，目标服务器尚未部署实测。 |

在干净检出的 `crypto-300-profit-mission/local-agent` 运行，`FRANK_PLAYWRIGHT_MODULE` 指向本机既有 Playwright Core：

```sh
uv run --isolated --offline --no-project --with pytest==8.3.5 --with playwright --with numpy \
  python -B -m scripts.accept_frank_rebuild \
  --source-sha 1c8adeacd4692dc989eb34ee7bb5e58e776b525d --chrome --allow-partial
```

649 项 Python、231 项 Node、3 段隔离 Mac Chrome 均通过。Chrome 专用 Python 用例在浏览器阶段另过 1 项。Chrome 测试使用不同夹具 CA，含实际 Dashboard HTTP 入口。退出 0 表示隔离验收通过，统一输出为 `PARTIAL`，`source_intact=true`。未发起实源 CA、真实 RPC 或邮件。只读核对本机 8766 静态资源继续匹配 `fd06df4fbbc25721e0a87a3721571f0dc34cca75`，SHA-256 为 `89eecdfc40e78741d106f319fdc6bc647798be4d002c3d7277f6482e5810bf94`；运行中的 Scanner 健康记录仍为 `1f2c6afc28b9988eaacdc896562ff9a71b78f801`。

## 2026-11-29 新版 Scanner 实源回补与本机发布

受验及本机 Dashboard 源码 `a19e9c7a964a9ce24361a1dba98091ae7b3297b2`。上一版本 `fd06df4fbbc25721e0a87a3721571f0dc34cca75` 的 Dashboard 启动脚本已保留可回退副本。

- **新版 Scanner 实源回补通过。** 在隔离 SQLite 使用已配置的 Alchemy，按预先确认的 11 月 24 日 UTC 槽位窗口（从游标 473286875 到上边界 473307955 之前）执行候选 `Scanner.cycle`。14/14 个真实签名均持久化，槽位、链上时间和原件摘要与冻结账本一致，游标达到该窗口末端。两个 Mint 的三笔主动买入均通过原件核对与买入接口，无额外买入记录，outbox 为零。实测 1 次签名页、14 次交易读取，零重试，7.540 秒。实源回补是已发生交易的验证，当前时段自然触发与真实收件时延未验。本地摘要 SHA-256 为 `32c171884ac977563f7e417815df9973e6852384cc1e6b041857fde0a45a52f0`。
- **两个新 CA 的常规查询通过。** Mac Google Chrome `158.0.8127.38` 走实际 Handler 和免费来源，使用私有 Unix socket 隔离，不监听新 TCP 端口。两枚 CA 从实际新池列表选择，历史测试及已存报告未发现这两个地址。两个结果都绑定原 CA、池、周期和任务编号，有可见 K 线且买卖筛选生效。主链上来源用现有私有 RPC，链上独立对照状态为 `NOT_REQUESTED`。

| 首次验收 CA | 概览读回 | 切到 1 小时后读到近期成交 | 叙事和认领 |
| --- | ---: | ---: | --- |
| alidade · `GMazirEF2qizHL3CfwvoLtVuodG66pX44AZRLDetpump` | 4.929 秒 | 272 条 | 取得两条可读来源，认领只有链接 |
| TITTER · `A4eo78PyAGWKifurmq6Fu28eVroeeQAkTnyZGUFypump` | 4.886 秒 | 90 条 | 没有可读原件，认领只有链接 |

- **本机 8766 已更新。** 核对候选安装包与 Git 的 700 个文件；原端口返回的首页、JS 和 CSS 均匹配候选。按既有接口配置来源已核实的买入资格和美元观察文件。新页的 7 天筛选返回 3 笔，已有全部历史 34 笔，完整读回两页，BP 未出现。已有近 7 天历史中 1 笔有明确标示的同秒美元估算，两笔价格仍空白。已在用户 Chrome 验证两项入口切换，停留在「买入记录」。在用 Scanner 继续报告 `1f2c6afc28b9988eaacdc896562ff9a71b78f801`，服务进程相同，源码无漂移。
- **深查范围单独记录。** alidade 的隔离完整尽调沿来源页继续，钱包资金历史仍在读取。常规查询和部署依据上述两枚实源概览、行情、买入及本机验证。新版 Scanner 自动分类当前没有本机既有来源配置，真实的新币自动入列和真实投递仍未纳入本次本机 Dashboard 发布。

实际入口是在固定检出的 local-agent 下运行 `PYTHONPATH="$PWD" python3 -B "$PRIVATE_PROBE/validate.py" "$PRIVATE_PROBE"`，随后以 `node "$PRIVATE_TRIAL/live.cjs" "$FIXED_CHECKOUT" "$PRIVATE_TRIAL/state" a19e9c7a964a9ce24361a1dba98091ae7b3297b2` 驱动实际 Chrome。通过后执行 `python3 -B "$PRIVATE_TRIAL/release_dashboard.py"`，仅切换本机 Dashboard。Scanner 原件、配置和回滚备份保留本机私有目录。两份 Chrome 概览及行情事件摘要 SHA-256 为 `bdfe4757e83906b58389c35b205742642b69807810dd8ae003c596e517aaaa14`，安装及核对记录 SHA-256 为 `96b614e79877811560123a666614af5ea83070656472b596ce1e191d68b80403`。

## 2026-11-29 Scanner 续跑、重启和分类恢复

基线 `68a2171aadd93a9b08961a7d02110b5de85f50b0`，受验源码 `6a50d5f4a288e37e077c0aa66dc841b9fc0be88a`。

| 实际故障 | 修复及复验 |
| --- | --- |
| 检测状态写入失败时，旧代码已提交分类和游标。重启后再也读不到那一笔，检测状态永久停在 `RAW_PENDING`。 | 分类、检测状态及游标现在一起提交。注入 SQLite 写入失败时游标留在原处，重启复用已保存原件，恰好写入一条分类记录且不生成 outbox。旧账本中有相同钱包、签名、槽位及适用人物分类的检测状态在启动时修复。 |
| 分类源返回错 Mint 或不可用响应后，单次买入在来源恢复后仍会一直待核。 | 沿用既有 60 秒退避，允许无再次买入时恢复。旧账本相同失败状态也可恢复，只有完整 Mint 与分类证据校验通过时才确认。 |
| 缺少 Git 身份的启动目录会在退出前迁移旧账本。 | 正式入口先校验 Git 工作树和源码身份。回归证实此错误发生时账本字节与目录内容保持原样。独立备份的 `--check` 接口继续可用。 |

从实际在用 Scanner 以 SQLite 只读备份取得 1 个钱包、11,150 个已分类签名和 23 条 outbox 记录。候选服务入口在同一副本完整启动、退出、重启。传输固定在快照的已知头部，两个运行周期都以原游标续跑，未发现待处理原件。对游标、签名、成交、信号和 outbox 逐表校验，迁移前后记录一致，旧成交键迁移到逐腿索引。夹具截获通知调用，两个周期真实出站请求和本地投递尝试均为零。首次、重启摘要 SHA-256 分别为 `fe65cd7426f4f9b5b2f431add0bbef8bc8f4f1a100dc2b0579abf26e44897beb`、`0a0cb30afa8f76627ebc5f8f164c298a3c71bb5c0112d0129103ad8caa269d6e`。

从干净检查出的 `crypto-300-profit-mission/local-agent` 运行：

```sh
uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy \
  python -B -m scripts.accept_frank_rebuild \
  --source-sha 6a50d5f4a288e37e077c0aa66dc841b9fc0be88a --allow-partial
PYTHONPATH="$PWD" python3 -B "$REHEARSAL_DIR/rehearse.py" --prepare
PYTHONPATH="$PWD" python3 -B "$REHEARSAL_DIR/rehearse.py"
PYTHONPATH="$PWD" python3 -B "$REHEARSAL_DIR/rehearse.py"
```

652 项 Python、231 项 Node 通过，1 个浏览器专项未执行。本轮范围为 Scanner 和本机账本副本。统一验收输出 `PARTIAL`，`source_intact=true`。本机 Dashboard 继续使用已验收的 `a19e9c7a964a9ce24361a1dba98091ae7b3297b2`，常驻 Scanner 使用 `1f2c6afc28b9988eaacdc896562ff9a71b78f801`。已核实的本机资格文件可用于相应 Mint。新 Mint 自动发现依赖现有 CoinGecko Demo 入口，本机 Scanner 启动配置未启用该入口，也未配置所需密钥。新版常驻 Scanner 切换及自然买入到收件仍需实际运行验证。

### 真实原件的中断、续跑及二次重启

受验分支 HEAD `1638b6e7883cab9e5eab738d2270575d895288fc`，Scanner 源码和 `6a50d5f4a288e37e077c0aa66dc841b9fc0be88a` 相同。复用已核验的 11 月 24 日真实交易原件。隔离账本从真实槽位 `473286875` 的游标启动，走正式 Scanner 服务入口。第 8 次交易读取注入超时，随后的两次启动沿同一账本继续。

| 场景 | 游标槽位 | 已入库 | 原件待处理 | 实际动作 |
| --- | ---: | ---: | ---: | --- |
| 读取超时 | 473295679 | 7 | 7 | 停在最后一笔成功持久化的交易，未执行通知阶段。 |
| 重启追平 | 473305800 | 14 | 0 | 只读取剩余 7 笔，14/14 个原件和槽位均与冻结数据相同，3/3 笔已核实 Meme 买入可读。 |
| 二次重启 | 473305800 | 14 | 0 | 已到头部，无新交易读取，3 笔买入和空通知队列保持一致。 |

在固定检出的 `local-agent` 依次运行 `PYTHONPATH="$PWD" python3 -B "$PRIVATE_REPLAY/replay.py" interrupt`、`catch_up`、`idle`。运用已存交易响应和隔离通知替身，外部来源调用、实际投递及新增通知均为零。三段摘要 SHA-256 依次为 `e866228bf85354a4ebb4ab2f9ffa6e5757db8df4ba4ef86ff4f2f66c3b778a4a`、`ee7403369ab696a898969a0f4427290e5ad7ebc742d521c4f9651a35546f2b5b`、`47d86a7cc3d58682275cb92ffa0c2ba3b4a0db649ac4d4810dad3d842cbd446c`。已再次核对运行中的旧 Scanner 及本机 8766。当前启动环境缺 CoinGecko Demo 配置。

### 保留新增多成交腿的回退核查

候选 `1638b6e7883cab9e5eab738d2270575d895288fc` 用现有合成交易夹具经 Scanner 暂存同签名、同 Mint 的三条成交腿。用三份隔离复制件分别启动候选、回退候选 `a19e9c7a964a9ce24361a1dba98091ae7b3297b2` 和当前常驻版 `1f2c6afc28b9988eaacdc896562ff9a71b78f801` 的 Ledger 与 Engine。当前常驻旧版读到签名并将其标为已处理，模型成交数却为 0。候选与回退候选均保留三条成交腿，并按同签名聚合为一条模型事件。各自第一次处理一条，第二次为零；游标、成交、原件和既有投递记录摘要一致。检查表完整性及外键通过。

实际运行命令为 `PYTHONPATH="$CHECKOUT/crypto-300-profit-mission/local-agent" python3 -B "$PRIVATE_ROLLBACK/rollback_probe.py" <latest|fallback|legacy> <SHA>`，使用现有夹具生成隔离原件，网络和通知已阻断。三个结果摘要 SHA-256 分别为 `75c8eeae73536c5712509509b15b7485b0b968118d8b7bf93ba50dabd534b6d7`、`1afaa55970b390644b88940bd35d6d5db4e8da3955259b809da3fae72f5bc068`、`ba0ae541d22cc6c40ce9b5a3f92b3e2df90fba7764f454be9cbfb5a5c9ae9938`。若新版已经写入多成交腿，应保全已升级账本和新原件，用具备多成交腿读取能力的回退版本接手。上线前仍需绑定同一现有 Scanner 锁、现有私有 RPC、账本和真实资格文件，确保单实例。运行态切换未执行。

## 2026-11-29 常驻 Scanner 切换与验收

按用户明确授权，仅切换本机现用 Frank Scanner LaunchAgent，保留同一账本、原件目录、排他锁、人物配置及通知规则。使用已验证的本机资格文件和既有私有 RPC，沿用本机 8766 Dashboard。运行版本从 `1f2c6afc28b9988eaacdc896562ff9a71b78f801` 切换至 `1638b6e7883cab9e5eab738d2270575d895288fc`，和已验收代码 `6a50d5f4a288e37e077c0aa66dc841b9fc0be88a` 的 Scanner 源码一致。可保留新增成交腿的兼容回退版本为 `a19e9c7a964a9ce24361a1dba98091ae7b3297b2`。

停旧进程前后用 SQLite backup 保留独立副本，两份摘要均为 `029e5817edede132a5a210fbf2ef45371f71f59e50087aff71e261fb8fb6cafb`，完整性及外键检查通过。随即加载同一 LaunchAgent 的新版配置。首轮从停止时完整游标读起，槽位 `475146451`，无积压或缺口。核对新进程单实例、实际工作目录、固定 SHA、两轮真实成功轮询、Dashboard API 状态 `LIVE` 及无源码漂移。此后只读确认链上滞后、原件待处理和模型未处理均为零。

| 实际内容 | 切换前 | 切换后 |
| --- | ---: | ---: |
| 已分类签名 | 11,150 | 11,150 |
| 成交 | 242 | 242 |
| 信号 | 18 | 18 |
| 通知队列 | 23 | 23 |
| Gmail 已验证投递 | 5 | 5 |
| 本地已接受通知 | 17 | 17 |
| 近 7 天买入页面 | 3 | 3 |

现有行的交易原件引用、关键身份、Gmail 消息 ID 与内容摘要保留。既有已投递记录的状态、回执和尝试次数一致，逐腿成交索引已生效。切换窗口没有新增买入，真实买入到收件的耗时没有样本。既有规则由新版继续执行。未登记 Mint 的自动分类因本机没有既有 Demo 配置继续停用。

实际按 `python3 -B "$PRIVATE_STAGE/cutover.py"` 运行。执行器 SHA-256 为 `84ec27c32efbb97fcb592783b4bff1627b448dec95dc966bb8cf6a15d7c63f70`，结果 `PASS`，摘要 SHA-256 为 `0acf3a37eab522f6a0af0b27a1b9c8667fabb4deea0ba5c397f31397c6f84f26`。切换后保留副本 SHA-256 为 `7b7bd14261e82cac878215f6afc35e52327f7ca6b260526b93ef443ce8ca68db`。Mac Chrome 已读回新版扫描器对应的 3 笔近 7 天买入。原端口首页、JS 和 CSS 摘要一致。

### 现有 CoinGecko 无密钥分类与自然买入观察

本机常驻 Scanner 继续使用 `1638b6e7883cab9e5eab738d2270575d895288fc`。启动配置、launchd 环境和当前环境均未发现既有 CoinGecko Demo 密钥。若按现有自动分类入口直接启用，现用账本的 51 个已买入 Mint 中有 43 个未被有效资格文件覆盖且不属于硬排除，会进入历史查询。官方说明无密钥访问为低频测试用途，共享 IP 配额，不适合定时生产轮询。 [CoinGecko 无密钥说明](https://docs.coingecko.com/docs/keyless-public-api) · [Demo 与无密钥接口目录](https://docs.coingecko.com/demo/reference/endpoint-overview)

固定源码 `ebb32d69f1c88da8b5760d9c49ee2cfcf889c870` 为既有一次性分类命令增加显式 `--keyless`，使用同一个按完整 Solana 合约地址查询的接口。沿用双字段地址校验、Meme 分类和原件校验，合格结果写入新建的本机私有证据文件。运行中的自动入口仍按既有 Demo 路径，未启用无密钥定时扫描。

- 先用 BONK、Fartcoin 两枚公开 Mint 核实无密钥 HTTP 200 和分类字段。再实际执行 `env -u COINGECKO_DEMO_API_KEY python3 -B -m mission_agent.signals.category_capture --keyless --output "$PRIVATE_OUT/evidence.json" MEW1gQWJ3nEXg2qgERiKu7FAFj79PHvQVREQUzScPP5`，现有读取器判定该完整地址为 `VERIFIED_MEME`。响应 SHA-256 为 `5b9519da6dca2ba913e9b8d03b64e2e40ae3a5dc93cfc56b0a725215a77acc24`。暂存证据 SHA-256 为 `8293cb786a09f36b6872e43538c437a509bace91d1985a36b75928a7a504c609`。公开样本用于验证分类接口。
- 执行 `uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -p no:cacheprovider -q tests/test_frank_category_capture.py tests/test_frank_auto_buy_category.py tests/test_frank_rebuild_delivery.py`，28 项通过。未改动常驻配置和通知路径。
- 自然买入验收以切换时的账本为起点。首轮观察新增签名 5 条，均为第三方代币账户创建或被动转入，成交和 outbox 无变化。下一笔主动买入分别核对完整交易身份、买入页、既有通知规则和实际回执。若按规则走 Gmail，以该笔通知的消息身份读取收件箱。自然买入及收件等待实际事件，本轮未发测试邮件。

### 2026-11-29 无密钥分类接入真实买入

源码 `29372972a957b9cd9ca28adff4fe5068cb1079ff`。Scanner 以 `--keyless-buy-categories` 启用既有 CoinGecko 完整 Mint 查询。首次启用保存当前成交行号。此后只从新增成交中选取签名、原件摘要和主动买入证明一致的 Frank 买入。硬排除、已登记、已明确分类或分类冲突的 Mint 不请求来源。收到正证据时写入既有类别回执，买入读端与原通知准入沿用该回执。分类处理在当轮通知评估之前，后到证据继续按已有规则处理，过往买入不补发。

每个新的待查 Mint 由实际买入产生。收到 404、429、异常响应或请求结果未知时，不在空闲轮询中重复请求同一事件。后续实际买入可再次触发。按来源退避保留尚未请求的新事件。初始化及空闲轮询无需外部分类请求。 [现有无密钥接口说明](https://docs.coingecko.com/docs/keyless-public-api)

固定 SHA 用 `uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy python -B -m scripts.accept_frank_rebuild --source-sha 29372972a957b9cd9ca28adff4fe5068cb1079ff --allow-partial` 执行，657 项 Python、231 项 Node 通过。本机现用账本的只读副本完成两次独立启动，11,155 条签名、242 条成交和 23 条通知队列记录保留，分类请求都为 0。隔离用例验证真实买入证明进入类别回执、前台及合格通知队列，外部投递由隔离替身阻断。

在 **13:27（UTC+7）** 用 `python3 -B "$PRIVATE_STAGE/cutover.py"` 启用现有常驻服务。单实例启动，两轮真实轮询通过，游标续在槽位 `475226865`，无滞后或积压。分类从成交行号 242 开始，待查 Mint、回执及请求均为 0。切换前后旧成交 242 条，通知队列 23 条，Gmail 已验证投递 5 条，8766 仍读到 3 笔近 7 天买入。已验证回退源码 `1638b6e7883cab9e5eab738d2270575d895288fc` 可以沿用现有账本和新增分类回执。执行器 SHA-256 为 `73988b75223013204a0aa859ce21adf2c2e708a10a4485ab6e818776feb097d2`，验收摘要 SHA-256 为 `dd93fbe8aa053d151cba5057e8a2d7697f87fc33e6fcf9c53a165c04237eaecd`。

本次上线窗口无自然买入。实际入列及通知收件须对应同一笔自然成交，样本尚缺。本轮未发测试邮件。

### 2026-11-29 分类等待与资金历史读取

基线 `3276598b15eca67903387b73418c0f9758884886`。候选源码 `27352a1825e0ca0439bbd92523629ec648a99e78`。

- 两只未登记的 Meme 有同轮符合原邮件策略的买入时，基线在补证第一只后评估两只。第二只在下一轮取得正证，距触发仅 31 秒，仍然没有邮件队列。候选为等待分类的新触发保存原签名和时间，取得同一买入、同一 Mint 的正证后按原时效、最新链上行为和准入校验入队。隔离回归验证分类前后重启、同轮已验证买入及时入队、重复处理无重复邮件队列，以及过期、404、429、明确非 Meme 和 BP 不能入队。此前已经最终拦截的历史信号仍保留。
- 在已有深查 SQLite 检查点以只读方式从 `reads.seq=1185` 沿签名页及其原件记录统计。199 页保留 199,000 条签名，检查点已经记录 198,560 次资金交易原件读取。将候选的判定应用到这些签名元数据，其中 140,618 条（70.82%）可省去原件读取，分别为 140,289 条 `InstructionError` 及 329 条 `InsufficientFundsForRent`。其余原件读取和全部签名、页尾游标保留。专项回归验证明确失败的页尾仍用于下一页，来源空页后停止，成功资金证据保留，缺少状态或状态异常的交易照常读取。70.82% 是该检查点所含资金原件读取的可省比例，整次深查的实源完成耗时仍未测得。旧检查点保留原有执行版本关联。
- 在 Mac 隔离执行 `uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy --with playwright python -B -m scripts.accept_frank_rebuild --source-sha 27352a1825e0ca0439bbd92523629ec648a99e78 --chrome --allow-partial`，`FRANK_PLAYWRIGHT_MODULE` 指向现有本机 Playwright Core。663 项 Python、231 项 Node、3 项 Mac Chrome 通过。Chrome 为隔离样本和本地测试服务，统一脚本结论为 `PARTIAL`。
- 候选以 `python3 -B -m scripts.frank_local_signal_service --check` 预检从运行账本取得的隔离副本，保留 11,156 条签名、242 条成交和 23 条通知队列记录。Scanner 最新读回游标无滞后、无待处理签名，自分类启用以来暂无新增成交，仍等待自然买入与实收回执。常驻 Scanner 和 8766 Dashboard 版本见状态页。

### 2026-11-29 分类等待版 Scanner 切换

16:50（UTC+7）按用户授权切到 `27352a1825e0ca0439bbd92523629ec648a99e78`。切换前在隔离副本对候选和回退版本 `29372972a957b9cd9ca28adff4fe5068cb1079ff` 均执行 Scanner `--check`，校验 SQLite 完整性、外键及现有游标。LaunchAgent 只改源码工作目录，以原账本、无密钥参数、既有来源和通知配置启动单一进程。首轮读回的起始游标与停稳备份一致，验收后游标槽位仍为 475298551，分类游标仍为 242。

两轮实源轮询正常，无积压或来源代码漂移。逐记录验证 11,164 条签名及已评估标识、242 条成交、18 条信号、23 条 outbox 与 5 条既有 Gmail 投递保留。8766 静态文件哈希保持一致，仍可读到近七天 3 笔已存在的买入。切换和验收环节无新增买入，无分类请求或测试邮件。停稳备份 SHA-256 为 `7c03c3bc33f04fb52d5d4891c11d34a85dd5d58abf4aa469904ef500fe9aff78`，执行器 SHA-256 为 `fd80830a281239a6a7bde4002f5a496aebc301e5f4c038735be604cfbb04af9d`，验收摘要 SHA-256 为 `20595787caff3d85c866a894cd3fb4a55313f8e58b51b3d0698c452e877bb46b`。

### 2026-11-29 分类等待版实源深查

Mac Chrome `158.0.8127.38` 通过隔离后端点击概览和 `standard/full` 完整尽调。固定验收 checkout 为 `28325bb10726769c4015b3caff0f0fd90c4f1a06`，运行代码与候选 `27352a1825e0ca0439bbd92523629ec648a99e78` 一致。沿既有 Alchemy 主 RPC 和免费行情，聚合请求数和耗时预算均为 `None`。

- 首个新样本 TITTER，完整 Mint `G1zFZfoXd7EY4GpgvBVuGgiDWTiZnDHLkRM9qASGpump`，未发现既有完整报告或任务。Chrome 概览 6.127 秒，完整深查 104.973 秒，任务 `077a243038fe46ea8150922e2caa453f` 终态 `DONE`，后台耗时 104.447 秒，73 次传输尝试。唯一持有人历史窗口读过 177 条签名后收到来源空页。主源全量账户枚举 HTTP 429，精确全局持有人排名不可用，报告为 `INCOMPLETE_EVIDENCE`。该样本没有确定可用的取得锚点，因此未进入资金历史阶段。落盘报告 SHA-256 为 `109ece9b71a10bab9f2575f822eead99d0921a11fa2de49a7c15832657d9e194`。
- 第二个新样本 Encice，完整 Mint `EL1U3hghsKtAtx8k1BA7cFbu5vdQJHBdsAQNVWn7moon`，Chrome 概览 4.913 秒，并读回 3 根一小时 K 线、192 笔成交。16:52:55 提交完整尽调任务 `6013c8edd3344891b3454a219485eafa`。截至 17:33:09，任务运行 2,414.347 秒、4,570 次传输尝试，第一个资金窗口尚未到来源空页。对冻结时点的持久化前缀，用候选的失败签名判定从 SQLite `reads.seq=665` 逐页复核。17 页合计 17,000 条签名，183 条明确失败均无原件请求，另 16,817 条均有原件请求，每页续游标与原页尾一致。仍在读第 18 页，整次耗时和发布结论待来源终点及最终报告。
- 对同一检查点继续只读核对。截至 18:53:26（UTC+7），深查运行 7,231.617 秒、14,450 次传输尝试。首个资金窗口已完成 57 页，57,000 条签名内 681 条明确失败均未请求原件，56,319 条其余签名均有原件请求，页尾续接全部核对。第 58 页仍在推进。本样本已核对部分节省原件请求约 1.19%。8766 发布预检通过，运行仍为现有版本，深查及真实买入收件验收未到结论。
- 19:04（UTC+7）按用户选择暂停 Encice 单次隔离任务。停止前约运行 2 小时 11 分钟，仍处于首个资金钱包。62 个已完成资金页保留 62,000 条签名，715 条明确失败免读原件，其余 61,285 条均发起原件读取，第 63 页已保存 684 条原件读取。同一检查点共保留 62,697 条来源读取记录和 15,779 次传输尝试。SQLite `quick_check` 为 `ok`，原任务 ID 在产品只读 GET 显示 `PAUSED`，`resume_available=true`，原代码与概览报告保留。执行器 SHA-256 `3d5e641572a4a80d8d095d2ae7c7e5dfd7031dbeb6848ff0703eb8481637ace6`，暂停回执 SHA-256 `0b28ef76a8852bdb6ba0f96b9cfaf34ad3e9b069af48e1f20f60b52ef07d6b9d`。未达到完成耗时验收，8766 继续既有版本。
- 用同一检查点在暂停前只读复算 60,589 笔资金窗口原件记录，44 笔满足目前的直接候选入账条件。最近的 SOL 候选在第 3 页，最近的 USDC 候选在第 40 页。这些入账与买入没有资金因果证明。当前耗时来自账户级历史扫到来源空页，不构成日常 CA 首屏、有限范围内逐笔核查或本次跳过明确失败原件的必要步骤。

### 2026-11-29 按所选钱包核对本币资金

实源采集与 Chrome 验收源码 `8794f1481b4ac582a8489a8a5f45fd4db3c523bf`，本机发布源码 `0fb23c230110c49ad4e4968ed616554510a459d4`。发布提交只纠正报告中已用来源、证据位置和待核范围的文字。发布执行器核对直接父子关系、`app.js` 哈希一致、除说明函数体之外的采集代码 AST 一致。四份已保存报告按发布源码重算，通过状态、原因及其它证据一致性检查。

- 所选本币代币账户继续读到来源空页，成功买入原件以 Mint、钱包、签名和槽位绑定。资金明细展示买入交易内可核实的原币支付或净流出。同槽候选保留。上游资金来源缺证时显示未核实。完整尽调保留本币持有人、交易与相关证据，付款从所选钱包明细进入。查询无钱包 Owner 全历史 RPC。
- 使用既有免费来源和 Mac Chrome `158.0.8127.38` 验证未测 CA JOHN（`J9tGaKEMVTxBoBYbfKrgNzSXjyEM8vy6jLauu1tzP3RY`）。概览、首个所选钱包、完整尽调均返回原任务报告，分别用时 4.918 秒、2.481 秒和 1,657.225 秒。首个钱包缺可核实买入，页面如实显示。完整报告 1,721 次传输尝试，覆盖 20 个本币账户和 6,670 条签名，19 个窗口收到空页。另一个签名窗口和全量持有人枚举分别受 HTTP 429 影响，报告标明覆盖缺口。行情源没有返回可用配对。核对 Chrome 日志和检查点，钱包地址签名请求与 `FUNDING_SCAN` 均为 0，无本地页数或总时间上限。主验收回执 SHA-256 为 `cc87aeb65184124824aabb239dab5eb1dffb039670dbbcf32f4a2defcc643d5e`。
- 复用同一份完整报告，仅补验一位已存在正例的普通持有人。Chrome 1.287 秒显示原交易及 0.001339 SOL 钱包净支出，7 条本币签名读到来源空页，2 次传输，钱包地址签名请求仍为 0，页面错误为 0。正例回执 SHA-256 为 `1363ec4a42c087dade97dd86a6dc1e55c1cd7ca75f840591e505b540eef585dc`。
- 对发布源码执行 `FRANK_PLAYWRIGHT_MODULE=<本机既有模块> uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy --with playwright python -B -m scripts.accept_frank_rebuild --source-sha 0fb23c230110c49ad4e4968ed616554510a459d4 --chrome --allow-partial`。664 项 Python、233 项 Node、3 项隔离 Mac Chrome 通过。
- 22:52 左右按用户授权切换原端口 8766。执行器 `release.py --source-sha 0fb23c230110c49ad4e4968ed616554510a459d4 --trial <实源验收目录> --supplemental-wallet <正例目录> --install` 返回 `INSTALLED_PASS`。安装后端口与三项静态字节匹配，Chrome 干跑回读买入 3 笔、历史全量 34 笔，15 份完成报告和 16 个旧检查点保持。Encice 隔离暂停检查点仍为 62,697 条来源读取记录，未续跑。Scanner `27352a1825e0ca0439bbd92523629ec648a99e78` 仍在运行，无滞后或积压，截至 22:52 暂无新主动买入、无测试邮件。执行器 SHA-256 `b2d20563778c4a09cd04d01c490af0dace57bc34bffdb8a6b920daff2b5ba0af`，本机发布回执 SHA-256 `74a0445473ee15ecb96f107877642f16caa38c877617be3534ee78d64a114c9b`。

### 2026-11-30 完整尽调签名分页候选

基线文档提交 `c9918fe706cff59e12a14651d0b55dbd7ea55b8e`（运行版源码 `0fb23c230110c49ad4e4968ed616554510a459d4`）；验收源码 `ef45a55fa84cac54f9e39ee430a98081c56355bc`。只将 `standard/full` 的本币代币账户历史每页从 12 提至 100（当前和已观察到的历史账户）。概览、单钱包、单独 ATA 补查、资金窗口、限额预设及交易原件读取策略不变；报表记录实际页大小。依旧按上一页页尾继续，短页不当作结束，只有来源显式空页才标记该地址窗口结束，失败不会伪装成空页。这不证明钱包终身历史。 [Solana 分页接口](https://solana.com/docs/rpc/http/getsignaturesforaddress)

- 在不可写的 JOHN 旧检查点上校验 7,270 条记录及哈希链，从真实保存的签名元数据构建本地分页替身，并走相同采集入口。原始 590 次签名页观察变为 104 次（少 82.4%）；20 个窗口的 6,670 条完整元数据及顺序逐条相同，保留 19 个显式空页和 1 个来源错误边界。生成的最大模拟页约 22.5 KB（行 JSON，不含传输封装）。旧检查点文件和读取绑定保持不变。没有发起真实 RPC；页数变化不能直接换算为耗时、调用账单或来源接受情况。
- 复查同批 6,670 条交易原件读取，仅 31 条在签名页有可确认的失败状态（0.46%），且原件逐条证实失败。本次保留这些原件及全部交易原件读取。下一步先核查原件的已存响应、缓存命中及批处理回退；不把分页减少直接写成整单数倍提速。
- Mac 隔离：统一验收 664 项 Python、233 项 Node、3 项 Chrome 通过，另定向 138 项 Python 通过（与统一验收有重叠）。统一验收仍为 `PARTIAL`，生产发布 `NO_GO`。未触碰常驻 8766、Scanner 或原 Encice 暂停任务；新增候选的实源耗时、429 和覆盖未验收。

```sh
FRANK_PLAYWRIGHT_MODULE=<本机既有模块> uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy --with playwright \
  python -B -m scripts.accept_frank_rebuild --source-sha ef45a55fa84cac54f9e39ee430a98081c56355bc --chrome --allow-partial
uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy python -B -m pytest -q -p no:cacheprovider \
  tests/test_meme_source_end_history.py tests/test_ca_job_checkpoint.py tests/test_mission_control_dashboard.py \
  tests/test_frank_ca_scoped_analyzer.py tests/test_meme_wallet_cluster_pagination.py tests/test_meme_transaction_batch.py
```

隔离验收摘要 SHA-256：`ab80909f371c42985f4c984f6e37cadef52d370e20837a84783df2e87de409bb`。

### 2026-11-30 交易原件批量读取保护

基线 `f7ff1ea950cd8565e710bcc6740f6e999ce4b7aa`；候选源码 `521fabb276a6fda8a22db03c745ed5556dcdfb88`。完整尽调可选的交易原件批量读取仍为最多四笔。批量响应最多读 1 MiB 加 1 字节检测超限，不信任响应头声明；超限不解析、不缓存、不把任何项目视作成功，保留该次持久化传输计数，同一运行改走原有逐笔读取。逐笔接口及覆盖标准未改。隔离回归验证恰好 1 MiB 的合法批仍被接收、超 1 字节或更多均拒绝、按原顺序补读、检查点可无网络回放、已耗尽持久预算时不得补读或发布，以及批内单项 429 不影响其余合法项目。

- 对 JOHN 旧检查点及对应缓存只读复算：6,670 条有序原件观察对应 3,308 个不同签名。按候选 100 行签名页回放，四笔模式有 828 个模拟批次、6 个逐笔请求、3,306 个原件子请求，紧凑编码最大约 107 KB；1 MiB 保护未触发。八笔只作为对照：432 个模拟批次、6 个逐笔请求、同样 3,306 个原件子请求，最大约 192 KB。两组注入同一批内单项 429 时，均只额外发出一笔模拟补读并保留全部结果。少发 HTTP 批次不代表少读原件或降低配额开销，因此未加宽批量。
- 固定候选通过 668 项 Python、233 项 Node 和 3 项隔离 Mac Chrome（其中一项是本地测试 HTTP 页面）。交易原件专项 21 项包含在统一测试中。未访问实源或安装，未触碰 8766、Scanner 或 Encice 暂停检查点。真实样本耗时、覆盖和生产发布仍为 `PARTIAL` / `NO_GO`。

```sh
FRANK_PLAYWRIGHT_MODULE=<本机既有模块> uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy --with playwright \
  python -B -m scripts.accept_frank_rebuild --source-sha 521fabb276a6fda8a22db03c745ed5556dcdfb88 --chrome --allow-partial
```

### 2026-11-30 复用完整尽调中已核实的持有人余额

基线 `f12e1a017e9c19b1d36b5443df15c54904f5d0e3`。池身份发现后，如需单独计算持有人角色，复用同次查询内已核实的余额。证据必须绑定当前 Mint、枚举槽位及响应摘要，并达到本阶段所需槽位。证据缺失、校验失败或槽位不足时，保留一次必要的余额读取。池候选数量、持有人范围、各项显示口径和证据槽位记录保持。来源分页仍按实际页尾推进，来源空页才关闭窗口。

在隔离 Mac 工作树运行以下测试，228 项通过。已有余额证据满足要求时，池发现后没有再次请求余额。池槽位更新且旧证据较早时，只补一次余额；池角色扣减仍要求证据同槽。未发起真实 CA 查询，暂无新版本实源耗时。

```sh
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -q \
  tests/test_meme_source_end_history.py tests/test_meme_transaction_batch.py \
  tests/test_meme_special_roles.py tests/test_meme_holder_binary.py tests/test_meme_pool_holder_roles.py \
  tests/test_frank_ca_scoped_analyzer.py tests/test_mission_control_dashboard.py
```

### 2026-11-30 每枚 CA 单次实源验收与 Pump 曲线金库

使用 Mac Google Chrome `158.0.8127.38` 和隔离 Dashboard 实际提交。样本取自现有 GeckoTerminal 新池聚合的一次 GET，按本机及 Git 验收记录去重。每枚只依次提交一次概览、钱包和完整尽调，后端串行使用原有主 RPC 和免费行情源。耗时为浏览器点击到该任务报告显示。请求数为链上 RPC 传输尝试，含批次和重试，不含市场、叙事，也不是提供方配额计量。实源对照只测候选，旧方法按[查询路径与性能决策](FRANK_REBUILD_DESIGN_20261122.md#8-ca-查询路径与性能决策)评估。

| 样本 | 源码 | 概览 | 钱包 | 完整尽调 | RPC 尝试（概览、钱包、完整） |
| --- | --- | ---: | ---: | ---: | --- |
| INU | `464cf4d810da1718538b9bfda8a0331f1f448725` | 6.122 秒 | 2.477 秒 | 293.224 秒 | 6、3、455 |
| RIGBY | `464cf4d810da1718538b9bfda8a0331f1f448725` | 4.923 秒 | 2.472 秒 | 159.341 秒 | 6、3、96 |
| MONDAY | `20bba8c682357cd91d077cdeda407db115b0487c` | 7.336 秒 | 2.476 秒 | 106.343 秒 | 6、3、41 |

- 两枚概览均为零签名和交易原件读取。钱包各读选中钱包的一个本币账户并到来源空页，均未核实买入付款。完整尽调的 9 个和 20 个持有人历史窗口均到空页。全 Mint 持有人枚举两次均为 HTTP 429，各约 47.3 秒。不存在本地页上限截断或钱包通用历史扫描。
- INU 的开盘曲线地址读取 3 页，另将同一曲线已核实的 canonical Token-2022 金库误入个人持有人历史。错误阶段读了 17 页、1,592 条签名。开盘曲线读取是已有功能所需，金库个人历史请求应移除。RIGBY 没有可核实的 Pump 曲线，40 次签名请求均用于入选本币账户或它们的终止页。
- 修复 `20bba8c682357cd91d077cdeda407db115b0487c` 只排除当前已验证 Pump 曲线 PDA 对应的本币 canonical 金库的个人历史。余额、开盘、其他账户及不确定身份仍保留。以 INU 保存的真实报告输入调用当前选择逻辑，排除 1,592 条签名对应的金库窗口，个人历史传输为零。已存开盘仍有 1,226 条签名观察，开盘覆盖仍为部分。未重新提交 INU。
- 修复版 MONDAY 的概览零历史读取。钱包查一个本币账户并到空页，拿到原件但未核实付款。完整尽调保留原曲线开盘读取（15 条签名、2 页），已记录的 canonical 金库无个人历史读取，8 个其他持有人窗口均到空页。全 Mint 枚举仍因 HTTP 429 缺失，该调用约 47.3 秒。开盘没有核实创建交易。三个流程各只提交一次，实际覆盖标记为 `INCOMPLETE_EVIDENCE`。三枚的不同链上历史不能用来计算版本提速倍数。
- 一次精确源码离线专项命令通过 172 项。统一固定 SHA 验收的 Python、Node 和三个隔离 Chrome 场景全部通过，整体记录 `PARTIAL`，其真实钱包、真实来源和投递项由相应证据单独验证。

```sh
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -q \
  tests/test_meme_source_end_history.py tests/test_meme_special_roles.py tests/test_meme_transaction_batch.py \
  tests/test_frank_ca_scoped_analyzer.py tests/test_frank_ca_launch_flow.py
FRANK_PLAYWRIGHT_MODULE=<已安装的 Playwright 模块> uv run --isolated --offline --no-project \
  --with pytest==8.3.5 --with numpy --with playwright python -B -m scripts.accept_frank_rebuild \
  --source-sha 20bba8c682357cd91d077cdeda407db115b0487c --chrome --allow-partial
```

浏览器／来源原件留在隔离状态。脱敏核验汇总 SHA-256 为 INU `283d993fae660744c6b103ff41e9aefa33a098e5cee71371a9f9a8c8e92498a9`、RIGBY `da0151981476b3c55fe9dd2464eb4e337c604006b00f999ef406d66de0078d84`、MONDAY `06805d1d69f27c5dd9598124fd9086bd182c27ce94cc65711232538211cf23d3`。

本机 8766 验收 `INSTALLED_PASS`。按已授权范围，从 `0fb23c230110c49ad4e4968ed616554510a459d4` 切换到 `20bba8c682357cd91d077cdeda407db115b0487c`。先用发布器 `release.py --source-sha 20bba8c682357cd91d077cdeda407db115b0487c --trial <MONDAY 验收目录>` 完成预检，再加 `--install`。核对唯一 8766 监听、服务源码目录和静态文件哈希，安装后的 Chrome 买入页读到 3 条近期记录，全部历史 34 条。原有 15 份完成报告和 16 个检查点校验通过，旧检查点按源码版本保留。Scanner 仍是 `27352a1825e0ca0439bbd92523629ec648a99e78`，无滞后与积压。截至 09:51（Asia/Bangkok）未出现切换后的自然买入。发布器 SHA-256 `f75a007f55c1b327a6bba9bdc5ba94a5800e1c212dfa8979ffe27258152799f2`，安装回执 SHA-256 `26d3ef45a6c1f6c134e15f0529eeda3a9a52177ced5ee356ae538d4283f55444`。

### 2026-11-30 全量持有人 429 与钱包买入付款

- INU、RIGBY、MONDAY 原检查点的持有人枚举分别用时 47.269、47.270、47.282 秒，最终均为 Alchemy HTTP 429。旧单来源传输最多六次，前五个默认退避累计 46.5 秒，吻合记录的时长。旧检查点没有逐尝试响应体或响应头，无法从这些记录确认本账号触发的具体限额。 [Alchemy 吞吐说明](https://www.alchemy.com/docs/reference/throughput)
- 现有免费账号的 V2 请求此前已记录 HTTP 400 和免费档不可用。本次新 CA JENSEN 上的中间候选 `68a40d9c263e9e19f3b78ae371e50819bdea5b9c` 又收到 HTTP 400，约 0.112 秒。最终路径移除 V2，使用原 `getProgramAccounts`。对没有较长 `Retry-After` 的 429 只短等 1.5 秒重试一次，来源若给更长退避则结束本字段读取并遵守来源冷却。仍在同一来源按显式 `pageKey` 继续，不用部分结果给出精确排名。分页跨槽单列。 [原方法的分页说明](https://www.alchemy.com/docs/solana/accounts-db-infra)
- 钱包原件缺的是交易证明路径。CA 研究已接入直连 Pump `buy_v3`、`buy_exact_quote_in_v3` 的 SOL 支付，以及直接 Meteora DBC `Swap2` 的 WSOL 支付。每笔绑定签名钱包、所选 Mint、协议指令组、金库和实际付款。原始币种和金额保留，Scanner 分类、通知投递和原交易数据保持。离线从旧检查点走现有钱包分析入口得到 INU 0.81 SOL、RIGBY 0.0001 WSOL 和 MONDAY 0.0232 SOL。指令费用、账户开户款和无关转账未计入。 [Pump V3 指令说明](https://github.com/pump-fun/pump-public-docs/blob/main/docs/instructions/TRADE_V3.md)
- JENSEN 在 Mac Chrome `158.0.8127.38` 只提交一次概览、钱包、完整尽调，用时 4.918、1.272、112.191 秒，RPC 尝试 6、3、167 次。完整尽调 19 个本币账户窗口均到空页。实源回执的全量排名仍不可用，钱包当时未核实付款，保存了已读原件。原件显示五个签名人同一交易分别直接买入，给这次待修路径提供了独立指令组，未重新访问这枚 CA。
- 最终选择钱包自己签名的指令组，并逐组绑定五笔到账和共享金库余额差。以保存原件离线验证 JENSEN 支付 `2.999457722 SOL`，没有混入其他四人的付款、独立开户款和链费。旧三枚的付款回放继续通过。隔离 Chrome 加载当前静态资源和 JENSEN 回放输出，展示金额及原交易链接。
- 本轮整体为 `PARTIAL`。只在固定中间版本运行过上述一次新 CA 实源。最终版纯离线复验，因此没有新的免费全量持有人成功样本。本机 8766 保持已验收的 `20bba8c682357cd91d077cdeda407db115b0487c`。JENSEN 实源回执 SHA-256 `de5422797b01465543c42d2290131afb02cf124ea203505d2ae0ef98bfed41f8`，脱敏查询范围汇总 `5d4465726f20ac46958f39c7bbed2db6e088b34ef3670e5f6b44f1bae3921ab4`。

最终代码定向复验 239 项通过。在 `crypto-300-profit-mission/local-agent` 执行：

```sh
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -q \
  tests/test_meme_holder_ranks.py tests/test_meme_source_end_history.py \
  tests/test_meme_history_context_classification.py tests/test_dbc_history_payment.py \
  tests/test_meme_special_roles.py tests/test_ca_job_checkpoint.py tests/test_frank_ca_scoped_analyzer.py
```

### 2026-11-30 固定 109013e2 的 AMD 单次 Chrome 实源验收

在精确源码 `109013e2d9646c7ce720a0ce548340ed0b49dbda` 上，使用 Mac Google Chrome `158.0.8127.38` 和隔离 Dashboard，选用未出现在既有验收记录的 AMD。通过相同现有来源只提交一次概览、一次所选钱包和一次完整尽调，页面错误为零。以 `node live.cjs <固定检出> <隔离状态> <SHA>` 实测，随后运行 `python3 -B audit.py <固定检出> <SHA>` 与 `python3 -B check_scope.py <固定检出> <验收根>` 核对浏览器日志、报告和原始检查点。

| 任务 | Chrome 点击到报告 | 链上 RPC 传输尝试 | 实际覆盖 |
| --- | ---: | ---: | --- |
| 概览 | 16.990 秒 | 6 | 返回报告，没有启动历史扫描。 |
| 钱包明细 | 2.477 秒 | 4 | 当前本币账户和派生 ATA 共两个地址窗口到来源空页，读到一笔成功交易。付款显示为未核实。 |
| 完整尽调 | 50.744 秒 | 40 | 九个本币账户窗口到来源空页，另按既有路径读取 Pump 曲线开盘。精确持有人排名不可用。 |

标准 `getProgramAccounts` 的实源 HTTP 429 在 **1.741 秒**后结束该字段读取，页面显示「来源限流，未取得完整持有人排名」。上述 50.744 秒包含完整尽调的其他阶段。地址窗口没有触发本地页数上限，未读取钱包通用历史。精确全 Mint 人数和排名仍缺证，不以已读账户样本代替。

钱包付款项未通过。保存的原件（槽 `475684281`）显示钱包签名，Pump `buy_exact_quote_in_v3` 同一调用组将目标代币转入钱包新建并初始化的 Token-2022 账户，钱包直接向曲线付 **0.342843638 SOL**。付款、开户及链费之和与钱包实际扣款一致。按 `createAccountWithSeed` 的钱包公钥、seed 和 Token-2022 程序重算，收币地址与原件一致。该地址并非标准关联代币账户，固定候选的严格 ATA 条件在核对付款前排除了此笔。只读探针仅在内存放行该条精确地址约束，其余原有证据校验通过。正式钱包页面仍未显示该笔付款，未修改测试源码或重发 CA 查询。

产品结论为 `PARTIAL`，未触发本机发布。覆盖不足的 429 符合本轮允许条件，钱包真实付款漏识别是未通过项。当前 8766 仍运行 `20bba8c682357cd91d077cdeda407db115b0487c`。隔离浏览器流程回执 SHA-256 `1cd5957f5c4d49cbcca28b3d66aeae028ee0c72613131ae65ef5265d423e046c`，查询范围汇总 `ef25136870af7a8999296b7aff5ef81802a476c603a2dcce259cdae03cf678b7`，付款原件规范化 SHA-256 `4dd8df01b1a7134f00f8522138aad8d81231f93022490570897328a8abdd976e`。

### 2026-11-30 非关联收币账户与 HELIDROP 单次验收

固定产品源码 `ef258918ab7e373db8abf10c2380422e5ec852a1`。Pump 钱包买入允许经原交易证明归属的非 ATA 收币账户。既有账户核对前后 Owner、Mint、Token Program 与精确余额变化。交易内新建账户核对签名钱包创建、种子地址重算、开户款和正确初始化顺序。曲线金库、同指令组的代币到账及直接付款仍须分别吻合。发现冲突的换权或额外代币指令时保留未核实。 [Solana 种子建账与代币账户初始化](https://solana.com/docs/core/programs/builtin-programs) · [代币账户初始化说明](https://solana.com/docs/tokens/basics/create-token-account)

AMD 用 `python3 -B` 加载只读检查点，通过正式钱包分析器依原顺序回放全部四次读取。其中一条交易原件恢复出 `342843638` lamports（`0.342843638 SOL`，`INSTRUCTION_BOUND_PAYMENT`）。开户款与链费独立，未再请求 AMD。覆盖新建和既有非 ATA、错误派生和归属、错误付款及相关协议的 149 项离线测试通过。

```sh
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -q \
  tests/test_meme_history_context_classification.py tests/test_dbc_history_payment.py \
  tests/test_frank_ca_scoped_analyzer.py tests/test_meme_source_end_history.py tests/test_meme_holder_ranks.py
```

使用同一份已存免费行情聚合快照选择未测 CA HELIDROP。Mac Chrome `158.0.8127.38` 在隔离环境只提交一次概览、一次钱包明细和一次完整尽调。执行 `node live.cjs <固定检出> <隔离状态> <SHA>`，随后用 `python3 -B audit.py <固定检出> <SHA>` 与 `python3 -B check_scope.py <固定检出> <验收根>` 保存范围和时长。

| 任务 | Chrome 点击到报告 | 链上 RPC 尝试 | 实际结果 |
| --- | ---: | ---: | --- |
| 概览 | 7.336 秒 | 6 | 正常返回，无历史读取。 |
| 钱包明细 | 2.491 秒 | 3 | 页面展示 `0.001187146 SOL` 钱包净支出和原交易链接。金额按同签名原件复算，一个账户窗口到来源空页。 |
| 完整尽调 | 137.614 秒 | 145 | 19 个本币账户历史窗口均到来源空页，Pump 开盘证据仍部分覆盖。 |

标准 `getProgramAccounts` 在 **1.735 秒**后最终返回 HTTP 429，Chrome 显示「来源限流，未取得完整持有人排名」。未触发本地页数上限，未以已读范围代替全量排名。HELIDROP 验证现有钱包净支出显示和实际链接，修复的非 ATA 直接付款路径由 AMD 原件回放验证。隔离 Chrome 页面错误为零。验收回执 SHA-256 `4737f56f55f882f8c6c06a518a8bd617a5e7f1b6bf23079c0921752f61c10306`，范围记录 `5b037d0dbc2d41e34d55c907c3a3ac559841cf3ad477da6dc2a4b05673c01b8a`。

本机发布 `INSTALLED_PASS`，实源全量持有人覆盖 `PARTIAL`。发布器 `release.py --source-sha ef258918ab7e373db8abf10c2380422e5ec852a1 --trial <HELIDROP 验收目录>` 完成预检，再加 `--install` 切换原端口 8766。核对监听与运行源码、3 项静态资源、15 份原报告和 16 个原检查点。安装后 Mac Chrome 实际读取 3 笔近期买入、完整历史 34 笔。Scanner 仍为 `27352a1825e0ca0439bbd92523629ec648a99e78`，无积压。截至 15:01（Asia/Bangkok）未观察到自然新买入。发布器 SHA-256 `2206bd20bf8c8c939f76b4dff265ffbd527bf31f6516716913b98da02c9f9265`，安装回执 `fa629413cbe022f4b4d8dfb35790adbeae2f3a87ff6f3839aadceaa2c74b4477`。

### 2026-11-30 区分来源限流与空页

验收基线 `ce9042371791c51f819abd9641c6b22392723066`；候选源码 `7ca81625e673399281eb4460f962ddc5d0bbcecd`。历史签名窗口或全 Mint 排名读取以已确认的 `HTTP_429` 或 `RPC_RATE_LIMITED` 结束时，报告注明来源限流。来源错误仍保持未完成，保留已核实的签名数和页尾游标；不标成来源空页、不补全排名、不自动增加请求。普通超时及非标准错误仍按现有规则显示，不暴露服务地址或错误正文。

- 只读核对旧 JOHN 检查点，两条最终错误分别为 `getProgramAccounts` 与 `getSignaturesForAddress` 的 `HTTP_429`。本轮未修改旧报告。合成回归通过原检查点读取路径离线复现同类错误，保留已读前缀与游标。页面渲染回归验证排名未核实、未知错误内容不泄漏。
- 81 项定向 Python 通过。固定源码：668 项 Python、234 项 Node、3 项隔离 Mac Chrome 通过。Chrome 验证现有产品入口、没有外部写入。未安装、未重启、未发起真实 RPC，统一验收保持 `PARTIAL` / `NO_GO`。此改动不判定账号吞吐或月度配额的具体原因。

```sh
FRANK_PLAYWRIGHT_MODULE=<本机既有模块> uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy --with playwright \
  python -B -m scripts.accept_frank_rebuild --source-sha 7ca81625e673399281eb4460f962ddc5d0bbcecd --chrome --allow-partial
```

### 2026-11-30 Pump V3 开盘与 Meteora DBC 买入

基线 `3299b545490adcd02f31b887fcf33f04155ca4dc`，实源采集版本 `18e5ce5434b07d0039ea9d0158b29b1a46dd6b19`，最终本机发布源码 `b56857b349e1da74c732563ba282b4104724933e`。

- **开盘回放。** 使用 INU、MONDAY、JENSEN、AMD 四份冻结检查点运行正式开盘入口。原件读取全部命中，开盘交易未核项分别从 9、13、268、8 降到 0、2、10、2。前三枚恢复同笔发行及买入中的发行证据。新版 Pump 成交需核对签名钱包、Mint、曲线金库、直接代币调用及数量。新实源记录中出现的两种尾值各有回归，其他尾值继续保持待核。
- **Scanner 回放。** 同一份 RIGBY 冻结原件经 Scanner、临时 SQLite、V1 和买入列表正式读端贯通。已核买入支出 100,000 lamports，得到 247,238,997 个代币最小单位，手续费 5,412 lamports 单独记录。相邻原件仍为被动转入。两笔签名仅一笔成交，重启后原件请求、重复入库和通知入队均为零。沿用已有的 Meme 准入与通知规则。
- **一次实源 Chrome 验收。** 从既有免费行情快照选此前未测的 Pump.fun 代币 SA。Chrome `158.0.8127.38` 实际提交一次概览和随后的完整尽调，分别用时 4.902 秒、33.896 秒，RPC 尝试 6、40 次，页面错误为零。六个本币历史窗口到来源空页。持有人全量查询返回 HTTP 429，页面标明覆盖。开盘报告保存 62 条签名和原件。
- **最终候选回放。** SA 原件暴露四笔 `BuyExactQuoteInV3` 的 25 字节格式。最终源码在同一组只读输入上从原报告的 7 行恢复到 11 行开盘买家，Chrome 逐行核对金额及原交易链接。62 条签名保留，发行槽位一致，全部回放读取命中，外部请求为零。开盘仍有 14 项交易证据待核，报告维持 `PARTIAL`。真实采集回执 SHA-256 `b450de5bfede274bccc02e28480193c09cca8b1bce36ca2c68d8a37bbca74852`。最终只读回放回执 SHA-256 `53221c0f1c8229f770b2b7684627bc40a9bf421a84f88703de43d3824c6c81a1`。

在 `crypto-300-profit-mission/local-agent` 运行固定源码验收，**692 项 Python、234 项 Node 通过**。真实 Chrome 与离线 Chrome 回放另按上述实际执行记录。

```sh
uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy python -B \
  -m scripts.accept_frank_rebuild --source-sha b56857b349e1da74c732563ba282b4104724933e --allow-partial
```

**本机更新通过。** Dashboard 原端口 `127.0.0.1:8766` 单监听，实际 Chrome 读到 3 笔近期买入。保留 15 份历史报告和 16 个检查点。Scanner 使用现有标签从原游标 `475690436` 续跑，两轮轮询正常、无待处理。切换前后的 11,306 条签名、242 条成交、18 条信号、23 条队列记录和 5 条历史 Gmail 回执逐项校验一致。原账本、原通知策略及去重记录继续沿用。Dashboard 回执 SHA-256 `994e87934b3b06f3648aafd66a07cc0619d3fcbb71063939910b078160ac05f6`。Scanner 回执 SHA-256 `1a693e7f5d294cd9fbf0ddac6c196d937ce51a1a45a039b88051654ea338b010`。截至 15:18（Asia/Bangkok），暂无自然新增主动买入，实际入列和符合原规则的收件待真实事件。未发送测试邮件。

### 2026-11-30 路由交易地址与开盘买家

代码基线 `1b2bf4914dd590b362ea4539f8851245ff7091a3`，原本机 Dashboard `b56857b349e1da74c732563ba282b4104724933e`，本次发布 `72c790f8965b3f0fa091a54f52c13dda23ee341c`。只读复用 SA 的原采集报告、检查点及回执。全量持有人仍按原报告中的 HTTP 429 标注覆盖。

- 14 笔前版未归类原件中，6 笔为旧版 Pump 路由买入，6 笔为同一地址的路由卖出，2 笔为可识别的费用归集。旧实现从外层签名地址查找成交人，漏掉程序调用授权的实际交易地址。新版仅对已核实形态绑定 Pump 指令、Mint、曲线金库、实际代币账户 Owner、同一调用内的转账权限及数量。买入另核对同一调用内的 SOL 付款。开盘按实际交易地址计数，外层签名人和最终控制人没有由此归属。已核实的开发者卖出不受影响。 [Pump 指令定义](https://github.com/pump-fun/pump-public-docs/blob/main/idl/pump.json) · [Solana 跨程序调用](https://solana.com/developers/docs/core/cpi)
- 基线回放复现新增的 5 个正例失败。最终对相同 62 条签名回放，解析错误从 14 降为 0，保留来源空页，开盘状态为 `OK`。六笔买入归并为一个新增交易地址，Chrome 显示 12 行，金额与原交易链接逐条核对。Chrome 离线回放以实际 HTML 与 JS 字节核验「交易地址」表头。零 RPC、零缺失回放读取、零页面错误。回放回执 SHA-256 `0ab19c3000fd0ef8f5e20a09fdfe051ceb74aee9e18146cc7b4f909032867837`。
- 固定源码运行统一验收，703 项 Python 和 234 项 Node 通过。专项 68 项开盘回归通过。

```sh
uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy python -B \
  -m scripts.accept_frank_rebuild --source-sha 72c790f8965b3f0fa091a54f52c13dda23ee341c --allow-partial
```

本机 `8766` Dashboard 更新通过，单监听，保留 15 份历史报告和 16 个检查点。安装后在 Mac Chrome 从实际 `8766` 读到 3 笔近期买入并切换主要视图。Scanner 继续运行 `b56857b349e1da74c732563ba282b4104724933e`。截至 15:52（Asia/Bangkok），待处理为零，尚无自然新增主动买入。实际入列和符合原规则的邮件核对等待真实事件。未发送测试邮件。发布回执 SHA-256 `5f3ebad4016373cc918645f4dd7b32ac40f990b4d85bbdb04ffe89dde0b32192`。

### 2026-11-30 跨 CA 开盘回放与修复

源码基线 `55f36f2009520f470b88d6380be20624da65af14`，原本机 Dashboard `72c790f8965b3f0fa091a54f52c13dda23ee341c`，本次发布 `230d36ac0bb7236000e93e10d3e45d767ed4f320`。以只读报告和原始检查点回放 11 个其他 CA 的 13 份开盘记录，排除 SA。原始分页输出保留。本轮使用的两份旧截止槽区块原件来自档案，按请求、槽位、任务身份和响应摘要复核。

| CA | 现有基线未解析 → 候选 | 冻结开盘结果 |
|---|---|---|
| TITTER | 3 → 0 | 恢复签名付款与第三方收币、程序地址买入及卖出。买家地址 22 → 24。 |
| XBULL | 3 → 0 | 三笔签名付款发往第三方收币账户。买家地址 7 → 8。 |
| JENSEN | 1 → 0 | 恢复 PumpSwap 调用 Pump 曲线的原生 SOL 买入。前 70 仍为 70 个地址，新增交易地址第 19，狙击地址 19 → 20。 |
| HELIDROP | 1 → 0 | 恢复带已核实尾值的 `BuyV3`，前 70 仍为 70 个地址。另有一个地址同槽两笔买入，展示可核实的同槽观察，首笔金额留空。 |

四份候选均为开盘 `OK`。第三方收币路径按已确认的实际付款地址归属。同一调用必须绑定付款、金库和收到代币的账户。嵌套原生 SOL 交易核对实际程序交易地址。PumpSwap 曲线路径还核对父子指令参数、共同账户、付款、代币转账及目标余额变化。 [Pump 指令定义](https://github.com/pump-fun/pump-public-docs/blob/main/idl/pump.json) · [PumpSwap 指令定义](https://github.com/pump-fun/pump-public-docs/blob/main/idl/pump_amm.json)

其余八份可完整回放的档案保持开盘 `OK`。一份旧 Agency 档案保存 60,000 条签名后缺下一页，沿用不完整状态。另一份已保存的 Agency 档案有 162,347 条签名及来源空页，开盘结果保持 `OK`。Chrome `158.0.8127.38` 在离线环境核对四份修复报告的 172 行地址，逐条核对可明确绑定的 171 行金额和原交易链接，页面错误与业务请求均为零。跨 CA 回执 SHA-256 `6639a7288e305399ea170bfb82150df3fc94e8662becbe514a4e5cb964cb187b`，Chrome 回执 SHA-256 `33259dce0d9cb0df7c16b479424105ae732834377276f393b3982e25af380ee8`。

固定源码统一验收 **726 项 Python 与 234 项 Node 通过**，开盘专项 91 项通过。

```sh
uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy python -B \
  -m scripts.accept_frank_rebuild --source-sha 230d36ac0bb7236000e93e10d3e45d767ed4f320 --allow-partial
```

本机 `8766` Dashboard 更新通过，仍为原端口单监听。已保留 15 份报告与 16 个检查点。安装后的实际 Chrome 读到 3 笔近期买入，两个主要视图切换通过。Scanner 仍运行 `b56857b349e1da74c732563ba282b4104724933e`，截至 16:01（Asia/Bangkok），正常、无积压，尚无自然新买入。实际入列和按原规则应发邮件的收件检查待真实事件。本轮测试邮件为零。发布回执 SHA-256 `c34d62ff0522f08d6d386971409ad686f678f543331931f5cd33e84854a8bc9b`。

### 2026-11-30 主 RPC 与买入美元补证

CA 主源与规划校正在 `9371b2142b4f7ec610f510cec72ad0f31f6d6def`。启动包装器显式关闭公共 Solana RPC 备用。CA 工作实例只接收已配置的主端点，检查点提交绑定主端点，新的独立缓存目录不复用旧多源缓存。测试把备用配置注入真实任务入口，再验证 CA 客户端只接收主端点。全量持有人 HTTP 429 对应字段只记录实际覆盖。双来源全量同槽核对为可选研究，旧 W14 规划为历史记录。

当前本机 Dashboard 源码 `1c71810aad9b96955618f9bccec65cc3863e7b73`。买入页在有已核实原币付款且缺既存美元证据时，按付款币种和原交易 UTC 秒合并请求现有 Kraken Spot Post-Trade 接口。有效的同秒市场成交支持花费和买入单价的美元估算。空秒、相邻秒、价格冲突等缺证显示「—」。正常页面读取以外的被动访问只读缓存。 [接口文档](https://docs.kraken.com/api/docs/rest-api/get-post-trade)

下列命令从 `crypto-300-profit-mission/local-agent` 执行。主 RPC 核验为 77 项通过，固定发布源码的补证专项为 56 项通过，统一入口为 744 项 Python、234 项 Node 通过。默认入口的浏览器用例独立于上述 Python 统计。本轮统一入口的未提供实源验收阶段仍为 `PARTIAL`。

```sh
bash -n scripts/install_mission_meme_launchd.sh
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -q \
  -p no:cacheprovider tests/test_frank_ca_job_rpc_budget.py tests/test_ca_job_checkpoint.py \
  tests/test_mission_control_dashboard.py
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest \
  -p no:cacheprovider -q tests/test_frank_usd_source.py tests/test_frank_historical_usd_tick.py \
  tests/test_frank_build_usd_evidence.py tests/test_frank_rebuild_buys.py -k 'not browser_default_entry'
uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy python -B \
  -m scripts.accept_frank_rebuild --source-sha 1c71810aad9b96955618f9bccec65cc3863e7b73 --allow-partial
```

- **隔离 Mac Chrome 158.0.8127.38。** 使用真实 Dashboard HTTP 处理器和模拟 Kraken。四笔买入中，同秒且共用价格键的两笔显示美元估算，来源空秒与相邻秒各留空一笔。模拟来源三次请求、真实来源请求零、页面错误零，隔离账本摘要一致。回执 SHA-256 `3d3cc2f1a10783d74f58da26b29db8095fe490691af27f5a6d438188bbc4eaac`。
- **本机安装。** 单监听 `127.0.0.1:8766`，读取运行环境确认 `SOLANA_RPC_PUBLIC_FALLBACK=0`。保留 15 份历史报告和 16 个检查点。Mac Chrome 读回实际买入页并切换到 CA 查询再返回。CA 查询页只验证导航，本轮未提交真实 CA 作业。安装回执 SHA-256 `ab4cad6c2a3b19f707987f53590f5887b7c97fce50882600e0352ea076bc9cf0`。
- **本机实际补价。** Mac Chrome 一次打开最近七天买入页，三笔记录保持一笔既存估算、两笔留空。有付款证据的一笔完成补查，保存并验明一份来源原件，结果为 `NO_TRADE_IN_SECOND`。页面正常结束等待，未用现价补填。回执 SHA-256 `a930c1081a544ec4e9ba9333ad4a7dd74b07a18a1a4f2ab7bd6479f69be277b4`。
- **自然买入。** Scanner 继续运行 `b56857b349e1da74c732563ba282b4104724933e`。截至 16:19（Asia/Bangkok）只读检查无待处理原件、无模型积压，未观测到新增自然买入。待出现真实买入，再核对入列和按原规则应发的邮件。本轮测试邮件为零。

### 2026-11-30 买入美元补证并发保护

基线 `560b78c1f9d83cd4b66c90f86b62f950e989b9a2`，固定候选源码 `3a5500d0d421a99508917231bfdda4cc42c60525`。多页或多个页面同时打开时，Dashboard 补证全局最多保留 30 个不同的待处理币种与成交秒，计入已开始的请求。重复观察合用既有任务，超限观察由之后的同页面读取重新排队，当页优先按买入显示顺序处理。未完成或缺证仍留空。不改变买入排序、分页、原币付款、估算规则、Scanner 或通知。

用阻塞的模拟来源复现多页争用：已有请求占满时，反复读取其他页面没有额外传输；释放后再次显式选入，第三个观察才发送，并能读回缓存。另验证过期的失败记录会清理，补证被推迟也不改变分页游标。固定候选的统一验收通过 **746 项 Python、234 项 Node、3 项隔离 Mac Chrome**。只用模拟来源，本次没有请求 Kraken，没有更换本机 8766，也没有实测自然买入送达；发布门槛仍为 `PARTIAL / NO_GO`。

```sh
FRANK_PLAYWRIGHT_MODULE=<本机既有模块> uv run --isolated --offline --no-project --with pytest==8.3.5 --with numpy --with playwright \
  python -B -m scripts.accept_frank_rebuild --source-sha 3a5500d0d421a99508917231bfdda4cc42c60525 --chrome --allow-partial
```

### 2026-11-30 历史真实买入隔离回放

用本机常驻 Scanner 对应的固定源码 `b56857b349e1da74c732563ba282b4104724933e`、实际部署的通知策略和已保存原件回放。目标是 11 月 11 日 UTC 的一笔真实买入。连同重建当时策略状态所需的上下文，共回放 27 份原件，逐笔校验归档摘要和身份。隔离台账只产生一条与目标成交匹配的买入，生成的通知身份与该笔存档的历史发件回执一致。

| 场景 | 结果 |
| --- | --- |
| 时钟设为历史成交附近，并模拟当时已有该 Mint 的 Meme 资格 | 原规则入队 1 封，内存替身模拟提交及发件回读各 1 次。重复运行新增买入和投递均为 0。真实资格原件取得于成交之后，提前可用为本轮模拟条件。 |
| 按本轮实际时钟重放，保留真实资格取得时间 | 对应买入仍入列。通知被历史时效规则拦截，邮件入队及替身调用均为 0。 |
| Mac Chrome 158.0.8127.38，固定本机 Dashboard `1c71810aad9b96955618f9bccec65cc3863e7b73` | 真实买入接口通过 Unix socket 读取隔离账本。「全部＋CA」显示 1 条对应买入，CA、成交时间、原交易链接逐项匹配。该夹具缺成交时点美元证据，两项美元值均为「—」。外部请求、POST、TCP 监听和页面错误均为 0，隔离账本摘要未变。 |

第一条命令运行通知回归，42 项通过。后两条分别执行归档回放和 Chrome 验收。

```sh
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -q \
  -p no:cacheprovider tests/test_frank_rebuild_delivery.py tests/test_frank_gmail_delivery.py
(cd "$REPLAY_STAGE" && python3 -I -B replay.py)
FRANK_PLAYWRIGHT_MODULE="$LOCAL_PLAYWRIGHT" node "$CHROME_STAGE/accept.cjs" \
  "$DASHBOARD_CHECKOUT" 1c71810aad9b96955618f9bccec65cc3863e7b73 "$REPLAY_STAGE"
```

最后两条命令使用 Mac 私有暂存区的归档与隔离执行器。Scanner 回放脚本 SHA-256 为 `789d1d35c6ed7bc874965ea3c205965de4761336127f85ecf0345ad3899d1dfe`。Scanner 与 Chrome 回执的 SHA-256 分别为 `9be2a7cefa56efefbca897516bf8a1de59f3c74cfac69393f40b4040b82c4478` 和 `ab5bf2e7c0fb1c315e3dde50942b326a9338be578f57729a527fb16b007c2724`。历史发件回执只用于核对当时的发件身份。隔离回放通过，实际新版 Scanner 的自然买入时延及真实收件仍待自然事件。未发送测试邮件，未写入运行账本。

### 2026-11-30 日常查询行情与买入翻页

规划反查以分支 `5b5dd04f66995199714d3735c2589e38730aff23` 为基线。固定并安装 Dashboard `bd132a4c514b05ed34837f61a26cca65c0d6c09b`，一并纳入已验过的美元补证并发保护 `3a5500d0d421a99508917231bfdda4cc42c60525`。现有隔离备份恢复与多候选人验证继续采用原回执。目标服务器的实际安装、续跑和回退待目标机器。已通过的历史买入回放沿用原证据。

| 使用路径 | 本轮证据 |
| --- | --- |
| 报价侧 Mint 从概览进完整尽调 | 固定候选的真实任务管理器、检查点和报告保存路径可复现首池无目标币价的场景。修复后标准概览转完整尽调及快速完整尽调均在同一来源预算内选到第二个池，从该池读取目标 Token 的报价字段。Mac Chrome 两个视图均显示同一参考价，图表首读同一池。 |
| 同池同行情周期的刷新 | Chrome 注入本机读取失败，保持上次图表并显示刷新失败提示。Node 另验证身份错误、换周期及旧响应迟达。 |
| 买入记录翻页 | Chrome 两页各一条记录，在加载下一页后各自补齐正确的美元单元格。共 4 次拦截 GET。Node 验证变更筛选或离开页面后的旧响应不会回写。 |

针对候选实际运行 **72 项 Python 与 7 项 Node**。Mac Chrome 158.0.8127.38 用固定静态资源和采集器输出查上述三项，无真实来源请求、额外 TCP 监听或页面错误。随后实际 `127.0.0.1:8766` 安装回读通过，使用原端口单监听，保留 15 份报告、16 个检查点，Chrome 被动读到 3 笔近期买入并通过两个主视图切换。运行环境的主 RPC 配置一致，公共备用关闭，Scanner 仍运行 `b56857b349e1da74c732563ba282b4104724933e`。截至 16:44（Asia/Bangkok），无待处理原件和模型积压，无新增自然买入。本轮未发测试邮件。

```sh
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -q -p no:cacheprovider \
  tests/test_frank_ca_scoped_analyzer.py tests/test_frank_ca_market_series.py \
  tests/test_meme_market_parity.py tests/test_frank_ca_job_rpc_budget.py
node --test --test-name-pattern='buy USD refresh|CA market refresh preserves|explicit market panel discards|older candle pages|market refresh explicitly attempts|reversed' tests/test_frank_ca_report_render.mjs
```

隔离 Chrome 回执 SHA-256 `b8efb892e72acdc29557c7c4e3e785471f9b9c924045ab6e46eaf30289b81779`。实际本机安装回执 SHA-256 `2c932ec0760febd1dd0c0a7a96dbb394e0aadc7a0e6858ed7911b8f7eca70cbc`。

### 2026-11-30 日常版式与两位有效数字

旧版本 `bd132a4c514b05ed34837f61a26cca65c0d6c09b` 的买入单价测试以三位有效数字为预期，CA 参考价、逐笔成交、K 线明细各用不同的格式。旧版 1200 像素宽时，末个行情指标折到第二排，390 像素宽时填充内容的 K 线起点在 1053 像素。固定修复 `09375dd3537fa18dbf7780bb67134a646fd47017` 统一单价格式，并把币名、CA、市场数字和走势图按阅读层次排列。桌面保留叙事侧栏，窄屏 K 线先于叙事。报告入口保持折叠。布局和格式均写入现行需求及设计。

- **同一组内容的隔离视觉对照。** Mac Chrome 158.0.8127.38 下检查 1440、1200、390、360 像素宽的 CA 空页、带内容的结果页和买入记录。390 像素时图表起点从 1053 移到 550 像素，1200 像素时从 538 移到 357 像素。无整页横向溢出，展开 K 线表可用 Tab 聚焦及方向键滚动，地址正文对比度为 15.45∶1。周期切换和成交方向筛选通过，空分页控件能隐藏。
- **价格与行为。** 参考价、逐笔成交、K 线坐标、提示和数据表以及买入价都以两位有效数字呈现。样例 `0.008319757381390525` 显示 `0.0083`，极小价显示 `1.2E-8`，总花费显示到美分，继续保存原始精度。仓库已有 Chrome 流程的 320、390 像素下键盘和移动端操作也通过。隔离阶段真实请求和页面错误均为零。
- **本机回读。** 已安装至现有 `127.0.0.1:8766`。实际提供的 HTML、JS、CSS 摘要与上述 Chrome 验收版本相同。保留 16 份报告及 17 个检查点，Scanner 版本及公共备用关闭状态保持。实际 Chrome 被动回读通过，本机原标签页已打开 CA 查询。

执行命令如下。Python 69 项通过，浏览器专用测试由 Node Chrome 入口运行。Node 单元和集成回归 238 项通过。

```sh
node --test tests/test_frank_ca_report_render.mjs tests/test_frank_ca_get_resume.mjs
FRANK_PLAYWRIGHT_MODULE="$LOCAL_PLAYWRIGHT" node tests/test_frank_rebuild_browser.cjs
uv run --isolated --offline --no-project --with pytest==8.3.5 python -B -m pytest -p no:cacheprovider -q \
  tests/test_mission_control_dashboard.py tests/test_frank_rebuild_buys.py -k 'not browser_default_entry'
```

Chrome 视觉对照回执 SHA-256 `a7734af6f6940be858d311b99988add37c3c866c8957c262e4ff4a055b8afb78`，本机安装回执 SHA-256 `20ff3afdc3e51525ae292cc600be27d3a3bb78c83ed9a4b8882f0c3512fec560`。

### 2026-11-30 CA 展开区配色与创建者布局

本机已从 `09375dd3537fa18dbf7780bb67134a646fd47017` 更新到 `d3c1f79823113ba05240a702fbff9ab736a20b8d`。报告的链上结论、覆盖数据、叙事证据和历史判断采用研究台浅色内容层，普通观察使用正文色。桌面结论依据为三列，窄屏依次排列。创建者地址单行省略，完整地址可复制，操作单独占一行。

- `node --test tests/test_frank_ca_report_render.mjs` 通过 223 项。
- Mac 的 Google Chrome 158.0.8127.38 使用填充的隔离数据，在 1200、390 像素检查展开内容、创建者地址、键盘焦点和横向溢出。结论正文和次要文字对比度分别为 14.44∶1 和 5.65∶1。真实上游请求和页面错误均为 0。
- 本机 8766 切换后核对实际 HTML、JS、CSS 的 SHA-256 和 Chrome 被动回读。18 份已保存报告与 19 个检查点逐一保留，其中 2 个为旧版本遗留的中断检查点。Scanner 版本和运行进程相同。

Chrome 验收回执 SHA-256 `867bd72a23dbdf67ca43a4154775addd58640f4612f97546b225652c19c2baeb`，本机安装回执 SHA-256 `85db4690cbe0cdbd7b74559218724e154200fe0bc0d770d071c28f9af45d3966`。字段、头像及交互盘点记录在 [CA 页面信息盘点](FRANK_REBUILD_DESIGN_20261122.md#9-2026-11-30-ca-页面信息盘点)。

### 2026-11-30 单币买卖、金额与精简查询

源码 `3f072f9a4dbe2adca6a910335bba3008e05d6a3f`，基线 `3e84456eb32eeee8618dc9293d8669cc680c5cfc`。已发布到原有 8766。

- **真实账本和原件回放。** 两页 34 笔买入与上一版在同一截止时点逐条一致，含金额、价格、游标及原币支付。对应的 34 笔归档原件中，26 笔 USDC 付款逐笔吻合，8 笔无法将付款归到该买入。美元字段有 3 笔原有的同秒估算，31 笔继续留空。按六枚不同的已买入 Mint 读取现有同币时间线，得到 34 笔买入和 18 笔已核实卖出。买入里有 5 笔再买，18 笔卖出中 11 笔有可核实的原币到账。
- **金额与收藏。** 所有显示金额采用整数保留和两位有效小数。核对 `1000.002333 → 1000.0023`、`0.0049 → 0.0049`、大额进位和高精度舍入边界。Mac Chrome 用真实临时 HTTP 服务检查同币买卖、原币收付和原交易。用隔离的真实存储验证收藏和备注保存后刷新回读。283 项 Python 和 253 项 Node 通过，另有两组独立 Chrome 浏览器流程通过。
- **实源 Chrome。** 一枚此前未在本机报告或验收样本登记过的 CA 查询一次。已配置的免费来源约 7.33 秒得到概览，代币图标实际加载。打开逐笔约 1.05 秒返回全部 262 条来源记录，262 条都带同笔美元成交额。首屏和历史回读均无逐笔请求，整个验收 K 线请求为零。历史选择回读同任务，不重新提交 CA。390 像素无整页横向溢出。
- **安装后。** Mac Chrome 从实际 8766 读取近期买入，打开真实同币时间线和收藏读取，键盘退出后切换主视图。已安装的 HTML、JavaScript、CSS 和收藏脚本摘要与验收版本一致。18 份历史报告和 19 个检查点原样保留，Scanner 进程和版本一致。

隔离 Chrome 回执 SHA-256 `9fc84c4cf89a8e34d360d14fbac298d7331643b6e1380d9f9562ecc335d6ee85`。实时 CA Chrome 回执 SHA-256 `08d00230a06236fe586c787217dee2ae8e76c82d788dbb23337e9663a420fea4`。本机发布回执 SHA-256 `127656ef69784d5cada360e7b3e3d972c4088bb8e1cac288a17fee4d06011034`。

### 2026-11-30 CA 叙事浮窗和首屏指标

本机 8766 已更新为 `7b2ecfd1102461d5c9e6ab5539be8f523b1f9fd0`。代币名称旁的叙事入口打开同一个浮窗，包含叙事、CA 认领和原始来源。移除语言选择和手动语言包流程，Chrome 已具备检测和翻译模型时可自动翻译。历史、展开按钮和选择框的文字居中，箭头使用统一尺寸，文字保持清晰的实色。

筹码与风险首屏并列前十持仓、开盘买家、狙击和合约检查。级别较低的前十证据显示「已读样本」，缺失的开盘指标显示「无数据」。持有人、开盘证据和链上证据等已有内容首次默认展开。近期成交区首次展开控件，用户点击「读取成交」才读市场记录。

254 项 Node 测试和两组隔离 Chrome 流程通过。Google Chrome 158.0.8127.38 在 1200 和 390 像素宽度回读原 Sukicoin 归档，核对十处内容展开和四个首屏指标。前十为已读样本 35.83%，开盘买家和狙击为「无数据」，合约检查为「未见活动权限」。CA 提交、行情逐笔读取、K 线和外部来源请求均为零。本机发布后在 Google Chrome 前台打开同一归档，并校验了实际提供的 HTML、JS 和 CSS。发布保留 18 份历史报告和 19 个检查点。

归档 Chrome 验收回执 SHA-256 `41fbcc2efa8e9b170ec7de89c6fa9fa862a4e0012bbd84cd1127d53a2a9ae79d`。本机发布回执 SHA-256 `d17bf72ab15ab83b180b9811ecc18e4abb28b295b5124cd57af842c928ba5886`。

### 2026-11-30 开盘数据与发射地址

Sukicoin 旧归档是概览，只有持有人样本，尚未采集开盘买家和狙击。原报告直接回读检查，没有重新查询。新版新增「查开盘与持仓」，只查目标 Mint 的持有人和已验证的发行曲线。完整尽调独立提交，按钮旁显示状态，继续保留当前结果。发射曲线和创建者使用清晰、可直接打开的地址链接。历史入口的紧凑列表点击条目即读回报告。移除了截图中的单独箭头按钮、叙事访问过程和重复的空报告说明。

新实测发现，旧 Pump 解析器拒绝了四笔指令末尾带 Jito 防抢跑标记的合法交易。修复保留核心账户、金额和转账绑定检查。保存的原件回放补识别两笔买入和两笔卖出。包含部分证据的旧版报告可显示已核实样本，未确认的 0 不显示为 0。

数据对照使用 [GMGN 中文说明](https://docs.gmgn.ai/cn/shi-shi-jian-kong-lao-shu-cang-ju-ji-shou-qian-70-mai-jia-chi-cang-chu-huo) 和 [GMGN 持仓指标说明](https://gmgn.ai/blog/what-to-check-after-finding-a-trending-memecoin/#how-do-you-check-whether-a-memecoins-earliest-buyers-have-sold)。前十的目标口径是排除池后十个钱包的供给占比。GMGN 同币页在 Google Chrome 返回 HTTP 403，本次只能对照公开口径。开盘买家查前 70 个独立交易地址，狙击按创建槽至其后三槽且排除创建者统计。两项现持有份额依赖可用的持有人余额。

Mac Google Chrome 158 用此前未验收的 CA `CST6aiTeqZ5kGNHTMDQycevNhGtkdmRuMngFA2AHpump`（りくくん）提交一次概览和一次开盘。概览 6.163 秒，开盘原始采集约 11 分 57 秒，21 个签名页全部属于同一条发行曲线。期间没有提交钱包明细或完整尽调，也没有发起逐笔市场或 K 线读取。持有人接口返回 429，前十显示已读样本 31.72%，开盘和狙击的当前持仓比例保留为空。

原始任务采集接近完成时，验收工作树已更新，源码绑定检查拒绝自动写入完成报告。固定发布源码 `ac47ec68809f572da8aac441bee7611ff26ebafe` 后，实际服务以同一次保存的来源记录回放并自动生成可读报告。达到截止范围消费 1,339 份交易原件，未新增网络请求，核实前 70 位买家、4 个狙击钱包。Chrome 用这份保存结果核对桌面和 390 像素宽度，并在真实隔离 HTTP 服务中验证完整尽调返回任务及按钮旁进度。230 项 Python、260 项 Node 和两组隔离 Chrome 用例通过。

已安装至本机 8766。真实本机 Chrome 复核买入、同币记录与收藏回读，部署前 18 份报告和 19 个检查点原样保留，新增概览及开盘报告各一份。Scanner 进程与版本保持。Chrome 数据回读回执 SHA-256 `fc7795f10e464c43851143321dc60997e2a7d210ff04f63f082b79cfb2728e3b`，本机发布回执 SHA-256 `61451add1e36906b5cd7aae78b70ea2447e3ec5cb7268ea03195c69d4fe26856`。


### 2026-11-30 同一 Alchemy Solana 主网换 Key 续跑

本机 8766 部署 `82f7f4fb7ea2e6d1cbcbbcf94bd0adccf5140e8a`。相同 Alchemy Solana Mainnet 的 Key 更换不重置 CA 续跑身份、RPC 缓存或新版钱包研究的来源标识。仍由当前 Key 发送新请求，历史链、币、范围和基础报告绑定按原条件校验。

138 项 Python 回归通过。隔离测试切换模拟 Key 后以原任务编号续跑，保存过的响应直接回放，首条未读 RPC 才使用新地址。本机实际确认新地址能读 Solana finalized 槽，安装前后核对 20 份历史档案和 20 个检查点，核验买入视图，Scanner PID 保持。

「りくくん」只恢复原完整尽调任务。迁移前验证了原源码、原地址、基础报告、1,247 条响应记录的哈希链及 437 次传输尝试，保留原检查点的独立备份。迁移只更新目标检查点的绑定摘要，保留查询和响应顺序。原来源的交易缓存及原过期时间合并到同一主网的缓存文件。

本机发布回执 SHA-256 `b6e0b54e561cc880807e1795366f394a910a08eb271eeb346fdd44e8c666346d`，本机迁移回执 SHA-256 `c4c67139c5eb877e773e83ffccd2ad0e612bbee898919d16741da5caa118f82f`。

续跑期间发现已在链上失败的签名也会触发原件请求，并发现旧检查点会把计划预读误算为必须回放的记录。修复版本 `4384eeb0d178c8e4de3db067b3f6ecd3d02dca06` 通过 159 项本机 Python 回归，并用同一检查点离线按序回放了 2,549 条读取，保留此前的 774 次传输尝试，本轮回放新增网络请求 0 次。下一条尚未读取的交易在已保存签名中标记为成功。本机 8766 部署后再次核验 20 份历史档案和 20 个检查点。同一任务继续读取实际需要的本币交易。

第二次发布回执 SHA-256 `061279db9a30be56b8ff10c8153fe0d13abe6d14d9e03c9e91021cbc4c9b1e42`，检查点回放回执 SHA-256 `ff982de574e8a7b0aa46567e915837e5e37256d8f8e9bed0e7e86e6271765dcb`。

「りくくん」原任务 `297ef66f25314d88959c37e5705c4109` 第二次从检查点恢复后实跑约 111 秒，进入 DONE 并按原任务编号归档。归档记录 2,878 次逻辑读取。本轮新增 293 条成功交易原件读取、0 条失败原件读取。本轮新取的签名页有 5 笔已标明失败，均跳过原件并继续按原游标分页。全量持有人接口仍限流，报告核对了 20 位持有人样本。完整报告的开盘字段仍有缺口，附带的已保存开盘报告保留此前核实的 70 位买家和 4 个狙击钱包。

归档报告 SHA-256 `abb2b20409fa73efbad60f2ae226b5e1bfa8ed014aea4f19d70726c0f38f9203`。

同轮移除整包 Python 源码指纹及地址登记文件字节哈希的续跑依赖。本机最终版本 `7041b91727ef03ba8333d551cb2ab1cefd98d7f4` 通过 294 项离线回归。无关代码修改与登记表重排后复用原响应，实际角色变更或 CA 回放版本变化会拒绝旧记录。再次部署后原任务仍为 DONE，按原编号读回内容一致，21 份报告和 20 个检查点通过本机核对。最终发布回执 SHA-256 `ab41f62fd172305621df3ee4f3181f82fe494384a507ea8321c9b71b94489e8b`。

### 2026-11-30 CA 报告版面与 Scanner 恢复

本机 8766 运行 `b4a2e01769bcf482677c1cc1612be27e50d719ce`。市值优先取行情市值，只有全稀释估值时以「估算」提示。行情总额按 K/M 等单位显示，金额和占比保留两位有效小数。移除重复的市场与通用覆盖说明，保留有数据的持有人、交易池、合约权限、钱包和证据链接。完整尽调显示阶段并保留当前概览。历史报告保留原观察时间。

209 项 Node 离线回归通过。本机 Google Chrome 158.0.8127.38 分别以 1200 和 390 像素宽度验证已保存报告的只读回放及隔离样例。覆盖市场值优先级、估算、金额进位、持有人多页、完整尽调进行中及完成状态、已选钱包和历史读取。浏览器里的查询 POST 由隔离样例提供，未触发真实 CA 查询。部署后核对实际 8766 的静态文件、买入入口和历史报告。

Scanner 已从原账本追平。旧进程长期持有启动时的 Key，本次受控重启读取已保存的现用 Key。账本从 11,327 条签名增至 11,334 条，游标前进，旧签名、成交、通知和 Gmail 投递记录核对无丢失。补采未产生新的实际买入，邮件收件仍按自然买入核对。

发布回执 SHA-256 `a19443698682f794a276a1b8ce33e99ba93a4fc6f13910d48b0ed9556c0c00e8`。

### 2026-11-30 CA 头像、叙事与前十持仓

本机 8766 部署 `9515fb59c26cb83acd7977187a8fab34a4d6f63a`。CRAWLNET 保存于 17:08 的报告缺少头像字段。头像补读以保存的 Mint、元数据地址和摘要为依据，经现有图片网关加载。没有图片时显示代币缩写。叙事在行情下方占位展开，筹码指标随之下移。

该报告的 63.82% 来自已读的持仓样本，当时全量排名返回限流。点击「查看持仓明细」直接打开十个地址、持仓和占比，切换「查看全部持有人」可查看该报告的全部 20 条样本。通用 CA 页面不提供钱包盈亏。

107 项 Python 和 209 项 Node 通过。部署后使用 Google Chrome 158 在 1200 和 390 像素宽度打开原归档，确认头像实际解码、叙事展开没有覆盖行情、前十和全部样本可切换。验收未重新提交 CA 查询。安装核对 23 份历史报告及 20 个检查点，Scanner 继续运行。

Chrome 验收回执 SHA-256 `41a0a3fc52ebdf1dac86e27237938bf7bc3880274025fa9307a741df72fd3dde`。本机部署回执 SHA-256 `dcf04641e5280346f11c5a69aede7bb6c4398ff7d32cf8fae8077ebee6b6c9fa`。

### 2026-11-30 CA 持有人钱包盈亏

本机 8766 部署 `fd91656d5d30cb3a55feecb8e27559eec8e9e72d`。点击持仓台账中的钱包地址后，使用现有主 RPC，只读取该钱包的目标 Mint 账户和相关交易。沿用来源游标和既有交易判定。原计价币下使用 FIFO，参考未实现盈亏使用同计价币的行情。缺证显示「—」。已有查询检查点保留原来的回放顺序。

368 项 Python、159 项 Node 通过。通过离线接口跑通精确钱包及 Mint、遗漏的当前非默认代币账户和买卖后余额核对，验证了 FIFO 和同计价币参考价。复用 7 份已保存的真实交易原件，读出一笔买入和一笔卖出的 SOL 实际金额，缺证的盈亏保持为空。现有 Google Chrome 窗口通过隔离的有值、缺值渲染与交互验收。验收只用了保存的报告和离线钱包样例，没有发送实源 CA 任务。

安装后核对 23 份历史报告、20 个检查点和实际 8766 静态资源，Scanner 进程持续运行。Chrome 验收回执 SHA-256 `5b53c666dd3e84bd73e426bd94685a02dd9280babc4e52e6c5d6d4c607d550c3`。本机部署回执 SHA-256 `6bda0250afe4ee7abca67c76573c534a5a5726bd67df02702dbba8225a5ce15d`。

### 2026-11-30 RSI 钱包盈亏实源验收

在用户当前的 Google Chrome 窗口通过 8766 提交一次 RSI 概览，从前十持仓第三行点击一个钱包一次。使用本机主 RPC 和既有免费行情。钱包任务约 4.6 秒。检查点有一次指定钱包和 Mint 的账户读取、一个本币账户的三页签名和 18 份交易原件。签名读到来源空页。任务范围只有该钱包的这枚币。

页面核实显示一笔买入和 2.5 SOL 付款。其余 17 份原件为同一钱包签名的 Pump `SellV3`，本币减少且钱包 SOL 余额增加。17 笔本币减少量与买入量之差精确匹配期末快照余额。当前钱包分类将这 17 笔标为未识别，卖出行缺失。均价、已实现毛盈亏和参考未实现盈亏显示「—」。这次实源验收发现卖出解析缺口。保留原件用于后续回放。

单次验收回执 SHA-256 `a9297efaf05ea7a230bfe5094df526a36312a39ff09f06edd4e93fbbddfaf034`。钱包报告 SHA-256 `3dbbc4927ee7edc1d6d1708b1e60fb8827e7fad96dfae746040ae42138ec584b`。

### 2026-11-30 钱包成交多 CA 回放门禁

统一验收入口现在可要求本机成交回放清单。以同一份原件清单对照 RSI、CRAWLNET、RIGBY、MONDAY 四枚 CA，共 22 份原件。旧源码在 17 笔 Pump 原生 SOL `SellV3` 上失配。候选识别 17 笔，方向、代币数量、计价币和对价逐笔匹配。回放还覆盖临时 WSOL 卖出、Meteora DBC 买入、Pump 买入和普通被动转入。

RSI 整份钱包明细沿保存的 22 条读取回放。1 笔买入、17 笔卖出，卖出收款合计 3.536338840 SOL，已实现毛盈亏约 2.437840648 SOL。余额与交易逐笔匹配，参考未实现盈亏使用原报告行情。现有 Google Chrome 以隔离端口核对候选的 18 笔成交和盈亏，并确认未识别变动时显示笔数且盈亏留空。

本次回放无实源 CA 提交。回放清单 SHA-256 `b63e4ae618cfeaaabe666f7733cb3b8b4a32752c6898304a6ef364617ac9cba3`。旧版与候选回执分别为 `89a14d56e77b6f5473060f4bddf74b6b3ba8bd26a8dec83698537a9931778bad` 和 `64b9834aa8b90add9bf45be8f44815eb469177a4737e622007aace19c5ad974e`。

统一门禁固定 `b32eaa4fc3c9e1cf543b6cc54d7b9bf3924dcf96`。843 项 Python、154 项 Node 和 22 份本机原件回放通过。统一入口发现四条既有页面断言仍针对旧版布局或金额格式，已保持相关行为检查并同步到现行页面。候选通过 Chrome 后切换本机 8766，核对 25 份历史报告和 22 个检查点，Scanner 持续运行。已保存的 RSI 原报告保留原采集结果。

统一门禁回执 SHA-256 `d7f88322a9c2486c3c67c20c182eff2452562e9d6b2fcf87e04bfa363eb3d6ce`。Chrome 回执 SHA-256 `76fcca037226b2bc38eed5f076b7030d5d9345ac5fed8e8c7b315af294084d1a`。部署回执 SHA-256 `7677ed2c77ab31eb1b5de31d6bb287b6c52f40e6caef7d214ad6e1fbd2e39e4a`。

### 2026-11-30 song 钱包单次实源验收

在用户当前 Google Chrome 窗口使用已安装的 `b32eaa4fc3c9e1cf543b6cc54d7b9bf3924dcf96`。新 CA song 的概览提交一次，前十持仓第一行仅点击一次。钱包任务 42.756 秒，按一个钱包及 Mint 取得一个本币账户。签名翻五页至源空页，47 份交易原件均返回。无完整尽调或旧 CA 重查。

页面显示零笔已识别买卖、21 笔未识别本币变动，均价、已实现毛盈亏及参考未实现盈亏为「—」。该地址被持仓表标为普通钱包，但由 Pump 官方描述的 Mayhem SOL 金库 PDA 可推导得到。已保存原件核实 26 笔程序调用里的 Pump 买入和 20 笔卖出。逐笔根据同一交易的成交事件和金库余额独立核算，20 笔实收共 2.603988341 SOL。另有一笔创建时划入 10 亿枚，无买入付款。26 笔买入被当前分类误判为被动收付，20 笔卖出未识别。 [Pump Mayhem 模式](https://pump.fun/docs/mayhem-mode) · [金库推导说明](https://github.com/pump-fun/pump-public-docs/blob/main/docs/instructions/COIN_CREATION.md)

46 笔正例加入扩展的本机回放清单。用已安装源码核对五枚 CA、68 份既有原件，原 22 份均匹配，新增 46 笔均失配。实源验收因此未通过。原件保留用于下一轮回放。

单次验收回执 SHA-256 `c13ccce802e982f3532d4c1fc0c637261bde2fd799984d04091f6cdd44c64d0a`。Chrome 回执 `e3dce7abe95c501a3937feb480a2de89548f06f8005c5f4b9fb2025f31f0d15a`。扩展清单 `3e49c8986575776960ce986a77cbeac92af432a699df92ca4347d5023389f7dc`。

### 2026-12-01 Mayhem 金库与钱包成交

本机 8766 更新至 `18f863fa835e51b4e815410b53afda3e6bb9361e`。按 Pump Mayhem 金库 PDA 标识持仓。普通前十排除金库，全部持有人可查看该地址和明细。老报告原件仍保留，读取时可按同一地址准确标识。

以 song 按需钱包的 53 条已保存读取重放。核对 26 笔买入共 2.679275515 SOL、20 笔卖出共 2.603988341 SOL、期末余额 1,057,043,876.361215 枚和零笔未识别本币变动。初始 10 亿枚为铸币划入，成本未知，持仓均价、已实现与参考未实现盈亏留空。链上事件、代币数量和 SOL 收付款逐笔匹配。旧钱包任务保留原解析版本。

同一门禁核对旧清单 68 份原件、SA 与 XBULL 的 92 笔 Mayhem 同类成交和 TITTER 的两笔内层交易。TITTER 的交易事件与钱包净流入流出含不同金额，保留两笔未识别，不归为被动转入或补算对价。方向、代币量、计价币及对价全部按原件清单核对。857 项 Python、155 项 Node 和 162 份本机原件回放通过。

现有 Google Chrome 窗口用独立回放端口打开保存的 song 概览，从持仓明细点金库一次。确认前十未计入金库，全部持有人显示金库及 52.85% 样本占比，46 笔成交均展示 SOL 收付款，盈亏留空。未重新提交旧 CA 或完整尽调。部署回读核对 27 份历史报告与 24 个检查点，Scanner 进程和现有 RPC 配置一致。部署后 Chrome 已打开本机 8766 的 CA 页。

回放清单 SHA-256 `e8ed2695cfd1aad8c20dccb91b632de2fbdaba5a708ac48d3955cb457c13d08c`。统一门禁回执 `80fedf86e77ca87b5127d8a8f5ba05cfba3d7af73bf2579ba39602bb16eeac0c`。Chrome 回执 `80d3d41d306fa29b868acb5b2b59d39fe1b42a13cf5bb3b1714643dfd7585dee`。本机部署回执 `7e09d45da4ed8bfcf23178229578b62ffd3ed9b6f21f2c9d66e99cdb69e23f0d`。

### 2026-12-01 开盘卖出、持有人总数与池储备

功能清单提交 `248b15069`。本机 8766 从 `18f863fa835e51b4e815410b53afda3e6bb9361e` 更新到 `ba2fa6684d6c81f3601aaefbeba03369088d58e6`。开盘采集按原范围记录该表买家在窗口内已核实的卖出。同一钱包、同一交易内的卖出数量合计。界面将卖出与余额变化分列，有证据时显示数量、笔数及原交易。持有人总数依据完整正余额 Owner 快照。交易池详情显示观察槽位和两侧链上储备。金额沿用现有格式。

「りくくん」回放按同一顺序消耗 21 页签名和 1,339 笔交易原件。除新增卖出字段外，开盘响应与旧报告一致。前 70 位买家中，31 位非创建者有已核实卖出，共 40 笔交易。隔离 Chrome 用同一个现有标签读回该投影和未改动的旧开盘报告，核对原交易链接、余额变化列和缺证空态。另一份保存的 Agency 报告显示 12,367 个持有人、两侧储备和观察槽位，前十明细仍能正常打开。无实源请求。

统一验收固定到安装源码，858 项 Python、158 项 Node、162 份钱包成交原件通过。部署后确认静态文件和买入入口，核对 27 份历史报告与 24 个检查点。Scanner 进程未切换。Chrome 同一标签已返回实际 8766 的 CA 查询页。

开盘回放回执 SHA-256 `e7a3e0766f4bb38dbe27e562332e9c46e5d496e7b6765ee88f3b6c719016070b`。统一门禁回执 `e6469c0cd5c442c564be42b7f7331d8f963fe8f8be836d29457ff6a2c6080755`。Chrome 回执 `6935d07706f4c25138b84507da8b55417f284b966479f24f0f66b8e07166cb3d`。本机部署回执 `cbbe33a7f877f64b9291d660603ced909db32d56330bd299a88ff9fc8ffee41f`。

### 2026-12-01 前十持仓的资料回退

本机 8766 从 `ba2fa6684d6c81f3601aaefbeba03369088d58e6` 更新为 `1fe17c950652fe26f2ae61404d4959542b258683`。song 已保存的最大持仓 RPC 原件在槽位 475854711 返回两笔正余额。对应 Mayhem 金库占 52.85%，Pump 曲线金库占 47.15%。全量枚举返回 HTTP 429。旧版普通钱包列表排除两个金库后显示「无数据」。新版在含金库样本中直接显示两笔实际占比，并可打开对应持仓行。普通钱包排名继续排除已证实的金库。

通用查询在解析钱包归属前保存原 RPC 返回的有效代币账户及余额。钱包元数据批次缺行时不做位置配对，角色缺失时保留已核实的归属并将未证实角色按未知标识。只有账户余额的报告显示代币账户和原始币量，归属与占比留空。普通查询路径无额外来源请求。

Chrome 隔离回读核对「りくくん」正常样本前十（31.72% 与十行）、song 含金库样本与两笔明细，以及用保存原件构建的钱包归属缺失样例。安装后的实际 Chrome 再从历史入口打开原 song 完整报告，看到两笔新展示的占比。没有新开链上查询。统一入口 858 项 Python、160 项 Node 和 162 份原件通过。独立持仓与范围回归 77 项通过。切换保留 28 份历史报告和 25 个检查点。

统一门禁回执 SHA-256 `91bc12d1b2152a1e43a0ef91091f635b9913df95065fa7fb6203456297afc33c`。Chrome 回执 `a3a6c632bb82986896784847169d86a68506fe54134932ac01a1113c336bcf4a`。本机部署回执 `d0f02b6ddef9c0fc5d1ddb1d64d0f28c0ed422e5c06be568016c65d84d6b9e0e`。

### 2026-12-01 供应量读取失败时的持仓

本机 8766 从 `1fe17c950652fe26f2ae61404d4959542b258683` 更新为 `3494a697dbc2fd3c87ebef2da2abf31af1ab643a`。常规供给、最大持仓、代币账户及钱包归属请求保持原顺序。供给 RPC 失败或缺少有效观察槽位时仍读最大持仓及对应账户，从可核实的 Mint 或持仓原件取得币量精度。报告保留来源返回的全部有效行。持仓和钱包可按币量排序，缺分母时占比留空。有有效全量枚举原件时同样保留枚举所得的钱包和数量，完整占比仍依赖供应量证据。

用 RSI、CRAWLNET、song 的既有检查点分别重放原样和只注入供应量 HTTP 429 的路径。四项读取的顺序一致，失败后继续使用三项保存的余额及归属结果。RSI 和 CRAWLNET 各保留 20 个正余额账户，song 保留六个账户记录，其中两笔为正余额。Chrome 在现有标签核对「りくくん」原前十为 31.72%，两个普通钱包样本各可打开十条排名和二十条完整样本，song 两笔金库仍显示原币量。三个失败样本的占比均为空。整个回放无新增 RPC 请求。

固定源码的统一入口通过 863 项 Python、161 项 Node 和 162 份既有钱包成交原件。定向持仓回归验证范围含概览、完整尽调、限流、无供应量槽位及保留超过二十条的输入夹具。部署后核对原买入入口、28 份历史报告、25 个检查点、Scanner 进程和 Chrome 所验静态资源。现有 Chrome 标签已回到实际 8766，读回原 song 完整报告。

三枚 CA 回放回执 SHA-256 `263f9f850eb7de2a37ff90c9e15c3c01cf49094a256536f1cc2caf9588cefcde`。统一门禁回执 `eda08955e8c40439fa36b6242b18df1a0a1cbc95608be48323acef0fc891d8f8`。Chrome 回执 `608a3243133f9a1625eeab179cfeb674a1ca8ede5a5c6defcf83728f8f9f30c9`。本机部署回执 `f19ffaea31b12acc5589164427e8375bdff04c5c24914d3e54d086a8fbae1d82`。


### 2026-12-01 两类 CA 持仓和美元金额

本机 8766 安装 `276563ea1c3f094b1704e00f7c8f7f0165cf68ea`，保留 28 份历史报告和 25 个检查点。Scanner 保持原进程及现有 RPC 配置。持仓表采用报告绑定的美元参考价，金额用 K/M 显示，缺价留空。部分代币账户无法归属到钱包时，仍可切到代币账户样本查看余额。后端消费原 RPC 响应中的 SPL / Token-2022 base64 回退格式，请求数量与原路径一致。

| 新 CA 样本 | 本次报告行情 | Chrome 前十 / 全部已读 | 首行金额 | 概览 RPC 调用 |
| --- | --- | --- | --- | --- |
| PENGU，大市值且持有人多 | 市值 $283.79M；主池流动性 $2.40M | 10 / 20 | ≈$31.64M | 7 |
| Mirumi，低流动性 | 市值 $3.33K；主池流动性 $2.87K | 10 / 20 | ≈$2.08K | 6 |

用用户已开的 Chrome 对两枚未测 CA 各提交一次概览，钱包榜标「已读样本」。两组前十的地址、顺序和金额逐行由保存的链上余额和报告报价复算。PENGU 的持有人数量分层参考 [Jupiter 公开页面](https://jup.ag/tokens/2zMMhcVQEXDtdE6vsFS7S7D5oUodfJHE8vd1gnBouauv) 的约 56 万人，应用内部使用原有数据源。

在同一 Chrome 标签回放这两份报告、song 原报告及以 Mirumi 为底稿构造的缺供应量和缺报价样本。后者可查看 9 条已归属记录和 20 个原始代币账户，缺价和缺分母的列留空。song 的原报告保留两笔正余额金库，部署后在 Chrome 从历史入口读回 `≈$1.42K` 和 `≈$1.27K`。回放通过保存报告进行，新增链上 RPC 调用为零。

统一门禁通过 899 项 Python、163 项 Node 和 162 笔已保存成交回放。持仓批次缺字段和数据冲突的回归已纳入统一入口。


### 2026-12-02 TAP2SOL 完整尽调与前十覆盖

固定源码 `80f86a9c3b106817093d3b0eb3f6743923eaeade`。用打开的 Google Chrome 在隔离端口为新 CA TAP2SOL 提交一次概览，再点一次完整尽调。概览后台耗时 6.567 秒，6 次主 RPC。完整尽调后台耗时 313.747 秒，430 次主 RPC 传输尝试，包含批量传输。保存记录中有 45 次签名页逻辑读取、1,324 次交易原件逻辑读取，共 1,321 个不同的交易签名。19 个钱包代币账户历史窗口读到来源空页。报告有 70 个开盘买家、11 个狙击钱包、可核实的主池储备。Chrome 读回「完整尽调已完成」。报告仍有全局持仓与少数原件覆盖缺口。

实测行情约 $21.35K 市值，主池约 $9.18K 流动性。Solscan 浏览器页面与 Jupiter 公开索引均显示 122 个持有人。现用主 RPC 取到 20 个代币账户，页面的前十样本显示 10 行，首行约 $5.21K。全量持仓 RPC 返回 HTTP 429，耗时约 1.76 秒。该样本的精确钱包前十未验收通过。App 继续使用既有数据源。另对同一 Alchemy 免费配置核对两个文档接口各一次，Top Holders 私有预览返回 401，DAS 按 Mint 取账户返回 503。两条探测路径均未接入 App。

离线故障回归覆盖最大持仓返回 429、普通来源错误、异常响应、确实空列表及任务预算终止。可以同时保留该任务已核实的其它资料和独立取得的排名。统一门禁通过 911 项 Python、164 项 Node 和 162 笔原件回放。同一份保存报告随后在隔离的无窗口 WebKit 回放。样本榜及模拟最大持仓 429 的页面通过，新增 CA 提交零次。候选代码已提交分支。精确前十验收尚未通过，本次未切换 8766。

实源报告 SHA-256 `287b90f59fb688a5ba51d7bc80c8ed5fcb31e6724373748a1bbd8f5249f73631`。

### 2026-12-02 随机新 CA 前十验收

先按市值与流动性分层。低流动性层取 DexScreener 目录中市值不超过 $10K、流动性不超过 $6K 的代币。成熟层取 Jupiter 活跃目录中市值至少 $100M、流动性至少 $100K、持有人至少 2 万的非稳定币。把已有保存报告和当天已经测过的 CA 排除，再从剩余的 5 枚和 9 枚代币各随机抽一枚。候选表的 SHA-256 为 `57e185ba6b6943a98d10e955cff7bf7d90884e3ff23c38eded28d97e4036059a`，抽样及原始响应保存在本机私有验收目录。

| 随机实源样本 | 抽样时行情 | 前十所需持仓请求 |
| --- | --- | --- |
| POINTLESS，`BZ3tMRgBkNaTCD52qLLAd8WFtMUnm7eR3vn5PXJWpump` | 市值 $1.48K，池流动性 $1.63K | HTTP 429，0.126 秒 |
| PUMP，`pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn` | 市值 $1.03B，流动性 $31.92M，目录持有人约 45.8 万 | HTTP 429，0.114 秒 |

两枚的 Mint 身份均由现有 Alchemy 获得。每枚只发一次持仓请求，服务端明确报告每秒计算量吞吐上限。没有取得可核对的持仓全集，实源排名验收未通过。 [Alchemy 的吞吐说明](https://www.alchemy.com/docs/reference/throughput)

候选代码在持仓枚举成功后按钱包合计全部余额，开盘与持仓路径只对足以判断前十的排名区间读钱包身份。隔离回归覆盖跨页拆分余额、并列次序、大量排除项跨批次、Mayhem 金库、身份数据缺失和早于请求槽位的异常快照。全量余额和原账户仍用于复算。TWEETCRAFT 的保存原件共 21,016 个代币账户、4,095 个有余额的钱包。离线复算十行地址、顺序及原始余额一致，合计占比 24.3036%。无窗口 WebKit 从历史报告入口显示十行和 24.3%，无新增查询。该回放仅证明候选的读取与展示路径。8766 发布验收仍待两个规模的实源排名通过。

### 2026-12-02 CA 全流程与同主节点持仓修复

用隔离的无窗口 WebKit，从候选目录随机抽中未查过的 BIBBLOOP（`Gma2G6Uc6ciGzbHPeQLuXakeQv7ZDCpb8bHjU1cKpump`），按页面入口提交，同一枚币依次走过概览、近期成交、开盘、钱包、完整尽调和历史回读。沿用原免费主 RPC。由隔离测试服务器运行，复用已保存的概览、开盘与检查点，未写入 8766 的报告目录。

| 页面步骤 | 实际结果 |
| --- | --- |
| 概览和近期成交 | 概览约 6 秒。显式点「读取成交」返回 300 行。 |
| 查开盘与持仓 | 原检查点续跑约 253 秒。原全量持仓方法记录 HTTP 429。读到 4,089 条曲线签名，用 561 次逻辑交易读取核出前 70 名开盘买家、8 个狙击钱包和 5 个捆绑信号。 |
| 钱包明细 | 旧报告第一行实际是主池，错误任务暂停并保留检查点。改用同报告中已核实的普通钱包，页面约 50 秒。只发起该钱包与 Mint 的账户查询，签名分页只涉及一个目标币账户。核出 99 笔买入、33 笔卖出，均有 SOL 对价。另有 6 笔仍缺分类证据的代币变动，均价和累计盈亏保持空白。|
| 完整尽调和历史 | 约 132 秒，197 次主 RPC 传输预约。指定槽位接口返回 2,173 个正余额账户，全部余额合计与同槽供应量一致。普通钱包前十逐行复算通过，合计占比 11.4113%，页面显示 11.41%。主池已识别为池。历史入口只读回同一任务 ID，完整尽调保存成功，交易与关系覆盖仍有缺口。 |

修复沿用原 Alchemy Key，先试指定槽位接口。只有余额合计等于同槽供应量才认定全部正余额已取得，否则沿用原全量路径。实际完整尽调没有为持仓枚举调用原 429 方法。用概览已保存的账户原件回放，主池只能通过实际池布局和对应金库的归属确认。离曲线代币账户只有在链上记录显示它自身就是本币账户的持有权限时才从普通钱包榜排除。 [Alchemy 指定槽位接口](https://www.alchemy.com/docs/chains/solana/solana-api-endpoints/get-token-holders-at-slot)

另从成熟币组随机抽取未查过的 PYTH（`HZ1JovNiVvGrGNiiYvEozEVgZ58xaU3RKwX8eACQBCt3`），抽样市值约 $392.6M，约 29.95 万持有人。指定槽位接口约 2.74 秒返回 10,000 个账户，覆盖供应量 98.5497%。在余额已高于全部未覆盖余额的 13 个地址中，只能核实 9 个普通钱包。这组证据未闭合普通钱包前十，仍需可取得完整持仓或能证明剩余余额不会改变前十的来源路径。完整实源排名适用范围未通过大币场景验收，当前 8766 未切换。


<a id="cbbtc-holder-acceptance"></a>

### 2026-12-03 大币持仓分页和断点恢复

从七枚未测过的大市值代币中随机抽中 Solana cbBTC，Mint 为 `cbbtcf3aa214zXHbiAZQwf4122FBYbraNdFqgw4iMij`。在内置浏览器提交一次概览并打开「查开盘与持仓」。主 RPC 沿本次返回的八个游标读至第九页。调试和最终界面复核复用了同一批保存原件。首次数据采集和随后修复后的浏览器回放分别记录。

槽位 476924177。索引返回 80,520 行，其中一个代币账户出现两次，列有不同的所有者和余额。只复核涉及这两位所有者的四个本币账户，逐一确认最后交易时点并剔除两条零余额记录。最终得到 80,517 个正余额代币账户，归并为 79,814 个持有人地址。余额合计 3,102.64064602 cbBTC，与该槽的供应量一致。

独立从九页原件复算后，逐行核对了报告中的 80,517 个账户、79,814 个钱包，以及内置浏览器显示的十行地址、金额和占比。普通钱包前十合计 1,531.02118921 cbBTC，占供应量 49.35%。按余额顺序检查到第 17 个地址，排除两个协议金库、四个有链上池证据的 Orca 地址和一个已登记交易所地址。Jupiter Lend 和 Hylo 金库按协议地址推导规则识别，适用于其他 Mint。[Jupiter Lend IDL](https://github.com/jup-ag/jupiter-lend/blob/7960a14a5a760abc41db3ed1395dc5cb56a1f8db/target/idl/liquidity.json) · [Hylo 地址推导](https://github.com/hylo-so/sdk/blob/c4a75b1af11a6a35aa1ae2402fc076af6ccd8263/hylo-idl/src/pda.rs)

| 排名 | 钱包 | 余额（cbBTC） | 页面持币金额 | 页面占比 |
| ---: | --- | ---: | ---: | ---: |
| 1 | `9DrvZvyWh1HuAoZxvYWMvkf2XCzryCpGgHqrMjyDWpmo` | 650.81333393 | ≈$35.53M | 20.98% |
| 2 | `BbHG9GvPActFGogv3iNrpDAj4qpXr8t3jF16uGxXcKci` | 591.59001031 | ≈$32.29M | 19.067% |
| 3 | `DEyNTagKtspx7b6eZHBvwMmFVKmmJLvCaM1mZNzu39Qm` | 86.92530175 | ≈$4.74M | 2.8% |
| 4 | `43DbAvKxhXh1oSxkJSqGosNw3HpBnmsWiak6tB5wpecN` | 63.58547181 | ≈$3.47M | 2.049% |
| 5 | `GyTLCfpmwSqE1zQVRtghASZexDjmEVHuYXuhnfwWLYxM` | 35.27589149 | ≈$1.93M | 1.14% |
| 6 | `DdZR6zRFiUt4S5mg7AV1uKB2z1f1WzcNYCaTEEWPAuby` | 26.41890238 | ≈$1.44M | 0.85% |
| 7 | `AgsYPSd9jQZEpbTMsvBWKdiAux3eyghdSY355QVHH9Hs` | 22.14765457 | ≈$1.21M | 0.71% |
| 8 | `6YUFuGBJEvdnn9DXKJscdX1KieCF1poUbRpGEDVcqrcL` | 19.89395113 | ≈$1.09M | 0.64% |
| 9 | `J3wSkQQRR4xDya7uY9S3UM1Y84oKbFZh8eUHM8qu6vk5` | 19.29702993 | ≈$1.05M | 0.62% |
| 10 | `sUoZLtUYHQSVPfkQRpaYKaBqxWbUs1rn72EZC6YUdVd` | 15.07364191 | ≈$822.8K | 0.49% |

保存原件回放另核对了一份完整单页的 1,611 个账户和原 PYTH 首批 10,000 行的游标。旧报告按原始余额重新计算后，有 1,749 个正余额条目可显示原先被舍成零的小额占比。离线断点用例在第二页报错后恢复，三次传输分别是首、次、次页。200,001 个账户的分批输入全部进入汇总。

本机保存的最终持仓报告 SHA-256 为 `59229e4aab36e16fc8da7ecda5c10916baecc3aede4210775707c66b65b46c92`。历史回读沿用原概览与持仓报告的对应关系。

2026-12-04，Dashboard 在本机 8766 从 `276563ea1c3f094b1704e00f7c8f7f0165cf68ea` 更新为 `4c0501c8cc08bec2c491e2ba2cb213e6bac30568`。安装后用内置浏览器打开「历史报告 → 查看此 CA 的历史 → 查看持仓明细」，读回 79,814、49.35% 和 10 个钱包，第十名显示约 $822.8K。现存 28 份历史报告、25 个检查点及 34 笔买入均保留，Scanner 进程保持运行。

候选 Python 全套（排除 browser_default_entry）3,429 项通过，20 项失败。逐项用父提交 `3e6d58657c148f5fd8d50482f6733fac4349c010` 在禁网环境复跑，这 20 项均以相同原因失败，涉及旧独立来源、历史扫描、无池角色及 HTTP 测试。两个 CA 前端测试文件共 168 项通过。本项实源范围是一枚此前未测的大币，断点和超过 20 万账户的情形用离线回归验证。
