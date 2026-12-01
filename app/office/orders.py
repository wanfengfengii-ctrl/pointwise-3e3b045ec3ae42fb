from dataclasses import asdict, dataclass, fields

from app.storage import Problem, dump, load, seal, text

SCHEMA = '''
CREATE TABLE IF NOT EXISTS retirement_requests (
    request_id TEXT PRIMARY KEY,
    binding TEXT NOT NULL,
    result TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS permits (
    permit_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE REFERENCES retirement_requests(request_id),
    shift_id TEXT NOT NULL REFERENCES shifts(shift_id),
    binding TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'retired', 'voided')),
    receipt TEXT
);
CREATE INDEX IF NOT EXISTS permits_by_state ON permits(state, permit_id);
CREATE INDEX IF NOT EXISTS permits_by_shift ON permits(shift_id, permit_id);
'''


@dataclass(frozen=True)
class RetirementRequest:
    request_id: str
    station: str
    edition_id: str
    copy_id: str


@dataclass(frozen=True)
class PermitRecord:
    permit_id: str
    request_id: str
    station: str
    edition_id: str
    copy_id: str
    shift_id: str
    decision: str

    @classmethod
    def from_envelope(cls, envelope):
        names = {field.name for field in fields(cls)}
        if not isinstance(envelope, dict) or set(envelope) != names | {'seal'}:
            raise Problem('invalid_permit', 422)
        values = {name: text(envelope[name], name) for name in sorted(names)}
        if values['decision'] not in ('issued', 'voided'):
            raise Problem('invalid_permit', 422)
        return cls(**values)

    def envelope(self, secret):
        return seal(secret, 'retirement-permit', asdict(self))


def get_request(db, request_id):
    row = db.execute('SELECT binding, result FROM retirement_requests WHERE request_id = ?',
                     (request_id,)).fetchone()
    return (RetirementRequest(**load(row['binding'])), load(row['result'])) if row else None


def _permit_row(row):
    return (PermitRecord(**load(row['binding'])), row['state'],
            load(row['receipt']) if row['receipt'] is not None else None)


def get_permit(db, permit_id):
    row = db.execute('SELECT binding, state, receipt FROM permits WHERE permit_id = ?', (permit_id,)).fetchone()
    return _permit_row(row) if row else None


def save_request_result(db, request, result, permit=None):
    db.execute('INSERT INTO retirement_requests VALUES (?, ?, ?) '
               'ON CONFLICT(request_id) DO UPDATE SET result = excluded.result',
               (request.request_id, dump(asdict(request)), dump(result)))
    if permit is not None:
        state = 'pending' if permit.decision == 'issued' else 'voided'
        db.execute('INSERT INTO permits VALUES (?, ?, ?, ?, ?, NULL)',
                   (permit.permit_id, request.request_id, permit.shift_id, dump(asdict(permit)), state))
    return result


def list_unsettled_permits(db):
    rows = db.execute('SELECT binding FROM permits WHERE state = ? ORDER BY permit_id', ('pending',))
    return [PermitRecord(**load(row['binding'])) for row in rows]


def save_reconciled_result(db, permit_id, receipt):
    changed = db.execute('UPDATE permits SET state = ?, receipt = ? WHERE permit_id = ? AND state = ?',
                         ('retired', dump(receipt), permit_id, 'pending'))
    if not changed.rowcount:
        raise Problem('permit_already_settled', 409)


def list_shift_permits(db, shift_id):
    rows = db.execute('SELECT binding, state, receipt FROM permits WHERE shift_id = ? AND state != ? '
                      'ORDER BY permit_id', (shift_id, 'voided'))
    return [_permit_row(row) for row in rows]


def read_confirmed_outcomes(db, shift_id=None):
    if shift_id is None:
        rows = db.execute('SELECT receipt FROM permits WHERE state = ? ORDER BY permit_id', ('retired',))
    else:
        rows = db.execute('SELECT receipt FROM permits WHERE state = ? AND shift_id = ? ORDER BY permit_id',
                          ('retired', shift_id))
    return [load(row['receipt']) for row in rows]
