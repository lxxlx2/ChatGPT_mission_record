"""Separate Frank tables on existing WAL repository; atomic evidence/cursor transactions."""
from ..db.connection import transaction
from ..clock import stamp
from ..hashing import canonical,loads
from .candidate import bind_candidate
from .parser import evidence_identity, matches_replay

class FrankStore:
    def __init__(self,repo):
        self.repo,self.db=repo,repo.db
        with transaction(self.db):
            self.db.execute('CREATE TABLE IF NOT EXISTS frank_transactions(signature TEXT PRIMARY KEY, slot INTEGER NOT NULL, block_time INTEGER, evidence_sha TEXT NOT NULL, evidence_json TEXT NOT NULL)')
            self.db.execute('CREATE TABLE IF NOT EXISTS frank_cursor(name TEXT PRIMARY KEY, signature TEXT, slot INTEGER, updated_at TEXT NOT NULL)')
            self.db.execute('CREATE TABLE IF NOT EXISTS frank_observations(signature TEXT PRIMARY KEY REFERENCES frank_transactions(signature), detected_at TEXT NOT NULL, normalized_at TEXT NOT NULL)')
            if 'block_time' not in {r[1] for r in self.db.execute('PRAGMA table_info(frank_cursor)')}:
                self.db.execute('ALTER TABLE frank_cursor ADD COLUMN block_time INTEGER')
    def put(self,evidence,advance=False,fail=False,candidates=(),observation=None):
        identity = evidence_identity(evidence)
        stored = evidence
        with transaction(self.db):
            old=self.db.execute('SELECT evidence_sha,evidence_json FROM frank_transactions WHERE signature=?',(evidence['signature'],)).fetchone()
            if old:
                stored = loads(old[1])
                if old[0] != stored.get('evidence_sha256'):
                    raise ValueError('FRANK_EVIDENCE_HASH_MISMATCH')
                if evidence_identity(stored) != identity and not matches_replay(stored, evidence):
                    raise ValueError('FRANK_SIGNATURE_CONTENT_CONFLICT')
            else:
                self.db.execute('INSERT INTO frank_transactions VALUES(?,?,?,?,?)',(evidence['signature'],evidence['slot'],evidence['block_time'],evidence['evidence_sha256'],canonical(evidence).decode()))
            if observation is not None:
                self.db.execute('INSERT INTO frank_observations VALUES(?,?,?) ON CONFLICT(signature) DO NOTHING',(evidence['signature'],observation['detected_at'],observation['normalized_at']))
            from ..fm.queue import ingest
            for candidate in candidates:
                ingest(self.repo,bind_candidate(candidate, evidence, stored),within_transaction=True)
            if fail:raise RuntimeError('INJECTED_PARTIAL_PARSER_COMMIT')
            if advance:
                prior=self.db.execute("SELECT slot FROM frank_cursor WHERE name='latest'").fetchone()
                if prior and evidence['slot']<prior[0]:raise ValueError('CURSOR_BACKWARD')
                self.db.execute("INSERT INTO frank_cursor(name,signature,slot,updated_at,block_time) VALUES('latest',?,?,?,?) ON CONFLICT(name) DO UPDATE SET signature=excluded.signature,slot=excluded.slot,updated_at=excluded.updated_at,block_time=excluded.block_time",(evidence['signature'],evidence['slot'],stamp(self.repo.clock.now()),evidence['block_time']))
        return 'DUPLICATE' if old else 'INSERTED'
    def evidence(self):
        return [loads(r[0]) for r in self.db.execute('SELECT evidence_json FROM frank_transactions ORDER BY block_time,slot,signature')]
    def cursor(self):
        row=self.db.execute("SELECT signature,slot,block_time FROM frank_cursor WHERE name='latest'").fetchone()
        return dict(row) if row else None
