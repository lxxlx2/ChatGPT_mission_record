# 三个每日监控系统交接与复刻手册

版本：2026-12-10（Asia/Bangkok）  
适用范围：Crypto 每日情报、美股每日晨报、全项目空投与 TGE 监控。  
文档性质：给新的用户及其 AI 助手使用的完整交接入口、部署规范、历史问题索引和验收手册。  
原系统规则快照：main commit 0dde43ae469792bb8f0f5de511b86a15aaf183ff。  
[原始规则快照](https://github.com/lxxlx2/ChatGPT_mission_record/tree/0dde43ae469792bb8f0f5de511b86a15aaf183ff)

**重要：原系统功能设计已经建立，邮件人工恢复和 Git 归档已验证，但无人值守生产状态尚未通过验收。不要把复制三个提示词、建立三个定时任务或 GitHub Actions 测试通过当成部署成功。** 原系统目前仍有定时执行过早结束、覆盖不完整、App 对话通知泄漏等故障。复刻者应复刻业务能力与质量控制，同时避免继承原系统的个人数据、历史状态和已知故障。

本文件不包含原用户的邮箱地址、账户连接 ID、钱包地址、个人投资金额、私密邮件正文或原任务 ID。仓库其他历史文件可能含原用户个人配置和历史投资记录；向第三方提供仓库访问权限或复制文件前须由仓库所有者自行决定并完成脱敏。不要直接复制原用户的完整历史数据到新用户账户。所有新建、连接、权限授权与邮件收件人由新用户明确确认。

## 0. 给接手 AI 的第一条指令

先通读本文件，再按第 8 节读取所需文件的当前有效规则与代码，分离原用户的专属配置，建立属于新用户的配置和状态。规则优先级：新用户最新明确授权 > 新仓库当前有效运行/通知/行动门禁 > 当前内容规格和机器校验 > 历史审计。日期更新的明确 override 优先于旧示例。原仓库中的旧时间、旧 fallback 定时任务、旧 urgent 固定名单、15 项 token-only 范围、Gmail + ChatGPT 双通道规则都不能作为当前模板。原始证据和历史记录保留原状，不能将旧 PASS、Sent、claim 或用户持仓移植为新用户的状态。

复刻目标是恰好三个自动化任务，不包括 $300 Mission、交易机器人、自动投资、价格预警、钱包操作、本地 cron、额外备用监控。所有非授权的账户操作、真实交易、签名、转账保持禁用。GitHub Actions 仅进行 push-triggered 审核，不是第四个市场监控，不负责发邮件。

本手册给出的提示词是基于 2026-12-10 实际配置改写的可移植模板，不是原用户提示词逐字复制；原规则及全部机器门禁必须随部署保留。若新用户另有要求，应显式记录变更，不默默削弱审核。

## 1. 功能总览与运行计划

| 唯一任务 | 频率/时区（原系统） | 产出 | 允许的发送行为 |
|---|---|---|---|
| Crypto 每日情报 | 00:20、03:20、06:20、08:20、09:20、10:20、11:20、12:20、16:20、20:20；Asia/Bangkok | 普通采集、13章日报、每月长期投资报告 | 每日正式邮件、原恢复轮次补发、月报、授权正式更正 |
| 美股每日晨报 | 05:40、06:40、07:40、08:40；Asia/Bangkok | 12章每日晨报、每月长期投资报告 | 同上 |
| 全项目空投与TGE监控 | 每小时 HH:00；Asia/Bangkok | 分片发行方/权益核验、行动提醒、Git 日汇总 | 仅新的、经过行动门禁的实质事件；无事件不发送 |

三者都使用现有任务内的阶段分工，周末、休市日同样运行，不另建周末或恢复任务。按原节奏每日 10 + 4 + 24 = 38 次计划调用；通常两封日常业务邮件，月初可能额外两封月报，TGE 邮件数量由真实事件决定。38 次是计划调用，不表示实际覆盖成功或通知数量。

Crypto 普通采集 6 次；08:20 预构建；09:20 主发布；10:20、11:20 仅同日缺报时恢复。美股 05:40 预构建、06:40 补齐、07:40 主发布、08:40 恢复。TGE 轮转周期设计为四小时一轮，原账户当前 28 项分片 8/6/7/7，固定 urgent 为 0。新用户的项目数量由其确认的权益范围决定，不要求凑满 28 项，仍保持四分片、真实分母与公平性。普通新闻、价格波动、无新事件、失败和完成提示不向 App 或 Gmail 单独推送。

复刻时如沿用原时区，应设置 IANA 时区 Asia/Bangkok（UTC+7，无夏令时）；美国数据使用 America/New_York 和实际交易所日历换算，不全年固定美东相对时间。所有报告日期、Git 文件日期与 Sent 查询均以报告时区的自然日为准。美国市场日和报告日是两个字段。历史 DTSTART 不照抄；使用新任务未来首个相应时点。

三个 RRULE 示例（只作为日程配置，不是新的后台服务）：

~~~text
Crypto:
DTSTART;TZID=Asia/Bangkok:<新用户首个有效002000或对应实际时点，YYYYMMDDTHHMMSS>
RRULE:FREQ=DAILY;BYHOUR=0,3,6,8,9,10,11,12,16,20;BYMINUTE=20;BYSECOND=0

US Stock:
DTSTART;TZID=Asia/Bangkok:<新用户首个有效054000或对应实际时点，YYYYMMDDTHHMMSS>
RRULE:FREQ=DAILY;BYHOUR=5,6,7,8;BYMINUTE=40;BYSECOND=0

TGE:
DTSTART;TZID=Asia/Bangkok:<新用户首个未来整点，YYYYMMDDTHHMMSS>
RRULE:FREQ=HOURLY;BYMINUTE=0;BYSECOND=0
~~~

按平台要求将 DTSTART/RRULE 放入 BEGIN:VEVENT / END:VEVENT。原任务 timing_mode=exact_schedule，thread_mode=existing_chat，环境选择 inherited；模型/推理资源细节当前未获得可靠读取，不声称特定模型或资源额度。新用户若平台支持不同运行环境，必须实测定时环境是否拥有需要的连接，而不是假定和互动聊天相同。

## 2. 环境、数据和权限

### 2.1 必须确认的配置

| 配置项 | 新用户填写或确认 |
|---|---|
| OWNER_REPO / BRANCH | 自己的 GitHub 仓库，建议保持 main 和目录相对路径 |
| REPORT_TIMEZONE | 默认 Asia/Bangkok，可明确调整后同步所有日期逻辑 |
| RECIPIENT_EMAIL / GMAIL_ACCOUNT | 自己授权的邮箱与收件人，通常发给自己；多个账户时必须选定 |
| PRICE_SOURCE | 原系统 Binance 官方现货及 USD-M；核心 BTC/ETH/SOL/BNB/HYPE |
| WATCHLIST / REGISTRY | 自己真实参与的代币、积分、股权、SPV、票据与其他权益 |
| USER_RIGHTS_STATE | 已确认/未知的实际权益；已领、已退款、无资格、已结束及明确排除状态 |
| INVESTMENT_HOST_MAP | 对应投资平台、官方投资人材料、允许读取的邮箱/账户 |
| IPO_SCOPE | 研究普通股票 IPO、实际可参与渠道、感兴趣发行方与合规资格 |
| DELIVERY_POLICY | Gmail-only、App 静默、实质事件通知、独立恢复与验收 |
| TRADING_PERMISSION | NO_GO；只读取和研究，禁止自动交易及资金动作 |

新建账户/仓库不要扩大到全部云资源或所有邮箱；只授予完成指定读写所需的最小实际权限。不要在 Git 或定时提示词中放置 API secret、私钥、助记词、OAuth token、cookie、密码、个人证件、钱包敏感信息。无需通过任何人分享原用户的凭据。投资人邮箱的读取范围仅限新用户明确授权的相关权益查询。

### 2.2 所需能力与验收

- GitHub：读取文件、目录、分支/提交与实际 blob SHA；创建文件、更新已有文件、回读；更新使用刚读取的 SHA，冲突后有界重读。复制到自己仓库，不能让新任务写原用户仓库。
- Gmail：真实 Sent 搜索、邮件全文读取、发送、发送后回读收件人/主题/标签/正文。只生成草稿不构成发送。连接权限和账户选择均必须验证，不能假设互动会话能读就代表定时任务能读。
- Binance 官方行情接口：现货 24h ticker、USD-M openInterest 与 premiumIndex。允许当前连接实际提供的官方等效接口；原正式行情源失败时记录错误并重试合法等效渠道，禁止静默用聚合商冒充官方报价。关注采样时间、滚动24h与自然日、成交额计价单位、OI 基础币/名义美元、资金费率百分比换算。可选官方链/RPC/explorer 与只读市场源按实际权限使用。
- 英文公开检索及原文读取：SEC/发行方 IR、交易所公告、各链/协议原始网站、官方数据、监管与宏观、可信英文专业媒体。X/Reddit 是发现渠道，不能用转载替代原文证明。
- Browser 原始 X：可选有界辅助发现。每次实际定时运行先确认工具/相关标签页可用性，不能借用以前互动聊天的 tab ID 或假设浏览器一直在线。只读公开内容，不发帖、不操作账户。
- GitHub Actions：两个现有 push-only 工作流，Node 22，使用仓库范围的 contents 写入权限发布审核回执。分支保护或权限不允许时如实记录，不能绕过。工作流不持有 Gmail 或钱包凭据，不负责新闻检索或实际邮件发送。
- 定时器：必须能实际创建和管理三个任务，读取真实调度与业务结果。实际能力名称由新用户环境发现；当前原环境曾出现任务定义详情 HTTP 404、浏览器会话不可继承、工具检索无匹配。

现有环境示例工具名（部署前以当前可见 schema 为准）：mcp__GitHub__fetch_file、mcp__GitHub__fetch、mcp__GitHub__create_file、mcp__GitHub__update_file；mcp__Gmail__search_emails、mcp__Gmail__read_email、mcp__Gmail__send_email；Binance 对应官方只读 ticker/OI/mark price。使用精确工具发现并实际调用，不能编造参数、从未公布的内部 URL 查询任务、绕过 provider 的安全拦截或凭空声称接口成功。只有实际可用能力才进入生产。

## 3. 共享证据与交付协议

### 3.1 事实与来源

所有市场、产品、权益状态区分已确认事实、项目方/机构声明、未确认线索、分析判断、预测。原始链上数据/官方 API、官方公告与文件、原始法律与监管文件、一手数据源优先。高质量英文媒体用于补充；中文网站不作为证据。搜索摘要、静态页面、缓存、第三方转述、社交点赞量均不等于原文或个人权益。具体数字、日期、地址、交易、投资份额必须能追溯；不能验证写未确认。

记录 observed_at/checked_at、published_at（公告发布）、event_effective_at（事件生效）、source_url、source_tier、实际读到的内容、可独立复查的事实与不确定项。原始链上交易需要核对链、合约、交易标识、时间、单位及标签来源。转账不等于抛售，解锁不等于实际出售，ETF 缺报小计不等于最终净流量，项目宣布主网不等于独立链上确认活跃，公告中的投资额度不等于个人分配。

状态要分开：DISCOVERED/VERIFYING/VERIFIED/DISMISSED；SOURCE_GAP、PARTIAL_ONLY、NO_ACTION；真实新事件尚未确认不自动变成 NO_UPDATE。来源覆盖、事实确认、报告内容 QA、实际投递、Git 归档、静默分别验收，不以任一项代替另一项。

### 3.2 统一事件模型与去重

研究记录至少含 event_key、family_key、material_version、分类、实体身份、first_seen_at、source_published_at、checked_at、source_url、source_tier、actual_delta、confirmed_facts、unverified、materiality、status、候选下一步。一个逻辑事件只在一个主章节详细展开；跨章节只在提供不同决策维度时允许简短引用。Top5 只是高影响摘要，并非五条配额；重复转述不能制造新条目。

事件族必须稳定：发行方/资产 + 事件类型 + 权益或风险对象；版本对应真实公告、TXID、官方变更或可核实状态变化，而不是日期、不同标题或改写句子。旧事件再出现必须提供 novelty_proof：上一已确认版本、具体 changed_field、old_value/new_value、原始证据 URL 及发布时间；新值出现在报告正文。例：同一链上实体连续两笔等额转账按独立交易标识区分，不能单凭金额去重；旧事故未变化不重复，仍有未解除的重大风险按 critical carry-forward 规则处置。

两份日报必须读取前七个真实日历日的权威完整已送达正文，检查跨日/跨监控语义重复，不仅比较标题、日期或关键词。已更正报告只采用当日唯一有效 canonical。TGE 共享已知事件和个人权益状态；用户已处理或明确排除的权益不得反复提示。市场广泛重大事故仍可能在 Crypto 日报具备独立公共影响，即使个人 TGE 已关闭；不得把一类任务的关闭状态误当作禁止所有公开市场新闻。

### 3.3 文件、交付、恢复

日期 D 为报告时区自然日：
- 研究：crypto-daily/research/D/；日志：各模块 runs/D/HHMMSS-final.md，已有约定下写失败可用一次 final-retry。检查点 PARTIAL/IN_PROGRESS 不是完成。
- Crypto 稿件：crypto-daily/delivery-pending/D.json（结构化完整 manuscript）；可以有既有的 md 研究/交接稿，JSON 才触发对应 CI。
- 美股稿件：us-stock-daily/delivery-pending/D.md（完整12章）；需要机器 novelty QA 时同日 D.json 结构化清单。MD 草稿存在并不等于已触发 push-only JSON QA。
- 两份日报 canonical：各自 reports/daily/YYYY/YYYY-MM/D.md。
- 两份月报 canonical：各自 reports/monthly/YYYY/YYYY-MM.md。
- TGE 正式事件：airdrop-tge-monitor/reports/events/；其每日运行汇总 reports/daily/YYYY/YYYY-MM/D.md 只存 Git，不是第三封日报邮件。

正常发布/原恢复窗口的状态机：

| 实际状态 | 唯一正确操作 |
|---|---|
| Sent 已核实，canonical 正文一致 | 不重复发，完成本阶段记录；独立检查月报 |
| Sent 已核实，Git 缺失/错误 | 从实际 Sent 回读恢复归档并核对；禁止重发 |
| Sent 缺失，已审核的同日稿存在 | 核对日期、内容、时效、SHA 与实际 QA；合格才发 |
| Sent 和稿件均不存在 | 按现有恢复窗口从真实来源和已有 research 构建完整报告，不直接退出或发短摘要 |
| 已发但内容有实质错误 | 按正式完整更正流程、确认旧版、去重后只发送一次更正；保留旧原文 |
| 发信工具返回不确定/报错 | 先重新查 Sent、readback 确认实际状态，避免重发 |
| 已发、Git 写入失败 | SENT_ARCHIVE_PENDING / PARTIAL_SUCCESS，后续只修归档 |
| 原始信源缺失或 QA 不合格 | 记录实际失败/具体缺项，采用原规则允许的有界恢复；禁止假 PASS |

发布前先查同日报告主题前缀与实际报告日期，再在真正发送前重复查 Sent。Crypto 正式主题 Crypto Daily Brief｜YYYY-MM-DD；美股 美股每日晨报｜YYYY-MM-DD；漏发补报/更正后缀必须仍能被精确日期前缀检索。不能以昨日 Sent 判断今日成功。实际 send 成功后 read_email 逐项验证真实 Sent 标记、message_id、recipient、subject、报告日期、完整正文，再将精确正文写 Git 并读取确认。禁止用“脚本返回 success”“draft”“任务 completed”“已有 pending”代替。

正文保存格式：开头 YAML 记录 report_type、report_date、timezone、email_subject、gmail_message_id、gmail_sent_at、status、coverage、qa_status、code_status、ci_status 等真实字段；空一行后原封保存 Gmail readback body。YAML 是归档元数据，不属于邮件正文。先核实元数据中的日期与邮件 ID，再只移除一段前置 YAML 及归档分隔空行：

~~~javascript
const archivedBody = gitContent.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n(?:\r?\n)?/, "");
const exactBodyEqual = archivedBody === gmailBody;
~~~

无 YAML 的历史文件原样比较；不能 trim、删除正文段落、清理内部 --- 或重新生成正文来伪造一致性。真正的差异需核对权威版本。2026-12-10 已复现整文件比较 0/14、去前置 YAML 后正文 14/14 一致的原系统缺陷，另有五个解析 fixture 与一个变更正文负例通过。修复代码/规则是确定性验证，不证明定时执行已恢复。

更正时保留旧 Gmail 和旧 Git blob / D-original.md；将实际更正 Sent 正文写回标准 D.md，记录 supersedes_gmail_message_id，D-corrected.md 可作 audit-only 副本，不计为另一天。旧版本不可偷偷改写或在统计中重复计数。不得仅为旧格式不好看而无意义重发历史邮件。

### 3.4 静默与故障持久化

三个任务在任何运行结果（成功、无事件、来源失败、未交付、Git失败）均不主动生成 ChatGPT/App 文本、进度、心跳、完成/失败总结，也不发送 parent-chat 通知。仅通过授权 Gmail 发送有业务价值的日报/月报/新权益事件/正式更正。内部故障及缺口写 Git；不要将 Git 失败总结改发到 App。真实业务阶段完成或有证据的终止障碍后才进入空 final，不能为了静默提前放弃执行。

Task 的 push/email 设置、原对话消息写入、未读状态和业务 Gmail 是独立机制。用户可在支持的设置界面关闭平台任务推送，但本系统不能保证拦截平台自己生成的消息；原任务接口未暴露 thread/result 路由调整。latest_result=null 只说明该条可见结果为空，不证明全部历史静默；如有非空未读状态总结即视为输出回归。不要通过增设备用任务掩盖。

每轮 final 最少记录实际 scheduled_for/slot basis（或 INFERRED）、run_at、stage、实际来源收据、已完成工作、剩余工作、真缺口、候选处置、实际送达/归档状态、最终结论；缺 final 为运行失败，存在未完成 final 仍不算成功。新证据及时落盘，优先完成真实业务阶段。后续原轮次直接复用同版本有效收据、补未完成字段，不反复从零读取所有规则。一次输出中避免整个工具 schema、大量原文、七天报告同时塞满上下文；可以在工具调用内处理真实全文并仅返回紧凑行号/版本/证据摘要，或分批读取；未读完不得声称 PASS。

## 4. Crypto 每日情报

### 4.1 业务流程

每个普通 collector 均执行核心行情和风险发现，独立四类跨领域发现（安全/停服、宏观监管、ETF机构/链上资金、生态/RWA/稳定币/TGE/Early 等），然后只做一个深度分片：
- 0：社交/NFT/数字艺术/Meme 与新生态热点；
- 1：生态、融资/一级市场、TGE、RWA、预测市场；
- 2：机构/资金流、宏观、政策、衍生品及深度安全。

以最近两次真正完成并持久化的分片决定补缺；两次不同则优先缺少的一类，两次相同则循环至下一类；无历史时原当前普通时间映射 00=0、03=1、06=2、12=0、16=1、20=2。不能用 hour % 3（旧算法曾产生严重不均衡）。不完整运行不能推动深度完成标记。记录 planned_shard、executed_shard、last_two_complete_shards、backlog_shards。每轮均保留核心发现，不能因为是 NFT 分片就跳过系统性安全。

08:20 聚合前24h research 与 finals，列计划/实际缺轮、源收据、高优先级事件、跨日去重、关键安全 carry-forward，再独立做新重大事件发现。形成可交接的完整13章和 JSON manifest。09:20 主发优先完成真正的交付；10:20/11:20 补缺或核档。安全事件在24/48h窗口内按现行验收规定核对实际新披露和旧事故仍有效的风险，禁止漏掉高优先候选且无处置说明。

### 4.2 固定 13 章（逐字保留）

~~~text
一、今日最重要的5件事
二、BTC/ETH/SOL及主要资产
三、二级市场剧烈波动与持续趋势
四、监管与政策
五、机构、VC、基金、交易所、上市公司、做市商、鲸鱼真实资金动作
六、融资、协议、基础设施、稳定币、RWA、预测市场、AI/Crypto、DePIN及公链生态
七、空投、积分、TGE、ICO/公售、解锁和实际可参与机会
八、Early / Meme / NFT / 新生态热点
九、安全、黑客、漏洞、恶意App、脱锚、跑路、清算与重大解锁
十、全球局势与跨市场冲击
十一、未来24至72小时催化
十二、持续趋势与跨市场机会观察清单
十三、今日行动与风险结论
~~~

章内 （1）（2）（3）从1重新编号，子级可用①②③。第2章必须实际写数值、来源与观察时间，原系统核心 BTC/ETH/SOL/BNB/HYPE；机器门禁最低核心 BTC/ETH/SOL 真实价格。第3章写成交、区间、OI、资金费率等真实变化及影响；第5章必须考虑实际机构资金、ETF、标记大额链上转账；第6章是项目/协议和行业真正进展；第7章是可执行窗口/权益；第8章是新项目/艺术/Meme 的产品与经济学；第9章包括独立安全事件；第12章形成具有新证据与失效条件的观察清单；第13章面向实际行动与风险。Top5 仅系统性/重大、有原始证据与广泛影响事件，可为0至5，不因用户参与或热度而强行进入 Top5。

没有真正新增且已执行相应研究的章节可写 unnumbered “无高置信新增。”，内部记录合理原因及 checked_lanes/实际来源收据。不要为了达到条数、字数或过去五篇中位数70%而复制旧文；长度异常只作 WARN/REVIEW，真实内容缺失仍硬失败。不要用监控失败、日志或程序 QA 充当正文。例外必须符合原硬门禁和明确的降级规则。

### 4.3 信源清单与关键安全能力

市场：Binance 官方 API/公告，其他原始交易所行情与规则按需求，ETF 发行方/Farside（缺列不可作最终值）、可信基金数据，Arkham/Lookonchain 作为带标签分析来源，优先链上 TXID 实证。稳定币储备/赎回、桥资产、实际资金来源及交易所合规限制独立核对。预测市场关注 Polymarket 等真实市场、结算规则、流动性和价格，不能当作确定概率或编造未存在市场。

政策/宏观：SEC、CFTC、联储、BLS、各国监管/央行、交易所及公司原始文件；辅以 Reuters/AP 等英文来源。项目：官方博客、文档、GitHub release、链上/协议原始统计；市场融资用投资方/发行方公告区分承诺与到账。监控早期/Meme/NFT、生态、RWA、稳定币、AI/Crypto、DePIN，既有权益从 TGE 真实状态复用。

安全必须覆盖交易所账户、重大 CEX 充提/资产访问/制裁来源风险，钱包（包括硬件钱包、恶意 App、钓鱼与假合约）、桥、链、协议、授权、脱锚、破产及资金撤回；还要独立覆盖一般开发基础设施，因为交易/API/钱包用户可能受影响：
- 交易所/协议/链/钱包官方安全通知和官方状态页；
- SlowMist/MistTrack、PeckShield、CertiK、Scam Sniffer、Blockaid、SEAL、ZachXBT、DeFiHackLabs 等按原规范有界轮换；
- 官方法规/安全机构、GitHub Security Advisories、软件厂商公告；
- web_runtime_rce、web_pki_tls（Web 运行时和 TLS/CA 风险）；backend_framework_auth（框架/认证）；cloud_secrets_identity（云密钥/身份）；ai_package_supply_chain（AI 包/软件供应链）。
- 原安全规则中列明的 Node.js、Laravel、Litellm、Railway、Microsoft、Datadog、ConnectWise 等信源组必须按实际可达性核对。高风险候选需实际版本、影响范围、来源日期、补丁/官方建议与独立证据；不要把安全公告当作用户已被攻击的证明，也不要发布攻击复现或利用教程。

结构化 required lanes 以当前 EDITORIAL_RULESET.json 为准，快照中为：
spot, derivatives, capital_flows, onchain, policy, infrastructure, tge, early_nft, security, backend_framework_auth, cloud_secrets_identity, ai_package_supply_chain, web_pki_tls, web_runtime_rce, macro, forward_catalysts, third_party_ipo_access, official_x。
每个 lane 写真实 checked_at、query_or_url、result_urls，或者真实 source_gap/error。必需检查未执行与无重大变化不是同义。候选账包括高优先级是否入正文，排除时说明理由。原规则尤其关注金额较大的标记 BTC 独立交易及休眠地址活动，按 CR-24 等核验；不是所有转账都构成实际卖出。

IPO 交叉监控：Kraken、Binance、Bitget、Bybit、Gate、OKX 等是否推出明确发行方名、实际状态、合法参与资格、价格/分配/手续费/锁定/退款的 IPO 认购或有真实支持的代币化股权。区分发行方自己申报、交易平台股权认购、背书代币、非约束意向和现金结算衍生品。原系统 Anthropic 等观察项不表示已经有认购。不得把 pre-IPO 永续当成新股份额。

### 4.4 Crypto 机器审核清单

delivery-pending/D.json 的真实完整字段见 delivery-pending/README.md 和 EDITORIAL_RULESET.json：
report_date、body、items（每个编号正文逐字对应 section/item_number/event_key/role/text）、events（material_version、family_key、kind、published_at、source_url、actual_delta、impact、status 等）、source_receipts、market_core、empty_section_reasons、previous_events；Top5 额外证据与范围；HIGH 未刊登写 excluded_reason。必须按当前可执行 gate 的全部字段补齐，不能仅复制这些字段名。
CI 状态 EDITORIAL_QA_PASS 必须匹配当次 pending manifest、JSON 规则、editorial_gate 三个 blob SHA，日期一致。_ci-selftest.json 只是离线测试证明，不是本日稿件 QA。原代码不能独立证明外部新闻穷尽与真实性，人工事实审核仍必要。

## 5. 美股每日晨报

### 5.1 业务流程与覆盖

05:40 检索最近已完成的美国常规盘、主要公司与行业、真实盘后财报（公司 IR/SEC 8-K/10-Q/10-K 等原文件）、当前亚洲市场和盘前/期货、利率油价美元、重要政策、IPO/融资/AI/私募权益、风险和未来24-72h日历，写完整12章。06:40 补真实数据、七天权威正文去重、实际财报和 IPO 原文等未完成事项，形成稿件与清单。07:40/08:40 发布/恢复依共同状态机执行。周末/假日用最近完成的交易日和当前真实宏观/新闻，不能伪造新收盘或复读昨日旧市场新闻。

重点：三大指数（Dow/S&P 500/Nasdaq），Russell、小盘、市场广度、成交量有可靠数据时纳入；区分常规盘、盘后、盘前和期货报价。上涨/下跌归因须有真实来源。每篇至少有一项有数据和因果边界的主题分析；实际财报写清 GAAP/non-GAAP、去年同期、真实指引及实际行情，不将未来财报日历代替已发布业绩。未核实盘后成交不编数字。机构观点与真实资金流分开。买入观察须有理由、催化、风险、失效条件和合适估值；无机会则静默条目，不强行推荐、不自动下单。

IPO/Pre-IPO/新股机会保留在第五章的小节，不增加第13章。每轮独立扫描发行方和 SEC 实际阶段：非公开 DRS、公开 S-1、修订、定价、发行/交易、分配、可参与渠道。记录真实公司名称、证券类型、ticker/venue、正式价格、数量、承销商、资格/地域、风险（仅在已确认时）；发行方自己上市与交易平台代币化 IPO 权益区分。没有明确发行文件或渠道时不认定可以打新。

### 5.2 固定 12 章（逐字保留）

~~~text
一、市场总览
二、正常时段、盘后与异动原因
三、行业级异动与结构性主题
四、重大主题专题分析
五、AI、科技与一级市场
六、机构资金与市场观点
七、政策、监管与全球局势
八、风险雷达
九、未来24至72小时事件日历
十、今日买入观察
十一、漏检复盘与监控修正
十二、结论
~~~

第十一章只写具有市场决策价值的实质漏检、新发现和事实修正，不把邮件漏发/QA/工具故障转成普通读者新闻。章内编号与 Crypto 一致；空章须有真实源收据。主要使用公司 IR、SEC EDGAR、官方交易所与宏观数据、Reuters/AP、可靠市场数据，按实际权限读取。主题复用要有可核实新事实，不能连续用同一旧 AI 债务/宏观故事填满章节。

### 5.3 美股 novelty QA

保留 REPORT_SPEC、REPORT_ACCEPTANCE（STK-01 至 STK-30，两个 STK-27 均读）、scripts/novelty_gate.mjs。JSON 审核清单包含 report_date、完整 body、逐条 items 与 events（family_key/material_version/实际来源），previous_days_checked（精确前7自然日）、previous_day_receipts（每个唯一日期、真实 GMAIL_SENT message ID + sent_readback 或授权情况下真实 GIT_CANONICAL blob SHA + canonical_readback，full_body_reviewed=true 只在实际阅读后）、previous_events、ipo_status_receipts、x_source_receipt、section_source_receipts、empty_section_reasons。以代码 schema 和最新验收为准。可选无新事件不能冒充已扫原文；空章必须具备有效检查收据。CI 状态 NOVELTY_QA_PASS 仅在当日 JSON 与 gate blob SHA 匹配时有效。MD 预构建稿不能代替 JSON 审核 receipt。无 CI 只能按既有允许的真实独立降级路径标记 CI_NOT_PROVEN，不能假 PASS。

## 6. 两份月度长期投资报告（沿用原有任务）

每个报告时区自然月第一天，同一个已存在的日任务在正常日报送达后独立处理上一个完整自然月；日常主发/原恢复轮次也检查最后已结束月份是否漏发（2026-11-04 连续性 override）。不另建月报任务。不因今日已经发了日报就跳过月报，反之亦然。

先建立上月逐日真实来源清单（因为周末/假日也发日常报告，每一自然日都需检查）；优先唯一 canonical，缺失时从真实 Sent 回读并修档；存在更正只使用唯一最终版。不能证明权威稿件的日期标 MONTHLY_SOURCE_GAP 并按原规则修复，不能当无事发生或拿随机新闻补历史。不得把人工补报标为自动成功。

月报不是日常新闻拼接，必须综合一个月真实数据、市场制度/宏观变化、主题强化/减弱、行业及资产相对强弱、AI/IPO/私募与监管、未来1-3个月关键因素和长期机会。Crypto 分类：长期核心、成长卫星、高风险小仓位/事件、等待更好价格、一级市场 ICO/IPO、继续观察、回避/降级。美股分类：长期核心、分批买入、成长卫星、观察等待、回避。每个真实机会需价格/估值背景、1-5年投资逻辑、6-12个月催化、主要风险、失效条件、入场条件、组合角色；无证据不凑名单。原月报主题示例 Crypto Monthly Investment Report｜YYYY-MM｜长期机会与投递清单；美股 月度长期投资报告｜YYYY-MM｜长期股票、IPO与项目机会。以同月 Sent 前缀去重、真实回读、正文精确归档。

## 7. 全项目空投与 TGE / 私募投资权益监控

### 7.1 功能与权益范围

原名保留，实际功能是投资生命周期和权益事件监控。覆盖已参加/有权益的 token TGE、claim、积分/资格、主网和可交易产品上线、代币经济学、分配/锁定/解锁、CEX/DEX 上市、预存资金提取、项目重大融资/估值、企业股权 IPO/直接上市、并购、私募股份兑现、SPV 转换、条件式票据兑付、退款、退出、关闭及资金安全。重点是会影响投资决策或操作的实质变化，不是每条产品 PR 都提醒，也不因无治理币而删除真实股权投资。

新用户必须重新构建 REGISTRY.md 和 state/known-events.md；保留原项目 identity/证据类型机制，不复制他人的个人持仓/积分/金额/退款状态。原系统 28 个身份（四组 8/6/7/7）包含 crypto、机器人/AI/能源股权公司和条件式投资凭证，投资平台只是映射证据/交付渠道；可以从原 registry 经脱敏后选择项目做样例，不能把样例项目当作新用户真实权益。每个新用户项目至少记录：

~~~yaml
project_id: <canonical stable identifier>
display_name: <issuer>
official_domain: <verified domain>
official_handles: []
chains_and_contracts: []
instrument_type: TOKEN_OR_POINTS_OR_EQUITY_OR_SPV_OR_CONTINGENT_NOTE
investment_hosts: []
rights_status: UNKNOWN
user_scope: ACTIVE_OR_EXCLUDED
user_known_event_versions: []
last_confirmed_issuer_stage: UNKNOWN
last_confirmed_personal_rights: UNKNOWN
last_confirmed_source_url: null
next_milestone: UNKNOWN
known_deadline_at: null
shard_index: 0
~~~

这是新用户配置字段模板，不是自动化程序的完整输入 schema；实际 gate 需要另建候选 manifest。用户已领/不合格/退款/明确关闭/未参与应在首次查询前过滤。USER_AWARE_ASSUMED_HANDLED（已知道/尝试的通知状态）不等于 ONCHAIN_CLAIMED。SENT、CLAIM_ATTEMPTED、CLAIM_VERIFIED、REFUNDED、INELIGIBLE、EXCLUDED 等独立记录，不能用邮件发送证明资产到账。任何恢复已关闭项目都需要新用户明确授权。不要将任意邮箱找到的广告、领券或其他项目当作当前个人权益。

### 7.2 每小时流程、分片、公平性

1. 读取当前 REGISTRY、known-events、current pointer、MONITOR_SPEC、ACTION_GATE、runtime、通知与 X 原文规则。
2. 先按用户状态过滤退出项目；固定 urgent=0。动态 urgent 仅从已经注册的项目中根据当前真实权益截止、资金风险选择，可为空。
3. 根据真实 scheduled_for 的报告时区小时 hour % 4 选择唯一深度分片。若定时执行器没有 scheduled_for，可仅在实际已知开始时间距唯一最近整点 ≤5分钟时以 INFERRED 做暂时原文核验；否则 DISPATCH_SLOT_UNVERIFIED，只做原允许的有界重大线索补查，不擅自查询未公开调度 API，不声称完成精确分片。旧分片公平修复规则必须兼顾，不为最旧失败组永久阻塞其他组。
4. 逐个访问有日期的官方原文、必要监管/链上和映射投资平台/真实邮箱证据；每个 issuer 路径记录身份、source URL、checked_at/published_at、前后阶段、实际变化、个人权利、next_milestone、证据缺口。发行方原文覆盖与个人权益核验分开计数；缺网页不等于没有变化。原始 X 不可访问使用允许的官网/文档/SEC/IR fallback，明确 X_SOURCE_GAP。
5. 新候选先过行动门禁，然后真实 Sent 去重，有资格时一封事件邮件。没有新行动保持完全静默；旧新闻只落状态。
6. 保存真实 final，并在合适情况下更新 state/current.md：实际 slot、分片分母、尝试/原文/权利已核验数、各分片真实指针、最后完整覆盖时间。INFERRED/partial/manual 不推进 verified complete。缺 final 记失败；不能通过手写“已完成”推进健康状态。
7. 每天第一次午夜后运行只汇总前一自然日真实存在的运行文件至 reports/daily；不补造缺轮，不另发每日心跳邮件。

### 7.3 行动门禁

依据最新 ACTION_GATE 的 Gate 0-7 及后续 override；代码 action_gate.mjs 仅只读 validator，不发送 Gmail、操作钱包或替代原文查询。机器校验与最新业务权限均需符合：
- Gate 0：当前 ACTIVE，用户没有明确关闭，无伪造持仓。
- Gate 1：canonical identity 与 two-anchor，核对发行方域名、官方账号、链/合约、正式投资渠道；同名/同 ticker 未消歧不得通知（典型 Space 与 Spacecoin）。
- Gate 2：Tier A 发行方/官方交易所/链/监管原始证据，或 Tier B 明确映射的投资平台/直接权益原文；媒体/KOL/搜索摘要仅线索。
- Gate 3：日期、实质新阶段、实际有效窗口，不能复读过期事项。TGE preflight 代码要求官方时刻且处于规定窗口（当前实现72h上限及过期边界）；更早实质决策阶段按最新业务规则单独分类，不伪造可领。
- Gate 4：用户已知/已处理状态，查真实历史通知和用户确认。用户已知不代表链上已领取。
- Gate 5：family_key/event_key/material_version，旧事件必须有真实新字段及 novelty_proof；同版本已发禁止重发。
- Gate 6：对应真实用户权益或可验证的投资决策影响；新治理币不能从已有收益资产推导，主网公告也不自动证明个人可交易或领币。资格不确定则明确 UNKNOWN，不写具体份额。
- Gate 7：实际 Gmail Sent 去重，验证合法行动与官方入口后发送一次；readback、收件人、主题、正文及归档。Git 写入失败不能阻断已经满足真实门禁的业务发信；Sent 后只修档。未知是否发出先查，不盲重发。

candidate manifest 需包含 project_id、event_type、family_key、material_version、event_key、身份/范围、原始来源与日期、stage、new_action_verified、user_rights_relevance、实际期限、个人资格、完成/退款状态；source_receipts 必须与候选同一 event_key/family_key/version/URL/date，不能用另一篇官方页面给未经证实的事件背书；delivered_events 和 gmail_check 必须是真实已查证的记录。严格以 action_gate.mjs 最新 schema 为准，不能为了通过把未知字段硬填 true。若最新规则扩展的 MATERIAL_DECISION_STAGE 尚不能由旧代码正确表达，先验证对应回归并按用户授权更新 gate；不能跳过 gate。

正式邮件主题沿用 [空投/TGE提醒][项目][事件]，正文包含新变化、已确认/未确认、官方原文链接、实际生效/截止（报告时区和原时区）、用户影响、如何安全核实或参与及已知/未知资格、重要风险。无需操作的普通产品公告只存 Git。真实重大融资/IPO/主网阶段如显著改变该用户投资权益或兑现概率，可以按最新业务门禁提醒，不需等待 claim 按钮。

## 8. 必须迁移 / 阅读的文件清单

以下均为原仓库真实存在路径。为避免复制几万行历史规则时误用，建议按快照下载所需规范/代码，明确保留最新有效条款和回归，修改为新用户仓库、邮箱、权益。链接可用快照根目录 + 相对路径定位。复制前检查所有原用户专属配置（尤其 runtime/registry/state、报告样例）。本文件是入口，不替代源文件完整验收条款。

### 8.1 共用规范

- [监控索引 README](README.md)：三个实际时间、作用、目录、通知原则；2026-12-10 已修复旧索引。
- [NOTIFICATION_POLICY.md](NOTIFICATION_POLICY.md)：通知/静默、交付与回归。$300 Mission 段落与本复刻无关。
- [X_FIRST_PARTY_SOURCE_POLICY.md](X_FIRST_PARTY_SOURCE_POLICY.md)：实际定时环境的原始 X 读取、fallback、收据；其中历史已关闭项目不应自动恢复。
- [共用 P0 故障主记录](2026-11-26_SHARED_SCHEDULED_EXECUTION_INCIDENT.md)：持续故障及 12-10 的确定性修复和真实执行证据，复刻前必读。
- 本文件：THREE_MONITORS_HANDOFF.md。

### 8.2 Crypto 模块

相对仓库根目录：
- crypto-daily/AUTOMATION_RUNTIME.md（当前执行阶段，12-10、12-07、12-06 覆盖旧阶段）
- crypto-daily/COLLECTOR_SPEC.md（真实采集、三个深度分片、所有必需 lane）
- crypto-daily/REPORT_SPEC.md（固定13章、月报及来源）
- crypto-daily/REPORT_ACCEPTANCE.md（完整 CR-01 至 CR-41，两个 CR-28 都读；后续 override）
- crypto-daily/PIPELINE_CONTRACT.md（Git 控制面、候选 routing、实际降级条件）
- crypto-daily/EDITORIAL_RULESET.json（机器可读规则，非可选）
- crypto-daily/SECURITY_SOURCE_POLICY.md（独立安全源和真实覆盖）
- crypto-daily/DELIVERY_RUNBOOK.md（发信、恢复、归档、回读与缺稿处理；旧 fallback 段仅历史）
- crypto-daily/delivery-pending/README.md（JSON manifest、三 SHA receipt）
- crypto-daily/scripts/editorial_gate.mjs
- crypto-daily/scripts/daily_event_gate.mjs
- crypto-daily/scripts/arkham_primary_discovery.mjs（仅合法公开原始分析来源，不能绕过 provider）
- crypto-daily/scripts/ci_editorial_receipt.mjs
- crypto-daily/tests/test_editorial_gate.mjs
- crypto-daily/tests/test_daily_event_gate.mjs
- crypto-daily/tests/test_arkham_primary_discovery.mjs
- crypto-daily/tests/REGRESSION_CASES.md、2026-09-29-baseline.md、2026-09-29-postfix-results.md
- .github/workflows/crypto-daily-editorial-qa.yml
- crypto-daily/README.md（旧时间尚有历史不一致，以当前 runtime + COLLECTOR_SPEC + 实际任务为准，不能照抄旧 :10）

初始化空/新用户实际状态：state/daily-event-ledger.json；research/、runs/、delivery-manifest/、delivery-pending/、delivery-qa/、reports/daily/、reports/monthly/、corrections/、incidents/、security-incidents/。不得直接继承原用户已送达历史、实际事件处置、Git SHA 和 CI receipt。

### 8.3 美股模块

- us-stock-daily/AUTOMATION_RUNTIME.md
- us-stock-daily/REPORT_SPEC.md
- us-stock-daily/REPORT_ACCEPTANCE.md（STK-01~30及两个 STK-27）
- us-stock-daily/scripts/novelty_gate.mjs
- us-stock-daily/tests/test_novelty_gate.mjs
- us-stock-daily/tests/REGRESSION_CASES.md、2026-09-29-baseline.md、2026-09-29-postfix-results.md
- .github/workflows/us-stock-novelty-qa.yml
- us-stock-daily/README.md

初始化新用户自己的 delivery-pending/（.md 草稿与 .json QA）、delivery-manifest/、delivery-qa/、reports/daily/、reports/monthly/、runs/、corrections/。不得继承他人个人权益、已发邮件 ID 或过期历史稿。

### 8.4 TGE 模块

- airdrop-tge-monitor/README.md（身份和模式）
- airdrop-tge-monitor/MONITOR_SPEC.md（最新 2026-11-21 生命周期授权）
- airdrop-tge-monitor/AUTOMATION_RUNTIME.md（当前执行协议及调度证据）
- airdrop-tge-monitor/ACTION_GATE.md（最新 Gate 0~7 与后续权益/主网 override）
- airdrop-tge-monitor/REGISTRY.md（仅做结构、身份、源路由样例；新用户重建范围）
- airdrop-tge-monitor/state/known-events.md（结构样例；新用户重建已知和关闭状态）
- airdrop-tge-monitor/state/current.md（结构样例；新用户初始化 UNKNOWN，不继承覆盖时间）
- airdrop-tge-monitor/scripts/action_gate.mjs
- airdrop-tge-monitor/tests/test_action_gate.mjs
- airdrop-tge-monitor/tests/TGE_REGRESSION_CASES.md、2026-09-29-baseline.md、2026-09-29-postfix-results.md、2026-10-15-surf-standx-regression.md

初始化 runs/、reports/events/、reports/daily/、incidents/。TGE 的脚本及测试也是两套 GitHub Actions 的依赖，不能只复制日报目录就声称 CI 可执行。

### 8.5 代码、CI 与可复现测试

原实现为 Node.js 22 ESM（.mjs），现有两个 GitHub Actions 均为 main push 触发，不是 cron。Crypto 运行离线 editorial/daily_event/arkham 与 TGE gate tests，然后对实际变更的 dated JSON manuscript 验证并写 SHA 绑定回执。美股 workflow 运行 novelty/TGE tests，对变更的 .json 审核，SUPERSEDED_DELIVERED_DO_NOT_SEND 旧稿跳过，写 NOVELTY_QA_PASS。原 workflow 使用 checkout@v4、setup-node@v4 和 scoped contents:write，允许 runner 把 QA 产物提交到 Git main。验证分支保护、并发及写权限；失败记录真实状态。CI 不是实时采集器、不是 Gmail 发送器。

新环境可用 Node 22 在隔离测试环境执行以下只读离线测试（不是启动本地监控，不运行资金动作）：

~~~sh
node --test crypto-daily/tests/test_editorial_gate.mjs crypto-daily/tests/test_daily_event_gate.mjs crypto-daily/tests/test_arkham_primary_discovery.mjs airdrop-tge-monitor/tests/test_action_gate.mjs
node --test us-stock-daily/tests/test_novelty_gate.mjs airdrop-tge-monitor/tests/test_action_gate.mjs
~~~

只在真实有对应 JSON 后，可运行实际当前 gate（不发邮件）：

~~~sh
node us-stock-daily/scripts/novelty_gate.mjs us-stock-daily/delivery-pending/YYYY-MM-DD.json
node airdrop-tge-monitor/scripts/action_gate.mjs <candidate_manifest.json>
~~~

Crypto ci_editorial_receipt.mjs 会写 QA receipt 文件，只有实际日期 manifest、授权测试/CI 环境才运行，避免测试产物混入生产。原仓库其他工作流与 Frank/Monster/Mission 无关，不必复制。历史 tests 的旧频率、固定配额等可能已 superseded，保留 regression 意义并以现行 gate 重新验证；不得把历史 PASS 当作今天已执行。

## 9. 三个可移植任务提示词

接手者在创建任务前填入 OWNER_REPO、BRANCH、RECIPIENT_EMAIL、REPORT_TIMEZONE，并确认自己的全部来源和权益范围。共同指令与对应任务专属指令组合成每个任务的实际 prompt。必要时将下列共用部分保存为新仓库运行规范供各任务读取，避免巨量 prompt 重复。下面的模板不含原用户 ID；由新用户授权创建恰好三个任务。切勿将日期样例或原系统的事故记录当作新用户发生的事实。

### 9.1 共用指令（每个任务都使用）

~~~text
执行本用户唯一的指定监控任务。读取 <OWNER_REPO>/<BRANCH> 的当前运行协议、内容规格、完整验收门禁及 docs/MONITORING/NOTIFICATION_POLICY.md、X_FIRST_PARTY_SOURCE_POLICY.md；新用户的最新明确授权优先，历史旧调度/通知/名单不生效。只使用已授权的 GitHub、Gmail <RECIPIENT_EMAIL> 和只读数据来源；不执行交易、签名、转账、认购，不新增备用任务。

先确认实际调度时间/报告日期/当前阶段。通过实际工具精确发现 Git 文件读取/目录/创建/更新及 Gmail Sent 搜索/读取/发送 schema，立即进行业务调用。若缺少精确匹配，只检查当前已授权命名空间一次并选择真实等效工具；无匹配记录 TOOL_DISCOVERY_GAP，不等于 GitHub 不可用。不得猜工具或绕过限制。分批读规则、历史全文并提取实际收据，不把大量 schema 和七天正文一次性塞满上下文。保存规则版本、真实事件版本和待完成门禁。

取得第一条真实业务证据立即持久化，不把部分检查点当作结束条件，继续实际采集/稿件/项目核验。终态 final 写回并读回；失败时按原一次 final-retry。下一个原轮次直接续补未完成阶段。缺 final、PARTIAL、调度 completed、生成摘要、草稿、已查价格都不证明业务成功。

日报发送前两次准确检查同日报告日期及 Sent，真实已发送则核档修档、禁止重发。检查七个真实先前日历日权威全文与语义去重；验证 YAML 元数据日期/邮件ID，删除 Git 顶部单一 YAML 和归档分隔空行后逐字比较正文，不能删除正文内部内容或将日期列表当全文证据。按规定 CI/独立 QA 审核，不凭空填写 PASS；Gmail 实际发送后读回 Sent、收件人、主题与精确正文，再保存 canonical、Git 回读。Git失败不得阻断符合既有发送门禁的业务邮件；已发只补归档。

所有普通运行、成功、失败和无事件情况都禁止 App/ChatGPT 进度、总结、状态、心跳和 parent-chat 消息。仅按业务门禁发授权 Gmail；运维故障写 Git。真正完成业务阶段或有证据的阻塞后最终对话正文为空；不能为静默提前结束。现有平台通知路由不可保证，记录真实异常，不声称已改变设置。
~~~

### 9.2 Crypto 专属指令

~~~text
运行 Crypto 每日情报。时区 <REPORT_TIMEZONE>，保留六个 collector 00/03/06/12/16/20:20、08:20 预构建、09:20 正式发布、10/11:20 同日恢复。每天包括周末。读取 crypto-daily/AUTOMATION_RUNTIME.md 当前执行协议、COLLECTOR_SPEC、REPORT_SPEC、REPORT_ACCEPTANCE CR-01~41（重复编号全读）、EDITORIAL_RULESET.json、PIPELINE_CONTRACT、SECURITY_SOURCE_POLICY、DELIVERY_RUNBOOK 和 delivery-pending/README。

普通 collector 实际查 BTC/ETH/SOL/BNB/HYPE 官方行情、衍生品、ETF/机构/链上、跨领域重要新事件、独立安全源；遵循最近两次实际完成记录轮转一个深度分片，保留实际源收据、候选处置和 research/final，绝不以 generic search 代替。必需安全 lane 覆盖 CEX、钱包、链桥、云密钥/认证/软件供应链/web runtime/PKI 等；记录真实缺口。监管、生态、IPO 参与渠道与实际 TGE 权益依源核验。

08:20 聚合过去24h真实 research/final，执行新重要事件独立发现，核对前七天及 TGE 已知事件，准备完整13章和当日 delivery-pending JSON/实际来源清单/未完成门禁。09/10/11:20 先查同日 Sent/唯一 canonical，已寄只修档；未寄直接完成真实稿件和事实/编辑审核，核对 SHA 绑定 CI 回执或规则允许的独立降级路径，再真实发送并精确归档。未准备稿件时从实源补建，恢复仍完整13章。每个发布/恢复轮独立检查上一完整自然月月报，依原规则解决缺失日期后只发一次。无额外采集邮件，无 App 输出。
~~~

### 9.3 美股专属指令

~~~text
运行美股每日晨报，<REPORT_TIMEZONE> 05:40/06:40 预构建与补齐，07:40 正式发送，08:40 同日恢复。每日包括周末。读取 us-stock-daily/AUTOMATION_RUNTIME.md 当前执行协议、REPORT_SPEC、REPORT_ACCEPTANCE STK-01~30（两个 STK-27）、scripts/novelty_gate.mjs。

05:40 实际核对最新已完成美国常规交易日指数/广度、公司IR/SEC最新实际盘后财报、现时亚洲/盘前、宏观利率/油价/美元、行业与 AI、IPO/私募投资、风险及未来24-72小时真实催化。完整12章落 pending md，真实结构化审核清单落 JSON；06:40 补稿件缺项、真实七日权威正文语义新颖性、实际财报及原始IPO/X 收据。不得只查预告财报或只写检查点。

07:40/08:40 同日 Sent 与 canonical 双查，已有只核档；未寄继续实际来源与完整稿件审核、当日 novelty CI 或原允许的独立降级审核，发正式12章并回读、精确归档、final。当天无新现金盘取最后真实交易日，不伪造市场数据。第五章保留 IPO / Pre-IPO / 新股机会，区分申报、定价、交易与可参与渠道。各发布/恢复轮独立检查上个已结束月份月报。无 App 输出。
~~~

### 9.4 TGE 专属指令

~~~text
运行全项目空投与TGE监控，<REPORT_TIMEZONE> 每小时HH:00。只扫描新用户确认的 REGISTRY 活跃权益；固定Urgent0、每小时一个四分片（hour%4），动态urgent只限已注册项目的真实期限或资金风险。读取 airdrop-tge-monitor/AUTOMATION_RUNTIME.md、MONITOR_SPEC、REGISTRY、ACTION_GATE、state/known-events.md、state/current.md 及共用通知/X 规则。当前权益、用户已处理/关闭/退款/无资格优先，不复制其他用户的个人仓位或已通知事件。

覆盖token TGE、claim、主网/可交易产品、积分/资格/分配/锁定/解锁、CEX/DEX上市、影响投资兑现的重大融资估值、股权IPO/并购/分配、票据或SPV结算、退款、资金安全及真实操作期限。发行方与投资平台分开；无治理币不排除真实股权；普通PR不自动提醒。使用真实scheduled_for；缺失且实际开始距唯一最近整点≤5分钟只做INFERRED，其他为DISPATCH_SLOT_UNVERIFIED，允许有界原始来源线索查证，不推进精确覆盖。逐项读有日期的官方原文、映射平台权益、链/监管，记录身份、前后阶段、时间、next milestone、权利和实际缺口；不能用搜索摘要/空壳网页当无变化。source gap不阻断其他发行方。

新实质权益/投资决策事件按当前 ACTION_GATE 全部门禁和原始证据与候选版本绑定、实际用户范围、Gmail Sent事件版本去重后发一次；资格未知则明确，不写具体份额。无真实新行动不发邮件。真实 final 后更新 state/current 但 partial/inferred/manual 不推进完整覆盖，保留各分片真实分母。每天第一次午夜后仅Git汇总前一自然日真实运行。任何结果无 App 输出。
~~~

## 10. 原系统历史问题与为什么有这些规则

以下是复刻必须继承的经验与回归用例，不意味着相应市场事故在新用户账户发生。日期对应仓库审计及规格；原文路径在第11节，可按快照审阅。

| 历史阶段/问题 | 已建立的控制/应有行为 | 目前证据边界 |
|---|---|---|
| 2026-09-27 起：任务 completed 但缺 final、Gmail 漏发、Git 写入不稳定 | Sent + readback + canonical + readback，实际终态、一次 final-retry、原窗口恢复 | 规范已建立；持续运行仍异常 |
| 09月末：MEXC 类账户接管、GIWA 假应用/冒名风险发现不足 | 官方安全公告与专项候选发现、品牌冒名搜索、来源收据 | 不假定某具体账户被盗，真实覆盖需验证 |
| 10月初：错误身份 Space/Spacecoin、已处理空投反复提示 | canonical identity/two-anchor；关闭与权益去重 Gate 0 | 作为确定性回归，非新用户的监控名单 |
| 10-09/10：Ledger/用户钱包损失线索、XRPL 关键官方公告、链停运/国家政策漏检；旧时段 hour%3 导致分片偏置 | 钱包/官方链安全与广泛政策独立发现，真实深度分片完成轮转 | 官方漏洞披露不等于已利用或精确损失；V2 dry run 不证明持续扫描 |
| 10-15/16：Surf/StandX 旧消息、NeoSoul 外部项目对已监控权益的关联线索遗漏；重复新闻跨监控重播 | 外部发行方/受益项目关系核验、跨日及跨监控事件版本门禁，真实权益证据 | 旧项目关闭不恢复；新关联不等于自动获得分配 |
| 10-16：平台 safety checks 拒绝 Gmail send，预构建与来源证据缺失 | 记录真实 BLOCKED，遵守 provider，原恢复窗口，完整稿件而非短摘要 | 不可绕过；该历史错误不能推断今天的底层原因 |
| 10-17：章内编号、交易所资产访问/资金来源和多场所风险 | 每章从1编号；多场所官方 CEX 规则与风险核对 | 归档历史版本保留，实质错误才更正 |
| 10-21：标记 BTC 大额资金移动漏检、等额新交易被旧事件去重；旧新闻为凑长度不断重复 | Arkham 原始来源发现、TXID 独立版本、高优先候选逐项处置；70%阈值改为诊断警告，真实事实和新颖性仍硬门禁；机器 editorial/daily_event gate | 历史离线测试有证据，不等于线上扫描无漏 |
| 10-22/23：PHP/web RCE、TLS/CA、云凭据、AI/软件供应链/框架认证风险在 crypto-only 查询中遗漏 | 独立安全 lane、原始厂商/监管/安全公告、实际来源收据 | 不发布攻击操作，不虚构受害范围 |
| 10-27/28：App 内消息泄漏、改日期/标题可绕过旧 event_key 去重；IPO 与跨链 token 权益分类混淆 | 全部三个任务 Gmail-only、零对话输出；family/version+真实 before/after；X 原文策略；发行方 IPO、渠道、衍生品分离 | 已证实过去有 App leakage；平台路由未彻底修复 |
| 11-04：ETF 发行人缺报误当最终值、实际盘后财报被未来日历取代、月报连续性与空章节问题 | 缺报标阶段性，真实公司原文、逐月逐日清单、独立月报恢复、实质空章收据 | 只能证明实际已检查的来源 |
| 11-05：SignalPlus 类第三方交易 API 安全事故发现不足 | 外部 API/依赖及供应链风险独立检查 | 不自动推定用户使用该服务或遭攻击 |
| 11-08：历史 Gmail/Git 正文、格式、纠正版 canonical 权威冲突；Cerebras IPO 历史事实错误 | 唯一 D.md 指向真实更正 Sent，原版保留，正式实质更正；历史核验分级 | 不把正文相等当所有新闻正确，不为 schema 更新重发 |
| 11-11：用户已知/已处理 TGE 状态反复提醒 | 七日真实完整正文；精确候选事件绑定官方原文；个人闭合权益 Gate 0 | 历史 Sent 与实际 claim/退款分开 |
| 11-14：消息渲染/嵌入式 widget 安全风险、Binance web API HTTP451、缺预构建反复漏发 | 官方等效行情、独立软件安全检索、可复用完整 prebuild、合规 fallback | provider 拦截不能绕过；完整稿件仍可能未发 |
| 11-20/21：平台停服、稳定币储备/赎回、主网产品上线漏报；错误把权益监控缩窄成 token-only | 生命周期关闭、资产安全、主网与投资权益独立门禁；原账户恢复28发行方、固定urgent0 | 已处理/排除项目仍关闭；新用户自己确认名单 |
| 11-21：31日历史日报核对 | 审计记录10-22至11-21两类31天权威邮件正文/章节一致性 | 62份正文归档核验不证明62次自动发送或零漏报 |
| 11-26 起：三个任务共同早结束、无完整业务产物；调度读取可用但详情/底层 trace 不可取 | P0 共享故障单；分开执行/覆盖/投递/静默；严格实际证据与验收 | 运行器根因未证实；未提交支持工单 |
| 12-06/07：规则与七天正文输出截断；首次部分 final 后直接退出；无可交接稿；GitHub 工具检索无匹配并发 App 总结 | 有界读取、真实检查点继续执行、复用 handoff、精确工具 schema、禁止状态输出；原任务不增删 | 部分留痕改善，生产未恢复 |
| 12-08/09：修复后仍连续漏发，两份日报人工补报；TGE 局部补查 | 真实 Gmail Sent/Git 回读、部分覆盖标记、无意义邮件不发 | PARTIAL_SUCCESS，不是长期修复 |
| 12-10：整个 Git Markdown 含 YAML 与 Gmail 正文比较产生误判；旧监控索引仍写历史频率和 App 故障提醒 | 仅剥离前置 YAML，14/14真实历史正文、6项解析/负例验证；双日报 runtime/prompt 修复；共享索引纠正 | 确定性缺陷已修，不能据此证明所有早退出恢复 |
| 12-10 16:00：TGE 最新实际轮次再次返回非空未读总结，称未完成八个项目及权益，未写 final | 应判 output regression 和 coverage failure，保持静默规则，平台诊断 | 当前读取证实，根治仍失败 |

特别注意：最初把“旧规则写在文件最上方”“某份 README 上写 updated”当作最新依据也会引入冲突。应以当前用户授权、最新显式 override、真实任务和适用代码为准，保留历史而不执行它。不同日期 baseline 中旧长度硬门禁已经被新规则替代。运行器日志不可用时，不能直接把所有早退出归咎于固定超时、额度、GitHub 故障、Gmail 权限或模型；目前只能证实提前结束及缺产物。

## 11. 历史审计、示例、回归入口（原仓库）

路径均为 docs/MONITORING/ 下实际存在的文件，按时间顺序。它们含原用户具体配置或邮箱投递证据，供原仓库所有者授权后的追溯和脱敏复刻参考，不能自动同步到朋友账户。标题级索引不表示本次已经逐字重审全部历史事件和邮件。

- [2026-09-27-monitor-audit-and-repair.md](2026-09-27-monitor-audit-and-repair.md)
- [2026-10-16-three-monitor-root-cause-repair.md](2026-10-16-three-monitor-root-cause-repair.md)
- [2026-10-17-daily-section-numbering-htx-correction.md](2026-10-17-daily-section-numbering-htx-correction.md)
- [2026-10-17-three-monitor-delivery-recovery.md](2026-10-17-three-monitor-delivery-recovery.md)
- [2026-10-18-three-monitor-recovery-and-open-risks.md](2026-10-18-three-monitor-recovery-and-open-risks.md)
- [2026-10-19-three-monitor-missed-reports-root-cause-and-recovery.md](2026-10-19-three-monitor-missed-reports-root-cause-and-recovery.md)
- [2026-10-20-three-monitor-delivery-recovery.md](2026-10-20-three-monitor-delivery-recovery.md)
- [2026-10-21-crypto-git-editorial-control-plane.md](2026-10-21-crypto-git-editorial-control-plane.md)
- [2026-10-21-crypto-onchain-miss-and-repetition-repair.md](2026-10-21-crypto-onchain-miss-and-repetition-repair.md)
- [2026-10-21-three-monitor-recovery.md](2026-10-21-three-monitor-recovery.md)
- [2026-10-22-php2shell-emudhra-security-discovery-repair.md](2026-10-22-php2shell-emudhra-security-discovery-repair.md)
- [2026-10-22-three-monitor-delivery-and-QA-repair.md](2026-10-22-three-monitor-delivery-and-QA-repair.md)
- [2026-10-23-three-monitor-security-misses-and-delivery-recovery.md](2026-10-23-three-monitor-security-misses-and-delivery-recovery.md)
- [2026-10-28-ipo-cambria-x-scope-closure.md](2026-10-28-ipo-cambria-x-scope-closure.md)
- [2026-10-28-three-monitor-email-only-and-cross-day-repeat-repair.md](2026-10-28-three-monitor-email-only-and-cross-day-repeat-repair.md)
- [2026-11-08_FULL_HISTORY_MAIL_GIT_RECONCILIATION.md](2026-11-08_FULL_HISTORY_MAIL_GIT_RECONCILIATION.md)
- [2026-11-21_31D_DAILY_SENT_GIT_RECONCILIATION.md](2026-11-21_31D_DAILY_SENT_GIT_RECONCILIATION.md)
- [2026-11-26_SHARED_SCHEDULED_EXECUTION_INCIDENT.md](2026-11-26_SHARED_SCHEDULED_EXECUTION_INCIDENT.md)（含12-10增补，当前共享 P0 主证据）
- 各模块 AUTOMATION_RUNTIME.md、REPORT_ACCEPTANCE.md、COLLECTOR_SPEC、SECURITY_SOURCE_POLICY、ACTION_GATE、MONITOR_SPEC 后续历史修复段、tests、incidents、corrections、runs、reports 为更细证据索引。
- 12-10 示例：crypto-daily/reports/daily/2026/2026-12/2026-12-10.md；us-stock-daily/reports/daily/2026/2026-12/2026-12-10.md；airdrop-tge-monitor/runs/2026-12-10/manual-shard1-gap-review-final.md。它们是人工恢复/部分覆盖样例，不是全量生产成功样例。若用于离线测试须脱敏并标 TEST_FIXTURE。

## 12. 原系统当前真实进度（交接基准，不继承到新账户）

截至 2026-12-10 15:40 ICT 的最近一次完整审计记录：

| 模块 | 今日已触发/应触发 | 实际部分 final 文件数 | 自动完整交付/覆盖 |
|---|---:|---:|---|
| Crypto | 8/8 | 1 | 0，日报漏发 |
| 美股 | 4/4 | 2 | 0，日报漏发 |
| TGE | 16/16 | 3 | 0，部分扫描 |
| 合计 | 28/28 | 6 | 0 verified complete |

这些是实际调度历史及当时 Git 目录统计。实际执行耗时 Crypto 5.8–50.3秒、美股6.6–17.8秒、TGE 6.1–50.2秒。两个日报后于 15:49:34 与15:49:42 人工补发，13/13、12/12 章节，实际 Sent/readback 与 canonical exact body 验证通过。12-03至12-09前七天两类共14份历史正文精确一致。11月两份月报已核实实际送达。12-10 的人工报告均记录 PARTIAL_COVERAGE、CODE_NOT_EXECUTED、CI_NOT_PROVEN；不能声称完整发现或机器 QA 通过。近期反复漏发依赖人工补发。

TGE 02:59:40 实际部分记录：7/7 路径尝试、4/7 dated original、0/7完整个人权益核验；08:58只有一个发行方；12:00只有一个项目。state/current.md 的自动指针仍停留在12-03，last_verified_complete_at 为10-10。人工补查不能推进自动指针。12-10 16:00 本次交接重新读取最新 TGE 实际结果：17.7秒结束，非空 recap、is_unread=true；报告未完成全部八个项目及权益、无 final、未发邮件。当前 App 静默再次被证实失败。

原任务目前全部启用，actual schedules 如第1节。原系统的 GitHub/Gmail 互动读写成功，但定时环境的真实工具可用性/资源限制/结果路由仍未完整确认；任务详细配置 action 返回 HTTP 404 Action not found；peek 和近期调度历史可读。未提交平台支持工单。最近的确定性修复 commit：Crypto runtime 00cf4f67d43976c00809093f0ebebbe999aaf4e5；美股 runtime e4434106f242e6f70a88918c388967f7807bc3aa；共享索引 f6a483d2ccc6bb9549ee46451a659af21959f6e8；共享 P0 故障归档 0dde43ae469792bb8f0f5de511b86a15aaf183ff。实际任务的双日报正文比较指令已更新并验证。此交接编写时未修改三个原任务、未发送邮件或创建新的监控。

结论：原系统业务功能设计、规则、报告结构、人工交付、归档和离线控制能力可复刻；自动化生产运行、完整 TGE 覆盖、App 静默仍未通过。不要承诺零漏报、无故障或稳定执行。新用户独立环境可能不同，必须独立测试。

## 13. 复刻实施与验收清单

### A. 初始化（创建前）

- [ ] 新用户确认仅三个任务、时区、邮件、价格源及真正需要关注的投资权益。
- [ ] 在新用户授权的新仓库复制第8节代码、规范、测试、两个 push-only workflows；逐文件替换原邮箱、repo、个人权益、旧事件和任务引用；不复制密钥/历史个人报告。
- [ ] 初始化独立 ledger、REGISTRY、known-events、current 和实际历史缺口。新账户没有七天真实报告历史时存在 cold-start 问题：不得伪造七个 Sent ID、Git SHA 或把原用户邮件冒充自己的。先用脱敏 fixture 离线验收；建立由新用户确认的真实历史/启动方案。任何启动例外需要单独批准并明确状态，不得偷偷降低七日门禁。没有完整前月真实清单不能声称月报完整。
- [ ] 验证新环境 GitHub/Gmail 账户选择、只读数据来源、Git create/update/readback、Sent 搜索与发送回读。测试邮件必须由新用户明确授权并与正式日报主题/归档隔离。只证明互动工具成功不足以验收调度。
- [ ] 在隔离环境实际运行第8.5节回归测试，记录测试命令、真实结果、版本。校验错误应失败的负例；不在测试中发送真实业务邮件或进行交易。
- [ ] 验证 push-triggered CI 对真实测试 manifest 的回执 SHA、分支权限、旧回执无效、测试和正式日期分离。将 CI 与实际外部来源审核分开。

### B. 创建（用户明确授权后）

- [ ] 使用第1节日程与第9节共同/专属 prompt 创建三个任务（或调整新用户自己已存在的等价任务，避免重复），记录实际新 ID、时区、启用状态、目标 repo/邮箱，不继承原用户 ID。
- [ ] 核实调度读回与阶段正确，明确实际任务模型/环境支持范围及失败结果。创建工具若返回需连接/授权，必须等待用户完成，不绕过。
- [ ] 通过实际定时轮次验证连接继承，原始证据与阶段产物真实。不要为验收另建四个任务、开启本地 cron 或将 CI 变成自动发信。
- [ ] 检查平台 Settings > Notifications > Tasks 可用选项；按新用户要求关闭平台任务 push/email（不影响业务 Gmail），分别检查 in-chat 是否仍生成状态总结。当前平台能力未承诺静默路由，测试中实际观察。

### C. 生产放行（建议沿用当前七日标准）

- [ ] 连续七天 Crypto、US stock 每日无人干预正式邮件实际 Sent/readback，主题日期、收件人、完整13/12章、事实及全门禁正确、唯一 Git canonical exact body、终态 final、无重复发信；人工补报不得计入。
- [ ] Crypto 普通 collector 真实产物覆盖计划窗口，跨领域独立发现、必需安全源/实际候选处理、三个深度分片公平完成；真实 source gap 不能假装覆盖。
- [ ] TGE 至少七天实际每小时 final 与真实计划 slot 对齐；四分片轮转公平，真实发行方与私有权益证据/缺口分别记录；每个应通知的可核实事件一封实际邮件，零无事件邮件、零重复、零假权益。full verified coverage 是独立更严格指标；无事件时期不能伪造正例，应先用离线 fixture 验证。
- [ ] 模拟/隔离验收 Git 归档失败但实际邮件已发只修档、发信失败但稿件可复用、错日期 Sent 不算、原始源403/429/451、同名碰撞、已知/已关闭权益、事件改版、收据 SHA 不匹配、YAML-only 差异、真正正文差异。不能因单一 optional 源缺失整体崩溃；不能为保证发送跳过硬门禁。
- [ ] 月初上月完整数据清单、两份月报实际去重与归档；用真实月份验收，不提前假称已送达。
- [ ] 所有运行无 App 状态通知/进度/失败总结；latest_result 和实际对话未读分别核查，不能以 null 代表完全静默。
- [ ] 最终结论按项明确 PASS/FAIL/UNVERIFIED。任何关键项缺证据仍为生产未验收，不因任务存在或 CI PASS 转为 GO。

### D. 已知故障的处理路径

发现漏发，先查真实 Gmail Sent 和 canonical，按第3节补发或修档；发现 TGE 漏报，先核实真实新事件、个人权益、原始证据和是否已知/已发，再按原门禁纠正。保留实质问题证据到既有 runs/incidents/共享故障单；禁止无意义运行健康邮件和状态推送。

若出现连续十几秒结束、缺业务产物、没有错误 trace：读取实际近期任务历史与产物，按计划 slot 对账，检查本轮源调用与 handoff 是否完成、定时工具 schema 和权限是否真正可用、实际失败错误，而非一再追加提示词。当前原系统已有此类 P0，必要平台支持诊断需收集任务ID、runID、scheduled_for/started_at/completed_at、实际工具/权限错误、缺失文件/收据、用户所见未读结果与时区，脱敏后通过正式支持渠道提交；本文件不代表已提交工单。运行器资源/路由无法访问时写 BLOCKED_WITH_REASON。不得擅自开备用任务或修改风险规则。

维护人员应定期进行真实来源回溯抽查和报告语义 QA，区分编辑错误、来源漏扫、调度缺失、provider 问题、邮件投递和归档失配。后续改动要保持可复现测试、代码与规则一致、原历史不覆盖、真实 Git commit/readback。只记录长期有价值的变更；无事件静默。

## 14. 交接阅读顺序（快速复刻）

1. 本文件（功能、隐私、计划、模板、验收）。
2. 共享 NOTIFICATION_POLICY、X_FIRST_PARTY_SOURCE_POLICY、P0 共享执行故障记录。
3. 逐模块当前 AUTOMATION_RUNTIME、REPORT_SPEC/MONITOR_SPEC、完整 REPORT_ACCEPTANCE/ACTION_GATE。
4. Crypto COLLECTOR_SPEC、SECURITY_SOURCE_POLICY、PIPELINE_CONTRACT、EDITORIAL_RULESET、DELIVERY_RUNBOOK 和 pending README；美股及 TGE 机器 gate、tests。
5. 两套 workflow、实际 JSON schema 与离线回归；新用户独立 registry/state。
6. 读第11节历史问题，明确旧规则 superseded，编制新账户部署计划并取得授权。
7. 创建三个原意等价任务，进行真实调度验收；未通过则明确阻塞，不承诺已复刻成功。

交接文件依据本次实际读取的仓库快照、任务配置、12-10实际运行及既有审计编制。并未重跑全部历史回归、重审所有历史新闻、重新测试任何未来定时轮次、给朋友开户或改变原系统。原始文件持续演进，新用户部署时须重新核对 main 和自己实际环境，不盲用历史状态。
