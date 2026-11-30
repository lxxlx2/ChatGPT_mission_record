# Frank STATUS（当前功能分支唯一状态入口）

## 当前重做主线

现有分支 `codex/frank-rebuild-spec-20261122`。本机 `127.0.0.1:8766` Dashboard 正在运行 `b4a2e01769bcf482677c1cc1612be27e50d719ce`。Scanner 持续运行 `b56857b349e1da74c732563ba282b4104724933e`。本机切换核对了 23 份历史报告和 20 个检查点。 [CA 版面及 Scanner 恢复验收](../../docs/frank-functional/FRANK_REBUILD_VALIDATION_20261125.md#2026-11-30-ca-报告版面与-scanner-恢复)

- **买入记录。** 已上线逐腿买入、按需新币分类、未追平空态和带游标流水。补证沿用现有 Kraken 免费接口，按支付币种和成交 UTC 秒合并。已显示各页独立补证，多页面共享在途请求。花费和单价保留整数及两位有效小数，缺证显示「—」。同币买卖、原币收付、收藏和备注可从买入记录打开。
- **CA 查询。** 已上线概览、开盘与持仓、按需钱包明细、完整尽调和历史回读。代币头像、叙事浮窗、历史列表和筹码风险摘要均在首屏。发射曲线及创建者从地址直接打开原链上页面。市值、流动性和成交额用 K/M，只有全稀释估值时同栏简标「估算」。报告保留紧凑的合约、交易池、钱包和链上证据，已取得的持有人全部可分页。完整尽调显示当前阶段。点击「读取成交」获取市场逐笔。K 线及对应请求已移除。链上读取使用现有主 RPC，公共备用关闭。全量持有人遇到 429 时标明样本范围。新样本开盘 70 位买家和 4 个狙击钱包，以同一次实源保存的原件核对。
- **通知送达。** 继续使用原通知规则。历史真实买入的识别、入列及模拟通知去重已通过。2026-11-30 19:34（Asia/Bangkok）Scanner 读取本机现有 Key 后成功追平，补采 7 条链上记录，未产生新买入或通知。实际入列耗时和应发邮件的收件按自然事件核对。 [历史买入回放](../../docs/frank-functional/FRANK_REBUILD_VALIDATION_20261125.md#2026-11-30-历史真实买入隔离回放)
- **交付与迁移。** 本轮 230 项 Python、260 项 Node 和两组隔离 Chrome 用例通过。Mac Chrome 核对桌面和窄屏显示，安装时核验实际 8766 提供的 HTML、JS 和 CSS。隔离备份恢复和多候选人验收已有记录。目标服务器的安装、续跑和回退待目标机器。 [本轮回执](../../docs/frank-functional/FRANK_REBUILD_VALIDATION_20261125.md#2026-11-30-日常版式与两位有效数字)

### 2026-11-30 已上线的完整尽调优化

标准完整尽调的本币账户签名页每次最多读 100 条，按实际页尾继续至来源终点。此改动由 `ef45a55fa84cac54f9e39ee430a98081c56355bc` 进入现行 Dashboard。离线重放 JOHN 的 6,670 条签名，签名页观察从 590 降为 104，保留 19 个来源空页与 1 个错误边界。此比较的实时耗时未测量。 [候选证据](../../docs/frank-functional/FRANK_REBUILD_VALIDATION_20261125.md#2026-11-30-完整尽调签名分页候选)

**交易原件批量读取保护** 随 `521fabb276a6fda8a22db03c745ed5556dcdfb88` 进入现行 Dashboard。保留每批四笔，响应超过 1 MiB 时改为逐笔读取。离线加到八笔未减少原件子请求。 [交易原件保护验收](../../docs/frank-functional/FRANK_REBUILD_VALIDATION_20261125.md#2026-11-30-交易原件批量读取保护)

### 自然买入与新币分类

同一 CoinGecko 免费接口在真实新买入后按完整 Mint 查询。现用旧账本队列 0 条，启动和空闲状态分类请求 0。实际买入入列及通知等待自然事件。[当前运行和证据](../../docs/frank-functional/FRANK_REBUILD_VALIDATION_20261125.md#2026-11-29-无密钥分类接入真实买入)

候选 `27352a1825e0ca0439bbd92523629ec648a99e78` 修复了多只未登记 Meme 同轮触发时，第二只短暂等待分类便漏入邮件队列的问题。资金深查省去来源已明确标为失败的交易原件读取，签名和分页范围保留。离线 663 项 Python、231 项 Node 和 3 项 Mac Chrome 通过。运行版本见上方，自然买入和长深查实源耗时待验。 [反例、只读检查点与回归](../../docs/frank-functional/FRANK_REBUILD_VALIDATION_20261125.md#2026-11-29-分类等待与资金历史读取)

## 近期历史验收记录

以下记录对应各自的测试时点和源码。当前已上线功能及剩余验收以本页顶部为准。

### 2026-11-30 跨 CA 开盘回放

复用 11 个其他 CA 的 13 份历史开盘记录。TITTER、XBULL、JENSEN 和 HELIDROP 共补足七笔买入和一笔卖出，四份报告的开盘覆盖均从 `PARTIAL` 转为 `OK`。一份旧 Agency 检查点缺页，继续标记不完整。 [跨 CA 回放与发布](../../docs/frank-functional/FRANK_REBUILD_VALIDATION_20261125.md#2026-11-30-跨-ca-开盘回放与修复)

### 2026-11-28 钱包对账与投递通道

三个独立 UTC 日窗口的 123、98、120 笔签名与冻结 Scanner 逐笔匹配。一个独立正例的候选买入记录一致。该次 Gmail 通道验收通过同一账户的 Sent 与 Inbox 回读，隔离恢复未重复投递。 [历史证据](../../docs/frank-functional/FRANK_REBUILD_VALIDATION_20261125.md#2026-11-28-新-ca-实源钱包窗口和-gmail-送达)

### 2026-11-29 本币资金查询

未测 CA JOHN 的实源 Chrome 概览 4.918 秒，钱包缺证场景 2.481 秒，按同一完整报告只打开一个已核实买入的钱包，1.287 秒读回 SOL 净支出及原交易。完整报告用时 27 分 37.225 秒，20 个本币账户累计 6,670 条签名，全程没有钱包地址签名请求和本地页数截断。19 个账户窗口读到来源空页，一个窗口及全量持有人枚举各受 429 影响。8766 已发布并复核买入页面与旧报告。自然买入与真实收件仍等实际成交。 [实源、复算与发布回执](../../docs/frank-functional/FRANK_REBUILD_VALIDATION_20261125.md#2026-11-29-按所选钱包核对本币资金)

### 2026-11-29 旧全历史深查

一枚新 CA 在 Mac Chrome 用 104.973 秒打开完整尽调报告，来源全量持有人请求 HTTP 429，资金阶段未触发。第二枚触发资金历史并验证 62 页的分页和失败原件免读，首个资金钱包 2 小时 11 分钟仍未到来源空页，按用户选择保留可续跑检查点并暂停。新发布后核对该隔离检查点未变化。 [两枚样本和暂停回执](../../docs/frank-functional/FRANK_REBUILD_VALIDATION_20261125.md#2026-11-29-分类等待版实源深查)

### 2026-11-29 Scanner 重启恢复

候选 `6a50d5f4a288e37e077c0aa66dc841b9fc0be88a` 修复检测与游标提交、分类来源恢复、启动身份检查。现用账本备份在候选入口完成两次启动，游标、11,150 条签名及 23 条 outbox 记录全部保留。以真实原件模拟读取超时及两次重启，7 笔续补后 14 笔全部入库，3 笔买入可读。经隔离验证，多成交腿写入后的回退候选为 `a19e9c7a964a9ce24361a1dba98091ae7b3297b2`。当时新币自动分类尚未启用。 [复现、命令及结果](../../docs/frank-functional/FRANK_REBUILD_VALIDATION_20261125.md#2026-11-29-scanner-续跑重启和分类恢复)

### 2026-11-29 实源验证与本机运行

本机 8766 Dashboard 已切换至 `a19e9c7a964a9ce24361a1dba98091ae7b3297b2`。新 Scanner 在隔离真实来源窗口捕获 3/3 笔确认的买入。两个新 CA 在 Mac Chrome 读回概览、K 线和成交，本机 Chrome 读到三笔近 7 天买入。这轮 Dashboard 上线时使用的旧 Scanner 源码为 `1f2c6afc28b9988eaacdc896562ff9a71b78f801`。深查的资金历史和真实新币送达继续按实测范围记录。 [实源及部署记录](../../docs/frank-functional/FRANK_REBUILD_VALIDATION_20261125.md#2026-11-29-新版-scanner-实源回补与本机发布)

### 2026-11-29 契约反查

候选源码 `1c8adeacd4692dc989eb34ee7bb5e58e776b525d` 已接通正式入口的概览及钱包独立执行，钱包 ATA 标准补查读取来源分页，切换 CA 后原任务不能覆盖当前页面。隔离验收 649 项 Python、231 项 Node、3 段 Mac Chrome 通过。现有免费主源的全量持有人 429、成交时点美元证据覆盖和新版 Scanner 的实际运行仍影响对应功能。本机 8766 与 Scanner 继续运行既有版本。 [逐项反查与实测命令](../../docs/frank-functional/FRANK_REBUILD_VALIDATION_20261125.md#2026-11-29-按已确认的功能反查)

## 2026-11-22 版本记录

以下保留 `codex/frank-functional-completion-20261115` 的 W14 历史状态。当前重做主线以本页上方为准。

更新时间：2026-11-22 Asia/Bangkok
更新者：Codex；免费/免review、本地研发及验收后部署授权持续

## 北极星答案（1 行）
**本机 CA 摘要、按需钱包明细和完整报告回读已交付。真实来源覆盖及 Scanner 独立逐笔对账仍为 PARTIAL，生产和交易保持 NO_GO。**

## 当前阶段与预算（最多 5 行）
阶段：W14 本机 Dashboard 安装与 Chrome 回读通过。GMGN、fomo 的关键查询能力及跨来源完整性仍待逐项验收。
分支：`codex/frank-functional-completion-20261115`，PR #253，当前本机 Dashboard 源码 `fd06df4fbbc25721e0a87a3721571f0dc34cca75`
来源：固定钱包事实、既有余额与行情、三个不同 CA 的隔离实测、已有归档和合成输入
费用/权限：使用既有免费来源。CA 实测在隔离环境执行，无真实通知、签名和交易
运行：Dashboard 沿用本机 8766，Scanner 保持 `1f2c6afc28b9988eaacdc896562ff9a71b78f801`，升级核对了进程和受保护台账摘要

## 本周唯一目标（1 行）
按[完整技术方案](../../docs/frank-functional/TECHNICAL_PLAN_20261115.md)与[59项实施映射](../../docs/frank-functional/implementation-plan-v1.json)推进。每个新真实 CA 场景使用此前未做过真实验收的 CA。先按[功能差距](../../docs/frank-functional/TECHNICAL_PLAN_20261115.md#134-gmgn-与-fomo-功能差距)补日常查询，Scanner 准确性独立使用钱包窗口逐笔核验。

## 长期主线

- 准确性优先。分支已纳入私有 RPC 接线和离线逐笔对账工具。真实钱包区间、补采恢复及链上事件到信号的实际时延仍待独立核实。
- 服务器可迁移交付和多候选人隔离依次展开。当前仍为单 Frank 运行，本地 W14 通过与真实来源验收分别记录。 [三个要求的实施与验收](../../docs/frank-functional/FRANK_ACCURACY_MIGRATION_EXTENSION_PLAN_20261119.md)

## 真实来源仍待验证

- [B] **W09/W12 来源与查询**。逐地址余额复核在相近时点一致，第二来源独立全 Mint 枚举返回 `HTTP_403`。同槽、全角色与代表协议矩阵仍缺。分池 K 线及近期逐笔成交未接入。
- [B] **W10/W11 代表样本**。完整尽调跑完本次地址窗口，耗时约 5 小时 51 分钟。已关闭账户全集、真实终身首买和真实官方认领仍缺证据。
- [B] **W13 真实送达**。Option3 完成隔离合成队列；真实渠道与收件延迟须按独立授权验收

## 等用户授权（最多 3 项）
当前无权限或review阻断。未启用的真实通知/签名/交易/Loop与已停止收益研究不由本地研发自动恢复；不新增批准步骤

## 本周已关闭（最多 5 行）
- [B] W10–W14 交付分散持有人历史、同槽首买歧义、可信叙事与认领、独立枚举、通知台账归档及合成恢复。原端口完成 Chrome 验收及本地发布。[主线验收与命令](../../docs/frank-functional/FRANK_MAINLINE_ACCEPTANCE_20261119.md)
- [B] W09 供给夹逼权限时间、Owner 批次恢复和多池分批。Chrome 验收 105 个合成池候选，并验证旧归档缺证时撤下全局 Top10。[W09 验收与命令](../../docs/frank-functional/W09_HOLDER_POOL_ACCEPTANCE_20261119.md)
- [B] W08 以 9,708 条固定事实生成 76 个分析条目和 76 条证据缺口。同输入重算新增为 0，安装后读取同一分析。合成报价验证显式输入、路由和自然过期。[W08/W09 验收与命令](../../docs/frank-functional/W08_W09_RISK_AND_IDENTITY_ACCEPTANCE_20261119.md)
- [B] W06/W07 归档全量核对和原币 FIFO 已验收。完整链史、未归属费用、公开平台对照和整仓估值保留证据边界。[W06/W07 验收](../../docs/frank-functional/W06_W07_FIFO_ACCEPTANCE_20261118.md)
- [B] W01–W05 已交付完整索引分页、来源合同、全钱包余额、参考行情、关注与备注。[余额与行情验收](../../docs/frank-functional/SOURCE_BALANCE_MARKET_ACCEPTANCE_20261117.md) · [W05 及快照基础验收](../../docs/frank-functional/WATCH_MANIFEST_ACCEPTANCE_20261117.md)

## 已知但故意不做（C 类清单）
- 原10月故障归因按用户取消。曾用于真实验收的 CA 只使用既有原件离线复算。
- 多人物/多钱包启用、多链、整套旧Sidecar与收益研究按G1延期，不批量合并旧分支
- 前端视觉/布局改版排除；仅补数据操作必要绑定、范围与来源说明
- 无币对/无价资产不填0；部分估值不当钱包净值；开放账户或本地历史快照不当终身完整历史

## 历史证据入口
[基线59项审计](../../docs/frank-functional/REQUIREMENTS_AND_GAPS_20261115.md)、[W01索引验收](../../docs/frank-functional/INDEXED_ACTIVITY_ACCEPTANCE_20261115.md)及[原运维固定状态15a782](https://github.com/lxxlx2/ChatGPT_mission_record/blob/15a782d841d2cf4d88cb27fa95654bdaefe2e4b9/crypto-300-profit-mission/meme/STATUS.md)保留旧时点，不覆盖当前事实
