"""Independent no-notification controls on synthetic, query-only SQLite snapshots."""
import json
import sqlite3

import pytest

from mission_agent.hashing import digest
from mission_agent.signals.policy import POLICY_SHA256

WALLET = '1'*31+'2'
TARGET, OTHER = '1'*63+'2', '1'*63+'3'
SID = 'd'*64
MULTIPLE = 'FRANK_MULTIPLE_SIGNAL'
REFERENCE = dict(wallet=WALLET, person_id='frank', policy_sha256=POLICY_SHA256,
                 transactions=[dict(signature=TARGET, expected_signals=[])])


def insert_trade(db, sig, ids):
    body = dict(signature=sig, wallet=WALLET, person_id='frank', signal_ids=ids)
    db.execute("INSERT INTO signatures VALUES(?,?,?,?,?)",
               (WALLET, sig, 'frank', 'YES' if ids else 'NO', json.dumps(body)))


@pytest.fixture
def db():
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE signatures(wallet,signature,person_id,alert_state,body);
        CREATE TABLE signals(signal_id,person_id,signal_type,stage,content_hash,body);
        CREATE TABLE outbox(signal_id,channel,status);
        CREATE TABLE email_content(signal_id,subject,body);
        CREATE TABLE gmail_delivery(signal_id,message_type,delivery_mode,body);
        CREATE TABLE v1_evaluations(signature,person_id,body);
    """)
    insert_trade(conn,TARGET,[])
    yield conn
    conn.close()


def audit(db, ref=REFERENCE):
    from mission_agent.signals.negative_notifications import audit_notifications

    db.execute('PRAGMA query_only=ON')
    before = db.total_changes
    result = audit_notifications(db, ref)
    assert before == db.total_changes and db.execute('PRAGMA query_only').fetchone()[0]
    encoded = json.dumps(result)
    assert 'secret' not in encoded and SID not in encoded
    allowed = {tx['signature'] for tx in ref['transactions']}
    for sig in {TARGET,OTHER}-allowed:
        assert sig not in encoded
    return result


def signal(db, sig, person='frank', **overrides):
    body = dict(signal_id=SID, person_id='frank', triggering_signature=sig,
                latest_trade_signature=sig, signal_type=MULTIPLE, policy_hash=POLICY_SHA256,
                stage='SUSPECTED_CONVICTION')
    body.update(overrides)
    db.execute("INSERT INTO signals VALUES(?,?,?,?,?,?)",
               (SID,person,MULTIPLE,body['stage'],digest(body),json.dumps(body)))


def mail(db):
    db.execute("INSERT INTO outbox VALUES(?,'local','COMMAND_ACCEPTED')",(SID,))
    db.execute("INSERT INTO outbox VALUES(?,'gmail','SENT_VERIFIED')",(SID,))
    db.execute("INSERT INTO email_content VALUES(?,'secret','secret')",(SID,))
    db.execute("INSERT INTO gmail_delivery VALUES(?,?,'LIVE','secret')",(SID,MULTIPLE))


def test_clean_negative_window_excludes_valid_outside_delivery_and_explicit_test(db):
    insert_trade(db,OTHER,[SID])
    signal(db,OTHER)
    mail(db)
    db.execute("INSERT INTO gmail_delivery VALUES('test-001','TEST_GMAIL_DELIVERY','TEST','secret')")
    db.execute("INSERT INTO v1_evaluations VALUES(?,'frank',?)",
               (OTHER,json.dumps(dict(kind='HOURLY_29',signal_ids=[SID]))))
    report = audit(db)
    assert report['status']=='MATCHED_WITHIN_SUPPLIED_WINDOW' and not report['issues']
    assert report['counts']['MATCH']==1 and report['rows']==[dict(
        signature=TARGET,status='MATCH',signal_count=0,local_count=0,gmail_count=0,
        content_count=0,delivery_count=0,reasons=[])]


@pytest.mark.parametrize('table',['signatures','signals','outbox','email_content','gmail_delivery','v1_evaluations'])
def test_missing_evidence_table_is_not_proof_of_absence(db,table):
    db.execute('DROP TABLE '+table)
    result = audit(db)
    assert result['status']=='PARTIAL' and result['issues']
    assert result['rows'][0]['status']=='UNKNOWN'


@pytest.mark.parametrize('statement',[
    "INSERT INTO outbox VALUES(?,'local','PENDING')",
    "INSERT INTO outbox VALUES(?,'gmail','PENDING')",
    "INSERT INTO email_content VALUES(?,'secret','secret')",
    "INSERT INTO gmail_delivery VALUES(?,'FRANK_MULTIPLE_SIGNAL','LIVE','secret')",
    "INSERT INTO gmail_delivery VALUES(?,'TEST_GMAIL_DELIVERY','TEST','secret')",
])
def test_orphans_are_global_not_attributed_to_every_signature(db,statement):
    db.execute(statement,(SID,))
    result = audit(db)
    assert result['status']=='GAPS' and result['issues']
    assert result['rows'][0]['delivery_count']==0
    assert result['rows'][0]['gmail_count']==0


def test_reversed_link_signal_and_all_channels_found_even_for_wrong_person(db):
    signal(db,TARGET,person='incorrect')
    mail(db)
    result = audit(db)
    assert result['status']=='GAPS'
    row=result['rows'][0]
    assert row['status']=='CONFLICT' and row['reasons']
    assert row['local_count']==row['gmail_count']==row['signal_count']==1
    assert row['content_count']==row['delivery_count']==1


def test_conflicting_trigger_does_not_hide_in_scope_signature(db):
    signal(db,OTHER,latest_trade_signature=TARGET)
    result=audit(db)
    assert result['status']=='GAPS' and result['rows'][0]['status']=='CONFLICT'


@pytest.mark.parametrize(('ids','alert'),[([SID],'NO'),([], 'YES')])
def test_reverse_ledger_links_with_missing_parent(db,ids,alert):
    db.execute("UPDATE signatures SET body=?,alert_state=?",
               (json.dumps(dict(signal_ids=ids,signature=TARGET,wallet=WALLET,person_id='frank')),alert))
    report=audit(db)
    assert report['status']=='GAPS' and report['rows'][0]['status']=='CONFLICT'


def test_blocked_signal_counts_even_without_notify(db):
    signal(db,TARGET,delivery_forbidden=True)
    report=audit(db)
    assert report['status']=='GAPS' and report['rows'][0]['signal_count']==1


@pytest.mark.parametrize('table',['v1_evaluations','v1_superseded_evaluations'])
def test_archived_blocked_stage_not_lost_when_signal_id_was_later_reused(db,table):
    if table!='v1_evaluations':
        db.execute('CREATE TABLE '+table+'(signature,person_id,body)')
    insert_trade(db,OTHER,[SID])
    signal(db,OTHER)
    mail(db)
    old=dict(triggering_signature=TARGET,latest_trade_signature=TARGET,
             signal_id=SID,delivery_forbidden=True)
    saved=dict(kind='BUY_DELIVERY_BLOCKED',signal=dict(signal_id=SID, body=json.dumps(old)))
    db.execute("INSERT INTO "+table+" VALUES(?,'frank',?)",(TARGET,json.dumps(saved)))
    result=audit(db)
    assert result['status']=='GAPS'
    row=result['rows'][0]
    assert row['status']=='CONFLICT' and row['signal_count']==1
    assert row['gmail_count']==row['delivery_count']==0


def test_unbound_signal_prevents_absence_claim(db):
    db.execute("INSERT INTO signals VALUES(?,'frank',?,'secret','secret','{')",(SID,MULTIPLE))
    result=audit(db)
    assert result['status']!='MATCHED_WITHIN_SUPPLIED_WINDOW' and result['issues']


def test_malformed_or_missing_negative_expectation_cannot_pass(db):
    bad=dict(REFERENCE,transactions=[dict(signature=TARGET)])
    assert audit(db,bad)['status']!='MATCHED_WITHIN_SUPPLIED_WINDOW'


def test_multiple_negative_rows_keep_their_own_counts_in_reference_order(db):
    insert_trade(db,OTHER,[])
    signal(db,TARGET)
    ref=dict(REFERENCE,transactions=[dict(signature=s,expected_signals=[]) for s in [OTHER,TARGET]])
    result=audit(db,ref)
    assert [r['signature'] for r in result['rows']]==[OTHER,TARGET]
    assert [r['status'] for r in result['rows']]==['MATCH','CONFLICT']
    assert result['counts']['MATCH']==result['counts']['CONFLICT']==1


@pytest.mark.parametrize("kind", ["ACTIVE_TRADE", "HOURLY_29"])
def test_passive_signature_cannot_be_an_active_evaluation_even_without_alerts(db, kind):
    body = dict(kind=kind, signal_ids=[], stages=[])
    db.execute("INSERT INTO v1_evaluations VALUES(?,'frank',?)", (TARGET, json.dumps(body)))
    result = audit(db)
    assert result['status'] == 'GAPS'
    assert result['rows'][0]['status'] == 'CONFLICT'


@pytest.mark.parametrize("field", ["v1_evaluation", "v1_leg_evaluations"])
def test_nested_evaluation_cannot_hide_behind_empty_ledger_links(db, field):
    ev = dict(kind='ACTIVE_TRADE', signal_ids=[SID])
    body = dict(signal_ids=[], **{field: [ev] if field.endswith('s') else ev})
    db.execute("UPDATE signatures SET body=?", (json.dumps(body),))
    result = audit(db)
    assert result['status'] == 'GAPS'
    assert result['rows'][0]['status'] == 'CONFLICT'


def test_foreign_trigger_cannot_claim_passive_latest_buy_or_attach_its_mail(db):
    insert_trade(db, OTHER, [SID])
    signal(db, OTHER, latest_buy_signature=TARGET)
    mail(db)
    result = audit(db)
    assert result['status'] == 'GAPS'
    row = result['rows'][0]
    assert row['status'] == 'CONFLICT'
    assert row['signal_count'] == row['delivery_count'] == 0
