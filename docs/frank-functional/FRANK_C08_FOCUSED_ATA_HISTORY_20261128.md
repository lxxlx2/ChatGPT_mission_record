# C08 钱包明细：默认代币账户（ATA）历史补查

针对已经绑定的钱包和 CA，即使当前快照没找到其默认账户，Frank 仍可用已核实的 Token Program 派生唯一的默认账户地址并补查。只在单钱包明细触发，最多两页、每页 25 个签名；不增加概览或全体持有人查询，不改当前余额、关联图或原“首次取得”的口径。

从实际签名和槽位绑定交易原件，只接受精确账户索引、Mint、Token Program 和当时 Owner 一致的目标余额行。无关余额行缺少可选字段不会单独否定目标行；报告保留缺口。可展示窗口内最早读到的主动买入候选，要求钱包签名、目标账户余额正增及已有主动买入分类同时成立，不将它写成终身首买。同槽有多笔不排列。确认关户需同一成功交易写有精确账户的关户指令，且从交易前有余额记录与租金余额到交易结束无目标余额记录和租金余额归零。日后可能重开，不推断当前状态。

隔离验收覆盖关闭后重开、加载地址、缺少目标程序或 Owner、无关字段缺失、被动转入、两页上限和错钱包前端保护。Mac Chrome 验证关闭与买入依据分别显示，且错钱包证据不显示。统一入口 633 项 Python 与 230 项 Node 通过，扩展 Node 283、历史定向 Python 66。本轮没有实际闭户/首买数据验收，也没枚举非 ATA 历史。PARTIAL / NO_GO，生产未切换。

[Solana 默认代币账户](https://solana.com/developers/docs/tokens/basics/create-token-account) · [签名查询](https://solana.com/developers/docs/rpc/http/getsignaturesforaddress) · [RPC 交易字段](https://solana.com/docs/rpc/json-structures#token-balances)
