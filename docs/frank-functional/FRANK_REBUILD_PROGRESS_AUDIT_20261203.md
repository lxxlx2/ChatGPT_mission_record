# Frank 主线进度复核 · 2026-12-03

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
