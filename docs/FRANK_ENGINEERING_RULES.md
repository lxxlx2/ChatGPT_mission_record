# Frank 模块工程、数据与测试规范

适用 Frank 前后端代码、测试、工作流和交接文档。仓库交付与生产授权遵循 [AGENTS.md](../AGENTS.md) 和 [DEVELOPMENT_RULES.md](DEVELOPMENT_RULES.md)。界面与数字口径见[页面指南](FRANK_UI_DESIGN_GUIDE.md)。

## 1. 分支与进度

- 基于 `frank/mainline` 的最新固定 SHA 开发和验收。使用独立工作树时保留其他未提交改动。历史 `deploy/*` 和 `fix/*` 只用于追溯，不另建长期并行发布线。
- 接手先读 [HANDOFF_START_HERE.md](../crypto-300-profit-mission/meme/HANDOFF_START_HERE.md) 和 [FRANK_FIX_BACKLOG.json](frank-functional/FRANK_FIX_BACKLOG.json)。修复后更新相应条目和 [STATUS.md](../crypto-300-profit-mission/meme/STATUS.md) 顶部摘要，区分代码、实测、本机 Dashboard 与 Scanner 各自版本。常规进度不再新建按日期命名的 Markdown。
- 提交只含脱敏证据。私有原件、令牌、RPC 地址和生产日志留在本机。部署、重启、真实查询、通知和交易各按用户授权范围执行。更新本机 Dashboard 不自动包含 Scanner、服务器或邮件。

## 2. 代码复用与模块边界

- `scripts/check_frank_governance.py` 同时检查 `mission_agent/` 和 `scripts/`。生产 Python 上限 348 个文件、66,532 行，JavaScript 上限 12 个文件、6,657 行。单文件上限分别为 `app.js` 3,050 行、`cluster.py` 3,000 行、`server.py` 1,980 行、`styles.css` 935 行和 `test_frank_ca_report_render.mjs` 2,400 行。拆分时同时检查总量。相对第一阶段基线 `f9d3bd4bf`，双窗对账、原件核对、信号与时间线验收、行情保全等生产代码净增 Python 725 行和 JavaScript 6 行。按实际行数登记，文件数与单文件上限不变。
- 余额、指令与精度从同一笔交易的 `ParsedTransaction` 复用。按现有职责限制 `_signature`、`_balances`、`_instructions`、`_uint`、`_units` 的定义位置与数量。避免在新脚本或局部作用域复制同类实现。
- 历史修复与实时信号解耦，默认关闭。保留脱敏错误和中断位置，退出回收工作线程。双源可能共同缺失或交易没有账户端点时，按已授权签名和区间独立核对，记录来源重叠与空值。不得以核对之名另建常驻采集器。
- 处理磁盘文件和严格 JSON 时复用 `signals/runtime_io.py` 的文件类型、路径、大小、编码与重复键检查。外部 RPC、DEX 和 HTTP 的内容由相应接口校验。不要在各业务模块复制底层读取逻辑。
- 仅复用语义一致的逻辑。`wallet_cost_fifo.py` 的 Frank 账本与 `wallet_pnl.py` 的单币钱包回放有不同的证据范围。抽取公共计算前，分别回放同槽顺序、跨计价币和成本缺口，核对两条路径的原有结果。
- `signals/registry.py` 的启用用户、`meme/registry.py` 的命名空间和 `signals/person_scope.py` 的只读分区各有约束。共享解析时保持启用权限与分区隔离，避免把只读分区接到通知链。
- 移除废弃入口时同时验证相邻能力。例如下线 K 线路由时验证逐笔成交仍可按池读取。

## 3. 数据与接口

**交易证据。** 买入事实、付款归属、代币分类、通知资格分别判断。迟到的买入可提供只读分类线索，不触发历史信号或补发邮件。多币路由按可核的付款资产、精度和交易腿处理，不按单一币种字符串筛选。

**时间和金额。** 同一字段保持明确的时区、单位和精度。成交同秒核对使用原成交时间，保留更精细的原始时间与槽位证据。旧接口、落盘原件和签名校验保持兼容。链上数量保留原始整数与精度，计算使用精确值。缺值与零、实付与折算、未请求与未核实分开表示。格式变更只影响展示，不能反写原始证据。

**身份与分页。** 区分交易身份、完整原件校验和分页结果范围。交易身份应独立于可轮换的 RPC 凭据。变更哈希字段前验证旧记录的读取、去重和恢复。分页需要保证当前用户、筛选范围和分类集合一致。若更新会改变哪些行入列，应使用一致快照或让列表重新同步，验证待核转确认、跨页无重漏后再移除旧绑定。

**持仓与报告。** `overview`、`holders`、`opening`、`full` 可以省略未请求的维度。提供持仓排名的入口共用余额汇总、池储备、金库和特殊地址识别逻辑。跨页校验快照、去重并合并同钱包余额。缺供应量或时点不匹配时保留余额，占比留空。不能把固定页数、条数上限或样本排名当作全量结果。读取和续跑核对链、CA、任务与父报告，切换任务不丢进度。

## 4. 浏览器与后端职责

后端校验证据和业务语义，前端负责安全渲染、格式化和交互状态。

- 新 CA 报告应在生成期编译持仓与池子展示信息。读取时仅复用与报告内容绑定的已验证版本。旧报告兼容计算可按已核原件摘要缓存，禁止以 CA 字符串跨快照共享。
- 前端不以 JSON 精确键数、固定 Git Blob SHA 或复制的币种清单作为展示条件。新增可选字段应兼容。未知状态或证据不足时，只留空受影响的字段，保留其他可核信息。
- 保留安全外链过滤、文本转义、任务归属、数值类型和单位检查。不要因局部字段异常隐藏整份报告。
- 旧报告中已舍为零的占比可用可核的原始余额和供应量恢复。替换这条兼容路径前，需验证旧报告的小额持仓、缺分母和时点不一致三种结果。保留精确整数运算，避免转成浮点数后丢失精度。

## 5. 验收范围和交付证据

分别记录新增用例的输入来源、真实留档的去重签名、外部定向比对的子集和故障注入的个数。受控数据上的真实浏览器和本机在用页面分开报告。

先明确样本、独立预期和失败条件，再改实现。针对实际缺陷复现失败，用保存的原件核对修复结果，补足边界和异常分支。外部服务可以隔离或模拟，关键计算仍走真实实现。验证逐笔身份、总数和余额能发现数据遗漏，不能用模拟调用比例或对象键数替代这些检查。

`scripts/accept_frank_rebuild.py` 递归发现 `tests/` 下的 Python 与 JavaScript 测试，显式豁免的其他项目见 `EXEMPT_NON_FRANK_PYTHON_TESTS`。浏览器用例单独登记执行或由已登记的套件调用。交互和布局用真实浏览器，纯渲染函数可单独测，不扩充旧的 `node:vm` 假 DOM 脚本。

在 `crypto-300-profit-mission/local-agent` 的干净固定提交上执行。主线工作流 [Frank Mainline Gate](../.github/workflows/frank-mainline-gate.yml) 分开运行离线与浏览器任务。

```sh
python -B scripts/check_frank_governance.py
python -B scripts/accept_frank_rebuild.py --source-sha "$(git rev-parse HEAD)" --offline-fixtures-only
python -B scripts/accept_frank_rebuild.py --source-sha "$(git rev-parse HEAD)" --isolated-chrome-only
```

- 离线任务验证 Python 与 Node，浏览器专属用例在隔离任务中执行。后者分别检查 Node 和 Python Playwright 以及可运行的 Chrome 或 Chromium。缺少驱动或未运行的阶段按实际结果记录。
- 保留固定 SHA、命令、各阶段结果、失败或未执行范围。`--allow-partial` 可能在结果为 `PARTIAL` 时返回零，需核对结果正文。
- 原件回放、独立钱包区间、实源数据、本机部署后页面和自然邮件收件各有独立证据。离线与隔离浏览器通过仅覆盖执行过的场景，不能据此宣称全部实源已验或获得发布授权。
