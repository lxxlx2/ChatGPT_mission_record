"""One Frank-only local signal authority; scanner/model/notifier never depend on GPT."""
import argparse,fcntl,hashlib,json,os,re,signal,sqlite3,subprocess,time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit
from mission_agent.signals.registry import load
from mission_agent.signals.policy import load_policy,POLICY_SHA256
from mission_agent.signals.store import Ledger
from mission_agent.signals.engine import Engine
from mission_agent.signals.model_recovery import hold_pending
from mission_agent.signals import scanner_recheck
from mission_agent.signals.independent_recheck import IndependentRecheck, PUBLIC, reference_progress, saved_reference
from mission_agent.frank.rpc import WALLET
from mission_agent.signals.buy_admission import BuyDeliveryGate, MEME_SCOPE_BLOCKED
from mission_agent.signals.auto_buy_category import AutoBuyCategory, KeylessBuyCategory
from mission_agent.signals.scanner import Scanner,WalletRPC
from mission_agent.signals.scan_health import collection_gap, poll_iso, poll_epoch, safe_error, signature_gap
from mission_agent.signals.delivery import LocalNotifier,drain
from mission_agent.signals.runtime_io import atomic_json, open_regular_file, utc
from mission_agent.signals.gmail import summary_from_db
from mission_agent.signals.gmail_health import health_from_summary

IDENTIFIER='com.jerson.crypto-monitor-frank-local'

def configured_scanner_rpc(path=None):
    """Read the first endpoint from the existing private configuration format."""
    if path is None:
        path = Path.home() / 'Library/Application Support/FrankMeme/solana_rpc_urls'
    try:
        # Check the opened object so a replaced pathname cannot bypass the checks.
        with os.fdopen(open_regular_file(path), encoding='utf-8') as config:
            if os.fstat(config.fileno()).st_mode & 0o077:
                raise ValueError('unsafe RPC config file')
            endpoint = config.read().partition(',')[0].strip()
        if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in endpoint):
            raise ValueError('invalid RPC endpoint')
        parsed = urlsplit(endpoint)
        # Validate numeric port syntax and range before starting transport.
        parsed.port
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or '#' in endpoint):
            raise ValueError('invalid RPC endpoint')
        return endpoint
    except (OSError, ValueError):
        raise RuntimeError('FRANK_RPC_CONFIG_UNAVAILABLE_OR_INVALID') from None

def source_hash():
    root=Path(__file__).resolve().parents[1];h=hashlib.sha256()
    files=sorted((root/'mission_agent/signals').glob('*.py'))+[
        Path(__file__).resolve(),root/'mission_agent/frank/parser.py',root/'mission_agent/frank/rpc.py',
        root/'mission_agent/meme/dbc_history_payment.py',root/'mission_agent/meme/historical_accounts.py',
        root/'mission_agent/meme/holder_ranks.py',root/'mission_agent/meme/token_closures.py',
        root/'mission_agent/frank/outflow.py',root/'mission_agent/db/connection.py',
        *(root/'mission_agent/mission_control'/name for name in
          ('archived_account_funding.py','archived_close_refunds.py','archived_token_receipts.py',
           'frank_route_sale.py','archived_route_legs.py','history_worker.py','history_witness.py','frank_swap_amounts.py','history_recovery.py','recovered_observation.py','archived_wallet_facts.py',
           'archived_balance_points.py','wallet_close_history.py')),
    ]
    for p in files:h.update(p.name.encode());h.update(p.read_bytes())
    return h.hexdigest()

def check_snapshot(path, wallets):
    """Check a standalone SQLite backup without running ledger migrations."""
    if path.is_symlink() or not path.is_file():
        raise ValueError('SCANNER_SNAPSHOT_REQUIRED')
    wal=path.with_name(path.name+'-wal')
    if wal.exists() or wal.is_symlink():
        raise ValueError('SCANNER_SNAPSHOT_WAL_NOT_INCLUDED')
    for suffix in ('-shm', '-journal'):
        sidecar=path.with_name(path.name+suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise ValueError('SCANNER_SNAPSHOT_SIDECAR_PRESENT')
    uri=path.resolve().as_uri()+'?mode=ro&immutable=1'
    with closing(sqlite3.connect(uri,uri=True)) as db:
        db.row_factory=sqlite3.Row
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
            raise ValueError('SQLITE_INTEGRITY_FAILURE')
        if db.execute('PRAGMA foreign_key_check').fetchone() is not None:
            raise ValueError('SQLITE_FOREIGN_KEY_FAILURE')
        tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'cursors','signatures'}<=tables:
            raise ValueError('SCANNER_SNAPSHOT_SCHEMA_UNSUPPORTED')
        cursors=[]
        for wallet in wallets:
            row=db.execute('SELECT wallet,signature,slot,updated_at FROM cursors WHERE wallet=?',(wallet,)).fetchone()
            if row is None or not row['signature'] or type(row['slot']) is not int or row['slot']<0:
                raise ValueError('CHECKPOINT_REQUIRED_NO_INITIAL_CURSOR_RESET')
            cursors.append(dict(row))
        if 'v1_meta' in tables:
            old=db.execute("SELECT value FROM v1_meta WHERE key='policy_hash'").fetchone()
            if old and old[0]!=POLICY_SHA256:raise ValueError('MODEL_POLICY_HASH_DRIFT')
        query=('SELECT count(*) FROM signatures s LEFT JOIN v1_seen v USING(wallet,signature) WHERE v.signature IS NULL'
               if 'v1_seen' in tables else 'SELECT count(*) FROM signatures')
        pending=db.execute(query).fetchone()[0]
    return {'status':'PREFLIGHT_PASS','policy_hash':POLICY_SHA256,'cursor':cursors,
            'pending_unprocessed_signatures':pending}

def scan_wallet_batch(scanner, wallets):
    """Keep successful raw capture independent of another wallet's transport failure."""
    clocks, cycles, failures = {}, {}, {}
    for wallet in wallets:
        try:
            clocks[wallet] = scanner.rpcs[wallet].finalized_clock()
        except Exception as exc:
            scanner.record_failure(wallet, exc)
            failures[wallet] = type(exc).__name__
    for wallet in clocks:
        try:
            cycles[wallet] = scanner.cycle(wallet)
            if cycles[wallet].get("raw_pending"):
                # Continue collecting new signatures on the next poll but do
                # not advance the model through unresolved observations.
                failures[wallet] = "RAW_PENDING"
        except Exception as exc:
            failures[wallet] = type(exc).__name__
    return clocks, cycles, failures


class _WalletBatchIncomplete(RuntimeError):
    """The exact failing wallet and cursor have already been recorded."""


def _report_collection(db, wallets, cycles, health, failures, raw):
    # A delayed list recheck may have queued more signatures after cycle().
    observations = []
    for wallet in wallets:
        row = db.execute("SELECT body FROM health WHERE wallet=?", (wallet,)).fetchone()
        if not row:
            continue
        observed = json.loads(row[0])
        if raw and not failures:
            count = db.execute("SELECT count(*) FROM signature_detections WHERE wallet=? AND state='RAW_PENDING'",
                               (wallet,)).fetchone()[0]
            if count:
                observed.update(raw_pending=count, status='RUNNING_WITH_GAPS', lag_seconds=None,
                                last_error='RAW_PENDING')
                db.execute("UPDATE health SET body=? WHERE wallet=?", (json.dumps(observed), wallet))
        observations.append((wallet, observed))
    health['late_raw_failures'] = sum(o.get('late_raw_failures', 0) for _, o in observations)
    health.pop('last_failure_at', None)
    health.pop('last_error', None)
    failed = next((o for w, o in observations if w in failures and w not in cycles), None)
    if failed:
        health.update(last_error=failed.get('last_error', 'RuntimeError:SOURCE_UNAVAILABLE'),
                      last_failure_at=failed.get('last_failure_at'),
                      last_processed_signature=failed.get('last_local_signature'))
        # Keep the last observed head available even on a failed first poll after restart.
        at = poll_epoch(failed.get('last_successful_poll'))
        if at is not None:
            health['last_successful_poll'] = poll_iso(at)
    elif raw:
        health['last_error'] = next((o['last_error'] for _, o in observations if o.get('last_error')), 'RAW_PENDING')


def poll_model(scanner, wallets, engine, health, *, categories=None, keyless=False, now=None):
    """Keep evidence collection independent of model and notification progress."""
    db = scanner.ledger.db
    # A crash after journalling a gap may have happened before the last drain.
    # Fence that batch before a successful retry can erase the only evidence.
    for wallet in wallets:
        scanner_recheck.initialize(db, wallet, scanner.ledger.cursor(wallet))
    hold_pending(db)
    clocks, wallet_cycles, failures = scan_wallet_batch(scanner, wallets)
    cycles = list(wallet_cycles.values())
    incomplete = sum(reason != 'RAW_PENDING' for reason in failures.values())
    if categories and (cycles or keyless):
        try:
            health['buy_category_capture'] = categories.refresh()
        except (OSError, ValueError, sqlite3.Error) as exc:
            health['buy_category_capture'] = {'status': 'CATEGORY_SYNC_UNAVAILABLE',
                                              'error_type': type(exc).__name__}
    clock = time.time() if now is None else now
    if not failures:
        health['recheck_wallets'] = len(wallets)
        health['signature_rechecks'] = [scanner_recheck.check(scanner, w, clock) for w in wallets]
    raw, oldest, failed, retries = db.execute("""
        SELECT count(*), min(CASE WHEN r.chain_state IS NOT 'FAILED' THEN d.seen_at END),
               count(CASE WHEN r.chain_state='FAILED' THEN 1 END), coalesce(sum(r.attempts),0)
        FROM signature_detections d LEFT JOIN scanner_receipts r USING(wallet, signature, slot)
        WHERE d.state='RAW_PENDING'
    """).fetchone()
    age = max(0, int(clock - oldest)) if isinstance(oldest, (int, float)) else None
    health.update(raw_pending=raw, finalized_failed_pending=failed, raw_attempts=retries,
                  oldest_gap_seconds=age, wallet_scan_failures=incomplete,
                  late_trade_reviews=sum(c.get('late_trade_reviews', 0) for c in cycles),
                  new_signatures=sum(c['new_signatures'] for c in cycles), lag_seconds=None)
    _report_collection(db, wallets, wallet_cycles, health, failures, raw)
    if incomplete or not cycles:
        # Missing signature pages, unlike missing raw receipts, have no safe boundary.
        health.update(status='RETRY_PENDING', collection_status='POLL_FAILED', model_status='WINDOW_UNKNOWN',
                      next_retry_at=int(clock)+30, consecutive_errors=health.get('consecutive_errors', 0)+1)
        health.setdefault('last_error', 'RuntimeError:SOURCE_UNAVAILABLE')
        raise _WalletBatchIncomplete('WALLET_BATCH_INCOMPLETE')
    current = {w: scanner.ledger.cursor(w) for w in wallets}
    health.update(collection_status='RAW_PENDING' if raw else 'CURRENT',
                  last_successful_poll=min(c['last_successful_poll'] for c in cycles),
                  last_chain_signature=cycles[0]['last_chain_signature'],
                  last_processed_signature=current[next(iter(wallets))]['signature'],
                  last_processed_slot=current[next(iter(wallets))]['slot'],
                  model_status='EVALUATING')
    if not raw and signature_gap(health):
        health['collection_status'] = 'RECHECK_PENDING'
    result = engine.drain_guarded(until=min(c['block_time'] for c in clocks.values()))
    health.update(model_status=result['status'], model_safe_until=result['safe_until'],
                  model_recovered=result['recovered'], model_blocking_gaps=result['raw_pending'],
                  model_unprocessed=db.execute("""SELECT count(*) FROM signatures s LEFT JOIN v1_seen v
                      USING(wallet,signature) WHERE v.signature IS NULL""").fetchone()[0],
                  model=engine.summary(), next_retry_at=int(clock)+30 if raw else None)
    health['consecutive_errors'] = 0
    if result['status'] != 'CURRENT':
        urgent = result['status'] == 'RECOVERY_REQUIRED' or age is None or age >= 180
        health.update(status='MODEL_BLOCKED' if urgent else 'MODEL_WAITING', next_retry_at=int(clock)+30)
        return None
    health.update(status='RUNNING', last_model_successful_eval=utc(),
                  lag_seconds=cycles[0]['lag_seconds'] if not raw else None)
    return current


def _restore_reference(scanner, health):
    try:
        previous = saved_reference(scanner.ledger.db, WALLET)
    except sqlite3.Error:
        # A new installation may not yet have the reference tables.
        previous = {}
    if previous:
        health['independent_recheck'] = previous


def independent_tick(scanner, start, task, health, now):
    """Audit even if the primary is down. No replay or notification authority."""
    if start is None:
        return None
    if 'independent_recheck' not in health:
        _restore_reference(scanner, health)
    previous = health.get('independent_recheck', {})
    try:
        if task is None:
            if scanner.wallets != {WALLET: 'frank'}:
                raise ValueError('FRANK_REFERENCE_WALLET_REQUIRED')
            task = IndependentRecheck(scanner.ledger.db, WALLET, start, scanner.rpcs[WALLET].endpoint,
                                      raw_root=scanner.raw_root, overlap=64)
        health['independent_recheck'] = reference_progress(previous, task.tick(now))
    except Exception as exc:
        current = dict(status='UNAVAILABLE', source=PUBLIC, reason=type(exc).__name__)
        health['independent_recheck'] = reference_progress(previous, current)
    return task


def previous_health(path):
    """Health is disposable telemetry. The ledger owns all durable progress."""
    try:
        body = path.read_bytes()
    except FileNotFoundError:
        return {}
    try:
        data = json.loads(body)
        if (isinstance(data, dict)
                and all(type(data.get(k, 0)) is int and data.get(k, 0) >= 0
                        for k in ('poll_count', 'restart_count'))
                and isinstance(data.get('first_started_at', ''), str)):
            return data
    except (ValueError, RecursionError):
        pass
    # Under both service locks. Archive the exact bytes before atomic_json
    # replaces this path, even if another damaged file has already been kept.
    saved = path.with_name(path.name + '.invalid-' + hashlib.sha256(body).hexdigest())
    try:
        os.link(path, saved)
    except FileExistsError:
        if saved.read_bytes() != body:
            raise
    return {}


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--registry',type=Path,required=True)
    p.add_argument('--policy',type=Path,required=True)
    p.add_argument('--authority-lock',type=Path,required=True)
    p.add_argument('--rpc-config',type=Path,help='Private RPC config file. Defaults to the existing macOS FrankMeme file.')
    p.add_argument('--buy-qualifications',type=Path,help='Existing local Meme qualification file; overrides FRANK_BUY_QUALIFICATIONS_PATH.')
    p.add_argument('--buy-category-evidence',type=Path,help='Explicit, local opt-in category receipt file; no source fetch.')
    category_mode=p.add_mutually_exclusive_group()
    category_mode.add_argument('--auto-buy-categories', action='store_true',
                               help='Qualify indexed unknown Mints through the existing CoinGecko Demo key.')
    category_mode.add_argument('--keyless-buy-categories', action='store_true',
                               help='Use existing CoinGecko public access for newly indexed unknown buys.')
    p.add_argument('--check',action='store_true',help='Check a standalone SQLite backup without opening a writer.')
    p.add_argument('--history-recovery', action='store_true',
                   help='Opt in to experimental historical repairs in a separate local database.')
    p.add_argument('--independent-recheck-from', type=int, metavar='SLOT',
                   help='Audit Frank against the public finalized index from an audited head slot.')
    a=p.parse_args()
    if a.independent_recheck_from is not None and not 0 < a.independent_recheck_from < 2**63:
        p.error('Invalid independent audit slot')
    if not a.check or a.rpc_config is not None:
        try:
            endpoint=configured_scanner_rpc(a.rpc_config)
        except RuntimeError as exc:
            p.exit(2, f'{exc}\n')
    policy=load_policy(a.policy);_,wallets=load(a.registry)
    if a.check:
        try:
            result=check_snapshot(a.root/'forward.sqlite',wallets)
        except ValueError as exc:
            p.exit(2,f'{exc}\n')
        except (OSError,sqlite3.Error):
            p.exit(2,'SCANNER_SNAPSHOT_READ_FAILED\n')
        print(json.dumps(result))
        return
    # An archive without Git metadata must fail before the writer can migrate
    # the ledger. Do not accept the HEAD of an enclosing checkout either.
    git_root=Path(__file__).resolve().parents[3]
    try:
        checkout,commit=subprocess.check_output(
            ['git','rev-parse','--show-toplevel','HEAD'],cwd=git_root,text=True,stderr=subprocess.DEVNULL,
        ).splitlines()
        if Path(checkout).resolve()!=git_root or not re.fullmatch(r'[0-9a-f]{40}',commit):
            raise ValueError('unexpected Git checkout')
    except (OSError,subprocess.CalledProcessError,ValueError):
        p.exit(2,'FRANK_SCANNER_GIT_CHECKOUT_REQUIRED\n')
    source=source_hash()
    # Claim both exclusions before initializing or migrating the ledger.
    authority=a.authority_lock.open('a');fcntl.flock(authority,fcntl.LOCK_EX|fcntl.LOCK_NB)
    own=(a.root/'service.lock').open('a');fcntl.flock(own,fcntl.LOCK_EX|fcntl.LOCK_NB)
    delivery_gate=BuyDeliveryGate(a.buy_qualifications, category_evidence_path=a.buy_category_evidence)
    ledger=Ledger(a.root/'forward.sqlite')
    if any(ledger.cursor(w) is None for w in wallets):raise ValueError('CHECKPOINT_REQUIRED_NO_INITIAL_CURSOR_RESET')
    if ledger.db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('SQLITE_INTEGRITY_FAILURE')
    if ledger.db.execute('PRAGMA foreign_key_check').fetchone() is not None:raise ValueError('SQLITE_FOREIGN_KEY_FAILURE')
    category_key = os.environ.get('COINGECKO_DEMO_API_KEY') if a.auto_buy_categories else None
    categories = None
    if a.keyless_buy_categories:
        categories = KeylessBuyCategory(ledger.db, manual_path=delivery_gate.path,
                                        receipt_path=a.buy_category_evidence)
    elif category_key:
        categories = AutoBuyCategory(ledger.db, api_key=category_key, manual_path=delivery_gate.path,
                                     receipt_path=a.buy_category_evidence)
    engine=Engine(ledger,policy,dry_run=False,delivery_gate=delivery_gate,
                  keyless_categories=categories if a.keyless_buy_categories else None)
    stopped=False
    def stop(*_):
        nonlocal stopped
        stopped=True
    for sig in [signal.SIGTERM,signal.SIGINT]:signal.signal(sig,stop)
    scanner=Scanner(ledger,wallets,a.root/'raw',rpcs={w:WalletRPC(w,endpoint=endpoint) for w in wallets},mode='LIVE',guarded=True);notifier=LocalNotifier(receipt_root=a.root/'local-receipts')
    path=a.root/'health.json';old=previous_health(path);before={w:ledger.cursor(w) for w in wallets};first=True
    health={'system':'FRANK_ONLY','policy':'FRANK_LOCAL_SIGNAL_V1','policy_hash':POLICY_SHA256,'identifier':IDENTIFIER,'pid':os.getpid(),'started_at':utc(),'first_started_at':old.get('first_started_at',utc()),'restart_count':old.get('restart_count',-1)+1,'code_commit':commit,'loaded_source_sha256':source,'poll_count':old.get('poll_count',0),'consecutive_errors':0,'poll_interval_seconds':30,'delivery_authority':'LOCAL_DETERMINISTIC_SIGNAL','gpt_in_critical_path':False,'production_trading':'NO_GO','other_persons':'DEFERRED','new_automation':False,'status':'STARTING'}
    health.update(health_from_summary(summary_from_db(ledger.db)))
    health['buy_category_capture'] = {'status': (
        'WAITING_FOR_SCAN' if categories else 'SOURCE_NOT_CONFIGURED' if a.auto_buy_categories else 'NOT_ENABLED'
    )}
    if a.independent_recheck_from is not None:
        health['reference_raw_required'] = True
        _restore_reference(scanner, health)
    atomic_json(path,health)
    independent = None
    historical = None
    health["history_recovery"] = {"status":"DISABLED"}
    if a.history_recovery and wallets.get(WALLET) == "frank":
        from mission_agent.mission_control.history_worker import BackgroundHistory, retry_summary
        try:
            historical = BackgroundHistory(a.root, WALLET, endpoint)
        except Exception as exc:
            health["history_recovery"] = retry_summary(exc)
    try:
        while not stopped:
            started=time.monotonic();health['last_poll_at']=utc();health['poll_count']+=1
            try:
                current = poll_model(scanner, wallets, engine, health, categories=categories, keyless=a.keyless_buy_categories)
                if current is not None:
                    deliveries = drain(ledger, notifier, delivery_gate=delivery_gate)
                    health['local_pending'] = sum(r['channel']=='local' and r['status'] not in
                        ('COMMAND_ACCEPTED','DRY_RUN_AUDIT',MEME_SCOPE_BLOCKED,'SENT_UNVERIFIED') for r in deliveries)
                    if first and not health['raw_pending']:
                        atomic_json(a.root/'first-cycle.json',{'status':'PASS','cursor_before':before,
                            'cursor_after':current,'catchup_signatures':health['new_signatures'],
                            'gap':int(health['lag_seconds']!=0),'at':utc()})
                        first=False
                health.update(health_from_summary(summary_from_db(ledger.db)))
            except _WalletBatchIncomplete:
                # poll_model has published the exact collection error and retry time.
                pass
            except Exception as exc:
                health.update(status='RETRY_PENDING',last_error=safe_error(exc),consecutive_errors=health['consecutive_errors']+1)
            independent = independent_tick(scanner, a.independent_recheck_from, independent, health, time.time())
            if a.history_recovery and wallets.get(WALLET) == "frank" and not stopped:
                try:
                    historical = historical or BackgroundHistory(a.root, WALLET, endpoint)
                    health["history_recovery"] = historical.tick()
                except Exception as exc:
                    health["history_recovery"] = retry_summary(exc)
            health['collection_gap'] = collection_gap(health)
            health['source_drift']=source_hash()!=source;health['uptime_seconds']=str(time.time()-__import__('datetime').datetime.fromisoformat(health['started_at']).timestamp());atomic_json(path,health)
            deadline=time.monotonic()+max(0,30-(time.monotonic()-started))
            while not stopped:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(.5, remaining))
    finally:
        if historical is not None:
            health["history_recovery"] = historical.close()
        ledger.db.close()
    health.update(status='STOPPED',stopped_at=utc())
    atomic_json(path,health)
if __name__=='__main__':main()
