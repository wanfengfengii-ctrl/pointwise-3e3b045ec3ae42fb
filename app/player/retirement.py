from dataclasses import asdict

from app.office.orders import PermitRecord
from app.player.local_store import get_local_copy, mark_copy_retired
from app.player.receipts import get_retirement_receipt, save_retirement_receipt
from app.storage import Problem, verify_seal


def read_local_outcome(db, permit_id):
    return get_retirement_receipt(db, permit_id)


def execute(db, station, secret, envelope):
    permit = PermitRecord.from_envelope(envelope)
    if permit.station != station:
        raise Problem('permit_station_mismatch', 409)
    first = read_local_outcome(db, permit.permit_id)
    if first is not None and (not first.matches(permit) or permit.decision != 'issued'):
        raise Problem('permit_conflict', 409)
    if not verify_seal(secret, 'retirement-permit', envelope, asdict(permit)):
        raise Problem('invalid_permit', 422)
    if first is not None:
        return {'status': 'retired', 'receipt': first.envelope(secret)}
    if permit.decision == 'voided':
        raise Problem('voided_permit', 409)
    copy = get_local_copy(db, station, permit.copy_id)
    if copy is None or copy.manifest.edition_id != permit.edition_id:
        raise Problem('permit_copy_mismatch', 409)
    mark_copy_retired(db, copy)
    receipt = save_retirement_receipt(db, permit)
    return {'status': 'retired', 'receipt': receipt.envelope(secret)}
