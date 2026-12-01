from dataclasses import asdict, dataclass

from app.closing.shifts import mark_shift_signed
from app.storage import Problem, dump, load

SCHEMA = '''
CREATE TABLE IF NOT EXISTS shift_books (
    book_id TEXT PRIMARY KEY,
    shift_id TEXT NOT NULL UNIQUE REFERENCES shifts(shift_id),
    contents TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class ShiftBook:
    book_id: str
    shift_id: str
    plays: list[dict]
    retirements: list[dict]
    copies: list[dict]


def get_book_record(db, book_id):
    row = db.execute('SELECT contents FROM shift_books WHERE book_id = ?', (book_id,)).fetchone()
    return ShiftBook(**load(row['contents'])) if row else None


def freeze_book(db, reconciled):
    if reconciled.reasons:
        raise Problem('shift_not_ready', 409)
    book_id = f'book:{reconciled.shift_id}'
    book = ShiftBook(book_id, reconciled.shift_id, reconciled.plays,
                     reconciled.retirements, reconciled.copies)
    db.execute('INSERT INTO shift_books VALUES (?, ?, ?)', (book_id, book.shift_id, dump(asdict(book))))
    mark_shift_signed(db, book.shift_id, book_id)
    return book
