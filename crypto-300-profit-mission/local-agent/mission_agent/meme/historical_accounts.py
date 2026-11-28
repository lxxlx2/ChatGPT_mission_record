"""Transaction-bound historical token accounts, never lifetime owner claims.

Primary references: https://solana.com/docs/rpc/http/gettransaction
https://solana.com/docs/rpc/json-structures
https://solana.com/docs/tokens/basics/close-account
All inputs come from already requested finalized jsonParsed transactions.
"""
import hashlib
import json
from .holder_ranks import PROGRAMS,valid_pubkey

MAX_OBSERVATIONS=200
MAX_BALANCE_ROWS=512


class HistoricalAccountEvidenceError(ValueError):
    pass


def observe_token_accounts(tx,signature,mint,owner,decimals,*,expected_slot=None):
    def reject(code):raise HistoricalAccountEvidenceError(code)
    if not isinstance(tx,dict) or type(tx.get('slot')) is not int or tx['slot']<=0:
        reject('TRANSACTION_CONTEXT_UNAVAILABLE')
    if expected_slot is not None and (type(expected_slot) is not int or expected_slot!=tx['slot']):reject('TRANSACTION_SLOT_CONFLICT')
    meta=tx.get('meta');transaction=tx.get('transaction')
    if not isinstance(meta,dict) or 'err' not in meta or meta['err'] is not None:
        reject('TRANSACTION_SUCCESS_UNVERIFIED')
    if not isinstance(transaction,dict) or not isinstance(transaction.get('signatures'),list) or not transaction['signatures'] or transaction['signatures'][0]!=signature:
        reject('TRANSACTION_IDENTITY_MISMATCH')
    message=transaction.get('message')
    if not isinstance(message,dict) or not isinstance(message.get('accountKeys'),list):reject('ACCOUNT_KEYS_UNAVAILABLE')
    keys=message['accountKeys']
    if message.get('addressTableLookups') and any(not isinstance(k,dict) for k in keys):reject('LOOKUP_KEYS_UNRESOLVED')
    names=[k.get('pubkey') if isinstance(k,dict) else k for k in keys]
    if not names or any(not valid_pubkey(k) for k in names) or len(set(names))!=len(names):reject('ACCOUNT_KEYS_INVALID')
    phases={}
    for phase,field in [('pre','preTokenBalances'),('post','postTokenBalances')]:
        rows=meta.get(field)
        if not isinstance(rows,list):reject('TOKEN_BALANCES_UNAVAILABLE')
        if len(rows)>MAX_BALANCE_ROWS:reject('TOKEN_BALANCE_ROW_LIMIT')
        parsed={}
        for row in rows:
            if not isinstance(row,dict):reject('TOKEN_BALANCE_ROW_INVALID')
            index=row.get('accountIndex')
            if type(index) is not int or not 0<=index<len(names) or index in parsed:reject('TOKEN_BALANCE_INDEX_INVALID')
            if not valid_pubkey(row.get('owner')) or not valid_pubkey(row.get('mint')):reject('TOKEN_BALANCE_IDENTITY_UNAVAILABLE')
            if row.get('programId') is not None and row['programId'] not in PROGRAMS:reject('TOKEN_BALANCE_PROGRAM_INVALID')
            amount=row.get('uiTokenAmount')
            raw=amount.get('amount') if isinstance(amount,dict) else None
            if not isinstance(raw,str) or not 1<=len(raw)<=20 or not raw.isascii() or not raw.isdigit() or int(raw)>2**64-1:reject('TOKEN_BALANCE_AMOUNT_INVALID')
            if type(amount.get('decimals')) is not int or not 0<=amount['decimals']<=255:reject('TOKEN_BALANCE_DECIMALS_INVALID')
            if row['mint']==mint and amount['decimals']!=decimals:reject('TOKEN_BALANCE_DECIMALS_INVALID')
            parsed[index]=row
        phases[phase]=parsed
    instructions=message.get('instructions') or []
    if not isinstance(instructions,list):reject('TRANSACTION_INSTRUCTIONS_INVALID')
    instructions=list(instructions)
    inner=meta.get('innerInstructions') or []
    if not isinstance(inner,list):reject('TRANSACTION_INSTRUCTIONS_INVALID')
    for group in inner:
        if not isinstance(group,dict) or not isinstance(group.get('instructions'),list):reject('TRANSACTION_INSTRUCTIONS_INVALID')
        instructions.extend(group['instructions'])
    closed={}
    for ix in instructions:
        if not isinstance(ix,dict) or ix.get('programId') not in PROGRAMS:continue
        parsed=ix.get('parsed')
        if not isinstance(parsed,dict) or parsed.get('type')!='closeAccount':continue
        info=parsed.get('info')
        if isinstance(info,dict) and valid_pubkey(info.get('account')):closed.setdefault(info['account'],set()).add(ix['programId'])
    digest=hashlib.sha256(json.dumps(tx,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    when=tx.get('blockTime')
    when=when if type(when) is int and when>0 else None
    out=[]
    for phase in ('pre','post'):
        for index,row in phases[phase].items():
            if row['owner']!=owner or row['mint']!=mint:continue
            before=meta.get('preBalances');after=meta.get('postBalances')
            closure=(phase=='pre' and names[index] in closed and (row.get('programId') is None or row['programId'] in closed[names[index]]) and index not in phases['post']
                     and isinstance(before,list) and isinstance(after,list) and len(before)==len(names)==len(after)
                     and type(before[index]) is int and before[index]>0
                     and type(after[index]) is int and after[index]==0)
            out.append({'account':names[index],'owner':owner,'mint':mint,
                        'raw':row['uiTokenAmount']['amount'],'decimals':decimals,
                        'balance_phase':phase,'signature':signature,'slot':tx['slot'],'block_time':when,
                        'closure_at_transaction_end':'CONFIRMED_CLOSED_AT_TRANSACTION_END' if closure else 'NOT_PROVEN',
                        'response_sha256':digest})
    return out


ASSOCIATED_TOKEN_PROGRAM='ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL'


def canonical_token_account(owner, mint, program):
    """One deterministic lookup address, not proof the account exists or existed."""
    from .holder_ranks import b58decode32, find_program_address
    if not isinstance(program,str) or program not in PROGRAMS or not valid_pubkey(owner) or not valid_pubkey(mint):
        return None
    return find_program_address([b58decode32(owner),b58decode32(program),b58decode32(mint)],
                                ASSOCIATED_TOKEN_PROGRAM)[0]


def bind_seeded_ata_transaction(tx, signature, expected_slot, owner, mint, program, address, decimals):
    """Scope balance validation to the exact candidate index in a finalized original."""
    def reject(code):raise HistoricalAccountEvidenceError(code)
    if (not isinstance(tx,dict) or type(expected_slot) is not int or expected_slot<=0
            or type(tx.get('slot')) is not int or tx['slot']!=expected_slot):
        reject('ATA_TRANSACTION_SLOT_UNVERIFIED')
    meta,transaction=tx.get('meta'),tx.get('transaction')
    if not isinstance(meta,dict) or 'err' not in meta or meta['err'] is not None:
        reject('ATA_TRANSACTION_SUCCESS_UNVERIFIED')
    if (not isinstance(transaction,dict) or not isinstance(transaction.get('signatures'),list)
            or not transaction['signatures'] or transaction['signatures'][0]!=signature):
        reject('ATA_TRANSACTION_IDENTITY_MISMATCH')
    message=transaction.get('message')
    keys=message.get('accountKeys') if isinstance(message,dict) else None
    if not isinstance(keys,list) or not keys or len(keys)>256 or (message.get('addressTableLookups')
            and any(not isinstance(key,dict) for key in keys)):
        reject('ATA_ACCOUNT_KEYS_UNVERIFIED')
    names=[key.get('pubkey') if isinstance(key,dict) else key for key in keys]
    if not all(valid_pubkey(key) for key in names) or len(names)!=len(set(names)) or address not in names:
        reject('ATA_ACCOUNT_KEYS_UNVERIFIED')
    index=names.index(address)
    target={}
    other_gaps=0
    for phase,field in [('pre','preTokenBalances'),('post','postTokenBalances')]:
        rows=meta.get(field)
        if not isinstance(rows,list) or len(rows)>MAX_BALANCE_ROWS:reject('ATA_BALANCE_ROWS_UNVERIFIED')
        seen=set()
        for row in rows:
            i=row.get('accountIndex') if isinstance(row,dict) else None
            if type(i) is not int or not 0<=i<len(names) or i in seen:reject('ATA_BALANCE_INDEX_UNVERIFIED')
            seen.add(i)
            if i!=index:
                if not valid_pubkey(row.get('owner')) or not isinstance(row.get('programId'),str) or row['programId'] not in PROGRAMS:
                    other_gaps+=1
                continue
            if (row.get('owner'),row.get('mint'),row.get('programId'))!=(owner,mint,program):
                reject('ATA_BALANCE_IDENTITY_UNVERIFIED')
            amount=row.get('uiTokenAmount')
            raw=amount.get('amount') if isinstance(amount,dict) else None
            if (not isinstance(raw,str) or not 1<=len(raw)<=20 or not raw.isascii() or not raw.isdigit()
                    or int(raw)>=2**64 or type(amount.get('decimals')) is not int or amount['decimals']!=decimals):
                reject('ATA_BALANCE_AMOUNT_UNVERIFIED')
            target[phase]=int(raw)
    if not target:reject('ATA_NO_TARGET_BALANCE')
    before=target.get('pre')
    if before is None:
        lamports=meta.get('preBalances')
        if isinstance(lamports,list) and len(lamports)==len(names) and type(lamports[index]) is int and lamports[index]==0:
            before=0
    after=target.get('post')
    signer=any(isinstance(key,dict) and key.get('pubkey')==owner and key.get('signer') is True for key in keys)
    before_lamports,after_lamports=meta.get('preBalances'),meta.get('postBalances')
    closed=False
    if ('pre' in target and 'post' not in target and isinstance(before_lamports,list)
            and isinstance(after_lamports,list) and len(before_lamports)==len(after_lamports)==len(names)
            and type(before_lamports[index]) is int and before_lamports[index]>0
            and type(after_lamports[index]) is int and after_lamports[index]==0):
        outer,inner=message.get('instructions'),meta.get('innerInstructions')
        if isinstance(outer,list) and (inner is None or isinstance(inner,list)):
            groups=inner or []
            if all(isinstance(group,dict) and isinstance(group.get('instructions'),list) for group in groups):
                instructions=outer+[ix for group in groups for ix in group['instructions']]
                for ix in instructions:
                    parsed=ix.get('parsed') if isinstance(ix,dict) and ix.get('programId')==program else None
                    info=parsed.get('info') if isinstance(parsed,dict) and parsed.get('type')=='closeAccount' else None
                    if isinstance(info,dict) and info.get('account')==address:
                        closed=True
                        break
    return {'response_sha256':hashlib.sha256(json.dumps(tx,sort_keys=True,separators=(',',':')).encode()).hexdigest(),
            'positive_owner_delta':signer and before is not None and after is not None and after>before,
            'closed_at_transaction_end':closed,
            'unrelated_rows_with_optional_metadata_gaps':other_gaps}
