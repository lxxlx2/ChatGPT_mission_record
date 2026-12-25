# Frank 开发接手总入口（AI Start Here）

**请所有接手开发的 AI / 开发者先读本文件，再开始改代码。**

---

## 一、唯一权威分支与历史谱系（不要跑偏）

- **唯一工作主线分支**：`frank/mainline`（基于原 `origin/fix/frank-continuation-20261222` @ `9424e24afbd0cf2cb70c3f4ea98cee588a88cad2` 演进，并已落盘工程规范、CI 门禁、测试全覆盖修正与 `runtime_io` 边界收敛）。
- **分支真实关系说明**：
  - `origin/codex/frank-rebuild-spec-20261122`（`c5fbe1c36`）停在 2026-12-21，落后 `9424e24af` 整整 30 个提交，**不要再基于它开发**。
  - `origin/deploy/frank-narrative-wallet-20261222`（`5bde11bea`）是 12-22 Dashboard `8766` 部署时的 cherry-pick 平行线（Scanner 部署版本为 `0d6718259`），少了 `negative_notifications.py`、`nontrade_window.py` 等 25 个文件差异；其功能改动已全部包含在 `9424e24af` → `frank/mainline` 中。
  - `origin/main` 仅在更新 `airdrop-tge-monitor` / 其他项目，不要往 `main` 直接合入未收敛的 Frank 实验分支。
- **生产安全红线**：严格遵守 [DEVELOPMENT_RULES.md](../../docs/DEVELOPMENT_RULES.md)（默认 `NO_DEPLOY / NO_RESTART / NO_REAL_RPC / NO_CA_POST / NO_TRADES / NO_MERGE / NO_PRODUCTION_WRITE`）。

---

## 二、当前真实进度快照（以 2026-12-22 主线盘点 + 2026-12-25 治理基线为准）

1. **需求盘点真实口径**（详见 [FRANK_MAINLINE_REAUDIT_20261222.md](../../docs/frank-functional/FRANK_MAINLINE_REAUDIT_20261222.md)）：
   - 现行 39 条需求：**已落地 13 项**、**待实源验收/补证 17 项**、**缺功能 7 项**（`C02, C03, C05, C06, C07, C08, C11`）、**明确延期/边界 2 项**（`F06 多人物真实启用`、`F08 自动交易 NO_GO`）。
   - 线上 33 份历史保存 CA 报告中，32 份完整性为 `INCOMPLETE_EVIDENCE`，样本集中在 PumpSwap(28) / Pump.fun(3) / Orca(2)。
   - 买入流水最新快照：91 笔已确认买入中 52 笔有美元证据（缺 39 笔）；47 笔待核分布于 38 个 Mint；自然买入 → Gmail 送达尚无新增部署后正向样本。
2. **本分支已先期为你解决的基础设施问题**：
   - **规范与单一待办**：落地 [FRANK_ENGINEERING_RULES.md](../../docs/FRANK_ENGINEERING_RULES.md)、[FRANK_FIX_BACKLOG.json](../../docs/frank-functional/FRANK_FIX_BACKLOG.json) 和 [FRANK_UI_DESIGN_GUIDE.md](../../docs/FRANK_UI_DESIGN_GUIDE.md)。
   - **测试与 CI 漏洞**：修复 `scripts/accept_frank_rebuild.py`（不再因文件名前缀漏跑 `test_narrative_supplement.py`、`test_control_health_freshness.py`、`test_audit_frank_signature_pages.py` 与 `test_sol_*` 等有效测试；`_chrome()` 改为检查 Node `playwright` 并明确登记打包的浏览器用例），新增 `.github/workflows/frank-mainline-gate.yml` 和自动化棘轮脚本 `scripts/check_frank_governance.py`。
   - **防御性编程清理示范**：在 `mission_agent/signals/runtime_io.py` 建立唯一边界文件与去重 JSON 读取器，已将 `person_scope.py`、`category_evidence.py`、`buy_admission.py`、`narrative_supplement.py` 迁入并由测试覆盖，其余重复实现已纳入治理棘轮清单。

---

## 三、下一步修复任务清单（按优先级顺序直接开干）

每完成一项，请同步更新 [FRANK_FIX_BACKLOG.json](../../docs/frank-functional/FRANK_FIX_BACKLOG.json) 中对应 `id` 的 `status`，并把简要事实更新到 [STATUS.md](STATUS.md) 顶部：

### 1. P0 — 先修 3 个真实逻辑漏洞
1. **`P0-1` 补全 Scoped `holders` / `opening` 角色与池储备解析**
   - 文件：`mission_agent/meme/cluster.py`（`_opening_report` 对比 `_holder_snapshot`）
   - 问题：`_opening_report` 仅运行 `_checked_holder_ranks` 与 `apply_sufficient_top10`，跳过 `pool_vault_snapshot`、`attach_pool_holder_roles` 和 `special_role_snapshot`，导致 `holders`/`opening` 独立视图无法剔除普通池 PDA 和特殊地址。
2. **`P0-2` 让 `LATE_ACTIVE_TRADE_REVIEW` 进入自动分类队列**
   - 文件：`mission_agent/signals/scanner.py`（`_capture`）、`mission_agent/signals/auto_buy_category.py`
   - 问题：迟到交易弹出 `trade`/`trade_legs` 后直接跳过 `route_buy` 分支，导致既无 `trades` 行也无 `research_buy`，`AutoBuyCategory`/`KeylessBuyCategory` 完全无法为其排期分类。要求只读发现 Mint 排期，绝不触发邮件/本地提醒。
3. **`P0-3` 修复 `_route_rows` 硬编码过滤 `USDC` 与全表扫描**
   - 文件：`mission_agent/mission_control/frank_buys.py`（`_route_rows`）
   - 问题：SQL 写了 `AND (instr(s.body, ?) OR s.alert_reason='LATE_ACTIVE_TRADE_REVIEW')` 传入单一 `USDC`，漏掉非迟到的 SOL / USDT 路由未知买单；且 CTE 对全表 `signatures` 先跑 `row_number()` 再按 `person_id` 与时间过滤。

### 2. P1 — 清理过度防御、Server 状态混乱与重复代码
4. **`P1-1` 解除 `app.js` 过度客户端自审**
   - 移除 `loadClusterNarrativeSupplement` 15 键数锁死（同步调整 `tests/test_narrative_supplement.py` 和 `tests/test_frank_ca_report_render.mjs` 键数脆性断言）；移除 `renderPumpLpSupply` / `renderMeteoraPoolLock` 对上游 Git blob SHA 的硬编码；移除 `clusterOrdinaryTopHolders` 客户端 `BigInt` 复算吞数据逻辑和 22 币种静态白名单；给 `clusterParkedJobs` 加容量上限。
5. **`P1-2` 修复 `server.py` 缓存遮蔽与路由债务**
   - 修复 `latest()` 中旧 `latest.json` 永久遮蔽更新的 `latest-overview-job.txt` 问题；统一 `submit()` 中 `holders`/`opening`/`full` 的缓存复用策略；`do_POST` 暴露显式公开错误码而不是吞成 `INVALID_CLUSTER_REQUEST`；统一 `do_GET` 同源校验；下线已取消的 K 线接口 `/api/cluster-market-series`。
6. **`P1-3` 修复哈希污染与状态契约不一致**
   - 将 `source_rpc: RPC` 移出 `frank/parser.py` `evidence_sha256`；将后台动态变化的 `assets`/`reasons` 移出 `frank_buys.py` 分页游标 `binding`；让 `scanner.py` 健康状态写标准 UTC RFC3339 时间与真实异常编码（不再一律硬编码 `CURSOR_GAP_UNRESOLVED`）；支持复合买单按合法目标 Mint 腿分别准入。
7. **`P1-4B` 清零治理棘轮清单**
   - 把 `scripts/check_frank_governance.py` 允许列表里剩余的内联 `O_NONBLOCK` / `object_pairs_hook` 文件全部迁移到 `signals/runtime_io.py`，并将两套 FIFO、三套 Registry 合并为唯一实现。

### 3. 前端改造（解决界面丑陋与 4,707 行巨石）
- **`UI-1` 按 [FRANK_UI_DESIGN_GUIDE.md](../../docs/FRANK_UI_DESIGN_GUIDE.md) 改造界面与拆模块**：
  - 删除三代叠拼 CSS 与斜纹噪点，采用统一 Token（冷暖浅灰底 `#F8F9FB` + 白卡 `#FFFFFF` + 标准 `400/500/600` 字重 + 语义 Badge）；
  - 剥离低频运维工具进独立工具抽屉；增加买入 KPI 摘要、右侧详情滑出抽屉、CA 筹码分段条形图可视化；
  - 将 `app.js` 拆分为原生 ES Modules（不新增构建链）；同步更新 `test_frank_pending_browser.cjs` 里的老青绿 RGB 断言。

### 4. P2 — 六协议真样本、美元覆盖与端到端闭环
- 按 `FRANK_FIX_BACKLOG.json` 推进 `P2-1` / `P2-2`：补充 6 大协议（Pump / PumpSwap / Meteora DBC / DAMM v2 / DLMM / Raydium / Orca）脱敏真实 Fixture 与 LP 验证、闭环已关闭账户历史，并在获用户显式授权后采集真实自然买入 → Gmail 送达正例。

---

## 四、常用本地验证命令（隔离只读，不碰线上 8765/8766）

进入 `crypto-300-profit-mission/local-agent` 目录执行：

```bash
# 1. 跑工程与测试治理检查（极快，<1s）
python scripts/check_frank_governance.py

# 2. 跑全量离线验收门禁（自动覆盖所有非豁免 Python 测试 + Node 测试）
python scripts/accept_frank_rebuild.py --source-sha "$(git rev-parse HEAD)" --offline-fixtures-only

# 3. 语法与浏览器全套验收（需本机 Chrome + Node playwright）
node --check mission_agent/mission_control/static/app.js
python scripts/accept_frank_rebuild.py --source-sha "$(git rev-parse HEAD)" --allow-partial --chrome
```
