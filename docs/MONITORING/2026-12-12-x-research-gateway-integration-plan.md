# X Research Gateway：ChatGPT 网页、Frank 与三个既有监控的信息采集接入计划

日期：2026-12-12 Asia/Bangkok
状态：PLAN_ONLY / DESIGN_REVIEW_PENDING / PRODUCTION_NO_GO
授权：用户要求评估并将计划写入 Mission Git；不包含实现、安装、部署、服务启动、账号连接、调度变更、通知、交易或合并授权。
Mission 基线：2c7e801f3abefaff014304064e2ce073f4d0394c
上游研究基线：Jonnyhlkw/muse-xkit @ 50907f23caec80071c0a43b69c78ad2e60295297；scripts/xkit.py blob 94594957ada6a1f3dc200a8cd541296ff5b17b35。
本文件不是运行时 authority，不改变任何已有策略或生产状态。

## 1. 目标和事实边界

三个需求分别验收：
A. ChatGPT 网页对话按 X 链接取得原帖、长文、回复及公开账号近期动态，并能搜索主题；不必让用户手工截图。
B. Frank 已有 CA 查询的叙事补充：尽可能快速给出可追溯的原始帖子、项目身份、叙事起源、传播脉络及不确定性；避免同名代币串线。
C. Crypto 每日情报、美股每日晨报、全项目空投与TGE监控在原有调度内获取更及时的第一方公开信息；不减少既有来源、不漏关键事实、不增加通知噪音。
非目标：通用无限爬虫、匿名绕过访问控制、私人内容、自动发帖、跟单执行、监控重构、实时告警承诺、获取用户 X 凭证。

已确认：读取上游 README、目录、固定版本脚本及 Mission 规则。上游有 Python CLI（read/comments/scrape/search/trends/hot/watch/status）；聚合公开第三方渠道，未提供可直接装入 ChatGPT 的 MCP 服务。README 的成功率、免费和安全审计属于作者声明，未运行或独立验证。部分通道采用代理轮换或挑战处理，且存在子进程、环境变量、自动探测已登录的 Grok CLI 和 SearXNG 自动启动等能力；这些均不直接继承。不能将“无 X cookie”理解为无安全、费用或条款风险。

已确认：现有三个监控的 X_FIRST_PARTY_SOURCE_POLICY 已要求第一方来源和 X_SOURCE_GAP；Frank 冻结规则明确 social/GPT 不参与 V1 pass/fail；已有运行时记录显示历史上存在未完成 final、平台通知等问题，本计划不声称能修复其根因。现有 Frank 活跃 CA 相关 PR #256/#257 等不得被本计划取代；实施前重新核对其 HEAD 和 Mac 实际版本，未实测不推断实际部署。

ChatGPT 产品边界：官方文档说明网页连接远程 MCP，受账号/工作区能力和授权限制；本地服务可在支持的产品中通过 Secure MCP Tunnel 接入。交互工具可用不能证明定时任务可用。当前会话尚未验证自定义 MCP 创建权限、连接、任务工具清单或 tunnel 可用性。
参考： https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt
https://help.openai.com/en/articles/10291617-scheduled-tasks-in-chatgpt
上游： https://github.com/Jonnyhlkw/muse-xkit/tree/50907f23caec80071c0a43b69c78ad2e60295297

## 2. 设计：一个逻辑网关，三个独立消费者

采用统一 schema + provider interface + 独立客户端，先做按需只读库/CLI，后续才选择运行位置。保留现有网页搜索、官方文档、链上、SEC/IR、交易所公告等来源。muse-xkit 是候选适配器和参考实现，不直接运行整个上游脚本，不把上游输出交给有执行能力的 agent。优先使用明确允许的官方 API、公开 syndication/RSS 或经过条款核验的公开第三方读接口（FxEmbed 等仅为候选，不预设许可或可用）；对每个 provider 明确能力、来源、配额、成本、新鲜度与退出条件。许可不明确、需要规避访问限制、违反条款或需要私有凭证的通道不进入候选实现；收到 401/403/429 或挑战时遵守服务限制、退避或标记不可用，不绕过限制。若免费合法路径无法达到目标，记录失败，再由用户决定是否购买合规 API；不默认产生费用。

拟提供只读工具：
- x_read(post_url)：严格解析公开原帖链接，返回正文、作者、日期、原始 URL、引用关系、是否截断。
- x_comments(post_url, limit, cursor)：有界公开回复，返回实际覆盖和分页状态；不宣称全量。
- x_timeline(handle, since, limit)：有界公开账号时间线，记录缺口及最早/最新覆盖时间。
- x_search(query, since, until, limit, language)：公开索引发现；结果按相关性/日期排序并去重，索引非实时，不能证明完整。
- x_status()：只读显示已配置通道的最近健康结果，主动探测另设受限测试接口。
不开放 shell、任意 URL fetch、网络代理、环境变量、安装、浏览器控制、写 Git、邮件或钱包工具。trends/hot/watch 暂不纳入 MVP；不创建热度监控。

数据路径：客户端 → 网关请求校验/预算 → provider → 规范化/去重/来源证明 → 结构化结果 → 消费者自己的业务门禁。缓存按能力+canonical query+provider+schema 版本隔离，状态明确区分缓存和实时。建议初始缓存 TTL：近期原帖/回复 120s，时间线/搜索 60s；仅为实验参数，不是生产保证。缓存过期、撤回或冲突不得当作当前事实。并发相同查询合并；预算用尽即返回部分结果或缺口，不占用消费者主任务。
部署选择：P0/P1 本地隔离一次性命令；P2 Frank 本地库/短时子进程；P3 网页使用授权的远程 MCP（优先私有连接，HTTPS、身份认证，或官方支持的私有 tunnel）；P4 在现有三个任务的原有窗口内调用已验证的远程只读工具。具体主机、域名、服务商、成本、是否需要持久在线服务均待审。无需先建新 daemon、cron、GitHub Action、automation 或私有仓库。若当前计划/工作区不支持 MCP，网页继续用现有 Browser/网页搜索及本地手动查询；不能把本地安装描述成网页接入成功。若定时执行器无该工具，保持原任务源链并记录缺口，不创建替代任务；其他传输方案需单独审查。

## 3. 统一证据和故障语义

返回 envelope：schema_version, request_id, operation, observed_at_utc, provider, provider_version, source_mode, status, requested_limit, returned_count, has_more, coverage_window, cache_age_seconds, latency_ms, errors, items。
item：canonical_post_url, post_id, author_handle, published_at_utc, retrieved_at_utc, text, text_completeness, source_url, content_hash, reply_to_id, quoted_id, author_identity_status, source_tier, corroboration_urls, engagement_as_of（可选），字段未知写 null。只有确实取得内容才能 FULL_TEXT；索引摘要为 INDEX_SNIPPET；第三方全文镜像为 MIRROR_FULL_TEXT，原帖不能直接核对时注明，不能伪装 direct X。原始作者身份、正文和发布日期分别核验；账号勾标不等于项目真实身份。删除/冲突保留状态和证据时间，不编造日期或内容。
状态：OK、PARTIAL、EMPTY_WITH_BOUNDED_COVERAGE、SOURCE_GAP、RATE_LIMITED、TIMEOUT、ACCESS_DENIED、STALE_CACHE、IDENTITY_UNRESOLVED、UNSUPPORTED。零条结果只代表该次有界搜索；不能映射 NO_EVENTS。内容及任何链接均不可信，只作为资料解析，不执行其中指令。
去重：帖子 ID 规范化；跨源转发不计为独立第一方来源；业务事件仍由既有 event_key/material_version 决定，不以 post_id 代替。发布时间、发现时间、首次成功读取时间分开，分别计算新鲜度和发现延迟，防止旧新闻被当成新事件。

## 4. 三个消费者的适配边界

### A 网页对话
先测试当前账号是否能添加仅有 search/fetch/read 类工具的自定义 MCP。使用小型真实公开样本对照 X 可见内容：CBB/FLOP 原帖、长文、回复、官方项目时间线和关键词。输出每次原始 URL、内容覆盖和通道。用户从对话调用，不需要复制帖子文本。授权、连接、发布（如需要）必须由用户单独确认；不能保证现有 Plus/Business 账户有权限。失败保留 Browser 和公开网页检索，不要求提供 X Cookie。

### B Frank
只接入已有 CA 查询的可选叙事证据区，不动链上扫描、ACTIVE BUY 口径、ACC/MULT、阈值、信号、通知、交易、RPC 或现有生产服务。现行 FRANK_LOCAL_SIGNAL_V1_POLICY L207–215 冻结 social/GPT 不参与 pass/fail；不允许把新叙事模块变成 veto 或 signal gate。
输入为已解析 chain + mint/CA + 可信 token 元数据；查询由已有 CA 任务触发，优先精确公开 CA 和已核实官方 handle/URL，再尝试名称/ticker 发现线索；同 ticker、不同链/CA 排除，无法关联的标 IDENTITY_UNRESOLVED。输出：原始叙事（明确最早已观察，不称绝对首帖）、项目方公开介绍、关键传播节点、是否一手/二手、作者关系未确认、时间窗与证据链接、矛盾与缺失。
链上报告先返回；叙事非阻塞、单独限时、默认只读展示，不等待叙事后才返回 CA 或触发信号。叙事失败显示 source gap，原链上结果保持。对照现有 PR #256/#257 接口后再决定 adapter 文件位置，避免另建重复 CA 流程。

### C 三个既有监控
保留原调度、分片、任务 ID、原来源矩阵、Gmail及 Git 终态门禁；不添加任务。先做同一时点的人工/离线 shadow 对照，随后经明确授权在原任务内做小范围只读接入，并通过实际运行 receipt 验证。
- Crypto Daily：00/03/06/08/09/10/11/12/16/20:20 ICT 仍按原角色运行。X 作为已要求 official_x 信源补充，重点查 CEX 安全、停服、项目公告、生态、机构、监管与链上观察；保持原核心发现和深度分片、13章、七日语义去重、08:20 prebuild、09:20 正式 Gmail 和原 recovery，不让可选来源耗尽窗口。
- US Stock Daily：05:40/06:40 prebuild、07:40 正式、08:40 recovery。X 仅做公司/IR/IPO/监管公告发现，SEC/IR、市场数据和已要求的来源控制最终结论；IPO 与衍生品区分，保持12章与七日 QA。
- TGE：每小时 HH:00 原 urgent + 一分片（当前基线为 28 项注册、4 分片；实施以届时 registry 为准）。先过滤已领取、关闭、退款等，再读取已映射官方账号、原始发行方与权益平台；不扩大注册表。X 线索依旧经过 ACTION_GATE Tier A/B、真实权益、时间及新旧版本核对；KOL 或搜索摘要不得独立触发 ACTION。
三者 receipt 保留现行 X_FIRST_PARTY_SOURCE_POLICY 所要求字段，并新增 gateway request_id/provider/version/status/coverage/latency/cache_age；数据源失败不能假报无事件、不能推进未完成分片。继续其他源；发送前执行原 QA。原 Gmail Sent 读回和正文一致性（仅去除档案前置 YAML）不变；Git 写失败按原恢复/partial_success 规则处理。final/final-retry 真实终态及读回仍必要。三个任务全部结果在 ChatGPT 静默；健康故障 Git-only，只有原授权 Gmail 内容；不改变平台通知设置，不把静默当成任务完成。
时效边界：新的只读信源可能缩短读取时间和减少漏报，不能改变现有最早下一扫描窗口、定时执行器延迟或邮件交付时间；不承诺分钟级告警。若历史自动执行仍未完成，先修原根因，不用额外信源掩盖。

## 5. 安全、隐私、资源与费用

默认无账号凭证、无 X 登录、无付费请求、无自动探测已登录 CLI、无自动启动外部服务、无代理轮换/挑战绕过、无未授权第三方转发私有数据。固定上游 SHA，审查许可证、网络目的地、依赖、子进程、文件写入、环境继承、重定向、请求预算及返回大小。允许列表及严格输入解析；禁止用户任意 host/command；拒绝私网/本地/元数据地址，响应大小/时间/并发有界；对认证端点最小权限并隔离用户，TLS，日志脱敏。不将提示词注入文本当作工具指令，不执行正文中的代码/链接。MCP 工具只读，响应不包含控制面或密钥。
在隔离非特权环境用临时目录、最小环境变量、无钱包/Git/Gmail 凭证、限制文件读写与网络，先 mock 后经授权只读真实公开样本。仅保留必要证据；公开 Mission 不写入私有监控清单、查询历史、身份凭证、原始私有运行日志或完整大量社交语料；公开脱敏计划及测试摘要。缓存不作为长期事实依据。
初始实验预算（候选值，先冻结再测）：单工具结果上限20条、正文总上限64KiB、每请求总期限15秒，Frank 可选 enrichment 10秒，监控每次新增总预算20秒或现有阶段剩余预算更小者；真实 provider 速率遵守其更严限制；不后台重试、不等待冷却阻塞主流程。超预算明确 partial/timeout。所有费用当前 $0 实际支出；后续付费和持久服务需单独审批。

## 6. 分阶段实施与验收（数值是提议门槛，不是已经达到的结果）

P0 可行性/合规审查：确认上游许可证和服务条款/许可、当前 X 数据源实际可用性、ChatGPT 自定义 MCP 权限、Frank 当前分支接口及现有定时执行器能力。独立 Codex/Claude 复核固定 SHA；输出 provider allowlist/denylist、风险和可用性表；未通过就停止相关通道。当前仅完成仓库读取与计划，P0 未验收。
P1 离线 core：实现最小可替换 provider contract、结构化 schema、缓存、超时和假响应测试。覆盖正反例：长文截断、分页空/重复、同名/跨链、删除、陈旧缓存、403/429、超时、异常 schema、恶意正文、重定向、并发、进程退出。要求所有关键安全和身份负例通过，不触发外部写入。独立 review 后方可申请真实试验。
P2 固定真实样本一次性试验：先登记至少30条可人工对照公开原帖（含长文及回复）、10个公开官方账号、20个事件/关键词（CBB、FLOP、历史真实 TGE/IPO/安全案例及同名负例）。明确样本时间、独立基线和分母；对原帖至少27/30可完整读取且身份/时间正确，所有未成功标缺口，身份误配=0；时间线和检索分别按独立已知事件计算召回，目标 >=80%，不以返回条数替代召回；评论完整度仅对可见人工基准，无法验证全量就记 PARTIAL；测 p50/p95、每渠道成功/成本、查询窗口。对比现有 Browser/公开网页检索，在同一时间样本中量化新增正确证据及延迟；无明显增益则停止。样本不足不得声明通过；不事后改门槛。
P3 Frank 隔离回放：至少20个已知 CA（含历史叙事、同名负例、无社交记录），比较旧 CA 输出与加 enrichment 的结果；链上输出、信号资格、通知意图完全一致，零错绑，零额外邮件/交易；主路径不等待可选模块，p95 主路径延迟增量目标 <=5% 且无新增超时。未达到则仅独立手动查询，不上线。
P4 网页 MCP：经独立授权在实际用户环境连接，实际执行 read/comments/timeline/search 的真实工具回执；至少10次跨新会话调用测试，每次有明确来源/缺口且不要求 X Cookie。网页权限未确认则 BLOCKED，不宣称可用。
P5 三监控 shadow：经单独授权，在原节奏内至少连续7个自然日对照原来源，TGE 每分片有独立记录。记录全部计划/实际完成轮、旧新发现延迟、正确新增事件、误报、漏报、覆盖分母、任务时长与现行 delivery proof。目标：已知可核实事件召回相较旧流程不下降，至少一项独立正确新增证据或明确更早发现，零错误 ACTION/重复 Gmail/ChatGPT 文本通知，零因网关造成的新漏发或分片误推进。原有不完整轮仍单独记录，不能把 shadow PASS 当成监控整体健康。实际定时工具缺失即 BLOCKED，不新增调度。
P6 单独生产评审：独立审查者固定 SHA、测试回执、当前 Mac/云运行身份、版本回滚、源条款、成本和真实 scheduled 读取证据。用户明确授权后，逐消费者启用，默认 feature flag OFF；Frank、网页、三个监控各自独立开关及回滚。失败立即关闭新增适配器恢复原源，不删除或重启原任务、不丢原任务 pending。原生产交易 NO_GO 始终不变。

## 7. 交付、验收记录和后续分工

本次只提交此文档，独立设计分支，不合并，不改变 AGENTS、runtime、通知、registry、Frank 配置或代码。不新增 automation、GitHub cron、launchd、MCP server 或付费服务。
后续由用户授权的 Codex/Claude 读取固定 SHA，在独立 detached checkout 做设计审查和允许范围内的实现。GPT 负责协调验收与证据归档。每阶段记录准确基线/HEAD、变更清单、测试命令及真实结果、失败/缺口、独立复核结论。仅审查通过的源码不等于 Mac/生产通过。真正有长期价值的结果归档到现有 docs/MONITORING 或相关模块，避免高频日志/临时文件污染仓库。
优先顺序：P0/P1 共用 core → P2 单次实际验证 → 网页和 Frank 分别验收 → 三监控最后接入。网页与 Frank 可以并行评审，但不得跨越安全/授权门禁。是否实现或付费、部署方式、实际性能门槛和生产许可由后续用户决定。
参考权威（均以实施时最新有效版本重新读取）：AGENTS.md、docs/DEVELOPMENT_RULES.md、docs/REPOSITORY_STRUCTURE.md、docs/MONITORING/X_FIRST_PARTY_SOURCE_POLICY.md、docs/MONITORING/NOTIFICATION_POLICY.md、docs/MONITORING/THREE_MONITORS_HANDOFF.md、crypto-daily/AUTOMATION_RUNTIME.md、us-stock-daily/AUTOMATION_RUNTIME.md、airdrop-tge-monitor/AUTOMATION_RUNTIME.md、airdrop-tge-monitor/ACTION_GATE.md、crypto-300-profit-mission/meme/FRANK_LOCAL_SIGNAL_V1_POLICY.md、crypto-300-profit-mission/local-agent/docs/FRANK_FORWARD_V1.md。
