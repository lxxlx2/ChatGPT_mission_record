# Frank Dashboard — Cult UI 风格改造

基线：`c5fbe1c36911b1c619b4ef7ee8fc19a8cc5887a4`（远端 `codex/frank-rebuild-spec-20261122`，已核对）；独立设计分支 `design/frank-cult-ui-20261222`。本次只改前端呈现；不是修复此前数字、分类、API、任务续跑与账本逻辑问题。前期实际研究见 [显示规范](FRANK_DISPLAY_STANDARD_20261221.md)。

## 设计取舍

使用 [Cult UI](https://www.cult-ui.com/) 官网实际桌面页面作为视觉参考：近白色细纹底、黑色圆角主操作、细边框与轻层次、干净字号、紧凑导航。参考开源组件的设计语言，而不是照搬落地页或导入整套 React/Tailwind/Motion 工具链。Frank 现有 Python 静态服务不需要额外依赖、远程字体、脚本或资源请求。

- 顶栏：原有产品标题、页签和运行状态保留；抽象黑白标记、分段导航、选中态与键盘焦点。
- 买入和待核：筛选、分页、原交易、复制/CA 查询、收藏备注与同币明细保持原 DOM、原 JS；改表格、边框、主次按钮、响应式卡片、弹层。
- CA：摘要网格、筹码风险、持有人、开盘、池成交、钱包、故事浮层、历史恢复全部保持原数据和事件；改表面层次、数值视觉权重和交互状态。
- 旧审计：仍可通过原入口查看，深色审计主题保留；统一圆角与边框。
- 尊重 reduced-motion 和 forced-colors；用原本字体，避免新字体依赖。CSS 标签换缓存版本；HTML 除此 URL 外完全相同，所有生产 JS 和 Python 无改动。

## 验收

- Chrome 159 本机无窗口合成页面（禁止外部请求及 POST；无需启动 Dashboard）通过 `node tests/test_frank_rebuild_browser.cjs`，验证原始买入→异步补价、待核范围、历史及 CA A/B/A、已保存报告、狙击和风险缺证、叙事浮层位置、键盘焦点、320/390 窄屏及 740×350 横屏；新增主题实际计算样式、减弱动画断言，`external_or_POST=0`, `page_errors=0`。使用 `FRANK_STYLE_EVIDENCE` 可任选本地目录保存纯合成测试截图；视觉检查桌面买入/CA 和移动买入/CA 共四张。
- Node 前端/格式/证据 11 个测试文件：256/256 通过。
- Python dashboard priority layout / mission control dashboard / acceptance scope：57/57 通过。
- `node tests/test_frank_ca_browser.mjs` 真实本地 Handler / 合成 analyzer 37 项检查通过，8 次夹具 POST、真实 RPC/真实 CA POST/生产请求均为 0，浏览器无报错；临时服务与 profile 已清理。`node tests/test_frank_parallel_ca_browser.cjs` 两项隔离并行任务/recovery 流程通过。
- `git diff --check` 无问题。所有业务代码、真实请求、浏览器存储键、API、数据及生产设置保持不变。

## 生产边界与后续

接手时实际 Scanner 仍运行，而 Dashboard 8766 未监听，原服务未加载。旧运行指向 `2a2504fb6e2fbddae9bb4a37a1d982aac1eaf3e7`，既有本机验收指针为 `b7f71e4d43b00df3aa2b6a12604a07b1e874f8de`；设计分支基于更新的 GitHub 源码。仓库要求独立明确发布授权，因此本次没有启动生产 Dashboard、改变 Scanner、改账、执行真实 CA / RPC、发邮件或合并。合成回放通过不等同生产验证。既有显示规范、任务身份和列表增量工作保留，不在本次纯样式范围内静默改变；后续按业务优先级逐步处理。
