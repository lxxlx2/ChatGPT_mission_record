"""Atomic deterministic model state, signal ledger and delivery outbox; no GPT."""
import json
from decimal import Decimal
from ..db.connection import transaction
from ..hashing import digest
from .policy import BUY_DELIVERY_MAX_AGE_SECONDS,POLICY_SHA256,USDC
from .evaluator import evaluate,watch_eligible,establish_t0,watch_tick,known_usdc_event
from .store import quantity
from .buy_admission import admit_buy
from .classifier import transaction_market_trades

_CATEGORY_WAIT = "MEME_QUALIFICATION_PENDING"
_CATEGORY_UNPROVEN = ("MEME_QUALIFICATION_UNAVAILABLE", "MEME_QUALIFICATION_UNPROVEN")

class Engine:
    def __init__(self,ledger,policy,*,dry_run=True,rebuild_assets=None,delivery_gate=None,keyless_categories=None):
        if rebuild_assets is not None and not dry_run:
            raise ValueError("REBUILD_ADMISSION_DRY_RUN_ONLY")
        self.rebuild_assets = rebuild_assets
        self.delivery_gate = delivery_gate
        self.keyless_categories = keyless_categories if delivery_gate and not dry_run else None
        self.ledger,self.db,self.policy,self.dry_run=ledger,ledger.db,policy,dry_run
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS email_content(signal_id TEXT PRIMARY KEY,subject TEXT,body TEXT,content_hash TEXT);
        CREATE TABLE IF NOT EXISTS v1_meta(key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE IF NOT EXISTS v1_held(wallet TEXT,signature TEXT,PRIMARY KEY(wallet,signature));
        CREATE INDEX IF NOT EXISTS v1_late_by_signature ON signatures(wallet,signature)
            WHERE alert_reason='LATE_ACTIVE_TRADE_REVIEW';
        CREATE TABLE IF NOT EXISTS v1_recovered_late(wallet TEXT,signature TEXT,PRIMARY KEY(wallet,signature));
        CREATE TABLE IF NOT EXISTS v1_recovered_stages(signal_id TEXT PRIMARY KEY,trigger_signature TEXT);
        CREATE TABLE IF NOT EXISTS v1_superseded_evaluations(evaluation_id TEXT,person_id TEXT,mint TEXT,episode_id TEXT,at INTEGER,signature TEXT,body TEXT);
        CREATE TABLE IF NOT EXISTS v1_seen(wallet TEXT,signature TEXT,PRIMARY KEY(wallet,signature));
        CREATE TABLE IF NOT EXISTS v1_states(person_id TEXT,mint TEXT,body TEXT,PRIMARY KEY(person_id,mint));
        CREATE TABLE IF NOT EXISTS v1_episodes(episode_id TEXT PRIMARY KEY,person_id TEXT,mint TEXT);
        CREATE TABLE IF NOT EXISTS v1_evaluations(evaluation_id TEXT PRIMARY KEY,person_id TEXT,mint TEXT,episode_id TEXT,at INTEGER,signature TEXT,body TEXT);
        ''')
        old=self.db.execute("SELECT value FROM v1_meta WHERE key='policy_hash'").fetchone()
        if old and old[0]!=POLICY_SHA256:raise ValueError('MODEL_POLICY_HASH_DRIFT')
        self.db.execute("INSERT OR IGNORE INTO v1_meta VALUES('policy_hash',?)",(POLICY_SHA256,))
        self.db.execute("INSERT OR IGNORE INTO v1_meta VALUES('duplicates_suppressed','0')")
        # Compatibility recovery may only copy an already frozen delivery.
        # Missing historical content is not safe to reconstruct with today's template.
        has_delivery=self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gmail_delivery'").fetchone()
        for row in self.db.execute("SELECT s.signal_id FROM signals s LEFT JOIN email_content m USING(signal_id) WHERE s.signal_type='FRANK_MULTIPLE_SIGNAL' AND json_extract(s.body,'$.policy_id')='FRANK_LOCAL_SIGNAL_V1' AND COALESCE(json_extract(s.body,'$.delivery_forbidden'),0)=0 AND m.signal_id IS NULL").fetchall():
            frozen=self.db.execute('SELECT subject,body,content_hash FROM gmail_delivery WHERE signal_id=?',(row['signal_id'],)).fetchone() if has_delivery else None
            if frozen and digest({'subject':frozen['subject'],'body':frozen['body']})==frozen['content_hash']:
                self.db.execute('INSERT INTO email_content VALUES(?,?,?,?)',(row['signal_id'],frozen['subject'],frozen['body'],frozen['content_hash']))
            else:
                self.db.execute("UPDATE outbox SET status=CASE WHEN status='DRY_RUN_AUDIT' THEN status ELSE 'CREDENTIAL_BLOCKED' END,last_error=? WHERE signal_id=? AND channel='gmail'",('INVALID_FROZEN_EMAIL_CONTENT' if frozen else 'MISSING_FROZEN_EMAIL_CONTENT',row['signal_id']))
    def _state(self,person,mint):
        r=self.db.execute('SELECT body FROM v1_states WHERE person_id=? AND mint=?',(person,mint)).fetchone()
        return json.loads(r[0]) if r else None
    def _save(self,s):self.db.execute('INSERT OR REPLACE INTO v1_states VALUES(?,?,?)',(s['person_id'],s['mint'],json.dumps(s,sort_keys=True)))
    def _rebuild_admits(self,row,event,mint):
        return row["person_id"] == "frank" and admit_buy(
            event,self.rebuild_assets,wallet=row["wallet"],signature=row["signature"],
            slot=row["slot"],block_time=row["block_time"],raw_hash=row["raw_hash"],mint=mint)

    def _emit(self,s,at,stage,active_signature=None):
        if self.rebuild_assets is not None:
            trigger=s['events'][-1]
            if trigger['direction']!='BUY' or not trigger.get('rebuild_wallet'):
                return None
            row=self.db.execute("SELECT * FROM signatures WHERE wallet=? AND signature=?",
                                (trigger['rebuild_wallet'],trigger['signature'])).fetchone()
            if not row or not self._rebuild_admits(row,json.loads(row['body']),s['mint']):
                return None
        sid=digest({'policy_id':self.policy['policy_id'],'policy_hash':POLICY_SHA256,'person_id':s['person_id'],'mint':s['mint'],'episode_id':s['episode_id'],'signal_type':stage['signal_type'],'stage':stage['stage']})
        prior = self.db.execute("SELECT * FROM signals WHERE signal_id=?", (sid,)).fetchone()
        # A historical crossing consumed its stage in the reconstructed model.
        # Never turn it into a first notification on the following hourly tick.
        if not prior and self.db.execute(
                "SELECT 1 FROM v1_recovered_stages WHERE signal_id=?", (sid,)).fetchone():
            return None
        if prior and not self._can_admit_after_block(prior, s["events"], active_signature):
            self.db.execute("UPDATE v1_meta SET value=CAST(value AS INTEGER)+1 WHERE key='duplicates_suppressed'")
            return None
        buys=[e for e in s['events'] if e['direction']=='BUY'];latest=buys[-1]
        known_spent={};known_received={};observed_spent={};observed_received={};unknown_cost=[]
        def add(total,asset,value):
            total[asset]=str(Decimal(total.get(asset,'0'))+Decimal(value))
        def observed_quote(e):
            original=e.get('original_quote') or {}
            if e.get('quote_normalization') and original.get('quote_asset') and original.get('quote_quantity') is not None:
                return original['quote_asset'],str(original['quote_quantity'])
            return e.get('quote_asset'),str(e.get('quote_quantity'))
        for e in s['events']:
            asset,observed=observed_quote(e)
            observed_target=observed_spent if e['direction']=='BUY' else observed_received
            if asset and observed not in {None,'None'}:add(observed_target,asset,observed)
            known_target=known_spent if e['direction']=='BUY' else known_received
            if known_usdc_event(e):add(known_target,USDC,e['quote_quantity'])
            elif e['direction']=='BUY':
                unknown_cost.append({
                    'signature':e.get('signature'),'quote_asset':asset,'quote_quantity':observed,
                    'amount_predicate':e.get('amount_predicate'),
                    'amount_predicate_reason':e.get('amount_predicate_reason'),
                    'route_amount_semantics':e.get('route_amount_semantics'),
                })
        latest_observed_asset,latest_observed_quantity=observed_quote(latest)
        latest_cost_known=known_usdc_event(latest)
        position={
            'first_buy_at':buys[0]['at'],'last_buy_at':latest['at'],'buy_count':len(buys),
            'sell_count':sum(e['direction']=='SELL' for e in s['events']),
            'gross_token_bought':str(sum(int(e['token_amount_raw']) for e in buys)),
            'gross_token_sold':str(sum(int(e['token_amount_raw']) for e in s['events'] if e['direction']=='SELL')),
            'gross_quote_spent':known_spent,'gross_quote_received':known_received,
            'gross_quote_out_observed':observed_spent,'gross_quote_in_observed':observed_received,
            'quote_cost_unknown_contributions':unknown_cost,
            'current_token_position':s['current_raw'],
            'current_token_quantity':quantity(s['current_raw'],latest['token_decimals']) if s['current_raw'] is not None else None,
            'episode_id':s['episode_id'],'inventory_scope':'OBSERVED_ACTIVE_SEQUENCE',
            'lifetime_position':'LIFETIME_POSITION_UNKNOWN'
        }
        body={
            'policy_id':self.policy['policy_id'],'policy_hash':POLICY_SHA256,'signal_id':sid,
            'person_id':s['person_id'],'mint':s['mint'],'episode_id':s['episode_id'],
            'signal_type':stage['signal_type'],'stage':stage['stage'],'triggered_at':at,'first_trigger_at':at,
            'latest_trade_signature':s['events'][-1]['signature'],'triggering_signature':s['events'][-1]['signature'],
            'latest_buy_signature':latest['signature'],'latest_buy':quantity(latest['token_amount_raw'],latest['token_decimals']),
            'latest_quote_amount':latest['quote_quantity'],'quote_asset':latest['quote_asset'],
            'latest_quote_observed_asset':latest_observed_asset,'latest_quote_observed_amount':latest_observed_quantity,
            'latest_quote_cost_known':latest_cost_known,'latest_quote_amount_predicate':latest.get('amount_predicate'),
            'latest_quote_amount_reason':latest.get('amount_predicate_reason'),
            'position':position,'reason_codes':stage['reason_codes'],'usd':'unavailable',
            'delivery_mode':'DRY_RUN_AUDIT' if self.dry_run else 'LIVE'
        }
        fact, blocked = self.delivery_gate.assess(self.db, body) if self.delivery_gate and not self.dry_run else (None, None)
        if fact:
            body["verified_buy"] = fact
        if blocked:
            if (blocked in _CATEGORY_UNPROVEN and active_signature == body["triggering_signature"]
                    and latest["signature"] == active_signature and self.keyless_categories
                    and self.keyless_categories.notification_status(body) == "WAITING"
                    and self._category_wait_is_fresh(body)):
                blocked = _CATEGORY_WAIT
            if prior and blocked != _CATEGORY_WAIT and json.loads(prior["body"]).get("delivery_scope_reason") != _CATEGORY_WAIT:
                return None
            body.update(delivery_forbidden=True, delivery_scope_reason=blocked)
        if prior:
            # Preserve the exact blocked record before reusing the undelivered stage identity.
            archived = {"kind": "BUY_DELIVERY_BLOCKED", "signal": dict(prior)}
            archive_id = digest(archived)
            self.db.execute(
                "INSERT INTO v1_evaluations VALUES(?,?,?,?,?,?,?)",
                (archive_id, prior["person_id"], prior["mint"], prior["episode_id"],
                 int(prior["created_at"]), json.loads(prior["body"])["triggering_signature"],
                 json.dumps(archived, sort_keys=True)),
            )
            body["previous_blocked_signal_evaluation_id"] = archive_id
            self.db.execute(
                "UPDATE signals SET created_at=?,content_hash=?,body=? WHERE signal_id=?",
                (str(at), digest(body), json.dumps(body, sort_keys=True), sid),
            )
        else:
            encoded=json.dumps(body,sort_keys=True);content_hash=digest(body)
            self.db.execute('INSERT INTO signals VALUES(?,?,?,?,?,?,?,?,?)',(sid,s['person_id'],s['mint'],s['episode_id'],stage['signal_type'],stage['stage'],str(at),content_hash,encoded))
        if stage['signal_type']=='FRANK_ACCUMULATION_SIGNAL':s['accumulation_emitted']=True
        else:s['multiple_emitted']=True
        return None if blocked else self._enqueue(body)

    def _enqueue(self,body):
        sid,person=body['signal_id'],body['person_id']
        multiple=body['signal_type']=='FRANK_MULTIPLE_SIGNAL'
        for channel in (['local','gmail'] if multiple else ['local']):
            self.db.execute('INSERT INTO outbox(signal_id,channel,status) VALUES(?,?,?)',
                            (sid,channel,'DRY_RUN_AUDIT' if self.dry_run else 'PENDING'))
        row=self.db.execute('SELECT body FROM signatures WHERE signature=? AND person_id=?',(body['latest_trade_signature'],person)).fetchone()
        if row:
            audit=json.loads(row[0]);audit['signal_ids']=sorted(set(audit.get('signal_ids',[])+[sid]))
            self.db.execute("UPDATE signatures SET body=?,alert_state='YES',alert_reason='DETERMINISTIC_STAGE_UPGRADE' WHERE signature=? AND person_id=?",(json.dumps(audit,sort_keys=True),body['latest_trade_signature'],person))
        if multiple:
            from .email import content
            mail=content(body)
            self.db.execute('INSERT INTO email_content VALUES(?,?,?,?)',(sid,mail['subject'],mail['body'],mail['content_hash']))
        return sid

    def _category_wait_is_fresh(self, body):
        age = int(self.delivery_gate.clock()) - body["position"]["last_buy_at"]
        return 0 <= age <= BUY_DELIVERY_MAX_AGE_SECONDS[body["signal_type"]]

    def _resolve_category_waits(self):
        # Only newly recorded waits enter this path. Legacy blocks remain final.
        rows = self.db.execute(
            "SELECT body FROM signals WHERE person_id='frank' AND json_extract(body,'$.delivery_scope_reason')=?",
            (_CATEGORY_WAIT,),
        ).fetchall()
        for row in rows:
            body = json.loads(row["body"])
            if self.db.execute("SELECT 1 FROM v1_recovered_stages WHERE signal_id=? AND trigger_signature=?",
                               (body["signal_id"], body["triggering_signature"])).fetchone():
                # The old trigger has been superseded. A new buy may still
                # qualify independently via _can_admit_after_block.
                continue
            status = self.keyless_categories.notification_status(body)
            if not self._category_wait_is_fresh(body):
                blocked = "BUY_NOTIFICATION_EXPIRED"
            elif status == "WAITING":
                continue
            elif status in ("VERIFIED_MEME", "ALREADY_CLASSIFIED"):
                state = self._state(body["person_id"], body["mint"])
                if (not state or state["episode_id"] != body["episode_id"] or state["state"] != "OPEN"
                        or state["events"][-1]["signature"] != body["triggering_signature"]):
                    blocked = "TRIGGER_IS_NOT_PROVEN_BUY"
                else:
                    del body["delivery_forbidden"]
                    fact, blocked = self.delivery_gate.assess(self.db, body)
                    if fact:
                        body["verified_buy"] = fact
            else:
                blocked = "MEME_QUALIFICATION_EXCLUDED" if status == "EXCLUDED" else "MEME_QUALIFICATION_UNPROVEN"
            if blocked:
                body.update(delivery_forbidden=True, delivery_scope_reason=blocked)
            else:
                del body["delivery_scope_reason"]
            self.db.execute("UPDATE signals SET body=?,content_hash=? WHERE signal_id=?",
                            (json.dumps(body,sort_keys=True), digest(body), body["signal_id"]))
            if not blocked:
                self._enqueue(body)

    def _can_admit_after_block(self, row, events, active_signature):
        """Only a newer active buy can reuse a stage that never entered delivery."""
        latest = events[-1]
        if self.dry_run or self.delivery_gate is None or active_signature != latest["signature"] or latest["direction"] != "BUY":
            return False
        prior = json.loads(row["body"])
        if prior.get("delivery_forbidden") is not True or prior.get("delivery_scope_reason") not in (
            "BUY_NOTIFICATION_EXPIRED", *_CATEGORY_UNPROVEN, _CATEGORY_WAIT,
        ):
            return False
        original = next((e for e in events if e["signature"] == prior.get("triggering_signature")), None)
        order = ("at", "slot", "signature")
        if original is None or tuple(latest[k] for k in order) <= tuple(original[k] for k in order):
            return False
        sid = row["signal_id"]
        if self.db.execute(
            "SELECT signal_id FROM outbox WHERE signal_id=? UNION ALL "
            "SELECT signal_id FROM email_content WHERE signal_id=? LIMIT 1", (sid, sid),
        ).fetchone():
            return False
        has_gmail = self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gmail_delivery'").fetchone()
        return not (has_gmail and self.db.execute("SELECT 1 FROM gmail_delivery WHERE signal_id=?", (sid,)).fetchone())

    def _evaluate(self,s,at,signature,kind):
        result=evaluate(s,at,self.policy);ids=[]
        for stage in result['stages']:
            sid=self._emit(s,at,stage,signature if kind == "ACTIVE_TRADE" else None)
            if sid:ids.append(sid)
        result.update(signal_ids=ids,kind=kind)
        eid=digest({'episode':s['episode_id'],'at':at,'signature':signature,'kind':kind})
        self.db.execute('INSERT OR IGNORE INTO v1_evaluations VALUES(?,?,?,?,?,?,?)',(eid,s['person_id'],s['mint'],s['episode_id'],at,signature,json.dumps(result,sort_keys=True)))
        return result
    def tick(self,at):
        old=self.db.execute("SELECT value FROM v1_meta WHERE key='last_time'").fetchone()
        last=int(old[0]) if old else at
        if at<last:return
        tick=watch_tick(last)+3600
        while tick<=at:
            with transaction(self.db):
                rows=self.db.execute('SELECT body FROM v1_states').fetchall()
                for r in rows:
                    s=json.loads(r[0])
                    if s['state']!='OPEN':continue
                    latest=s['events'][-1]['at']
                    # No active sequence with >3h of no fresh buy can newly qualify.
                    if tick-latest>self.policy['mapping']['FRANK_MULTIPLE_SIGNAL']['stale_after_seconds']:continue
                    self._evaluate(s,tick,s['events'][-1]['signature'],'HOURLY_29')
                    s['watch_at']=tick if watch_eligible(s,tick,self.policy) else None;self._save(s)
                self.db.execute("INSERT OR REPLACE INTO v1_meta VALUES('last_time',?)",(str(tick),))
            tick+=3600
        self.db.execute("INSERT OR REPLACE INTO v1_meta VALUES('last_time',?)",(str(at),))
    def process(self,row):
        if self.db.execute('SELECT 1 FROM v1_seen WHERE wallet=? AND signature=?',(row['wallet'],row['signature'])).fetchone():return None
        e=json.loads(row['body']);at=row['block_time']
        trades = transaction_market_trades(e) if e["classification"] == "ACTIVE_TRADE" else []
        if trades and self.rebuild_assets is not None:
            trades = [trade for trade in trades if trade["direction"] != "BUY"
                      or self._rebuild_admits(row, e, trade["mint"])]
            if not trades:
                with transaction(self.db):
                    self.db.execute('INSERT OR IGNORE INTO v1_seen VALUES(?,?)',(row['wallet'],row['signature']))
                return None
        if at is not None:self.tick(at)
        evaluations = []
        # Keep both balance mutations, but never evaluate a transient
        # position halfway through an atomic swap sequence for one mint.
        final_trade = {trade["mint"]: trade for trade in trades}
        with transaction(self.db):
            for t in trades if at is not None else ():
                evidence=e.get('evidence',{})
                if not e['frank_is_signer'] or evidence.get('tx_err') is not None or not all(evidence.get('classification_evidence',{}).get(k) for k in ['dex_program_interaction','swap_instruction_evidence','opposing_economic_flows']):raise ValueError('VERIFIED_ACTIVE_TRADE_REQUIRED')
                person,mint=row['person_id'],t['mint'];s=self._state(person,mint)
                if t['direction']=='BUY' and (s is None or s['state']!='OPEN'):
                    episode=digest({'policy':self.policy['policy_id'],'person':person,'mint':mint,'first_buy':row['signature']})
                    s={'person_id':person,'mint':mint,'episode_id':episode,'state':'OPEN','events':[],'current_raw':'0','peak_raw':'0','inventory_points':[],'t0':None,'t0_amount_status':'FAIL','hft':False,'accumulation_emitted':False,'multiple_emitted':False,'watch_at':None}
                    self.db.execute('INSERT OR IGNORE INTO v1_episodes VALUES(?,?,?)',(episode,person,mint))
                if s is not None:
                    amount_predicate=t.get('amount_predicate') or ('USDC_DIRECT_NUMERIC' if t['quote_asset']==USDC else 'UNDETERMINED')
                    if amount_predicate not in {'USDC_DIRECT_NUMERIC','SOL_EVENT_TIME_USDC_VERIFIED','UNDETERMINED'}:
                        raise ValueError('TRADE_AMOUNT_PREDICATE_INVALID')
                    event={'signature':row['signature'],'at':at,'slot':row['slot'],**t,'quote_quantity':quantity(t['quote_amount_raw'],t['quote_decimals']),'amount_predicate':amount_predicate}
                    if self.rebuild_assets is not None:event['rebuild_wallet']=row['wallet']
                    s['events'].append(event)
                    amount=int(t['token_amount_raw']);current=int(s['current_raw']) if s['current_raw'] is not None else None
                    if t['direction']=='BUY':
                        if current is not None:s['current_raw']=str(current+amount)
                    else:
                        if current is not None and amount<=current:s['current_raw']=str(current-amount)
                        else:s['current_raw']=None
                    if s['current_raw'] is None:s['state']='INVENTORY_UNDETERMINED'
                    elif int(s['current_raw'])==0:s['state']='CLOSED'
                    s['peak_raw']=str(max(int(s['peak_raw']),int(s['current_raw'] or '0')))
                    s['inventory_points'].append({'at':at,'raw':s['current_raw']})
                    m=self.policy['mapping']['FRANK_MULTIPLE_SIGNAL'];recent=[x for x in s['events'] if at-m['hft_window_seconds']<=x['at']<=at]
                    if len(recent)>=m['hft_swaps_min']:s['hft']=True
                    # A proven complete round trip inside the canonical approximate 20m reference.
                    if s['state']=='CLOSED' and at-s['events'][0]['at']<=m['rapid_roundtrip_reference_seconds']:s['hft']=True
                    if t['direction']=='BUY':establish_t0(s,self.policy)
                    if final_trade[mint] is not t:
                        self._save(s)
                        continue
                    clock=self.db.execute("SELECT value FROM v1_meta WHERE key='last_time'").fetchone()
                    evaluated_at=max(at,int(clock[0]) if clock else at)
                    result=self._evaluate(s,evaluated_at,row['signature'],'ACTIVE_TRADE');self._save(s)
                    evaluations.append((mint, result, event['amount_predicate']))
                else:
                    self.db.execute("UPDATE signatures SET alert_reason='V1_SELL_POSITION_HISTORY_UNDETERMINED' WHERE wallet=? AND signature=?",(row['wallet'],row['signature']))
            if evaluations:
                ids={sid for _, result, _ in evaluations for sid in result["signal_ids"]}
                body={**e,'signal_ids':sorted(set(e.get('signal_ids',[])) | ids)}
                if len(evaluations)==1 and not e.get("trade_legs"):
                    _, result, predicate = evaluations[0]
                    body.update(v1_evaluation=result, amount_predicate=predicate)
                    fallback = 'V1_PREDICATES:'+json.dumps(result['predicates'],sort_keys=True)
                else:
                    body['v1_leg_evaluations'] = {mint: result for mint, result, _ in evaluations}
                    fallback = 'V1_LEG_PREDICATES'
                self.db.execute('UPDATE signatures SET body=?,alert_state=?,alert_reason=? WHERE wallet=? AND signature=?',
                                (json.dumps(body,sort_keys=True),'YES' if body['signal_ids'] else 'NO',
                                 'DETERMINISTIC_STAGE_UPGRADE' if ids else fallback,row['wallet'],row['signature']))
            if trades and at is None:
                self.db.execute("UPDATE signatures SET alert_reason='V1_BLOCK_TIME_UNDETERMINED' WHERE wallet=? AND signature=?",
                                (row['wallet'],row['signature']))
            self.db.execute('INSERT INTO v1_seen VALUES(?,?)',(row['wallet'],row['signature']))
        return evaluations[-1][1] if evaluations else None
    def drain_guarded(self, *, until=None):
        """Scanner entrypoint. Keep historical/offline drain semantics separate."""
        from .model_recovery import drain_guarded
        return drain_guarded(self, until=until)

    def drain(self,*,until=None):
        rows=self.db.execute('SELECT s.* FROM signatures s LEFT JOIN v1_seen v USING(wallet,signature) WHERE v.signature IS NULL ORDER BY s.block_time,s.slot,s.signature').fetchall()
        for row in rows:self.process(row)
        if until is not None:self.tick(until)
        if self.keyless_categories:
            with transaction(self.db):
                self._resolve_category_waits()
        return len(rows)
    def summary(self):
        counts=dict(self.db.execute('SELECT signal_type,count(*) FROM signals GROUP BY signal_type'))
        return {'mode':'DRY_RUN_ONLY' if self.dry_run else 'LIVE','policy_id':self.policy['policy_id'],'policy_hash':POLICY_SHA256,'tokens_evaluated':self.db.execute("SELECT count(DISTINCT mint) FROM (SELECT json_extract(body,'$.trade.mint') AS mint FROM signatures WHERE json_extract(body,'$.classification')='ACTIVE_TRADE' UNION ALL SELECT json_extract(leg.value,'$.mint') FROM signatures,json_each(body,'$.trade_legs') leg WHERE json_extract(body,'$.classification')='ACTIVE_TRADE')").fetchone()[0],'episodes_evaluated':self.db.execute('SELECT count(*) FROM v1_episodes').fetchone()[0],'accumulation_trigger_count':counts.get('FRANK_ACCUMULATION_SIGNAL',0),'multiple_trigger_count':counts.get('FRANK_MULTIPLE_SIGNAL',0),'same_stage_duplicate_suppressed':int(self.db.execute("SELECT value FROM v1_meta WHERE key='duplicates_suppressed'").fetchone()[0]),'undetermined_predicate_evaluations':self.db.execute("SELECT count(*) FROM v1_evaluations WHERE body LIKE '%UNDETERMINED%'").fetchone()[0],'unknown_incomplete_blocked':self.db.execute("SELECT count(DISTINCT signature) FROM signatures WHERE json_extract(body,'$.classification')='UNKNOWN_NEEDS_REVIEW' OR alert_reason IN ('V1_SELL_POSITION_HISTORY_UNDETERMINED','V1_BLOCK_TIME_UNDETERMINED') OR signature IN (SELECT signature FROM v1_evaluations WHERE body LIKE '%UNDETERMINED%')").fetchone()[0]}
