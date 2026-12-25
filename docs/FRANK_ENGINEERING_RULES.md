# Frank 模块工程、数据与测试强制规范（Engineering Guardrails）

**状态：生效中（Frank 主线强制规范）**  
**适用范围**：`crypto-300-profit-mission/`、`docs/frank-functional/`、`.github/workflows/frank-*` 及所有 Frank 相关前后端代码与测试。  
**配套文档**：[AGENTS.md](../AGENTS.md) · [DEVELOPMENT_RULES.md](DEVELOPMENT_RULES.md) · [HANDOFF_START_HERE.md](../crypto-300-profit-mission/meme/HANDOFF_START_HERE.md) · [FRANK_UI_DESIGN_GUIDE.md](FRANK_UI_DESIGN_GUIDE.md)

---

## 1. 分支、进度与文档“单点权威”制

1. **唯一集成分支：`frank/mainline`**
   - Frank 所有新开发、Bug 修复、前端改版与规范迭代，**只允许基于远端 `frank/mainline` 最新固定 SHA 拉取短期主题分支**，经自测与审查通过后合并回 `frank/mainline` 并立即删除临时源分支。
   - **严禁在同一天拉出多个平行的 `deploy/*`、`fix/*`、`design/*` 分支来回 cherry-pick**。历史遗留分支（如停在 12-21 的 `codex/frank-rebuild-spec-20261122`、12-22 的 `deploy/frank-*`）不再作为新功能开发基准。
2. **唯一进度与待办入口**
   - AI 接手前先读 [HANDOFF_START_HERE.md](../crypto-300-profit-mission/meme/HANDOFF_START_HERE.md) 和 [FRANK_FIX_BACKLOG.json](frank-functional/FRANK_FIX_BACKLOG.json)。
   - 运行与历史基线唯一索引在 [STATUS.md](../crypto-300-profit-mission/meme/STATUS.md)。
   - **禁止继续新建“按日期命名的零散进度/验收报告 Markdown”**（`docs/frank-functional/` 已有 59+ 份，只归档不新增）；任务状态变更直接更新 `FRANK_FIX_BACKLOG.json` 与 `STATUS.md` 顶部摘要，机器实测输出保留为 JSON Receipt 或 PR 描述。

---

## 2. 架构边界与文件体积红线（防继续膨胀）

1. **巨石文件“只减不增”棘轮锁**（由 `scripts/check_frank_governance.py` 自动检查）：
   - `mission_control/static/app.js`（当前基线 4,707 行）
   - `meme/cluster.py`（当前基线 3,345 行）
   - `mission_control/server.py`（当前基线 2,225 行）
   - `mission_control/static/styles.css`（当前基线 1,442 行）
   - `tests/test_frank_ca_report_render.mjs`（当前基线 2,980 行）
   - 任何新功能、新面板或复杂修复，不得继续堆高上述大文件行数；涉及修改大文件时须同步按领域拆出子模块（单文件目标 ≤ 400–600 行）。
2. **禁止平行轮子（Single Source of Truth）**
   - 新增工具前先检索既有模块。同一能力全仓只保留一套实现：
     - **文件与严格 JSON 入界读取**：统一使用 [runtime_io.py](../crypto-300-profit-mission/local-agent/mission_agent/signals/runtime_io.py)，禁止继续在其他模块手写 `O_NONBLOCK` / `O_NOFOLLOW` / `S_ISREG` / `object_pairs_hook` 去重样板代码。
     - **钱包 FIFO / PnL 核算**：须收敛 `wallet_cost_fifo.py` 与 `wallet_pnl.py` 为单一核心引擎。
     - **人物/钱包注册表**：须收敛 `signals/registry.py`、`meme/registry.py`、`signals/person_scope.py` 的重复解析；业务层禁止新增硬编码 `person_id == 'frank'`。
3. **死代码与废弃接口清理**
   - 明确不再恢复的需求（如 K 线 `/api/cluster-market-series`、旧 30 美元默认询价等）在相关模块改动时须清理或显式标注废弃下线，不再背负维护成本。

---

## 3. 防御性编程与信任边界规范（禁内部过度自审）

必须明确区分 **“不可信外部输入边界”** 与 **“内部系统/同源前后端之间”**：

1. **外部边界（链上 RPC、DEX API、本地磁盘配置文件、HTTP 入口）**：
   - 在边界函数统一完成大小限制、类型检查、编码检查、去重键检查与失败关闭（fail-closed），由 `signals/runtime_io.py` 统一承载，内部业务函数只消费验证后的结构化对象。
2. **同源前后端之间（Python `server.py` ↔ 同源浏览器 `app.js`）**：
   - **后端是唯一真值与语义校验权威；前端是纯渲染器。**
   - **严禁**在前端 JS 中继续新增（且应逐步清理已有）：
     - 精确 JSON 键总数锁死检查（如 `Object.keys(x).length === 15`）；
     - 硬编码上游仓库 Git Commit / Blob SHA 常量（如 `'d907b16a...'`、`'2a9ab1d5...'`）；
     - 同步后端的白名单常量数组（如 22 个桥接币种数组，应由后端直接返回显示元数据/文案）；
     - 用 `BigInt` 复算后端已算好的业务份额并以“不一致”为由**静默 `return ''` / `return null` 吞掉整块数据**。
   - 前端只保留三类保护：**XSS HTML 转义（`esc()`）**、**安全外链白名单（`https://`）**、**异常/未知枚举时的优雅降级展示（保留基础数据 + 显示未知状态提示，绝不悄悄消失）**。
3. **内容哈希纯洁性**
   - 用于交易身份、报告校验与分页游标绑定的哈希（`evidence_sha256`、`report_sha256`、cursor `binding`），**严禁包含运行时环境配置（如全局 `source_rpc` 字符串）或后台会随时间变化的完整缓存字典（如全量 `assets`/`reasons` 映射）**。

---

## 4. 统一 Data Schema 与作用域一致性规范

1. **时间格式统一**：
   - 内部计算与 SQLite 存储：统一整数 Unix epoch（秒）。
   - HTTP JSON 响应与落盘 JSON 证据：统一 UTC RFC3339 `Z` 字符串（例如 `2026-12-22T12:00:00Z`），禁止同一接口混传 float epoch、int epoch、`+00:00` 与本地时间。
2. **数值、美元与缺失状态统一**：
   - 链上原始数量统一 `{ "raw": "<uint_str>", "decimals": <int> }`；
   - 美元金额与估价逐步收敛为显式状态结构 `{ "value": "<decimal_str|null>", "status": "VERIFIED|ESTIMATED|UNAVAILABLE|NOT_REQUESTED", "reason": "<CODE|null>" }`，禁止混用 `null`、`"UNRESOLVED"`、`"PARTIAL"` 表达不同语义。
3. **作用域子集完整性（Scope Parity）**：
   - `overview` / `holders` / `opening` / `full` 只允许裁剪“**未请求的维度**”。
   - 凡已请求并交付的维度（例如 `holders` 独立持仓快照中的 Top10 排除规则），必须经过与 `full` 完全一致的完整识别链（含 `pool_vault_snapshot` + `attach_pool_holder_roles` + `special_role_snapshot`），禁止派生入口绕开关键角色校验。

---

## 5. 测试与 CI 门禁规范

1. **零漏跑原则（Zero Silent Skips）**：
   - `scripts/accept_frank_rebuild.py` 自动发现并执行 `tests/test_*.py` 下所有非明确豁免测试（`EXEMPT_NON_FRANK_PYTHON_TESTS` 仅豁免 Monster/Price/Phase/Fomo 旧项目测试）；新增任何 `test_*.py` 自动进入离线门禁，不再受文件名前缀白名单限制。
   - 全部浏览器 E2E 用例必须有归属登记（独立执行于 `_chrome()` 或明确聚合入口，且检测 Node `playwright` 而非 Python 包）。
2. **CI 必须随主线触发**：
   - `.github/workflows/frank-mainline-gate.yml` 在每次 `push` 到 `frank/mainline` 及相关 `PR` 时自动运行语法检查、治理棘轮校验与全量离线测试矩阵。
3. **反对“自证式 Mock”和脆性测试**：
   - 核心解析、分类、FIFO、持有者排除与路由归因逻辑必须以**纯函数 + 脱敏真实链上 Fixture** 测试为主；单个新测试文件若 >30% 用例依赖 `monkeypatch`/`MagicMock` 替换内部实现，须拆分或重写为真实协作者测试。
   - 禁止在测试中写 `assert len(result) == N` 这类锁死键数、阻断 Schema 向后兼容演进的脆性断言。
4. **淘汰 `node:vm` 假 DOM 扩张**：
   - 停止向 `tests/test_frank_ca_report_render.mjs`（2,980 行假 DOM 沙盒）新增测试；新前端交互与视觉回归全部用真实 Chromium Playwright 测试，渲染纯函数抽为 ES Module 做轻量单元测试。

---

## 6. 交付自检表（每次合入 `frank/mainline` 前）

- [ ] `PYTHONPATH=. pytest -q tests/test_frank_governance.py`（或 `python scripts/check_frank_governance.py`）通过，棘轮计数只降不升；
- [ ] `python scripts/accept_frank_rebuild.py --source-sha "$(git rev-parse HEAD)" --offline-fixtures-only` 全绿通过；
- [ ] 如修改前端页面或样式，已通过相关真实 Chromium 浏览器用例验证桌面与移动端无横向溢出与报错；
- [ ] 已同步更新 `docs/frank-functional/FRANK_FIX_BACKLOG.json` 对应任务状态及 `STATUS.md` 简要记录（严守 `NO_DEPLOY / NO_REAL_RPC / NO_MAIL` 未授权不动生产边界）。
