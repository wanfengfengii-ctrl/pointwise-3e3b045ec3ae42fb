from dataclasses import dataclass


@dataclass(frozen=True)
class ReconciledShift:
    shift_id: str
    reasons: list[dict]
    plays: list[dict]
    retirements: list[dict]
    copies: list[dict]


def _has_lineage(sources, record, fields):
    origin = sources.lineages.get(record['copy_id'])
    return origin is not None and all(record[key] == origin[key] for key in fields)


def _register(records, key, event, reasons):
    first = records.setdefault(key, event)
    if first != event:
        reasons.append({'reason': 'conflicting_event', 'key': key})


def reconcile_shift(sources):
    reasons = [{'reason': 'missing_station', 'station': station} for station in sources.missing]
    plays = {}
    retirements = {}
    station_receipts = {}
    permits = {permit.permit_id: (permit, state, receipt) for permit, state, receipt in sources.permits}
    for permit, state, _ in sources.permits:
        if state == 'pending':
            reasons.append({'reason': 'permit_pending', 'permit_id': permit.permit_id})
    for station, snapshot in sorted(sources.snapshots.items()):
        if (snapshot['station'], snapshot['shift_id']) != (station, sources.shift_id):
            reasons.append({'reason': 'station_source_mismatch', 'station': station})
            continue
        for record in snapshot['plays']:
            key = (station, record['sequence'])
            fields = ('station', 'edition_id', 'revision_id', 'duration_ms', 'segments')
            if ((record['station'], record['shift_id']) != (station, sources.shift_id) or
                    not _has_lineage(sources, record, fields)):
                reasons.append({'reason': 'play_source_mismatch', 'key': key})
                continue
            _register(plays, key, record, reasons)
        for receipt in snapshot['receipts']:
            key = receipt['permit_id']
            if (receipt['station'], receipt['shift_id']) != (station, sources.shift_id):
                reasons.append({'reason': 'retirement_source_mismatch', 'permit_id': key})
                continue
            _register(station_receipts, key, receipt, reasons)
    for receipt in [*sources.office_receipts, *station_receipts.values()]:
        key = receipt['permit_id']
        item = permits.get(key)
        if item is None:
            reasons.append({'reason': 'unknown_receipt_source', 'permit_id': key})
            continue
        _, state, original = item
        if state == 'pending':
            continue
        if receipt != original or not _has_lineage(sources, receipt, ('station', 'edition_id')):
            reasons.append({'reason': 'retirement_source_mismatch', 'permit_id': key})
            continue
        _register(retirements, key, receipt, reasons)
    for permit, state, _ in sources.permits:
        if state == 'retired' and permit.permit_id not in station_receipts:
            reasons.append({'reason': 'missing_station_receipt', 'permit_id': permit.permit_id})
    used = {record['copy_id'] for record in [*plays.values(), *retirements.values()]}
    return ReconciledShift(sources.shift_id, reasons, [plays[key] for key in sorted(plays)],
                           sorted(retirements.values(), key=lambda row: (row['station'], row['sequence'])),
                           [sources.lineages[copy_id] for copy_id in sorted(used)])
