# C05 PumpSwap LP 供应核对

在已核实的交易池原始账户中读取 LP Mint 与池内计数。只有当 Mint 地址等于 PumpSwap 程序用此池派生的 LP 地址，才把它加入原有的 finalized 池账户批次。校验批次返回的池身份与 LP Mint、Mint 的 Token-2022 所有权与原始状态，报告绑定同一次响应和实际 slot。缺少 LP 账户或身份不符只影响 LP 项，不抹掉仍可验证的交易金库余额。独立持有人抽样不加地址。

页面分别显示池内计数、Mint 底层供应量和两者有符号差值。它们不是锁仓比例、销毁记录、价格或 LP 持有人证据。该汇总不能区分具体销毁交易和提款，后续须独立验证与此 Mint 绑定的交易指令、程序上下文或锁仓程序收据。

定向 Python 117 项、扩展 Node 281 项通过；统一验收入口的离线阶段通过 587 项 Python、228 项 Node，整体仍为 PARTIAL，发布仍为 NO_GO。另在隔离 Mac Chrome 用合成报告验证同槽显示与错槽拒绝，错槽时其他金库余额保持可见。PDA 重算匹配 Pump 官方文档中的公池示例。这不是新增真实 RPC 销毁或锁仓验收。

[PumpSwap 官方状态与提款文档](https://github.com/pump-fun/pump-public-docs/blob/main/docs/PUMP_SWAP_README.md) · [固定 IDL](https://api.github.com/repos/pump-fun/pump-public-docs/git/blobs/d907b16a91f035aeb3c3182bfa0972a91bf23a86)
