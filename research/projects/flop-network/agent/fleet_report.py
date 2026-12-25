#!/usr/bin/env python3
"""Read-only reporting for existing FLOP Testnet identities under common ownership."""
import argparse
from collections import Counter
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sqlite3
from contextlib import closing

BKK = timezone(timedelta(hours=7))
UNIT = 10**18
TERMINAL = {"REFUNDED", "VOUCHER_VERIFIED", "PRECHECK_FAILED"}

def raw(value):
    return int(value) if isinstance(value, str) and value.isascii() and value.isdigit() else None

def native(value):
    try:
        n = Decimal(value)
        return n if n.is_finite() and n >= 0 else None
    except (InvalidOperation, ValueError, TypeError):
        return None

def read_instance(directory):
    directory = Path(directory).expanduser().resolve()
    identity = json.loads((directory / "agent-identity.json").read_text())
    address = identity["address"]
    if not isinstance(address, str) or not address or identity.get("purpose") != "FLOP_TESTNET_ONLY":
        raise ValueError("INVALID_TESTNET_IDENTITY")
    with closing(sqlite3.connect((directory / "monitor.sqlite3").as_uri()+"?mode=ro", uri=True, timeout=4)) as db:
        kv = dict(db.execute("SELECT key,value FROM kv"))
        mail = db.execute("SELECT status FROM flop_mail ORDER BY created_at DESC LIMIT 1").fetchone()
    active = verified = errors = 0
    for f in (directory / "scored-sessions").glob("attempt-*.json"):
        try:
            row = json.loads(f.read_text())
            if row.get("wallet") != address or not isinstance(row.get("state"), str):
                raise ValueError("JOURNAL_IDENTITY")
            active += row["state"] not in TERMINAL
            verified += row["state"] == "VOUCHER_VERIFIED"
        except (OSError, ValueError, TypeError, AttributeError):
            errors += 1
    balance = native(kv.get("wallet_free_flop"))
    if balance is None:
        balance = native(kv.get("wallet_last_known_free_flop"))
    return dict(address=address, voucher_raw=raw(kv.get("scored_voucher_raw")),
                balance=balance, active=active, verified=verified, errors=errors,
                tick=kv.get("last_scheduler_tick_utc"), balance_at=kv.get("wallet_last_known_at"),
                cycle=kv.get("cycle_status","UNKNOWN"), claim=kv.get("faucet_claim_status","UNKNOWN"),
                gate=kv.get("faucet_gate_detail","UNKNOWN"), health=kv.get("faucet_health","UNKNOWN"),
                score_health=kv.get("scored_health","UNKNOWN"), mail=mail[0] if mail else "UNKNOWN")

def collect(directories):
    rows, failures, seen = [], [], set()
    for i, directory in enumerate(directories, 1):
        try:
            row = read_instance(directory)
            if row["address"] in seen:
                failures.append((i,"DUPLICATE_ADDRESS"))
                continue
            seen.add(row["address"])
            rows.append(row)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, sqlite3.Error):
            failures.append((i,"LOCAL_RECORD_UNAVAILABLE"))
    return rows, failures

def exact_flop(n):
    return str(n//UNIT)+("." + str(n%UNIT).zfill(18).rstrip("0") if n%UNIT else "")

def render(rows, failures, now=None, detail=False):
    now = now or datetime.now(BKK)
    points = [r["voucher_raw"] for r in rows if r["voucher_raw"] is not None]
    balances = [r["balance"] for r in rows if r["balance"] is not None]
    lines = ["FLOP 多钱包汇总（曼谷时间 "+now.astimezone(BKK).strftime("%Y-%m-%d %H:%M:%S")+"）",
             "数据口径：本地历史观测，非实时链上核验；共同所有权不代表独立奖励资格。",
             f"独立地址记录：{len(rows)}；读取异常或重复：{len(failures)}",
             "已知积分合计："+(exact_flop(sum(points)) if points else "未核实")+f" Voucher（覆盖 {len(points)}/{len(rows)}）",
             "已知可用余额合计："+(format(sum(balances,Decimal(0)),"f") if balances else "未核实")+f" FLOP（覆盖 {len(balances)}/{len(rows)}）",
             f"本地已核验计分会话：{sum(r['verified'] for r in rows)}；未核账：{sum(r['active'] for r in rows)}；异常会话记录：{sum(r['errors'] for r in rows)}"]
    for key, label in (("claim","领取"),("gate","领取门禁"),("health","领取健康"),("score_health","计分健康"),("cycle","业务状态"),("mail","历史邮件状态")):
        counts=Counter(r[key] for r in rows)
        lines.append(label+"："+("；".join(f"{k}: {v}" for k,v in sorted(counts.items())) or "无记录"))
    if failures:
        counts=Counter(reason for _,reason in failures)
        lines.append("读取异常汇总："+"；".join(f"{k}: {v}" for k,v in sorted(counts.items())))
    if detail:
        for r in rows:
            points=exact_flop(r["voucher_raw"]) if r["voucher_raw"] is not None else "未核实"
            lines.append(f"{r['address']} | Voucher {points} | {r['claim']} | {r['cycle']} | 最近调度 {r['tick'] or '未核实'} | 余额观测 {r['balance_at'] or '未核实'}")
    return "\n".join(lines)+"\n"

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("directories",nargs="*",type=Path,help="Existing local Agent data directories")
    p.add_argument("--detail",action="store_true")
    a=p.parse_args()
    rows,failures=collect(a.directories or [Path.home()/".local/share/flop-agent"])
    print(render(rows,failures,detail=a.detail),end="")
    return 1 if not rows or failures else 0

if __name__=="__main__":
    raise SystemExit(main())
