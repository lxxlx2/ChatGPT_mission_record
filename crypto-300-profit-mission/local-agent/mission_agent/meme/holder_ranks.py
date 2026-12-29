"""Bounded, mint-filtered finalized token account enumeration and Owner ranks.

Source contract: https://solana.com/docs/rpc/http/getprogramaccounts and
https://www.solana-program.com/docs/token. Alchemy may also supply a
same-slot positive-balance index. No signer or order flow.
"""
import hashlib
import json
from functools import lru_cache

LEGACY_TOKEN_PROGRAM='TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA'
TOKEN_2022_PROGRAM='TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb'
PROGRAMS={LEGACY_TOKEN_PROGRAM,TOKEN_2022_PROGRAM}
MAX_RESPONSE_BYTES=256*1024*1024
INDEXED_HOLDER_LIMIT=10_000
INDEXED_HOLDER_METHOD='getTokenHoldersAtSlot'
INDEXED_HOLDER_SOURCE='ALCHEMY_FINALIZED_GET_TOKEN_HOLDERS_AT_SLOT'
BINARY_SLICE={'offset':0,'length':166}
ALPHABET='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
ORDINARY_ROLES={'ORDINARY','EOA','DEV','CREATOR','TREASURY'}
DEFAULT_SPECIAL={'LP','AMM_POOL','PROTOCOL_VAULT','ESCROW','VESTING','LOCK','BURN','SELF_OWNED_TOKEN_ACCOUNT','CEX','BRIDGE','ROUTER','PUBLIC_INFRA','PUBLIC_PROGRAM','MARKET_MAKER'}

class HolderRankSourceError(ValueError):
    pass


def holder_percent(raw, supply, min_places=4):
    """Decimal percentage from integer units. 48 places separate u64 ratios
    even near a display rounding boundary. Keep four places for old readers."""
    if supply <= 0:
        return 'UNRESOLVED'
    scaled = raw * 100 * 10**48 // supply
    integer, fraction = divmod(scaled, 10**48)
    digits = str(fraction).zfill(48).rstrip('0').ljust(min_places, '0')
    return f'{integer}.{digits}'


def valid_pubkey(value):
    if not isinstance(value,str) or not 32<=len(value)<=44:return False
    n=0
    for ch in value:
        if ch not in ALPHABET:return False
        n=n*58+ALPHABET.index(ch)
    zeroes=len(value)-len(value.lstrip('1'))
    return zeroes+(n.bit_length()+7)//8==32


def valid_indexed_holder_query(params):
    return (isinstance(params,dict) and {'mint','slot','limit','sortBy'} <= params.keys() <= {'mint','slot','limit','sortBy','pageKey'}
            and ('pageKey' not in params or _valid_cursor(params['pageKey']))
            and valid_pubkey(params['mint']) and _slot(params['slot'])
            and type(params['limit']) is int and params['limit']==INDEXED_HOLDER_LIMIT
            and params['sortBy']=='balance_desc')


def valid_enumeration_query(params):
    if not isinstance(params,list) or len(params)!=2 or not isinstance(params[0],str) or params[0] not in PROGRAMS:return False
    cfg=params[1]
    if not isinstance(cfg,dict) or set(cfg)-{'encoding','commitment','withContext','filters','minContextSlot','dataSlice'}:return False
    if cfg.get('encoding')=='base64':
        if cfg.get('dataSlice')!=BINARY_SLICE:return False
    elif cfg.get('encoding')!='jsonParsed' or 'dataSlice' in cfg:return False
    if cfg.get('commitment')!='finalized' or cfg.get('withContext') is not True:return False
    filters=cfg.get('filters')
    if not isinstance(filters,list):return False
    expected_size=[{'dataSize':165}] if params[0]==LEGACY_TOKEN_PROGRAM else []
    if len(filters)!=len(expected_size)+1 or filters[:-1]!=expected_size:return False
    rule=filters[-1]
    if not isinstance(rule,dict) or set(rule)!={'memcmp'}:return False
    match=rule['memcmp']
    if not isinstance(match,dict) or set(match)!={'offset','bytes'} or type(match['offset']) is not int or match['offset']!=0 or not valid_pubkey(match['bytes']):return False
    slot=cfg.get('minContextSlot')
    return slot is None or (type(slot) is int and slot>0)


def _valid_cursor(value):
    return isinstance(value,str) and 0<len(value)<=4096 and value.isascii() and value.isprintable() and not value.isspace()


def valid_paged_enumeration_query(params):
    if not isinstance(params,list) or len(params)!=2 or not isinstance(params[1],dict):
        return False
    cfg=params[1].copy()
    if not _valid_cursor(cfg.pop('pageKey',None)):
        return False
    return cfg.get('encoding')=='base64' and valid_enumeration_query([params[0],cfg])


def _b58(raw):
    n=int.from_bytes(raw,'big');out=''
    while n:n,r=divmod(n,58);out=ALPHABET[r]+out
    return '1'*(len(raw)-len(raw.lstrip(b'\0')))+out


def _parsed_row(account,mint,decimals):
    data=account.get('data');parsed=data.get('parsed') if isinstance(data,dict) else None
    info=parsed.get('info') if isinstance(parsed,dict) else None
    if not isinstance(info,dict) or parsed.get('type')!='account' or info.get('mint')!=mint or not valid_pubkey(info.get('owner')) or not isinstance(info.get('state'),str) or info.get('state') not in {'initialized','frozen'}:raise HolderRankSourceError('ACCOUNT_ROW_INVALID')
    token=info.get('tokenAmount');amount=token.get('amount') if isinstance(token,dict) else None
    if not isinstance(amount,str) or not 1<=len(amount)<=20 or not amount.isascii() or not amount.isdigit() or int(amount)>2**64-1 or type(token.get('decimals')) is not int or token['decimals']!=decimals:raise HolderRankSourceError('ACCOUNT_ROW_INVALID')
    return int(amount),info['owner']


def _binary_row(account,mint,program,*,sliced):
    """SPL token Account layout: mint 0..32, owner 32..64, amount 64..72, state 108.
    Token-2022 extended accounts carry AccountType=2 at byte 165."""
    import base64,binascii
    data=account.get('data');space=account.get('space')
    if not isinstance(data,list) or len(data)!=2 or data[1]!='base64' or not isinstance(data[0],str) or type(space) is not int:raise HolderRankSourceError('ACCOUNT_ROW_INVALID')
    try:b=base64.b64decode(data[0],validate=True)
    except (binascii.Error,ValueError):raise HolderRankSourceError('ACCOUNT_ROW_INVALID')
    if space==165:
        ok=len(b)==165
    elif program==TOKEN_2022_PROGRAM and space>165:
        ok=len(b)==(166 if sliced else space) and b[165]==2 and (sliced or space!=355)
    else:
        ok=False
    if not ok or _b58(b[0:32])!=mint or b[108] not in (1,2):raise HolderRankSourceError('ACCOUNT_ROW_INVALID')
    if not sliced and any(int.from_bytes(b[offset:offset+4],'little') not in (0,1) for offset in (72,109,129)):
        raise HolderRankSourceError('ACCOUNT_ROW_INVALID')
    return int.from_bytes(b[64:72],'little'),_b58(b[32:64])


def decode_holder_token_account(account,mint,program,decimals,*,sliced=False):
    """Read a parsed token account or an RPC binary account in its requested layout."""
    if (not isinstance(program,str) or program not in PROGRAMS or not isinstance(account,dict)
            or account.get('owner')!=program or account.get('executable') is not False):
        raise HolderRankSourceError('ACCOUNT_ROW_INVALID')
    if isinstance(account.get('data'),list):
        return _binary_row(account,mint,program,sliced=sliced)
    return _parsed_row(account,mint,decimals)


_P=2**255-19;_D=(-121665*pow(121666,_P-2,_P))%_P


def on_ed25519_curve(address):
    """True for a normal keypair address, False for an off-curve PDA."""
    if not valid_pubkey(address):return None
    n=0
    for ch in address:n=n*58+ALPHABET.index(ch)
    raw=n.to_bytes(32,'big');y=int.from_bytes(raw,'little')&((1<<255)-1)
    if y>=_P:return False
    u=(y*y-1)%_P;v=(_D*y*y+1)%_P
    x2=u*pow(v,_P-2,_P)%_P
    return x2==0 or pow(x2,(_P-1)//2,_P)==1


def b58decode32(address):
    if not valid_pubkey(address):raise ValueError('PUBKEY_INVALID')
    n=0
    for ch in address:n=n*58+ALPHABET.index(ch)
    return n.to_bytes(32,'big')


def find_program_address(seeds,program):
    """Solana PDA derivation (sha256(seeds|bump|program|marker)); first off-curve bump."""
    import hashlib
    prog=b58decode32(program)
    for bump in range(255,-1,-1):
        h=hashlib.sha256(b''.join(seeds)+bytes([bump])+prog+b'ProgramDerivedAddress').digest()
        addr=_b58(h)
        if on_ed25519_curve(addr) is False:return addr,bump
    raise ValueError('PDA_NOT_FOUND')


# Mainnet program IDs and PDA seeds from the Jupiter Lend liquidity IDL and
# hylo-so/sdk's hylo-idl/src/pda.rs. Compare the actual SPL account owner.
JUPITER_LEND_PROGRAM = 'jupeiUmn818Jg1ekPURTpr4mFo29p46vygyykFJ3wZC'
HYLO_EXCHANGE_PROGRAM = 'HYEXCHtHkBagdStcJCp3xbbb9B7sdMdWXFNj6mdsG4hn'
JUPITER_LIQUIDITY_AUTHORITY = find_program_address([b'liquidity'], JUPITER_LEND_PROGRAM)[0]


@lru_cache(maxsize=128)
def hylo_vault_authorities(mint):
    if not valid_pubkey(mint):
        return frozenset()
    mint_bytes = b58decode32(mint)
    return frozenset(find_program_address([seed, mint_bytes], HYLO_EXCHANGE_PROGRAM)[0]
                     for seed in (b'vault_auth', b'exo_vault_auth', b'usdc_vault_auth'))


def _slot(value):return type(value) is int and value>0




def observed_self_authority_pool(mint,owner,account,account_owners):
    """Match a decoded pool's own authority and observed target vault."""
    from .pool_programs import decode_pool,SUPPORTED_PROGRAMS
    if not isinstance(account,dict) or not isinstance(account.get('owner'),str) or account.get('owner') not in SUPPORTED_PROGRAMS:return None
    if not valid_pubkey(mint) or not valid_pubkey(owner):return None
    try:d=decode_pool(account,owner)
    except (ValueError,TypeError,KeyError,OverflowError):return None
    # Shared protocol authorities cannot be inverted into pool states.
    if d['authority']!=owner or mint not in {d['base_mint'],d['quote_mint']}:return None
    side='base' if d['base_mint']==mint else 'quote';other='quote' if side=='base' else 'base'
    target_vault=d[side+'_vault']
    if account_owners.get(target_vault)!=owner:return None
    return d,target_vault,d[other+'_mint']


def discover_owner_pool_hint(mint,owner,account,metadata_slot,enumeration_slot,enumeration_hash,metadata_hash,account_owners):
    """Reuse observed owner metadata; a hint alone never excludes a balance."""
    if not _slot(metadata_slot) or not _slot(enumeration_slot) or metadata_slot<enumeration_slot:return None
    binding=observed_self_authority_pool(mint,owner,account,account_owners)
    if binding is None:return None
    d,target_vault,quote_mint=binding
    return {'source':'SOLANA_FINALIZED_OWNER_ACCOUNT_LAYOUT','hint_status':'STRUCTURAL_POOL_HINT_NOT_ROLE_PROOF',
            'pair_address':owner,'base_address':mint,'quote_address':quote_mint,
            'target_vault':target_vault,'authority':owner,'pool_program':d['program'],
            'reference_blob':d['reference_blob'],'owner_metadata_slot':metadata_slot,'enumeration_slot':enumeration_slot,
            'enumeration_response_sha256':enumeration_hash,'owner_metadata_response_sha256':metadata_hash}


def _paged_holder_envelope(rpc,program,cfg,first,max_accounts):
    page=first
    records=[];snapshot_slot=None;slots_match=True;cursors=set()
    while True:
        context=page.get('context') if isinstance(page,dict) else None
        value=page.get('value') if isinstance(page,dict) else None
        slot=context.get('slot') if isinstance(context,dict) else None
        if (not _slot(slot) or slot<cfg.get('minContextSlot',1) or not isinstance(value,list)
                or set(page)-{'context','value','pageKey'}):
            raise HolderRankSourceError('ENVELOPE_INVALID')
        if snapshot_slot is None:snapshot_slot=slot
        slots_match &= slot==snapshot_slot
        if max_accounts is not None and len(records)+len(value)>max_accounts:raise HolderRankSourceError('ACCOUNT_LIMIT')
        records.extend(value)
        cursor=page.get('pageKey')
        if cursor is None:break
        if not _valid_cursor(cursor) or cursor in cursors:
            raise HolderRankSourceError('HOLDER_ENUMERATION_CURSOR_INVALID')
        cursors.add(cursor)
        page=rpc.call('getProgramAccounts',[program,{**cfg,'pageKey':cursor}])
    if not slots_match:raise HolderRankSourceError('HOLDER_ENUMERATION_SLOT_CHANGED')
    return {'context':{'slot':snapshot_slot},'value':records}


def read_mint_account_set(mint,program,decimals,minimum_slot,rpc,*,max_accounts=None,ttl=0):
    if (not valid_pubkey(mint) or program not in PROGRAMS
            or type(decimals) is not int or not 0<=decimals<=255):
        raise HolderRankSourceError('IDENTITY_INVALID')
    cfg={'encoding':'base64','dataSlice':dict(BINARY_SLICE),'commitment':'finalized','withContext':True,
         'filters':([{'dataSize':165}] if program==LEGACY_TOKEN_PROGRAM else [])+[{'memcmp':{'offset':0,'bytes':mint}}]}
    if _slot(minimum_slot):cfg['minContextSlot']=minimum_slot
    paged_source=getattr(rpc,'supports_paged_holder_scan',False) is True
    result=rpc.call('getProgramAccounts',[program,cfg],ttl=0 if paged_source else ttl)
    if paged_source and isinstance(result,dict) and 'pageKey' in result:
        result=_paged_holder_envelope(rpc,program,cfg,result,max_accounts)
    if not isinstance(result,dict) or set(result)-{'context','value'} or not isinstance(result.get('context'),dict) or not _slot(result['context'].get('slot')) or not isinstance(result.get('value'),list):
        raise HolderRankSourceError('ENVELOPE_INVALID')
    records=result['value'];snapshot_slot=result['context']['slot']
    if snapshot_slot<cfg.get('minContextSlot',1):
        raise HolderRankSourceError('ENVELOPE_INVALID')
    if max_accounts is not None and len(records)>max_accounts:raise HolderRankSourceError('ACCOUNT_LIMIT')
    seen=set();accounts=[]
    for row in records:
        if not isinstance(row,dict) or not valid_pubkey(row.get('pubkey')) or row['pubkey'] in seen:raise HolderRankSourceError('ACCOUNT_ROW_INVALID')
        seen.add(row['pubkey'])
        raw,owner_key=decode_holder_token_account(row.get('account'),mint,program,decimals,sliced=True)
        accounts.append({"token_account":row["pubkey"],"owner":owner_key,"raw":str(raw),"decimals":decimals})
    enumeration_hash=hashlib.sha256(json.dumps(result,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return snapshot_slot,accounts,enumeration_hash


def _resolve_indexed_owner_conflicts(by_address, affected_owners, mint, program, decimals, slot, rpc):
    """A reassigned account can leave stale entries on both owners' other accounts."""
    addresses = sorted(address for address, row in by_address.items() if row['owner'] in affected_owners)
    receipt = hashlib.sha256()
    corrected = 0
    for offset in range(0, len(addresses), 100):
        batch = addresses[offset:offset + 100]
        result = rpc.call('getMultipleAccounts', [batch, {
            'encoding': 'jsonParsed', 'commitment': 'finalized', 'minContextSlot': slot}], ttl=0)
        context = result.get('context') if isinstance(result, dict) else None
        state_slot = context.get('slot') if isinstance(context, dict) else None
        states = result.get('value') if isinstance(result, dict) else None
        if not _slot(state_slot) or state_slot < slot or not isinstance(states, list) or len(states) != len(batch):
            raise HolderRankSourceError('INDEXED_HOLDER_ACCOUNT_CONFLICT')
        receipt.update(json.dumps([batch, result], sort_keys=True, separators=(',', ':')).encode())
        for address, account in zip(batch, states):
            if state_slot > slot:
                # Read the state first. Its latest finalized transaction must predate
                # the snapshot even on the node answering the second request.
                latest = rpc.call('getSignaturesForAddress', [address, {
                    'commitment': 'finalized', 'minContextSlot': state_slot, 'limit': 1}], ttl=0)
                tx = latest[0] if isinstance(latest, list) and len(latest) == 1 else None
                if (not isinstance(tx, dict) or not _slot(tx.get('slot')) or tx['slot'] > slot
                        or not isinstance(tx.get('signature'), str) or not tx['signature']
                        or tx.get('confirmationStatus', 'finalized') != 'finalized'):
                    raise HolderRankSourceError('INDEXED_HOLDER_ACCOUNT_CONFLICT')
                receipt.update(json.dumps([address, latest], sort_keys=True, separators=(',', ':')).encode())
            if account is None:
                raw, owner = 0, None
            else:
                raw, owner = decode_holder_token_account(account, mint, program, decimals)
            old = by_address[address]
            if raw == 0:
                del by_address[address]
                corrected += 1
            elif old['owner'] != owner or int(old['raw']) != raw:
                old.update(owner=owner, raw=str(raw))
                corrected += 1
    return {'accounts_checked': len(addresses), 'rows_replaced_or_removed': corrected,
            'response_sha256': receipt.hexdigest()}


def _read_indexed_positive_accounts(mint,program,decimals,supply,slot,rpc,*,max_accounts):
    params={'mint':mint,'slot':slot,'limit':INDEXED_HOLDER_LIMIT,'sortBy':'balance_desc'}
    from .cluster import RPCError, RPCJobBudgetExceeded
    from .job_checkpoint import CheckpointError

    by_address = {}
    page_hashes = []
    seen_cursors = set()
    affected_owners = set()
    previous = 2**64 - 1
    while True:
        try:
            result = rpc.call(INDEXED_HOLDER_METHOD, params, ttl=0)
        except RPCJobBudgetExceeded:
            raise
        except RPCError as exc:
            # The job journal contains the prior pages. Stop here so its
            # ordinary resume path retries this exact cursor, not a fresh scan.
            if page_hashes and getattr(rpc, 'checkpoint', None) is not None:
                raise CheckpointError('CA_CHECKPOINT_HOLDER_PAGE_INTERRUPTED') from exc
            raise
        if (not isinstance(result, dict) or result.get('mint') != mint
                or not _slot(result.get('slot')) or result['slot'] != slot
                or result.get('sortBy') != 'balance_desc'):
            raise HolderRankSourceError('INDEXED_HOLDER_CONTEXT_INVALID')
        rows = result.get('holders')
        cursor = result.get('pageKey')
        if not isinstance(rows, list) or len(rows) > INDEXED_HOLDER_LIMIT or (not rows and cursor is not None):
            raise HolderRankSourceError('INDEXED_HOLDER_ROWS_INVALID')
        for row in rows:
            address = row.get('holder') if isinstance(row, dict) else None
            owner = row.get('owner') if isinstance(row, dict) else None
            amount = row.get('balanceRaw') if isinstance(row, dict) else None
            if (not valid_pubkey(address) or not valid_pubkey(owner)
                    or not isinstance(amount, str) or not 1 <= len(amount) <= 20
                    or not amount.isascii() or not amount.isdigit()):
                raise HolderRankSourceError('INDEXED_HOLDER_ROW_INVALID')
            raw = int(amount)
            saved = by_address.get(address)
            if saved is not None:
                if saved['owner'] != owner or saved['raw'] != str(raw):
                    if not 0 < raw <= previous:
                        raise HolderRankSourceError('INDEXED_HOLDER_ORDER_INVALID')
                    affected_owners.update((saved['owner'], owner))
                    previous = raw
                continue
            if not 0 < raw <= previous:
                raise HolderRankSourceError('INDEXED_HOLDER_ORDER_INVALID')
            previous = raw
            by_address[address] = {'token_account': address, 'owner': owner,
                                   'raw': str(raw), 'decimals': decimals}
        if max_accounts is not None and len(by_address) > max_accounts:
            raise HolderRankSourceError('ACCOUNT_LIMIT')
        page_hashes.append(hashlib.sha256(json.dumps(result,sort_keys=True,separators=(',',':')).encode()).hexdigest())
        if cursor is None:
            break
        if not _valid_cursor(cursor) or cursor in seen_cursors:
            raise HolderRankSourceError('INDEXED_HOLDER_CURSOR_INVALID')
        if not rpc.supports_indexed_holder_snapshot:
            # Older jobs may have already journalled their fallback GPA after
            # the first index page. Keep that recorded sequence replayable.
            raise HolderRankSourceError('INDEXED_HOLDER_LEGACY_ROUTE')
        seen_cursors.add(cursor)
        params = {**params, 'pageKey': cursor}

    resolution = None
    if affected_owners:
        try:
            resolution = _resolve_indexed_owner_conflicts(by_address, affected_owners, mint, program, decimals, slot, rpc)
        except RPCJobBudgetExceeded:
            raise
        except RPCError as exc:
            if getattr(rpc, 'checkpoint', None) is not None:
                raise CheckpointError('CA_CHECKPOINT_HOLDER_PAGE_INTERRUPTED') from exc
            raise
    total = sum(int(row['raw']) for row in by_address.values())
    if total >= 2**64 or (supply > 0 and total != supply):
        raise HolderRankSourceError('INDEXED_HOLDER_SUPPLY_MISMATCH')
    # Preserve the original single-page receipt and bind multi-page evidence
    # to every raw response in cursor order.
    digest = page_hashes[0] if len(page_hashes) == 1 else hashlib.sha256(''.join(page_hashes).encode()).hexdigest()
    if resolution:
        digest = hashlib.sha256((digest + resolution['response_sha256']).encode()).hexdigest()
    return (slot, list(by_address.values()), digest), len(page_hashes), resolution


def collect_mint_holder_ranks(mint,program,supply,decimals,supply_slot,rpc,role_resolver,*,normalization_declared=False,max_accounts=None,special_roles=DEFAULT_SPECIAL,expected_top_accounts=None,largest_slot=None,owner_reader=None,supply_recheck=None,mint_authority_slot=None,top10_roles_only=False,allow_index=True):
    if type(supply) is not int or not 0<=supply<=2**64-1 or type(decimals) is not int or not 0<=decimals<=255:raise HolderRankSourceError('SUPPLY_INVALID')
    if not valid_pubkey(mint) or program not in PROGRAMS:
        raise HolderRankSourceError('IDENTITY_INVALID')
    from .cluster import RPCError, RPCJobBudgetExceeded
    source='SOLANA_FINALIZED_GET_PROGRAM_ACCOUNTS'
    snapshot=None
    indexed_pages=None
    resolution=None
    indexed_error=None
    # The largest-account receipt can anchor a paginated balance read when
    # supply is unavailable. It does not establish a supply or a complete rank.
    index_slot = supply_slot if supply > 0 else (largest_slot if expected_top_accounts else None)
    if allow_index and _slot(index_slot) and getattr(rpc,'supports_indexed_holder_snapshot',False) is True:
        try:
            indexed,page_count,resolution=_read_indexed_positive_accounts(mint,program,decimals,supply,index_slot,rpc,max_accounts=max_accounts)
            if largest_slot==index_slot and expected_top_accounts is not None:
                observed={row['token_account']:int(row['raw']) for row in indexed[1]}
                if any(observed.get(address,0)!=raw for address,raw in expected_top_accounts.items()):
                    raise HolderRankSourceError('TOP20_RECONCILIATION_MISMATCH')
            snapshot=indexed
            indexed_pages=page_count
            source=INDEXED_HOLDER_SOURCE
        except RPCJobBudgetExceeded:
            raise
        except HolderRankSourceError as exc:
            indexed_error = exc
        except RPCError:
            pass
    if snapshot is None:
        try:
            snapshot=read_mint_account_set(mint,program,decimals,supply_slot,rpc,max_accounts=max_accounts,ttl=30)
        except RPCJobBudgetExceeded:
            raise
        except RPCError as exc:
            if indexed_error is not None:
                raise indexed_error from exc
            raise
        resolution=None
    snapshot_slot,accounts,enumeration_hash=snapshot
    balances={};counts={};nonzero=0;account_balances={}
    for account in accounts:
        raw=int(account['raw']);owner_key=account['owner']
        account_balances[account['token_account']]=raw
        if raw:
            nonzero+=1;owner=owner_key;balances[owner]=balances.get(owner,0)+raw;counts[owner]=counts.get(owner,0)+1
    ranked_balances=sorted(balances.items(),key=lambda item:(-item[1],item[0]))
    owner_ids=[owner for owner,_ in ranked_balances] if top10_roles_only else sorted(balances)
    from .vault_authorities import pool_related_authority
    related_roles = {}
    roles={};role_slots=[];owner_role_slots={};role_reason=None;pool_hints=[]
    if top10_roles_only:
        from .pump_mayhem import MAYHEM_SOL_VAULT
        ordinary_count=0
    account_owners={r['token_account']:r['owner'] for r in accounts}
    for offset in range(0,len(owner_ids),100):
        batch=owner_ids[offset:offset+100]
        candidates = set(batch)
        response=owner_reader(batch,snapshot_slot) if owner_reader else rpc.call('getMultipleAccounts',[batch,{'encoding':'jsonParsed','commitment':'finalized','minContextSlot':snapshot_slot}],ttl=60)
        if not isinstance(response,dict) or not isinstance(response.get('context'),dict) or not _slot(response['context'].get('slot')) or response['context']['slot']<snapshot_slot or not isinstance(response.get('value'),list) or len(response['value'])!=len(batch):
            role_reason='OWNER_METADATA_UNAVAILABLE';role_slots.append(None)
            for owner in batch:
                roles[owner]=role_resolver(owner,{'value':None,'unavailable':True});owner_role_slots[owner]=None
        else:
            role_slot=response['context']['slot']
            role_slots.append(role_slot)
            metadata_hash=hashlib.sha256(json.dumps(response,sort_keys=True,separators=(',',':')).encode()).hexdigest()
            for owner,account in zip(batch,response['value']):
                roles[owner]=role_resolver(owner,{'value':account});owner_role_slots[owner]=role_slot
                hint=discover_owner_pool_hint(mint,owner,account,role_slot,snapshot_slot,enumeration_hash,metadata_hash,account_owners)
                if hint:pool_hints.append(hint)
                binding = pool_related_authority(mint, program, owner, account, hint, account_owners)
                if binding:
                    authority, role, ata = binding
                    if account_balances[ata] > 0 and authority not in related_roles:
                        candidates.add(authority)
                        related_roles[authority] = (role, account["owner"], dict(
                            pool=owner, token_account=ata, pool_metadata_slot=role_slot,
                            pool_metadata_sha256=metadata_hash, enumeration_sha256=enumeration_hash))
        # The creator vault may sort before or after its pool, including in
        # a different batch. Never rewrite a registry attribution.
        for authority in candidates.intersection(related_roles.keys()):
            resolved, pool_program, evidence = related_roles[authority]
            prior = roles.get(authority)
            if authority == evidence['pool']:
                # Only an observed DEX-owned pool can supply its own role.
                if prior != ('PROGRAM_OWNED_UNRESOLVED', 'RPC_DEX_PROGRAM_OWNER_NOT_VAULT_PROOF:' + pool_program):
                    continue
            elif prior not in (('UNRESOLVED', 'RPC_NO_ACCOUNT_OFF_CURVE_PDA'),
                               ('UNRESOLVED', 'RPC_SYSTEM_OWNED_OFF_CURVE')):
                # A different program owning a fee PDA contradicts this binding.
                continue
            roles[authority] = resolved
        if top10_roles_only:
            # Never expand the read budget to search for a missing pool.
            # An unresolved prefix keeps strict Top10 metrics unavailable.
            verified_pools={hint['authority'] for hint in pool_hints}
            for owner in batch:
                role=roles[owner][0]
                if owner in verified_pools or owner==MAYHEM_SOL_VAULT or role in special_roles:
                    continue
                if role not in ORDINARY_ROLES:
                    break
                ordinary_count+=1
                if ordinary_count==10:
                    break
            else:
                continue
            break
    pool_hints.sort(key=lambda h:(-balances[h['authority']],h['pair_address']))
    total=sum(balances.values())
    top_reconciled=(all(account_balances.get(k, 0 if source==INDEXED_HOLDER_SOURCE else None)==v for k,v in expected_top_accounts.items()) if expected_top_accounts is not None and largest_slot==snapshot_slot else None)
    public_receipt = getattr(rpc, "public_holder_read", None)
    public_scan = (source != INDEXED_HOLDER_SOURCE and isinstance(public_receipt, tuple)
                   and public_receipt[:3] == (mint, program, snapshot_slot))
    # The public enumeration is a separate snapshot. A burn between the
    # overview and this slot changes its denominator, never the earlier sample.
    conflict = False
    if public_scan and public_receipt[3] is not None:
        observed_supply, observed_decimals = public_receipt[3]
        if observed_decimals != decimals or (snapshot_slot == supply_slot and supply and observed_supply != supply):
            conflict = True
        else:
            supply, supply_slot = observed_supply, snapshot_slot
    supply_bracket=None
    if (not conflict and supply>0 and total==supply and supply_recheck is not None and _slot(supply_slot)
            and _slot(mint_authority_slot) and mint_authority_slot<=supply_slot<snapshot_slot):
        # Supply can only shrink after a permanent mint-authority revocation.
        # The caller has also ruled out closing and reinitializing the Mint.
        after=supply_recheck()
        if isinstance(after,tuple) and len(after)==2 and after[0]==supply and _slot(after[1]) and after[1]>=snapshot_slot:
            supply_bracket={'before_slot':supply_slot,'after_slot':after[1],'mint_authority_slot':mint_authority_slot,
                            'method':'NO_MINT_AUTHORITY_MONOTONIC_SUPPLY_BRACKET'}
    complete=not conflict and supply>0 and total==supply and (snapshot_slot==supply_slot or supply_bracket is not None) and top_reconciled is not False
    reason=None if complete else 'SUPPLY_UNAVAILABLE' if supply==0 else 'SUPPLY_SUM_MISMATCH' if total!=supply else 'SNAPSHOT_SLOT_UNRECONCILED'
    if top_reconciled is False:reason='TOP20_RECONCILIATION_MISMATCH'
    if conflict:reason='MINT_SUPPLY_SAME_SLOT_CONFLICT'
    role_complete=(bool(owner_ids) and normalization_declared is True and len(roles)==len(owner_ids) and all(s==snapshot_slot for s in role_slots)
                   and all(role in special_roles or role in ORDINARY_ROLES for role,_ in roles.values()))
    def pct(raw):return holder_percent(raw,supply) if complete else 'UNRESOLVED'
    owners=[]
    for owner,raw in ranked_balances:
        role,role_source=roles.get(owner,('UNRESOLVED','OUTSIDE_TOP10_ROLE_PREFIX'))
        owners.append({'owner':owner,'raw':str(raw),'account_count':counts[owner],'role':role,
                       'role_source':role_source,'role_slot':owner_role_slots.get(owner),'supply_pct':pct(raw)})
        if owner in related_roles and related_roles[owner][0] == (role, role_source):
            owners[-1]['role_binding'] = related_roles[owner][2]
    # Pool authorities proven from the same enumeration: the authority's stored
    # vault is in this snapshot and owned by it. Pool vault pointers are fixed at
    # pool creation, so a later metadata slot does not change this binding.
    all_pool_authorities={h['authority'] for h in pool_hints}
    def top10_ex_owners(excluded):
        rest=[int(r['raw']) for r in owners if r['owner'] not in excluded][:10]
        return sum(rest)
    def top10(excluded):return sum(int(r['raw']) for r in [r for r in owners if r['role'] not in excluded][:10])
    metrics={'GLOBAL_OWNER_TOP10_PCT':pct(top10(set())),
             'GLOBAL_EX_LP_OWNER_TOP10_PCT':pct(top10({'LP','AMM_POOL','PROTOCOL_VAULT'})) if role_complete else 'UNRESOLVED',
             'GLOBAL_EX_SPECIAL_OWNER_TOP10_PCT':pct(top10(special_roles)) if role_complete else 'UNRESOLVED',
             'GLOBAL_EX_VERIFIED_POOLS_OWNER_TOP10_PCT':pct(top10_ex_owners(all_pool_authorities)) if all_pool_authorities else 'UNRESOLVED'}
    return {'requested':True,'status':'COMPLETE_SNAPSHOT' if complete else 'INCOMPLETE_EVIDENCE','reason':reason,
            'source':source,'mint':mint,'program_id':program,
            'snapshot_slot':snapshot_slot,'supply_slot':supply_slot,'supply_bracket':supply_bracket,'encoding':'indexed_positive_accounts' if source==INDEXED_HOLDER_SOURCE else 'base64','largest_slot':largest_slot,'top20_reconciled':top_reconciled,'owner_metadata_slots':role_slots,
            'response_sha256':enumeration_hash,
            **({'provider':'SOLANA_PUBLIC_MAINNET','same_slot_mint':public_receipt[3]==(supply,decimals)} if public_scan else {}),
            **({'source_page_count':indexed_pages} if indexed_pages is not None else {}),
            **({'indexed_account_reconciliation':resolution} if resolution else {}),
            'owner_pool_hints':pool_hints,'verified_pool_authorities':sorted(all_pool_authorities),'verified_pool_exclusion_scope':'SELF_AUTHORITY_POOLS_BOUND_IN_THIS_ENUMERATION_OTHER_POOLS_CEX_LOCKS_STAY_INCLUDED','owner_pool_discovery':{'scope':'SELF_AUTHORITY_POOL_OWNERS_NOT_GLOBAL_AUTHORITY_REVERSE_LOOKUP',
                'retained_hints':len(pool_hints),'hints_not_selected':0,'max_hints':None,'additional_rpc_calls':0},
            'owner_role_scope':'TOP10_PREFIX' if top10_roles_only else 'ALL_POSITIVE_OWNERS',
            'account_count':len(accounts),'nonzero_accounts':nonzero,'nonzero_owner_count':len(owners),
            'total_raw':str(total),'supply_raw':str(supply),'decimals':decimals,
            'normalization_complete':role_complete,'owner_metadata_reason':role_reason,'metrics':metrics,'owners':owners,
            'accounts':sorted(accounts,key=lambda r:r['token_account'])}


def bound_largest(base, slot):
    """Only a validated largest-account receipt may anchor a saved sample."""
    receipt = base.get("largest_account_sample")
    if (not _slot(slot) or not isinstance(receipt, dict)
            or receipt.get("source") != "SOLANA_FINALIZED_GET_TOKEN_LARGEST_ACCOUNTS"
            or receipt.get("slot") != slot or receipt.get("mint") != base.get("mint")
            or receipt.get("decimals") != base.get("decimals")
            or not isinstance(receipt.get("accounts"), list)):
        return None
    amounts = {}
    for row in receipt["accounts"]:
        if not isinstance(row, dict):
            return None
        key, amount = row.get("token_account"), row.get("raw")
        if (not valid_pubkey(key) or key in amounts or not isinstance(amount, str)
                or not amount.isascii() or not amount.isdecimal() or len(amount) > 20 or int(amount) >= 2**64):
            return None
        amounts[key] = int(amount)
    return amounts or None
