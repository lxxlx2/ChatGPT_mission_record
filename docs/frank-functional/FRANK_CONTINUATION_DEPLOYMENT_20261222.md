# Frank 接续业务修复部署（2026-12-22 19:11 ICT）

用户单独确认「直接部署业务修复」。旧运行版 `955fa1f0337f4145c268f945410bdcc98ab8116e`，新运行版 [`73ce5453153bdcf80967612c7c93b4252a9d2494`](https://github.com/lxxlx2/ChatGPT_mission_record/commit/73ce5453153bdcf80967612c7c93b4252a9d2494)（`deploy/frank-continuation-20261222`）。精确老基线候选的260 Node、142 Python、2组 Chrome回归已验证。实际发布文件逐字节比对只变更4项 Dashboard 运行文件：`mission_control/frank_buys.py`、static app.js/index.html/styles.css；`mission_agent` / `scripts` / `config` 无其它差异。

- 发布前检查25个 CA 持久任务检查点：23 DONE / 2 历史 RUNNING（无活动锁）、0 活动、0 未核实。无实际 CA 查询重发；保留全部旧检查点。
- 第一次 bootout/bootstrap 遇到 launchd 短暂 I/O 错误；旧启动器回滚且旧服务实际恢复监听。随后用已加载的同一 Dashboard LaunchAgent kickstart 切换，正常。旧版与备份保留；没有重启 Scanner，其进程和启动次数保持不变。
- 实际监听 127.0.0.1:8766，launchd running；HTTP 首页和 app.js 与候选文件逐字节一致。runtime HTTP200 / LIVE。真实本地确认、待核列表各30行 / 30个唯一 opaque row key，均有下一页，`list_refresh_supported: true`。
- 实际 Chrome 拦截测试：确认/待核各30行，明确观测到一次30秒自动缓存GET，CA输入可见，0页面错误，2个主动价格刷新标头抑制，0外部或POST；未输出实际交易标识及钱包，未执行邮件、CA查询、链上请求或资金操作。
- 业务修复已真实发布。实时链上完整率、价格覆盖和剩余来源/分页问题仍待继续按验收流程验证，不等同全部功能生产验收。
