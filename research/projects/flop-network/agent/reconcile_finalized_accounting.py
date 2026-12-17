"""Reconcile one previously submitted, independently verified 1014057 settlement.

Uses the existing runtime lock, ordinary ledger writer and journal transition.
Never opens, closes, signs, claims, repairs a nonce, pumps mail or runs a tick.
"""
import argparse
import fcntl
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from agent import DATA
from cycle import GENESIS, get, status
from scored import child, run_scored, valid_fence_hash


def reconcile(channel, block, tx):
    if not valid_fence_hash(channel) or not valid_fence_hash(tx) or block <= 0:
        raise ValueError('EXPECTED_FINALITY_IDENTITY_INVALID')
    root = DATA / 'scored-sessions'
    terminal = {'VOUCHER_VERIFIED', 'REFUNDED', 'PRECHECK_FAILED'}
    with (DATA / 'runtime.lock').open('r+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with closing(sqlite3.connect(DATA / 'monitor.sqlite3', timeout=3)) as conn:
            conn.row_factory = sqlite3.Row
            journals = [(p, json.loads(p.read_text())) for p in root.glob('attempt-*.json')]
            already = [j for _, j in journals if j.get('channel') == channel
                       and j.get('state') == 'VOUCHER_VERIFIED' and j.get('evidence', {}).get('tx') == tx
                       and j.get('evidence', {}).get('block') == block]
            if already:
                return {'state':'ALREADY_VERIFIED','channel':channel,'tx':tx,'block':block}
            active = [(p, j) for p, j in journals if j.get('state') not in terminal]
            if len(active) != 1:
                raise ValueError('EXACT_SINGLE_ACTIVE_JOURNAL_REQUIRED')
            p, j = active[0]
            wallet = get(conn, 'wallet_address')
            if (j.get('wallet') != wallet or j.get('genesis') != GENESIS or j.get('channel') != channel
                    or j.get('state') not in ('SDK_RETURNED','OUTPUT_VERIFIED')
                    or j.get('before_runtime') != 1014057 or j.get('sdk_version') != '0.17.2'):
                raise ValueError('JOURNAL_IDENTITY_REQUIRED')
            original = p.read_bytes()
            proof = child('scored_session.cjs', ['inspect', p], 85)
            if (proof.get('ok') is not True or proof.get('state') != 'VOUCHER_VERIFIED'
                    or proof.get('settlement_accounting') != 'RUNTIME_1014057_INDEPENDENT_SPEND_AND_VOUCHER'
                    or proof.get('settlement_runtime') != 1014057 or proof.get('channel') != channel
                    or proof.get('block') != block or proof.get('tx') != tx
                    or p.read_bytes() != original):
                raise ValueError('FINALIZED_ACCOUNTING_PROOF_REQUIRED:'+str(proof.get('code') or proof.get('state')))
            def return_exact_proof(script, args, timeout):
                if script != 'scored_session.cjs' or args[0] != 'inspect' or Path(args[1]) != p:
                    raise ValueError('REFUSE_ANY_ACTION_EXCEPT_RECONCILIATION')
                return proof
            result = run_scored(conn, wallet, call=return_exact_proof, allow_new=False)
            after = json.loads(p.read_text())
            if result != 'SCORED_VOUCHER_VERIFIED' or after.get('state') != 'VOUCHER_VERIFIED' or after.get('evidence') != proof:
                raise ValueError('RECONCILIATION_NOT_COMMITTED:'+str(result))
            status(conn, result)
            return {k: proof[k] for k in ('state','channel','tx','block','issued_raw','spent_raw','miner_paid_raw','aggregate_gn','voucher_raw','free_raw')}


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--channel', required=True)
    ap.add_argument('--block', type=int, required=True)
    ap.add_argument('--tx', required=True)
    ap.add_argument('--apply', action='store_true', required=True)
    args = ap.parse_args()
    print(json.dumps(reconcile(args.channel.lower(), args.block, args.tx.lower()), ensure_ascii=False))
