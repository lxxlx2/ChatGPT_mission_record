"""History-scoped active observations; never asserts first lifetime entry or PnL."""
from datetime import datetime,timezone
from ..hashing import seal,digest,verify
from .rpc import WALLET, LEGACY_EVIDENCE_RPC


def _legacy_source(evidence):
    return {'source_rpc': LEGACY_EVIDENCE_RPC} if evidence.get('source_rpc') == LEGACY_EVIDENCE_RPC else {}


def bind_candidate(candidate, incoming, stored):
    """A replay references the original stored digest, never a replacement."""
    verify(candidate)
    active = candidate.get('active_evidence')
    source = {'source_rpc': candidate['source_rpc']} if 'source_rpc' in candidate else {}
    if (candidate.get('event_type') != 'RAW_FRANK_CANDIDATE'
            or candidate.get('signature') != incoming['signature']
            or not isinstance(active, dict)
            or active.get('evidence_sha256') != incoming['evidence_sha256']
            or source != _legacy_source(incoming)):
        raise ValueError('FRANK_CANDIDATE_EVIDENCE_BINDING')
    if stored['evidence_sha256'] == incoming['evidence_sha256']:
        return candidate
    body = {k: v for k, v in candidate.items() if k not in ('payload_sha256', 'source_rpc')}
    body['active_evidence'] = dict(active, evidence_sha256=stored['evidence_sha256'])
    return seal({**body, **_legacy_source(stored)})


def build(evidence,delta,cluster=None,recent_count=0):
    if evidence['mechanical_classification']!='ACTIVE_SWAP_LIKE' or not delta['wallet_owned'] or not int(delta['delta']):return None
    if evidence['block_time'] is None:return None
    if cluster and cluster['mechanical_classification']=='HIGH_FREQUENCY_CLUSTER':return None
    reason='OBSERVED_ZERO_EXIT' if int(delta['delta'])<0 and int(delta['post_amount'])==0 else ('FIRST_ACTIVE_OBSERVATION' if recent_count==0 else ('ACTIVE_ADD_LIKE_MECHANICAL' if int(delta['delta'])>0 else 'ACTIVE_REDUCE_LIKE_MECHANICAL'))
    return seal({'event_id':'frank:v1:'+digest({'signature':evidence['signature'],'mint':delta['mint'],'reason':reason}),'event_type':'RAW_FRANK_CANDIDATE','wallet':WALLET,'signature':evidence['signature'],'block_time':evidence['block_time'],'observed_at':datetime.fromtimestamp(evidence['block_time'],timezone.utc).isoformat(),'asset':delta['mint'],'token_mint':delta['mint'],'token_symbol':None,'candidate_reason':reason,'active_evidence':{'signer':evidence['wallet_is_signer'],'fee_payer':evidence['wallet_is_fee_payer'],'authority_refs':[[a['scope'],a['instruction'],a['field']] for a in evidence['authority_accounts'] if a['matches_wallet'] and a['is_authority_evidence']][:2],'evidence_sha256':evidence['evidence_sha256']},'SOL_delta':evidence['SOL_delta_lamports'],'token_delta':delta['delta'],'token_decimals':delta['decimals'],'cluster_id':cluster['cluster_id'] if cluster else None,'historical_context':{'scope':'AVAILABLE_OBSERVED_HISTORY','lifetime_entry_proven':False},'first_seen_token':recent_count==0,'recent_activity_count':recent_count,**_legacy_source(evidence),'source':'solana_official_rpc'})
