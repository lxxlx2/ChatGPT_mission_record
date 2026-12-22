# Frank 接续开发验收与待发布候选（2026-12-22 19:07 ICT）

用户明确要求继续此前中断的 Frank 开发，而不仅是改外观。已接续 [12/21 显示规范、业务问题与验收](FRANK_DISPLAY_STANDARD_20261221.md)。开发分支 `fix/frank-continuation-20261222` 的产品提交 `e587f66b2cf487b52f0d8ecd59ed246e24f816f8`；实际生产仍为 `955fa1f0337f4145c268f945410bdcc98ab8116e`（仅 Cult UI）。从生产固定 SHA 精确 cherry-pick 四项业务修复，候选 `deploy/frank-continuation-20261222` [`73ce5453153bdcf80967612c7c93b4252a9d2494`](https://github.com/lxxlx2/ChatGPT_mission_record/commit/73ce5453153bdcf80967612c7c93b4252a9d2494)，远端读回已核验。在已部署代码上只变更 Dashboard `mission_control/frank_buys.py`、static `app.js/index.html/styles.css`，未引入其他分支 Scanner、信号或通知代码。

完成：
1. CA 任务身份、前台隔离、暂停 A 看 B 不误重启、B 请求失败/完成后 A 保留、迟到恢复回执不串页，未知 POST 结果必须先 GET 核对，支持显式选择待恢复任务。
2. 价格/金额去近似标记但保留来源；FDV 不冒充流通市值；持仓金额与数量拆列、缺证独立显示。开盘/狙击计数用地址数、LP decimals 换算、开盘报告可手动读已绑定池逐笔。
3. 买入与待核列表每30秒仅缓存 GET；稳定不透明行键，保持可见范围与滚动、跨页刷新，分类变化和新买入真实反映，拒绝部分/迟到/错误快照，保留旧 USD 补充机制。

候选实测：260/260 Node、142/142 Python（另 1 可选 Python playwright 因未配置 FRANK_TEST_CHROMIUM 跳过；本机 Node Chrome 覆盖替代的真实浏览器流程及新增缓存列表验证），`test_frank_rebuild_browser.cjs` 及 `test_frank_parallel_ca_browser.cjs` 实际通过；研发分支此前 `test_frank_ca_browser.mjs` 37项真实隔离 Handler 流程通过。合成测试无生产请求/邮件/交易。未进行新真实 CA 扫描、未重启 Scanner、未部署候选。生产发布需独立授权。

未完：进一步验证历史市场标价的采集起止时点与过期规则（不盲目放宽）；GeckoTerminal 逐笔分页与 24h 本地下界、全量历史入口、真实 LP/开盘和 DBC 创建者卖出的原件验收、真实新买入分类/提醒端到端时延、价格覆盖及缺证情况。不能将合成回归当生产链上来源完整性。