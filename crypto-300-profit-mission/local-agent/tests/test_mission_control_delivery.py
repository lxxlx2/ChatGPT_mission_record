import base64
import json
import subprocess

import pytest

from mission_agent.mission_control.db import ControlDB, utc
from mission_agent.mission_control.delivery import GmailDelivery, LocalDelivery, render
from mission_agent.signals.gmail import AmbiguousSend


class Provider:
    recipient = "owner@example.invalid"
    def __init__(self):
        self.messages = {}
        self.sent = []
        self.crash = False
        self.ambiguous = False
    def ready(self):
        return None
    def find_sent(self, wire_id, decision_id):
        return [mid for mid, msg in self.messages.items() if decision_id.encode() in base64.urlsafe_b64decode(msg["raw"] + "===")]
    def get(self, mid):
        return self.messages[mid]
    def send(self, raw):
        self.sent.append(raw)
        mid = "gmail-" + str(len(self.sent))
        self.messages[mid] = {
            "id": mid,
            "threadId": "thread-" + mid,
            "labelIds": ["SENT"],
            "raw": base64.urlsafe_b64encode(raw).decode(),
        }
        if self.crash:
            raise SystemExit("post-acceptance crash")
        if self.ambiguous:
            raise AmbiguousSend("provider accepted but response was ambiguous")
        return {"id": mid, "threadId": "thread-" + mid}


def event(db):
    payload = {
        "person_id":"frank", "mint":"Mint111111111111111", "episode_id":"ep1",
        "source_signal_id":"sig1", "source_signal_type":"FRANK_MULTIPLE_SIGNAL",
        "decision":"BUY", "created_at":utc(), "policy_id":"P1", "policy_hash":"hash1",
        "inputs":{"pattern":"MULTIPLE","position_state":"OPEN","buy_count":3,"sell_count":0,"latest_side":"BUY","latest_signature":"tx1"},
        "metrics":{"frank_latest_buy_price_usdc":"1","execution_price_usdc":"1.02","price_deviation_pct":"2","price_impact_pct":"0.5"},
        "reasons":["FRANK_MULTIPLE_ACTIVE"], "missing":[], "invalidation":["FRANK_SELL"],
    }
    row = db.record(payload, "P1", "hash1")["event"]
    return row


def age_retry(db, decision_id):
    db.db.execute("update gmail_delivery set last_attempt_at='2000-01-01T00:00:00+00:00' where decision_id=?", (decision_id,))


def test_review_mode_delivery_is_forbidden(tmp_path):
    db = ControlDB(tmp_path / "mission-control.sqlite")
    e = event(db)
    local = LocalDelivery(db, run=lambda *a,**k: pytest.fail("local delivery should not run"))
    local.enqueue(e, forbidden=True)
    GmailDelivery(db).enqueue(e, mode="DRY_RUN_AUDIT", forbidden=True)
    local.drain()
    GmailDelivery(db).drain(Provider())
    assert db.db.execute("select status from local_delivery").fetchone()[0] == "DRY_RUN_AUDIT"
    assert db.db.execute("select status from gmail_delivery").fetchone()[0] == "DRY_RUN_AUDIT"


def test_gmail_same_decision_id_sends_once_and_verifies_sent(tmp_path):
    db = ControlDB(tmp_path / "mission-control.sqlite")
    e = event(db)
    out = GmailDelivery(db)
    out.enqueue(e, mode="LIVE", forbidden=False)
    provider = Provider()
    out.drain(provider)
    out.drain(provider)
    assert len(provider.sent) == 1
    row = out.row(e["decision_id"])
    assert row["status"] == "SENT_VERIFIED"
    assert row["readback_verified"] == 1


def test_post_acceptance_crash_does_not_duplicate_email(tmp_path):
    db = ControlDB(tmp_path / "mission-control.sqlite")
    e = event(db)
    out = GmailDelivery(db)
    out.enqueue(e, mode="LIVE", forbidden=False)
    provider = Provider(); provider.crash = True
    with pytest.raises(SystemExit):
        out.drain(provider)
    assert len(provider.sent) == 1
    assert out.row(e["decision_id"])["status"] == "SENDING"
    provider.crash = False
    age_retry(db, e["decision_id"])
    out.drain(provider)
    assert len(provider.sent) == 1
    assert out.row(e["decision_id"])["status"] == "SENT_VERIFIED"


def test_ambiguous_send_is_never_automatically_resent(tmp_path):
    db = ControlDB(tmp_path / "mission-control.sqlite")
    e = event(db)
    out = GmailDelivery(db)
    out.enqueue(e, mode="LIVE", forbidden=False)
    provider = Provider(); provider.ambiguous = True
    out.drain(provider)
    assert len(provider.sent) == 1
    assert out.row(e["decision_id"])["status"] == "SENT_UNVERIFIED"
    provider.ambiguous = False
    out.drain(provider)
    assert len(provider.sent) == 1
    age_retry(db, e["decision_id"])
    out.drain(provider)
    assert len(provider.sent) == 1
    assert out.row(e["decision_id"])["status"] == "SENT_VERIFIED"


def test_sent_unverified_cannot_remain_ambiguous_forever(tmp_path):
    db = ControlDB(tmp_path / "mission-control.sqlite")
    e = event(db)
    out = GmailDelivery(db)
    out.enqueue(e, mode="LIVE", forbidden=False)
    db.db.execute(
        "update gmail_delivery set status='SENT_UNVERIFIED',created_at='2000-01-01T00:00:00+00:00',last_attempt_at='2000-01-01T00:00:00+00:00' where decision_id=?",
        (e["decision_id"],),
    )
    out.drain(None)
    row=out.row(e["decision_id"])
    assert row["status"]=="MANUAL_REVIEW"
    assert row["last_error"]=="GMAIL_SENT_OUTCOME_UNRESOLVED_TOO_LONG"
    assert db.db.execute("select status from decision_outbox where decision_id=? and channel='gmail'",(e["decision_id"],)).fetchone()[0]=="MANUAL_REVIEW"


def test_mission_control_notification_is_chinese_and_research_friendly(tmp_path):
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    rendered=render(e)
    assert "[Meme提醒] 可跟" in rendered["subject"]
    assert "结论：可跟" in rendered["body"]
    assert "CA（单独一行，便于长按复制）\nMint111111111111111\n" in rendered["body"]
    assert "Frank 买/卖次数" not in rendered["body"]
    assert "指定金额的参考报价（不代表实际成交）：1.02 USDC" in rendered["body"]
    assert "决策时间：" in rendered["body"]
    assert "Jupiter 报价观察时间：未记录（不可当作实时报价）" in rendered["body"]
    assert "报价为决策时历史快照" in rendered["body"]
    assert "原因：Frank 已观察到多次强加仓模型事件，是否可以跟随以本次结论为准" in rendered["body"]
    assert "Policy：" not in rendered["body"]


def test_email_title_prioritizes_decision_action_inventory_and_archives_signature(tmp_path):
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    body=json.loads(e["body"])
    body["decision"]="NO_BUY"
    body["inputs"]["latest_side"]="SELL"
    body["inputs"]["position_state"]="INVENTORY_UNDETERMINED"
    body["inputs"]["latest_signature"]="signed-example-tx-123"
    result=render({"body":body})
    assert result["subject"].startswith("[Meme提醒] 不跟 | Frank 最近卖出 | 仓位未确认 | ")
    assert "多次强加仓" not in result["subject"]
    assert result["body"].splitlines()[0].startswith("结论：不跟  |  最近已识别动作：卖出")
    assert "原因：" in result["body"].splitlines()[1]
    assert "历史观察模式：多次强加仓（历史模型记录）" in result["body"]
    assert "CA（单独一行，便于长按复制）\nMint111111111111111\n" in result["body"]
    assert result["body"].endswith("技术审计信息（非实时跟单依据）\n最近已识别交易哈希：\nsigned-example-tx-123")
    assert result["body"].index("Frank 最近一次买入支付（历史）") < result["body"].index("技术审计信息")
    db.close()


@pytest.mark.parametrize("side,state,expected_action,expected_state", [
    ("BUY","OPEN","Frank 最近买入","模型持仓待核"),
    ("SELL","CLOSED","Frank 最近卖出","模型已退出"),
    ("EXIT","CLOSED","Frank 最近退出","模型已退出"),
    ("SELL_POSITION_UNRESOLVED","INVENTORY_UNDETERMINED","Frank 最近卖出待确认","仓位未确认"),
    (None,None,"Frank 动作未核实","仓位未核实"),
])
def test_email_title_never_uses_historical_pattern_as_current_action(tmp_path,side,state,expected_action,expected_state):
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    body=json.loads(e["body"])
    body["inputs"]["latest_side"]=side
    body["inputs"]["position_state"]=state
    rendered=render({"body":body})
    subject=rendered["subject"]
    assert subject.startswith("[Meme提醒] 可跟 | "+expected_action+" | "+expected_state+" | ")
    assert "多次强加仓" not in subject
    assert "历史观察模式：多次强加仓（历史模型记录）" in rendered["body"]
    db.close()


def test_mission_control_email_mobile_readable_amounts_keep_full_ca(tmp_path):
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    body=json.loads(e["body"]) if isinstance(e["body"],str) else e["body"]
    mint="METAewgxyPbgwsseH8T16a39CQ5VyVxZi9zXiDPY18m"
    body["mint"]=mint
    body["inputs"]["latest_buy_original_quote_asset"]="EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    body["inputs"]["latest_buy_original_quote_quantity"]="40300.819981"
    body["inputs"]["latest_buy_amount_predicate"]="USDC_DIRECT_NUMERIC"
    body["metrics"]["frank_latest_buy_price_usdc"]="0.06281989977852861423955923621"
    body["metrics"]["price_impact_pct"]="0.123456789"
    rendered=render({"body":body})
    assert f"\n{mint}\n" in rendered["body"]
    assert "Frank 最近一次买入支付（历史）：40,300.82 USDC" in rendered["body"]
    assert "Frank 参考买价：0.063 USDC" in rendered["body"]
    assert "预计价格冲击：0.12%" in rendered["body"]
    assert "Decision ID：" not in rendered["body"]


def test_mission_control_email_tiny_prices_remain_nonzero(tmp_path):
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    body=json.loads(e["body"]) if isinstance(e["body"],str) else e["body"]
    body["metrics"]["frank_latest_buy_price_usdc"]="0.00000000123456789"
    assert "Frank 参考买价：0.0000000012 USDC" in render({"body":body})["body"]




def test_non_actionable_multiple_with_latest_sell_does_not_present_historical_payment_as_current(tmp_path):
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    body=json.loads(e["body"]) if isinstance(e["body"],str) else e["body"]
    body["decision"]="NO_BUY"
    body["inputs"]["position_state"]="INVENTORY_UNDETERMINED"
    body["inputs"]["latest_side"]="SELL"
    body["inputs"]["latest_buy_original_quote_asset"]="EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    body["inputs"]["latest_buy_original_quote_quantity"]="15000"
    body["inputs"]["latest_buy_amount_predicate"]="USDC_DIRECT_NUMERIC"
    content=render({"body":body})
    assert "[Meme提醒] 不跟 | Frank 最近卖出 | 仓位未确认 | " in content["subject"]
    assert "多次强加仓" not in content["subject"]
    assert "历史观察模式：多次强加仓（历史模型记录）" in content["body"]
    assert "结论：不跟" in content["body"]
    assert "Frank 最近已识别动作：卖出  |  Frank 模型仓位：仓位不明" in content["body"]
    assert "Frank 最近一次买入支付（历史）：15,000 USDC" in content["body"]
    assert "不代表当前持仓市值、持有金额或全部建仓成本" in content["body"]
    assert "最新已识别动作是卖出或退出" in content["body"]
    assert "当前跟单结论不支持立即买入" in content["body"]
    assert content["content_hash"]


def test_unknown_recent_buy_payment_is_not_backfilled_from_pattern(tmp_path):
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    body=json.loads(e["body"]) if isinstance(e["body"],str) else e["body"]
    body["inputs"]["latest_buy_original_quote_quantity"]=None
    body["inputs"]["latest_buy_quote_quantity"]=None
    text=render({"body":body})["body"]
    assert "Frank 最近一次买入支付（历史）：未确认（原始支付数据不足）" in text
    assert "15,000" not in text


@pytest.mark.parametrize("predicate,reason,quantity,expected", [
    ("UNDETERMINED","COMPOSITE_QUOTE_LEGS","10000","复合报价可能含其他资金腿"),
    ("UNDETERMINED","ROUTED_RESIDUAL_ASSETS","2500","多资产路线的最终目标成本不可核实"),
    (None,None,"7000","完整支付成本缺少验证"),
])
def test_composite_routed_and_legacy_amounts_never_claim_complete_payment(tmp_path,predicate,reason,quantity,expected):
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    body=json.loads(e["body"])
    data=body["inputs"]
    data["latest_buy_original_quote_asset"]="EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    data["latest_buy_original_quote_quantity"]=quantity
    data["latest_buy_amount_predicate"]=predicate
    data["latest_buy_amount_predicate_reason"]=reason
    rendered=render({"body":body})["body"]
    line=next(l for l in rendered.splitlines() if l.startswith("Frank 最近一次买入支付（历史）："))
    assert line.startswith("Frank 最近一次买入支付（历史）：未确认（已识别资金腿：")
    assert expected in line and "不代表完整支付" in line
    assert f"{int(quantity):,} USDC" in line
    db.close()


def test_desktop_new_queue_freezes_summary_across_renderer_change(monkeypatch,tmp_path):
    import mission_agent.mission_control.delivery as delivery
    from types import SimpleNamespace
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    dispatched=[]
    local=LocalDelivery(db,run=lambda args,**kw: (dispatched.append(args),SimpleNamespace(returncode=0))[1])
    monkeypatch.setattr(delivery.shutil,"which",lambda _: "/usr/local/bin/terminal-notifier")
    local.enqueue(e,forbidden=False)
    frozen=db.db.execute("SELECT * FROM local_delivery_presentation WHERE decision_id=?",(e["decision_id"],)).fetchone()
    assert frozen and "可跟" in frozen["title"]
    monkeypatch.setattr(delivery,"render",lambda _: pytest.fail("desktop notification rerendered"))
    local.drain()
    assert len(dispatched)==1
    assert dispatched[0][dispatched[0].index("-title")+1]==frozen["title"]
    assert dispatched[0][dispatched[0].index("-message")+1]==frozen["summary"]
    assert db.db.execute("SELECT status FROM local_delivery").fetchone()[0]=="COMMAND_ACCEPTED"
    db.close()


def test_desktop_legacy_pending_recovers_only_verified_frozen_gmail_body(monkeypatch,tmp_path):
    import mission_agent.mission_control.delivery as delivery
    from mission_agent.hashing import digest
    from types import SimpleNamespace
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    local=LocalDelivery(db)
    local.enqueue(e,forbidden=False)
    GmailDelivery(db).enqueue(e,mode="LIVE",forbidden=False)
    old_title="[Meme提醒] 可跟 | 多次强加仓 | Mint"
    old_body="结论：可跟  |  多次强加仓\n原因：Frank 当前处于多次强加仓模式\n旧文案其他内容"
    old_hash=digest({"subject":old_title,"body":old_body})
    db.db.execute("DELETE FROM local_delivery_presentation WHERE decision_id=?",(e["decision_id"],))
    db.db.execute("UPDATE local_delivery SET content_hash=? WHERE decision_id=?",(old_hash,e["decision_id"]))
    db.db.execute("UPDATE gmail_delivery SET subject=?,body=?,content_hash=? WHERE decision_id=?",
                  (old_title,old_body,old_hash,e["decision_id"]))
    seen=[]
    local.run=lambda args,**kw:(seen.append(args),SimpleNamespace(returncode=0))[1]
    monkeypatch.setattr(delivery.shutil,"which",lambda _: "/usr/local/bin/terminal-notifier")
    local.drain()
    assert len(seen)==1
    assert seen[0][seen[0].index("-title")+1]==old_title
    assert "多次强加仓模式" in seen[0][seen[0].index("-message")+1]
    assert "（历史模型记录）" not in seen[0][seen[0].index("-message")+1]
    row=db.db.execute("SELECT title,content_hash FROM local_delivery_presentation").fetchone()
    assert row["title"]==old_title and row["content_hash"]==old_hash
    db.close()


def test_desktop_legacy_pending_unverifiable_is_not_sent(monkeypatch,tmp_path):
    import mission_agent.mission_control.delivery as delivery
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    local=LocalDelivery(db,run=lambda *a,**kw: pytest.fail("unverifiable notification sent"))
    local.enqueue(e,forbidden=False)
    db.db.execute("DELETE FROM local_delivery_presentation WHERE decision_id=?",(e["decision_id"],))
    db.db.execute("UPDATE local_delivery SET content_hash='old-frozen-content' WHERE decision_id=?",(e["decision_id"],))
    local.drain()
    row=db.db.execute("SELECT status,last_error FROM local_delivery").fetchone()
    assert row["status"]=="MANUAL_REVIEW" and "UNVERIFIABLE" in row["last_error"]
    assert db.db.execute("SELECT status FROM decision_outbox WHERE channel='local'").fetchone()[0]=="MANUAL_REVIEW"
    db.close()

@pytest.mark.parametrize("delivery_status", ["PENDING", "CREDENTIAL_BLOCKED", "RETRYABLE_ERROR"])
def test_old_decision_is_never_sent_when_gmail_credentials_recover(tmp_path, delivery_status):
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    out=GmailDelivery(db)
    out.enqueue(e,mode="LIVE",forbidden=False)
    # The Gmail queue row was created recently, but its ORIGINAL decision
    # is already a day old. Queue age must not override decision age.
    db.db.execute("UPDATE decision_events SET created_at='2026-01-01T00:00:00+00:00' WHERE decision_id=?",(e["decision_id"],))
    db.db.execute("UPDATE gmail_delivery SET status=?,last_attempt_at='2026-01-01T00:00:00+00:00' WHERE decision_id=?",(delivery_status,e["decision_id"]))
    provider=Provider()
    out.drain(provider)
    assert provider.sent==[]
    row=out.row(e["decision_id"])
    assert row["status"]=="MANUAL_REVIEW"
    assert row["last_error"]=="GMAIL_DECISION_STALE_OR_TIME_UNVERIFIED_BEFORE_SEND"
    assert db.db.execute("SELECT status FROM decision_outbox WHERE decision_id=? AND channel='gmail'",(e["decision_id"],)).fetchone()[0]=="MANUAL_REVIEW"
    out.drain(provider)
    assert provider.sent==[]
    db.close()


@pytest.mark.parametrize("invalid_time", ["","invalid","2999-01-01T00:00:00+00:00","2026-01-01T00:00:00"])
def test_missing_invalid_future_or_naive_decision_timestamp_blocks_first_send(tmp_path,invalid_time):
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    out=GmailDelivery(db)
    out.enqueue(e,mode="LIVE",forbidden=False)
    db.db.execute("UPDATE decision_events SET created_at=? WHERE decision_id=?",(invalid_time,e["decision_id"]))
    provider=Provider()
    out.drain(provider)
    assert len(provider.sent)==0
    assert out.row(e["decision_id"])["status"]=="MANUAL_REVIEW"
    db.close()


def test_fresh_decision_sends_at_policy_age_boundary_but_not_after(monkeypatch,tmp_path):
    import mission_agent.mission_control.delivery as delivery
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    out=GmailDelivery(db,max_decision_age_seconds=600)
    out.enqueue(e,mode="LIVE",forbidden=False)
    monkeypatch.setattr(delivery,"_decision_age_seconds",lambda _:600)
    provider=Provider()
    out.drain(provider)
    assert len(provider.sent)==1
    assert out.row(e["decision_id"])["status"]=="SENT_VERIFIED"
    db.close()

    db2=ControlDB(tmp_path/"second.sqlite")
    e2=event(db2)
    out2=GmailDelivery(db2,max_decision_age_seconds=600)
    out2.enqueue(e2,mode="LIVE",forbidden=False)
    monkeypatch.setattr(delivery,"_decision_age_seconds",lambda _:600.0001)
    provider2=Provider()
    out2.drain(provider2)
    assert provider2.sent==[]
    assert out2.row(e2["decision_id"])["status"]=="MANUAL_REVIEW"
    db2.close()


def test_first_send_age_revalidated_after_slow_provider_ready(monkeypatch,tmp_path):
    import mission_agent.mission_control.delivery as delivery
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    out=GmailDelivery(db)
    out.enqueue(e,mode="LIVE",forbidden=False)
    times=iter([599,601])
    monkeypatch.setattr(delivery,"_decision_age_seconds",lambda _:next(times))
    provider=Provider()
    out.drain(provider)
    assert provider.sent==[]
    assert out.row(e["decision_id"])["status"]=="MANUAL_REVIEW"
    db.close()


def test_existing_uncertain_send_is_reconciled_after_decision_expired(tmp_path):
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    out=GmailDelivery(db)
    out.enqueue(e,mode="LIVE",forbidden=False)
    provider=Provider()
    out.drain(provider)
    assert len(provider.sent)==1
    db.db.execute("UPDATE decision_events SET created_at='2026-01-01T00:00:00+00:00' WHERE decision_id=?",(e["decision_id"],))
    db.db.execute("UPDATE gmail_delivery SET status='SENT_UNVERIFIED',last_attempt_at='2000-01-01T00:00:00+00:00' WHERE decision_id=?",(e["decision_id"],))
    out.drain(provider)
    assert len(provider.sent)==1
    assert out.row(e["decision_id"])["status"]=="SENT_VERIFIED"
    db.close()


def test_quote_timestamp_is_frozen_utc_and_original_message_identity(tmp_path):
    import datetime
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    body=json.loads(e["body"])
    body["created_at"]="2026-10-10T03:45:00+07:00"
    body["inputs"]["quote_observed_at"]=datetime.datetime(2026,10,9,20,44,58,tzinfo=datetime.timezone.utc).timestamp()
    quoted=render({"body":body})
    assert "决策时间：2026-10-09 20:45:00 UTC" in quoted["body"]
    assert "Jupiter 报价观察时间：2026-10-09 20:44:58 UTC" in quoted["body"]
    assert "当前可成交价" not in quoted["body"]
    assert "指定金额的参考报价（不代表实际成交）：1.02 USDC" in quoted["body"]
    for invalid in [float("nan"),float("inf"),-1,0,None,"nonsense"]:
        body["inputs"]["quote_observed_at"]=invalid
        assert "报价观察时间：未记录" in render({"body":body})["body"]
    db.close()



def test_local_mac_notification_still_includes_full_ca_after_quote_times(tmp_path,monkeypatch):
    import mission_agent.mission_control.delivery as delivery
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    calls=[]
    def fake_run(args,**kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args,0)
    monkeypatch.setattr(delivery.shutil,"which",lambda name:None)
    local=LocalDelivery(db,run=fake_run)
    local.enqueue(e,forbidden=False)
    local.drain()
    assert len(calls)==1
    assert "Mint111111111111111" in calls[0][-1]
    assert "决策时间：" in calls[0][-1]
    assert "结论：" in calls[0][-1]
    assert db.db.execute("SELECT status FROM local_delivery").fetchone()[0]=="COMMAND_ACCEPTED"
    db.close()



@pytest.mark.parametrize("local_status", ["PENDING", "RETRY_PENDING"])
def test_local_recovered_notification_does_not_popup_stale_decision(tmp_path, local_status):
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    calls=[]
    local=LocalDelivery(db,run=lambda *args,**kw:calls.append(args))
    local.enqueue(e,forbidden=False)
    db.db.execute("UPDATE decision_events SET created_at=? WHERE decision_id=?",
                  ("2026-01-01T00:00:00+00:00",e["decision_id"]))
    db.db.execute("UPDATE local_delivery SET status=? WHERE decision_id=?",
                  (local_status,e["decision_id"]))
    local.drain()
    assert calls==[]
    assert tuple(db.db.execute("SELECT status,last_error FROM local_delivery WHERE decision_id=?",
                               (e["decision_id"],)).fetchone())==(
                                   "MANUAL_REVIEW","LOCAL_DECISION_STALE_OR_TIME_UNVERIFIED_BEFORE_SEND"
                               )
    assert tuple(db.db.execute("SELECT status,attempts FROM decision_outbox WHERE decision_id=? AND channel='local'",
                               (e["decision_id"],)).fetchone())==("MANUAL_REVIEW",0)
    local.drain()
    assert calls==[]
    db.close()


@pytest.mark.parametrize("invalid_at", ["","broken","2026-01-01T00:00:00","2999-01-01T00:00:00+00:00"])
def test_local_decision_invalid_clock_never_displays_notification(tmp_path,invalid_at):
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    local=LocalDelivery(db,run=lambda *args,**kw:pytest.fail("must not dispatch"))
    local.enqueue(e,forbidden=False)
    db.db.execute("UPDATE decision_events SET created_at=? WHERE decision_id=?",(invalid_at,e["decision_id"]))
    local.drain()
    assert db.db.execute("SELECT status FROM local_delivery WHERE decision_id=?",
                         (e["decision_id"],)).fetchone()[0]=="MANUAL_REVIEW"
    db.close()


def test_local_notification_age_recheck_before_os_dispatch(monkeypatch,tmp_path):
    import mission_agent.mission_control.delivery as delivery
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    calls=[]
    local=LocalDelivery(db,run=lambda *args,**kw:calls.append(args),max_decision_age_seconds=600)
    local.enqueue(e,forbidden=False)
    age=iter([599,601])
    monkeypatch.setattr(delivery,"_decision_age_seconds",lambda _:next(age))
    monkeypatch.setattr(delivery.shutil,"which",lambda _:None)
    local.drain()
    assert calls==[]
    assert db.db.execute("SELECT status FROM decision_outbox WHERE channel='local'").fetchone()[0]=="MANUAL_REVIEW"
    db.close()


def test_local_notification_600_second_edge_sends_once(monkeypatch,tmp_path):
    import mission_agent.mission_control.delivery as delivery
    db=ControlDB(tmp_path/"mission-control.sqlite")
    e=event(db)
    calls=[]
    def fake_run(args,**kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args,0)
    local=LocalDelivery(db,run=fake_run,max_decision_age_seconds=600)
    local.enqueue(e,forbidden=False)
    monkeypatch.setattr(delivery,"_decision_age_seconds",lambda _:600)
    monkeypatch.setattr(delivery.shutil,"which",lambda _:None)
    local.drain()
    local.drain()
    assert len(calls)==1
    assert db.db.execute("SELECT status FROM local_delivery").fetchone()[0]=="COMMAND_ACCEPTED"
    db.close()


def test_local_and_gmail_use_same_policy_max_age_validation(tmp_path):
    db=ControlDB(tmp_path/"mission-control.sqlite")
    for value in [0,-2,600.0,"600",None,True]:
        with pytest.raises(ValueError):
            LocalDelivery(db,max_decision_age_seconds=value)
        with pytest.raises(ValueError):
            GmailDelivery(db,max_decision_age_seconds=value)
    assert LocalDelivery(db,max_decision_age_seconds=600).max_decision_age_seconds==600
    db.close()


def test_live_approval_expires_during_gmail_provider_readiness(tmp_path):
    db=ControlDB(tmp_path/"control.sqlite")
    e=event(db)
    gmail=GmailDelivery(db)
    gmail.enqueue(e,mode="LIVE",forbidden=False)
    provider=Provider()
    approved={"allowed":True}
    def slow_ready():
        approved["allowed"]=False
    provider.ready=slow_ready
    gmail.drain(provider,authorization_guard=lambda:approved["allowed"])
    assert provider.sent==[]
    assert gmail.row(e["decision_id"])["status"]=="MANUAL_REVIEW"
    assert db.db.execute("SELECT attempts FROM decision_outbox WHERE channel='gmail'").fetchone()[0]==0
    db.close()


def test_live_approval_expires_between_gmail_batch_rows(tmp_path):
    db=ControlDB(tmp_path/"control.sqlite")
    first=event(db)
    gmail=GmailDelivery(db)
    gmail.enqueue(first,mode="LIVE",forbidden=False)
    # Distinct frozen decision identity for second row with same source policy.
    payload=json.loads(first["body"])
    payload["mint"]="Mint222222222222222"
    payload["episode_id"]="ep2"
    payload["source_signal_id"]="sig2"
    second=db.record(payload,"P1","hash1")["event"]
    gmail.enqueue(second,mode="LIVE",forbidden=False)
    provider=Provider()
    approved={"allowed":True}
    real_send=provider.send
    def first_send(raw):
        result=real_send(raw)
        approved["allowed"]=False
        return result
    provider.send=first_send
    gmail.drain(provider,authorization_guard=lambda:approved["allowed"])
    assert len(provider.sent)==1
    assert db.db.execute("SELECT COUNT(*) FROM gmail_delivery WHERE status='MANUAL_REVIEW'").fetchone()[0]==1
    assert db.db.execute("SELECT COUNT(*) FROM gmail_delivery WHERE status='SENT_VERIFIED'").fetchone()[0]==1
    gmail.drain(provider,authorization_guard=lambda:approved["allowed"])
    assert len(provider.sent)==1
    db.close()


def test_live_approval_expires_during_local_presentation(monkeypatch,tmp_path):
    import mission_agent.mission_control.delivery as delivery
    db=ControlDB(tmp_path/"control.sqlite")
    e=event(db)
    dispatched=[]
    allowed={"value":True}
    local=LocalDelivery(db,run=lambda *a,**kw:dispatched.append(a))
    local.enqueue(e,forbidden=False)
    def slow_binary_lookup(_name):
        allowed["value"]=False
        return None
    monkeypatch.setattr(delivery.shutil,"which",slow_binary_lookup)
    local.drain(authorization_guard=lambda:allowed["value"])
    assert dispatched==[]
    assert db.db.execute("SELECT status FROM local_delivery").fetchone()[0]=="MANUAL_REVIEW"
    assert db.db.execute("SELECT attempts FROM decision_outbox WHERE channel='local'").fetchone()[0]==0
    db.close()


def test_live_approval_expires_between_local_batch_dispatches(tmp_path):
    db=ControlDB(tmp_path/"control.sqlite")
    first=event(db)
    payload=json.loads(first["body"])
    payload["mint"]="Mint222222222222222"
    payload["episode_id"]="ep2"
    payload["source_signal_id"]="sig2"
    second=db.record(payload,"P1","hash1")["event"]
    allowed={"value":True}
    emitted=[]
    def fake_run(args,**kwargs):
        emitted.append(args)
        allowed["value"]=False
        return subprocess.CompletedProcess(args,0,"","")
    local=LocalDelivery(db,run=fake_run)
    local.enqueue(first,forbidden=False)
    local.enqueue(second,forbidden=False)
    local.drain(authorization_guard=lambda:allowed["value"])
    assert len(emitted)==1
    assert db.db.execute("SELECT COUNT(*) FROM local_delivery WHERE status='MANUAL_REVIEW'").fetchone()[0]==1
    local.drain(authorization_guard=lambda:allowed["value"])
    assert len(emitted)==1
    db.close()


def test_live_resume_quarantines_fresh_old_policy_pending_without_sending(tmp_path):
    """TTL alone is insufficient when a release policy changes."""
    db = ControlDB(tmp_path / "control.sqlite")
    e = event(db)  # immutable event was authored by source policy hash1
    local_calls = []
    local = LocalDelivery(
        db, run=lambda *args, **kwargs: local_calls.append(args) or
        (_ for _ in ()).throw(AssertionError("OLD_LOCAL_MUST_NOT_SEND"))
    )
    gmail = GmailDelivery(db)
    local.enqueue(e, forbidden=False)
    gmail.enqueue(e, mode="LIVE", forbidden=False)
    provider = Provider()
    assert db.db.execute("SELECT count(*) FROM decision_outbox").fetchone()[0] == 2

    local.drain(active_policy_hash="different-live-policy-hash2")
    gmail.drain(provider, active_policy_hash="different-live-policy-hash2")
    assert local_calls == []
    assert provider.sent == []
    assert tuple(db.db.execute("SELECT status,attempts FROM decision_outbox WHERE channel='local'").fetchone()) == ("MANUAL_REVIEW",0)
    assert tuple(db.db.execute("SELECT status,attempts FROM decision_outbox WHERE channel='gmail'").fetchone()) == ("MANUAL_REVIEW",0)
    assert db.db.execute("SELECT count(*) FROM decision_events").fetchone()[0] == 1
    assert db.db.execute("SELECT policy_hash FROM decision_snapshots").fetchone()[0] == "hash1"

    # A second resume must not requeue or re-send the quarantined decision.
    local.drain(active_policy_hash="hash1")
    gmail.drain(provider, active_policy_hash="hash1")
    assert local_calls == [] and provider.sent == []
    db.close()


def test_live_resume_same_policy_still_delivers_fresh_event(tmp_path):
    db = ControlDB(tmp_path / "control.sqlite")
    e = event(db)
    calls=[]
    local = LocalDelivery(db, run=lambda *args, **kwargs: calls.append(args) or
                          subprocess.CompletedProcess([], 0, "", ""))
    gmail = GmailDelivery(db)
    local.enqueue(e, forbidden=False)
    gmail.enqueue(e, mode="LIVE", forbidden=False)
    provider = Provider()
    local.drain(active_policy_hash="hash1")
    gmail.drain(provider, active_policy_hash="hash1")
    assert len(calls) == 1
    assert len(provider.sent) == 1
    assert db.db.execute("SELECT status FROM local_delivery").fetchone()[0] == "COMMAND_ACCEPTED"
    assert db.db.execute("SELECT status FROM gmail_delivery").fetchone()[0] == "SENT_VERIFIED"
    db.close()


def test_policy_change_quarantines_ambiguous_gmail_without_losing_receipt(tmp_path):
    db = ControlDB(tmp_path / "control.sqlite")
    e = event(db)
    gmail = GmailDelivery(db)
    gmail.enqueue(e, mode="LIVE", forbidden=False)
    db.db.execute("UPDATE gmail_delivery SET status='SENT_UNVERIFIED',"
                  "gmail_message_id='old-unverified-id',attempt_count=1 "
                  "WHERE decision_id=?", (e["decision_id"],))
    provider = Provider()
    gmail.drain(provider, active_policy_hash="new-policy-hash")
    row = gmail.row(e["decision_id"])
    assert row["status"] == "MANUAL_REVIEW"
    assert row["gmail_message_id"] == "old-unverified-id"
    assert row["attempt_count"] == 1
    assert provider.sent == []
    assert db.db.execute("SELECT status FROM decision_outbox WHERE channel='gmail'").fetchone()[0] == "MANUAL_REVIEW"
    db.close()



def test_joint_policy_identity_and_signed_guard_denies_both_senders(tmp_path):
    """Expired approval is not an excuse to release a fresh old-policy event."""
    db=ControlDB(tmp_path/"control.sqlite")
    e=event(db)
    local_calls=[]
    local=LocalDelivery(db,run=lambda *a,**k:local_calls.append(a))
    gmail=GmailDelivery(db)
    local.enqueue(e,forbidden=False)
    gmail.enqueue(e,mode="LIVE",forbidden=False)
    provider=Provider()
    guard_calls=[]
    def approved():
        guard_calls.append(True)
        return True
    local.drain(active_policy_hash="new-policy",authorization_guard=approved)
    gmail.drain(provider,active_policy_hash="new-policy",authorization_guard=approved)
    assert not local_calls and not provider.sent
    assert not guard_calls  # source policy fails before any external auth/provider
    assert tuple(db.db.execute(
        "SELECT channel,status,attempts FROM decision_outbox ORDER BY channel"
    ).fetchall()[0]) in [
        ("gmail","MANUAL_REVIEW",0),("local","MANUAL_REVIEW",0)
    ]
    assert db.db.execute(
        "SELECT count(*) FROM decision_outbox WHERE status='MANUAL_REVIEW'"
    ).fetchone()[0]==2
    local.drain(active_policy_hash="hash1",authorization_guard=approved)
    gmail.drain(provider,active_policy_hash="hash1",authorization_guard=approved)
    assert not local_calls and not provider.sent
    db.close()


def test_joint_same_policy_valid_guard_still_delivers_both_channels(tmp_path):
    db=ControlDB(tmp_path/"control.sqlite")
    e=event(db)
    local_calls=[]
    local=LocalDelivery(
        db,run=lambda args,**kwargs:local_calls.append(args) or
        subprocess.CompletedProcess(args,0,"","")
    )
    gmail=GmailDelivery(db)
    local.enqueue(e,forbidden=False)
    gmail.enqueue(e,mode="LIVE",forbidden=False)
    provider=Provider()
    allowed=lambda:True
    local.drain(active_policy_hash="hash1",authorization_guard=allowed)
    gmail.drain(provider,active_policy_hash="hash1",authorization_guard=allowed)
    assert len(local_calls)==1 and len(provider.sent)==1
    assert gmail.row(e["decision_id"])["status"]=="SENT_VERIFIED"
    assert db.db.execute("SELECT status FROM local_delivery").fetchone()[0]=="COMMAND_ACCEPTED"
    db.close()


def test_joint_same_policy_expiry_after_ready_prevents_gmail_send(tmp_path):
    db=ControlDB(tmp_path/"control.sqlite")
    e=event(db)
    gmail=GmailDelivery(db)
    gmail.enqueue(e,mode="LIVE",forbidden=False)
    provider=Provider()
    permitted={"ok":True}
    provider.ready=lambda:permitted.update(ok=False)
    gmail.drain(provider,active_policy_hash="hash1",
                authorization_guard=lambda:permitted["ok"])
    assert not provider.sent
    assert gmail.row(e["decision_id"])["status"]=="MANUAL_REVIEW"
    assert db.db.execute("SELECT attempts FROM decision_outbox").fetchone()[0]==0
    db.close()


def test_joint_old_policy_uncertain_gmail_receipt_remains_unmodified(tmp_path):
    db=ControlDB(tmp_path/"control.sqlite")
    e=event(db)
    gmail=GmailDelivery(db)
    gmail.enqueue(e,mode="LIVE",forbidden=False)
    db.db.execute(
        "UPDATE gmail_delivery SET status='SENT_UNVERIFIED',"
        "gmail_message_id='frozen-id',attempt_count=2,receipt='frozen-receipt'"
    )
    provider=Provider()
    gmail.drain(provider,active_policy_hash="other-policy",
                authorization_guard=lambda:True)
    row=gmail.row(e["decision_id"])
    assert row["status"]=="MANUAL_REVIEW"
    assert row["gmail_message_id"]=="frozen-id"
    assert row["attempt_count"]==2
    assert row["receipt"]=="frozen-receipt"
    assert provider.sent==[]
    db.close()


def test_historical_equivalent_preserves_both_units_and_zero_impact(tmp_path):
    db = ControlDB(tmp_path / "mission-control.sqlite")
    body = json.loads(event(db)["body"])
    db.close()
    body["inputs"].update(
        latest_buy_original_quote_asset="SOL",
        latest_buy_original_quote_quantity="0.0000045987",
        latest_buy_quote_was_normalized=True,
        latest_buy_amount_predicate="SOL_EVENT_TIME_USDC_VERIFIED",
        latest_buy_usdc_equivalent="0.00091974",
    )
    body["inputs"].setdefault("quote", {})["price_impact_pct"] = "5.3"
    body["metrics"].update(price_impact_pct=0, price_deviation_pct="0.003515")
    message = render({"body": body})["body"]
    assert "0.0000046 SOL · 0.00092 USDC（事件时间换算）" in message
    assert "相对 Frank 买价：+0.0035%" in message
    assert "预计价格冲击：0%" in message
    assert "≈" not in message
