from dataclasses import dataclass

from app.storage import Problem

SCHEMA = '''
CREATE TABLE IF NOT EXISTS shifts (
    shift_id TEXT PRIMARY KEY,
    state TEXT NOT NULL CHECK (state IN ('open', 'collecting', 'signed')),
    book_id TEXT UNIQUE,
    CHECK ((state = 'signed') = (book_id IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_shift ON shifts((1)) WHERE state IN ('open', 'collecting');
'''


@dataclass(frozen=True)
class Shift:
    shift_id: str
    state: str
    book_id: str | None


def get_active_shift(db):
    row = db.execute('SELECT * FROM shifts WHERE state IN (?, ?)', ('open', 'collecting')).fetchone()
    return Shift(**dict(row)) if row else None


def get_shift(db, shift_id):
    row = db.execute('SELECT * FROM shifts WHERE shift_id = ?', (shift_id,)).fetchone()
    if row is None:
        raise Problem('unknown_shift', 404)
    return Shift(**dict(row))


def open_shift(db, shift_id):
    row = db.execute('SELECT * FROM shifts WHERE shift_id = ?', (shift_id,)).fetchone()
    if row:
        return Shift(**dict(row))
    if get_active_shift(db) is not None:
        raise Problem('shift_already_active', 409)
    db.execute('INSERT INTO shifts VALUES (?, ?, NULL)', (shift_id, 'open'))
    return get_shift(db, shift_id)


def start_reconciliation(db, shift_id):
    shift = get_shift(db, shift_id)
    if shift.state == 'open':
        db.execute('UPDATE shifts SET state = ? WHERE shift_id = ?', ('collecting', shift_id))
        return get_shift(db, shift_id)
    return shift


def mark_shift_signed(db, shift_id, book_id):
    changed = db.execute('UPDATE shifts SET state = ?, book_id = ? WHERE shift_id = ? AND state = ?',
                         ('signed', book_id, shift_id, 'collecting'))
    if not changed.rowcount:
        raise Problem('shift_not_collecting', 409)
