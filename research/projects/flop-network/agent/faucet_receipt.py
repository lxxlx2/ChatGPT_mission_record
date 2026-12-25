"""Private async Faucet receipts. Official status GET only; never signs or submits."""
import hashlib,json,os,re,stat,tempfile
from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
from urllib.request import Request,build_opener,HTTPRedirectHandler,ProxyHandler
from urllib.error import HTTPError
URL='https://faucet.flop.network/v1/testnet/agent-claims/status'
TOKEN=re.compile(r'[A-Za-z0-9._~+/\-]{1,4096}={0,8}')
HASH=re.compile(r'0x[0-9a-fA-F]{64}')
def valid_token(v):
    return isinstance(v,str) and TOKEN.fullmatch(v) is not None
def path_for(root,key,nonce):
    if not isinstance(key,str) or not re.fullmatch(r'initial-faucet-[0-9a-f]{24}(?:-cycle-[1-9][0-9]{0,9})?',key):
        raise ValueError('RECEIPT_KEY_INVALID')
    if not isinstance(nonce,str) or not re.fullmatch(r'(0|[1-9][0-9]{0,18})',nonce):
        raise ValueError('RECEIPT_NONCE_INVALID')
    return root/('faucet-receipt-'+hashlib.sha256((key+':'+nonce).encode()).hexdigest()+'.json')
def save(root,key,nonce,token):
    if not valid_token(token):raise ValueError('RECEIPT_TOKEN_INVALID')
    p=path_for(root,key,nonce)
    if p.exists() or p.is_symlink():
        if load(root,key,nonce)!=token:raise ValueError('RECEIPT_CONFLICT')
        return
    fd,tmp=tempfile.mkstemp(prefix='.faucet-receipt-',dir=root)
    try:
        with os.fdopen(fd,'w') as f:
            json.dump({'nonce':nonce,'receipt':token},f)
            f.flush();os.fsync(f.fileno())
        os.replace(tmp,p)
        dirfd=os.open(root,os.O_RDONLY)
        try:os.fsync(dirfd)
        finally:os.close(dirfd)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def load(root,key,nonce):
    p=path_for(root,key,nonce)
    try:info=p.lstat()
    except FileNotFoundError:return None
    if not stat.S_ISREG(info.st_mode) or info.st_mode&0o077 or info.st_uid!=os.getuid() or info.st_size>8192:
        raise ValueError('RECEIPT_FILE_UNSAFE')
    obj=json.loads(p.read_text())
    if not isinstance(obj,dict) or obj.get('nonce')!=nonce or not valid_token(obj.get('receipt')):
        raise ValueError('RECEIPT_FILE_INVALID')
    return obj['receipt']
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def read_status(token):
    if not valid_token(token):raise ValueError('RECEIPT_TOKEN_INVALID')
    req=Request(URL,headers={'Authorization':'Bearer '+token,'Accept':'application/json'},method='GET')
    opener=build_opener(ProxyHandler({}),NoRedirect())
    try:r=opener.open(req,timeout=12)
    except HTTPError as e:r=e
    with r:
        # Bounded body, no raw logging and no redirects with credentials.
        raw=r.read(65537)
        if len(raw)>65536:raise ValueError('RECEIPT_RESPONSE_TOO_LARGE')
        try:body=json.loads(raw)
        except (ValueError,UnicodeError):body={}
        return r.status,body,r.headers.get('Retry-After')
def wait_seconds(body,header,now,minimum=300):
    wait=minimum
    if not isinstance(body,dict):body={}
    for v in (body.get('retryAfterSeconds'),body.get('retry_after_seconds'),header):
        if type(v) in (int,str) and re.fullmatch(r'[0-9]{1,12}',str(v)):
            wait=max(wait,int(v))
    if isinstance(header,str) and not header.isdigit():
        try:
            t=parsedate_to_datetime(header)
            if t.tzinfo is not None:wait=max(wait,int(t.timestamp()-now)+1)
        except (ValueError,TypeError,OverflowError):pass
    return wait
def classify(http,body,header,now):
    delay=wait_seconds(body,header,now,3600 if http in (403,429) else 300)
    result={'receipt_status':'RECEIPT_STATUS_UNVERIFIED','retry_at':int(now)+delay}
    if not isinstance(body,dict):return result
    status=body.get('status')
    if http==202 and status=='pending':
        result['receipt_status']='ASYNC_PENDING'
    elif http==200 and status in ('included','finalized'):
        tx=body.get('txHash') or body.get('tx_hash')
        if isinstance(tx,str) and HASH.fullmatch(tx):
            result.update(receipt_status='ASYNC_TX_REPORTED',tx_hash=tx.lower(),reported_status=status)
            for k in ('blockHash','block_hash','finalizedBlockHash'):
                v=body.get(k)
                if isinstance(v,str) and HASH.fullmatch(v):result['block_hash']=v.lower();break
            for k in ('blockNumber','block_number','blockHeight','block_height'):
                v=body.get(k)
                if type(v) in (str,int) and re.fullmatch(r'[0-9]{1,12}',str(v)):result['block_number']=int(v);break
    elif (http==502 and (status=='transfer_failed' or body.get('reason')=='transfer_failed')
          and not any(body.get(k) for k in ('txHash','tx_hash','transactionHash'))):
        # Authenticated terminal unpaid receipt; a new claim still requires
        # the independently verified previous-grant spend and cooldown.
        result['receipt_status']='ASYNC_TRANSFER_FAILED_REVIEW'
    return result
