# Frank 主线第一轮实际缺口修复（2026-12-22 19:48 ICT）

用户在39条主线逐项复查后明确要求「开始吧」。从已部署 Dashboard `937d5103398205982d10b4ea5a05a45a0bf3abee`、Scanner `0d67182598d0728a8ac55078ed19d8631a750afe` 接续。未改变真实交易、邮件、自动化及生产 CA 权限。以下为开发及隔离验收，不是生产发布。

## 1. 完整持仓独立提交并复用

[4102e125f](https://github.com/lxxlx2/ChatGPT_mission_record/commit/4102e125f552cf2be3bb1124d2c8c654367424bf)
- 新增 `holders` 查询范围，与 overview/full/opening/wallet 分开。入口为「查完整持仓」，仅需要同 Mint 的精确 overview job ID 和报告哈希。独立保存完成报告和终态 marker，保留角色前缀、来源快照、时间、完整性和报告口径；不请求开盘或历史资金，不将持仓成功写成开盘成功。
- 持仓完整报告重复提交同一个原 overview 时回读旧报告，不增加源请求。重新获取新的持仓须有新 overview，历史快照不伪造成当前价。以完整持仓为父报告继续开盘时，原持仓快照复用，明确原始观察时点，不再次枚举。若开盘失败/暂停，已提交的持仓仍可按ID及最新报告回读。钱包及完整尽调允许从该持仓范围继续。
- 真实源离线验收：只复用上次未完成开盘任务保存的 **4个完全一致的原请求/响应**（3页持仓、1个Owner metadata批次），未发网络请求。新范围独立产生 COMPLETE_SNAPSHOT：21,708个账户、21,656钱包、同槽供给对平，11个前缀地址排除1个特殊角色，普通Top10占比20.14216005%。独立聚合与当前组件逐条匹配，未读开盘原件。该结果留在隔离证据，不冒充生产正式任务。
- 实际本地隔离 Handler + Chrome：真实提交 overview → holders，报告独立DONE，显式提交 opening（模拟失败）后已完成holder报告仍可读；重复任务不会新扫；历史切换与跨币范围继续受限制。
- 先完成的精确 holder-only 候选 [cdb2ee2f0](https://github.com/lxxlx2/ChatGPT_mission_record/commit/cdb2ee2f0e7052d899fa54a7a38c16873a679c57) 统一固定源码离线：3790 Python、283 Node通过，1个独立Chrome测试deselected，源码未改动。真实来源/邮件仍PARTIAL，没有批准发布。

## 2. Meteora DAMM v2 原币储备（C05）

[a76851598](https://github.com/lxxlx2/ChatGPT_mission_record/commit/a768515980234cd0ef2f71210250bc0f9ab9262a)
- 原来只读永久锁定流动性，明确跳过储备。按固定[官方 v0.2.5 IDL](https://github.com/MeteoraAg/damm-v2-sdk/blob/eab5e8aaa951418db43abbac471d9762b2005f11/src/idl/cp_amm.json)与[固定 Pool 结构](https://github.com/MeteoraAg/damm-v2/blob/8ea1d74d92ea843f0348d6875654ee7fbe765dc5/programs/cp-amm/src/state/pool.rs)核对两边 vault 字段，绑定 `token_vault` + Mint + pool PDA，验证固定程序共用 authority、Mints、token program、账户原始余额和重新读取后身份。同一个 finalized batch 读取两侧原币金库与 Mint，并核对永久锁仓字段的同槽及哈希。
- PDA不符、第二批错身份/失败时保留原已验证锁仓，储备留空；不把 DAMM v2 全局共用 authority 当成一个池的完整钱包余额，暂不用于全Owner排除。不将原币库余额用作有效储备、价格、可提比例或LP头寸。UI显示原币储备与流动性单位的永久锁仓分别；错误authority、错槽或锁仓hash不显示错误结论。
- 官方固定源码/IDL有证据；98专项Python、前端187Node通过；尚未以真实新的DAMM v2池进行链上端到端验收。后续真实池属于另行授权的新来源验收。

## 3. 当前买入证据最新读回（只读，不触发补价）

91已确认，52已有美元证据（较19:23基准增加1）。仍39缺美元：32同秒无成交、5同秒价格冲突、2无法唯一归属该币付款。不以当前价、相邻秒或均值冒充成交价格。47笔待核（38个Mint），38/38安排后续，0孤儿。行级原因：5暂无收录待补查、3分类源暂无收录、13未标注Meme、26缺分类凭证。历史队列35个活跃Mint：26无唯一匹配、9待核；不自动提升分类。原邮件策略未变。

## 4. 合并发布候选

`deploy/frank-holder-and-damm-20261222`，固定 SHA `f4b5c553998cae6e5e75b1933efbd488be2269ce`，从当前生产Dashboard精确构建，不包含新版Scanner或旧无关任务。240专项Python、187 Node已通过。首次主线全量测试在默认沙箱有15个临时回环监听失败及4个旧用例未适应list-only row key；后者已修正为严格经济字段对比与独立列表键稳定性断言。重跑期间修改源导致inspect源定位漂移两个失败；独立不可变 holder-only候选全量通过。合并候选全量和Chrome结果追加于下。

**合并固定候选最终结果：** 3795 Python通过（1个需浏览器的用例独立处理）、284 Node通过，隔离真实 Handler Chrome 及另一组 Chrome均通过，source_intact=true；统一离线 gate PASS，真实来源整体 PARTIAL（不等于上线或交易批准）。候选尚未部署。19:48另一次正常 Scanner 独立检查7条、新增2条，MATCHED无差异；累计独立参考384条，18信号、23 outbox、5 Gmail delivery未变。

### 19:50 ICT 正式部署

用户选择「直接部署并继续」。Dashboard 8766 从 `937d51033` 切至 [`f4b5c553998cae6e5e75b1933efbd488be2269ce`](https://github.com/lxxlx2/ChatGPT_mission_record/commit/f4b5c553998cae6e5e75b1933efbd488be2269ce)。23 DONE、2历史RUNNING、0活动检查点，无数据/配置迁移。Scanner保持 `0d6718259`。实际8766 LIVE，首页与app.js按固定源码字节比对；确认/待核首屏各30唯一键与自动刷新正常，采集和模型CURRENT、raw_pending=0、source_drift=false、邮件LIVE。隔离 Chrome 使用真实8766回放新增的真实原件持仓报告（无生产POST），可见「查完整持仓」，持有人总数21,656，后续「查开盘（复用持仓）」，错误0、外部及POST0。DAMM新实源池验收仍待进行。
