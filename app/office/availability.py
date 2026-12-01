from app.office.open_editions import get_confirmed_lineage, get_open_edition, list_confirmed_copies
from app.office.orders import read_confirmed_outcomes
from app.storage import Problem


def assess_availability(db, request):
    target = get_confirmed_lineage(db, request.copy_id)
    if target is None:
        return 'waiting', 'copy_unconfirmed'
    if (target['station'], target['edition_id']) != (request.station, request.edition_id):
        raise Problem('copy_identity_mismatch', 409)
    if get_open_edition(db, request.edition_id) is None:
        return 'waiting', 'edition_not_open'
    retired = {receipt['copy_id'] for receipt in read_confirmed_outcomes(db)
               if receipt['edition_id'] == request.edition_id}
    if request.copy_id in retired:
        return 'refused', 'copy_already_retired'
    remaining = [copy['copy_id'] for copy in list_confirmed_copies(db, request.edition_id)
                 if copy['copy_id'] != request.copy_id and copy['copy_id'] not in retired]
    if not remaining:
        return 'refused', 'last_playable_copy'
    return 'eligible', None
