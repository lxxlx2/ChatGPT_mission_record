# Frank 开发接手总入口（AI Start Here）

**请所有接手开发的 AI / 开发者先读本文件，再开始改代码。**

---

## 一、唯一权威分支与历史谱系（不要跑偏）

- **唯一工作主线分支**：`frank/mainline`（基于原 `origin/fix/frank-continuation-20261222` @ `9424e24afbd0cf2cb70c3f4ea98cee588a88cad2` 演进，并已落盘工程规范、CI 门禁、测试发现规则与 `runtime_io` 边界收敛）。
- **分支真实关系说明**：
  - `origin/codex/frank-rebuild-spec-20261122`（`c5fbe1c36`）停在 2026-12-21，落后 `9424e24af` 整整 30 个提交，**不要再基于它开发**。
  - `origin/deploy/frank-narrative-wallet-20261222`（`5bde11bea`）是 12-22 Dashboard `8766` 部署时的 cherry-pick 平行线（Scanner 部署版本为 `0d6718259`），少了 `negative_notifications.py`、`nontrade_window.py` 等 25 个文件差异；其功能改动已全部包含在 `9424e24af` → `frank/mainline` 中。
  - `origin/main` 仅在更新 `airdrop-tge-monitor` / 其他项目，不要往 `main` 直接合入未收敛的 Frank 实验分支。
- **生产安全红线**：严格遵守 [DEVELOPMENT_RULES.md](../../docs/DEVELOPMENT_RULES.md)（默认 `NO_DEPLOY / NO_RESTART / NO_REAL_RPC / NO_CA_POST / NO_TRADES / NO_MERGE / NO_PRODUCTION_WRITE`）。

---

## 二、当前进度和证据范围

[STATUS.md](STATUS.md) 记录最近一轮验收和本机版本。[FRANK_FIX_BACKLOG.json](../../docs/frank-functional/FRANK_FIX_BACKLOG.json) 记录每项代码进展。代码完成、Dashboard 已更新、Scanner 已更新、实源验证分别核对。

- 12 月 26 日保存的 Frank 快照有 95 笔已确认买入和 48 笔待核。已确认中 53 笔能按成交同秒折算，40 笔缺唯一价格，2 笔缺可独立归属的付款。原值和估值来源可在同币明细查看。
- 12 月 27 日本机 Dashboard 8766 已安装 a3b36cd2f。从同一份报告再次点击完整尽调，已完成就直接回读，已暂停且可续就接回原任务。7 枚币共 33 份 CA 原件与 25 份进度都已保留。历史报告可从全部任务按编号读取，开盘按同一份摘要及持仓快照核对。中断换 Key 通过隔离进程和原件副本回放。验收范围见 [当前状态](STATUS.md)。
- Scanner 仍运行 431855036。65 枚币的 143 笔买入和 102 笔卖出已对照独立原件清单，另 4 笔列表范围外卖出已按原件核对。采集缺口、混合买卖和迟到补分类已通过隔离验收。混合正例采用构造交易，迟到条件用真实原件模拟。自然事件和邮件时效仍待验。
- [12 月 22 日需求复核](../../docs/frank-functional/FRANK_MAINLINE_REAUDIT_20261222.md) 保留了 39 条需求的历史判断。其覆盖率和当时版本不代表当前运行情况。

## 三、下一步

1. 继续对照历史报告验证后端占比输出。保留小额精度和可续跑进度。
2. 继续核对 Scanner 来源证据兼容、无法分离的复杂路由与自然事件。分页只因列表成员或证据变化失效。旧哈希按原口径回放。
3. 依据 [工程规则](../../docs/FRANK_ENGINEERING_RULES.md) 复用等价的文件读取逻辑，按 [界面规范](../../docs/FRANK_UI_DESIGN_GUIDE.md) 继续拆分样式和组件。不要合并不同成本口径或不同分母的指标。
4. 按协议和能力记录实源缺口。缺证美元保持空值。真实邮件送达只等符合规则的自然事件，不发测试邮件、不补发历史邮件。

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
