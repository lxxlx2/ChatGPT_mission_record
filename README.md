# ChatGPT Mission Record

这是长期自动化任务与 Crypto 研究的可审计仓库。

**Frank 执行金额与交易方式权限（2026-10-19 更新）：** 用户明确否认此前固定的跟单金额、默认下单量和自动执行假设。现行要求见 [用户自行决定交易金额与执行方式](docs/FRANK_USER_CONTROLLED_EXECUTION_20261019.md)。Frank 继续监控真实钱包行为与信号，任何 Jupiter 可执行报价必须有用户明确指定的研究金额；不能把历史预设金额作为买卖条件。冻结历史证据保持不变，已废止的建议没有未来效力。

**Frank 当前主线**见[重做技术方案](docs/frank-functional/FRANK_REBUILD_DESIGN_20261122.md)与[本机运行状态](crypto-300-profit-mission/meme/STATUS.md)。

**Frank 方案 3 历史记录（2026-10-20）：** 保留既有 ACCUMULATION/MULTIPLE 买入提醒，新增不依赖预设购买金额的 Frank 行为分析和风险提醒。当前仅已更新 [开发计划](docs/MONITORING/frank-release-20261020/FRANK_AMOUNT_INDEPENDENT_INTELLIGENCE_PLAN.md)，**功能尚未开发，旧无金额 WAIT-only 策略候选不得签署上线**；相关材料在 [Draft PR #142](https://github.com/lxxlx2/ChatGPT_mission_record/pull/142)。真实部署/通知许可仍为 `PRODUCTION_NO_GO`。

仓库分成两层：
1. **运行层**：保存当前 runtime、state、health、alerts、delivery 与 audit。
2. **研究层**：按项目 / token / Meme / NFT 组织可复用研究。

完整结构规则：
- `docs/REPOSITORY_STRUCTURE.md`
- `docs/X_TECHNICAL_POST_WRITING_GUIDE.md`

## 内容导航

| 类别 | 位置 | 用途 |
| --- | --- | --- |
| 监控任务 | `crypto-daily/`, `airdrop-tge-monitor/`, `crypto-300-profit-mission/`, `docs/MONITORING/` | runtime、state、health、alerts、audit |
| 项目分析 / 项目记录 | `research/projects/` | 项目尽调、公售、协议、产品、时间线 |
| 代币 / 二级 / 合约 / 妖币分析 | `research/tokens/` | tokenomics、现货/永续、funding/OI、回购、挤空模型 |
| Meme 分析 | `research/memes/` | Meme 叙事、社区传播、launchpad、筹码和交易研究 |
| NFT 分析 | `research/nfts/` | mint、collection、creator、rarity、二级和出售研究 |

## 当前自动化 / runtime 状态（各任务以最新权威文件为准）

### Crypto 每日情报
- **ACTIVE**
- 当前任务采用 08:10 prebuild、09:10 primary、10:10/11:10 recovery，并保留其他 bounded collection 时点。
- Runtime authority: `crypto-daily/` 下最新 spec/runbook。

### 全项目空投与 TGE 监控
- **ACTIVE**
- 当前 schedule: 每小时 `:50` Asia/Bangkok。
- Runtime authority: `airdrop-tge-monitor/AUTOMATION_RUNTIME.md` 及其最新 gate/state 文件。

### $300-3000 Crypto Mission

当前 canonical 状态：
- `crypto-300-profit-mission/MISSION_SPEC.md`（长期政策，包括逐项资产 >=$1 计入口径）
- `crypto-300-profit-mission/state/latest.md`（最新模块状态）
- `crypto-300-profit-mission/portfolio/current.md`（最新钱包及 CEX 来源时间）
- `crypto-300-profit-mission/performance/current.md`（初始 $300 + 原六个 Credits 的收益归因）
- `crypto-300-profit-mission/STATUS_SCOPE_2026-10-04.md`（2026-10-04 历史范围快照）

当前模块：
- Frank local deterministic signal: **LIVE**；ACCUMULATION 本地通知 LIVE；MULTIPLE 本地通知 + Gmail LIVE；GPT signal authority 已移除。
- NFT opportunity radar: **SPEC_PRESENT / RUNTIME_PAUSED**。
- MONSTER / 妖币: **V3 2024 验证未通过；V4 在 Draft PR #30 进行研究，尚未批准实盘监控、邮件或交易**。
- CORE PRICE / “整体走势”: **PAUSED**。
- `$300-3000` umbrella GPT task: **PAUSED 2026-10-04**，因为没有剩余实质授权 lane。
- legacy `$300 Crypto资产状态监控`: **DISABLED**。
- production trading: **NO_GO**。

Frank 当前不依赖 ChatGPT scheduler；它由本地 deterministic runtime 独立运行。2026-10-10 PR #29 已合并，用户 Mac 上先前授权的 Loop/Dashboard 部署曾通过 7 项只读验收；实际后续运行以本地健康检查为准。

### 美股每日晨报
- **ACTIVE**
- 属于独立任务，不受 `$300-3000` Mission task 暂停影响。

详细任务导航可继续参考：
- `docs/MONITORING/README.md`
- `docs/CRYPTO_AUTOMATION_ARCHITECTURE.md`

如果这些历史导航与最新 canonical runtime/status 冲突，以各模块最新 `MISSION_SPEC` / `AUTOMATION_RUNTIME` / dated status 为准。

## 自动运行 audit

新自动运行采用 append-only：

```text
<task>/runs/YYYY-MM-DD/HHMMSS-start.md
<task>/runs/YYYY-MM-DD/HHMMSS-final.md
```

旧的 `HHMMSS.md` / `HHMMSS.json` 是 immutable historical audit，不批量改名。

`scheduler last_run_time` 只表示触发过；是否成功必须看 durable final audit、delivery receipt 和对应 lane 的真实结果。

## 命名规则

人工研究文件：

```text
<entity>-<purpose>.md
```

H1 必须同时写清：
- 对象是什么；
- 这份文件在做什么。

例如：
- `# JUMP / Jumper Legion 公售参与计划与项目跟踪`
- `# Jack / Visualize Value Credits NFT 持仓、稀有度与挂单记录`
- `# PONS 二级市场、回购机制与合约持仓记录`

Dated status/scope snapshot 使用已有稳定格式，例如：
- `STATUS_SCOPE_2026-10-04.md`

自动 audit 保持机器稳定命名，不为了美观批量重命名。

## 重构安全规则

整理仓库不能破坏监控。

普通整理禁止直接移动：
- `crypto-daily/`
- `airdrop-tge-monitor/`
- `crypto-300-profit-mission/`

这些 current pointers 保持路径稳定：
- `portfolio/current.md`
- `performance/current.md`
- `state/latest.md`
- `health/current.md`

任何被 runtime 使用的文件如需迁移：
1. 先创建新 canonical 文件；
2. 更新已知引用；
3. 保留旧 compatibility path；
4. 等真实 runtime 验证通过；
5. 再决定是否删除 legacy alias。

除非用户明确要求，仓库整理、修复和 QA 不创建新 automation。

## 数据真实性

- 禁止使用中文网站作为 Crypto / TGE / Mission 的确认来源；
- 官方、一手链上、交易所原始数据优先；
- 钱包实时值优先于历史快照；资产展示逐项独立核实 **>=1 USD 才计入已标价资产**，低于 $1 不计入展示合计，未定价/未查全保留 UNRESOLVED；
- 私有交易场所未连接时只能使用 `USER_CONFIRMED` + freshness；
- provider failure 不等于余额为 0；
- 未识别 / 垃圾资产不计入 NAV；
- 钱包余额变化不能自动当成 PnL；
- paused module 不得伪装成正在提供 coverage。
