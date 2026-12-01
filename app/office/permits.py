from app.office.availability import assess_availability
from app.office.orders import PermitRecord, get_request, list_unsettled_permits, save_request_result
from app.storage import Problem


def _document(request, shift_id, decision):
    return PermitRecord(f'p:{request.request_id}', request.request_id, request.station,
                        request.edition_id, request.copy_id, shift_id, decision)


def permit(db, request, shift_id, secret):
    old = get_request(db, request.request_id)
    if old is not None:
        binding, result = old
        if binding != request:
            raise Problem('request_conflict', 409)
        if result['status'] != 'waiting':
            return result
    if shift_id is None:
        raise Problem('shift_closed', 409)
    status, reason = assess_availability(db, request)
    if status == 'eligible' and list_unsettled_permits(db):
        status, reason = 'waiting', 'prior_permit_pending'
    result = {'request_id': request.request_id, 'shift_id': shift_id}
    if status != 'eligible':
        return save_request_result(db, request, {**result, 'status': status, 'reason': reason})
    granted = _document(request, shift_id, 'issued')
    return save_request_result(db, request, {**result, 'status': 'issued',
                                             'permit': granted.envelope(secret)}, granted)


def void_draft(db, request_id, station_keys):
    old = get_request(db, request_id)
    if old is None:
        raise Problem('unknown_request', 404)
    request, result = old
    if result['status'] == 'voided':
        return result
    if result['status'] != 'waiting':
        raise Problem('draft_not_waiting', 409)
    document = _document(request, result['shift_id'], 'voided')
    voided = {'status': 'voided', 'request_id': request_id, 'shift_id': document.shift_id,
              'permit': document.envelope(station_keys[request.station])}
    return save_request_result(db, request, voided, document)
