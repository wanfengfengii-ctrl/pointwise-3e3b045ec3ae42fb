from dataclasses import asdict

from app.closing.books import freeze_book, get_book_record
from app.closing.reconcile import reconcile_shift
from app.closing.shifts import start_reconciliation
from app.storage import Problem


def _read_book(db, book_id):
    result = get_book_record(db, book_id)
    if result is None:
        raise Problem('unknown_book', 404)
    return {'status': 'signed', **asdict(result)}


def book(db, *, shift_id=None, book_id=None, collect=None):
    if (shift_id is None) == (book_id is None):
        raise Problem('select_one_book_key')
    if book_id is not None:
        return _read_book(db, book_id)
    shift = start_reconciliation(db, shift_id)
    if shift.book_id is not None:
        return _read_book(db, shift.book_id)
    checked = reconcile_shift(collect(shift_id))
    if checked.reasons:
        return {'status': 'waiting', 'shift_id': shift_id, 'reasons': checked.reasons}
    return {'status': 'signed', **asdict(freeze_book(db, checked))}
