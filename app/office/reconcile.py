from dataclasses import asdict

from app.office.orders import get_permit, save_reconciled_result
from app.player.receipts import RetirementReceipt
from app.storage import Problem, verify_seal


def lookup(db, permit_id, station_keys, receipt_packet=None):
    current = get_permit(db, permit_id)
    if current is None:
        raise Problem('unknown_permit', 404)
    permit, state, original = current
    secret = station_keys[permit.station]
    result = {'status': state, 'permit': permit.envelope(secret)}
    if receipt_packet is not None:
        if state == 'voided':
            raise Problem('voided_permit', 409)
        if any(receipt_packet.get(key) != getattr(permit, key) for key in
               ('permit_id', 'request_id', 'station', 'edition_id', 'copy_id', 'shift_id')):
            raise Problem('receipt_identity_mismatch', 409)
        receipt = RetirementReceipt.from_envelope(receipt_packet)
        if not verify_seal(secret, 'retirement-receipt', receipt_packet, asdict(receipt)):
            raise Problem('invalid_receipt', 422)
        if original is not None and original != receipt_packet:
            raise Problem('receipt_conflict', 409)
        if original is None:
            save_reconciled_result(db, permit_id, receipt_packet)
            original = receipt_packet
            result['status'] = 'retired'
    if original is not None:
        result['receipt'] = original
    return result
