from dataclasses import asdict, dataclass, fields

from app.storage import Problem, dump, load, seal

SCHEMA = '''
CREATE TABLE IF NOT EXISTS retirement_receipts (
    sequence INTEGER PRIMARY KEY,
    permit_id TEXT UNIQUE NOT NULL,
    shift_id TEXT NOT NULL,
    receipt TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS local_receipts_by_shift ON retirement_receipts(shift_id, sequence);
'''


@dataclass(frozen=True)
class RetirementReceipt:
    sequence: int
    receipt_id: str
    permit_id: str
    request_id: str
    station: str
    edition_id: str
    copy_id: str
    shift_id: str

    def matches(self, permit):
        return all(getattr(self, key) == getattr(permit, key) for key in
                   ('permit_id', 'request_id', 'station', 'edition_id', 'copy_id', 'shift_id'))

    def envelope(self, secret):
        return seal(secret, 'retirement-receipt', asdict(self))

    @classmethod
    def from_envelope(cls, packet):
        names = {field.name for field in fields(cls)}
        if not isinstance(packet, dict) or set(packet) != names | {'seal'}:
            raise Problem('invalid_receipt', 422)
        receipt = cls(**{name: packet[name] for name in names})
        if type(receipt.sequence) is not int or receipt.sequence <= 0:
            raise Problem('invalid_receipt', 422)
        if receipt.receipt_id != f'{receipt.station}:retirement:{receipt.sequence}':
            raise Problem('invalid_receipt', 422)
        return receipt


def get_retirement_receipt(db, permit_id):
    row = db.execute('SELECT receipt FROM retirement_receipts WHERE permit_id = ?', (permit_id,)).fetchone()
    return RetirementReceipt(**load(row['receipt'])) if row else None


def save_retirement_receipt(db, permit):
    sequence = db.execute('SELECT COALESCE(MAX(sequence), 0) + 1 FROM retirement_receipts').fetchone()[0]
    receipt = RetirementReceipt(sequence, f'{permit.station}:retirement:{sequence}', permit.permit_id,
                                permit.request_id, permit.station, permit.edition_id, permit.copy_id,
                                permit.shift_id)
    db.execute('INSERT INTO retirement_receipts VALUES (?, ?, ?, ?)',
               (sequence, permit.permit_id, permit.shift_id, dump(asdict(receipt))))
    return receipt


def read_shift_receipts(db, shift_id):
    rows = db.execute('SELECT receipt FROM retirement_receipts WHERE shift_id = ? ORDER BY sequence',
                      (shift_id,))
    return [RetirementReceipt(**load(row['receipt'])) for row in rows]
