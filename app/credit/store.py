from dataclasses import asdict, dataclass, fields

from app.storage import Problem, dump, load, seal, text, verify_seal

# 馆务库：一个公开班次至多开一组，组号由馆务办理号决定。
OFFICE_SCHEMA = '''
CREATE TABLE IF NOT EXISTS listen_groups (
    group_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    shift_id TEXT NOT NULL,
    edition_id TEXT NOT NULL,
    manifest TEXT NOT NULL
);
'''

# 听台库：开组时由馆务递送，连同对台验签密钥，断联时只凭本站账裁决。
STATION_GROUP_SCHEMA = '''
CREATE TABLE IF NOT EXISTS listen_groups (
    group_id TEXT PRIMARY KEY,
    shift_id TEXT NOT NULL,
    edition_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    manifest TEXT NOT NULL,
    station TEXT NOT NULL,
    peer_station TEXT NOT NULL,
    peer_key TEXT NOT NULL
);
'''

# 听台库：赞助实播独立成账，不进普通整版领播册。
PURPOSE_RECEIPT = 'listen-receipt'
PURPOSE_AUTHORIZATION = 'listen-authorization'
PURPOSE_ATTESTATION = 'listen-attestation'
PURPOSE_VERIFICATION = 'listen-verification'
PURPOSE_CONFLICT = 'listen-conflict'

STATION_PLAY_SCHEMA = f'''
CREATE TABLE IF NOT EXISTS listen_plays (
    sequence INTEGER PRIMARY KEY,
    group_id TEXT NOT NULL,
    station TEXT NOT NULL,
    request_id TEXT NOT NULL UNIQUE,
    edition_id TEXT NOT NULL,
    segment_number INTEGER NOT NULL,
    copy_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('initial', 'supplement')),
    result TEXT NOT NULL,
    UNIQUE (group_id, kind)
);
CREATE INDEX IF NOT EXISTS listen_plays_by_group ON listen_plays(group_id, sequence);
'''

# 听台库：本站经办的申领状态机（待核、核验中、已授权、已补听、冲突）。
STATION_CLAIM_SCHEMA = '''
CREATE TABLE IF NOT EXISTS listen_claims (
    request_id TEXT PRIMARY KEY,
    group_id TEXT NOT NULL,
    station TEXT NOT NULL,
    target_station TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'verifying', 'authorized', 'spent', 'rejected')),
    binding TEXT NOT NULL,
    result TEXT NOT NULL,
    UNIQUE (group_id, station)
);
'''


@dataclass(frozen=True)
class ListenReceipt:
    receipt_id: str
    group_id: str
    station: str
    edition_id: str
    segment_number: int
    copy_id: str
    sequence: int
    kind: str

    @classmethod
    def names(cls):
        return {field.name for field in fields(cls)}

    def envelope(self, secret):
        return seal(secret, PURPOSE_RECEIPT, asdict(self))

    @classmethod
    def from_envelope(cls, envelope):
        names = cls.names()
        if not isinstance(envelope, dict) or set(envelope) != names | {'seal'}:
            raise Problem('invalid_receipt', 422)
        values = {name: envelope[name] for name in names}
        if type(values['segment_number']) is not int or type(values['sequence']) is not int:
            raise Problem('invalid_receipt', 422)
        if values['sequence'] <= 0 or values['segment_number'] <= 0:
            raise Problem('invalid_receipt', 422)
        if values['kind'] not in ('initial', 'supplement'):
            raise Problem('invalid_receipt', 422)
        for name in ('receipt_id', 'group_id', 'station', 'edition_id', 'copy_id'):
            text(values[name], name)
        if values['receipt_id'] != f"{values['station']}:listen:{values['sequence']}":
            raise Problem('invalid_receipt', 422)
        return cls(**values)

    @classmethod
    def open_envelope(cls, envelope, secret):
        receipt = cls.from_envelope(envelope)
        if not verify_seal(secret, PURPOSE_RECEIPT, envelope, asdict(receipt)):
            raise Problem('invalid_receipt', 422)
        return receipt


def _open_envelope(envelope, secret, purpose, names):
    if not isinstance(envelope, dict) or set(envelope) != names | {'seal'}:
        raise Problem('invalid_document', 422)
    packet = {name: envelope[name] for name in names}
    if not verify_seal(secret, purpose, envelope, packet):
        raise Problem('invalid_document', 422)
    return packet


def make_authorization(secret, *, authorization_id, group_id, station, target_station,
                       edition_id, claim_request_id):
    packet = {
        'doc': 'authorization', 'authorization_id': authorization_id, 'group_id': group_id,
        'station': station, 'target_station': target_station, 'edition_id': edition_id,
        'claim_request_id': claim_request_id,
    }
    return seal(secret, PURPOSE_AUTHORIZATION, packet)


def read_authorization(envelope, secret):
    names = {'doc', 'authorization_id', 'group_id', 'station', 'target_station',
             'edition_id', 'claim_request_id'}
    packet = _open_envelope(envelope, secret, PURPOSE_AUTHORIZATION, names)
    if packet['doc'] != 'authorization':
        raise Problem('invalid_document', 422)
    return packet


def make_attestation(secret, *, attestation_id, group_id, station, target_station,
                     receipt, claim_request_id):
    packet = {
        'doc': 'attestation', 'attestation_id': attestation_id, 'group_id': group_id,
        'station': station, 'target_station': target_station,
        'claim_request_id': claim_request_id, 'receipt': receipt,
    }
    return seal(secret, PURPOSE_ATTESTATION, packet)


def read_attestation(envelope, secret):
    names = {'doc', 'attestation_id', 'group_id', 'station', 'target_station',
             'claim_request_id', 'receipt'}
    packet = _open_envelope(envelope, secret, PURPOSE_ATTESTATION, names)
    if packet['doc'] != 'attestation' or not isinstance(packet['receipt'], dict):
        raise Problem('invalid_document', 422)
    return packet


def make_verification(secret, *, verification_id, group_id, station, target_station,
                      receipt, claim_request_id):
    packet = {
        'doc': 'verification', 'verification_id': verification_id, 'group_id': group_id,
        'station': station, 'target_station': target_station,
        'claim_request_id': claim_request_id, 'receipt': receipt,
    }
    return seal(secret, PURPOSE_VERIFICATION, packet)


def read_verification(envelope, secret):
    names = {'doc', 'verification_id', 'group_id', 'station', 'target_station',
             'claim_request_id', 'receipt'}
    packet = _open_envelope(envelope, secret, PURPOSE_VERIFICATION, names)
    if packet['doc'] != 'verification' or not isinstance(packet['receipt'], dict):
        raise Problem('invalid_document', 422)
    return packet


def make_conflict(secret, *, conflict_id, group_id, station, target_station,
                  existing_request_id, existing_target, existing_state, claim_request_id):
    packet = {
        'doc': 'conflict', 'conflict_id': conflict_id, 'group_id': group_id, 'station': station,
        'target_station': target_station, 'existing_request_id': existing_request_id,
        'existing_target': existing_target, 'existing_state': existing_state,
        'claim_request_id': claim_request_id,
    }
    return seal(secret, PURPOSE_CONFLICT, packet)


def read_conflict(envelope, secret):
    names = {'doc', 'conflict_id', 'group_id', 'station', 'target_station',
             'existing_request_id', 'existing_target', 'existing_state', 'claim_request_id'}
    packet = _open_envelope(envelope, secret, PURPOSE_CONFLICT, names)
    if packet['doc'] != 'conflict':
        raise Problem('invalid_document', 422)
    return packet


def document_kind(envelope):
    if not isinstance(envelope, dict) or 'doc' not in envelope:
        raise Problem('invalid_document', 422)
    kind = envelope['doc']
    if kind not in ('attestation', 'verification', 'conflict'):
        raise Problem('invalid_document', 422)
    return kind


# ---- 馆务库存取 ----

def save_office_group(db, group):
    db.execute('INSERT INTO listen_groups VALUES (?, ?, ?, ?, ?)',
               (group['group_id'], group['request_id'], group['shift_id'],
                group['edition_id'], dump(group['manifest'])))


def get_office_group(db, group_id):
    row = db.execute('SELECT * FROM listen_groups WHERE group_id = ?', (group_id,)).fetchone()
    if row is None:
        return None
    return {'group_id': row['group_id'], 'request_id': row['request_id'],
            'shift_id': row['shift_id'], 'edition_id': row['edition_id'],
            'manifest': load(row['manifest'])}


def get_office_group_by_request(db, request_id):
    row = db.execute('SELECT * FROM listen_groups WHERE request_id = ?', (request_id,)).fetchone()
    if row is None:
        return None
    return get_office_group(db, row['group_id'])


def count_office_shift_groups(db, shift_id):
    return db.execute('SELECT COUNT(*) FROM listen_groups WHERE shift_id = ?', (shift_id,)).fetchone()[0]


# ---- 听台组账存取 ----

def save_station_group(db, group):
    db.execute('INSERT INTO listen_groups VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
               (group['group_id'], group['shift_id'], group['edition_id'], group['revision_id'],
                dump(group['manifest']), group['station'], group['peer_station'], group['peer_key']))


def get_station_group(db, group_id):
    row = db.execute('SELECT * FROM listen_groups WHERE group_id = ?', (group_id,)).fetchone()
    if row is None:
        return None
    return {'group_id': row['group_id'], 'shift_id': row['shift_id'], 'edition_id': row['edition_id'],
            'revision_id': row['revision_id'], 'manifest': load(row['manifest']),
            'station': row['station'], 'peer_station': row['peer_station'], 'peer_key': row['peer_key']}


# ---- 听台实播存取 ----

def append_listen_play(db, *, group_id, station, request_id, edition_id, segment_number,
                       copy_id, kind, audio):
    sequence = db.execute('SELECT COALESCE(MAX(sequence), 0) + 1 FROM listen_plays').fetchone()[0]
    receipt = ListenReceipt(f'{station}:listen:{sequence}', group_id, station, edition_id,
                            segment_number, copy_id, sequence, kind)
    result = {'audio': audio, 'receipt_id': receipt.receipt_id, 'sequence': sequence,
              'segment_number': segment_number, 'copy_id': copy_id, 'kind': kind}
    db.execute('INSERT INTO listen_plays VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
               (sequence, group_id, station, request_id, edition_id, segment_number,
                copy_id, kind, dump(result)))
    return receipt, result


def get_listen_play_by_request(db, request_id):
    row = db.execute('SELECT * FROM listen_plays WHERE request_id = ?', (request_id,)).fetchone()
    return _read_play(row) if row else None


def get_listen_play(db, group_id, kind):
    row = db.execute('SELECT * FROM listen_plays WHERE group_id = ? AND kind = ?',
                     (group_id, kind)).fetchone()
    return _read_play(row) if row else None


def _read_play(row):
    result = load(row['result'])
    receipt = ListenReceipt(result['receipt_id'], row['group_id'], row['station'], row['edition_id'],
                            row['segment_number'], row['copy_id'], row['sequence'], row['kind'])
    return {'row': dict(row), 'receipt': receipt, 'result': result}


# ---- 听台申领存取 ----

def save_claim(db, *, request_id, group_id, station, target_station, state, binding, result):
    db.execute('INSERT INTO listen_claims VALUES (?, ?, ?, ?, ?, ?, ?)',
               (request_id, group_id, station, target_station, state, dump(binding), dump(result)))


def get_claim(db, request_id):
    row = db.execute('SELECT * FROM listen_claims WHERE request_id = ?', (request_id,)).fetchone()
    if row is None:
        return None
    return _read_claim(row)


def get_group_claim(db, group_id):
    row = db.execute('SELECT * FROM listen_claims WHERE group_id = ? ORDER BY rowid', (group_id,)).fetchone()
    return _read_claim(row) if row else None


def _read_claim(row):
    return {'request_id': row['request_id'], 'group_id': row['group_id'], 'station': row['station'],
            'target_station': row['target_station'], 'state': row['state'],
            'binding': load(row['binding']), 'result': load(row['result'])}


def update_claim_state(db, request_id, state, result):
    changed = db.execute('UPDATE listen_claims SET state = ?, result = ? WHERE request_id = ?',
                         (state, dump(result), request_id))
    if not changed.rowcount:
        raise Problem('claim_not_found', 404)
