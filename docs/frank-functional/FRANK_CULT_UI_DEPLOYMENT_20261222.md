# Frank Cult UI 本机部署验收（2026-12-22 18:55 ICT）

用户明确授权恢复 8766。实际旧运行版 `2a2504fb6e2fbddae9bb4a37a1d982aac1eaf3e7` 与设计基线存在其他非视觉代码差异，故未直接部署整个设计分支。采用该旧版的直接子提交 [`955fa1f0337f4145c268f945410bdcc98ab8116e`](https://github.com/lxxlx2/ChatGPT_mission_record/commit/955fa1f0337f4145c268f945410bdcc98ab8116e)（`deploy/frank-cult-ui-20261222`）固定发布；新运行资源只有 `static/index.html` 缓存版本与 `static/styles.css`，仅另变更合成测试。逐文件字节核查旧/新 `mission_agent`、`scripts`、`config`，只有上述两项静态差异、无增删代码。远端 SHA 回读与本地一致，精确旧版基线的 Chrome 隔离回归重跑通过。

- 原 Dashboard 启动器已备份、原版本保留；仅启动原 launchd Dashboard 服务。当前 localhost `127.0.0.1:8766` 正常监听，launchd running，HTTP 首页和 CSS 逐字节对比新发布文件一致。Scanner PID、启动次数未改变。
- 只读 API：runtime HTTP 200 / LIVE；确认流水和待核流水均 HTTP 200 / LOCAL_EVIDENCE_ONLY，各首屏30行，后续页存在。没有输出用户私有地址或记录。
- Chrome 实际生产页面隔离只读验证：确认列表30行、待核列表30行、CA输入可见、样式圆角16px，0 页面错误，0外部请求，抑制2次主动USD补价标头，无CA POST、真实RPC主动查询、邮件或交易。原本后台服务的自动历史价格与分类策略未改变。
- 未合并主分支；未改动生产业务逻辑、Scanner 或账本。旧版可通过保留启动器和原发布回滚。此验收不等于新的端到端链上数据正确性验收，既有待办仍依据显示规范处理。
