"""Independent V1 exclusion proof for a bounded, single-page finalized wallet window.

No ledger, classifier, model, notification or delivery lookup during derivation.
An unrecognised transaction rejects the negative cohort, never a default exclusion.
"""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import zlib

from ..hashing import digest
from ..mission_control.ata_backfill import ASSOCIATED, PROGRAMS
from .policy import POLICY_SHA256, load_policy
from .reconciliation import ReconciliationError, _base58_size, _object, _slot

MODE = 'FRANK_NONTRADE_V1'
SYSTEM = '11111111111111111111111111111111'
POLICY = Path(__file__).resolve().parents[2] / 'config/frank_local_signal_v1.json'


def _require(ok, code='UNSUPPORTED_RECEIPT'):
    if not ok:
        raise ReconciliationError('NEGATIVE_WINDOW_' + code)


def _hash(data):
    return sha256(data).hexdigest()


def _encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _page(ref, path):
    start, end = ref['start_slot'], ref['end_slot']
    raw = Path(path).read_bytes()
    _require(_hash(raw) == ref['capture_sha256'], 'CAPTURE_DRIFT')
    response = _object(raw)
    _require(response and response['jsonrpc']=='2.0' and 'error' not in response
             and type(response['id']) is int, 'RPC')
    rows = response['result']
    _require(isinstance(rows,list) and rows and rows[0]['slot'] > end and rows[-1]['slot'] < start,
             'WINDOW_NOT_BRACKETED')
    seen, selected, last = set(), {}, None
    for item in rows:
        sig, slot = item['signature'], item['slot']
        _require(_base58_size(sig,64) and sig not in seen and _slot(slot)
                 and (last is None or last >= slot), 'PAGE_ORDER_OR_IDENTITY')
        last = slot
        seen.add(sig)
        if start <= slot <= end:
            _require(item['confirmationStatus']=='finalized' and _slot(item['blockTime'])
                     and _slot(item['transactionIndex']), 'UNFINALIZED')
            selected[sig] = item
    _require(selected and len(selected)==len(ref['transactions'])
             and selected.keys()=={t['signature'] for t in ref['transactions']}, 'DENOMINATOR')
    return selected


def _quantity(value):
    _require(isinstance(value,str) and value.isascii() and value.isdecimal())
    return int(value)


def _holdings(wallet, keys, balances):
    owned = {}
    for cell in balances:
        index = cell['accountIndex']
        _require(_slot(index) and cell['owner'])
        key = keys[index]
        if cell['owner'] == wallet:
            units = cell['uiTokenAmount']
            _require(key not in owned and cell['programId'] in PROGRAMS and _slot(units['decimals']))
            owned[key] = (cell['mint'],cell['programId'],units['decimals'],_quantity(units['amount']))
    return owned


def _nontrade(tx, wallet):
    meta, msg = tx['meta'], tx['transaction']['message']
    accounts = msg['accountKeys']
    keys = [a['pubkey'] for a in accounts]
    pos = keys.index(wallet)
    _require(len(set(keys))==len(keys)==len(meta['preBalances'])==len(meta['postBalances'])
             and pos != 0 and accounts[0]['signer'] is True
             and all(a['signer'] is False for a in accounts[1:]), 'WALLET_AUTHORITY')
    before, after = (meta[k][pos] for k in ('preBalances','postBalances'))
    _require(_slot(before) and _slot(after) and after>=before, 'WALLET_DEBIT')
    pre, post = (_holdings(wallet,keys,meta[k]) for k in ('preTokenBalances','postTokenBalances'))
    for key, entry in pre.items():
        _require(key in post and entry[:3]==post[key][:3] and entry[3]<=post[key][3], 'TOKEN_DEBIT')
    if meta['err'] is not None:
        _require(before==after and pre==post and isinstance(meta['err'],(dict,str)) and meta['err'])
        return 'FAILED_TX','FAILED_TX'
    # An inbound balance alone is insufficient. Require matching system/token
    # instructions, including new-account ownership and inner instructions.
    outer = msg['instructions']
    groups = meta['innerInstructions']
    _require(isinstance(groups,list) and isinstance(outer,list) and outer)
    instructions = list(outer)
    seen = set()
    for group in groups:
        index = group['index']
        _require(_slot(index) and index<len(outer) and index not in seen)
        seen.add(index)
        instructions.extend(group['instructions'])
    opened, created, initialized = set(), set(), set()
    credited, action, sol = {}, None, 0
    for instruction in instructions:
        pid = instruction['programId']
        if pid not in (ASSOCIATED,SYSTEM,*PROGRAMS):
            continue
        parsed = instruction['parsed']
        kind, info = parsed['type'], parsed['info']
        _require(info.get('authority')!=wallet and info.get('multisigAuthority')!=wallet
                 and info.get('mintAuthority')!=wallet and wallet not in info.get('signers',[])
                 and info.get('source')!=wallet and info.get('source') not in post, 'AUTHORITY_OR_SPEND')
        if not any(v==wallet or (isinstance(v,str) and v in post) for v in info.values()):
            continue
        if pid==ASSOCIATED and kind in ('create','createIdempotent'):
            addr=info['account']
            _require(info['wallet']==wallet and info['source'] in keys and info['mint']==post[addr][0])
            opened.add(addr)
        elif pid==SYSTEM and kind=='createAccount':
            addr=info['newAccount']
            _require(info['owner']==post[addr][1] and info['source'] in keys)
            created.add(addr)
        elif pid==SYSTEM and kind=='transfer':
            _require(info['destination']==wallet and info['source'] in keys
                     and _slot(info['lamports']) and info['lamports']>0)
            sol+=info['lamports']
        elif pid in PROGRAMS and kind in ('initializeAccount3','initializeImmutableOwner'):
            addr=info['account']
            _require(post[addr][1]==pid)
            if kind=='initializeAccount3':
                _require(info['owner']==wallet and info['mint']==post[addr][0])
                initialized.add(addr)
        elif pid in PROGRAMS and kind in ('mintToChecked','transferChecked'):
            if kind=='mintToChecked':
                addr=info['account']
                _require(info['mintAuthority']==keys[0])
            else:
                addr=info['destination']
                _require(info['source'] in keys)
            amount=info['tokenAmount']
            _require(action is None and _slot(amount['decimals'])
                     and post[addr][:3]==(info['mint'],pid,amount['decimals']))
            credited[addr]=_quantity(amount['amount'])
            _require(credited[addr]>0)
            action='MINT_IN' if kind=='mintToChecked' else 'SPL_IN'
        else:
            _require(False, 'UNEXPLAINED_WALLET_INSTRUCTION')
    _require(opened==created==initialized==post.keys()-pre.keys(), 'INCOMPLETE_ACCOUNT_CREATION')
    changes={addr:row[3]-(pre[addr][3] if addr in pre else 0) for addr,row in post.items()}
    _require(credited=={addr:n for addr,n in changes.items() if n} and sol==after-before,
             'CREDIT_NOT_RECONCILED')
    if action:
        _require(not sol)
        return action,'PASSIVE_TRANSFER'
    if sol:
        _require(not opened)
        return 'SOL_IN','PASSIVE_TRANSFER'
    _require(opened and not any(changes.values()))
    return 'EMPTY_ATA','ATA_CREATE'


def verify_reference(ref, page, archive, *, ledger_hashes=None):
    """Recompute the independent per-signature pins before reading the SQLite snapshot."""
    try:
        policy=load_policy(POLICY)
        _require(ref.get('proof_mode')==MODE and ref['person_id']=='frank'
                 and ref['policy_sha256']==POLICY_SHA256 and policy['groups'][0]['name']=='ACTIVE_SWAP_PROOF'
                 and policy['delivery_target']=={'FRANK_MULTIPLE_SIGNAL':['LOCAL','STANDALONE_GMAIL'],
                     'FRANK_ACCUMULATION_SIGNAL':['LOCAL'],'gpt_required':False,'historical_delivery_allowed':False}, 'POLICY')
        original=_page(ref,page)
        root=Path(archive)
        _require(root.is_absolute() and root.resolve()==root, 'ARCHIVE_DIRECTORY')
        counts=Counter()
        for number,event in enumerate(ref['transactions'],1):
            sig=event['signature']
            row=original[sig]
            path=root/(sig+'.json.gz')
            _require(not path.is_symlink() and path.is_file(), 'NO_ORIGINAL')
            raw=gzip.decompress(path.read_bytes())
            tx=_object(raw)
            _require(tx and _hash(raw)==event['raw_sha256'] and tx['transaction']['signatures']==[sig]
                     and _slot(tx['blockTime']) and tx['blockTime']==row['blockTime']==event['block_time']
                     and _slot(tx['slot']) and tx['slot']==row['slot']==event['slot']
                     and _slot(tx['transactionIndex']) and tx['transactionIndex']==row['transactionIndex']
                     and _encoded(tx['meta']['err'])==_encoded(row['err']), 'RECEIPT_BINDING')
            kind,label=_nontrade(tx,ref['wallet'])
            # Both V1 stages require a proved active exchange. The hourly
            # evaluation, if any, is attributed to its last active trade.
            evidence=dict(index=number,signature_sha256=_hash(sig.encode()),raw_sha256=_hash(raw),
                          slot=row['slot'],block_time=row['blockTime'],reason=kind,
                          expected_classification=label,active_market_exchange=False,
                          expected_signals=[],expected_local=False,expected_email=False)
            _require(event['expected_local'] is False and event['expected_email'] is False
                     and event['expected_frank_buy'] is False and event['expected_signals']==[]
                     and event['classification']==label and event['proof_kind']==kind
                     and event['expectation_sha256']==_hash(_encoded(evidence)), 'EXPECTATION_CONFLICT')
            if ledger_hashes is not None:
                # The database hashes compact, sorted JSON. The independent
                # evidence above binds the original decompressed bytes as well.
                ledger_hashes[sig]=(_hash(_encoded(tx)),row['err'])
            counts[kind]+=1
        return dict(counts)
    except ReconciliationError:
        raise
    except (OSError, EOFError, KeyError, TypeError, ValueError, IndexError, RecursionError,
            OverflowError, AttributeError, zlib.error) as exc:
        raise ReconciliationError('NEGATIVE_WINDOW_INVALID_ORIGINAL') from exc


def _passive_evidence(body, ev):
    if not isinstance(ev, dict):
        return False
    facts = ev.get('classification_evidence')
    return (
        isinstance(facts, dict)
        and facts.get('wallet_authority') is False
        and ev.get('wallet_is_signer') is False
        and ev.get('wallet_is_fee_payer') is False
        and body.get('frank_is_signer') is False
        and body.get('frank_is_authority') is False
        and ev.get('evidence_sha256') == digest({k: v for k, v in ev.items() if k != 'evidence_sha256'})
    )


def compare(db, ref, result, receipts, breakdown):
    """Attach a checked interpretation. Keep the recorded label and reason intact."""
    from .negative_notifications import audit_notifications
    from .reconciliation import _state

    notification=audit_notifications(db,ref)
    details={r['signature']:r for r in notification['rows']}
    unknown=resolved=0
    for tx,row in zip(ref['transactions'],result['rows'],strict=True):
        sig=tx['signature']
        stages=row['stages']
        detail=details[sig]
        row['proof_kind']=tx['proof_kind']
        row['notification_audit']=detail
        if detail['status']!='MATCH' and stages['outbox']['status']=='NOT_EXPECTED':
            stages['outbox']=_state(detail['status'],'NOTIFICATION_AUDIT_NOT_CLEAN')
        key=ref['wallet'], sig
        if stages['detection']['status']=='MATCH':
            seen=db.execute('SELECT * FROM signature_detections WHERE wallet=? AND signature=?',key).fetchone()
            if ('block_time' not in seen.keys() or 'state' not in seen.keys()
                    or 'person_id' not in seen.keys() or seen['state']!='CLASSIFIED_DURABLE'):
                stages['detection']=_state('UNKNOWN','DETECTION_NOT_DURABLE')
            elif seen['block_time']!=tx['block_time']:
                stages['detection']=_state('CONFLICT','DETECTION_TIME_MISMATCH')
        if stages['indexed']['status']!='MATCH':
            continue
        source=db.execute('SELECT * FROM signatures WHERE wallet=? AND signature=?',key).fetchone()
        body=_object(source['body']) or {}
        label=body.get('classification')
        row['stored_classification']=label
        row['stored_classification_reason']=body.get('classification_reason')
        unknown+=label=='UNKNOWN_NEEDS_REVIEW'
        ev=body.get('evidence')
        receipt_hash,err=receipts[sig]
        if (not _passive_evidence(body, ev) or source['raw_hash']!=receipt_hash
                or ev.get('raw_transaction_sha256')!=receipt_hash or source['block_time']!=tx['block_time']
                or any(obj.get(k)!=source[k] for obj in (ev,body)
                       for k in ('wallet','signature','slot','block_time'))
                or 'tx_err' not in ev or _encoded(ev['tx_err'])!=_encoded(err)
                or body.get('trade') or body.get('trade_legs')
                or body.get('research_buy') or db.execute(
                    'SELECT 1 FROM trades WHERE wallet=? AND signature=? LIMIT 1',key).fetchone()):
            stages['classification']=_state('CONFLICT','ORIGINAL_OR_TRADE_EVIDENCE_CONFLICT')
        elif (label=='UNKNOWN_NEEDS_REVIEW' and tx['proof_kind']=='MINT_IN'
              and stages['classification']['reason']=='LOCAL_CLASSIFICATION_UNRESOLVED'
              and stages['detection']['status']=='MATCH'
              and row['buy_admission']['status']=='MATCHED_OUT'
              and row['buy_admission'].get('archive_exclusion')=='THIRD_PARTY_MINT_CREDIT'):
            stages['classification']=_state('MATCH','BOUND_THIRD_PARTY_MINT_CREDIT')
            resolved+=1
    result['negative_window']=dict(
        proof_mode=MODE, policy_sha256=POLICY_SHA256, original_count=len(receipts),
        recorded_unknown=unknown, archive_resolved=resolved, kinds=breakdown,
        notifications=notification['counts'], notification_issues=notification['issues'],
        notification_status=notification['status'], expected_signals=0,expected_emails=0,
        coverage='NONTRADE_TRIGGERS_ONLY')
    result['reference_provenance']='PINNED_FINALIZED_PAGE_AND_ORIGINALS'
    result['classification_provenance']='STORED_LABELS_AND_BOUND_ORIGINAL_REPLAY'
