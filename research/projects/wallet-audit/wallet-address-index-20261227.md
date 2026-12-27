# 钱包地址匿名索引与可回收权益审计 — 2026-12-27

**状态：BOUNDED_AUDIT / 部分链和登录型权益仍未核验。** 这是一次只读排查，不代表全链资产、空投资格或安全的完全保证。用户授权仅同步匿名索引及汇总结果。完整私密 CSV、真实地址、账户原名、地址映射/哈希、交易哈希、可识别的单钱包持仓及精确个人积分不进入公共仓库。未发起任何领取、出售、授权、转账或签名；不改变既有 TGE 白名单或监控频率。

## 匿名索引
原 CSV 含 11 组、211 条记录。11 条完整网络列标题，200 条短行缺少相应标题，仅按地址格式私下推断。去重识别 206 个 EVM 地址，14 个 Solana 格式地址，11 个校验通过的 TRON 地址；2 条记录无上述三类有效格式，部分其他地址需要进一步确认。编号仅为原表组序和行序，不是地址哈希；公开范围不含映射或单地址结果。

| 匿名索引区间 | 记录数 |
|---|---:|
| W01-A001 至 W04-A001（每组一条） | 4 |
| W05-A001 至 W05-A201 | 201 |
| W06-A001 至 W11-A001（每组一条） | 6 |
| 合计 | 211 |

## 只读审计结果（2026-12-27 ICT）
- Solana：14/14 地址的原生余额、SPL Token 和 Token-2022 账户核查，28/28 token-account 请求成功；2 个已初始化、余额为 0 且关闭权限匹配的账户存在退租金机会，合计 0.00407856 SOL（未扣手续费；未关闭）。其余非零账户包含不可转移/冻结/永久代理扩展，不按可售资产计价；压缩 NFT 没有完整覆盖。
- EVM：206/206 地址在 ETH、BNB、Base、Arbitrum、Optimism、Polygon、Avalanche、Linea、zkSync、Scroll、Worldchain、Unichain、Berachain 的原生余额记录 2678 项。ERC20 首轮两组共 4764 条，两个钱包的历史代币返回分页/截断，价格缺失、垃圾代币及未覆盖分页不按零余额处理。另有 22 条链的原生余额补扫，16 条链 206/206 成功，Fraxtal/Mode/Cronos 部分成功，Blast/Merlin/Fantom 未完成。已读取的明确有价原生资产多为碎额，非新到账权益。
- BTC、Litecoin、Dogecoin、XRP、NEAR、Cardano、Aptos：各 11 个已标明地址查询成功；仅 BTC 有小额原生余额，其余查询到的原生/资源余额为零。TRON 账户 10/11 成功，11/11 USDT 为零；TON 6/11 成功；BCH、SUI 查询未完成，其他小众链、额外代币、质押/PDA/合约权益不保证覆盖。
- EVM NFT：6 条主要链、206 地址，共 3593 条；索引器标注垃圾 3411 条、未标注 182 条（120 个集合，不等同真实可售）。可核验低额买价，部分地板价缺成交、已过时或疑似冒名；没有发现已核实的高价值可成交 NFT。一个经合约核实的 Uniswap v4 LP NFT 流动性为零，不把 NFT 地板价当作本金；累积手续费未完全核验。
- Relay：官方两处 ERC4626 金库，206×2=412/412 链上 balanceOf 均返回零。官方网页提款入口 2026-12-31 结束，合约提款仍可用（见[官方文档](https://docs.relay.link/references/protocol/vaults/guides/withdrawing)）。
- Polymarket：使用官方 Data API v2，206/206 原地址的 REDEEMABLE、MERGEABLE 各全部取得终页、均无记录；官方公开 profile 206/206 响应，其中 12 个匹配并派生 12 个独立代理钱包。12/12 代理钱包，两类状态各查询完成；57 条已结算记录估值和结算价格均为零，没有可合并仓位。12 个代理钱包的 pUSD、USDC.e、USDC 三份合约余额共 36/36 成功，只发现微量已存在 pUSD（非空投）。来源：[官方 Data API 迁移文档](https://docs.polymarket.com/migrate/data-api-v1-to-v2)、[公开 profile](https://docs.polymarket.com/api-reference/profiles/get-public-profile-by-wallet-address)、[合约登记](https://docs.polymarket.com/resources/contracts)。
- Merkl：206/206 地址 rewards/stats 完成；一处有极小额 mUSD，summary 有相应 Merkle proof；另发现 POINT 类型 Makina 积分，不是可兑现 MAK 或美元余额。金额和个人归属留在私密回复；没有发起 claim。来源：[官方用户奖励接口](https://developers.merkl.xyz/integrate-merkl/user-rewards)、[Makina incentives](https://makina.finance/incentives)。
- 近期领取窗口及已有投资：Jupiter Q3 ASR 官方页面开放，14 地址应用接口未能读通，不能判断资格；Ondo 官方活动入口可打开但个人权益不公开匹配；Reflect 恢复入口仍在，未证明个人资格。既有 TGE 每小时记录仍为持久主线，已处理或排除项目不重复提醒；其余活动需登录或核实历史链上权利，未确认账户级权益。

## 结论
明确可退租金为小额，另有极小额余额/奖励及低额 NFT 买价（成交未实测）；没有核实到值得立即操作的重大现金回收机会。未覆盖项目不可写作 NONE。未来若官方确认新的个人权益，仍按原任务规则审计；本次不扩张自动任务。