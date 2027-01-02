# Frank 开发接手总入口（AI Start Here）

**请所有接手开发的 AI / 开发者先读本文件，再开始改代码。**

---

## 一、唯一权威分支与历史谱系（不要跑偏）

- **唯一工作主线分支**：`frank/mainline`（基于原 `origin/fix/frank-continuation-20261222` @ `9424e24afbd0cf2cb70c3f4ea98cee588a88cad2` 演进，并已落盘工程规范、CI 门禁、测试发现规则与 `runtime_io` 边界收敛）。
- **分支真实关系说明**：
  - `origin/codex/frank-rebuild-spec-20261122`（`c5fbe1c36`）停在 2026-12-21，落后 `9424e24af` 整整 30 个提交，**不要再基于它开发**。
  - `origin/deploy/frank-narrative-wallet-20261222`（`5bde11bea`）是 12-22 Dashboard `8766` 部署时的 cherry-pick 平行线（Scanner 部署版本为 `0d6718259`），与 `9424e24af` 有 25 个路径差异，运行目录占 5 个。历史职责及证据见[旧分支附录](../../docs/frank-functional/FRANK_LEGACY_AUDIT.md)，不能仅按分支关系推定行为完全一致。
  - `origin/main` 仅在更新 `airdrop-tge-monitor` / 其他项目，不要往 `main` 直接合入未收敛的 Frank 实验分支。
- **生产安全红线**：严格遵守 [DEVELOPMENT_RULES.md](../../docs/DEVELOPMENT_RULES.md)（默认 `NO_DEPLOY / NO_RESTART / NO_REAL_RPC / NO_CA_POST / NO_TRADES / NO_MERGE / NO_PRODUCTION_WRITE`）。

---

## 二、当前进度和证据范围

### 2027-01-02　第一阶段修复已在本机运行

8766 和 Scanner 均为 [`d902e9ba9`](https://github.com/lxxlx2/ChatGPT_mission_record/commit/d902e9ba933277df72a6969d7f192cd8f5355ed7)。[逐项验收与剩余边界](../../docs/frank-functional/FRANK_MAINLINE_AUDIT.md#phase1-local)。参考窗 1,742 条已用保存原件分批核过，首轮在线核对 130 份本地正文。两张买入表仍是 96 条已确认、49 条待核。后台在分类前保全新买入同秒行情，历史恢复保持关闭。上线后新增 14 条均为被动转入，真实新买入首次保全和合资格收件仍待验。没有重查旧 CA 或补发邮件。

### 2027-01-02　实际数据和验收缺口，只更新审计资料

[本机核对](../../docs/frank-functional/FRANK_MAINLINE_AUDIT.md#jan02) · [D01–D24 逐项检查](../../docs/frank-functional/FRANK_MAINLINE_AUDIT.md#data-gaps) · [K1–K6 拟增加的约束](../../docs/frank-functional/FRANK_MAINLINE_AUDIT.md#enforcement)。基线 `c68fca6cc`。01:27 曼谷时间，8766 `42033ea56`，Scanner `5e4211c4e`，历史恢复仍关闭。15,723 个签名，参考窗 1,685 条。实际接口 96 笔确认、49 笔待核，66 枚币共 249 条明细。58 笔美元折算已复算，36 笔缺汇率，2 笔付款未拆。

优先验 R1、R2 和 D07、D08、D20、D21，保全 D06 待核同秒行情。D01–D05 涉及净扣款、精度、拆分、快照分母和钱包合并。现有验证仍可能漏掉错误输入。D09–D19、D22–D24 补足单位、来源和跨页一致性。未改提醒规则或部署。

### 2027-01-01　全主线审计，未改产品或部署

**部分交付。** [39 条现行要求、31 个旧问题和两份规划](../../docs/frank-functional/FRANK_MAINLINE_AUDIT.md) · [分支差异、59 条旧要求、15 个工作包和 15 个场景](../../docs/frank-functional/FRANK_LEGACY_AUDIT.md)。本轮基线 `ba6ad39f8`，本机 8766 `42033ea56`，Scanner `5e4211c4e`，历史恢复关闭。已核独立参考窗 1,660 份本地原件、两版 597 条重放和实际 Chrome 两组 96、49 行。20:22 再读独立对账为 1,662 条，新增范围未计入前述逐份核验。

离线复现两源晚补漏检、延迟复查失败时顶层仍显示追平、混合交易腿丢失、同槽阻塞、迟到买入视图分歧及旧完整报告恢复跳过持仓角色核对。先修对账和健康，再统一交易事实、核实持仓恢复。分类和美元转向自动保全及去重。历史单币缺口仅作回归，当前 CI 未覆盖自然收件与完整实源验收。

### 2027-01-01　同秒汇率、分类与 DFlow 路由费

本机 8766 已切到 [42033ea56](https://github.com/lxxlx2/ChatGPT_mission_record/commit/42033ea56d796a66a43abfe72b83ca94f24d13b6)。Scanner 保持 `5e4211c4e`，独立对账一致，历史恢复关闭。逐笔核对 89 份原件，原缺汇率组补齐 1 笔，待核组另有 1 笔确认分类并取得同秒直兑。两笔拆分均查明路由费，仍缺独立成本。已确认 96 笔中有 58 笔可折算美元，36 笔缺汇率，2 笔缺拆分依据。另有 49 笔待核。[核对与本机验收](../../docs/frank-functional/FRANK_SCOPE_VALIDATION_20261230.md#reconcile-89)

### 2026-12-31　历史恢复改为显式启用，未部署

[06e80b7e9](https://github.com/lxxlx2/ChatGPT_mission_record/commit/06e80b7e90eb1657612f6842ad9eeadb29051e1a) 默认只运行原有实时采集与信号流程。历史恢复需显式指定 `--history-recovery`。旧 Mission Control 心跳与 Frank 当前采集状态分开显示。CA 新报告保存时生成展示字段，旧报告按已校验的原件摘要复用。

限定回放共 98 个真实签名，其中 16 个另用免费入口核对。三段余额不变的区间和两份缺账户端点的交易中，未发现新增漏买。模拟两源同时缺行的 5 个对照都能由另存清单指出差异，不能证明全钱包完整。未启用线上恢复、未更新 8766 或 Scanner。[核对与测试分母](../../docs/frank-functional/FRANK_SCOPE_VALIDATION_20261230.md#bounded-history) · [代码提交的两项验收](https://github.com/lxxlx2/ChatGPT_mission_record/actions/runs/52908734532)

### 2026-12-31　净变化为零的交易核对，未部署

[c40f6578f](https://github.com/lxxlx2/ChatGPT_mission_record/commit/c40f6578f10f5b8aa052106c2ddd01c4a02b8e0d) 现在也核对相邻余额相等的区间。三组真实原件在隔离副本中隐去中间交易，找回 4 笔买入、3 笔卖出和 2 笔转入。76 笔历史转入逐笔核对，未发现有同笔付款证据的漏判买入。三组回放验证的是恢复能力，不计作线上新增漏单。

Solana 公共节点和 Alchemy 的 18 个限定区间共 94 条签名一致。96 份正文中 87 份按两家节点比对，9 份按公共节点与留档比对。生产版本未变，未观察到新版自然恢复。[核验范围和逐组结果](../../docs/frank-functional/FRANK_SCOPE_VALIDATION_20261230.md#signature-offsets) · [GitHub 两项验收](https://github.com/lxxlx2/ChatGPT_mission_record/actions/runs/52823229420)

### 2026-12-31　历史原件定向补采，未部署

[6a732df4f](https://github.com/lxxlx2/ChatGPT_mission_record/commit/6a732df4fb11b2377069a7b55585bbc8c1a5ab7c) 已补回 84 份原件。8 个目标代币账户的 15 处断点全部对平，区间内 82 笔涉及 5 笔买入、76 笔仅确认转入、1 笔失败。另两份原件分别为余额不变与执行失败。5 笔买入早于冻结主账本起点，共实付 147,973.89 USDC，未写入生产信号或邮件。

新签名触发本地相邻余额核对，独立签名对账可发现两表同漏。补采独立保存，固定旧快照不变。新快照和成本账本只接纳证据吻合的补采区间。上线后的自然漏采恢复仍待观察。[范围与证据](../../docs/frank-functional/FRANK_SCOPE_VALIDATION_20261230.md#recovery-windows) · [GitHub 两项验收](https://github.com/lxxlx2/ChatGPT_mission_record/actions/runs/52766987117)

### 2026-12-30　Token-2022 实收与余额断点，未部署

[f5e342d1a](https://github.com/lxxlx2/ChatGPT_mission_record/commit/f5e342d1a59298eaef0adef1491b2d1230579ed3) 逐笔核实指定 63 笔，扩大到 24,843 份原件后另有 320 笔同类差异。383 笔涉及 1,353 条收款记录，285 条归 Frank。合计到账均可复算，40 条无法按指令唯一拆分，22 条有明确费用。

8 枚币的 15 处断点已核对两端，14 份原始持仓快照收窄其中 2 处。当时缺少的区间交易和另两份正文已在 12 月 31 日补齐。金额、成本及关户缺证字段继续留空。[核对与验收](../../docs/frank-functional/FRANK_SCOPE_VALIDATION_20261230.md#token-receipts) · [GitHub 离线及隔离浏览器检查](https://github.com/lxxlx2/ChatGPT_mission_record/actions/runs/52763789063)。本机和服务器保持原版本。

### 2026-12-30　关户历史与转回金额，未部署

候选 [c80a7981d](https://github.com/lxxlx2/ChatGPT_mission_record/commit/c80a7981dbbed44c0e4a29cbab1c4066fc52d106) 在冻结的 15,158 条主账本上新增核实 188 笔 WSOL 关户转回。连同原有 5 笔，193 笔共 47,350,829,187 lamports。金额包含 WSOL 本金，不作为租金或盈利。另有 940 笔来自补充归档，未并入主账本。

去重后共 24,843 份原件。66 枚目标币有 1,576 次账户观察，60 个账户的末次余额为零。未见目标账户的关户指令。当时记录的 15 处断点和另两条缺原件签名见上方最新核验。保留未知状态及空金额。[逐项核对与剩余缺口](../../docs/frank-functional/FRANK_SCOPE_VALIDATION_20261230.md#close-receipts) · [GitHub 隔离验收](https://github.com/lxxlx2/ChatGPT_mission_record/actions/runs/52712403963)。未查旧 CA，未发信或补发，未改生产账本。

### 上一版转出与关户核对

[2a8ee4066](https://github.com/lxxlx2/ChatGPT_mission_record/commit/2a8ee40663e793269e9e8e5dc52c546ec064d864) 的离线候选版已通过本机原件回放和隔离浏览器验收，详见[逐项验收](../../docs/frank-functional/FRANK_SCOPE_VALIDATION_20261230.md#signed-outflows)。按要求未部署，未改旧索引，未查询旧 CA，未发信。

- 15,158 份主账本原件和独立 500 笔合计 15,658 个签名。确认转出 165 笔，其中 147 笔原先待核，主账本占 112 笔。人工样本交易分类从 48/50 提高至 50/50。350 笔含买卖的交易明细保持一致。
- 主账本 288 条成功关户中，194 条缺交易前余额的指定记录均由同笔初始化确认 Frank 持有。加上 8 条有前余额的记录，Frank 是持有人、关闭授权人、退款接收人的次数依次为 202、201、193。当时只核实 5 笔金额，本页上方记录了后续 188 笔的复算结果。
- 66 枚目标币与已证明属于 Frank 的关户记录没有交集。历史仍限于所存交易。95 笔已确认买入和 50 笔待核与原清单逐笔一致。Meme 分类和美元缺口另行跟踪。

12 月 30 日上一轮验证的候选代码为 `2a1f69223`，保留现有安装版本。[候选版验证明细](../../docs/frank-functional/FRANK_SCOPE_VALIDATION_20261230.md)区分真实原件、脱敏片段和构造用例。暂不部署，不扩展未排期协议。

[STATUS.md](STATUS.md) 记录最近一轮验收和本机版本。[FRANK_FIX_BACKLOG.json](../../docs/frank-functional/FRANK_FIX_BACKLOG.json) 记录每项代码进展。代码完成、Dashboard 已更新、Scanner 已更新、实源验证分别核对。

- 12 月 28 日实际 8766 有 95 笔已确认买入，55 笔可按同秒成交折算，38 笔缺唯一汇率，2 笔缺可独立归属的付款。40 个地址的 50 笔待核已核交易原件，新目录未提供有效 Meme 分类。CoinGecko 与 MEXC 已接入后台。复查按币排期，同币明细可查原值及折算来源。
- 12 月 29 日本机 Dashboard 8766 为 `6789590d3`，Scanner 为 `f71c7f529`。完整尽调仍按任务和父报告复用。持仓首屏暂时失败可续，旧报告有失败证据时单独续查持仓。换 Key、异槽、乱序用隔离副本验收。实际 8766 读回 7 枚币的 33 份报告，25 份进度保留。
- 66 枚币的 248 笔明细已对照独立清单，包括 56 笔路由内双向收付卖出。采集对账改为上游增量与本地历史复核，安装后独立参考覆盖 1,077 条。另用 15,115 份本地原件复算历史信号与应有渠道。真实通知送达和页面首次可见时间仍待自然事件。范围见 [当前状态](STATUS.md)。
- 六份存档的 60 个前十位置已经逐行核对。三份来自本机接口，三份来自隔离回放。另抽两枚未查过的新币，LaunchLab 与标准 DBC 各一枚。两份开盘窗口、独立狙击、全局前十和持有人总数均从原件逐项复算。新增 DBC TransferHookPool 的完整开盘及两个 DLMM、两个 Whirlpool 的指定池窗口，含两枚大币和两组低流动性池。五组合计 309 行首买，排除已知特殊地址后 40 行前十，另有一枚全部在金库。
- [12 月 22 日需求复核](../../docs/frank-functional/FRANK_MAINLINE_REAUDIT_20261222.md) 保留了 39 条需求的历史判断。其覆盖率和当时版本不代表当前运行情况。

## 三、下一步

按[主线审计的修复顺序和退出条件](../../docs/frank-functional/FRANK_MAINLINE_AUDIT.md#order)推进。第一阶段交付范围见上方本机回执。

1. P0-5 已在本机运行。继续区分索引匹配、每轮读取的本地正文与独立来源正文。观察后续轮转，未核的独立正文不计入通过。
2. 开发优先 P0-6。逐腿保留可证事实，处理同槽循环、旧流水与迟到买入。冻结策略独立验证，原断言不放宽。并行核对 P0-1 旧完整报告恢复，不能跳过同槽池与特殊地址核对，也不能拼新旧快照。
3. P1-5 已接入新买入。下一笔自然买入核对首次保全时点、延迟分类和复用情况。继续量化重复解析开销。49 条待核、36 条缺汇率、2 条付款无法独立拆分只作为本次回归基准。不得用现价、均价或费用分摊填空。
4. 后续按协议和证据维度补实源验收。保持历史恢复默认关闭，不重查旧 CA，不扫无关历史，不发测试或历史邮件，真实收件只等合资格自然事件。服务器暂停。不要用旧记录里的“未部署”或“已安装”推断今天的运行版本。

## 四、常用本地验证命令（隔离只读，不碰线上 8765/8766）

进入 `crypto-300-profit-mission/local-agent` 目录执行：

```bash
# 1. 跑工程与测试治理检查（极快，<1s）
python scripts/check_frank_governance.py

# 2. 跑全量离线验收门禁（自动覆盖所有非豁免 Python 测试 + Node 测试）
python scripts/accept_frank_rebuild.py --source-sha "$(git rev-parse HEAD)" --offline-fixtures-only

# 3. 语法与浏览器全套验收（需本机 Chrome、Node 和 Python Playwright）
node --check mission_agent/mission_control/static/app.js
python scripts/accept_frank_rebuild.py --source-sha "$(git rev-parse HEAD)" --isolated-chrome-only
```
