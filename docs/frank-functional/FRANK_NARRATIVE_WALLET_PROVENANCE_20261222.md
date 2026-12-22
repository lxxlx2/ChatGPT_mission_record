# Frank 主线第二轮：叙事来源与历史钱包估值（2026-12-22 19:56 ICT）

用户确认上一版发布并继续。生产 Dashboard `f4b5c553998cae6e5e75b1933efbd488be2269ce`、Scanner `0d67182598d0728a8ac55078ed19d8631a750afe`。以下是从该基线开发的下一轮功能，非生产发布。

## C02/C03：原帖线索发现和认领分层

[d50beff0e](https://github.com/lxxlx2/ChatGPT_mission_record/commit/d50beff0ecf87edb2a27c6a115179e6dc0e35b29)
- 现有公开页面的可见正文、来源描述、原锚点以及链绑定元数据描述中的 X/Twitter status 链接都可作为线索；仅 X/Twitter 自身页面的相对 status path 可解析。常见分享参数 s/t 严格白名单剥离；不访问含凭据、自定义查询项、非真实 X 域、错误 post path 或隐藏脚本的链接。实际引用链仍由原已接 FxTwitter 按 post ID、作者与响应哈希校验。
- 区分链元数据直接链接的明确精确CA认领（原有严谨条件）与链元数据关联 profile 作者在其他已链接原帖中明确声明该 Mint（新状态）。后者要求同一 handle、作者ID、精确地址和已绑定哈希，仍不标为独立官方身份已核实，也不升格匿名链接、相似昵称、第三方宣传或回复祖先。UI 显示「关联账号明确声明（独立官方身份未核实）」。
- 现有生产保存的33份报告中11份已有原帖、6份只有已链接profile且未见同作者 post；本轮没有重新检索它们或伪造新的认领。上述增强扩大已读取内容中的可核线索，不是任意全网搜索；实际新正例仍需以后独立授权实测。合成原件覆盖纯文本、标准分享链接、恶意参数、相对链接限制、不同作者和错误身份等，未增加新源或付费API。

## F04/C08：钱包历史证据与价格时点

[81a80fd60](https://github.com/lxxlx2/ChatGPT_mission_record/commit/81a80fd604603b838ccfe0ea1ce05b3c66b6f1d3)
- 真实生产保存的3个钱包详情均有余额/历史证据，但两份确认有限范围首买/资金、一份未确定，三份都未得到完整生命周期覆盖。旧一份 PnL coverage state=COMPLETE 仅实际已读账户窗口完整，并未枚举所有关闭的非规范ATA；另一份21条未识别目标币变动，保持部分。库存报告没有可用的未实现估值mark可供真实时差对照。
- 发现旧计算只检查报价晚于交易，却未对新鲜报价与余额捕获时间做5分钟上限。长时间深查可能把刚刷价格配数小时前的旧余额，形成貌似当前市值/参考未实现盈亏。修复：原币FIFO/已实现本身不变，未实现mark须目标Mint/对价绑定、观测时间超过交易且与余额时间差<=300秒（前后均约束），错时留空。测试覆盖300秒边界、301秒和更久、旧报价与晚余额；已实现及原币成本在这类报价失败下保留。
- coverage新增明确范围 OBSERVED_MINT_ACCOUNT_WINDOWS_AND_CANONICAL_ATA，lifetime_wallet_history_complete=false、closed_noncanonical_account_set=NOT_ENUMERATED；展示旧新报告均强调仅已读本币账户，关闭账户全集未证实，把「首次买入」改为已读账户内最早，避免局部完整冒充钱包终身。
- 后续真实关闭账户路径需单独实源：现有 Alchemy 官方[历史Owner+Mint指定槽位接口](https://www.alchemy.com/docs/chains/solana/solana-api-endpoints/get-token-accounts-by-owner-at-slot)按slot、pageKey查询当时全部账户，40 CU/请求。可以在已证明历史交易槽位找已关闭非ATA账户，逐一核对Mint/Owner并补该账户交易。它不是任意历史账户全集证明，因此不能通过稀疏抽样宣布终身完整。官方[钱包交易历史](https://www.alchemy.com/docs/chains/solana/solana-api-endpoints/get-transactions-for-address)100 CU/请求，只承诺地址、slot/time等过滤，未承诺本币Owner生命周期全集；不启用全钱包扫描。此轮没有调用新API，更未购买额度。

## 固定候选验证

叙事单独候选 `587b16260e11a602b6f0f115ccacb13a5b0122aa` 两组隔离Chrome及固定全套3800 Python、285 Node通过（1个独立浏览器用例未纳入离线阶段）；源码未改动。下一版合并候选 `deploy/frank-narrative-wallet-20261222` / `5bde11beae86d602614e71e7fb87c6236a19ed4f` 从当前已实装精确基线构建，275专项Python、188 Node通过。合并最终离线/Chrome结果追加。真实来源、独立证明、自然送达仍部分验收，未授权生产发布。

**合并最终固定候选** `5bde11beae86d602614e71e7fb87c6236a19ed4f`：3802 Python、285 Node通过，1个需浏览器用例另行处理，两个实际隔离Chrome组通过，source_intact=true。离线 gate PASS、整体PARTIAL。额外隔离Chrome回放真实本机3份钱包报告与6份链关联profile报告：2份已有coverage均显示闭户全集未证实、0份凭空升级认领、0页面错误、0外部/POST。未部署此候选。

### 19:59 ICT 用户批准发布及历史Owner/Mint指定槽试读

正式 Dashboard 从 `f4b5c5539` 切换至 [`5bde11beae86d602614e71e7fb87c6236a19ed4f`](https://github.com/lxxlx2/ChatGPT_mission_record/commit/5bde11beae86d602614e71e7fb87c6236a19ed4f)，23 DONE、2无活动锁历史RUNNING，0活跃；原记录和旧启动器保留。实际8766 LIVE，首页和app.js与固定源码一致；两类买入列表各30唯一键、刷新正常，Scanner保持 `0d6718259`、采集与模型CURRENT、raw_pending=0、source_drift=false、邮件LIVE。

一次已授权的只读历史接口试读 **成功**：按确认买入记录与已归档原交易确定此前未尽调Mint、Frank Owner及真实槽483939047，一次 `getTokenAccountsByOwnerAtSlot`（官方40CU/请求）0.977秒，响应指定槽一致、最终pageKey=null，1个账户、原始总余额272,069,478,479。原始交易中目标Owner和Mint的1个对应正余额账户与实际返回地址/余额1/1匹配，新增0账户。响应原始字节SHA-256 `0a1f2527ce6e1ae7ec76eba27097f06d13329e716a676a17c0ae428765fe`，保存权限受限独立证据。交易后余额不必等同于槽终态；本样本恰好一致，不能推出任意历史槽或终身全集。未发送第二次请求、未扫描全钱包、未下单、未发邮件、未导入生产记录。
