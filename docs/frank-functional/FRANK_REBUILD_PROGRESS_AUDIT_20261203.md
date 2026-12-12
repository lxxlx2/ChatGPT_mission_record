# Frank 主线进度复核 · 2026-12-03

[12 月 12 日更新与 20 项复测](#ca-four-20261212)

源码基线为 `1745a9afa9ad3bc65338848214e6331af2a2e0ee`。本次回读已存响应、运行离线反例并核对 GitHub Actions。以下是对原清单的补充，以及会改变修复顺序的更正。

后续进展：A01、A02、C06 的分页读取、正余额钱包总数、普通钱包前十和小额占比已在候选验证。下文保留修复前的问题与证据。[cbBTC 九页验收](FRANK_REBUILD_VALIDATION_20261125.md#cbbtc-holder-acceptance)

<a id="contract-replay-20261204"></a>

## 2026-12-04 合约检查与原件回放

| 项目 | 候选实际结果 |
| --- | --- |
| 钱包原件完整回放 | 基准冻结为 9 组 162 笔，包括每组交易身份、预期收付和原件内容的摘要。少组、缺件、重复、等量替换或改注释都会失败。合法重排或移动检查点仍可复核。定向模式显示实际检查数量及 `PARTIAL`。27 个全新合成用例通过，旧基准清单仅作只读核对。 |
| 验收入口 | 12 个新增用例通过。GitHub Actions 的 Python 和 Node 离线任务单独评分，摘要列出未执行的原件回放、钱包窗口、浏览器、实源时延和实际收件。 |
| Token-2022 合约检查 | 42 个新合约用例和 10 个新前端渲染用例通过。预览、最终报告和旧报告读回可分别显示关闭权限、禁止转让和未知扩展。已知限制和缺证可同时显示，关闭权限注明供给为零时可行使。旧报告只从保存字段重建结论。 |
| 实际接口与部署 | 在隔离的 Dashboard 从历史读取接口取回 3 份新造报告，混合限制、旧格式缺失关闭权限配置、关闭权限已撤销，分别返回 `RISK`、`UNRESOLVED`、`PASS`。链上查询次数为零。2026-12-04 发布到本机 8766，运行 `fcb29caa73a21eafe13966d4c275f12eb96aa246`。原有 30 份报告、25 个检查点和 34 笔买入均保留，Scanner 进程与 RPC 配置核对一致。 |
| 内置浏览器 | 14:48（曼谷）从已部署的 CA 页面选择「查看此 CA 的历史」，读回 CRAWLNET 的 11 月 30 日完整报告。另从同版程序的隔离历史列表逐一打开三份合成报告，卡片分别显示「禁止转让、供给为零时可关闭铸币账户」及「扩展无法解析」、「待核实」及「铸币账户关闭权限待核实」、「未见活动权限」。隔离服务收到 0 次 POST。 |

## 现有 Alchemy 返回了续页游标

PYTH 在槽位 476533326 的已存响应返回 10,000 个代币账户，`result.pageKey` 是非空字符串。原始响应 SHA-256 为 `4e0272097565c08370cac89914239b0748dabec1999cd9a0158cd58e3dc3c3e7`，与当时保存的回执一致。余额合计覆盖供应的 98.5497%。余额大于全部未覆盖余额的 13 个地址中有 9 个已识别的普通钱包，精确的普通钱包前十及总人数仍待验证。另一份已存指定槽位响应返回 1,611 行，`pageKey` 为 `null`。[原验收记录](FRANK_REBUILD_VALIDATION_20261125.md#L1117)

公开 RPC 方法页写明单次请求上限 10,000。Alchemy 官方文档仓库的开放 PR #1723 说明，下一次请求在同一 Mint、槽位、排序下，将返回的游标放入 `params.pageKey`，最后一页返回 `null`。Frank 候选只允许四个固定请求字段，只读一次指定槽位接口。首批余额合计小于供应时，它转走其他路径。本次未取得现用免费配置读第二页、末页的实源记录。上一版“无续页参数”“先另找来源”的判断应撤回。[已发布的方法页](https://www.alchemy.com/docs/chains/solana/solana-api-endpoints/get-token-holders-at-slot) · [官方文档修改](https://github.com/alchemyplatform/docs/pull/1723/files) · [请求校验](../../crypto-300-profit-mission/local-agent/mission_agent/meme/holder_ranks.py#L38) · [当前读取](../../crypto-300-profit-mission/local-agent/mission_agent/meme/holder_ranks.py#L240)

**修复和验收顺序（A01、A02、C06）。** 先在现有主 RPC 路径实现并离线回放带游标的首、中、末页。断点保留已读页、同一槽位和下一页游标，按账户去重、按钱包累加原始整数，修正本地 20 万账户总量限制。用跨页拆户、并列、重复游标、限流恢复和超过旧上限的输入核对。按既有分层方案，下一枚未测的大币只走一次正常持仓入口，核对当前免费配置能否读到后续页和终页，分别记普通钱包前十、各钱包余额、排除角色、总人数和供应占比。沿用此前有效的小币原件。来源若拒绝续页，保留实际错误和本次进度，再评估备选来源。

## 此前清单还低估了哪些问题

| 对应需求 | 本次复核结果 | 结案时要能看到什么 |
| --- | --- | --- |
| A15／C06 金额与占比 | BIBBLOOP 保存的完整报告中，2,173 个正余额钱包有 1,749 个的占比字段已写成 `0.0000`。例如余额 423,801,663，供应 928,017,949,912,159，真实占比约 0.0000456674%，按用户口径应显示 **0.000046%**。前端收到旧字段会格式化成 0%。用 23 / 100,000,000 离线复现了相同问题。[后端占比](../../crypto-300-profit-mission/local-agent/mission_agent/meme/holder_ranks.py#L360) · [表格](../../crypto-300-profit-mission/local-agent/mission_agent/mission_control/static/app.js#L2732) | 从原始余额和有依据的供应计算，最后显示时统一舍入。旧报告有分子、分母可直接重算。分母缺证显示空，真实零显示 0%，正的小额保持非零。核对前十和全部持仓的实际显示。 |
| A06／F04 钱包均价和盈亏 | 离线三笔交易，两买一卖，同一账户的原始余额依次为 0→200→500→250。分槽时，剩余仓位均价 2 SOL/币，已实现毛利 2 SOL，参考未实现毛利 1 SOL。前两笔改为同槽同秒，签名、原始余额链和收付款均保留，三笔交易仍显示，三个计算结果全部为空。现有逻辑见同槽多次变动就提前退出，现有回归还要求三值全空。[计算](../../crypto-300-profit-mission/local-agent/mission_agent/meme/wallet_pnl.py#L158) · [现有测试](../../crypto-300-profit-mission/local-agent/tests/test_ca_wallet_pnl.py#L68) | 对该钱包、该币，先用原件中的唯一余额衔接或已存区块执行顺序。能唯一复算时应得到同样的三值，确有歧义时只留空受影响的指标。把交易原件是否齐全与成本、盈亏能否计算分别表示。 |
| A08／C05 合约检查 | 用仓库自己的 Token-2022 夹具跑实际解析和评估，仍保留关闭权限的 Mint 及返回 `unparseableExtension` 的 Mint，结果均为 `PASS`，页面将其显示为“未见活动权限”。关闭权限仅可在总供应为零时行使。另一个含 `nonTransferable` 的夹具同样返回 `PASS`，摘要遗漏了限制转让这一事实。[扩展筛选](../../crypto-300-profit-mission/local-agent/mission_agent/meme/cluster.py#L1265) · [结论生成](../../crypto-300-profit-mission/local-agent/mission_agent/meme/cluster.py#L2700) · [页面](../../crypto-300-profit-mission/local-agent/mission_agent/mission_control/static/app.js#L2767) · [Solana 关闭权限](https://solana.com/developers/docs/tokens/extensions/close-mint) | 已识别的权限说明谁能做什么、适用条件；转让限制独立显示；未解析的扩展标“部分已查”。常规 SPL 和已撤销权限维持各自的准确结论。预览与最终报告应给出一致的状态。 |
| G01／F09 钱包回放 | 已存清单含 9 组、162 笔。另建临时输入，只保留一笔真实 Pump 卖出和一笔 Meteora DBC 买入。用原检查点运行现行回放，返回 `PASS`、检查 2 笔、差异 0。其余 160 笔均未参与该次回放，包括 song 的 46 笔、被动转入和未决路由。[回放判定](../../crypto-300-profit-mission/local-agent/mission_agent/meme/wallet_trade_replay.py#L74) · [统一入口](../../crypto-300-profit-mission/local-agent/scripts/accept_frank_rebuild.py#L229) | 定向回放报告实际覆盖的用例。完整回归与已接受的案例清单匹配，列出缺掉的签名或场景。删掉 song 或被动收币等必测项时，完整回归不能通过。已有私有原件继续在本机回放。 |
| G01、G03 验收与状态页 | Actions 运行 46862272502 的精确版本是 `a7b01da08b69e9b70110b48ca01b364f9dde4fd7`。Python 1,085 项、Node 166 项通过，任务显示绿色；脚本自身输出 `PARTIAL`，保存原件、独立钱包窗口与隔离 Chrome 均未执行，真实收件未核实。工作流显式允许部分通过。审计时 `1745a9af` 的 GitHub check-runs 列表为空。[实际运行](https://github.com/lxxlx2/ChatGPT_mission_record/actions/runs/46862272502) · [工作流](../../.github/workflows/frank-ca-wallet-regression.yml#L46) | 进度页按实际提交和功能引用结果，明确离线已过、真实路径待验、已部署三种状态。CI 可以继续报告离线成功；交付结论读取脚本内各项结果。 |
| A11／C02 叙事浮窗 | 浏览器用例第 215 行要求打开叙事后，风险栏必须向下移动。按用户要求改为浮窗时，旧测试反而会失败。[现有浏览器断言](../../crypto-300-profit-mission/local-agent/tests/test_frank_rebuild_browser.cjs#L203) | 桌面验证点击和悬停，键盘可打开和退出；打开前后关键指标保持原位，且不会被浮层遮住。窄屏可读，沿用真实代币头像及已有原帖。 |
| B02、B08 新币分类中断 | 已运行仓库的定向用例。若分类 GET 已预留而进程中断，重启后同一笔不会再发请求，资格回执为空；下一笔同币真实买入才重新触发。此范围此前只写作“待自然事件”。[保存预留](../../crypto-300-profit-mission/local-agent/mission_agent/signals/auto_buy_category.py#L243) · [重启用例](../../crypto-300-profit-mission/local-agent/tests/test_frank_auto_buy_category.py#L261) | 进度中区分链上买入事实、未登记币资格待核、按原规则应发的通知。单次请求结果未知时保留待核状态；实际收件仍待自然事件，不补发历史或测试邮件。 |

## 分支及本机边界

该轮核对时，Frank 候选仍为 `1745a9af`，本机 8766 为 `276563ea1`，Scanner 为 `b56857b3`。[#255](https://github.com/lxxlx2/ChatGPT_mission_record/pull/255)、[#256](https://github.com/lxxlx2/ChatGPT_mission_record/pull/256)、[#257](https://github.com/lxxlx2/ChatGPT_mission_record/pull/257) 仍为开放 Draft。旧 [#165](https://github.com/lxxlx2/ChatGPT_mission_record/issues/165) 记录早期部署的查询失败和当前持仓问题，仍开着；其历史症状与当前可复现的具体缺陷分别追踪。本次只更新核查记录与设计。真实 CA、自然买入及实际邮件均未在本轮触发，服务器继续暂缓。

### 2026-12-11 本机核查与修复顺序

远端基线 `617e653ad`，本机 Dashboard `8757ffd11`，Scanner `b56857b3`。固定提交的隔离 Python 回归为 3,528 项通过、20 项失败，排除一项浏览器入口。失败涉及 7 个旧独立 RPC 接口用例、8 个无池持仓用例、3 个历史账户用例和 2 个 HTTP 用例。无池的 8 项在隔离输入中去掉预存的有效余额快照后全部通过，旧输入跳过了它们要验证的回退路径。

1. 首笔买入的分类请求被中断或遇到临时来源错误时可能停留在待核状态。需要持久化到期时间，服务重启后重试原买入，继续区分 404 和临时故障。
2. 隔离价格源返回 124 秒冷却时，买入页在第一秒就停止自动补价。重新打开后能取得成交同秒价格，需要让可见页面按来源时间自行恢复。
3. BIBBLOOP 钱包报告已保存的六笔缺口有完整交易原件。候选解析器能识别四买两卖，需接入钱包明细，以原件核对实际收付，未知成本字段留空，并补入回放。

12 月 9 日 06:08:44（曼谷）Opium Bird 的实际买入在约 23.55 秒后被检测到，分类回执的时间比成交晚 24 秒。独立 Chrome 已在本机买入页及同币明细读到“付 2500 USDC”。当时未记录页面首次显示时刻。这笔未满足通知条件，应发邮件的实际收件仍待自然事件。

## 2026-12-12 本机分类恢复、美元补价和 BIBBLOOP 钱包验收

本机安装版本为 `a80faec3db6a2710059d805f9335bf0cb0b57a86`。以下三项有独立的验收结果。

| 功能 | 验收条件 | 实际结果 |
| --- | --- | --- |
| 新币分类 | 首笔买入遇到 429、503、502 或超时，关闭并重新打开账本，期间没有下一笔买入 | 冷却期间请求数为零，到期继续查询原笔买入。重启后也可接手尚未写回结果的请求。404 单独记录，未拿到分类凭证时仍按待核或未收录处理。 |
| 买入页美元补价 | 免费来源返回 124 秒冷却，同一页面持续打开 | 浏览器模拟时钟至 123.999 秒时金额仍空，到期后页面自动取得成交同秒的支付币价格并显示估算。测试还核对了分页、窗口移回前台以及等待期间插入新买入时的原行归属。 |
| BIBBLOOP 钱包 | 从保存的前十持仓点开该钱包，使用原件重建 | 共回放 152 项历史读取，包括 138 份交易。原有 132 行逐字段一致。六个缺口均取得实际收付，完整明细为 103 笔买入、35 笔卖出。已在 8766 的无窗口 Chrome 中核对 138 行和新增六行的方向、金额与原交易链接。 |

BIBBLOOP 新增四买实付共 3,520,405,328 lamports，两卖实收共 2,065,145,132 lamports。逐笔核对使用协议成交事件、费用、对应账户的 SOL 和代币前后余额。完整钱包的卖出实收减买入实付为 36,276,806,753 lamports，页面显示已实现毛盈亏 **+36.28 SOL**，口径不含网络费。报告时点余额为零，持仓均价和未实现盈亏留空。另用缺成本样例核实依赖成本的盈亏字段留空。

运行版的离线回归通过 1,228 项 Python 和 182 项 Node 测试，另跑通本地 HTTP 浏览器入口。保存交易的固定回放覆盖 8 枚币、10 组、168 笔，逐笔比对无差异。本次发布核对了原有 30 份报告、25 个检查点、36 笔买入。新增钱包明细绑定原持仓快照，点开历史明细直接读取已保存结果。自然买入符合原通知条件后的实际收件仍待验。

Scanner 首轮使用停机快照中的同一采集游标，检查结果为零缺口。上线后从同一进程观察到两个成功轮询，采集错误、原件积压及待处理数均为零。切换前后的已登记邮件记录均为 5 条，通知队列历史记录均为 23 条。

<a id="ca-four-20261212"></a>

## 2026-12-12 钱包、开盘、持仓和叙事浮窗

本机 8766 已安装 [`56f4772af`](https://github.com/lxxlx2/ChatGPT_mission_record/commit/56f4772af69da0a08795e78c6330034a3cb0124d)。本轮使用保存的原件和隔离样例。未向来源重查旧 CA，未发测试邮件，未部署远端服务器。下文早期状态按原日期保留。

| 项目 | 实现和验收 | 仍有的边界 |
| --- | --- | --- |
| 分币种盈亏 | 按该钱包在该币上的成交顺序统一消耗 FIFO 批次，按支付币种核算剩余成本，按收款币种核算卖出。合成四笔往返得到 +1 SOL 和 +2 USDC，抹去 USDC 成本后仍保留 +1 SOL。48 笔可唯一排序的同槽买入接卖出也可算出均价。 | 卖出收入与所耗成本跨币种且缺成交时汇率，相关盈亏留空。未实现毛盈亏只引用对应计价币的有效市场快照。旧报告原样保留，不凭余额补造成本。 |
| 开盘和叙事 | Pump 核验链上曲线。标准 Meteora DBC 核验 VirtualPool、池创建、签名与两侧转账。旧检查点缺少新增的池查询时先沿原序列回放。代币地址后缀和市场提示都不能单独触发 Pump 页面。项目元数据的发行页面须匹配该 CA。旧报告里的不匹配链接也经过筛选。 | RIGBY 原件只验证一笔 DBC 买入的地址和数量。建池到开盘窗口全程用离线样例核对。缺完整真实窗口，TransferHookPool 和其他尚未接入的发射协议仍待覆盖。 |
| 已读持仓 | 总供应量缺失时，已核实的最大账户槽位可支持分页，跨页同钱包相加。两页样例的三个账户合成 600 和 400 两个钱包余额。明细中去重后的样本与独立钱包余额分别显示。核对同槽样本 15、占比 3%，换成不同槽位只显示余额。 | 部分结果只标为样本。缺供给、余额总量不符或快照无法核对时不报全局占比和精确持有人总数。相互矛盾的账户不计入可核实的小计。 |
| 叙事浮窗 | 隔离 Chrome 158 在本机 8766 手动读取 BIBBLOOP 旧报告一次，未提交任务。1360、390、320 像素宽度各开关两轮，四个指标的文档坐标变化均为 0 像素。Esc 关闭后焦点回到叙事按钮。另用离线样例核对横屏、外部点击、键盘和本地翻译交互。 | 旧报告浮窗只有项目资料和 CA 认领状态。真实正文与翻译质量未由该旧报告验证。 |

### 原件、测试与本机读回

- 完整回放清单摘要 `2794c338e892b816323ce5dd9dc55ee18f82b17ca7878fb7709b7042992cc5b3`。8 枚币、10 组、168 笔匹配，缺组、额外组、差异均为零。另用 BIBBLOOP 保存的 152 次读取重建 138 笔成交，原有 132 笔逐字段一致，四买两卖逐笔核对，已实现毛盈亏为 36.28 SOL。两组校验有重叠，不相加。
- Python 在阻断外连的环境运行 `tests -k 'not browser_default_entry'`，3,668 项通过，单独运行真实 HTTP 入口 `test_browser_default_entry_filters_and_prefills_ca` 通过。Node 的 `tests/*_ui.mjs`、`test_frank_ca_get_resume.mjs`、`test_frank_ca_number_format.mjs`、`test_frank_ca_report_render.mjs` 共 244 项通过。另跑 `tests/test_frank_rebuild_browser.cjs` 通过。分币种浏览器样例在三个宽度分别显示 1.0023 SOL 与 -2 USDC，无美元合计。
- 在安装版的隔离 HTTP 环境运行概览、开盘、完整尽调、两次钱包明细。合成开盘榜 70 人、狙击窗口 79 人，后续部分尽调未覆盖已核实结果。一只钱包卖出实收 52 SOL、已实现 32 SOL，另一只缺收款，两项留空。两只钱包的剩余均价和未实现毛盈亏均为 3 SOL。无外部请求和页面错误。
- 额外运行旧分支的 `tests/test_frank_ca_browser.mjs` 时，父提交 `0f7b1a98f` 和当前版本均在第 46 行超时。该脚本等候历史下拉内的按钮自动可见，后续还引用旧版控件。保留脚本原断言，未将它计为通过，也未恢复自动打开历史。现行版另核对手动历史入口和未发起查询的初始页面。
- 部署后本机浏览器读回页面、样式和脚本，3 个主要资源与 7 个辅助脚本匹配。买入页默认两行，全部筛选第一页 30 行。切到 CA 页输入框为空。33 份报告、25 个检查点和 36 笔买入保留，RPC 配置和 Scanner 进程未变。

### 原 20 项失败逐项核对

| 序号 | 原 pytest 用例（按失败日志顺序） | 旧失败原因 | 改动与保留的验证 |
| ---: | --- | --- | --- |
| 1 | `test_secondary_provider_has_no_artificial_aggregate_quota` | 旧管理器方法已移除 | 显式构造副 RPC 工厂，首次调用前不创建客户端，只传空回退列表。 |
| 2 | `test_dashboard_serves_parallel_panel_reads_without_connection_resets` | 启动桩拒收 `usd_source` | 桩要求该参数非空，保留 24 线程、100 次本机 GET 全成功断言。 |
| 3 | `test_http_routes_require_same_origin_validate_fields_and_use_existing_identity` | 审计 GET 落入 404 | 恢复审计路由，原测试保留同源、字段、既有 ID 与归档版本校验。 |
| 4 | `test_funding_discovery_reads_historical_account_and_moves_earliest_buy_anchor` | 最早买入停在 `oldest` | 从目标代币账户发现历史账户，最早买入前移至 `ancient`，默认不查钱包流水。 |
| 5 | `test_historical_reads_share_current_owner_account_limit` | 未生成历史账户计划 | 现有账户占满名额时保留 `OWNER_ACCOUNT_LIMIT` 记录，不读取历史账户。 |
| 6 | `test_historical_account_budget_stop_preserves_worker_latest` | 未触发历史读取预算中止 | 在历史账户读取处注入超限，要求任务报错、保留旧报告且不生成完成标记。 |
| 7 | `test_manager_defers_secondary_construction_until_collector_use` | 旧管理器方法已移除 | 向分析器显式传入副源，验证返回可调用工厂且尚未创建客户端或读取。 |
| 8 | `test_slow_primary_work_does_not_preexpire_secondary_first_wire` | 旧管理器方法已移除 | 模拟主流程延迟 120 秒、主读取 5 秒，副源从第 125 秒起算并只读一次。 |
| 9 | `test_disabled_secondary_does_not_create_a_factory_or_read_primary[]` | 旧管理器方法已移除 | 空字符串禁用副源，返回 `NOT_REQUESTED`，主源读取次数为零。 |
| 10 | `test_disabled_secondary_does_not_create_a_factory_or_read_primary[0]` | 旧管理器方法已移除 | 字符串 `0` 禁用副源，返回 `NOT_REQUESTED`，主源读取次数为零。 |
| 11 | `test_disabled_secondary_does_not_create_a_factory_or_read_primary[https://primary.example]` | 旧管理器方法已移除 | 主副源同主机时禁用副源，独立核对不读取主源。 |
| 12 | `test_second_rpc_rejects_primary_fallback_host_alias_under_another_path` | 旧管理器方法已移除 | 回退主机即使大小写、路径不同仍拒绝复用，其他主机可创建工厂。 |
| 13 | `test_no_pool_still_audits_exact_account_claims_and_preserves_other_owner_balance[none]` | 缓存命中，读取 0 次 | 无缓存且无候选池时读持仓 1 次，核验扣除额和剩余占比。 |
| 14 | `test_no_pool_still_audits_exact_account_claims_and_preserves_other_owner_balance[unsupported]` | 缓存命中，仅读取 1 次 | 无缓存且池不受支持时分别读池和持仓，保留同一所有者的其他余额。 |
| 15 | `test_no_pool_still_audits_exact_account_claims_and_preserves_other_owner_balance[invalid_response]` | 缓存命中，仅读取 1 次 | 无缓存且池响应无效时仍读持仓，保留扣除额、占比和读取次数校验。 |
| 16 | `test_no_pool_invalid_holder_snapshot_withholds_exact_ratios[missing]` | 缓存跳过缺失账户 | 无缓存时模拟持仓账户缺失，精确占比状态须为 `UNRESOLVED`。 |
| 17 | `test_no_pool_invalid_holder_snapshot_withholds_exact_ratios[wrong_mint]` | 缓存跳过错误代币 | 无缓存时模拟持仓账户 mint 不符，精确占比状态须为 `UNRESOLVED`。 |
| 18 | `test_no_pool_invalid_holder_snapshot_withholds_exact_ratios[supply]` | 缓存跳过供应量偏差 | 无缓存时模拟供应量不守恒，精确占比状态须为 `UNRESOLVED`。 |
| 19 | `test_no_pool_invalid_holder_snapshot_withholds_exact_ratios[older]` | 缓存跳过旧快照 | 无缓存时模拟持仓快照早于枚举槽位，精确占比状态须为 `UNRESOLVED`。 |
| 20 | `test_no_pool_budget_is_terminal_and_unrequested_source_does_not_read` | 缓存命中，未触发超限 | 无缓存时须抛出预算异常，未请求数据时返回 `NOT_REQUESTED` 且不读取。 |

前后日志的 20 个用例 ID 完全一致，修复后 20 项均通过。第 1、7–12 项仅覆盖显式注入的副 RPC，Dashboard 作业未启用副源。第 4–6 项使用模拟交易分类。另有 1 项独立验证资金查询游标、3 项验证已绑定持仓快照可复用，均通过，未计入这 20 项。
