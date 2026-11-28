# C05 Meteora DAMM v2 永久锁定流动性

Frank 用一次已有的 finalized 池账户读取，核对精确 Meteora DAMM v2 程序、账户类型和布局、当前报告的池地址及两枚 Mint，读取池状态记录的永久锁定流动性和总流动性字段。两个数只以原生整数单位显示，不作为币数、价格、金库可提比例、单仓位或费用权利。不会触发额外的金库请求，且不会把此证据当成储备或池与持有人同槽证据。与 PumpSwap 供应量对账分开，也不当成代币销毁。

固定官方测试原件中 layout 0 的字段可复现：流动性 143634367777540396383832646846、永久锁定 0。这是供应商测试原件，不是本轮实时链上池。合成大数正例、错程序所有者、错布局、错币对和错槽均在隔离环境验证。Mac Chrome 实际显示了大数且错槽隐藏此栏。统一离线阶段 596 项 Python、229 项 Node 通过，扩展 Node 282、定向 Python 126。未切换生产，仍为 PARTIAL / NO_GO。

[官方 v0.2.5 IDL](https://github.com/MeteoraAg/damm-v2-sdk/blob/eab5e8aaa951418db43abbac471d9762b2005f11/src/idl/cp_amm.json) · [固定测试账户](https://github.com/MeteoraAg/damm-v2/blob/8ea1d74d92ea843f0348d6875654ee7fbe765dc5/programs/cp-amm/src/tests/fixtures/pool_account.bin) · [固定永久锁仓指令](https://github.com/MeteoraAg/damm-v2/blob/8ea1d74d92ea843f0348d6875654ee7fbe765dc5/programs/cp-amm/src/instructions/ix_permanent_lock_position.rs)
