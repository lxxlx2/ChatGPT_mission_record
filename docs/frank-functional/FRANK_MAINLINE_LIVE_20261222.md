# Frank 主线实装与真实 CA 验收（2026-12-22 19:30 ICT）

## 已实施

用户明确选择「部署并继续真实验收」。Dashboard 从 73ce5453153bdcf80967612c7c93b4252a9d2494 切到 [8e84bd394f43a09aad86aa28d303e471bafb0a3f](https://github.com/lxxlx2/ChatGPT_mission_record/commit/8e84bd394f43a09aad86aa28d303e471bafb0a3f)，Scanner 从 2a2504fb6e2fbddae9bb4a37a1d982aac1eaf3e7 切到 [0d67182598d0728a8ac55078ed19d8631a750afe](https://github.com/lxxlx2/ChatGPT_mission_record/commit/0d67182598d0728a8ac55078ed19d8631a750afe)。
- 发布前23个 DONE、2个无活动锁的历史 RUNNING 检查点，0活跃；均保留。旧 Dashboard 启动器、旧 Scanner plist 和源码可回退。Scanner 采用真实 Git detached checkout 满足运行器自身固定 commit 校验，没有改钱包、策略、运行参数、账本根或送信规则。
- Dashboard 8766 LIVE，首页和 app.js 实际字节等于固定发布源。真实确认/待核首屏各30条、各30个唯一签名/Mint/腿组合，有下一页，自动刷新标志正常。两进程都在运行。
- Scanner health 广播新完整 SHA，source_drift=false，collection/model CURRENT，raw_pending=0，email_delivery_status=LIVE，production_trading=NO_GO。启动前后 signatures=14,420、detections=14,385、signals=18、outbox=23、gmail_delivery=5，无重写或补发。
- 新版首次独立来源实测：finalized_slot=484600024，anchor=484591305，reference=6，new=1，MATCHED，issues={}。此为正常定时扫描的真实增量，不是合成测试。

## 同一个真实 CA，隔离来源验收

从已有确认买入选择未保存过 CA 报告的单一 Mint；用既有授权 RPC 和免费行情，不改生产 CA、不发送测试邮件、不交易，不购买 API。隔离账本/报告证据保存于本机权限受限验收目录。

### 概览、成交与持仓

- 概览真实 DONE，墙钟18.033秒；6次 RPC 调用及9条带检查点记录的逻辑读取；Mint identity OK，market OK，20条最大账户样本；原报告仍标 INCOMPLETE_EVIDENCE。
- 实际 GeckoTerminal 同池、同目标 Mint 与对手币，返回300笔，300个唯一 event ID、300个唯一签名，190 BUY/110 SELL，300笔有来源成交美元额，0无效/重复/过期/未来记录。观测 1797942450，最早 1797914671，最新1797942170。已达公开上限，实际范围约7小时38分钟，不是全24小时；以源报告价格/方向校验为准，未逐笔独立链上核实300笔。
- 同一个 CA 的隔离开盘查询，已保存实际 mint-filtered holder API 的完整分页：10,000 + 10,000 + 1,708，最后无游标，总21,708个唯一代币账户，21,656个 owner，0非法或零余额账户。同槽 484599682，原始余额总和 952,761,662,326,486，等于同槽 Mint supply 952,761,662,326,486（6位 decimals），绝对差0。此是同一已授权来源的供给对账，不假称独立第二 RPC。
- 开盘原始签名页 1000+1000+1000+567+空页，达到来源末尾；实际141笔交易原件回读均非空，另3个持仓页、5个签名页、1个账户批读，共150次。隔离验收设定的150次上限在76.14秒触发，开盘报告未完成，不冒充已有首70买家/狙击/创建者卖出的准确结果。实际记录可回放；不重复发起同一 CA 的新查询。
- 原141笔交易落于92个槽，单槽最多7笔。若按现有4路批传输（仅生产不设有限预算的路径）在每个实际必要槽内处理，理论需要96次交易 HTTP 请求；不代表实测降低至96，也不降低逻辑交易子请求数。开盘候选优化按完全相同的槽分组且不过界，保持同槽跨分页和旧检查点的逻辑读取顺序。

## 本轮真实验收发现后继续开发（未发布）

- 33份旧有唯一 CA 报告中，3份续跑保存的市场观测时间晚于原查询起点0.770、0.809、0.941秒。3份均在原检查点读数/完成范围内，其中2份有精确时间与哈希的 DexScreener source_ref，1份缺失。旧逻辑将3份全部隐藏美元持仓。修复 [52ddcafc1](https://github.com/lxxlx2/ChatGPT_mission_record/commit/52ddcafc1)：仅允许续跑检查点明确范围内的 hash-bound 价格；真实离线回放2份恢复、1份仍留空。显示报价时点，说明非同槽持仓市值。
- [792a0a20c](https://github.com/lxxlx2/ChatGPT_mission_record/commit/792a0a20c)：仅提前计划必需的当前槽交易批读取，包括跨签名分页的同槽；不读取超过首70及狙击窗口的下一槽。没有改链上解析或数据准入，也没有修改生产预算策略。有限预算的真实隔离验收仍使用逐笔读取。
- 精确 Dashboard 候选 `deploy/frank-mainline-valuation-opening-20261222` / `937d5103398205982d10b4ea5a05a45a0bf3abee`，269 Python、186 Node通过；此候选尚未发布。

总体状态仍为 PARTIAL：概览、成交源和真实同槽持仓质量已有明确正例；还缺开盘完整分析、实际独立持有人来源和自然合格信号至收件的新版正例。无需让用户参与测试或重复发送历史邮件。

精确下一版候选的两组真实隔离 Chrome 回归也通过（包括历史报告、双 CA 并发、列表缓存增量、筛选与页面错误0），未触发外部或生产 POST。

### 19:32 ICT 下一版 Dashboard 实际发布

用户单独选择「继续部署新版」。从 8e84bd394 切到 [937d5103398205982d10b4ea5a05a45a0bf3abee](https://github.com/lxxlx2/ChatGPT_mission_record/commit/937d5103398205982d10b4ea5a05a45a0bf3abee)。发布前23 DONE、2历史RUNNING、0活动锁；保留检查点和旧启动器。Scanner 持续 0d6718259 不重启。8766 LIVE，首页与 app.js 字节一致，实际确认/待核首屏各30/30唯一 row key，刷新支持正常。Scanner collection/model CURRENT，raw_pending=0，source_drift=false，email_delivery_status=LIVE。隔离 Chrome 直接使用已部署 8766 并回放3份真实旧报告：2份恢复带报价时点的金额、1份保持缺证，页面错误0、POST0、外部请求0。开盘必要槽批传输已发布但新的完整开盘真实全流程仍待验证；150次隔离预算的旧结果不能改称完成。
